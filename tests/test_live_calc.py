"""A round trip through a real, independently running Calc process on Linux."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main, skipUnless
from unittest.mock import patch
import os
import shutil
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import live_calc
from workbook import Workbook


START = "2025-02-23 09:00:01"
END = "2025-02-23 17:20:05"


def exchange(path):
    # This worker has an outer timeout for blocked UNO calls, including shutdown.
    import uno
    from com.sun.star.connection import NoConnectException

    ctx = uno.getComponentContext()
    resolver = ctx.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", ctx)
    url = "uno:" + live_calc._pipe() + ";urp;StarOffice.ComponentContext"
    deadline = time.monotonic() + 55
    doc = None
    while doc is None and time.monotonic() < deadline:
        try:
            remote = resolver.resolve(url)
        except NoConnectException:
            time.sleep(0.2)
            continue
        desktop = remote.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", remote)
        files = desktop.getComponents().createEnumeration()
        while files.hasMoreElements():
            item = files.nextElement()
            if getattr(item, "URL", "") == uno.systemPathToFileUrl(str(path)):
                doc = item
                break
        if doc is None:
            time.sleep(0.2)
    check = TestCase()
    check.assertIsNotNone(doc, "Calc did not open the isolated workbook within 55 seconds")

    book = Workbook(path)
    book.enable_sync_edit_tracking()
    sheet = doc.Sheets.getByName("Log")
    cell = sheet.getCellByPosition(2, 6)
    check.assertEqual(book.observations[0]["value"], 900)
    changed_after = time.time_ns()
    cell.Value = 820
    check.assertTrue(doc.isModified())
    check.assertTrue(book.refresh_if_changed())
    record = book.observations[0]
    field = ("log:1:" + START, "value")
    observed_at = book.sync_edit_times()[field]
    check.assertTrue(changed_after <= observed_at <= time.time_ns())
    book.refresh_if_changed()
    check.assertEqual(book.sync_edit_times()[field], observed_at)
    check.assertEqual(record["value"], 820, "The app should see the unsaved Calc edit")
    book.save_observation(dict(record, timestamp=END, value=420.25, notes="shared"), original=record)
    check.assertEqual(cell.Value, 420.25, "The already-open Calc cell should reflect the app edit")
    check.assertEqual(sheet.getCellByPosition(0, 6).String, END)
    check.assertEqual(sheet.getCellByPosition(5, 6).String, "shared")
    # Calc can flag a recalculated chart as modified. Verify the actual file
    # before closing the document, so closing cannot supply a missing save.
    saved_copy = path.with_name("saved while open.ods")
    shutil.copyfile(path, saved_copy)
    saved = Workbook(saved_copy).observations
    check.assertEqual([(r["timestamp"], r["value"], r["notes"]) for r in saved],
                      [(END, 420.25, "shared")])
    doc.close(True)


@skipUnless(os.environ.get("MEAT_PILOT_TEST_CALC") == "1", "set MEAT_PILOT_TEST_CALC=1 for native Calc")
class LiveCalcTests(TestCase):
    def test_unsaved_calc_edit_and_persisted_app_edit(self):
        import uno  # Fail explicitly when the opt-in test interpreter lacks python3-uno.

        exe = shutil.which("libreoffice") or shutil.which("soffice")
        self.assertIsNotNone(exe, "Install libreoffice-calc to run the native test")
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            env = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / "config"),
                       XDG_RUNTIME_DIR=str(root / "run"), XDG_CACHE_HOME=str(root / "cache"),
                       XDG_DATA_HOME=str(root / "data"), SAL_USE_VCLPLUGIN="svp")
            env.pop("DISPLAY", None)
            env.pop("WAYLAND_DISPLAY", None)
            Path(env["XDG_RUNTIME_DIR"]).mkdir(mode=0o700)
            path = root / "bridge test.ods"
            with patch.dict(os.environ, env, clear=True):
                book = Workbook(path)
                book.save_observation(dict(timestamp=START, id=1, value=900))
                endpoint = live_calc._pipe() + ";urp;StarOffice.ComponentContext"
            profile = (root / "profile").as_uri()
            office = subprocess.Popen(
                [exe, "-env:UserInstallation=" + profile, "--headless", "--norestore",
                 "--nologo", "--nofirststartwizard", "--accept=" + endpoint, str(path)],
                env=env, start_new_session=True
            )
            try:
                subprocess.run([sys.executable, __file__, "--exchange", str(path)],
                               env=env, check=True, timeout=120)
            finally:
                # Only the process group created for this temporary profile is eligible.
                try:
                    os.killpg(office.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    office.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(office.pid, signal.SIGKILL)
                    office.wait(timeout=5)
            # Read a closed copy so this assertion requires a real on-disk save.
            persisted = root / "on disk.ods"
            shutil.copyfile(path, persisted)
            records = Workbook(persisted).observations
            self.assertEqual(len(records), 1)
            self.assertEqual((records[0]["timestamp"], records[0]["value"], records[0]["notes"]),
                             (END, 420.25, "shared"))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--exchange":
        exchange(Path(sys.argv[2]))
    else:
        main()
