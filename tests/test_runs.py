from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import unicodedata
import unittest
from datetime import datetime
from unittest import mock
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

import runs  # noqa: E402
from runs import (PlanError, UnsafeTarget, adjust_plan, apply_plan, build_plan,  # noqa: E402
                  check_target, date_subdir, file_date, list_runs, load_plan,
                  safe_rename, save_plan, undo_run, unique_name)
from fixtures import CAN_SYMLINK, make_messy_folder, tree  # noqa: E402


def mktemp(test):
    d = Path(tempfile.mkdtemp()).resolve()
    test.addCleanup(shutil.rmtree, d, True)
    return d


class RunsTestCase(unittest.TestCase):
    def setUp(self):
        old = os.environ.get("TIDY_FOLDER_STATE")
        self.addCleanup(self._restore_env, old)
        self.state = mktemp(self) / "state"
        os.environ["TIDY_FOLDER_STATE"] = str(self.state)
        self.root = mktemp(self) / "Downloads"
        make_messy_folder(self.root)
        self.before = tree(self.root)

    @staticmethod
    def _restore_env(old):
        if old is None:
            os.environ.pop("TIDY_FOLDER_STATE", None)
        else:
            os.environ["TIDY_FOLDER_STATE"] = old

    def names(self, plan):
        return {m["name"] for m in plan["moves"]}

    def log_lines(self, run_id):
        with open(self.state / "runs" / ("%s.jsonl" % run_id), encoding="utf-8") as f:
            return [json.loads(x) for x in f]


