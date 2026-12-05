"""Replicate logical ODS records via an immutable, content-addressed revision DAG.

The ODS supplies the editable values. The local SQLite journal stores ancestry,
deletions and the last materialized values. No clocks or row numbers order edits.
"""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

from workbook import Workbook, TEMPLATE

FORMAT = "meat-pilot-peer-1"


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(encode(value).encode("ascii")).hexdigest()


def _event(key, value, parents, device):
    change = dict(key=key, value=value, parents=sorted(parents), device=device)
    return dict(id=digest(change), **change)


def _frontier(events):
    heads = defaultdict(set)
    parents = set()
    for rid, event in events.items():
        heads[event["key"]].add(rid)
        parents.update(event["parents"])
    return {k: ids.difference(parents) for k, ids in heads.items()}


def _is_uuid(s):
    return isinstance(s, str) and re.fullmatch("[0-9a-f]{32}", s) is not None


def _event_map(payload):
    """Accept protocol data only. Never interpret formulas, filenames or Python."""
    if not isinstance(payload, dict) or payload.get("format") != FORMAT or not _is_uuid(payload.get("dataset")):
        raise ValueError("Unsupported synchronization journal.")
    events = {}
    incoming = payload.get("events")
    if not isinstance(incoming, list):
        raise ValueError("The journal must contain a list of changes.")
    for item in incoming:
        if not isinstance(item, dict) or set(item) != {"id", "key", "value", "parents", "device"}:
            raise ValueError("Invalid change fields.")
        key, parents = item["key"], item["parents"]
        if not isinstance(key, str) or not (key.startswith(("model:", "test:", "log:")) or key in ("setting:model", "setting:cutoff")):
            raise ValueError("Invalid record key.")
        if not _is_uuid(item["device"]) or not isinstance(parents, list) or not all(isinstance(p, str) for p in parents):
            raise ValueError("Invalid change ancestry.")
        if parents != sorted(set(parents)) or _event(key, item["value"], parents, item["device"]) != item:
            raise ValueError("Invalid change fingerprint.")
        events[item["id"]] = item
    for item in events.values():
        if any(p not in events or events[p]["key"] != item["key"] for p in item["parents"]):
            raise ValueError("An ancestor is missing or belongs to another record.")
    return events


def _snapshot_view(payload, events):
    view = payload.get("view")
    if not isinstance(view, dict):
        raise ValueError("Missing logical workbook snapshot.")
    observed = {}
    for key, ids in view.items():
        if not isinstance(ids, list) or not all(isinstance(rid, str) and rid in events and events[rid]["key"] == key for rid in ids):
            raise ValueError("Invalid snapshot revision.")
        if not ids:
            continue
        value = events[ids[0]]["value"]
        if any(events[rid]["value"] != value for rid in ids):
            raise ValueError("Ambiguous snapshot value.")
        observed[key] = (value, sorted(set(ids)))
    for key, ids in _frontier(events).items():
        values = {encode(events[rid]["value"]) for rid in ids}
        if len(values) == 1 and encode(observed.get(key, (None, []))[0]) not in values:
            raise ValueError("Snapshot disagrees with its change history.")
    records = {k: value for k, (value, _) in observed.items() if value is not None}
    Workbook.validate_sync_records(records)
    return records, observed


def _heads_with_value(ids, events, value):
    return sorted(rid for rid in ids if events[rid]["value"] == value)


def _summarize(events, observed, dataset, device):
    conflicts = []
    for key, ids in sorted(_frontier(events).items()):
        if len({encode(events[rid]["value"]) for rid in ids}) > 1:
            local = observed.get(key, (None, []))[0]
            candidates = [dict(id=rid, value=events[rid]["value"], device=events[rid]["device"],
                               local=events[rid]["value"] == local) for rid in sorted(ids)]
            label = key
            if key.startswith("log:"):
                _, metric_id, stamp = key.split(":", 2)
                metric = observed.get("test:" + metric_id, (None, []))[0]
                label = f"{(metric or {}).get('name', 'Test ' + metric_id)} · {stamp}"
            conflicts.append(dict(id=key, label=label, candidates=candidates, local=local))
    return dict(revision=digest(sorted(events)), count=len(events), dataset=dataset,
                device_id=device, conflicts=conflicts)


