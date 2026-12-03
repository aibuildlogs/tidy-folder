from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

import runs  # noqa: E402
import schedule  # noqa: E402
import service  # noqa: E402
import snapshots  # noqa: E402
from fixtures import make_messy_folder, tree  # noqa: E402


def mv(name, dest_dir, reason="pdf", dest_name=None):
    return {"name": name, "dest_dir": dest_dir, "dest_name": dest_name or name,
            "reason": reason, "size": 1, "mtime": 1.0}


def fake_plan(moves=(), skipped=(), since=None):
    return {"id": "P1", "target": "/x/Downloads", "moves": list(moves),
            "skipped": list(skipped), "since": since}


class ServiceBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.saved = {k: os.environ.get(k) for k in
                      ("TIDY_FOLDER_STATE", "TIDY_FOLDER_AGENTS_DIR", "TIDY_FOLDER_NO_NOTIFY")}
        os.environ["TIDY_FOLDER_STATE"] = str(self.tmp / "state")
        os.environ["TIDY_FOLDER_AGENTS_DIR"] = str(self.tmp / "agents")
        os.environ["TIDY_FOLDER_NO_NOTIFY"] = "1"
        self.root = self.tmp / "messy"
        make_messy_folder(self.root)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)


class FlowTests(ServiceBase):
    def test_first_plan_has_no_since_and_saves_a_snapshot(self):
        plan = service.make_plan(self.root)
        self.assertIsNone(plan["since"])
        self.assertEqual(snapshots.last_snapshot(self.root)["event"], "plan")
        self.assertNotIn("Since the last run", service.summary_text(plan))
        self.assertEqual(runs.load_plan(plan["id"])["id"], plan["id"])

    def test_second_plan_diffs_against_the_snapshot_taken_before_it(self):
        service.make_plan(self.root)
        (self.root / "new.png").write_bytes(b"x")
        plan = service.make_plan(self.root)
        self.assertEqual(plan["since"]["added"], ["new.png"])
        self.assertEqual(plan["since"]["event"], "plan")
        self.assertIn("Since the last run", service.summary_text(plan))
        self.assertIn("added: new.png", service.summary_text(plan))
        self.assertEqual(runs.load_plan(plan["id"])["since"]["added"], ["new.png"])

    def test_plan_moves_nothing_and_unsafe_target_raises(self):
        before = tree(self.root)
        service.make_plan(self.root)
        self.assertEqual(tree(self.root), before)
        with self.assertRaises(runs.UnsafeTarget):
            service.make_plan(Path.home())

    def test_apply_records_snapshot_and_undo_records_snapshot(self):
        before = tree(self.root)
        plan = service.make_plan(self.root)
        res = service.run_apply(plan["id"])
        self.assertTrue(res["moved"])
        self.assertEqual(snapshots.last_snapshot(self.root)["event"], "apply")
        dry = service.run_undo(plan["id"], dry_run=True)
        self.assertTrue(dry["restored"])
        self.assertEqual(snapshots.last_snapshot(self.root)["event"], "apply")
        service.run_undo(plan["id"])
        self.assertEqual(snapshots.last_snapshot(self.root)["event"], "undo")
        self.assertEqual(tree(self.root), before)

    def test_adjust_saves_the_plan(self):
        plan = service.make_plan(self.root)
        new = service.adjust(plan["id"], skip=["holiday.jpg"])
        self.assertNotIn("holiday.jpg", [m["name"] for m in new["moves"]])
        saved = runs.load_plan(plan["id"])
        self.assertNotIn("holiday.jpg", [m["name"] for m in saved["moves"]])

    def test_changes_saves_nothing_and_none_without_snapshot(self):
        self.assertIsNone(service.changes(self.root))
        service.make_plan(self.root)
        n = len(snapshots.list_snapshots(self.root))
        (self.root / "new.png").write_bytes(b"x")
        self.assertEqual(service.changes(self.root)["added"], ["new.png"])
        self.assertEqual(len(snapshots.list_snapshots(self.root)), n)

    def test_scheduled_check_never_applies_and_notifies_once(self):
        before = tree(self.root)
        boom = mock.Mock(side_effect=AssertionError("apply_plan must never be called"))
        with mock.patch.object(runs, "apply_plan", boom), \
                mock.patch.object(service.runs, "apply_plan", boom), \
                mock.patch.object(schedule, "notify") as notify:
            res = service.scheduled_check(self.root)
        boom.assert_not_called()
        self.assertEqual(tree(self.root), before)
        self.assertGreater(res["moves"], 0)
        self.assertEqual(runs.load_plan(res["plan_id"])["source"], "schedule")
        self.assertEqual(snapshots.last_snapshot(self.root)["event"], "scheduled")
        notify.assert_called_once_with(
            "Tidy Folder", "messy: %d files ready to tidy. Ask Claude to tidy messy."
            % res["moves"])
        # a plan from a scheduled check cannot be applied unseen (A2) ...
        with self.assertRaises(runs.PlanError):
            service.run_apply(res["plan_id"])
        self.assertEqual(tree(self.root), before)
        # ... and positive control: the patch really would catch an apply
        with mock.patch.object(runs, "apply_plan", boom):
            with self.assertRaises(AssertionError):
                runs.apply_plan(runs.load_plan(res["plan_id"]))

    def test_scheduled_check_on_empty_folder_does_not_notify(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        with mock.patch.object(schedule, "notify") as notify:
            res = service.scheduled_check(empty)
        self.assertEqual(res["moves"], 0)
        notify.assert_not_called()


class SummaryTests(unittest.TestCase):
    def test_exact_final_line_and_heading(self):
        text = service.summary_text(fake_plan([mv("a.pdf", "Documents/Bills")]))
        lines = text.splitlines()
        self.assertEqual(lines[0], "Plan P1 for /x/Downloads")
        self.assertEqual(lines[-1], "Nothing has been moved yet. To apply: tidy.py apply P1")

    def test_sections_order_and_omission(self):
        plan = fake_plan(
            [mv("a.png", "Images"), mv("a (2).png", "Images", dest_name="a (3).png")],
            [{"name": "d", "reason": "folder", "attention": False},
             {"name": "id_rsa", "reason": "key file", "attention": True}],
            since={"since": "2026-12-01T09:05:00", "event": "plan", "added": ["z"],
                   "removed": [], "changed": [], "folders_changed": []})
        text = service.summary_text(plan)
        heads = ["Since the last run (1 Dec 2026 09:05, plan): 1 added, 0 removed, 0 changed",
                 "Will move 2 files:", "Renamed to avoid a clash:", "Left in place: 1 folder",
                 "Needs your attention:", "Nothing has been moved yet."]
        idx = [text.index(h) for h in heads]
        self.assertEqual(idx, sorted(idx))
        self.assertIn("  a (2).png -> Images/a (3).png", text)
        self.assertIn("  id_rsa: key file, left in place (ask to move it to "
                      "Keys & Certificates/)", text)
        bare = service.summary_text(fake_plan([mv("a.png", "Images")]))
        for h in ("Since the last run", "Renamed", "Left in place", "Needs your attention"):
            self.assertNotIn(h, bare)

    def test_table_sorted_right_aligned_and_truncated_sample(self):
        moves = [mv("n%d.png" % i, "Images") for i in range(12)] + [mv("a.zip", "Archives")]
        rows = service.summary_text(fake_plan(moves)).splitlines()
        arch = next(r for r in rows if r.startswith("  Archives/"))
        img = next(r for r in rows if r.startswith("  Images/"))
        self.assertLess(rows.index(arch), rows.index(img))
        self.assertTrue(arch.endswith("a.zip"))
        self.assertTrue(img.endswith("n0.png, n1.png, n10.png (+9 more)"))
        # counts are right-aligned: they end in the same column
        self.assertEqual(arch.index("1   a.zip") + 1, img.index("12   ") + 2)

    def test_documents_list_every_file_with_reason_others_do_not(self):
        moves = [mv("b%d.pdf" % i, "Documents/Bills", reason="bill words") for i in range(5)]
        moves += [mv("p%d.png" % i, "Images", reason="image") for i in range(5)]
        text = service.summary_text(fake_plan(moves))
        for i in range(5):
            self.assertIn("      b%d.pdf  (bill words)" % i, text)
        self.assertIn("p0.png, p1.png, p2.png (+2 more)", text)
        self.assertNotIn("p3.png", text)
        self.assertNotIn("p4.png", text)

    def test_full_lists_every_file(self):
        moves = [mv("p%d.png" % i, "Images", reason="image") for i in range(5)]
        text = service.summary_text(fake_plan(moves), full=True)
        for i in range(5):
            self.assertIn("      p%d.png  (image)" % i, text)

    def test_left_in_place_exact_reasons_and_plurals(self):
        reasons = ["folder", "folder", "bundle", "hidden", "hidden", "symlink", "alias",
                   "unfinished download", "not a regular file", "skipped by you"]
        skipped = [{"name": "n%d" % i, "reason": r, "attention": False}
                   for i, r in enumerate(reasons)]
        text = service.summary_text(fake_plan([], skipped))
        self.assertIn("Left in place: 2 folders, 1 bundle, 2 hidden, 1 symlink, 1 alias, "
                      "1 unfinished download, 1 not a regular file, 1 skipped by you", text)

    def test_long_names_truncated_keep_extension(self):
        name = "x" * 100 + ".pdf"
        text = service.summary_text(fake_plan([mv(name, "Images")]))
        self.assertNotIn(name, text)
        self.assertIn("….pdf", text)

    def test_macos_screenshot_space_kept_control_chars_replaced(self):
        # macOS 14+ screenshot names put U+202F (narrow no-break space) before AM/PM.
        # It must stay exact so a name copied from the summary still matches the file.
        shot = "Screenshot 2026-11-23 at 10.56.18 AM.png"
        text = service.summary_text(fake_plan([mv(shot, "Screenshots")]))
        self.assertIn(shot, text)
        self.assertNotIn("?AM", text)
        # Real control and line-separator characters are still neutralised.
        bad = "evil\x1b[31mname x​.png"
        text = service.summary_text(fake_plan([mv(bad, "Images")]))
        self.assertIn("evil?[31mname?x?.png", text)
        self.assertNotIn("\x1b", text)

    def test_no_moves_does_not_say_to_apply(self):
        text = service.summary_text(fake_plan([]))
        self.assertNotIn("tidy.py apply", text)
        self.assertIn("Nothing to move.", text)

    def test_no_changes_since_text(self):
        plan = fake_plan([mv("a.png", "Images")], since={
            "since": "2026-12-01T09:05:00", "event": "apply", "added": [], "removed": [],
            "changed": [], "folders_changed": []})
        self.assertIn("(1 Dec 2026 09:05, apply): no changes", service.summary_text(plan))


class ScheduleFolderTests(ServiceBase):
    def test_practice_folder_cannot_be_scheduled(self):
        demo = runs.state_dir() / "demo" / "x" / "Desktop"
        demo.mkdir(parents=True)
        with mock.patch.object(schedule, "add_schedule") as add:
            with self.assertRaises(runs.PlanError) as cm:
                service.add_schedule_flow(demo, "day", "09:00", load=False)
        self.assertIn("practice folder can't be scheduled", str(cm.exception))
        add.assert_not_called()


class DuplicateSummaryTests(unittest.TestCase):
    def test_identical_files_section(self):
        plan = fake_plan([mv("a.pdf", "Documents/Bills & Invoices"), mv("a (1).pdf", "Documents/Bills & Invoices")])
        plan["duplicates"] = [{"names": ["a (1).pdf", "a.pdf"], "size": 1258291}]
        text = service.summary_text(plan)
        self.assertIn("Identical files (same content; every copy is kept, nothing is deleted):", text)
        self.assertIn("  a (1).pdf = a.pdf  (1.2 MB)", text)
        self.assertLess(text.index("Identical files"), text.index("Nothing has been moved yet"))
        self.assertNotIn("Identical files", service.summary_text(fake_plan([mv("a.pdf", "Images")])))

    def test_human_size(self):
        self.assertEqual(service.human_size(0), "0 bytes")
        self.assertEqual(service.human_size(900), "900 bytes")
        self.assertEqual(service.human_size(1536), "1.5 KB")
        self.assertEqual(service.human_size(44 * 1024), "44 KB")
        self.assertEqual(service.human_size(3 * 1024 ** 3), "3.0 GB")


if __name__ == "__main__":
    unittest.main()
