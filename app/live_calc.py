"""Use the user's open LibreOffice document for edits when it owns the ODS."""

from datetime import datetime, timedelta
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time


class LiveCalcError(RuntimeError):
    pass


_desktop = None
_last_launch = -100.0


def _pipe():
    directory = Path(os.environ.get("XDG_RUNTIME_DIR") or
                     os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "fitness-index"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = directory / "calc-bridge.key"
    if not key.exists():
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as tmp:
            tmp.write(secrets.token_hex(16))
        try:
            try:
                os.link(tmp.name, key)
            except FileExistsError:
                pass
        finally:
            os.unlink(tmp.name)
    token = key.read_text(encoding="ascii").strip()
    if len(token) != 32 or any(c not in "0123456789abcdef" for c in token):
        raise LiveCalcError("The local Calc connection key is invalid.")
    return "pipe,name=fitness_index_" + token


def _launch(*extra):
    executable = shutil.which("libreoffice") or shutil.which("soffice")
    if not executable:
        raise LiveCalcError("Install LibreOffice Calc to open the workbook in Calc.")
    subprocess.Popen([executable, "--nologo", "--accept=" + _pipe() + ";urp;", *extra],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def open_in_calc(path):
    _launch("--calc", str(Path(path).resolve()))


def _connect():
    global _desktop, _last_launch
    try:
        import uno
    except ImportError as exc:
        raise LiveCalcError("An open Calc workbook needs Ubuntu's python3-uno package. "
                            "Use /usr/bin/python3 or save and close this workbook in Calc.") from exc
    if _desktop is not None:
        try:
            _desktop.getComponents()
            return _desktop
        except Exception:
            _desktop = None
    ctx = uno.getComponentContext()
    resolver = ctx.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", ctx)
    endpoint = "uno:" + _pipe() + ";urp;StarOffice.ComponentContext"
    for attempt in range(12):
        try:
            remote = resolver.resolve(endpoint)
            _desktop = remote.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", remote)
            return _desktop
        except Exception:
            if attempt == 0 and time.monotonic() - _last_launch > 8:
                _launch("--nodefault")
                _last_launch = time.monotonic()
            if attempt < 11:
                time.sleep(0.10)
    raise LiveCalcError("Calc has this workbook open but its local connection is unavailable. "
                        "Save and close it in Calc, then use Open in Calc from the app.")


def _document(path):
    global _desktop
    path = Path(path).resolve()
    lock = path.with_name(".~lock." + path.name + "#")
    if _desktop is None and not lock.exists():
        return None
    try:
        desktop = _connect()
        import uno
        iterator = desktop.getComponents().createEnumeration()
        while iterator.hasMoreElements():
            doc = iterator.nextElement()
            url = getattr(doc, "URL", "")
            if url.startswith("file:") and Path(uno.fileUrlToSystemPath(url)).resolve() == path:
                return doc
    except Exception as exc:
        _desktop = None
        if lock.exists():
            if isinstance(exc, LiveCalcError):
                raise
            raise LiveCalcError(f"Could not read the open Calc document: {exc}") from exc
        return None
    if lock.exists():
        raise LiveCalcError("This workbook is locked by a different Calc session. "
                            "Save and close it there, or open it in Calc from this app.")
    return None


def _origin(doc):
    null = doc.getNumberFormatSettings().getPropertyValue("NullDate")
    return datetime(null.Year, null.Month, null.Day)


def _timestamp(days, origin):
    # Calc stores dates as days since its configured epoch, including a fractional day.
    return (origin + timedelta(seconds=round(days * 86400))).strftime("%Y-%m-%d %H:%M:%S")


class _LiveSheets(dict):
    """Cell data and whether the live document contains unsaved changes."""


def live_read(path, sheets=None):
    doc = _document(path)
    if doc is None:
        return None
    try:
        result = _LiveSheets()
        origin = _origin(doc)
        for name in (sheets or ("Log", "Catalog", "Models", "Scorecard")):
            sheet = doc.Sheets.getByName(name)
            if name == "Scorecard":
                # Only its editable model selector is needed to reconstruct a snapshot.
                end_col, end_row = 1, 5
            else:
                # Exclude the Log's derived name/unit columns, which can extend beyond the data.
                width = {"Log": 6, "Catalog": 8, "Models": 100}[name]
                end_col = width - 1
                inputs = sheet.getCellRangeByPosition(0, 0, end_col, sheet.Rows.Count - 1)
                areas = inputs.queryContentCells(1 | 2 | 4 | 16).getRangeAddresses()
                end_row = max((a.EndRow for a in areas), default=0)
                end_col = max((a.EndColumn for a in areas), default=0)
            rows = [list(row) for row in sheet.getCellRangeByPosition(0, 0, end_col, end_row).getDataArray()]
            if name == "Log":
                for row in rows[6:]:
                    if row and isinstance(row[0], (float, int)):
                        row[0] = _timestamp(row[0], origin)
            if name == "Scorecard" and isinstance(rows[5][1], (float, int)):
                rows[5][1] = _timestamp(rows[5][1], origin)
            result[name] = rows
        result.modified = doc.isModified()
        return result
    except Exception as exc:
        raise LiveCalcError(f"Could not read measurements from the open workbook: {exc}") from exc


def live_write(path, changes):
    doc = _document(path)
    if doc is None:
        return False
    if doc.isReadonly():
        raise LiveCalcError("The open Calc document is read-only.")
    original = []
    locked = False
    try:
        origin = _origin(doc)
        doc.lockControllers()
        locked = True
        for sheet, row, col, value in changes:
            cell = doc.Sheets.getByName(sheet).getCellByPosition(col - 1, row - 1)
            original.append((cell, cell.getDataArray(), cell.NumberFormat))
            if value is None or value == "":
                cell.clearContents(1 | 2 | 4 | 16)
            elif (sheet == "Log" and row >= 7 and col == 1) or (sheet == "Scorecard" and row == 6 and col == 2):
                stamp = datetime.fromisoformat(str(value))
                cell.Value = (stamp - origin).total_seconds() / 86400
                formats = doc.NumberFormats
                locale = formats.getByKey(cell.NumberFormat).Locale
                fmt = 'YYYY-MM-DD HH:MM:SS'
                index = formats.queryKey(fmt, locale, True)
                cell.NumberFormat = index if index != -1 else formats.addNew(fmt, locale)
            elif isinstance(value, (float, int)) and not isinstance(value, bool):
                cell.Value = value
            else:
                cell.String = str(value)
        # Release pending Calc chart and display updates before persisting the document.
        doc.unlockControllers()
        locked = False
        doc.store()
    except Exception as exc:
        for cell, data, fmt in reversed(original):
            cell.setDataArray(data)
            cell.NumberFormat = fmt
        raise LiveCalcError(f"Could not save the entry through Calc: {exc}") from exc
    finally:
        if locked:
            doc.unlockControllers()
    return True


def live_save(path):
    doc = _document(path)
    if doc is None:
        return False
    if doc.isReadonly():
        raise LiveCalcError("The open Calc document is read-only.")
    if doc.isModified():
        doc.store()
    return True


def live_replace(path, prepared_path, expected_stamp=None):
    """Reopen the same document only when the workbook structure must change."""
    path, prepared_path = Path(path).resolve(), Path(prepared_path)
    doc = _document(path)
    if doc is None:
        return False
    stat = path.stat()
    if doc.isReadonly() or doc.isModified() or (
            expected_stamp is not None and (stat.st_mtime_ns, stat.st_size) != expected_stamp):
        raise LiveCalcError("The workbook changed while the model was being prepared. Refresh and retry.")
    url, desktop = doc.URL, _desktop
    sheet_name = doc.CurrentController.ActiveSheet.Name
    try:
        doc.close(True)
    except Exception as exc:
        raise LiveCalcError("Finish the active Calc cell edit and retry.") from exc
    try:
        os.replace(prepared_path, path)
    finally:
        try:
            new_doc = desktop.loadComponentFromURL(url, "_blank", 0, ())
            if new_doc and new_doc.Sheets.hasByName(sheet_name):
                new_doc.CurrentController.setActiveSheet(new_doc.Sheets.getByName(sheet_name))
        except Exception:
            open_in_calc(path)
    return True
