"""Deterministic latest-edit-wins projection shared by desktop and Android."""
from collections import defaultdict
import hashlib
import json
import re

import model
import ods_layout as ods
from workbook import FIELDS, Workbook


FORMAT = "meat-pilot-peer-2"
SCHEMA = "workbook:schema"
WHOLE = "@"
LOG_FIELDS = tuple(f for f in FIELDS if f not in ("id", "timestamp"))


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(encode(value).encode("ascii")).hexdigest()


def event(key, value, clocks, device):
    content = dict(key=key, value=value, clocks=clocks, device=device)
    return dict(id=digest(content), **content)


def is_schema(key):
    return key.startswith(("test:", "model:")) or key == "setting:model"


def schema_of(records):
    return {k: v for k, v in records.items() if is_schema(k)}


def fields(key, value):
    if value is not None:
        if key.startswith("log:"):
            return LOG_FIELDS
        if key.startswith("test:"):
            return tuple(k for k in value if k != "id")
    return (WHOLE,)


def differences(key, before, after):
    if before == after:
        return set()
    if before is None or after is None:
        return {WHOLE, *fields(key, after)}
    return {field for field in fields(key, after)
            if field == WHOLE or before[field] != after[field]}


def order(item, field=None):
    clock = max(item["clocks"].values()) if field is None else item["clocks"][field]
    return (*clock, item["device"], item["id"])


