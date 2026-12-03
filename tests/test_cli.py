from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

import platforms  # noqa: E402
from fixtures import make_messy_folder, tree  # noqa: E402

TIDY = SKILL / "scripts" / "tidy.py"


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.env = dict(os.environ, TIDY_FOLDER_STATE=str(self.tmp / "state"),
                        TIDY_FOLDER_AGENTS_DIR=str(self.tmp / "agents"),
                        TIDY_FOLDER_NO_NOTIFY="1")
        self.root = self.tmp / "messy"
        make_messy_folder(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rc(self, *args, cwd=None):
        p = subprocess.run([sys.executable, str(TIDY)] + [str(a) for a in args],
                           capture_output=True, text=True, env=self.env, cwd=cwd)
        return p.returncode, p.stdout, p.stderr

    def run_ok(self, *args):
        code, out, err = self.rc(*args)
        self.assertEqual(code, 0, "%s -> %s %s" % (args, out, err))
        return out

    def test_end_to_end(self):
        before = tree(self.root)
        out = self.run_ok("plan", self.root)
        self.assertIn("Will move", out)
        self.assertIn("Needs your attention", out)
        self.assertIn("AuthKey_ABC123.p8", out)
        self.assertNotIn("Since the last run", out)
        pid = re.search(r"^Plan (\S+) for", out, re.M).group(1)
        self.assertEqual(tree(self.root), before)
        self.assertIn("Moved", self.run_ok("apply", pid))
        (self.root / "new.png").write_bytes(b"x")
        self.assertIn("new.png", self.run_ok("changes", self.root))
        self.assertIn("Since the last run", self.run_ok("plan", self.root))
        self.assertIn("restored", self.run_ok("undo", pid, "--dry-run").lower())
        self.assertNotEqual(tree(self.root), before)
        out = self.run_ok("undo", pid)
        self.assertIn("restored", out.lower())
        self.assertEqual(tree(self.root), before | {("new.png", 1)})
        self.assertEqual(self.rc("plan", Path.home())[0], 2)
        self.run_ok("scheduled-run", self.root)
        self.assertEqual(tree(self.root), before | {("new.png", 1)})  # never moves
        sched_args = ("schedule", "add", self.root, "--every", "week", "--weekday", "sun",
                      "--at", "10:00", "--no-load")
        if platforms.SCHEDULES_NOTE:  # Windows, Linux: refused, in plain words, nothing written
            code, _, err = self.rc(*sched_args)
            self.assertEqual(code, 2)
            self.assertIn(platforms.SCHEDULES_NOTE, err)
            self.assertIn("No schedules", self.run_ok("schedule", "list"))
            return
        out = self.run_ok(*sched_args)
        self.assertIn("com.tidy-folder.", out)
        self.assertIn(".plist", out)
        self.assertIn(".log", out)
        self.assertIn("com.tidy-folder.", self.run_ok("schedule", "list"))
        self.run_ok("schedule", "remove", self.root)
        self.assertIn("No schedules", self.run_ok("schedule", "list"))

    def test_history_runs_and_folder_snapshots(self):
        self.assertIn("No runs", self.run_ok("history"))
        pid = re.search(r"^Plan (\S+)", self.run_ok("plan", self.root), re.M).group(1)
        self.run_ok("apply", pid)
        out = self.run_ok("history")
        self.assertIn(pid, out)
        self.assertIn("applied", out)
        out = self.run_ok("history", "--folder", self.root)
        self.assertIn("plan", out)
        self.assertIn("apply", out)

    def test_changes_without_snapshot(self):
        self.assertEqual(self.run_ok("changes", self.root).strip(),
                         "No earlier run recorded for %s." % self.root)

    def test_adjust_and_apply_skip(self):
        pid = re.search(r"^Plan (\S+)", self.run_ok("plan", self.root), re.M).group(1)
        out = self.run_ok("adjust", pid, "--skip", "holiday.jpg", "--to", "notes.md", "Notes")
        self.assertIn("Notes/", out)
        self.assertIn("skipped by you", out)
        self.run_ok("apply", pid)
        self.assertTrue((self.root / "holiday.jpg").exists())
        self.assertTrue((self.root / "Notes" / "notes.md").exists())

    def test_apply_output_has_undo_hint_and_double_apply_fails_cleanly(self):
        pid = re.search(r"^Plan (\S+)", self.run_ok("plan", self.root), re.M).group(1)
        out = self.run_ok("apply", pid)
        self.assertIn("Undo: tidy.py undo %s" % pid, out)
        code, _, err = self.rc("apply", pid)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("error: "))
        self.assertNotIn("Traceback", err)

    def test_apply_latest_is_refused_and_nothing_moves(self):
        before = tree(self.root)
        self.run_ok("plan", self.root)
        code, out, err = self.rc("apply", "latest")
        self.assertEqual(code, 1)
        self.assertIn("apply needs the plan id shown in the plan summary", err)
        self.assertEqual(tree(self.root), before)

    def test_apply_scheduled_plan_is_refused_and_nothing_moves(self):
        before = tree(self.root)
        out = self.run_ok("scheduled-run", self.root)
        pid = re.search(r"plan (\S+)\)", out).group(1)
        code, _, err = self.rc("apply", pid)
        self.assertEqual(code, 1)
        self.assertIn("made by a scheduled check; make a fresh plan first", err)
        self.assertEqual(tree(self.root), before)

    def test_undo_reports_a_locked_file_and_retries_only_it(self):
        if not hasattr(os, "chflags"):
            self.skipTest("no chflags here")
        before = tree(self.root)
        pid = re.search(r"^Plan (\S+)", self.run_ok("plan", self.root), re.M).group(1)
        self.run_ok("apply", pid)
        locked = self.root / "Images" / "holiday.jpg"
        os.chflags(str(locked), stat.UF_IMMUTABLE)
        try:
            out = self.run_ok("undo", pid)
            self.assertIn("Could not put back", out)
            self.assertIn("Images/holiday.jpg", out)
            self.assertNotIn("Every file went back", out)
            self.assertIn("partial", self.run_ok("history"))
        finally:
            os.chflags(str(locked), 0)
        out = self.run_ok("undo", pid)
        self.assertIn("Every file went back", out)
        self.assertEqual(tree(self.root), before)

    def test_exit_codes(self):
        code, _, err = self.rc("apply", "no-such-plan")
        self.assertEqual((code, err.startswith("error: "), "Traceback" in err), (1, True, False))
        self.assertEqual(self.rc("undo")[0], 1)  # nothing to undo
        self.assertEqual(self.rc("plan", self.root, "--by", "decade")[0], 2)
        self.assertEqual(self.rc("plan")[0], 2)
        self.assertEqual(self.rc("plan", self.tmp / "nope")[0], 2)
        code, _, err = self.rc("schedule", "add", self.root, "--every", "week", "--at", "10:00",
                               "--no-load")  # weekday missing
        self.assertEqual((code, err.startswith("error: ")), (2, True))
        code, _, err = self.rc("schedule", "add", self.root, "--every", "day", "--at", "25:99",
                               "--no-load")
        self.assertEqual(code, 2)
        self.assertEqual(self.rc("schedule", "remove", "nothing")[0], 2)
        self.assertEqual(self.rc("scheduled-run", Path.home())[0], 2)

    def test_runs_from_any_cwd(self):
        code, out, _ = self.rc("plan", self.root, cwd="/")
        self.assertEqual(code, 0)
        self.assertIn("Will move", out)

    @unittest.skipIf(platforms.SCHEDULES_NOTE, "schedules are Mac-only for now")
    def test_no_load_does_not_touch_launchctl(self):
        # With --no-load nothing is loaded or kickstarted; a plist file exists afterwards.
        self.run_ok("schedule", "add", self.root, "--every", "day", "--at", "09:00", "--no-load")
        self.assertEqual(len(list((self.tmp / "agents").glob("com.tidy-folder.*.plist"))), 1)


if __name__ == "__main__":
    unittest.main()
