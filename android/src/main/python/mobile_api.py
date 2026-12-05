"""Local JSON interface from the Android Activity to Meat Pilot's ODS and scoring code."""
from datetime import datetime, timedelta
from functools import lru_cache
import json
from pathlib import Path
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile

import model
from migrate import migrate_legacy
from trend_stats import describe
from workbook import Workbook


@lru_cache(maxsize=1)
def _open(path):
    return Workbook(path)


def _version(book, requested=None):
    version_id = book.selected_model if requested is None else requested
    for version in book.models:
        if version["id"] == version_id:
            return version
    raise ValueError(f"Unknown model {version_id}.")


def _state(book):
    version = _version(book)
    grade = model.grader(book.catalog, version)
    snapshot = model.snapshot(book.catalog, version, book.observations, book.cutoff)
    return {
        "catalog": book.catalog,
        "models": book.models,
        "selected_model": book.selected_model,
        "cutoff": book.cutoff,
        "observations": [dict(row, grade=grade(row)) for row in book.observations],
        "snapshot": snapshot,
        "timeline": model.timeline(book.catalog, version, book.observations, snapshot["as_of"])
    }


def _metric(book, target):
    for metric in book.catalog:
        if metric["id"] == target or metric["name"] == target or str(metric["id"]) == target:
            return metric
    raise ValueError(f"Unknown measurement {target}.")


def _series(book, version, mode, target, rows, start, end):
    if mode in ("Raw test result", "Test grade"):
        metric = _metric(book, target)
        samples = [row for row in rows if row["id"] == metric["id"]]
        if mode == "Raw test result":
            return [(r["timestamp"], None if r["value"] == "U" else r["value"]) for r in samples]
        if not any(metric["id"] in e["ids"] for e in version["events"]):
            return []
        grade = model.grader(book.catalog, version)
        return [(r["timestamp"], grade(r)) for r in samples]

    history = model.timeline(book.catalog, version, book.observations, end)
    if mode == "Body score":
        return [(r["timestamp"], r["overall"]) for r in history if not start or r["timestamp"] >= start]
    if mode != "Category":
        raise ValueError("Choose Body score, Category, Test grade, or Raw test result.")
    ids = {mid for event in version["events"] if event["group"] == target for mid in event["ids"]}
    sample_times = {row["timestamp"] for row in rows if row["id"] in ids}
    return [(r["timestamp"], r["groups"][target]) for r in history if r["timestamp"] in sample_times]


def _trends(book, data):
    now = datetime.now().replace(microsecond=0)
    end = book.cutoff or model.normalize_timestamp(now)
    days = data.get("days")
    start = None
    if days is not None:
        if type(days) is not int or days <= 0:
            raise ValueError("Choose a positive number of days.")
        start = model.normalize_timestamp(datetime.fromisoformat(end) - timedelta(days=days))
    rows = [r for r in book.observations if r["timestamp"] <= end and (not start or r["timestamp"] >= start)]
    mode, target = data["mode"], data.get("target")
    series = _series(book, _version(book), mode, target, rows, start, end)
    comparison = []
    if data.get("compare") and mode != "Raw test result":
        comparison = _series(book, _version(book, data["compare"]), mode, target, rows, start, end)
    raw = _metric(book, target) if mode == "Raw test result" else None
    units = "seconds" if raw and raw["kind"] == "duration" else raw["unit"] if raw else "points"
    return {
        "primary": series,
        "comparison": comparison,
        "stats": describe([v for _, v in series], bool(raw and raw["direction"] == "lower")),
        "unit": units
    }