class PlanTests(RunsTestCase):
    def test_plan_moves_nothing_and_leaves_keys(self):
        plan = build_plan(self.root)
        self.assertGreaterEqual(self.names(plan), {"holiday.jpg", "scan_001.pdf"})
        self.assertNotIn("AuthKey_ABC123.p8", self.names(plan))
        self.assertTrue(any(s["name"] == "AuthKey_ABC123.p8" and s["attention"]
                            for s in plan["skipped"]))
        self.assertEqual(tree(self.root), self.before)
        self.assertEqual(plan["version"], 1)
        self.assertEqual(plan["target"], str(self.root))

    def test_include_keys(self):
        plan = build_plan(self.root, include_keys=True)
        key = next(m for m in plan["moves"] if m["name"] == "id_rsa")
        self.assertEqual(key["dest_dir"], "Keys & Certificates")

    def test_state_dir_env(self):
        self.assertEqual(runs.state_dir(), self.state)

    def test_clash_with_existing_file_case_insensitive(self):
        (self.root / "Images").mkdir()
        (self.root / "Images" / "Photo.PNG").write_bytes(b"original")
        (self.root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"loose")
        plan = build_plan(self.root)
        move = next(m for m in plan["moves"] if m["name"] == "photo.png")
        self.assertEqual(move["dest_name"], "photo (2).png")
        apply_plan(plan)
        self.assertEqual((self.root / "Images" / "Photo.PNG").read_bytes(), b"original")
        self.assertTrue((self.root / "Images" / "photo (2).png").exists())

    def test_clash_within_plan(self):
        (self.root / "A.png").write_bytes(b"1")
        (self.root / "a.PNG").write_bytes(b"22")
        if len(list(self.root.glob("[aA].[pP][nN][gG]"))) < 2:
            self.skipTest("case-insensitive filesystem cannot hold both names")
        plan = build_plan(self.root)
        dests = sorted(m["dest_name"] for m in plan["moves"] if m["name"].lower() == "a.png")
        self.assertEqual(len(dests), 2)
        self.assertEqual(len({d.lower() for d in dests}), 2)

    def test_unique_name(self):
        d = mktemp(self)
        (d / "x.txt").write_text("a")
        (d / "x (2).txt").write_text("b")
        taken = set()
        self.assertEqual(unique_name(d, "y.txt", taken), "y.txt")
        self.assertEqual(unique_name(d, "y.txt", taken), "y (2).txt")
        self.assertEqual(unique_name(d, "X.TXT", taken), "X (3).TXT")

    def test_date_subdir(self):
        ts = datetime(2026, 11, 3).timestamp()
        self.assertEqual(date_subdir(ts, "month"), "2026/11 Nov")
        self.assertEqual(date_subdir(ts, "year"), "2026")
        self.assertEqual(date_subdir(ts, "none"), "")

    def test_plan_by_month_and_year(self):
        month = date_subdir(file_date(self.root / "holiday.jpg"), "month")
        plan = build_plan(self.root, by="month")
        m = next(m for m in plan["moves"] if m["name"] == "holiday.jpg")
        self.assertEqual(m["dest_dir"], "Images/" + month)
        plan = build_plan(self.root, by="year")
        m = next(m for m in plan["moves"] if m["name"] == "holiday.jpg")
        self.assertEqual(m["dest_dir"], "Images/" + month.split("/")[0])
        apply_plan(plan)
        self.assertTrue((self.root / "Images" / month.split("/")[0] / "holiday.jpg").exists())
        undo_run()
        self.assertEqual(tree(self.root), self.before)
        self.assertFalse((self.root / "Images").exists())

    def test_bad_by(self):
        with self.assertRaises(PlanError):
            build_plan(self.root, by="week")

    def test_save_and_load_plan(self):
        plan = build_plan(self.root)
        path = save_plan(plan)
        self.assertEqual(path.parent, self.state / "plans")
        self.assertEqual(load_plan(plan["id"]), plan)
        self.assertEqual(load_plan("latest"), plan)
        with self.assertRaises(PlanError):
            load_plan("nope")
        with self.assertRaises(PlanError):
            load_plan("../../etc/passwd")

    def test_load_latest_without_plans(self):
        with self.assertRaises(PlanError):
            load_plan("latest")

    def test_unicode_near_clash_is_renamed_not_skipped(self):
        nfd = unicodedata.normalize("NFD", "caf\u00e9.png")
        nfc = unicodedata.normalize("NFC", "caf\u00e9.png")
        self.assertNotEqual(nfd, nfc)
        (self.root / "Images").mkdir()
        (self.root / "Images" / nfd).write_bytes(b"OLD")
        (self.root / nfc).write_bytes(b"NEW")
        plan = build_plan(self.root)
        mv = next(m for m in plan["moves"] if m["name"] == nfc)
        self.assertEqual(mv["dest_name"], "caf\u00e9 (2).png")
        res = apply_plan(plan)
        self.assertEqual([s for s in res["skipped"] if "caf" in s[0]], [])
        self.assertEqual((self.root / "Images" / "caf\u00e9 (2).png").read_bytes(), b"NEW")
        self.assertEqual((self.root / "Images" / nfd).read_bytes(), b"OLD")

    def test_unicode_names_clash_inside_the_plan_too(self):
        d = mktemp(self)
        (d / "x").mkdir()
        taken = set()
        a = unique_name(d / "x", unicodedata.normalize("NFC", "\u00e9t\u00e9.txt"), taken)
        b = unique_name(d / "x", unicodedata.normalize("NFD", "\u00e9t\u00e9.txt"), taken)
        self.assertNotEqual(unicodedata.normalize("NFC", a), unicodedata.normalize("NFC", b))


