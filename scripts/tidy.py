#!/usr/bin/env python3
"""tidy-folder command line. A thin layer over service.py. Standard library only."""
from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import platforms  # noqa: E402
import runs  # noqa: E402
import schedule as sched  # noqa: E402
import server  # noqa: E402
import service  # noqa: E402
import snapshots  # noqa: E402


def _n(n, one="file", many="files"):
    return "%d %s" % (n, one if n == 1 else many)


def _rel(path, base):
    try:
        return str(Path(path).relative_to(base))
    except ValueError:
        return str(path)


def cmd_plan(a):
    print(service.summary_text(service.make_plan(a.folder, a.by, a.include_keys), full=a.full))


def cmd_adjust(a):
    plan = service.adjust(a.plan_id, to=[tuple(t) for t in a.to], skip=a.skip)
    print(service.summary_text(plan))


def cmd_apply(a):
    res = service.run_apply(a.plan_id)
    print("Moved %s (run %s)." % (_n(len(res["moved"])), res["run_id"]))
    for name, why in res["skipped"]:
        print("Skipped %s: %s" % (service.short_name(name), why))
    print("Undo: tidy.py undo %s" % res["run_id"])


def cmd_undo(a):
    res = service.run_undo(a.run_id, dry_run=a.dry_run)
    base = res["target"]
    restored, renamed = res["restored"], res["renamed"]
    if a.dry_run:
        print("Dry run: nothing was moved.")
        print("%s would be restored in %s (run %s)." % (_n(len(restored) + len(renamed)),
                                                       base, res["run_id"]))
    else:
        print("Restored %s in %s (run %s)." % (_n(len(restored) + len(renamed)), base,
                                              res["run_id"]))
    for _, dst in restored:
        print("  %s" % _rel(dst, base))
    if renamed:
        print("Put back under a new name because the original spot was taken:")
        for _, dst in renamed:
            print("  %s" % _rel(dst, base))
    if res["missing"]:
        print("No longer there, so not restored:")
        for p in res["missing"]:
            print("  %s" % _rel(p, base))
    if res.get("failed"):
        print("Could not put back (still where the tidy left them):")
        for f in res["failed"]:
            print("  %s: %s" % (_rel(f["path"], base), f["error"]))
        print("Fix that (close the file in the program using it, or unlock it in %s), then run "
              "undo again: only these files are retried." % platforms.FILE_MANAGER)
    if res["removed_dirs"]:
        print("%s %s:" % ("Would remove" if a.dry_run else "Removed",
                          _n(len(res["removed_dirs"]), "empty folder", "empty folders")))
        for p in res["removed_dirs"]:
            print("  %s/" % _rel(p, base))
    if res.get("kept_dirs"):
        print("Left in place (could not be removed):")
        for p in res["kept_dirs"]:
            print("  %s/" % _rel(p, base))
    if not a.dry_run and not (renamed or res["missing"] or res.get("failed")):
        print("Every file went back to where it was.")


def cmd_history(a):
    if a.folder:
        snaps = snapshots.list_snapshots(a.folder)
        if not snaps:
            print("No earlier run recorded for %s." % a.folder)
        for s in snaps:
            print("%s  %-9s %s, %s" % (service.format_date(s["taken"]), s["event"],
                                       _n(s["files"]), _n(s["folders"], "folder", "folders")))
        return
    rows = runs.list_runs()
    if not rows:
        print("No runs recorded yet.")
    for r in rows:
        print("%s  %s  %-8s %s  %s" % (service.format_date(r["applied_at"]), r["run_id"], r["status"],
                                       _n(r["moved"]), r["target"]))


def cmd_changes(a):
    diff = service.changes(a.folder)
    if diff is None:
        print("No earlier run recorded for %s." % a.folder)
    else:
        print("\n".join(service.since_lines(diff, heading="Changes since the last run")))


