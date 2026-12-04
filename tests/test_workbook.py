"""Round-trip, immutability and concurrent-edit regression tests for the ODS store."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
import sys
import zipfile

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project / "app" if (project / "app").is_dir() else project))
import ods_layout as ods
from workbook import Workbook


class StoreTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name, "log.ods")
        self.book = Workbook(self.path)
        self.r = dict(timestamp="2026-06-01 14:02:03", id=1, value=420, notes="first\nsecond")

    def test_round_trip_and_optimistic_edits(self):
        saved = self.book.save_observation(self.r)
        other = Workbook(self.path)
        self.assertEqual(other.observations, [saved])
        revised = other.save_observation(dict(saved, value=416.5), saved)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.book.save_observation(dict(saved, value=400), saved)
        self.book.delete_observation(revised)
        self.assertTrue(other.refresh_if_changed())
        self.assertEqual(other.observations, [])

    def test_atomic_import_deduplication_and_graphs(self):
        self.assertEqual(self.book.add_many([self.r,self.r]), 1)
        with zipfile.ZipFile(self.path) as archive:
            chart = archive.read("Object 1/content.xml")
        bad = dict(self.r, value=111)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.book.add_many([dict(self.r, timestamp="2026-07-01"),bad])
        self.assertEqual(before,self.path.read_bytes())
        with zipfile.ZipFile(self.path) as archive:
            self.assertEqual(archive.read("Object 1/content.xml"),chart)

    def test_model_import_new_test_and_history_controls(self):
        v = deepcopy(self.book.models[0])
        v.update(id="trial", name="Trial")
        m = dict(self.book.catalog[0], id=1000, name="Trial mile")
        v["events"][0]["ids"] = [m["id"]]
        self.book.import_model(v,[m]); self.book.import_model(v,[m])
        self.book.select_model("trial"); self.book.set_cutoff("2026-06-01 14:02:03")
        reopened = Workbook(self.path)
        self.assertEqual((reopened.selected_model,reopened.cutoff),("trial",self.r["timestamp"]))
        self.assertEqual(reopened.models[-1], v)
        self.assertEqual(reopened.catalog[-1], m)
        with self.assertRaisesRegex(ValueError, "different rules"):
            reopened.import_model(dict(v, body_power=v["body_power"] + 0.2))
        dom = ods.load_dom(self.path)
        self.assertIn("Scores3", ods.tables(dom))
        self.assertEqual(ods.cell(ods.tables(dom)["Scorecard"],6,2).getAttribute("office:value-type"), "date")


if __name__ == "__main__":
    main()
