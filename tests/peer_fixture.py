"""Linux half of PeerInteropTest. Run in a fresh directory with a disposable adb target.

The phone reaches this loopback listener via the emulator's 10.0.2.2 route.
adb is used for test coordination and the return route through emulator NAT.
Workbook contents travel only through the normal Meat Pilot peer service.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from peer_service import open_service
from workbook import Workbook

PACKAGE = "dev.jimlewis.meatpilot.sync"
BOOK_NAME = "Interop training.ods"
BASELINE = "2026-01-01 08:05:10"
GYM = "2026-01-02 07:21:37"
HOME = "2026-01-02 09:24:12"
SECOND_PHONE = "2026-01-03 07:32:41"
SECOND_HOME = "2026-01-03 09:41:53"


def device(*args):
    # Test-only markers live in the disposable debug app's private directory.
    proc = subprocess.run(["adb", "shell", "-T", "run-as", PACKAGE, *args],
                          capture_output=True, text=True, timeout=8)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def reported(marker):
    return device("cat", "files/interop-" + marker)


def signal(marker):
    subprocess.run(["adb", "shell", "run-as", PACKAGE, "touch", "files/interop-" + marker],
                   check=True, timeout=8)


def wait_for(label, check, seconds=150):
    print("Waiting for " + label, flush=True)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.4)
    raise TimeoutError(label)


def save(path, timestamp, value):
    Workbook(path).save_observation(dict(id=13, timestamp=timestamp, value=value))


def correct(path, timestamp, **fields):
    book = Workbook(path)
    original = next(row for row in book.observations if row["timestamp"] == timestamp)
    book.save_observation({**original, **fields}, original=original)


def run(root):
    root.mkdir(parents=True, exist_ok=True)
    path = root / BOOK_NAME
    if path.exists():
        raise RuntimeError("Use an empty fixture directory.")
    save(path, BASELINE, 3)
    options = dict(host="127.0.0.1", port=47641, discovery=False, interval=2)
    def start():
        return open_service(root / "settings", "Linux interop fixture", **options)

    service = start()
    try:
        service.share(path)
        service.call("pair_open")

        def approve_test_phone():
            pending = service.call("pair_poll")["request"]
            if pending and pending["direction"] == "incoming":
                if reported("proof") == pending["peer_id"] + " " + pending["number"]:
                    service.call("pair_approve", {"request_id": pending["id"]})
                    return True
            return False

        (root / "ready").touch()
        wait_for("the two devices to display matching credentials", approve_test_phone)
        wait_for("phone to verify its first downloaded measurement", lambda: reported("joined") == "yes")
        service.call("pair_close")
        service.close()
        # Both devices will correct BASELINE while disconnected. Order their actual
        # saves across clock domains so the assertions never depend on a lucky tie.
        correct(path, BASELINE, value=4, notes="Desktop note")
        save(path, HOME, 6)
        desktop_saved = time.time_ns() // 1_000_000_000
        wait_for("phone clock to pass the desktop save", lambda: int(device("date", "+%s") or 0) > desktop_saved)
        signal("offline")
        wait_for("gym measurement and later phone correction", lambda: reported("gym") == "yes")
        service = start()
        def matches(expected):
            rows = Workbook(path).observations
            return (len(rows) == len(expected)
                    and {r["timestamp"]: r["value"] for r in rows} == expected
                    and any(r["timestamp"] == BASELINE and r["notes"] == "Desktop note" for r in rows))

        foreground = {BASELINE: 8, GYM: 12, HOME: 6}
        wait_for("desktop to receive phone's offline measurement", lambda: matches(foreground))
        service.close()
        signal("desktop-verified")
        def hidden_time():
            stamp = reported("phone-hidden")
            return int(stamp) if stamp.isdecimal() else None

        phone_saved_ms = wait_for("the phone app to close", hidden_time)
        wait_for("desktop clock to pass the phone save", lambda: time.time_ns() // 1_000_000 > phone_saved_ms)
        correct(path, GYM, value=14)
        save(path, SECOND_HOME, 9)
        service = start()
        # The emulator's adb forward remains in place. A stopped activity must not
        # expose its catalog or upload its pending row when the host comes online.
        phone = reported("proof").split()[0]
        try:
            service.sync_peer(phone)
        except (OSError, ValueError, RuntimeError):
            pass
        else:
            raise AssertionError("The phone synchronized while the app was closed.")
        expected = {**foreground, GYM: 14, SECOND_HOME: 9}
        if not matches(expected):
            raise AssertionError("The closed phone app sent its pending edit.")
        signal("desktop-ready")
        expected[SECOND_PHONE] = 7
        wait_for("the reopened phone to deliver its pending measurement", lambda: matches(expected))
        signal("reopened-verified")
        wait_for("phone to verify all five results", lambda: reported("verified") == "yes")
        print("Android and Linux verified five measurements, independent notes, both latest corrections, and foreground-only sync.", flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    run(parser.parse_args().directory)