def cmd_schedule(a):
    if a.action == "add":
        res = service.add_schedule_flow(a.folder, a.every, a.at, weekday=a.weekday, day=a.day,
                                        by=a.by, load=not a.no_load)
        print("Scheduled: %s" % res["label"])
        print("Plist: %s" % res["plist"])
        print("Log: %s" % res["log"])
        if a.no_load:
            print("Not loaded: macOS will not run it until it is loaded.")
    elif a.action == "list":
        items = sched.list_schedules()
        if not items:
            print("No schedules.")
        for s in items:
            when = {"day": "every day", "week": "every %s" % s["weekday"],
                    "month": "on day %s of every month" % s["day"]}[s["every"]]
            print("%s: %s %s at %s (by %s)" % (s["label"], s["folder"], when, s["at"], s["by"]))
    else:
        res = sched.remove_schedule(a.target)
        print("Removed schedule %s" % res["label"])


def cmd_scheduled_run(a):
    res = service.scheduled_check(a.folder, by=a.by)
    print("Checked %s: %s ready to tidy (plan %s). Nothing was moved."
          % (a.folder, _n(res["moves"]), res["plan_id"]))


def cmd_serve(a):
    srv, url = server.make_server(port=a.port, demo=a.demo, folder=a.folder)
    try:
        print(url, flush=True)
        print("Tidy Folder is running. Press Ctrl-C to stop.", flush=True)
        if a.open:
            webbrowser.open(url)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    finally:
        srv.server_close()


def build_parser():
    p = argparse.ArgumentParser(prog="tidy.py", description="Sort a folder's loose files.")
    sub = p.add_subparsers(dest="cmd", required=True)
    BY = ("none", "year", "month")

    s = sub.add_parser("plan", help="show what would move (moves nothing)")
    s.add_argument("folder")
    s.add_argument("--by", choices=BY, default="none")
    s.add_argument("--include-keys", action="store_true")
    s.add_argument("--full", action="store_true", help="list every file")
    s.set_defaults(fn=cmd_plan)

    s = sub.add_parser("adjust", help="change a saved plan")
    s.add_argument("plan_id")
    s.add_argument("--to", nargs=2, action="append", default=[], metavar=("NAME", "DEST"))
    s.add_argument("--skip", action="append", default=[], metavar="NAME")
    s.set_defaults(fn=cmd_adjust)

    s = sub.add_parser("apply", help="apply a saved plan")
    s.add_argument("plan_id")
    s.set_defaults(fn=cmd_apply)

    s = sub.add_parser("undo", help="put a run's files back")
    s.add_argument("run_id", nargs="?")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_undo)

    s = sub.add_parser("history", help="list runs, or a folder's snapshots")
    s.add_argument("--folder")
    s.set_defaults(fn=cmd_history)

    s = sub.add_parser("changes", help="what changed since the last run")
    s.add_argument("folder")
    s.set_defaults(fn=cmd_changes)

    s = sub.add_parser("schedule", help="manage scheduled checks")
    ss = s.add_subparsers(dest="action", required=True)
    x = ss.add_parser("add")
    x.add_argument("folder")
    x.add_argument("--every", required=True, choices=sched.EVERY)
    x.add_argument("--at", required=True, metavar="HH:MM")
    x.add_argument("--weekday", choices=sched.WEEKDAYS)
    x.add_argument("--day", type=int)
    x.add_argument("--by", choices=BY, default="none")
    x.add_argument("--no-load", action="store_true")
    ss.add_parser("list")
    x = ss.add_parser("remove")
    x.add_argument("target", metavar="folder-or-label")
    s.set_defaults(fn=cmd_schedule)

    s = sub.add_parser("scheduled-run", help="used by the scheduler; never moves files")
    s.add_argument("folder")
    s.add_argument("--by", choices=BY, default="none")
    s.set_defaults(fn=cmd_scheduled_run)

    s = sub.add_parser("serve", help="open the tidy page in your browser (this computer only)")
    s.add_argument("--port", type=int, default=8777)
    s.add_argument("--open", action="store_true", help="open the page in the browser")
    s.add_argument("--demo", action="store_true", help="start with a fake demo folder")
    s.add_argument("--folder", help="start with a plan for this folder")
    s.set_defaults(fn=cmd_serve)
    return p


def main(argv=None) -> int:
    if platforms.IS_WINDOWS:  # piped output (how Claude reads it) would otherwise use the legacy code page
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
        return 0
    except (runs.UnsafeTarget, ValueError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    except Exception as e:  # PlanError and anything unexpected: a message, never a traceback
        print("error: %s" % (e or type(e).__name__), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
