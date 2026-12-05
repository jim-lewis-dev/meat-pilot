"""Track Meat storage: one native OpenDocument workbook."""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
import json
import os
import shutil
import time

from edit_clock import EditClock
import live_calc
import model
import ods_layout as ods

FIELDS = ("timestamp", "id", "value", "body_weight", "assistance", "notes")
SHEETS = ("Scorecard", "Log", "Catalog", "Models")
FIRST = ods.HEADER + 1
TEMPLATE = Path(__file__).with_name("fitness_template.ods")


def _stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


def _temp(path):
    fh = NamedTemporaryFile(dir=path.parent, prefix=".fitness-", suffix=".ods", delete=False)
    fh.close()
    return Path(fh.name)


@contextmanager
def _write_lock(path):
    # A directory lock serializes independent app processes without a database sidecar.
    if os.name != "posix":
        # Use the Windows named mutex for the absolute workbook path.
        import ctypes
        import hashlib
        from ctypes import wintypes
        dll = ctypes.WinDLL("kernel32", use_last_error=True)
        dll.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        dll.CreateMutexW.restype = wintypes.HANDLE
        dll.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        dll.ReleaseMutex.argtypes = [wintypes.HANDLE]
        dll.CloseHandle.argtypes = [wintypes.HANDLE]
        name = "Local\\FitnessIndex" + hashlib.sha256(os.fsencode(str(path).casefold())).hexdigest()
        handle = dll.CreateMutexW(None, False, name)
        if not handle:
            raise OSError("Could not lock workbook.")
        try:
            if dll.WaitForSingleObject(handle, 10000) not in (0, 0x80):
                raise RuntimeError("The workbook is busy. Retry the edit.")
            try:
                yield
            finally:
                dll.ReleaseMutex(handle)
        finally:
            dll.CloseHandle(handle)
    else:
        import fcntl
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _date(value):
    if isinstance(value, (float, int)):
        value = datetime(1899, 12, 30) + timedelta(seconds=round(86400 * value))
    return model.normalize_timestamp(value)


def _id(value):
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _key(record):
    return record["timestamp"], record["id"]


def _live_rows(sheets, name, width):
    result = {}
    for r, cells in enumerate(sheets[name][FIRST-1:], FIRST):
        values = (list(cells[:width]) + [None] * width)[:width]
        if any(v not in ("", None) for v in values):
            result[r] = values
    return result