def _curve(book, data):
    metric = _metric(book, data["id"])
    version = _version(book, data.get("version"))
    event = next((e for e in version["events"] if metric["id"] in e["ids"]), None)
    if event is None:
        return []
    anchors = {float(raw) for raw, _ in event["knots"] if raw is not None}
    if len(anchors) < 2:
        return []
    lo, hi = min(anchors), max(anchors)
    samples = anchors | {lo + i * (hi - lo) / 90 for i in range(91)}
    if metric["kind"] == "count":
        samples = {round(r) for r in samples}
    grade = model.grader(book.catalog, version)
    return [(raw, grade({"id": metric["id"], "value": raw})) for raw in sorted(samples)]


def _publish(book, bundle):
    if not isinstance(bundle, dict):
        raise ValueError("Choose a model or a model-and-catalog JSON bundle.")
    version = bundle.get("model", bundle)
    additions = bundle.get("catalog", []) if "model" in bundle else []
    if not isinstance(version, dict) or not isinstance(additions, list):
        raise ValueError("The model must be an object and the catalog a list.")
    if any(v["id"] == version.get("id") for v in book.models):
        raise ValueError("This version ID already exists. Give the new version a unique ID.")
    book.import_model(version, additions)
    book.select_model(version["id"])


def _target_ids(mapping):
    if not isinstance(mapping, dict):
        raise ValueError("Targets must pair a measurement ID with a result.")
    result = {}
    for key, value in mapping.items():
        mid = int(key)
        if str(mid) != key or mid < 1:
            raise ValueError("Targets require numeric measurement IDs.")
        result[mid] = value
    return result


def _request(book, method, data):
    if method == "state":
        return _state(book)
    if method == "trends":
        return _trends(book, data)
    if method == "curve":
        return _curve(book, data)
    if method == "changes":
        version = _version(book)
        end_view = book.cutoff or model.normalize_timestamp(datetime.now().replace(microsecond=0))
        eligible = [r for r in book.observations if r["timestamp"] <= end_view]
        report = model.attribution(book.catalog, version, eligible, data["start"], data["end"])
        credit = model.allocations_at_precision(report["rows"], report["delta"])
        for row, amount in zip(report["rows"], credit):
            row["credit"] = amount
        return report
    if method == "sensitivity":
        return model.sensitivity(book.catalog, _version(book), book.observations, book.cutoff,
                                 _target_ids(data.get("targets", {})), _target_ids(data.get("assist_targets", {})))
    if method == "export_model":
        version = _version(book, data.get("id"))
        included = {mid for event in version["events"] for mid in event["ids"]}
        return {"model": version, "catalog": [m for m in book.catalog if m["id"] in included]}
    if method == "validate_model":
        model.validate_version(book.catalog, data["model"])
        return True

    if method == "save":
        book.save_observation(data["record"], original=data.get("original"))
    elif method == "delete":
        book.delete_observation(data["original"])
    elif method == "set_cutoff":
        book.set_cutoff(data["cutoff"])
    elif method == "select_model":
        book.select_model(data["id"])
    elif method == "import_model":
        _publish(book, data["bundle"])
    elif method == "add_tests":
        if not isinstance(data["tests"], list):
            raise ValueError("Supply a list of measurement definitions.")
        book.add_tests(data["tests"])
    else:
        raise ValueError(f"Unknown operation {method}.")
    return _state(book)


def dispatch(path, method, request_json):
    """The Activity serializes requests and writes mutations to the selected document."""
    try:
        data = json.loads(str(request_json))
        if not isinstance(data, dict):
            raise ValueError("The request must be a JSON object.")
        book = _open(str(Path(str(path)).resolve()))
        book.refresh_if_changed()
        result = {"ok": True, "data": _request(book, str(method), data)}
        return json.dumps(result, allow_nan=False, separators=(",", ":"))
    except (ValueError, TypeError, ArithmeticError, OSError, RuntimeError, KeyError, IndexError,
            ExpatError, BadZipFile) as exc:
        return json.dumps({"ok": False, "error": str(exc) or type(exc).__name__})


def migrate_file(source_path, destination_path):
    """Migrate an isolated legacy file to a new ODS and return the observation count."""
    return migrate_legacy(str(source_path), str(destination_path))