def valid_uuid(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{32}", value))


def event_map(payload):
    if not isinstance(payload, dict) or payload.get("format") != FORMAT:
        raise ValueError("Sharing versions differ. Update Meat Pilot on both devices to sync.")
    if not valid_uuid(payload.get("dataset")) or not isinstance(payload.get("events"), list):
        raise ValueError("Invalid synchronization journal.")
    events = {}
    for item in payload["events"]:
        if not isinstance(item, dict) or set(item) != {"key", "value", "clocks", "device", "id"}:
            raise ValueError("Invalid change fields.")
        key, value, clocks = item["key"], item["value"], item["clocks"]
        if not isinstance(key, str) or not (key.startswith(("log:", "test:", "model:"))
                or key in (SCHEMA, "setting:model", "setting:cutoff")):
            raise ValueError("Invalid record key.")
        if not valid_uuid(item["device"]) or not isinstance(clocks, dict) or not clocks:
            raise ValueError("Invalid change metadata.")
        if key == SCHEMA:
            if not isinstance(value, dict) or any(not is_schema(k) for k in value):
                raise ValueError("Invalid scoring schema snapshot.")
            Workbook.validate_sync_records(value)
        if key.startswith(("test:", "log:", "model:")) and value is not None:
            if not isinstance(value, dict):
                raise ValueError("Invalid changed record.")
            record_key = key.split(":", 1)[0] + ":" + str(value.get("id"))
            if key.startswith("test:"):
                if set(value) != set(ods.CATALOG_KEYS):
                    raise ValueError("Invalid changed catalog entry.")
                model.validate_catalog([value])
            if key.startswith("model:") and not isinstance(value.get("events"), list):
                raise ValueError("Invalid changed scoring model.")
            if key.startswith("log:"):
                if set(value) != set(FIELDS):
                    raise ValueError("Invalid changed Log row.")
                record_key += ":" + str(value["timestamp"])
            if record_key != key:
                raise ValueError("Change key disagrees with its value.")
        allowed = {WHOLE, *fields(key, value)}
        if any(field not in allowed or not isinstance(clock, list) or len(clock) != 2
               or any(type(n) is not int or n < 0 for n in clock) for field, clock in clocks.items()):
            raise ValueError("Invalid field clock.")
        if event(key, value, clocks, item["device"]) != item:
            raise ValueError("Invalid change fingerprint.")
        events[item["id"]] = item
    keys = {item["key"] for item in events.values()}
    if SCHEMA not in keys:
        raise ValueError("Missing workbook scoring schema.")
    for item in events.values():
        if item["key"] == SCHEMA and not keys.issuperset(item["value"]):
            raise ValueError("Missing workbook definition history.")
    return events


class History:
    def __init__(self, events):
        self.rows = defaultdict(list)
        self.winners = defaultdict(dict)
        self.last = {}
        self.deleted = {}
        self.living = {}
        for item in events.values():
            self.add(item)

    def add(self, item):
        key = item["key"]
        self.rows[key].append(item)
        for index in (self.last, self.deleted if item["value"] is None else self.living):
            if key not in index or order(index[key]) < order(item):
                index[key] = item
        winners = self.winners[key]
        for field in item["clocks"]:
            if field not in winners or order(winners[field], field) < order(item, field):
                winners[field] = item

    def next_clock(self, key, field, timestamp, structural):
        # A writer can correct a value it has seen even if its physical clock went back.
        candidates = []
        if structural and key in self.last:
            candidates.append(order(self.last[key])[:2])
        if field in self.winners[key]:
            candidates.append(order(self.winners[key][field], field)[:2])
        if key in self.deleted:
            candidates.append(order(self.deleted[key])[:2])
        previous = max(candidates, default=(-1, 0))
        return [timestamp, 0] if timestamp > previous[0] else [previous[0], previous[1] + 1]

    def content(self, key):
        item = self.living.get(key)
        if item is None:
            return None
        value = item["value"]
        if key.startswith(("log:", "test:")):
            value = dict(value)
            for field, winner in self.winners[key].items():
                if field != WHOLE:
                    value[field] = winner["value"][field]
        return value

    def _schema(self, target):
        # A newer model or Log entry can still need a metric deleted on an
        # offline peer. A newer deletion takes its dependent rows out of view.
        selected_key = "model:" + str(target.get("setting:model", ""))
        deletion = self.deleted.get(selected_key)
        selection = self.last.get("setting:model")
        if selected_key not in target and deletion and selection and order(selection) > order(deletion):
            prior = self.content(selected_key)
            if prior is not None:
                target[selected_key] = prior
        for key, value in list(target.items()):
            if key.startswith("log:"):
                ids = [value["id"]]
            elif key.startswith("model:"):
                ids = [mid for group in value["events"] for mid in group["ids"]]
            else:
                continue
            for mid in ids:
                metric = f"test:{mid}"
                deleted = self.deleted.get(metric)
                if metric not in target and deleted and order(self.last[key]) > order(deleted):
                    prior = self.content(metric)
                    if prior is not None:
                        target[metric] = prior
        desired = schema_of(target)
        try:
            Workbook.validate_sync_records(desired)
            return desired
        except (TypeError, KeyError, ValueError):
            pass

        # Concurrent structural changes can collide (e.g. duplicate names).
        # Begin with the newest complete, valid definition. Apply all compatible
        # individual corrections, including ones depending on an earlier pass.
        schema = dict(self.last[SCHEMA]["value"])
        pending = {k for k in desired.keys() | schema.keys() if desired.get(k) != schema.get(k)}
        while pending:
            start = len(pending)
            for key in sorted(pending, key=lambda k: (order(self.last[k]), k), reverse=True):
                candidate = dict(schema)
                if key in desired:
                    candidate[key] = desired[key]
                else:
                    candidate.pop(key, None)
                try:
                    Workbook.validate_sync_records(candidate)
                except (TypeError, KeyError, ValueError):
                    continue
                pending.remove(key)
                schema = candidate
            if start == len(pending):
                break
        return schema

    def project(self):
        target = {k: self.content(k) for k, last in self.last.items()
                  if k != SCHEMA and last["value"] is not None}
        result = self._schema(target)
        if "setting:cutoff" in target:
            result["setting:cutoff"] = target["setting:cutoff"]
        catalog = [v for k, v in result.items() if k.startswith("test:")]
        for key, row in target.items():
            if not key.startswith("log:"):
                continue
            metric = f"test:{row['id']}"
            deleted = self.deleted.get(metric)
            if metric not in result or (deleted and order(deleted) >= order(self.last[key])):
                continue
            try:
                model.normalize_observation(catalog, row)
            except ValueError:
                # Reps, assistance and body weight can be individually valid
                # edits but an invalid combination. Use the newest compatible
                # measurement tuple while preserving its independently edited note.
                measurements = []
                for item in self.rows[key]:
                    if item["value"] is None:
                        continue
                    scores = [order(item, f) for f in ("value", "body_weight", "assistance")
                              if f in item["clocks"]]
                    if scores:
                        measurements.append((max(scores), item))
                for _, candidate in sorted(measurements, key=lambda pair: pair[0], reverse=True):
                    corrected = dict(candidate["value"], notes=row["notes"])
                    try:
                        model.normalize_observation(catalog, corrected)
                    except ValueError:
                        continue
                    result[key] = corrected
                    break
            else:
                result[key] = row
        Workbook.validate_sync_records(result)
        return result
