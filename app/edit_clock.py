"""Local edit receipts for a shared workbook. All measurement values live in the ODS."""

from contextlib import closing
from hashlib import sha256
import json
import os
import sqlite3


def _canonical(value):
    # Calc reads whole numeric cells as floating point; JSON peers may send integers.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def _fingerprint(value):
    encoded = json.dumps(_canonical(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("utf-8")).digest()


def _fields(records):
    for key, record in records.items():
        if key.startswith(("log:", "test:")):
            # A change to notes does not change the creation time of the row.
            yield (key, "@"), _fingerprint(True)
            for name in record.keys() - {"id", "timestamp"}:
                yield (key, name), _fingerprint(record[name])
        else:
            yield (key, "@"), _fingerprint(record)


class EditClock:
    def __init__(self, workbook_path):
        self.path = workbook_path.with_name("." + workbook_path.name + ".edits.sqlite3")

    def shared(self):
        if not self.path.exists():
            return False
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            setting = db.execute("SELECT enabled FROM sharing").fetchone()
            return setting is None or bool(setting[0])

    def pause(self):
        if self.path.exists():
            with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
                db.execute("UPDATE sharing SET enabled=0")

    def prepare_peer(self, before, after):
        """Recognize incoming values even if the process stops immediately after the ODS save."""
        if not self.path.exists():
            return
        old, new = dict(_fields(before)), dict(_fields(after))
        changes = [(*key, new.get(key)) for key in old.keys() | new.keys()
                   if old.get(key) != new.get(key)]
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.executemany("INSERT OR REPLACE INTO pending VALUES(?,?,?)", changes)

    def observe(self, records, stamp, *, enable=False, partial=False):
        """Compare one ODS snapshot under the workbook lock; zero denotes a peer write or baseline."""
        if not self.path.exists():
            if not enable:
                return {}
            # Like the paired-device state, these local receipts are private.
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS sharing (enabled INTEGER NOT NULL)")
            if enable:
                db.execute("DELETE FROM sharing")
                db.execute("INSERT INTO sharing VALUES(1)")
            db.execute("CREATE TABLE IF NOT EXISTS fields (record TEXT, field TEXT, fingerprint BLOB,"
                       " edited_ns INTEGER NOT NULL, PRIMARY KEY(record, field))")
            db.execute("CREATE TABLE IF NOT EXISTS pending (record TEXT, field TEXT, fingerprint BLOB,"
                       " PRIMARY KEY(record, field))")
            pending = {(k, f): v for k, f, v in db.execute("SELECT * FROM pending")}
            known = {(k, f): (v, t) for k, f, v, t in db.execute("SELECT * FROM fields")}
            fresh = dict(_fields(records))
            updates, discard = [], []
            times = {}
            for key, (old, edited) in known.items():
                record, field = key
                if key in fresh:
                    continue
                if partial and record.startswith("log:"):
                    continue  # A partially typed Log row can temporarily lose its key.
                if field != "@":
                    discard.append(key)
                elif old is not None:
                    edited = 0 if key in pending and pending[key] is None else stamp
                    updates.append((*key, None, edited))
                    if edited:
                        times[key] = edited
                elif edited:
                    times[key] = edited
            for key, fingerprint in fresh.items():
                saved = known.get(key)
                if saved is None or saved[0] != fingerprint:
                    edited = 0 if fingerprint == pending.get(key) else stamp
                    updates.append((*key, fingerprint, edited))
                    if edited:
                        times[key] = edited
                elif saved[1]:
                    times[key] = saved[1]
            if updates:
                db.executemany("INSERT OR REPLACE INTO fields VALUES(?,?,?,?)", updates)
            if discard:
                db.executemany("DELETE FROM fields WHERE record=? AND field=?", discard)
            if pending:
                db.execute("DELETE FROM pending")
            return times
