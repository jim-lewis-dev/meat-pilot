from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ods_layout as ods
from peer_clock import digest, encode
from peer_store import PeerStore
from workbook import Workbook


BASE = 2_100_000_000_000_000_000


def at(t):
    return patch("workbook.time.time_ns", return_value=BASE + t)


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
        b.merge(self.a.export())
        self.assertEqual(self.a.book.observations, b.book.observations)
        self.assertEqual(self.a.merge(b.export())["applied"], 0)
        self.assertEqual(b.status()["count"], self.a.status()["count"])

    def test_latest_field_wins_across_reversed_arrival_and_forwarding(self):
        b, c = self.join(), self.join(name="c")
        with at(10):
            self.a.book.save_observation(dict(self.r, value=410), self.r)
        with at(20):
            b.book.save_observation(dict(self.r, value=430), self.r)
        with at(30):
            a_row = self.a.book.observations[0]
            self.a.book.save_observation(dict(a_row, notes="windy"), a_row)
        # Exporting A last must not turn its older value into a fresh edit.
        b_offline = b.export()
        a_offline = self.a.export()
        self.a.merge(b_offline)
        b.merge(a_offline)
        c.merge(b_offline)
        c.merge(a_offline)
        self.assertEqual(c.status()["revision"], self.a.status()["revision"])
        for peer in (self.a, b, c):
            self.assertEqual(peer.book.observations, [dict(self.r, value=430, notes="windy")])
            self.assertEqual(peer.merge(a_offline)["applied"], 0)

    def test_equal_clocks_choose_same_winner_and_subsequent_correction_wins(self):
        b = self.join()
        with at(30):
            self.a.book.save_observation(dict(self.r, value=410), self.r)
            b.book.save_observation(dict(self.r, value=420), self.r)
        a_id, b_id = self.a.status()["device_id"], b.status()["device_id"]
        a_old, b_old = self.a.export(), b.export()
        b.merge(a_old)
        self.a.merge(b_old)
        expected = 410 if a_id > b_id else 420
        self.assertEqual(self.a.book.observations[0]["value"], expected)
        self.assertEqual(b.book.observations, self.a.book.observations)
        # This writer saw both edits even though its clock subsequently went back.
        with at(15):
            b.book.save_observation(dict(self.r, value=450), b.book.observations[0])
        self.a.merge(b.export())
        self.assertEqual(self.a.book.observations[0]["value"], 450)

    def test_deletion_beats_earlier_edit_and_newer_edit_can_restore(self):
        b, c = self.join(), self.join(name="c")
        old = self.a.export()
        with at(10):
            b.book.save_observation(dict(self.r, notes="older correction"), self.r)
        with at(20):
            self.a.book.delete_observation(self.r)
        with at(30):
            c.book.save_observation(dict(self.r, value=500), self.r)
        self.a.merge(b.export())
        b.merge(self.a.export())
        self.assertFalse(b.book.observations)
        self.assertEqual(b.merge(old)["applied"], 0)
        self.a.merge(c.export())
        b.merge(self.a.export())
        c.merge(b.export())
        self.assertEqual(c.book.observations, [dict(self.r, value=500, notes="older correction")])
        self.assertEqual(c.status()["revision"], self.a.status()["revision"])

    def test_return_to_prior_value_is_an_edit(self):
        b = self.join()
        with at(10):
            self.a.book.save_observation(dict(self.r, value=430), self.r)
        with at(20):
            b.book.save_observation(dict(self.r, value=450), self.r)
        with at(30):
            b.book.save_observation(self.r, b.book.observations[0])
        self.a.merge(b.export())
        self.assertEqual(self.a.book.observations, [self.r])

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

    def test_newer_dependency_restores_catalog_for_log_and_converges(self):
        m = dict(self.a.book.catalog[0], id=1000, name="Training mile")
        self.a.book.add_tests([m])
        b = self.join()
        records = self.a.book.sync_records()
        self.a.book.apply_sync_records(records, {k:v for k,v in records.items() if k != "test:1000"})
        self.a.export()
        with at(10):
            b.book.save_observation(dict(self.r, id=1000))
        self.a.merge(b.export())
        b.merge(self.a.export())
        self.assertEqual(self.a.book.sync_records(), b.book.sync_records())
        self.assertIn("test:1000", self.a.book.sync_records())
        self.assertEqual(len(b.book.observations), 2)

    def test_newer_test_deletion_suppresses_an_old_offline_log(self):
        metric = dict(self.a.book.catalog[0], id=1000, name="Training mile")
        self.a.book.add_tests([metric])
        b = self.join()
        with at(10):
            b.book.save_observation(dict(self.r, id=1000))
        stale = b.export()
        records = self.a.book.sync_records()
        self.a.book.apply_sync_records(records, {k: v for k, v in records.items() if k != "test:1000"})
        os.utime(self.a.book.path, ns=(BASE + 20, BASE + 20))
        self.a.merge(stale)
        b.merge(self.a.export())
        self.assertNotIn("test:1000", self.a.book.sync_records())
        self.assertEqual(b.book.observations, [self.r])
        self.assertEqual(self.a.merge(stale)["applied"], 0)

    def test_newest_compatible_assisted_result_preserves_independent_note(self):
        assisted = self.a.book.save_observation(dict(self.r, id=13, value=0, body_weight=230, assistance=100))
        b = self.join()
        with at(10):
            self.a.book.save_observation(dict(assisted, value=1, body_weight=None, assistance=None), assisted)
        with at(20):
            b.book.save_observation(dict(assisted, assistance=80), assisted)
        with at(30):
            row = next(r for r in self.a.book.observations if r["id"] == 13)
            self.a.book.save_observation(dict(row, notes="full lockout"), row)
        self.a.merge(b.export())
        expected = dict(assisted, assistance=80, notes="full lockout")
        self.assertIn(expected, self.a.book.observations)
        b.merge(self.a.export())
        self.assertIn(expected, b.book.observations)

    def test_colliding_catalog_names_use_latest_valid_definition_on_every_peer(self):
        b = self.join()
        metric = dict(self.a.book.catalog[0], name="Extra mile")
        with at(10):
            self.a.book.add_tests([dict(metric, id=1000)])
        with at(20):
            b.book.add_tests([dict(metric, id=1001)])
        b.book.save_observation(run_at(2))
        left, right = self.a.export(), b.export()
        self.a.merge(right)
        b.merge(left)
        records = b.book.sync_records()
        self.assertEqual(records, self.a.book.sync_records())
        self.assertNotIn("test:1000", records)
        self.assertIn("test:1001", records)
        self.assertEqual(len(b.book.observations), 2)

    def test_external_saved_time_beats_discovery_order(self):
        b = self.join()
        with at(20):
            b.book.save_observation(dict(self.r, value=430), self.r)
        doc = ods.load_dom(self.a.book.path)
        ods.put(ods.tables(doc)["Log"], 7, 3, 415)
        tmp = self.root / "earlier.ods"
        ods.pack(self.a.book.path, tmp, doc)
        tmp.replace(self.a.book.path)
        os.utime(self.a.book.path, ns=(BASE + 10, BASE + 10))
        self.a.merge(b.export())
        self.assertEqual(self.a.book.observations[0]["value"], 430)

    def test_legacy_journal_with_unresolved_edits_migrates_deterministically(self):
        # Both old peers know the same DAG but display different sides of its
        # old chooser. Neither edit has a wall-clock stamp recoverable from v1.
        records = self.a.book.sync_records()
        row_key = next(k for k in records if k.startswith("log:"))
        low, high = "a"*32, "b"*32
        def legacy(key, value, parents, device):
            data = dict(key=key, value=value, parents=parents, device=device)
            return dict(data, id=digest(data))
        base = {k: legacy(k, v, [], low) for k, v in records.items()}
        branches = [legacy(row_key, dict(self.r, value=n), [base[row_key]["id"]], d)
                    for n, d in [(432, low), (456, high)]]
        peers = []
        for i, branch in enumerate(branches):
            old = Workbook(self.root/f"old{i}.ods")
            raw = dict(records)
            raw[row_key] = branch["value"]
            old.apply_sync_records(old.sync_records(), raw)
            path = self.root/f"old{i}.sqlite"
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE identity (dataset TEXT, device TEXT)")
                db.execute("INSERT INTO identity VALUES (?,?)", ("c"*32, branch["device"]))
                db.execute("CREATE TABLE revisions (id TEXT, event TEXT)")
                db.executemany("INSERT INTO revisions VALUES (?,?)",
                               [(e["id"], encode(e)) for e in [*base.values(), *branches]])
                db.execute("CREATE TABLE observed (key TEXT, value TEXT, heads TEXT)")
                db.executemany("INSERT INTO observed VALUES (?,?,?)", [
                    (k, encode(v), json.dumps([(branch if k == row_key else base[k])["id"]]))
                    for k, v in raw.items()])
            peers.append(PeerStore(old, path))
        self.assertEqual(peers[0].status()["revision"], peers[1].status()["revision"])
        self.assertEqual(peers[0].book.observations, [dict(self.r, value=456)])
        self.assertEqual(peers[0].book.observations, peers[1].book.observations)
        self.assertEqual(peers[1].merge(peers[0].export())["applied"], 0)
        with self.assertRaisesRegex(ValueError, "Update Meat Pilot"):
            peers[0].merge(dict(format="meat-pilot-peer-1"))