class AdjustTests(RunsTestCase):
    def test_key_file_becomes_move(self):
        plan = build_plan(self.root)
        new = adjust_plan(plan, to=[("AuthKey_ABC123.p8", "Keys & Certificates")])
        self.assertIn("AuthKey_ABC123.p8", self.names(new))
        self.assertFalse(any(s["name"] == "AuthKey_ABC123.p8" for s in new["skipped"]))
        self.assertNotIn("AuthKey_ABC123.p8", self.names(plan))  # original untouched
        apply_plan(new)
        self.assertTrue((self.root / "Keys & Certificates" / "AuthKey_ABC123.p8").exists())

    def test_retarget_move_and_reresolve(self):
        (self.root / "Work").mkdir()
        (self.root / "Work" / "holiday.jpg").write_bytes(b"x")
        new = adjust_plan(build_plan(self.root), to=[("holiday.jpg", "Work")])
        m = next(m for m in new["moves"] if m["name"] == "holiday.jpg")
        self.assertEqual((m["dest_dir"], m["dest_name"]), ("Work", "holiday (2).jpg"))

    def test_other_skipped_items_refused(self):
        plan = build_plan(self.root)
        for name in ("My Folder", "link.png", "Tool.app", "nonexistent.txt"):
            with self.assertRaises(PlanError):
                adjust_plan(plan, to=[(name, "X")])

    def test_bad_destinations(self):
        plan = build_plan(self.root)
        for dest in ("../x", "/abs", "a/../b", ".hidden", "ok/.sub", ""):
            with self.assertRaises(PlanError, msg=dest):
                adjust_plan(plan, to=[("holiday.jpg", dest)])

    def test_skip(self):
        new = adjust_plan(build_plan(self.root), skip=["holiday.jpg"])
        self.assertNotIn("holiday.jpg", self.names(new))
        self.assertTrue(any(s["name"] == "holiday.jpg" for s in new["skipped"]))
        apply_plan(new)
        self.assertTrue((self.root / "holiday.jpg").exists())
        with self.assertRaises(PlanError):
            adjust_plan(new, skip=["holiday.jpg"])


