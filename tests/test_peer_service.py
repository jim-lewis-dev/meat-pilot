"""End-to-end checks for the public sharing API, using independent local ODS files."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from peer_service import open_service
from workbook import Workbook


class WorkbookSharingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.desktop = self.start("desktop")
        self.phone = self.start("phone")
        self.host = self.desktop.status()["peer_id"]
        self.phone.call("pair_open")
        self.desktop.call("pair_open")
        self.phone.call("pair_lookup", {"address": self.desktop.status()["address"]})
        req = self.phone.call("pair_request", {"peer_id": self.host})["request"]
        incoming = self.desktop.call("pair_poll")["request"]
        self.assertEqual(req["number"], incoming["number"])
        self.desktop.call("pair_approve", {"request_id": incoming["id"]})
        self.phone.call("pair_poll")
        self.phone.call("pair_close")
        self.desktop.call("pair_close")

    def start(self, name):
        service = open_service(self.folder/name, name, host="127.0.0.1", port=0,
                               interval=3600, discovery=False)
        self.addCleanup(service.close)
        return service

    def test_offline_changes_conflict_resolution_and_stop(self):
        day1, day2 = "2026-01-01 12:00:00", "2026-01-02 12:00:00"
        original = Workbook(self.folder/"Training.ods")
        original.save_observation(dict(id=13, timestamp=day1, value=4))
        shared = self.desktop.share(original.path)
        self.assertEqual([b["id"] for b in self.phone.available()], [shared["id"]])
        local = Workbook(self.phone.join(shared["id"], self.host)["path"])
        self.assertEqual(local.observations[0]["value"], 4)
        self.assertEqual(self.phone.status(local.path)["current"]["pending"], 0)
        local.save_observation(dict(id=13, timestamp=day2, value=8))
        record = dict(local.observations[0])
        local.save_observation(dict(record, value=5), original=record)
        self.assertGreater(self.phone.status(local.path)["current"]["pending"], 0)
        original.save_observation(dict(record, value=6), original=record)
        self.phone.sync_peer(self.host)
        current = self.desktop.status(original.path)["current"]
        self.assertTrue(current["last_sync"])
        self.assertEqual(len(current["conflicts"]), 1)
        conflict = current["conflicts"][0]
        chosen = next(c for c in conflict["candidates"] if c["value"]["value"] == 5)
        self.desktop.call("resolve", dict(id=shared["id"], conflict_id=conflict["id"], choice=chosen["id"]))
        self.phone.sync_peer(self.host)
        self.assertEqual(self.phone.status(local.path)["current"]["conflicts"], [])
        self.assertEqual(original.reload().observations, local.reload().observations)
        self.assertEqual([r["value"] for r in local.observations], [5, 8])
        self.desktop.call("unshare", {"id": shared["id"]})
        with self.assertRaises(ValueError):
            self.phone.node.remote(self.host, "snapshot", {"id": shared["id"]})
        self.assertTrue(original.path.exists())
        self.assertEqual(self.desktop.share(original.path)["id"], shared["id"])

    def test_same_file_name_two_distinct_datasets(self):
        a = Workbook(self.folder/"one"/"Fitness.ods")
        b = Workbook(self.folder/"two"/"Fitness.ods")
        first, second = self.desktop.share(a.path), self.desktop.share(b.path)
        self.assertNotEqual(first["id"], second["id"])
        local_a = self.phone.join(first["id"], self.host)
        local_b = self.phone.join(second["id"], self.host)
        self.assertNotEqual(local_a["path"], local_b["path"])
        self.assertEqual(self.phone.join(first["id"], self.host), local_a)


if __name__ == "__main__":
    unittest.main()
