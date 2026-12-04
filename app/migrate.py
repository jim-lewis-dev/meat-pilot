"""One-time migration of the earlier daily fitness log into a new timestamped ODS."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

NS = {
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
}
TABLE = "{" + NS["table"] + "}"
OFFICE = "{" + NS["office"] + "}"
TEXT = "{" + NS["text"] + "}"
FIRST_COLUMN = 4
MAX_COLUMNS = 16384


def _legacy_names():
    catalog = json.loads(Path(__file__).with_name("catalog.json").read_text(encoding="utf-8"))
    return [(metric["name"], metric["unit"]) for metric in catalog[:39]]


def _column_name(number):
    name = ""
    while number:
        number, digit = divmod(number - 1, 26)
        name = chr(65 + digit) + name
    return name


def _input_rows(sheet):
    rows = {}
    start = 1
    for row in sheet.iter(TABLE + "table-row"):
        count = int(row.get(TABLE + "number-rows-repeated", "1"))
        for number in range(start, min(start + count, 51)):
            rows[number] = row
        start += count
        if start > 50:
            break
    return rows


def _values(row):
    result = {}
    pos = 1
    for cell in row:
        if cell.tag not in (TABLE + "table-cell", TABLE + "covered-table-cell"):
            continue
        count = int(cell.get(TABLE + "number-columns-repeated", "1"))
        kind = cell.get(OFFICE + "value-type")
        if kind == "date":
            value = cell.get(OFFICE + "date-value")
        elif kind == "time":
            value = cell.get(OFFICE + "time-value")
        elif kind in ("float", "percentage", "currency"):
            value = cell.get(OFFICE + "value")
        else:
            value = cell.get(OFFICE + "string-value") or " ".join(
                "".join(p.itertext()) for p in cell.findall(TEXT + "p")
            ).strip()
        if value not in (None, ""):
            for col in range(pos, min(pos + count, MAX_COLUMNS + 1)):
                result[col] = (kind, value)
        pos += count
    return result


def _date_value(kind, raw, origin):
    if kind == "float":
        serial = float(raw)
        if not serial.is_integer():
            raise ValueError("The date contains a time of day.")
        return (origin + timedelta(days=int(serial))).isoformat()
    return date.fromisoformat(raw.split("T")[0]).isoformat()


def _number(kind, raw, unit):
    if raw.upper() == "U":
        return "U"
    if kind == "time":
        match = re.fullmatch(
            r"P(?:(\d+)D)?T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?",
            raw
        )
        if unit != "m:ss" or not match or not any(match.groups()):
            raise ValueError("Unexpected duration.")
        return sum(float(x or 0) * scale for x, scale in zip(match.groups(), (86400, 3600, 60, 1)))
    if kind == "float":
        number = float(raw)
        return number * 86400 if unit == "m:ss" else number
    if kind in ("date", "boolean", "percentage", "currency", "error"):
        raise ValueError("Unexpected cell type.")
    return raw


def _read_log(path):
    try:
        with ZipFile(path) as book:
            xml = ET.fromstring(book.read("content.xml"))
    except (BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError("Open a native .ods Fitness Index workbook.") from exc
    sheet = next((s for s in xml.iter(TABLE + "table") if s.get(TABLE + "name") == "Log"), None)
    if sheet is None:
        raise ValueError("This workbook has no Log sheet.")
    rows = {number: _values(row) for number, row in _input_rows(sheet).items()}
    names = _legacy_names()
    for number, (label, unit) in enumerate(names, 9):
        row = rows.get(number, {})
        if row.get(2, ("", ""))[1] != label or row.get(3, ("", ""))[1] != unit:
            raise ValueError(f"Unexpected Log layout at row {number}. Expected {label} ({unit}).")
    null_date = xml.find(".//table:null-date", NS)
    origin = date.fromisoformat(null_date.get(TABLE + "date-value")) if null_date is not None else date(1899, 12, 30)
    dates = {}
    used_dates = set()
    for col, (kind, raw) in rows[8].items():
        if col < FIRST_COLUMN:
            continue
        try:
            day = _date_value(kind, raw, origin)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid test date in {_column_name(col)}8.") from exc
        if day in used_dates:
            raise ValueError(f"The Log has two columns dated {day}. Give each test day one column.")
        dates[col] = day
        used_dates.add(day)
    records = {}
    assistance = defaultdict(dict)
    for number in [*range(9, 48), 49, 50]:
        for col, (kind, raw) in rows.get(number, {}).items():
            if col < FIRST_COLUMN:
                continue
            cell = f"{_column_name(col)}{number}"
            if col not in dates:
                raise ValueError(f"Log cell {cell} contains a result with no date above it.")
            day = dates[col]
            try:
                if number >= 49:
                    assistance[day]["body_weight" if number == 49 else "assistance"] = float(raw)
                else:
                    metric_id = number - 8
                    value = _number(kind, raw, names[metric_id - 1][1])
                    records[day, metric_id] = dict(day=day, id=metric_id, value=value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid measurement in Log cell {cell}.") from exc
    for day, extra in assistance.items():
        entry = records.get((day, 13))
        if entry is None or str(entry["value"]).upper() == "U" or float(entry["value"]) != 0:
            raise ValueError(f"{day} has assistance data without a zero strict pull-up entry.")
        entry.update(extra)
    return list(records.values())


def _sqlite_rows(source):
    uri = source.as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    try:
        fields = {r[1] for r in db.execute("PRAGMA table_info(observations)")}
        if not {"day", "metric_id", "value", "body_weight", "assistance"} <= fields:
            raise ValueError("This is not a version 1.1 Fitness Index database.")
        return [
            {"day": day, "id": i, "value": "U" if value is None else value,
             "body_weight": body_weight, "assistance": assistance}
            for day, i, value, body_weight, assistance in db.execute(
                "SELECT day,metric_id,value,body_weight,assistance FROM observations ORDER BY day,metric_id"
            )
        ]
    finally:
        db.close()


def migrate_legacy(source_path, destination_path):
    """Migrate saved observations, retaining date precision and leaving the original intact."""
    from workbook import Workbook

    source = Path(source_path).expanduser().resolve()
    dest = Path(destination_path).expanduser().resolve()
    if not source.is_file():
        raise ValueError("Select an existing fitness log.")
    if dest.exists() or dest.suffix.lower() != ".ods":
        raise ValueError("Choose an unused .ods filename for the migrated log.")
    with tempfile.TemporaryDirectory(dir=dest.parent) as directory:
        temp = Path(directory)
        suffix = source.suffix.lower()
        if suffix in (".sqlite", ".db", ".sqlite3"):
            try:
                records = _sqlite_rows(source)
            except sqlite3.Error as exc:
                raise ValueError("The selected database could not be read as a Fitness Index log.") from exc
        elif suffix == ".ods":
            records = _read_log(source)
        elif suffix == ".xlsx":
            exe = shutil.which("libreoffice") or shutil.which("soffice")
            if not exe:
                raise ValueError("Open the original workbook in Calc, save it as .ods, and select that file.")
            cmd = [exe, "-env:UserInstallation=" + (temp / "profile").as_uri(),
                   "--headless", "--convert-to", "ods", "--outdir", str(temp), str(source)]
            try:
                completed = subprocess.run(cmd, capture_output=True, timeout=180)
            except subprocess.TimeoutExpired as exc:
                raise ValueError("Calc did not finish converting the original workbook.") from exc
            result = temp / (source.stem + ".ods")
            if completed.returncode or not result.is_file():
                raise ValueError("Calc could not convert this workbook. Save it as .ods and retry.")
            records = _read_log(result)
        else:
            raise ValueError("Select an earlier .ods, .xlsx, .sqlite, .sqlite3, or .db file.")
        for record in records:
            record["timestamp"] = date.fromisoformat(record.pop("day")).isoformat() + " 00:00:00"
        fresh = temp / "migrated-log.ods"
        repo = Workbook(fresh)
        repo.add_many(records)
        # Publish the complete new workbook only if its destination is still unused.
        os.link(fresh, dest)
    return len(records)
