"""Projection examples use the published anchors and an independently recalculated snapshot."""
import json
import sys
import unittest
from pathlib import Path

project = Path(__file__).resolve().parents[1]
source = project / "app" if (project / "app").is_dir() else project
sys.path.insert(0, str(source))
import model


class Projections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = json.loads((source / "catalog.json").read_text())
        cls.version = json.loads((source / "models.json").read_text())[0]
        cls.pull = next(m["id"] for m in cls.catalog if m["name"] == "Strict pull-ups")

    def test_reference_profile_one_rep(self):
        history = []
        for event in self.version["events"]:
            reference = next(raw for raw, score in event["knots"] if score == 500)
            for metric_id in event["ids"]:
                history.append(dict(id=metric_id, timestamp="2025-05-05 18:00:00", value=reference))
        original = [record.copy() for record in history]
        projections = model.sensitivity(self.catalog, self.version, history, "2025-05-06")
        row = next(row for row in projections if row["id"] == self.pull)
        self.assertEqual((row["current"], row["target"]), (3, 4))
        self.assertAlmostEqual(row["test_delta"], 62.5)
        self.assertAlmostEqual(row["category_delta"], 21.62328953550468)
        rescore = model.snapshot(self.catalog, self.version, [
            *history, dict(id=self.pull, timestamp="2025-05-06 00:00:00", value=4)], "2025-05-07")
        self.assertAlmostEqual(row["body_after"], rescore["overall"])
        self.assertEqual(history, original)

    def test_one_machine_increment(self):
        trial = dict(id=self.pull, timestamp="2025-05-05 18:00:00", value=0, body_weight=200, assistance=100)
        projections = model.sensitivity(self.catalog, self.version, [trial], "2025-05-06", assist_targets={self.pull: 85})
        row = next(row for row in projections if row["id"] == self.pull)
        self.assertEqual((row["current"], row["target"]), (0, 0))
        self.assertAlmostEqual(row["before"], 50.0)
        self.assertAlmostEqual(row["after"], 66.125)
        self.assertEqual(trial["assistance"], 100)

if __name__ == "__main__":
    unittest.main()