class ApplyUndoTests(RunsTestCase):
    def test_apply_then_undo_roundtrip(self):
        plan = build_plan(self.root)
        res = apply_plan(plan)
        root = self.root
        self.assertTrue((root / "Images/holiday.jpg").exists())
        self.assertTrue((root / "Documents/Bills & Invoices/scan_001.pdf").exists())
        self.assertTrue((root / "AuthKey_ABC123.p8").exists())
        self.assertTrue((root / "My Folder").is_dir())
        if CAN_SYMLINK:
            self.assertTrue((root / "link.png").is_symlink())
        self.assertEqual(len(res["moved"]), len(plan["moves"]))
        self.assertEqual(res["run_id"], plan["id"])
        undone = undo_run()
        self.assertEqual(tree(root), self.before)
        self.assertFalse((root / "Images").exists())
        self.assertEqual(len(undone["restored"]), len(plan["moves"]))
        self.assertTrue(undone["removed_dirs"])
        if CAN_SYMLINK:
            self.assertTrue((root / "link.png").is_symlink())

    def test_log_order_and_fsync_content(self):
        plan = build_plan(self.root)
        res = apply_plan(plan)
        lines = self.log_lines(res["run_id"])
        self.assertEqual(lines[0]["type"], "run")
        self.assertEqual(lines[-1]["type"], "done")
        seen_dirs = set()
        for ln in lines:
            if ln["type"] == "mkdir":
                self.assertTrue(Path(ln["path"]).parent == self.root
                                or str(Path(ln["path"]).parent) in seen_dirs)
                seen_dirs.add(ln["path"])
        self.assertEqual(len([x for x in lines if x["type"] == "move"]), len(res["moved"]))

    def test_move_logged_before_rename(self):
        seen = {}
        real = runs.safe_rename

        def spy(src, dst):
            lines = self.log_lines(plan["id"])
            seen[str(dst)] = any(x["type"] == "move" and x["dst"] == str(dst) for x in lines)
            real(src, dst)
        plan = build_plan(self.root)
        runs.safe_rename = spy
        self.addCleanup(setattr, runs, "safe_rename", real)
        apply_plan(plan)
        self.assertTrue(seen and all(seen.values()))

    def test_file_created_at_destination_after_plan_is_never_overwritten(self):
        plan = build_plan(self.root)
        (self.root / "Images").mkdir()
        (self.root / "Images" / "holiday.jpg").write_bytes(b"precious")
        (self.root / "Images" / "holiday (2).jpg").write_bytes(b"precious2")
        res = apply_plan(plan)
        self.assertEqual((self.root / "Images" / "holiday.jpg").read_bytes(), b"precious")
        self.assertEqual((self.root / "Images" / "holiday (2).jpg").read_bytes(), b"precious2")
        self.assertTrue((self.root / "Images" / "holiday (3).jpg").exists())
        self.assertIn(str(self.root / "Images" / "holiday (3).jpg"),
                      [d for _, d in res["moved"]])
        undo_run()
        self.assertEqual((self.root / "Images" / "holiday.jpg").read_bytes(), b"precious")
        self.assertTrue((self.root / "Images").is_dir())  # not ours, so stays

    def test_clash_that_appears_mid_rename_retries(self):
        real = runs.safe_rename
        state = {"n": 0}

        def flaky(src, dst):
            if Path(src).name == "holiday.jpg" and state["n"] == 0:
                state["n"] = 1
                Path(dst).write_bytes(b"sneaky")  # appears just before the rename
            real(src, dst)
        runs.safe_rename = flaky
        self.addCleanup(setattr, runs, "safe_rename", real)
        plan = build_plan(self.root)
        res = apply_plan(plan)
        self.assertEqual((self.root / "Images" / "holiday.jpg").read_bytes(), b"sneaky")
        self.assertTrue((self.root / "Images" / "holiday (2).jpg").exists())
        self.assertFalse((self.root / "holiday.jpg").exists())
        self.assertTrue(any(x["type"] == "move-abort" for x in self.log_lines(res["run_id"])))
        undo_run()
        # the sneaky file is not ours and must be left exactly where it is
        self.assertEqual((self.root / "Images" / "holiday.jpg").read_bytes(), b"sneaky")
        self.assertTrue((self.root / "holiday.jpg").exists())

    def test_modified_file_is_skipped(self):
        plan = build_plan(self.root)
        with open(self.root / "holiday.jpg", "ab") as f:
            f.write(b"edited")
        res = apply_plan(plan)
        self.assertIn(["holiday.jpg", "changed since plan"], res["skipped"])
        self.assertTrue((self.root / "holiday.jpg").exists())

    @unittest.skipUnless(CAN_SYMLINK, "symlinks need Developer Mode on Windows")
    def test_missing_and_symlinked_sources_are_skipped(self):
        plan = build_plan(self.root)
        os.unlink(self.root / "holiday.jpg")
        os.unlink(self.root / "clip.mp4")
        os.symlink("notes.md", self.root / "clip.mp4")
        res = apply_plan(plan)
        why = dict(res["skipped"])
        self.assertEqual(why["holiday.jpg"], "missing")
        self.assertEqual(why["clip.mp4"], "symlink")
        self.assertTrue((self.root / "clip.mp4").is_symlink())

    def test_file_blocking_a_category_folder(self):
        plan = build_plan(self.root)
        (self.root / "Images").write_text("I am a file")
        res = apply_plan(plan)
        self.assertEqual((self.root / "Images").read_text(), "I am a file")
        self.assertTrue(any(n == "holiday.jpg" for n, _ in res["skipped"]))

    def test_rerun_moves_only_new_files(self):
        apply_plan(build_plan(self.root))
        (self.root / "holiday2.jpg").write_bytes(b"\x89PNG\r\n\x1a\n" + b"new")
        plan = build_plan(self.root)
        self.assertEqual(self.names(plan), {"holiday2.jpg"})
        reasons = {s["name"]: s["reason"] for s in plan["skipped"]}
        self.assertEqual(reasons["Images"], "folder")
        self.assertEqual(reasons["Documents"], "folder")
        res = apply_plan(plan)
        self.assertEqual(res["created_dirs"], [])
        self.assertTrue((self.root / "Images" / "holiday2.jpg").exists())

    def test_undo_after_user_changes(self):
        plan = build_plan(self.root)
        apply_plan(plan)
        os.unlink(self.root / "Images" / "holiday.jpg")
        (self.root / "scan_001.pdf").write_bytes(b"new scan")
        res = undo_run()
        self.assertTrue(any(p.endswith("holiday.jpg") for p in res["missing"]))
        self.assertTrue((self.root / "scan_001 (restored).pdf").exists())
        self.assertEqual((self.root / "scan_001.pdf").read_bytes(), b"new scan")
        self.assertTrue(any(b.endswith("scan_001 (restored).pdf") for _, b in res["renamed"]))

    def test_undo_restored_name_taken(self):
        apply_plan(build_plan(self.root))
        (self.root / "scan_001.pdf").write_bytes(b"a")
        (self.root / "scan_001 (restored).pdf").write_bytes(b"b")
        undo_run()
        self.assertEqual((self.root / "scan_001.pdf").read_bytes(), b"a")
        self.assertEqual((self.root / "scan_001 (restored).pdf").read_bytes(), b"b")
        self.assertTrue((self.root / "scan_001 (restored 2).pdf").exists())

    def test_undo_keeps_preexisting_folder_removes_created(self):
        (self.root / "Images").mkdir()
        apply_plan(build_plan(self.root))
        res = undo_run()
        self.assertTrue((self.root / "Images").is_dir())
        self.assertFalse((self.root / "Screenshots").exists())
        self.assertIn(str(self.root / "Screenshots"), res["removed_dirs"])
        self.assertNotIn(str(self.root / "Images"), res["removed_dirs"])

    def test_undo_removes_dir_holding_only_ds_store_but_not_other_files(self):
        apply_plan(build_plan(self.root))
        (self.root / "Screenshots" / ".DS_Store").write_bytes(b"x")
        (self.root / "Videos" / "mine.txt").write_text("keep me")
        undo_run()
        self.assertFalse((self.root / "Screenshots").exists())
        self.assertEqual((self.root / "Videos" / "mine.txt").read_text(), "keep me")

    def test_dry_run_changes_nothing_and_matches_real(self):
        apply_plan(build_plan(self.root))
        (self.root / "scan_001.pdf").write_bytes(b"new")
        os.unlink(self.root / "Images" / "holiday.jpg")
        snapshot = tree(self.root)
        dirs = {p for p in self.root.rglob("*") if p.is_dir()}
        dry = undo_run(dry_run=True)
        self.assertEqual(tree(self.root), snapshot)
        self.assertEqual({p for p in self.root.rglob("*") if p.is_dir()}, dirs)
        self.assertEqual(list_runs()[0]["status"], "applied")
        real = undo_run()
        self.assertEqual(dry, real)

    def test_apply_twice_and_undo_twice(self):
        plan = build_plan(self.root)
        res = apply_plan(plan)
        with self.assertRaises(PlanError):
            apply_plan(plan)
        undo_run()
        with self.assertRaises(PlanError):
            undo_run()
        with self.assertRaises(PlanError):
            undo_run(res["run_id"])
        with self.assertRaises(PlanError):
            undo_run("no-such-run")

    def test_crash_mid_run_is_partial_and_undoable(self):
        real = runs.safe_rename
        count = {"n": 0}

        def crash(src, dst):
            count["n"] += 1
            if count["n"] == 4:
                raise KeyboardInterrupt
            real(src, dst)
        runs.safe_rename = crash
        self.addCleanup(setattr, runs, "safe_rename", real)
        plan = build_plan(self.root)
        with self.assertRaises(KeyboardInterrupt):
            apply_plan(plan)
        runs.safe_rename = real
        self.assertEqual(list_runs()[0]["status"], "partial")
        res = undo_run()
        self.assertEqual(tree(self.root), self.before)
        self.assertEqual(len(res["restored"]), 3)
        self.assertEqual(list_runs()[0]["status"], "undone")

    def test_truncated_log_line_is_ignored(self):
        res = apply_plan(build_plan(self.root))
        with open(self.state / "runs" / ("%s.jsonl" % res["run_id"]), "a") as f:
            f.write('{"type": "mo')
        undo_run()
        self.assertEqual(tree(self.root), self.before)

    def test_list_runs(self):
        self.assertEqual(list_runs(), [])
        p1 = build_plan(self.root)
        r1 = apply_plan(p1)
        info = list_runs()[0]
        self.assertEqual((info["run_id"], info["target"], info["moved"], info["status"]),
                         (r1["run_id"], str(self.root), len(r1["moved"]), "applied"))
        self.assertTrue(info["applied_at"])
        undo_run()
        self.assertEqual(list_runs()[0]["status"], "undone")
        (self.root / "late.jpg").write_bytes(b"\x89PNG\r\n\x1a\nzz")
        r2 = apply_plan(build_plan(self.root))
        runs_ = list_runs()
        self.assertEqual([r["run_id"] for r in runs_], [r2["run_id"], r1["run_id"]])
        self.assertEqual(undo_run()["run_id"], r2["run_id"])

    def test_apply_refuses_unsafe_target_and_bad_entries(self):
        plan = build_plan(self.root)
        plan["moves"][0]["dest_dir"] = "../escape"
        plan["moves"][1]["dest_name"] = "../x"
        res = apply_plan(plan)
        self.assertEqual(sum(1 for _, w in res["skipped"] if w == "invalid plan entry"), 2)
        self.assertFalse((self.root.parent / "escape").exists())
        plan2 = build_plan(self.root)
        plan2["target"] = str(self.root / "repo")
        with self.assertRaises(UnsafeTarget):
            apply_plan(plan2)


