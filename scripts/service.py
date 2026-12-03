"""Multi-step flows for tidy-folder, shared by the command line and the web server.

Standard library only. tidy.py and the local web server are thin layers over this
module, so every flow that has more than one step (plan, apply, undo, scheduled
check) lives here exactly once. Nothing in this module moves a file itself:
moving happens only in runs.apply_plan and runs.undo_run.
"""
from __future__ import annotations

import os
import unicodedata
from datetime import datetime
from pathlib import Path

import platforms
import runs
import schedule as sched
import snapshots

KEYS_FOLDER = runs.KEYS_FOLDER

# singular, plural labels for the "Left in place" line
_REASON_LABELS = [
    ("folder", "folder", "folders"),
    ("bundle", "bundle", "bundles"),
    ("hidden", "hidden", "hidden"),
    ("symlink", "symlink", "symlinks"),
    ("alias", "alias", "aliases"),
    ("shortcut", "shortcut", "shortcuts"),
    ("unfinished download", "unfinished download", "unfinished downloads"),
    ("not a regular file", "not a regular file", "not a regular file"),
]
_LIST_NAMES = 3
_NAME_WIDTH = 48


# ---------------------------------------------------------------- flows

def _snapshot_and_diff(folder, event):
    """Take a snapshot, diff it against the previous one, then save it."""
    snap = snapshots.take_snapshot(folder, event)
    old = snapshots.last_snapshot(folder)  # read before the new one is saved
    diff = snapshots.diff_snapshots(old, snap) if old else None
    snapshots.save_snapshot(snap)
    return diff


def make_plan(folder, by="none", include_keys=False, source="user") -> dict:
    target = runs.check_target(folder)
    diff = _snapshot_and_diff(target, "plan")
    plan = runs.build_plan(target, by=by, include_keys=include_keys, source=source)
    plan["since"] = diff or None
    runs.save_plan(plan)
    return plan


def adjust(plan_id, to=(), skip=()) -> dict:
    plan = runs.adjust_plan(runs.load_plan(plan_id), to=to, skip=skip)
    runs.save_plan(plan)
    return plan


def _record(folder, event):
    """Record a snapshot after the files have already moved; never fail the run."""
    try:
        snapshots.save_snapshot(snapshots.take_snapshot(folder, event))
    except Exception:
        pass


def load_applicable(plan_id) -> dict:
    """The saved plan, if it is one a person has seen and may apply."""
    if plan_id == "latest":
        raise runs.PlanError("apply needs the plan id shown in the plan summary, "
                             "not 'latest': you can only apply a plan you have seen")
    plan = runs.load_plan(plan_id)
    if plan.get("source") == "schedule":
        raise runs.PlanError("this plan was made by a scheduled check; "
                             "make a fresh plan first")
    return plan


def run_apply(plan_id) -> dict:
    plan = load_applicable(plan_id)
    result = runs.apply_plan(plan)
    result["target"] = plan["target"]
    _record(plan["target"], "apply")
    return result


def run_undo(run_id=None, dry_run=False) -> dict:
    result = runs.undo_run(run_id, dry_run=dry_run)
    if not dry_run:
        _record(result["target"], "undo")
    return result


def changes(folder):
    """Diff the folder against its last snapshot. Saves nothing. None if no snapshot."""
    target = runs.check_target(folder)
    old = snapshots.last_snapshot(target)
    if old is None:
        return None
    return snapshots.diff_snapshots(old, snapshots.take_snapshot(target, "check"))


def add_schedule_flow(folder, every, at, weekday=None, day=None, by="none", load=True) -> dict:
    """Check the folder, write the schedule and (unless load is False) run it once."""
    target = runs.check_target(folder)
    demo = runs.state_dir().expanduser().resolve() / "demo"
    if target == demo or demo in target.parents:
        raise runs.PlanError("the practice folder can't be scheduled")
    if platforms.SCHEDULES_NOTE:
        raise ValueError(platforms.SCHEDULES_NOTE)
    res = sched.add_schedule(folder, every, at, weekday=weekday, day=day, by=by, load=load)
    if load:
        sched.kickstart(res["label"])
    return res


def scheduled_check(folder, by="none") -> dict:
    """Snapshot, plan and notify. Never applies the plan."""
    target = runs.check_target(folder)
    diff = _snapshot_and_diff(target, "scheduled")
    plan = runs.build_plan(target, by=by, source="schedule")
    plan["since"] = diff or None
    runs.save_plan(plan)
    n = len(plan["moves"])
    if n:
        name = target.name
        sched.notify("Tidy Folder", "%s: %d %s ready to tidy. Ask Claude to tidy %s."
                     % (name, n, _plural(n, "file", "files"), name))
    return {"plan_id": plan["id"], "moves": n}


# ---------------------------------------------------------------- summary text

def _plural(n, one, many):
    return one if n == 1 else many


def _clean(text) -> str:
    """Neutralise control, format and line-separator characters for terminal output.

    Space separators (Unicode category Zs) are kept exactly: macOS 14+ screenshot
    names contain U+202F before AM/PM, and a name copied from the summary into
    `adjust` must still match the real file.
    """
    return "".join(
        c if c.isprintable() or unicodedata.category(c) == "Zs" else "?"
        for c in str(text))


