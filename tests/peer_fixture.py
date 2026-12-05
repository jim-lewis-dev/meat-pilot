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

PACKAGE = "dev.jimlewis.meatpilot"
BOOK_NAME = "Interop training.ods"
BASELINE = "2026-01-01 08:05:10"
GYM = "2026-01-02 07:21:37"
HOME = "2026-01-02 09:24:12"
BACKGROUND_PHONE = "2026-01-03 07:32:41"
BACKGROUND_HOME = "2026-01-03 09:41:53"


def device(*args):
    # Test-only markers live in the disposable debug app's private directory.
    proc = subprocess.run(["adb", "exec-out", "run-as", PACKAGE, *args],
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
        signal("offline")
        wait_for("gym measurement saved while desktop is unavailable", lambda: reported("gym") == "yes")
        save(path, HOME, 6)
        service = start()
        def matches(expected):
            rows = Workbook(path).observations
            return len(rows) == len(expected) and {r["timestamp"]: r["value"] for r in rows} == expected

        foreground = {BASELINE: 3, GYM: 12, HOME: 6}
        wait_for("desktop to receive phone's offline measurement", lambda: matches(foreground))
        signal("desktop-verified")
        wait_for("phone to stop foreground sync and save a second offline result",
                 lambda: reported("background-ready") == "yes")
        save(path, BACKGROUND_HOME, 9)
        expected = {**foreground, BACKGROUND_HOME: 9}
        if not matches(expected):
            raise AssertionError("The phone edit arrived before the scheduled job ran.")
        # Trigger Android's normal JobService through the OS to avoid waiting for its
        # periodic scheduling window. Only the app's peer protocol exchanges workbook data.
        subprocess.run(["adb", "shell", "cmd", "jobscheduler", "run", "-f", PACKAGE, "4201"],
                       check=True, timeout=15)
        expected[BACKGROUND_PHONE] = 7
        wait_for("the background job to deliver the phone edit to Linux", lambda: matches(expected))
        signal("background-desktop-verified")
        wait_for("phone to verify all five results", lambda: reported("verified") == "yes")
        print("Android and Linux verified all five measurements after both foreground and JobScheduler sync.", flush=True)
    finally:
        service.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    run(parser.parse_args().directory)