class UndoFailureTests(RunsTestCase):
    def setUp(self):
        super().setUp()
        self.locked = None
        self.addCleanup(self._unlock)

    def _unlock(self):
        if self.locked is not None and os.path.lexists(self.locked):
            os.chflags(self.locked, 0)

    def _lock(self, path):
        if not hasattr(os, "chflags") or not hasattr(stat, "UF_IMMUTABLE"):
            self.skipTest("no chflags here")
        self.locked = str(path)
        os.chflags(self.locked, stat.UF_IMMUTABLE)

    def test_locked_file_is_reported_and_the_rest_restored(self):
        plan = build_plan(self.root)
        apply_plan(plan)
        locked = self.root / "Images" / "holiday.jpg"
        self._lock(locked)
        res = undo_run()
        self.assertEqual([f["path"] for f in res["failed"]], [str(locked)])
        self.assertTrue(res["failed"][0]["error"])
        self.assertEqual(len(res["restored"]), len(plan["moves"]) - 1)
        self.assertTrue(locked.exists())
        self.assertFalse((self.root / "holiday.jpg").exists())
        self.assertEqual(list_runs()[0]["status"], "partial")
        self.assertNotIn("undone", [x["type"] for x in self.log_lines(plan["id"])])
        # the folder holding the locked file is kept, the rest are gone
        self.assertTrue((self.root / "Images").is_dir())
        self.assertFalse((self.root / "Videos").exists())
        os.chflags(locked, 0)
        res2 = undo_run()
        self.assertEqual(res2["failed"], [])
        self.assertEqual([r[1] for r in res2["restored"]], [str(self.root / "holiday.jpg")])
        self.assertEqual(list_runs()[0]["status"], "undone")
        self.assertEqual(tree(self.root), self.before)

    def test_all_retries_exhausted_is_failed_not_dropped(self):
        plan = build_plan(self.root)
        apply_plan(plan)
        (self.root / "holiday.jpg").write_text("a new file in the way")
        real = runs._restored_name
        taken_names = []

        def clashing(parent, name, taken):
            n = real(parent, name, taken)
            taken_names.append(n)
            return n
        real_undo = runs._undo_move

        def fake_undo(log, frm, to, dry_run):
            if frm.name == "holiday.jpg":
                return False  # every attempt finds the new name taken
            return real_undo(log, frm, to, dry_run)
        runs._undo_move = fake_undo
        self.addCleanup(setattr, runs, "_undo_move", real_undo)
        res = undo_run()
        self.assertEqual([f["path"] for f in res["failed"]],
                         [str(self.root / "Images" / "holiday.jpg")])
        self.assertEqual(list_runs()[0]["status"], "partial")

    def test_folder_that_cannot_be_removed_is_kept_not_failed(self):
        plan = build_plan(self.root)
        apply_plan(plan)
        real = os.rmdir

        def deny(path, *a, **k):
            if str(path).endswith("Videos"):
                raise PermissionError(1, "Operation not permitted")
            return real(path, *a, **k)
        runs.os.rmdir = deny
        self.addCleanup(setattr, runs.os, "rmdir", real)
        res = undo_run()
        self.assertEqual(res["failed"], [])
        self.assertIn(str(self.root / "Videos"), res["kept_dirs"])
        self.assertEqual(list_runs()[0]["status"], "undone")


