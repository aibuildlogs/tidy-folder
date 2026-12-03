"""Scheduled checks for tidy-folder, as macOS LaunchAgents.

Standard library only. A scheduled run only takes a snapshot, builds a plan and
shows a notification. It never moves files, and nothing here calls apply_plan.
This module only ever writes or deletes plist files named com.tidy-folder.*.plist
inside the LaunchAgents folder, plus the log folder under the state directory.
"""
from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

from runs import state_dir
from snapshots import folder_key

LABEL_PREFIX = "com.tidy-folder."
WEEKDAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
EVERY = ("day", "week", "month")
_LABEL_RE = re.compile(r"^com\.tidy-folder\.[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*$")


def default_agents_dir() -> Path:
    env = os.environ.get("TIDY_FOLDER_AGENTS_DIR")
    return Path(env).expanduser() if env else Path.home() / "Library" / "LaunchAgents"


DEFAULT_AGENTS_DIR = default_agents_dir()  # snapshot for display; calls re-resolve


def label_for(folder) -> str:
    return LABEL_PREFIX + folder_key(folder)


def python_for_agent() -> str:
    """/usr/bin/python3 only if it is real. Without the Command Line Tools it is
    an install-prompt stub, so then use the interpreter running this script."""
    try:
        if os.path.exists("/usr/bin/python3"):
            if subprocess.run(["xcode-select", "-p"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10).returncode == 0:
                return "/usr/bin/python3"
    except Exception:
        pass
    return sys.executable


def _parse_at(at):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(at).strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("The time must look like 09:30 (24-hour, HH:MM).")
    return int(m.group(1)), int(m.group(2))


def build_plist(folder, every, at, weekday=None, day=None, by="none") -> dict:
    if every not in EVERY:
        raise ValueError("'every' must be day, week or month.")
    hour, minute = _parse_at(at)
    when = {"Hour": hour, "Minute": minute}
    if every == "week":
        if weekday not in WEEKDAYS:
            raise ValueError("Pick a weekday: sun, mon, tue, wed, thu, fri or sat.")
        when["Weekday"] = WEEKDAYS.index(weekday)
    elif every == "month":
        if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 28:
            raise ValueError("The day of the month must be between 1 and 28.")
        when["Day"] = day
    folder_abs = str(Path(folder).expanduser().resolve())
    label = label_for(folder)
    log = str(state_dir() / "logs" / (label + ".log"))
    plist = {
        "Label": label,
        "ProgramArguments": [python_for_agent(),
                             str(Path(__file__).resolve().parent / "tidy.py"),
                             "scheduled-run", folder_abs, "--by", by],
        "StartCalendarInterval": when,
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "RunAtLoad": False,
    }
    if os.environ.get("TIDY_FOLDER_STATE"):
        plist["EnvironmentVariables"] = {"TIDY_FOLDER_STATE": os.environ["TIDY_FOLDER_STATE"]}
    return plist


def _domain() -> str:
    return "gui/%d" % getattr(os, "getuid", lambda: 0)()


def _run(argv, check=False):
    r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, timeout=60)
    if check and r.returncode != 0:
        raise RuntimeError("%s failed: %s" % (" ".join(argv[:2]),
                                              (r.stderr or r.stdout).strip()))
    return r


def _agents(agents_dir) -> Path:
    return Path(agents_dir).expanduser() if agents_dir is not None else default_agents_dir()


def _unload(label):
    _run(["launchctl", "bootout", "%s/%s" % (_domain(), label)])  # not loaded is fine


def add_schedule(folder, every, at, weekday=None, day=None, by="none",
                 agents_dir=None, load=True) -> dict:
    plist = build_plist(folder, every, at, weekday=weekday, day=day, by=by)
    label = plist["Label"]
    adir = _agents(agents_dir)
    adir.mkdir(parents=True, exist_ok=True)
    (state_dir() / "logs").mkdir(parents=True, exist_ok=True)
    path = adir / (label + ".plist")
    if load and path.exists():
        _unload(label)
    with open(path, "wb") as f:
        plistlib.dump(plist, f, fmt=plistlib.FMT_XML)
    if load:
        _run(["launchctl", "bootstrap", _domain(), str(path)], check=True)
    return {"label": label, "plist": str(path), "log": plist["StandardOutPath"]}


def _read(path: Path):
    try:
        with open(path, "rb") as f:
            p = plistlib.load(f)
        args = p["ProgramArguments"]
        when = p["StartCalendarInterval"]
        every = "week" if "Weekday" in when else "month" if "Day" in when else "day"
        by = args[args.index("--by") + 1] if "--by" in args else "none"
        return {
            "label": p["Label"],
            "folder": args[3],
            "every": every,
            "at": "%02d:%02d" % (when["Hour"], when["Minute"]),
            "weekday": WEEKDAYS[when["Weekday"]] if "Weekday" in when else None,
            "day": when.get("Day"),
            "by": by,
            "plist": str(path),
        }
    except Exception:
        return None


def list_schedules(agents_dir=None) -> list:
    adir = _agents(agents_dir)
    if not adir.is_dir():
        return []
    out = []
    for path in sorted(adir.glob(LABEL_PREFIX + "*.plist")):
        item = _read(path)
        if item:
            out.append(item)
    return out


def remove_schedule(folder_or_label, agents_dir=None, unload=True) -> dict:
    name = str(folder_or_label)
    if name.startswith(LABEL_PREFIX):
        label = name
    else:
        label = label_for(name)
    path = _agents(agents_dir) / (label + ".plist")
    if not _LABEL_RE.match(label) or not path.is_file():
        raise ValueError("There is no schedule for %s." % name)
    if unload:
        _unload(label)
    path.unlink()
    return {"label": label, "plist": str(path)}


def kickstart(label) -> None:
    _run(["launchctl", "kickstart", "%s/%s" % (_domain(), label)], check=True)


def _esc(text) -> str:
    return str(text).replace("\\", "\\\\").replace('"', '\\"')


def notify(title, message) -> None:
    if os.environ.get("TIDY_FOLDER_NO_NOTIFY") == "1":
        return
    try:
        subprocess.run(["osascript", "-e",
                        'display notification "%s" with title "%s"' % (_esc(message), _esc(title))],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    except Exception:
        pass