def short_name(name, width=_NAME_WIDTH) -> str:
    name = _clean(name)
    if len(name) <= width:
        return name
    stem, ext = os.path.splitext(name)
    if len(ext) > 10:
        stem, ext = name, ""
    return stem[: max(width - len(ext) - 1, 1)] + "…" + ext


def _name_list(names, limit=_LIST_NAMES) -> str:
    shown = ", ".join(short_name(n) for n in names[:limit])
    extra = len(names) - limit
    return shown + (" (+%d more)" % extra if extra > 0 else "")


def human_size(n) -> str:
    if n < 1024:
        return "%d bytes" % n
    for unit in ("KB", "MB", "GB", "TB"):
        n /= 1024.0
        if n < 1024 or unit == "TB":
            return ("%.0f %s" if n >= 10 else "%.1f %s") % (n, unit)


def format_date(iso) -> str:
    try:
        d = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return str(iso)
    return "%d %s %d %02d:%02d" % (d.day, runs.MONTHS[d.month - 1], d.year, d.hour, d.minute)


def since_lines(diff, heading=None) -> list:
    """The 'Since the last run' block, shared by plan summaries and `changes`."""
    a, r, c = diff["added"], diff["removed"], diff["changed"]
    f = diff.get("folders_changed") or []
    if heading is None:
        heading = "Since the last run"
    head = "%s (%s, %s): " % (heading, format_date(diff["since"]), _clean(diff["event"]))
    if not (a or r or c or f):
        return [head + "no changes"]
    parts = ["%d added" % len(a), "%d removed" % len(r), "%d changed" % len(c)]
    lines = [head + ", ".join(parts)]
    for label, names in (("added", a), ("removed", r), ("changed", c)):
        if names:
            lines.append("  %s: %s" % (label, _name_list(names)))
    if f:
        lines.append("  folders: " + ", ".join(
            "%s (%s -> %s items)" % (short_name(n), old, new) for n, old, new in f[:_LIST_NAMES])
            + (" (+%d more)" % (len(f) - _LIST_NAMES) if len(f) > _LIST_NAMES else ""))
    return lines


def _left_in_place(skipped) -> str:
    counts = {}
    for s in skipped:
        counts[s["reason"]] = counts.get(s["reason"], 0) + 1
    parts = []
    for key, one, many in _REASON_LABELS:
        n = counts.pop(key, 0)
        if n:
            parts.append("%d %s" % (n, _plural(n, one, many)))
    for reason in sorted(counts):
        parts.append("%d %s" % (counts[reason], _clean(reason)))
    return "Left in place: " + ", ".join(parts)


def summary_text(plan, full=False) -> str:
    out = ["Plan %s for %s" % (plan["id"], plan["target"])]
    if plan.get("since"):
        out += since_lines(plan["since"])
    moves = plan["moves"]
    if moves:
        out.append("Will move %d %s:" % (len(moves), _plural(len(moves), "file", "files")))
        groups = {}
        for m in moves:
            groups.setdefault(m["dest_dir"], []).append(m)
        labels = {d: _clean(d) + "/" for d in groups}
        lw = max(len(v) for v in labels.values())
        cw = max(len(str(len(v))) for v in groups.values())
        for d in sorted(groups):
            items = sorted(groups[d], key=lambda m: m["name"])
            detailed = full or d.startswith("Documents/") or d == "Documents"
            row = "  %s  %s" % (labels[d].ljust(lw), str(len(items)).rjust(cw))
            if detailed:
                out.append(row)
                for m in items:
                    out.append("      %s  (%s)" % (short_name(m["name"]), _clean(m["reason"])))
            else:
                out.append("%s   %s" % (row, _name_list([m["name"] for m in items])))
    else:
        out.append("Nothing to move.")
    renamed = [m for m in moves if m["dest_name"] != m["name"]]
    if renamed:
        out.append("Renamed to avoid a clash:")
        for m in sorted(renamed, key=lambda m: (m["dest_dir"], m["name"])):
            out.append("  %s -> %s/%s" % (short_name(m["name"]), _clean(m["dest_dir"]),
                                          short_name(m["dest_name"])))
    quiet = [s for s in plan["skipped"] if not s.get("attention")]
    if quiet:
        out.append(_left_in_place(quiet))
    attention = [s for s in plan["skipped"] if s.get("attention")]
    if attention:
        out.append("Needs your attention:")
        for s in attention:
            line = "  %s: %s, left in place" % (short_name(s["name"]), _clean(s["reason"]))
            if s["reason"] == "key file":
                line += " (ask to move it to %s/)" % KEYS_FOLDER
            out.append(line)
    dups = plan.get("duplicates") or []
    if dups:
        out.append("Identical files (same content; every copy is kept, nothing is deleted):")
        for g in dups:
            out.append("  %s  (%s)" % (" = ".join(short_name(n) for n in g["names"]),
                                       human_size(g["size"])))
    if moves:
        out.append("Nothing has been moved yet. To apply: tidy.py apply %s" % plan["id"])
    else:
        out.append("Nothing has been moved, and there is nothing to apply.")
    return "\n".join(out)
