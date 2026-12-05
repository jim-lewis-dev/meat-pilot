"""Offline app saves, direct Calc edits, and a peer materialization get distinct clocks."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import live_calc
import ods_layout as ods
from workbook import Workbook


class EditClockTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name, "training.ods")
        self.book = Workbook(self.path)
        self.row = self.book.save_observation(dict(timestamp="2026-01-01", id=1, value=420))
        self.key = "log:1:" + self.row["timestamp"]
        self.assertFalse(self.book._edit_clock.path.exists())
        self.book.enable_sync_edit_tracking()
        self.assertFalse(self.book.sync_edit_times())

    def external(self, column, value, stamp):
        doc = ods.load_dom(self.path)
        ods.put(ods.tables(doc)["Log"], 7, column, value)
        other = self.path.with_name("external.ods")
        ods.pack(self.path, other, doc)
        os.utime(other, ns=(stamp, stamp))
        other.replace(self.path)

    def edit(self, stamp, **values):
        with patch("workbook.time.time_ns", return_value=stamp):
            book = Workbook(self.path)
            old = book.observations[0]
            book.save_observation(dict(old, **values), old)

    def test_field_clocks_survive_independent_app_processes_and_undo(self):
        self.edit(100, value=410)
        self.edit(200, notes="gym")
        self.edit(300, value=420)
        with patch("workbook.time.time_ns", return_value=9000):
            reopened = Workbook(self.path)
            reopened.enable_sync_edit_tracking()
            self.assertEqual(reopened.sync_edit_times(),
                             {(self.key, "value"): 300, (self.key, "notes"): 200})
        with patch("workbook.time.time_ns", return_value=400):
            reopened.delete_observation(reopened.observations[0])
        self.assertEqual(Workbook(self.path).sync_edit_times(), {(self.key, "@"): 400})

    def test_external_then_app_save_preserves_earlier_external_time(self):
        self.external(3, 412, 1234567890)
        self.edit(2234567890, notes="only the note")
        self.assertEqual(Workbook(self.path).sync_edit_times(),
                         {(self.key, "value"): 1234567890, (self.key, "notes"): 2234567890})

    def test_sync_apply_clears_replaced_clock_and_next_calc_undo_uses_save_time(self):
        self.edit(100, value=400)
        self.edit(200, notes="keep")
        book = Workbook(self.path)
        before = book.sync_records()
        book.apply_sync_records(before, {**before, self.key: dict(before[self.key], value=390)})
        self.assertEqual(book.sync_edit_times(), {(self.key, "notes"): 200})
        self.external(3, 400, 3333333333)
        self.assertEqual(Workbook(self.path).sync_edit_times(),
                         {(self.key, "value"): 3333333333, (self.key, "notes"): 200})

    def test_deleting_and_recreating_a_row_clocks_the_new_fields(self):
        with patch("workbook.time.time_ns", return_value=1000):
            self.book.delete_observation(self.row)
        with patch("workbook.time.time_ns", return_value=2000):
            self.book.save_observation(self.row)
        expected = {(self.key, f): 2000 for f in ("@", "notes", "value", "body_weight", "assistance")}
        self.assertEqual(Workbook(self.path).sync_edit_times(), expected)

    def test_unsaved_calc_correction_gets_first_observation_time(self):
        doc = ods.load_dom(self.path)
        tabs = ods.tables(doc)
        live = live_calc._LiveSheets()
        for name, width in (("Log", 6), ("Catalog", len(ods.CATALOG_KEYS)), ("Models", 100)):
            rows = ods.sheet_rows(tabs[name], 7, width)
            live[name] = [([] if i not in rows else rows[i]) for i in range(1, max(rows) + 1)]
        live["Scorecard"] = [[], [], [], [], ["", self.book.selected_model], ["", ""]]
        live["Log"][6][2] = 399
        live.modified = True
        with patch("workbook.live_calc.live_read", return_value=live):
            with patch("workbook.time.time_ns", return_value=500):
                self.book.reload()
                self.assertEqual(self.book.sync_edit_times(), {(self.key, "value"): 500})
            with patch("workbook.time.time_ns", return_value=8000):
                self.assertEqual(Workbook(self.path).sync_edit_times(), {(self.key, "value"): 500})

    def test_crash_after_peer_ods_save_never_creates_a_fresh_local_receipt(self):
        before = self.book.sync_records()
        new = {**before, self.key: dict(before[self.key], value=389)}
        reload = self.book._reload

        def interrupt(edit_time=None):
            if edit_time == 0:
                raise RuntimeError("interrupted after ODS replacement")
            return reload(edit_time)

        with patch.object(self.book, "_reload", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.book.apply_sync_records(before, new)
        recovered = Workbook(self.path)
        self.assertEqual(recovered.sync_records(), new)
        self.assertFalse(recovered.sync_edit_times())

    def test_stale_shared_form_patches_only_edited_fields_and_can_revive_a_deletion(self):
        source_row = dict(self.row)
        self.edit(1000, notes="changed from the phone")
        before = Workbook(self.path).sync_edit_times()
        with patch("workbook.time.time_ns", return_value=2000):
            saved = self.book.save_observation(dict(source_row, value=415), source_row)
        self.assertEqual(saved["notes"], "changed from the phone")
        self.assertEqual(saved["value"], 415)
        self.assertEqual(self.book.sync_edit_times(), {**before, (self.key, "value"): 2000})

        self.book.delete_observation(source_row)
        self.book.delete_observation(source_row)
        self.assertIsNone(self.book.save_observation(source_row, source_row))
        self.assertFalse(self.book.observations)
        revived = self.book.save_observation(dict(source_row, value=408), source_row)
        self.assertEqual(self.book.observations, [revived])

    def test_stale_shared_form_cannot_overwrite_another_rows_key(self):
        other = self.book.save_observation(dict(self.row, timestamp="2026-02-01"))
        self.edit(1000, notes="phone")
        with self.assertRaisesRegex(ValueError, "already has"):
            self.book.save_observation(dict(self.row, timestamp=other["timestamp"]), self.row)
        self.assertEqual(len(self.book.observations), 2)

    def test_stopping_sharing_restores_normal_form_checks(self):
        self.edit(1000, notes="synced")
        self.book._edit_clock.pause()
        with self.assertRaisesRegex(ValueError, "changed since"):
            self.book.save_observation(dict(self.row, value=420), self.row)
        self.book.enable_sync_edit_tracking()
        self.assertEqual(self.book.save_observation(dict(self.row, value=410), self.row)["notes"], "synced")
