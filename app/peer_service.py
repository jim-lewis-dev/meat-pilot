"""Share local ODS workbooks with explicitly paired Meat Pilot installations."""
from __future__ import annotations

import json
import re
import sqlite3
import shutil
import tempfile
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from edit_clock import EditClock
from peer_store import FORMAT, PeerStore
from peer_transport import PeerNode
from peer_transport_wire import Refused


def _label(name):
    name = str(name or "").strip()
    if not name or len(name) > 120 or any(ord(c) < 32 for c in name):
        raise ValueError("Enter a workbook name of 1 to 120 printable characters.")
    return name


def _dataset(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("Invalid shared workbook identifier.")
    return value


def _summary(row):
    return {key: row[key] for key in ("id", "name", "path")}


def _check_format(message):
    if not isinstance(message, dict) or message.get("format") != FORMAT:
        raise Refused("Update Meat Pilot on both devices to sync timestamped edits.")


class SharingService:
    def __init__(self, config_dir, device_name, **options):
        self.root = Path(config_dir).expanduser().resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.stores = {}
        self.join_lock = threading.Lock()
        self.discovery_errors = {}
        with closing(self._db()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS books(
                    id TEXT PRIMARY KEY, path TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
                    journal TEXT NOT NULL, shared INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS acknowledgments(
                    dataset TEXT NOT NULL, peer TEXT NOT NULL, revision TEXT NOT NULL,
                    amount INTEGER NOT NULL, updated TEXT NOT NULL, PRIMARY KEY(dataset, peer));
            """)
        self.node = PeerNode(self.root / "network", name=device_name,
                             handler=self._incoming, sync_peer=self.sync_peer, **options)
        self.node.start()

    def _db(self):
        db = sqlite3.connect(self.root / "sharing.sqlite3", timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def close(self):
        self.node.stop()

    def _books(self):
        with closing(self._db()) as db:
            return list(db.execute("SELECT * FROM books WHERE shared=1 ORDER BY name,id"))

    def _book(self, dataset):
        with closing(self._db()) as db:
            row = db.execute("SELECT * FROM books WHERE shared=1 AND id=?", (_dataset(dataset),)).fetchone()
        if row is None:
            raise ValueError("This workbook is not being shared.")
        return row

    def _store(self, row):
        if not Path(row["path"]).is_file():
            raise ValueError("Shared workbook is unavailable. Restore it to its original location.")
        if row["id"] not in self.stores:
            self.stores[row["id"]] = PeerStore(row["path"], row["journal"])
        return self.stores[row["id"]]

    def _ack(self, dataset, peer, state):
        when = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with closing(self._db()) as db, db:
            db.execute("INSERT OR REPLACE INTO acknowledgments VALUES(?,?,?,?,?)",
                       (dataset, peer, state["revision"], state["count"], when))

    def share(self, path, name=None):
        source = Path(path).expanduser().resolve(strict=True)
        if not source.is_file() or source.suffix.lower() != ".ods":
            raise ValueError("Choose an existing Meat Pilot ODS workbook.")
        name = _label(name or source.name)
        with self.lock, closing(self._db()) as db, db:
            row = db.execute("SELECT * FROM books WHERE path=?", (str(source),)).fetchone()
            if row:
                dataset, journal = row["id"], row["journal"]
            else:
                dataset = uuid.uuid4().hex
                folder = self.root / "journals"
                folder.mkdir(mode=0o700, exist_ok=True)
                journal = str(folder / (dataset + ".sqlite3"))
            store = self.stores.get(dataset)
            if store is None:
                store = PeerStore(source, journal)
            else:
                store.book.enable_sync_edit_tracking()
            store.status()
            db.execute("INSERT INTO books VALUES(?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET name=excluded.name,shared=1",
                       (dataset, str(source), name, journal))
            self.stores[dataset] = store
            return {"id": dataset, "name": name, "path": str(source)}

    def _catalog(self):
        with self.lock:
            entries = []
            for row in self._books():
                # One offline drive must not hide the other offered workbooks.
                try:
                    state = self._store(row).status()
                    revision = state["revision"]
                except (OSError, ValueError, RuntimeError):
                    revision = None
                entries.append({"id": row["id"], "name": row["name"], "revision": revision})
            return {"format": FORMAT, "workbooks": entries}

    def _remote(self, peer, operation, payload):
        reply = self.node.remote(peer, operation, dict(payload, format=FORMAT))
        _check_format(reply)
        return reply

    def _remote_catalog(self, peer):
        result = self._remote(peer, "catalog", {})
        books = result["workbooks"]
        if not isinstance(books, list):
            raise ValueError("Invalid list of shared workbooks.")
        return { _dataset(b["id"]): {"name": _label(b["name"]), "revision": b.get("revision")}
                 for b in books }

    def available(self):
        local = {b["id"] for b in self._books()}
        items, errors = [], {}
        for peer in self.node.status()["peers"]:
            pid = peer["peer_id"]
            try:
                for ident, book in self._remote_catalog(pid).items():
                    if ident not in local and book["revision"] is not None:
                        items.append(dict(id=ident, name=book["name"], peer_id=pid, peer_name=peer["name"]))
            except (ValueError, OSError, RuntimeError, KeyError) as exc:
                errors[pid] = str(exc)
        with self.lock:
            self.discovery_errors = errors
        return items

    def join(self, dataset, peer):
        dataset = _dataset(dataset)
        with self.join_lock:
            with closing(self._db()) as db:
                existing = db.execute("SELECT * FROM books WHERE id=?", (dataset,)).fetchone()
            if existing:
                if not existing["shared"]:
                    raise ValueError("This device already has that workbook. Open its local copy and share it again.")
                return _summary(existing)
            reply = self._remote(peer, "snapshot", {"id": dataset})
            if reply.get("id") != dataset:
                raise ValueError("The other device returned a different workbook.")
            name = _label(reply["name"])
            parent = self.root / "joined"
            parent.mkdir(mode=0o700, exist_ok=True)
            filename = re.sub(r"[^\w .()-]", "_", name).strip(". ") or "Fitness"
            if not filename.lower().endswith(".ods"):
                filename += ".ods"
            with self.lock:
                directory = Path(tempfile.mkdtemp(prefix=dataset+"-", dir=parent))
                path, journal = directory / filename, directory / "history.sqlite3"
                try:
                    store = PeerStore.join(path, journal, reply["journal"])
                    with closing(self._db()) as db, db:
                        db.execute("INSERT INTO books VALUES(?,?,?,?,1)", (dataset, str(path), name, str(journal)))
                    self.stores[dataset] = store
                except Exception:
                    shutil.rmtree(directory, ignore_errors=True)
                    raise
            # The initial download already brought over the whole history.
            # Missed acknowledgments are safely retried on the next automatic pass.
            try:
                self._confirm(dataset, peer, store.status())
            except (OSError, ValueError, RuntimeError):
                pass
            return {"id": dataset, "name": name, "path": str(path)}

    def _incoming(self, peer, operation, payload):
        _check_format(payload)
        if operation == "catalog":
            return self._catalog()
        with self.lock:
            row = self._book(payload.get("id"))
            store = self._store(row)
            if operation == "snapshot":
                return {"format": FORMAT, "id": row["id"], "name": row["name"], "journal": store.export()}
            if operation != "exchange":
                raise ValueError("Unknown sharing operation.")
            if "journal" in payload:
                store.merge(payload["journal"])
            state = store.status()
            same = state["revision"] == payload.get("revision")
            if same:
                self._ack(row["id"], peer, state)
            response = {"format": FORMAT, "revision": state["revision"]}
            if not same and not payload.get("confirm"):
                response["journal"] = store.export()
            return response

    def _confirm(self, dataset, peer, state):
        reply = self._remote(peer, "exchange", {"id": dataset, "revision": state["revision"], "confirm": True})
        if reply["revision"] == state["revision"]:
            self._ack(dataset, peer, state)

    def sync_peer(self, peer):
        remote = self._remote_catalog(peer)
        failures = []
        for row in self._books():
            ident = row["id"]
            if ident not in remote:
                continue
            try:
                if remote[ident]["revision"] is None:
                    raise ValueError("Workbook is unavailable on the other device.")
                with self.lock:
                    store = self._store(self._book(ident))
                    state = store.status()
                    if remote[ident]["revision"] == state["revision"]:
                        self._ack(ident, peer, state)
                        continue
                    journal = store.export()
                reply = self._remote(peer, "exchange", {"id": ident, "revision": state["revision"], "journal": journal})
                if "journal" in reply:
                    with self.lock:
                        store = self._store(self._book(ident))
                        store.merge(reply["journal"])
                        state = store.status()
                    self._confirm(ident, peer, state)
                elif reply["revision"] == state["revision"]:
                    self._ack(ident, peer, state)
            except (OSError, ValueError, RuntimeError) as exc:
                failures.append(f"{row['name']}: {exc}")
        if failures:
            raise ValueError(" • ".join(failures))

    def status(self, path=None):
        result = dict(self.node.status())
        with self.lock:
            books = self._books()
            current = next((b for b in books if path and str(Path(path).resolve()) == b["path"]), None)
            result.update(workbooks=[_summary(b) for b in books], current=None)
            if current is not None:
                state = self._store(current).status()
                with closing(self._db()) as db:
                    acks = db.execute("SELECT amount,updated FROM acknowledgments WHERE dataset=?",
                                      (current["id"],)).fetchall()
                result["current"] = dict(_summary(current),
                    last_sync=max((a["updated"] for a in acks), default=None),
                    pending=max(0, state["count"]-min(a["amount"] for a in acks)) if acks else None)
            result["discovery_errors"] = dict(self.discovery_errors)
        return result

    def call(self, action, payload=None):
        p = payload or {}
        if action == "status":
            return self.status(p.get("path"))
        if action == "share":
            return self.share(p["path"], p.get("name"))
        if action == "join":
            return self.join(p["id"], p["peer_id"])
        if action == "available":
            return self.available()
        if action == "sync":
            self.node.sync_once()
            return self.status(p.get("path"))
        if action == "unshare":
            with self.lock, closing(self._db()) as db, db:
                row = self._book(p["id"])
                EditClock(Path(row["path"])).pause()
                db.execute("UPDATE books SET shared=0 WHERE id=?", (row["id"],))
            return True
        if action == "forget":
            self.node.forget(p["peer_id"])
            with closing(self._db()) as db, db:
                db.execute("DELETE FROM acknowledgments WHERE peer=?", (p["peer_id"],))
            return True
        for key, method, arg in (
            ("pair_open","nearby_open",None), ("pair_poll","nearby_poll",None),
            ("pair_close","nearby_close",None), ("pair_lookup","nearby_lookup","address"),
            ("pair_request","nearby_request","peer_id"), ("pair_approve","nearby_approve","request_id"),
            ("pair_cancel","nearby_cancel","request_id")):
            if action == key:
                func = getattr(self.node, method)
                return func(p[arg]) if arg else func()
        raise ValueError("Unknown sharing command.")

    def request(self, action, json_text):
        try:
            return json.dumps({"ok": True, "data": self.call(action, json.loads(json_text or "{}"))}, allow_nan=False)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)})


def open_service(config_dir, device_name=None, **options):
    return SharingService(config_dir, device_name, **options)