class SafetyTests(RunsTestCase):
    def test_check_target(self):
        for bad in (Path.home(), "/", self.root / "repo", self.root / "nope", "/etc",
                    "/usr/local", "/System/Library", "/Applications"):
            with self.assertRaises(UnsafeTarget, msg=str(bad)):
                check_target(bad)
        proj = self.root / "proj"
        (proj / "sub").mkdir(parents=True)
        (proj / "package.json").write_text("{}")
        for bad in (proj, proj / "sub"):
            with self.assertRaises(UnsafeTarget):
                check_target(bad)
        (self.root / "App.xcodeproj").mkdir()
        with self.assertRaises(UnsafeTarget):
            check_target(self.root)
        shutil.rmtree(self.root / "App.xcodeproj")
        (self.root / "repo" / "deep").mkdir()
        with self.assertRaises(UnsafeTarget):  # ancestor holds .git
            check_target(self.root / "repo" / "deep")
        self.state.mkdir(parents=True)
        with self.assertRaises(UnsafeTarget):
            check_target(self.state)
        (self.root / "plain.txt").write_text("x")
        with self.assertRaises(UnsafeTarget):
            check_target(self.root / "plain.txt")
        self.assertEqual(check_target(self.root), self.root)
        self.assertEqual(check_target(str(self.root) + "/"), self.root)

    def test_hidden_config_folders_under_home_are_refused(self):
        home = mktemp(self)
        old = os.environ.get("HOME")
        os.environ["HOME"] = str(home)
        self.addCleanup(self._restore_home, old)
        patched = mock.patch.object(Path, "home", return_value=home)  # Windows reads USERPROFILE
        patched.start()
        self.addCleanup(patched.stop)
        for rel in (".ssh", ".config/x", ".claude/skills", "Documents/.hidden/deep"):
            (home / rel).mkdir(parents=True)
            with self.assertRaises(UnsafeTarget, msg=rel) as cm:
                check_target(home / rel)
            self.assertIn("hidden settings folder", str(cm.exception))
        (home / "Downloads").mkdir()
        self.assertEqual(check_target(home / "Downloads"), home / "Downloads")
        # the practice folder lives under a hidden folder in real use and stays allowed
        os.environ["TIDY_FOLDER_STATE"] = str(home / ".claude" / "tidy-folder")
        demo_dir = home / ".claude" / "tidy-folder" / "demo" / "x" / "Desktop"
        demo_dir.mkdir(parents=True)
        self.assertEqual(check_target(demo_dir), demo_dir)

    @staticmethod
    def _restore_home(old):
        if old is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old

    def test_safe_rename_never_replaces(self):
        d = mktemp(self)
        (d / "a").write_text("A")
        (d / "b").write_text("B")
        with self.assertRaises(FileExistsError):
            safe_rename(d / "a", d / "b")
        self.assertEqual((d / "a").read_text(), "A")
        self.assertEqual((d / "b").read_text(), "B")
        safe_rename(d / "a", d / "c")
        self.assertEqual((d / "c").read_text(), "A")
        self.assertFalse((d / "a").exists())

    def test_safe_rename_case_variant_is_a_clash(self):
        d = mktemp(self)
        (d / "x.txt").write_text("X")
        (d / "y.txt").write_text("Y")
        if not (d / "X.TXT").exists():
            self.skipTest("case-sensitive filesystem")
        with self.assertRaises(FileExistsError):
            safe_rename(d / "y.txt", d / "X.TXT")
        self.assertEqual((d / "x.txt").read_text(), "X")

    def test_fallback_rename_never_replaces(self):
        d = mktemp(self)
        (d / "a").write_text("A")
        (d / "b").write_text("B")
        with self.assertRaises(FileExistsError):
            runs._fallback_rename(d / "a", d / "b")
        self.assertEqual((d / "a").read_text(), "A")
        self.assertEqual((d / "b").read_text(), "B")
        runs._fallback_rename(d / "a", d / "c")
        self.assertEqual((d / "c").read_text(), "A")
        self.assertFalse((d / "a").exists())

    def test_fallback_when_link_not_supported(self):
        d = mktemp(self)
        (d / "a").write_text("A")
        (d / "b").write_text("B")
        real = os.link

        def nolink(*a, **k):
            raise PermissionError(1, "Operation not permitted")
        os.link = nolink
        self.addCleanup(setattr, os, "link", real)
        with self.assertRaises(FileExistsError):
            runs._fallback_rename(d / "a", d / "b")
        runs._fallback_rename(d / "a", d / "c")
        self.assertEqual((d / "c").read_text(), "A")
        self.assertEqual((d / "b").read_text(), "B")


class DuplicateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        env = mock.patch.dict(os.environ, {"TIDY_FOLDER_STATE": str(self.root / "state")})
        env.start()
        self.addCleanup(env.stop)
        self.folder = self.root / "messy"
        self.folder.mkdir()

    def put(self, name, data):
        (self.folder / name).write_bytes(data)

    def test_identical_files_are_listed_and_both_still_move(self):
        self.put("a.pdf", b"%PDF same" * 100)
        self.put("b.pdf", b"%PDF same" * 100)
        self.put("c.pdf", b"%PDF diff" * 100)       # same size, different content
        self.put("d.png", b"\x89PNG" + b"x" * 40)
        self.put("e.png", b"\x89PNG" + b"x" * 40)
        self.put("x.txt", b"")                     # empty files are not duplicates
        self.put("y.txt", b"")
        plan = build_plan(self.folder)
        self.assertEqual(plan["duplicates"], [
            {"names": ["a.pdf", "b.pdf"], "size": 900},
            {"names": ["d.png", "e.png"], "size": 44}])
        self.assertEqual(sorted(m["name"] for m in plan["moves"]),
                         ["a.pdf", "b.pdf", "c.pdf", "d.png", "e.png", "x.txt", "y.txt"])
        res = apply_plan(plan)
        self.assertEqual(len(res["moved"]), 7)
        self.assertEqual(res["skipped"], [])
        moved = sorted(Path(dst).name for _, dst in res["moved"])
        self.assertEqual(moved, ["a.pdf", "b.pdf", "c.pdf", "d.png", "e.png", "x.txt", "y.txt"])

    def test_big_files_use_a_sample_then_a_full_hash(self):
        edge = b"E" * (64 * 1024)
        self.put("same1.bin", edge + b"M" * 100_000 + edge)
        self.put("same2.bin", edge + b"M" * 100_000 + edge)
        self.put("middle.bin", edge + b"N" * 100_000 + edge)   # same sample, different middle
        groups = runs.find_duplicates(self.folder, build_plan(self.folder)["moves"])
        self.assertEqual([g["names"] for g in groups], [["same1.bin", "same2.bin"]])

    def test_placeholders_are_never_opened(self):
        self.put("a.pdf", b"%PDF same" * 100)
        self.put("b.pdf", b"%PDF same" * 100)
        plan = build_plan(self.folder)
        with mock.patch.object(runs.platforms, "is_placeholder", return_value=True), \
                mock.patch("builtins.open", side_effect=AssertionError("must not open a placeholder")):
            self.assertEqual(runs.find_duplicates(self.folder, plan["moves"]), [])

    def test_old_plans_without_the_key_still_work(self):
        plan = build_plan(self.folder)
        del plan["duplicates"]
        import service
        self.assertNotIn("Identical files", service.summary_text(plan))


if __name__ == "__main__":
    unittest.main()