class Workbook:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        if self.path.suffix.lower() != ".ods":
            raise ValueError("Select a native .ods workbook.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._edit_clock = EditClock(self.path)
        if not self.path.exists():
            with _write_lock(self.path):
                if not self.path.exists():
                    temp = _temp(self.path)
                    try:
                        shutil.copyfile(TEMPLATE, temp)
                        os.replace(temp, self.path)
                    finally:
                        temp.unlink(missing_ok=True)
        self.reload()

    def _state(self):
        return self.catalog, self.models, self.selected_model, self.cutoff, self._log

    def _read(self, live=None):
        initial = _stamp(self.path)
        widths = dict(Log=6, Catalog=len(ods.CATALOG_KEYS), Models=100)
        if live is None:
            doc = ods.load_dom(self.path)
            tabs = ods.tables(doc)
            if any(name not in tabs for name in SHEETS):
                raise ValueError("Choose a Track Meat workbook or use File > Migrate previous log for an earlier Fitness Index file.")
            raw = {name: ods.sheet_rows(tabs[name], FIRST, width) for name, width in widths.items()}
            selector = ods.get_value(ods.cell(tabs["Scorecard"], 5, 2))
            cutoff = ods.get_value(ods.cell(tabs["Scorecard"], 6, 2))
        else:
            raw = {name: _live_rows(live, name, width) for name, width in widths.items()}
            selector = live["Scorecard"][4][1]
            cutoff = live["Scorecard"][5][1]
        catalog = []
        for r, values in raw["Catalog"].items():
            item = dict(zip(ods.CATALOG_KEYS, values))
            item.update(id=_id(item["id"]), side=item["side"] or "")
            catalog.append(item)
        model.validate_catalog(catalog)
        versions = []
        for r, values in raw["Models"].items():
            try:
                item = json.loads("".join(str(v) for v in values[3:] if v not in ("", None)))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"Models row {r} has an invalid scoring definition.") from exc
            if str(values[0]) != item["id"] or any(v["id"] == item["id"] for v in versions):
                raise ValueError(f"Models row {r} has a duplicate or mismatched version ID.")
            versions.append(model.validate_version(catalog, item))
        if str(selector) not in {v["id"] for v in versions}:
            raise ValueError("Select an existing text version ID in Scorecard B5.")
        cutoff = None if cutoff in ("", None) else _date(cutoff)
        observations = []
        keys = {}
        for r, values in raw["Log"].items():
            if any(v in (None, "") for v in values[:3]):
                continue  # The user may be partway through a new row in Calc.
            record = dict(zip(FIELDS, values))
            try:
                record.update(timestamp=_date(record["timestamp"]), id=_id(record["id"]))
                if isinstance(record["value"], tuple) or (isinstance(record["value"], str) and record["value"].strip().upper() != "U"):
                    raise ValueError("Use numeric results in Calc, including seconds for timed tests, or enter U.")
                record = model.normalize_observation(catalog, record)
            except ValueError as exc:
                raise ValueError(f"Log row {r}: {exc}") from exc
            key = _key(record)
            if key in keys:
                raise ValueError(f"Log rows {keys[key]} and {r} have the same test ID and timestamp. Correct one row in Calc.")
            keys[key] = r
            observations.append(record)
        self.catalog, self.models, self.selected_model = catalog, versions, str(selector)
        self.cutoff, self._log, self._keys = cutoff, raw["Log"], keys
        self._catalog_end = max(raw["Catalog"], default=FIRST-1)
        self._models_end = max(raw["Models"], default=FIRST-1)
        self.observations = sorted(observations, key=_key)
        self._records = {_key(item): item for item in observations}
        self._stamp = initial
        self._was_live = live is not None

    def _observe(self, live, edit_time=None, *, enable=False):
        self._fallback_ns = (time.time_ns() if getattr(live, "modified", False)
                             else self._stamp[0])
        self._sync_times = self._edit_clock.observe(
            self._logical_records(), self._fallback_ns if edit_time is None else edit_time,
            enable=enable, partial=len(self._log) != len(self._records))

    def _reload(self, edit_time=None):
        live = live_calc.live_read(self.path, SHEETS)
        self._read(live)
        self._observe(live, edit_time)

    def reload(self):
        with _write_lock(self.path):
            self._reload()
        return self

    def enable_sync_edit_tracking(self):
        """Start tracking at enrollment; an already-shared workbook keeps its history."""
        with _write_lock(self.path):
            live = live_calc.live_read(self.path, SHEETS)
            self._read(live)
            self._observe(live, None if self._edit_clock.path.exists() else 0, enable=True)

    def sync_fallback_time_ns(self):
        return self._fallback_ns

    def sync_edit_times(self):
        return dict(self._sync_times)

    def refresh_if_changed(self):
        with _write_lock(self.path):
            live = live_calc.live_read(self.path, SHEETS)
            if live is None and not self._was_live and self._stamp == _stamp(self.path):
                return False
            old = self._state()
            self._read(live)
            self._observe(live)
            return old != self._state()

    def _next_row(self):
        r = max(self._log, default=FIRST-1) + 1
        if r > ods.MAX_ROWS:
            raise ValueError("The Log sheet has reached Calc's maximum row count.")
        return r

    def _publish(self, doc, initial, structural=False):
        if _stamp(self.path) != initial:
            raise RuntimeError("The workbook changed while saving. Refresh and retry.")
        tmp = _temp(self.path)
        try:
            ods.clear_grade_caches(doc)
            ods.pack(self.path, tmp, doc)
            shutil.copymode(self.path, tmp)
            with tmp.open("rb") as stream:
                os.fsync(stream.fileno())
            if structural and live_calc.live_replace(self.path, tmp, expected_stamp=initial):
                return
            if _stamp(self.path) != initial or live_calc.live_read(self.path, ["Scorecard"]) is not None:
                raise RuntimeError("The workbook changed while saving. Refresh and retry.")
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def _values(self, changes, *, from_peer=False):
        if not changes:
            return
        if live_calc.live_write(self.path, changes):
            self._reload(0 if from_peer else time.time_ns())
            return
        if self._was_live:
            # Calc may just have closed. Reopen the on-disk state before retrying a mutation.
            raise RuntimeError("Calc closed during this edit. Refresh and retry.")
        initial = self._stamp
        doc = ods.load_dom(self.path)
        tabs = ods.tables(doc)
        edits = defaultdict(dict)
        for name, r, c, val in changes:
            edits[name, r][c] = val
        for name in {name for name, _ in edits}:
            tab = tabs[name]
            existing = ods.children(tab, "table:table-row")
            highest = sum(ods.repeat(tr, "table:number-rows-repeated") for tr in existing)
            date_style = ods.cell(tab, 7, 1).getAttribute("table:style-name") if name == "Log" else None
            for _, r in sorted(k for k in edits if k[0] == name):
                if r == highest + 1:
                    tr = ods.element(tab, "table:table-row")
                    highest = r
                else:
                    tr = ods.row(tab, r, True)
                    highest = max(highest, r)
                def target(c):
                    return ods.by_pos(tr, "table:table-cell", "table:number-columns-repeated", c, True)
                for c, val in sorted(edits[name,r].items()):
                    date = (name == "Log" and c == 1) or (name == "Scorecard" and (r, c) == (6, 2))
                    if date and val:
                        val = datetime.fromisoformat(val)
                    ods.set_value(target(c), val, style=date_style if name == "Log" and c == 1 else None)
                if name == "Log":
                    for c, formula in enumerate(ods.log_formulas(r), 7):
                        item = target(c)
                        if not item.hasAttribute("table:formula") and ods.get_value(item) is None:
                            ods.set_value(item, formula, formula=True)
        self._publish(doc, initial)
        self._reload(0 if from_peer else time.time_ns())

    @staticmethod
    def _row_changes(r, record):
        return [("Log", r, c, record.get(k)) for c, k in enumerate(FIELDS, 1)]

    def _original(self, original):
        old = model.normalize_observation(self.catalog, original) if isinstance(original, dict) else None
        key = _key(old) if old is not None else tuple(original)
        current = self._records.get(key)
        if not self._edit_clock.shared():
            if current is None:
                raise ValueError("The observation no longer exists. Refresh and retry.")
            if old is not None and old != current:
                raise ValueError("This observation changed since it was opened. Refresh and retry.")
        return key, old, current

    def save_observation(self, record, original=None):
        with _write_lock(self.path):
            self._reload()
            item = model.normalize_observation(self.catalog, record)
            key = _key(item)
            if original is not None:
                old_key, old, current = self._original(original)
                if key != old_key and key in self._keys:
                    raise ValueError("Another observation already has this timestamp and test ID.")
                if old is not None and old != current:
                    # The form only owns what its user actually changed while it was open.
                    if item == old:
                        return current
                    if current is not None:
                        changes = {k: v for k, v in item.items() if old[k] != v}
                        merged = dict(current, **changes)
                        try:
                            item = model.normalize_observation(self.catalog, merged)
                        except ValueError:
                            # A pull-up result and its optional pair of assistance fields
                            # must describe one valid attempt even across concurrent edits.
                            for field in ("value", "body_weight", "assistance"):
                                merged[field] = item[field]
                            item = model.normalize_observation(self.catalog, merged)
                r = self._keys[old_key] if current is not None else self._next_row()
            else:
                if key in self._keys:
                    raise ValueError("This timestamp and test ID already exist. Edit the existing observation.")
                r = self._next_row()
            self._values(self._row_changes(r, item))
            return item

    def delete_observation(self, record):
        with _write_lock(self.path):
            self._reload()
            key, _, current = self._original(record)
            if current is not None:
                self._values(self._row_changes(self._keys[key], {}))

    def add_many(self, records):
        with _write_lock(self.path):
            self._reload()
            changes, seen = [], dict(self._records)
            r = self._next_row()
            for rec in records:
                item = model.normalize_observation(self.catalog, rec)
                key = _key(item)
                if key in seen:
                    if item != seen[key]:
                        raise ValueError("Conflicting results in the import for the same timestamp and test ID.")
                    continue
                if r > ods.MAX_ROWS:
                    raise ValueError("The Log sheet has reached Calc's maximum row count.")
                seen[key] = item
                changes.extend(self._row_changes(r, item))
                r += 1
            self._values(changes)
            return len(changes) // len(FIELDS)

    def select_model(self, version_id):
        with _write_lock(self.path):
            self._reload()
            if version_id not in {v["id"] for v in self.models}:
                raise ValueError(f"Unknown scoring version {version_id}.")
            if version_id != self.selected_model:
                self._values([("Scorecard", 5, 2, version_id)])

    def set_cutoff(self, value):
        with _write_lock(self.path):
            self._reload()
            value = None if value in (None, "") else model.normalize_timestamp(value)
            if self.cutoff != value:
                self._values([("Scorecard", 6, 2, value)])

    def _structure(self, additions, version=None):
        with _write_lock(self.path):
            self._reload()
            if live_calc.live_save(self.path):
                self._reload()
            initial = self._stamp
            catalog = list(self.catalog)
            for metric in additions or []:
                by_id = {m["id"]:m for m in catalog}
                if metric["id"] in by_id:
                    if metric != by_id[metric["id"]]:
                        raise ValueError(f"Catalog ID {metric['id']} is already assigned.")
                else:
                    catalog.append(metric)
            model.validate_catalog(catalog)
            existing = False
            if version is not None:
                model.validate_version(catalog, version)
                for stored in self.models:
                    if stored["id"] == version["id"]:
                        if stored != version:
                            raise ValueError("This version ID already exists with different rules. Choose a new version ID.")
                        existing = True
            new = catalog[len(self.catalog):]
            if not new and (version is None or existing):
                return
            doc = ods.load_dom(self.path)
            ods.write_catalog(doc, new, self._catalog_end + 1)
            if version is not None and not existing:
                n = len(self.models) + 1
                names = ods.tables(doc)
                while f"Scores{n}" in names:
                    n += 1
                ods.write_model(doc, version, catalog, self._models_end + 1, f"Scores{n}")
            self._publish(doc, initial, structural=True)
            self._reload(time.time_ns())

    def add_tests(self, catalog_additions):
        self._structure(catalog_additions)

    def import_model(self, version, catalog_additions=None):
        self._structure(catalog_additions, version)

    def sync_records(self):
        """Return the editable, logical workbook contents, independent of Calc row order."""
        if len(self._log) != len(self._records):
            raise ValueError("Finish or clear the partially filled Log row before synchronizing.")
        return self._logical_records()

    def _logical_records(self):
        records = {f"test:{m['id']}": m for m in self.catalog}
        records.update({f"model:{v['id']}": v for v in self.models})
        records.update({f"log:{r['id']}:{r['timestamp']}": r for r in self.observations})
        records["setting:model"] = self.selected_model
        if self.cutoff is not None:
            records["setting:cutoff"] = self.cutoff
        return records

    @staticmethod
    def validate_sync_records(records):
        catalog = [v for k, v in records.items() if k.startswith("test:")]
        versions = [v for k, v in records.items() if k.startswith("model:")]
        model.validate_catalog(catalog)
        for version in versions:
            model.validate_version(catalog, version)
        if records.get("setting:model") not in {v["id"] for v in versions}:
            raise ValueError("The selected scoring model is missing.")
        for key, value in records.items():
            if key.startswith("test:"):
                if key != f"test:{value['id']}" or set(value) != set(ods.CATALOG_KEYS):
                    raise ValueError("Invalid synchronized catalog key or fields.")
            elif key.startswith("model:"):
                if key != f"model:{value['id']}":
                    raise ValueError("Invalid synchronized model key.")
            elif key.startswith("log:"):
                record = model.normalize_observation(catalog, value)
                if key != f"log:{record['id']}:{record['timestamp']}" or record != value:
                    raise ValueError("Invalid synchronized Log row.")
            elif key == "setting:cutoff":
                if model.normalize_timestamp(value) != value:
                    raise ValueError("Invalid synchronized cutoff.")
            elif key != "setting:model":
                raise ValueError("Unknown synchronized workbook record.")

    def apply_sync_records(self, expected, target):
        """Publish one validated logical change set with an optimistic workbook check."""
        self.validate_sync_records(target)
        changed = {k for k in expected.keys() | target.keys() if expected.get(k) != target.get(k)}
        if not changed:
            return
        structural = any(k.startswith(("test:", "model:")) for k in changed)
        with _write_lock(self.path):
            self._reload()
            if structural and live_calc.live_save(self.path):
                self._reload()
            if self.sync_records() != expected:
                raise RuntimeError("The workbook changed during sync. Retry to include the edit.")
            self._edit_clock.prepare_peer(expected, target)
            next_row = max(self._log, default=FIRST-1) + 1
            edits = []
            for key in sorted(changed):
                value = target.get(key)
                if key.startswith("log:"):
                    previous = expected.get(key)
                    if previous:
                        r = self._keys[_key(previous)]
                    else:
                        r = next_row
                        next_row += 1
                    if r > ods.MAX_ROWS:
                        raise ValueError("The Log sheet has reached Calc's maximum row count.")
                    edits.extend(self._row_changes(r, value or {}))
                elif key.startswith("setting:"):
                    edits.append(("Scorecard", 5 if key == "setting:model" else 6, 2, value))
            if not structural:
                self._values(edits, from_peer=True)
                return

            # Rebuild only the calculated sheets affected by a definition change.
            # Keep all other worksheets, drawings, styles and embedded charts in place.
            initial = self._stamp
            doc = ods.load_dom(self.path)
            tabs = ods.tables(doc)
            catalog = [v for k, v in target.items() if k.startswith("test:")]
            test_rows = ods.sheet_rows(tabs["Catalog"], FIRST, len(ods.CATALOG_KEYS))
            tests = {f"test:{int(row[0])}": r for r, row in test_rows.items()}
            next_test = self._catalog_end + 1
            for key in sorted(k for k in changed if k.startswith("test:")):
                r = tests.get(key, next_test)
                if key not in tests:
                    next_test += 1
                if key in target:
                    ods.write_catalog(doc, [target[key]], r)
                else:
                    for c in range(1, len(ods.CATALOG_KEYS) + 1):
                        ods.put(tabs["Catalog"], r, c, None)

            rows = ods.sheet_rows(tabs["Models"], FIRST, 100)
            models = {f"model:{row[0]}": (r, row) for r, row in rows.items()}
            next_model = self._models_end + 1
            new_sheet = 1
            changed_ids = {int(k.split(":", 1)[1]) for k in changed if k.startswith("test:")}
            affected = {k for k in changed if k.startswith("model:")}
            for key, version in target.items():
                if key.startswith("model:") and any(changed_ids.intersection(e["ids"]) for e in version["events"]):
                    affected.add(key)
            for key in sorted(affected):
                if key in models:
                    r, row = models[key]
                    name = row[2]
                    if name not in tabs or name in (*SHEETS, "VersionLayout"):
                        raise ValueError("Invalid score worksheet reference in Models.")
                    tabs[name].parentNode.removeChild(tabs[name])
                    for c in range(1, len(row) + 1):
                        ods.put(tabs["Models"], r, c, None)
                else:
                    while f"Scores{new_sheet}" in tabs:
                        new_sheet += 1
                    name = f"Scores{new_sheet}"
                    new_sheet += 1
                    r = next_model
                    next_model += 1
                if key in target:
                    ods.write_model(doc, target[key], catalog, r, name)
            for tab, r, c, value in edits:
                if value and ((tab == "Log" and c == 1) or (tab == "Scorecard" and r == 6 and c == 2)):
                    value = datetime.fromisoformat(value)
                ods.put(tabs[tab], r, c, value)
                if tab == "Log" and c == 1:
                    for j, formula in enumerate(ods.log_formulas(r), 7):
                        ods.put(tabs[tab], r, j, formula, formula=True)
            self._publish(doc, initial, structural=True)
            self._reload(0)