class PeerStore:
    def __init__(self, workbook_or_path, state_path=None):
        self.book = workbook_or_path if isinstance(workbook_or_path, Workbook) else Workbook(workbook_or_path)
        self.state_path = self._state_file(self.book.path, state_path)
        with self._transaction() as db:
            self._schema(db)
            if not db.execute("SELECT 1 FROM identity").fetchone():
                self._initialize(db, uuid.uuid4().hex)
                self.book.refresh_if_changed()
                self._capture(db, {}, {}, self.book.sync_records())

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
        db.execute("CREATE TABLE IF NOT EXISTS revisions (id TEXT PRIMARY KEY, event TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS observed (key TEXT PRIMARY KEY, value TEXT NOT NULL, heads TEXT NOT NULL)")

    def _initialize(self, db, dataset):
        self._schema(db)
        db.execute("INSERT INTO identity VALUES (?,?)", (dataset, uuid.uuid4().hex))

    @staticmethod
    def _remember(db, event):
        db.execute("INSERT OR IGNORE INTO revisions VALUES (?,?)", (event["id"], encode(event)))

    @staticmethod
    def _seen(db, key, value, heads):
        db.execute("INSERT OR REPLACE INTO observed VALUES (?,?,?)", (key, encode(value), encode(sorted(heads))))

    @staticmethod
    def _load(db):
        events = {rid: json.loads(raw) for rid, raw in db.execute("SELECT id,event FROM revisions")}
        observed = {k: (json.loads(v), json.loads(h)) for k, v, h in db.execute("SELECT key,value,heads FROM observed")}
        return events, observed

    @classmethod
    def join(cls, path, state_path, payload):
        """Create a new local workbook from validated values and assign its own writer ID."""
        path = Path(path).expanduser().resolve()
        if path.suffix.lower() != ".ods":
            raise ValueError("Select a new .ods file.")
        state = cls._state_file(path, state_path)
        events = _event_map(payload)
        records, observed = _snapshot_view(payload, events)
        path.parent.mkdir(parents=True, exist_ok=True)
        state.parent.mkdir(parents=True, exist_ok=True)
        # Reserve only new files. Failed enrollment must never remove a prior workbook.
        with state.open("xb"):
            pass
        created = False
        try:
            with path.open("xb") as dest, TEMPLATE.open("rb") as src:
                created = True
                shutil.copyfileobj(src, dest)
            book = Workbook(path)
            book.apply_sync_records(book.sync_records(), records)
            store = cls.__new__(cls)
            store.book, store.state_path = book, state
            with store._transaction() as db:
                store._initialize(db, payload["dataset"])
                for item in events.values():
                    store._remember(db, item)
                for key, (value, ids) in observed.items():
                    store._seen(db, key, value, ids)
            return store
        except BaseException:
            if created:
                path.unlink(missing_ok=True)
            state.unlink(missing_ok=True)
            raise

    def _capture(self, db, events, observed, records):
        """Detect app and Calc edits, including removals since the last materialization."""
        heads = _frontier(events)
        _, device = db.execute("SELECT dataset,device FROM identity").fetchone()
        for key in records.keys() | observed.keys():
            before, parents = observed.get(key, (None, []))
            after = records.get(key)
            if before == after:
                continue
            # A crash can follow an atomic ODS save and precede its SQLite acknowledgement.
            matching = _heads_with_value(heads.get(key, ()), events, after)
            if not matching:
                item = _event(key, after, parents, device)
                self._remember(db, item)
                events[item["id"]] = item
                matching = [item["id"]]
            self._seen(db, key, after, matching)
            observed[key] = (after, matching)

    @staticmethod
    def _projection(events, records):
        target = dict(records)
        for key, ids in _frontier(events).items():
            if len({encode(events[rid]["value"]) for rid in ids}) != 1:
                continue  # Keep each peer's own value pending an explicit choice.
            value = events[next(iter(ids))]["value"]
            if value is None:
                target.pop(key, None)
            else:
                target[key] = value
        return target

    def _consistent_projection(self, db, events, observed, records):
        """Surface cross-record conflicts, e.g. deleting a test a peer started using."""
        target = self._projection(events, records)
        if target == records:
            return target
        try:
            self.book.validate_sync_records(target)
            return target
        except (ValueError, KeyError, TypeError):
            pass

        # Both branches were valid alone. Preserve a valid workbook and try each
        # independently applicable remote change, deferring dependent rows until a
        # later pass. Unapplicable changes become explicit multi-value conflicts.
        pending = {k for k in records.keys() | target.keys() if records.get(k) != target.get(k)}
        valid = dict(records)
        while pending:
            progress = False
            for key in sorted(pending):
                proposed = dict(valid)
                if key in target:
                    proposed[key] = target[key]
                else:
                    proposed.pop(key, None)
                try:
                    self.book.validate_sync_records(proposed)
                except (ValueError, KeyError, TypeError):
                    continue
                valid = proposed
                pending.remove(key)
                progress = True
            if not progress:
                break

        _, device = db.execute("SELECT dataset,device FROM identity").fetchone()
        for key in pending:
            value, parents = observed.get(key, (None, []))
            item = _event(key, value, parents, device)
            self._remember(db, item)
            events[item["id"]] = item
            self._seen(db, key, value, [item["id"]])
            observed[key] = (value, [item["id"]])
        return valid

    def _refresh(self):
        # Journal incoming events before attempting to update the workbook. Once the
        # ODS lands, matching heads allow recovery even if this transaction rolls back.
        with self._transaction() as db:
            events, observed = self._load(db)
            self.book.refresh_if_changed()
            records = self.book.sync_records()
            self._capture(db, events, observed, records)
            target = self._consistent_projection(db, events, observed, records)
            applied = sum(records.get(k) != target.get(k) for k in records.keys() | target.keys())
            if applied:
                self.book.apply_sync_records(records, target)
            for key, ids in _frontier(events).items():
                value = target.get(key)
                matches = _heads_with_value(ids, events, value)
                if matches and observed.get(key) != (value, matches):
                    self._seen(db, key, value, matches)
            return applied

    def status(self):
        self._refresh()
        with self._transaction() as db:
            events, observed = self._load(db)
            return _summarize(events, observed, *db.execute("SELECT dataset,device FROM identity").fetchone())

    def export(self):
        self._refresh()
        with self._transaction() as db:
            events, observed = self._load(db)
            dataset, = db.execute("SELECT dataset FROM identity").fetchone()
            return dict(format=FORMAT, dataset=dataset, events=[events[k] for k in sorted(events)],
                        view={key: ids for key, (_, ids) in observed.items()})

    def merge(self, payload):
        incoming = _event_map(payload)
        _snapshot_view(payload, incoming)
        self._refresh()
        with self._transaction() as db:
            dataset, = db.execute("SELECT dataset FROM identity").fetchone()
            if payload["dataset"] != dataset:
                raise ValueError("This journal belongs to a different workbook collection.")
            events, observed = self._load(db)
            events.update(incoming)
            self.book.refresh_if_changed()
            records = self.book.sync_records()
            self._capture(db, events, observed, records)
            self._consistent_projection(db, events, observed, records)
            for item in incoming.values():
                self._remember(db, item)
        applied = self._refresh()
        return dict(applied=applied, **self.status())

    def resolve(self, conflict_id, choice):
        self._refresh()
        with self._transaction() as db:
            events, observed = self._load(db)
            ids = _frontier(events).get(conflict_id, set())
            if len({encode(events[rid]["value"]) for rid in ids}) < 2:
                raise ValueError("This conflict has already been resolved or changed.")
            if choice == "local":
                value = observed.get(conflict_id, (None, []))[0]
            elif choice in ids:
                value = events[choice]["value"]
            else:
                raise ValueError("Select one of the current conflict candidates.")
            _, device = db.execute("SELECT dataset,device FROM identity").fetchone()
            item = _event(conflict_id, value, ids, device)
            events[item["id"]] = item
            self.book.refresh_if_changed()
            self.book.validate_sync_records(self._projection(events, self.book.sync_records()))
            self._remember(db, item)
        return self.status()
