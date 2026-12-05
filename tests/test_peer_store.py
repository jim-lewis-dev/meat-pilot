from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ods_layout as ods
from peer_store import PeerStore
from workbook import Workbook


def run_at(day, value=400):
    return dict(timestamp=f"2026-06-{day:02d} 14:02:03", id=1, value=value, notes="track")


class PeerStoreTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.a = PeerStore(self.root / "a.ods")
        self.r = self.a.book.save_observation(run_at(1))

    def join(self, source=None, name="b"):
        return PeerStore.join(self.root / (name+".ods"), self.root / (name+".sqlite"), (source or self.a).export())

    def test_join_identity_then_merge_disjoint_edits_idempotently(self):
        b = self.join()
        self.assertNotEqual(self.a.status()["device_id"], b.status()["device_id"])
        self.assertEqual(self.a.status()["revision"], b.status()["revision"])
        self.a.book.save_observation(run_at(2))
        b.book.save_observation(run_at(3))
        self.assertEqual(self.a.merge(b.export())["applied"], 1)
        self.assertFalse(b.merge(self.a.export())["conflicts"])
        self.assertEqual(self.a.book.observations, b.book.observations)
        self.assertEqual(self.a.merge(b.export())["applied"], 0)
        self.assertEqual(b.status()["count"], self.a.status()["count"])

    def test_offline_edit_conflict_resolution_and_forwarding(self):
        b = self.join()
        old = b.export()
        self.a.book.save_observation(dict(self.r, value=410), self.r)
        b.book.save_observation(dict(self.r, value=430), self.r)
        conflict, = self.a.merge(b.export())["conflicts"]
        self.assertEqual(self.a.book.observations[0]["value"], 410)
        b.merge(self.a.export())
        self.assertEqual(b.book.observations[0]["value"], 430)
        c = self.join(b, "c")
        self.assertEqual(c.book.observations[0]["value"], 430)
        chosen = next(x["id"] for x in conflict["candidates"] if x["value"]["value"] == 430)
        self.assertFalse(self.a.resolve(conflict["id"], chosen)["conflicts"])
        self.assertEqual(self.a.book.observations[0]["value"], 430)
        b.merge(self.a.export())
        self.assertFalse(c.merge(b.export())["conflicts"])
        self.assertEqual(self.a.merge(old)["revision"], c.status()["revision"])

    def test_delete_versus_edit_and_stale_snapshot_does_not_resurrect(self):
        b = self.join()
        old = self.a.export()
        self.a.book.delete_observation(self.r)
        b.book.save_observation(dict(self.r, notes="corrected"), self.r)
        conflict, = self.a.merge(b.export())["conflicts"]
        self.a.resolve(conflict["id"], "local")
        self.assertFalse(b.merge(self.a.export())["conflicts"])
        self.assertFalse(b.book.observations)
        self.assertEqual(b.merge(old)["applied"], 0)
        self.assertFalse(self.join(b, "c").book.observations)

    def test_external_sheet_cell_edits_and_reopened_journal(self):
        b = self.join()
        doc = ods.load_dom(self.a.book.path)
        ods.put(ods.tables(doc)["Log"], 7, 3, 420.5)
        tmp = self.root / "calc-save.ods"
        ods.pack(self.a.book.path, tmp, doc)
        tmp.replace(self.a.book.path)
        reopened = PeerStore(self.a.book.path)
        self.assertEqual(b.merge(reopened.export())["applied"], 1)
        self.assertEqual(b.book.observations[0]["value"], 420.5)
        self.assertEqual(self.a.status()["revision"], reopened.status()["revision"])

    def test_schema_additions_selected_model_cutoff_and_derived_sheet(self):
        b = self.join()
        version = deepcopy(self.a.book.models[0])
        version.update(id="training", name="Training")
        m = dict(self.a.book.catalog[0], id=1000, name="Training mile")
        version["events"][0]["ids"] = [1000]
        self.a.book.import_model(version, [m])
        self.a.book.select_model("training")
        self.a.book.set_cutoff(self.r["timestamp"])
        self.a.book.save_observation(dict(self.r, id=1000))
        b.merge(self.a.export())
        self.assertEqual(b.book.sync_records(), self.a.book.sync_records())
        self.assertIn("Scores3", ods.tables(ods.load_dom(b.book.path)))
        self.assertEqual(self.join(b,"c").book.sync_records(), b.book.sync_records())

    def test_interrupted_ack_replays_ods_change_without_new_revision(self):
        b = self.join()
        self.a.book.save_observation(run_at(2))
        state = self.a.export()
        real_apply = b.book.apply_sync_records
        def after_save(*args):
            real_apply(*args)
            raise RuntimeError("simulated interrupted acknowledgement")
        with patch.object(b.book, "apply_sync_records", after_save):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                b.merge(state)
        reopened = PeerStore(b.book.path, b.state_path)
        self.assertEqual(reopened.status()["revision"], self.a.status()["revision"])
        self.assertEqual(reopened.book.observations, self.a.book.observations)

    def test_malformed_peer_and_existing_ods_are_preserved(self):
        b = self.join()
        original = self.a.export()
        bad = deepcopy(original)
        bad["events"][0]["value"] = "changed"
        with self.assertRaises(ValueError):
            b.merge(bad)
        with self.assertRaises(FileExistsError):
            PeerStore.join(b.book.path, self.root/"new.sqlite", original)
        self.assertEqual(b.book.sync_records(), self.a.book.sync_records())
        self.assertFalse((self.root/"new.sqlite").exists())

    def test_new_log_versus_offline_test_deletion_surfaces_dependency_conflict(self):
        m = dict(self.a.book.catalog[0], id=1000, name="Training mile")
        self.a.book.add_tests([m])
        b = self.join()
        records = self.a.book.sync_records()
        remaining = {key: value for key, value in records.items() if key != "test:1000"}
        self.a.book.apply_sync_records(records, remaining)
        b.book.save_observation(dict(self.r, id=1000))
        result = self.a.merge(b.export())
        self.assertTrue(result["conflicts"])
        b.merge(self.a.export())
        self.assertTrue(b.status()["conflicts"])
        self.assertFalse(any(item["id"] == 1000 for item in self.a.book.catalog))
        self.assertTrue(any(item["id"] == 1000 for item in b.book.catalog))
        self.assertEqual(len(b.book.observations), 2)
