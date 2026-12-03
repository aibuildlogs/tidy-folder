from __future__ import annotations

import os
import plistlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

import schedule  # noqa: E402
from schedule import (LABEL_PREFIX, add_schedule, build_plist, kickstart,  # noqa: E402
                      label_for, list_schedules, notify, python_for_agent,
                      remove_schedule)
from snapshots import folder_key  # noqa: E402


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.saved = {k: os.environ.get(k) for k in
                      ("TIDY_FOLDER_STATE", "TIDY_FOLDER_AGENTS_DIR", "TIDY_FOLDER_NO_NOTIFY")}
        os.environ["TIDY_FOLDER_STATE"] = str(self.tmp / "state")
        os.environ["TIDY_FOLDER_AGENTS_DIR"] = str(self.tmp / "agents")
        os.environ["TIDY_FOLDER_NO_NOTIFY"] = "1"
        self.agents = self.tmp / "agents"
        self.root = self.tmp / "Downloads"
        self.root.mkdir()

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_plist_week(self):
        p = build_plist(self.root, "week", "10:00", weekday="sun")
        self.assertEqual(p["StartCalendarInterval"], {"Hour": 10, "Minute": 0, "Weekday": 0})
        self.assertEqual(p["ProgramArguments"][2:4], ["scheduled-run", str(self.root.resolve())])
        self.assertEqual(p["ProgramArguments"][1], str(SKILL / "scripts" / "tidy.py"))
        self.assertEqual(p["ProgramArguments"][4:], ["--by", "none"])
        self.assertTrue(p["Label"].startswith("com.tidy-folder."))
        self.assertEqual(p["Label"], label_for(self.root))
        self.assertEqual(p["Label"], LABEL_PREFIX + folder_key(self.root))
        self.assertIs(p["RunAtLoad"], False)
        log = str(self.tmp / "state" / "logs" / (p["Label"] + ".log"))
        self.assertEqual(p["StandardOutPath"], log)
        self.assertEqual(p["StandardErrorPath"], log)
        self.assertEqual(p["EnvironmentVariables"]["TIDY_FOLDER_STATE"], str(self.tmp / "state"))

    def test_build_plist_weekdays_and_month_and_no_env(self):
        self.assertEqual(build_plist(self.root, "week", "00:05", weekday="sat")
                         ["StartCalendarInterval"]["Weekday"], 6)
        self.assertEqual(build_plist(self.root, "month", "08:15", day=28)
                         ["StartCalendarInterval"], {"Hour": 8, "Minute": 15, "Day": 28})
        d = build_plist(self.root, "day", "09:30", by="type")
        self.assertEqual(d["StartCalendarInterval"], {"Hour": 9, "Minute": 30})
        self.assertEqual(d["ProgramArguments"][4:], ["--by", "type"])
        del os.environ["TIDY_FOLDER_STATE"]
        self.assertNotIn("TIDY_FOLDER_STATE", build_plist(self.root, "day", "09:30").get("EnvironmentVariables", {}))

    def test_validation(self):
        for bad in [dict(every="hourly", at="10:00"), dict(every="day", at="25:00"),
                    dict(every="day", at="10:60"), dict(every="day", at="9am"),
                    dict(every="week", at="10:00"), dict(every="week", at="10:00", weekday="xyz"),
                    dict(every="month", at="10:00"), dict(every="month", at="10:00", day=31),
                    dict(every="month", at="10:00", day=0)]:
            with self.assertRaises(ValueError, msg=str(bad)):
                build_plist(self.root, **bad)

    def test_add_list_remove(self):
        r = add_schedule(self.root, "day", "09:30", agents_dir=self.agents, load=False)
        self.assertTrue(Path(r["plist"]).exists())
        self.assertEqual(Path(r["plist"]).parent, self.agents)
        self.assertEqual(r["label"], label_for(self.root))
        self.assertTrue((self.tmp / "state" / "logs").is_dir())
        self.assertEqual(r["log"], str(self.tmp / "state" / "logs" / (r["label"] + ".log")))
        with open(r["plist"], "rb") as f:
            self.assertEqual(plistlib.load(f)["Label"], r["label"])
        self.assertEqual([s["every"] for s in list_schedules(agents_dir=self.agents)], ["day"])
        remove_schedule(self.root, agents_dir=self.agents, unload=False)
        self.assertEqual(list_schedules(agents_dir=self.agents), [])
        self.assertFalse(Path(r["plist"]).exists())

    def test_list_recovers_fields(self):
        add_schedule(self.root, "week", "10:05", weekday="fri", by="date",
                     agents_dir=self.agents, load=False)
        other = self.tmp / "Desktop"
        other.mkdir()
        add_schedule(other, "month", "07:00", day=3, agents_dir=self.agents, load=False)
        got = {s["folder"]: s for s in list_schedules(agents_dir=self.agents)}
        w = got[str(self.root.resolve())]
        self.assertEqual((w["every"], w["at"], w["weekday"], w["day"], w["by"]),
                         ("week", "10:05", "fri", None, "date"))
        m = got[str(other.resolve())]
        self.assertEqual((m["every"], m["at"], m["weekday"], m["day"], m["by"]),
                         ("month", "07:00", None, 3, "none"))
        self.assertEqual(m["label"], label_for(other))
        self.assertTrue(m["plist"].endswith(".plist"))

    def test_list_ignores_foreign_and_unreadable(self):
        self.agents.mkdir()
        (self.agents / "com.apple.thing.plist").write_bytes(plistlib.dumps({"Label": "x"}))
        (self.agents / (LABEL_PREFIX + "broken.plist")).write_bytes(b"not a plist")
        add_schedule(self.root, "day", "09:30", agents_dir=self.agents, load=False)
        self.assertEqual(len(list_schedules(agents_dir=self.agents)), 1)

    def test_list_missing_dir(self):
        self.assertEqual(list_schedules(agents_dir=self.tmp / "nope"), [])

    def test_replace_existing(self):
        add_schedule(self.root, "day", "09:30", agents_dir=self.agents, load=False)
        add_schedule(self.root, "week", "11:00", weekday="mon", agents_dir=self.agents, load=False)
        items = list_schedules(agents_dir=self.agents)
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["every"], items[0]["at"]), ("week", "11:00"))

    def test_remove_by_label_and_unknown(self):
        r = add_schedule(self.root, "day", "09:30", agents_dir=self.agents, load=False)
        out = remove_schedule(r["label"], agents_dir=self.agents, unload=False)
        self.assertEqual(out["label"], r["label"])
        with self.assertRaises(ValueError):
            remove_schedule(self.root, agents_dir=self.agents, unload=False)
        with self.assertRaises(ValueError):
            remove_schedule("com.tidy-folder.nothing", agents_dir=self.agents, unload=False)

    def test_remove_refuses_foreign_label(self):
        self.agents.mkdir()
        victim = self.agents / "com.apple.thing.plist"
        victim.write_bytes(plistlib.dumps({"Label": "com.apple.thing"}))
        for name in ("com.apple.thing", "../agents/com.apple.thing"):
            with self.assertRaises(ValueError):
                remove_schedule(name, agents_dir=self.agents, unload=False)
        self.assertTrue(victim.exists())

    def test_default_agents_dir_env_resolved_at_call_time(self):
        add_schedule(self.root, "day", "09:30", load=False)
        self.assertEqual(len(list_schedules()), 1)
        self.assertEqual(len(list(self.agents.glob("*.plist"))), 1)
        remove_schedule(self.root, unload=False)
        self.assertEqual(list_schedules(), [])

    def test_default_agents_dir_without_env(self):
        del os.environ["TIDY_FOLDER_AGENTS_DIR"]
        self.assertEqual(schedule.default_agents_dir(),
                         Path.home() / "Library" / "LaunchAgents")

    @unittest.skipUnless(hasattr(os, "getuid"), "launchctl domains are a Unix thing")
    def test_launchctl_argv(self):
        uid = os.getuid()
        with mock.patch.object(schedule, "_run") as run:
            r = add_schedule(self.root, "day", "09:30", agents_dir=self.agents, load=True)
            label = r["label"]
            self.assertEqual(run.call_args_list[-1][0][0],
                             ["launchctl", "bootstrap", "gui/%d" % uid, r["plist"]])
            run.reset_mock()
            kickstart(label)
            self.assertEqual(run.call_args_list[-1][0][0],
                             ["launchctl", "kickstart", "gui/%d/%s" % (uid, label)])
            run.reset_mock()
            remove_schedule(self.root, agents_dir=self.agents, unload=True)
            self.assertEqual(run.call_args_list[0][0][0],
                             ["launchctl", "bootout", "gui/%d/%s" % (uid, label)])
        self.assertFalse(Path(r["plist"]).exists())

    def test_replace_unloads_old_when_loading(self):
        with mock.patch.object(schedule, "_run") as run:
            add_schedule(self.root, "day", "09:30", agents_dir=self.agents, load=True)
            run.reset_mock()
            add_schedule(self.root, "day", "10:30", agents_dir=self.agents, load=True)
            verbs = [c[0][0][1] for c in run.call_args_list]
            self.assertEqual(verbs, ["bootout", "bootstrap"])

    def test_python_for_agent_branches(self):
        ok = mock.Mock(returncode=0)
        bad = mock.Mock(returncode=2)
        with mock.patch.object(schedule.os.path, "exists", return_value=True), \
                mock.patch.object(schedule.subprocess, "run", return_value=ok):
            self.assertEqual(python_for_agent(), "/usr/bin/python3")
        with mock.patch.object(schedule.os.path, "exists", return_value=True), \
                mock.patch.object(schedule.subprocess, "run", return_value=bad):
            self.assertEqual(python_for_agent(), sys.executable)
        with mock.patch.object(schedule.os.path, "exists", return_value=False):
            self.assertEqual(python_for_agent(), sys.executable)
        with mock.patch.object(schedule.os.path, "exists", return_value=True), \
                mock.patch.object(schedule.subprocess, "run", side_effect=OSError("boom")):
            self.assertEqual(python_for_agent(), sys.executable)

    def test_notify_noop_and_swallows(self):
        with mock.patch.object(schedule.subprocess, "run") as run:
            notify("T", "m")
            run.assert_not_called()
        del os.environ["TIDY_FOLDER_NO_NOTIFY"]
        with mock.patch.object(schedule.subprocess, "run", side_effect=OSError("x")):
            notify("T", "m")  # must not raise
        with mock.patch.object(schedule.subprocess, "run") as run:
            notify('Ti"tle', 'a\\b "q"')
            argv = run.call_args[0][0]
            self.assertEqual(argv[:2], ["osascript", "-e"])
            self.assertEqual(argv[2], 'display notification "a\\\\b \\"q\\"" with title "Ti\\"tle"')


if __name__ == "__main__":
    unittest.main()
