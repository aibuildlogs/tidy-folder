from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

from fixtures import CAN_SYMLINK, make_messy_folder  # noqa: E402
from snapshots import (diff_snapshots, folder_key, last_snapshot,  # noqa: E402
                       list_snapshots, save_snapshot, take_snapshot)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.old_env = os.environ.get("TIDY_FOLDER_STATE")
        os.environ["TIDY_FOLDER_STATE"] = str(self.tmp / "state")
        self.root = self.tmp / "messy"
        make_messy_folder(self.root)

    def tearDown(self):
        if self.old_env is None:
            os.environ.pop("TIDY_FOLDER_STATE", None)
        else:
            os.environ["TIDY_FOLDER_STATE"] = self.old_env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_take_snapshot_kinds(self):
        s = take_snapshot(self.root, "plan")
        e = s["entries"]
        self.assertNotIn(".hidden.txt", e)
        if CAN_SYMLINK:
            self.assertEqual(e["link.png"], {"kind": "link"})
        self.assertEqual(e["Tool.app"], {"kind": "bundle", "items": 0})
        self.assertEqual(e["My Folder"], {"kind": "folder", "items": 1})
        self.assertEqual(e["holiday.jpg"]["kind"], "file")
        self.assertIn("size", e["holiday.jpg"])
        self.assertIn("mtime", e["holiday.jpg"])
        self.assertEqual(s["event"], "plan")
        self.assertIn(".", s["taken"].split("T")[1])

    def test_diff_and_last(self):
        s1 = take_snapshot(self.root, "plan")
        save_snapshot(s1)
        (self.root / "new.pdf").write_text("x")
        (self.root / "holiday.jpg").unlink()
        (self.root / "song.mp3").write_bytes(b"longer content")
        (self.root / "My Folder" / "b.txt").write_text("y")
        d = diff_snapshots(last_snapshot(self.root), take_snapshot(self.root, "plan"))
        self.assertEqual(d["added"], ["new.pdf"])
        self.assertEqual(d["removed"], ["holiday.jpg"])
        self.assertEqual(d["changed"], ["song.mp3"])
        self.assertEqual(d["folders_changed"], [["My Folder", 1, 2]])
        self.assertEqual(d["event"], "plan")
        self.assertEqual(d["since"], s1["taken"])

    def test_no_snapshot_and_keys(self):
        other = self.tmp / "other"
        other.mkdir()
        self.assertIsNone(last_snapshot(other))
        self.assertNotEqual(folder_key(self.root),
                            folder_key(self.root.parent / (self.root.name + "x")))
        self.assertEqual(folder_key(self.root), folder_key(self.root / "." / ".." / "messy"))

    def test_same_second_snapshots_kept_and_listed(self):
        a = take_snapshot(self.root, "plan")
        p1 = save_snapshot(a)
        p2 = save_snapshot(dict(a))  # identical timestamp: must not overwrite
        self.assertNotEqual(p1, p2)
        self.assertTrue(p1.exists() and p2.exists())
        (self.root / "z.txt").write_text("z")
        b = take_snapshot(self.root, "apply")
        save_snapshot(b)
        self.assertEqual(last_snapshot(self.root)["event"], "apply")
        lst = list_snapshots(self.root)
        self.assertEqual(len(lst), 3)
        self.assertEqual(lst[0]["event"], "apply")
        self.assertEqual(set(lst[0]), {"taken", "event", "files", "folders"})
        self.assertEqual(lst[0]["folders"], 2)  # My Folder + repo; Tool.app is a bundle
        self.assertEqual(lst[0]["files"], lst[2]["files"] + 1)

    def test_does_not_modify_folder(self):
        from fixtures import tree
        before = tree(self.root)
        save_snapshot(take_snapshot(self.root, "plan"))
        self.assertEqual(before, tree(self.root))


if __name__ == "__main__":
    unittest.main()
