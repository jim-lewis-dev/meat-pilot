"""Durable edit clocks and automatic home-network replication of logical ODS values."""
from __future__ import annotations

from contextlib import closing, contextmanager
from graphlib import TopologicalSorter
import json
from pathlib import Path
import shutil
import sqlite3
import uuid

from peer_clock import (FORMAT, SCHEMA, WHOLE, History, differences, digest, encode,
                        event, event_map, fields, is_schema, schema_of)
from workbook import Workbook, TEMPLATE


class PeerStore:
    def __init__(self, workbook_or_path, state_path=None):
        self.book = workbook_or_path if isinstance(workbook_or_path, Workbook) else Workbook(workbook_or_path)
        self.state_path = self._state_file(self.book.path, state_path)
        with self._transaction() as db:
            self._schema(db)
            if not db.execute("SELECT 1 FROM identity").fetchone():
                self._initialize(db, uuid.uuid4().hex)
            elif self._get(db, "view") is None:
                self._upgrade(db)
            self.book.enable_sync_edit_tracking()
        self._refresh()

    @staticmethod
    def _state_file(path, state_path):
        return Path(state_path) if state_path is not None else path.with_suffix(path.suffix + ".peer.sqlite3")

    @contextmanager
    def _transaction(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.state_path, timeout=30)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    @staticmethod
    def _schema(db):
        db.execute("CREATE TABLE IF NOT EXISTS identity (dataset TEXT NOT NULL, device TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS edit_events (id TEXT PRIMARY KEY, event TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS materialization (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS acknowledgments "
                   "(key TEXT, field TEXT, stamp INTEGER NOT NULL, PRIMARY KEY(key,field))")

    def _initialize(self, db, dataset):
        db.execute("INSERT INTO identity VALUES (?,?)", (dataset, uuid.uuid4().hex))
        self._set(db, "view", {})

    @staticmethod
    def _get(db, name):
        row = db.execute("SELECT value FROM materialization WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def _set(db, name, val):
        db.execute("INSERT OR REPLACE INTO materialization VALUES (?,?)", (name, encode(val)))

    @staticmethod
    def _remember(db, items):
        db.executemany("INSERT OR IGNORE INTO edit_events VALUES (?,?)",
                       ((item["id"], encode(item)) for item in items))

    @staticmethod
    def _load(db):
        return {rid: json.loads(raw) for rid, raw in db.execute("SELECT id,event FROM edit_events")}

    def _upgrade(self, db):
        """Convert local v1 history deterministically; the old journal has no edit times."""
        old = {rid: json.loads(raw) for rid, raw in db.execute("SELECT id,event FROM revisions")}
        observed = {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM observed")
                    if json.loads(v) is not None}
        depth = {}
        for rid in TopologicalSorter({rid: set(item["parents"]) for rid, item in old.items()}).static_order():
            item = old[rid]
            parents = item["parents"]
            depth[rid] = 1 + max((depth[p] for p in parents), default=0)
            before = old[parents[0]]["value"] if len(parents) == 1 else None
            changed = differences(item["key"], before, item["value"])
            if len(parents) != 1:
                changed = {WHOLE, *fields(item["key"], item["value"])}
            if changed:
                clocks = {f: [0, depth[rid]] for f in changed}
                self._remember(db, [event(item["key"], item["value"], clocks, item["device"])])
        if observed:
            dataset, = db.execute("SELECT dataset FROM identity").fetchone()
            self._remember(db, [event(SCHEMA, schema_of(observed), {WHOLE: [0, 0]}, dataset)])
        self._set(db, "view", observed)
        if observed:
            target = History(self._load(db)).project()
            if target != observed:
                self._set(db, "pending", dict(target=target, unseen=[]))

    def _capture(self, db, history, before, records, times, receipts, fallback):
        device, = db.execute("SELECT device FROM identity").fetchone()
        # Preserve a real edit back to the old displayed value between network passes.
        touched = {}
        for (key, field), stamp in receipts.items():
            touched.setdefault(key, set()).add(field)
        additions = []
        schema_clock = None
        for key in sorted(records.keys() | before.keys() | touched.keys()):
            prior, after = before.get(key), records.get(key)
            changed = differences(key, prior, after)
            writable = fields(key, after)
            changed.update(f for f in touched.get(key, ()) if f in writable)
            if not changed:
                continue
            clocks = {}
            for field in changed:
                stamp = times.get((key, field))
                if not stamp and prior is None:
                    stamp = times.get((key, WHOLE))
                stamp = stamp or fallback
                clocks[field] = history.next_clock(key, field, stamp, prior is None or after is None)
            item = event(key, after, clocks, device)
            additions.append(item)
            if is_schema(key):
                schema_clock = max(schema_clock or [0, 0], max(clocks.values()))
        if schema_clock is not None:
            additions.append(event(SCHEMA, schema_of(records), {WHOLE: schema_clock}, device))
        self._remember(db, additions)
        if receipts:
            db.executemany("INSERT OR REPLACE INTO acknowledgments VALUES (?,?,?)",
                           ((k, field, stamp) for (k, field), stamp in receipts.items()))
        return additions

    def _prepare(self, db, incoming):
        self.book.refresh_if_changed()
        records = self.book.sync_records()
        times = self.book.sync_edit_times()
        fallback = self.book.sync_fallback_time_ns()
        baseline = self._get(db, "view")
        plan = self._get(db, "pending")
        ack = {(k, field): stamp for k, field, stamp in db.execute("SELECT key,field,stamp FROM acknowledgments")}
        receipts = {k: stamp for k, stamp in times.items() if stamp > 0 and ack.get(k) != stamp}
        if records == baseline and not (receipts or plan or incoming):
            return 0
        events = self._load(db)
        visible = events
        if plan:
            # A crash may occur either side of the atomic ODS replacement. An
            # already-materialized projection must not be stamped as a new edit.
            if records == plan["target"]:
                baseline = plan["target"]
            elif records == baseline:
                visible = {rid: item for rid, item in events.items() if rid not in plan["unseen"]}
            else:
                # Another writer edited after interruption. Use the durable
                # field receipts and project-matching fields to avoid echoing
                # values that arrived in the interrupted sync.
                baseline = self._recover_baseline(baseline, plan["target"], records)
        added = self._capture(db, History(visible), baseline, records, times, receipts, fallback)
        events.update((item["id"], item) for item in added)
        unseen = set(events) - set(visible) - {item["id"] for item in added}
        unseen.update(incoming.keys() - events.keys())
        self._remember(db, (item for rid, item in incoming.items() if rid not in events))
        events.update(incoming)
        target = History(events).project()
        self._set(db, "view", records)
        self._set(db, "pending", dict(target=target, unseen=sorted(unseen)) if records != target else None)
        return sum(records.get(k) != target.get(k) for k in records.keys() | target.keys())

    @staticmethod
    def _recover_baseline(previous, target, actual):
        result = dict(previous)
        for key in previous.keys() | target.keys():
            current, landed = actual.get(key), target.get(key)
            if current == landed:
                if landed is None:
                    result.pop(key, None)
                else:
                    result[key] = landed
            elif key.startswith(("log:", "test:")) and landed and current:
                row = dict(previous.get(key) or landed)
                for field in fields(key, landed):
                    if current[field] == landed[field]:
                        row[field] = landed[field]
                result[key] = row
        return result

    def _refresh(self, incoming=None, dataset=None):
        with self._transaction() as db:
            if dataset is not None and dataset != db.execute("SELECT dataset FROM identity").fetchone()[0]:
                raise ValueError("This journal belongs to a different workbook collection.")
            applied = self._prepare(db, incoming or {})
        # Commit received clocks and the materialization intent *before* saving
        # the ODS. A failed save or acknowledgement is recoverable on reopening.
        with self._transaction() as db:
            plan = self._get(db, "pending")
            if plan:
                self.book.apply_sync_records(self._get(db, "view"), plan["target"])
                self._set(db, "view", plan["target"])
                self._set(db, "pending", None)
        return applied

    @classmethod
    def join(cls, path, state_path, payload):
        path = Path(path).expanduser().resolve()
        if path.suffix.lower() != ".ods":
            raise ValueError("Select a new .ods file.")
        state = cls._state_file(path, state_path)
        events = event_map(payload)
        target = History(events).project()
        path.parent.mkdir(parents=True, exist_ok=True)
        state.parent.mkdir(parents=True, exist_ok=True)
        with state.open("xb"):
            pass
        created = False
        try:
            with path.open("xb") as dest, TEMPLATE.open("rb") as src:
                created = True
                shutil.copyfileobj(src, dest)
            store = cls.__new__(cls)
            store.book, store.state_path = Workbook(path), state
            store.book.apply_sync_records(store.book.sync_records(), target)
            with store._transaction() as db:
                store._schema(db)
                store._initialize(db, payload["dataset"])
                store._remember(db, events.values())
                store._set(db, "view", target)
            store.book.enable_sync_edit_tracking()
            return store
        except BaseException:
            if created:
                path.unlink(missing_ok=True)
            state.unlink(missing_ok=True)
            raise

    def _status(self):
        with self._transaction() as db:
            dataset, device = db.execute("SELECT dataset,device FROM identity").fetchone()
            ids = [row[0] for row in db.execute("SELECT id FROM edit_events ORDER BY id")]
            return dict(revision=digest(ids), count=len(ids), dataset=dataset, device_id=device)

    def status(self):
        self._refresh()
        return self._status()

    def export(self):
        self._refresh()
        with self._transaction() as db:
            dataset, = db.execute("SELECT dataset FROM identity").fetchone()
            events = [json.loads(row[0]) for row in db.execute("SELECT event FROM edit_events ORDER BY id")]
            return dict(format=FORMAT, dataset=dataset, events=events)

    def merge(self, payload):
        incoming = event_map(payload)
        applied = self._refresh(incoming, payload["dataset"])
        return dict(applied=applied, **self._status())
