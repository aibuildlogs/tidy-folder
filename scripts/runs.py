"""Plan, adjust, apply, undo and history for tidy-folder.

Standard library only. This is the only module that moves user files, and it
never overwrites or deletes one. The only thing it ever removes is a folder
that the same run created, during undo, once that folder is empty (a lone
.DS_Store, or desktop.ini or Thumbs.db on Windows, counts as empty).
"""
from __future__ import annotations

import copy
import hashlib
import ctypes
import errno
import json
import os
import re
import secrets
import stat
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

import platforms
from classify import inspect_entry, load_rules

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
KEYS_FOLDER = "Keys & Certificates"
PROJECT_MARKERS = ("package.json", "pyproject.toml", "Cargo.toml", "go.mod", "pom.xml",
                   "build.gradle", "Package.swift", "Podfile", "Gemfile", "composer.json")
SYSTEM_DIRS = tuple(platforms.system_dirs())
RENAME_EXCL = 0x4
MAX_ATTEMPTS = 5


class UnsafeTarget(Exception):
    pass


class PlanError(Exception):
    pass


# ---------------------------------------------------------------- state

def state_dir() -> Path:
    env = os.environ.get("TIDY_FOLDER_STATE")
    return Path(env).expanduser() if env else Path.home() / ".claude" / "tidy-folder"


def _sub(name: str) -> Path:
    p = state_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def _under(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


# ---------------------------------------------------------------- safety

def resolve_folder(folder) -> Path:
    """`folder` as a resolved path. A bare `Desktop` or `~/Desktop` means this user's Desktop
    wherever the OS keeps it: Windows may have moved it, for example into OneDrive."""
    p = Path(folder).expanduser()
    if not p.is_absolute() and len(p.parts) == 1 and not p.exists():
        known = platforms.known_folder(p.name)
        if known is not None:
            p = known
    elif p.parent == Path.home() and not p.is_dir():
        known = platforms.known_folder(p.name)
        if known is not None and known.is_dir():
            p = known
    return p.resolve()


def check_target(folder) -> Path:
    """Resolve `folder` and refuse anything that is not a plain user folder."""
    p = resolve_folder(folder)
    if not p.is_dir():
        raise UnsafeTarget("not a folder: %s" % p)
    home = Path.home().resolve()
    if p == Path(p.anchor) or p == home:
        raise UnsafeTarget("refusing to tidy %s itself" % p)
    forbidden = [Path(d).resolve() for d in SYSTEM_DIRS]
    state = state_dir().expanduser().resolve()
    forbidden += [home / "Library", state]
    demo = state / "demo"  # the web page's fake demo folders live here and are safe to tidy
    for bad in forbidden:
        if _under(p, bad) and not (bad == state and p != demo and _under(p, demo)):
            raise UnsafeTarget("%s is inside %s" % (p, bad))
    inside_home = home in p.parents
    if inside_home and not _under(p, demo) and any(
            part.startswith(".") for part in p.relative_to(home).parts):
        raise UnsafeTarget("refusing to tidy a hidden settings folder: %s" % p)
    if inside_home and not _under(p, demo) and _hidden_ancestor(p, home):
        raise UnsafeTarget("refusing to tidy a hidden settings folder: %s" % p)
    for anc in [p] + list(p.parents):
        if inside_home and anc == home:
            break
        if (anc / ".git").exists():
            raise UnsafeTarget("%s is inside a git repository (%s)" % (p, anc))
    for anc in [p] + list(p.parents):
        if anc == home:
            break
        if _has_project_marker(anc):
            raise UnsafeTarget("%s looks like a software project (%s)" % (p, anc))
    return p


def _hidden_ancestor(p: Path, home: Path) -> bool:
    """True if p, or a folder between it and home, carries the OS hidden flag (AppData on Windows)."""
    for anc in [p] + list(p.parents):
        if anc == home:
            return False
        try:
            if platforms.hidden_flag(os.stat(anc)):
                return True
        except OSError:
            continue
    return False


def _has_project_marker(d: Path) -> bool:
    try:
        names = os.listdir(d)
    except OSError:
        return False
    return any(n in PROJECT_MARKERS or n.endswith(".xcodeproj") for n in names)


# ---------------------------------------------------------------- names and dates

def file_date(path) -> float:
    st = os.stat(path)
    born = getattr(st, "st_birthtime", 0)
    if not born and platforms.IS_WINDOWS:
        born = st.st_ctime  # on Windows st_ctime is the creation time
    return born or st.st_mtime


def date_subdir(ts: float, by: str) -> str:
    d = datetime.fromtimestamp(ts)
    if by == "year":
        return "%d" % d.year
    if by == "month":
        return "%d/%02d %s" % (d.year, d.month, MONTHS[d.month - 1])
    return ""


def _key(name) -> str:
    """Name as the filesystem sees it: Unicode-normalised and case-folded."""
    return unicodedata.normalize("NFC", str(name)).casefold()


def _lower_names(d: Path) -> set:
    try:
        return {_key(n) for n in os.listdir(d)}
    except OSError:
        return set()


def unique_name(dest_dir: Path, name: str, taken: set) -> str:
    """First free Finder-style name in dest_dir ('name', 'name (2)', ...).

    Free means: not on disk (compared case-insensitively) and not in `taken`,
    which holds _key(dest_dir / name) for names claimed earlier in the
    plan. The chosen name is added to `taken`.
    """
    dest_dir = Path(dest_dir)
    existing = _lower_names(dest_dir)
    stem, ext = os.path.splitext(name)
    n, cand = 1, name
    while _key(cand) in existing or _key(dest_dir / cand) in taken:
        n += 1
        cand = "%s (%d)%s" % (stem, n, ext)
    taken.add(_key(dest_dir / cand))
    return cand


def _restored_name(parent: Path, name: str, taken: set) -> str:
    stem, ext = os.path.splitext(name)
    existing = _lower_names(parent)
    n, cand = 1, "%s (restored)%s" % (stem, ext)
    while _key(cand) in existing or _key(parent / cand) in taken:
        n += 1
        cand = "%s (restored %d)%s" % (stem, n, ext)
    taken.add(_key(parent / cand))
    return cand


# ---------------------------------------------------------------- plan

def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or "folder"


def build_plan(folder, by="none", include_keys=False, rules=None, source="user") -> dict:
    if by not in ("none", "year", "month"):
        raise PlanError("by must be none, year or month")
    target = check_target(folder)
    rules = rules or load_rules()
    now = datetime.now()
    plan = {"version": 1,
            "id": "%s-%s-%s" % (now.strftime("%Y%m%d-%H%M%S"), _slug(target.name),
                                secrets.token_hex(2)),
            "target": str(target), "created": now.isoformat(timespec="seconds"),
            "by": by, "include_keys": bool(include_keys), "source": source,
            "moves": [], "skipped": []}
    taken: set = set()
    for name in sorted(os.listdir(target)):
        path = target / name
        entry = inspect_entry(path, rules)
        if entry.action == "move":
            category = entry.category
        elif entry.reason == "key file" and include_keys:
            category = KEYS_FOLDER
        else:
            plan["skipped"].append({"name": name, "reason": entry.reason,
                                    "attention": entry.attention})
            continue
        plan["moves"].append(_make_move(target, path, category, entry.reason, by, taken))
    plan["duplicates"] = find_duplicates(target, plan["moves"])
    return plan


_DUP_SAMPLE = 64 * 1024        # bytes read from each end before a full hash
_DUP_MAX_BYTES = 1 << 30        # files over 1 GB are not compared


def _digest(path: Path, size: int, full: bool):
    """SHA-256 of the file, or of its first and last 64 KB when `full` is False. None when
    the file is not a plain, downloaded, unchanged regular file: cloud placeholders are
    never opened, since reading one would download it."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size != size or platforms.is_placeholder(st):
            return None
        h = hashlib.sha256()
        with open(path, "rb") as f:
            if full or size <= 2 * _DUP_SAMPLE:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            else:
                h.update(f.read(_DUP_SAMPLE))
                f.seek(size - _DUP_SAMPLE)
                h.update(f.read(_DUP_SAMPLE))
        return h.hexdigest()
    except OSError:
        return None


def find_duplicates(target: Path, moves: list) -> list:
    """Groups of byte-identical files among the planned moves, largest first:
    [{"names": [...], "size": n}, ...]. Only files of equal size are compared, first by a
    sample from each end and then in full, so most files are never read. Empty files and
    files over 1 GB are left out. This only reports: every copy still moves as planned."""
    by_size: dict = {}
    for m in moves:
        if 0 < m["size"] <= _DUP_MAX_BYTES:
            by_size.setdefault(m["size"], []).append(m["name"])
    groups = []
    for size, names in by_size.items():
        if len(names) < 2:
            continue
        quick: dict = {}
        for name in names:
            d = _digest(target / name, size, full=False)
            if d:
                quick.setdefault(d, []).append(name)
        for cand in quick.values():
            if len(cand) < 2:
                continue
            if size <= 2 * _DUP_SAMPLE:      # the sample was the whole file
                same = {"": cand}
            else:
                same = {}
                for name in cand:
                    d = _digest(target / name, size, full=True)
                    if d:
                        same.setdefault(d, []).append(name)
            groups += [{"names": sorted(ns), "size": size} for ns in same.values() if len(ns) > 1]
    groups.sort(key=lambda g: (-g["size"], g["names"]))
    return groups


def _make_move(target: Path, path: Path, category: str, reason: str, by: str, taken: set) -> dict:
    st = os.lstat(path)
    sub = date_subdir(file_date(path), by)
    dest_dir = "/".join(p for p in (category, sub) if p)
    return {"name": path.name, "dest_dir": dest_dir,
            "dest_name": unique_name(target / dest_dir, path.name, taken),
            "reason": reason, "size": st.st_size, "mtime": st.st_mtime}


def save_plan(plan) -> Path:
    path = _sub("plans") / ("%s.json" % plan["id"])
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)  # replaces only our own temp file name, never a user file
    return path


def load_plan(plan_id: str) -> dict:
    plans = _sub("plans")
    if plan_id == "latest":
        files = sorted(plans.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name))
        if not files:
            raise PlanError("no saved plans")
        path = files[-1]
    else:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", plan_id):
            raise PlanError("bad plan id: %r" % plan_id)
        path = plans / ("%s.json" % plan_id)
        if not path.is_file():
            raise PlanError("no such plan: %s" % plan_id)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _clean_dest(dest: str) -> str:
    dest = platforms.web_path(dest)  # on Windows a backslash is just another separator
    parts = [p for p in dest.split("/") if p]
    if (not parts or dest.startswith("/") or any(p == ".." or p.startswith(".") for p in parts)
            or "\0" in dest or (platforms.IS_WINDOWS and ":" in dest)):
        raise PlanError("bad destination: %r" % dest)
    return "/".join(parts)


def adjust_plan(plan, to=(), skip=()) -> dict:
    """Return a copy of `plan` with moves retargeted (`to`) or dropped (`skip`)."""
    plan = copy.deepcopy(plan)
    target = Path(plan["target"])
    for name, dest in to:
        dest_dir = _clean_dest(dest)
        move = next((m for m in plan["moves"] if m["name"] == name), None)
        if move is None:
            sk = next((s for s in plan["skipped"] if s["name"] == name), None)
            if sk is None or sk["reason"] != "key file":
                raise PlanError("cannot move %r: %s" % (
                    name, "left in place (%s)" % sk["reason"] if sk else "not in the plan"))
            move = _make_move(target, target / name, dest_dir, sk["reason"], "none", set())
            plan["skipped"].remove(sk)
            plan["moves"].append(move)
            plan["moves"].sort(key=lambda m: m["name"])
        move["dest_dir"] = dest_dir
        others = {_key(target / m["dest_dir"] / m["dest_name"])
                  for m in plan["moves"] if m is not move}
        move["dest_name"] = unique_name(target / dest_dir, name, others)
    for name in skip:
        move = next((m for m in plan["moves"] if m["name"] == name), None)
        if move is None:
            raise PlanError("cannot skip %r: not a move in the plan" % name)
        plan["moves"].remove(move)
        plan["skipped"].append({"name": name, "reason": "skipped by you", "attention": False})
    return plan


# ---------------------------------------------------------------- safe rename

def _renamex(src, dst) -> bool:
    """Atomic no-replace rename on macOS. False means 'not available here'."""
    if sys.platform != "darwin":
        return False
    try:
        fn = ctypes.CDLL(None, use_errno=True).renamex_np
        fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
    except (OSError, AttributeError):
        return False
    ctypes.set_errno(0)
    if fn(os.fsencode(src), os.fsencode(dst), RENAME_EXCL) == 0:
        return True
    err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise FileExistsError(err, os.strerror(err), str(dst))
    if err in (errno.ENOTSUP, errno.ENOSYS, errno.EINVAL):
        return False
    raise OSError(err, os.strerror(err), str(src))


def _fallback_rename(src, dst) -> None:
    """link + unlink never replaces dst; last resort is an exists-check then rename."""
    try:
        os.link(src, dst)
    except FileExistsError:
        raise
    except OSError:
        if os.path.lexists(dst):
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(dst))
        os.rename(src, dst)
        return
    os.unlink(src)


def safe_rename(src, dst) -> None:
    """Move src to dst. Raises FileExistsError instead of ever replacing dst."""
    if platforms.IS_WINDOWS:
        os.rename(src, dst)  # on Windows os.rename never replaces: dst in the way is FileExistsError
        return
    if not _renamex(src, dst):
        _fallback_rename(src, dst)


# ---------------------------------------------------------------- run log

class _Log:
    def __init__(self, path: Path, exclusive: bool):
        self.f = open(path, "x" if exclusive else "a", encoding="utf-8")

    def write(self, **obj) -> None:
        self.f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.f.flush()
        os.fsync(self.f.fileno())

    def close(self) -> None:
        self.f.close()


def _read_log(path: Path) -> list:
    """Parsed log lines; an unreadable (crash-truncated) line is ignored."""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def _effective_moves(lines: list) -> list:
    moves = []
    for ln in lines:
        if ln.get("type") == "move":
            moves.append((ln["src"], ln["dst"]))
        elif ln.get("type") == "move-abort" and moves and moves[-1] == (ln["src"], ln["dst"]):
            moves.pop()
    return moves


# ---------------------------------------------------------------- apply

def _valid_move(m: dict) -> bool:
    try:
        name, dest_dir, dest_name = m["name"], m["dest_dir"], m["dest_name"]
        if any(not isinstance(x, str) or not x or "/" in x or "\0" in x or x in (".", "..")
               or (platforms.IS_WINDOWS and ("\\" in x or ":" in x)) for x in (name, dest_name)):
            return False
        _clean_dest(dest_dir)
        return True
    except (KeyError, PlanError):
        return False


_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_link_like(path) -> bool:
    """A symlink, or on Windows any reparse point: junctions look like plain folders to
    islink before Python 3.12, but they can point anywhere on the disk."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT)


def _stays_inside(folder: Path, target: Path) -> bool:
    """False when `folder` really lives outside `target`: a symlink that islink missed, or a
    Windows junction (not a link to islink before Python 3.12)."""
    try:
        real, root = Path(os.path.realpath(folder)), Path(os.path.realpath(target))
    except OSError:
        return False
    return real == root or root in real.parents


def apply_plan(plan) -> dict:
    target = check_target(plan["target"])
    run_id = plan["id"]
    try:
        log = _Log(_sub("runs") / ("%s.jsonl" % run_id), exclusive=True)
    except FileExistsError:
        raise PlanError("plan %s has already been applied" % run_id)
    moved, skipped, created = [], [], []

    def skip(name, why):
        skipped.append([name, why])
        log.write(type="skip", src=str(target / name), why=why)

    try:
        log.write(type="run", run_id=run_id, target=str(target),
                  applied_at=datetime.now().isoformat(timespec="microseconds"),
                  by=plan.get("by"), source=plan.get("source"))
        for m in plan["moves"]:
            if not _valid_move(m):
                skip(str(m.get("name", "?")), "invalid plan entry")
                continue
            _apply_move(target, m, log, moved, created, skip)
        log.write(type="done")
    finally:
        log.close()
    return {"run_id": run_id, "moved": moved, "skipped": skipped, "created_dirs": created}


def _apply_move(target, m, log, moved, created, skip) -> None:
    name = m["name"]
    src = target / name
    try:
        st = os.lstat(src)
    except OSError:
        return skip(name, "missing")
    if stat.S_ISLNK(st.st_mode):
        return skip(name, "symlink")
    if not stat.S_ISREG(st.st_mode):
        return skip(name, "not a regular file")
    if st.st_size != m["size"] or st.st_mtime != m["mtime"]:
        return skip(name, "changed since plan")
    cur = target
    for part in _clean_dest(m["dest_dir"]).split("/"):
        cur = cur / part
        if os.path.lexists(cur):
            if _is_link_like(cur) or not os.path.isdir(cur):
                return skip(name, "a file is in the way of folder %s" % part)
            if not _stays_inside(cur, target):
                return skip(name, "folder %s points outside %s" % (part, target.name))
            continue
        try:
            os.mkdir(cur)
        except OSError as e:
            return skip(name, "cannot create folder %s: %s" % (part, e.strerror or e))
        log.write(type="mkdir", path=str(cur))
        created.append(str(cur))
    dest_name = m["dest_name"]
    if os.path.lexists(cur / dest_name) or _key(dest_name) in _lower_names(cur):
        dest_name = unique_name(cur, name, set())
    for _ in range(MAX_ATTEMPTS):
        dst = cur / dest_name
        log.write(type="move", src=str(src), dst=str(dst))
        try:
            safe_rename(src, dst)
        except FileExistsError:
            log.write(type="move-abort", src=str(src), dst=str(dst))
            dest_name = unique_name(cur, name, set())
            continue
        except OSError as e:
            log.write(type="move-abort", src=str(src), dst=str(dst))
            return skip(name, "could not move: %s" % (e.strerror or e))
        moved.append([str(src), str(dst)])
        return
    skip(name, "destination name kept clashing")


# ---------------------------------------------------------------- history and undo

def list_runs() -> list:
    """All runs, newest first, each {run_id, target, applied_at, moved, status}."""
    runs = []
    for path in _sub("runs").glob("*.jsonl"):
        lines = _read_log(path)
        head = next((ln for ln in lines if ln.get("type") == "run"), None)
        if head is None:
            continue
        kinds = {ln.get("type") for ln in lines}
        if "undone" in kinds:
            status = "undone"
        elif "done" in kinds and "undo-move" not in kinds and "rmdir" not in kinds:
            status = "applied"
        else:
            status = "partial"
        runs.append({"run_id": head.get("run_id", path.stem), "target": head.get("target"),
                     "applied_at": head.get("applied_at"),
                     "moved": len(_effective_moves(lines)), "status": status})
    runs.sort(key=lambda r: (r["applied_at"] or "", r["run_id"]), reverse=True)
    return runs


def undo_run(run_id=None, dry_run: bool = False) -> dict:
    runs = list_runs()
    if run_id is None:
        run = next((r for r in runs if r["status"] != "undone"), None)
        if run is None:
            raise PlanError("nothing to undo")
    else:
        run = next((r for r in runs if r["run_id"] == run_id), None)
        if run is None:
            raise PlanError("no such run: %s" % run_id)
        if run["status"] == "undone":
            raise PlanError("run %s has already been undone" % run_id)
    run_id = run["run_id"]
    log_path = _sub("runs") / ("%s.jsonl" % run_id)
    lines = _read_log(log_path)
    target = Path(run["target"])
    if not target.is_dir():
        raise PlanError("the folder %s no longer exists" % target)
    res = {"run_id": run_id, "target": str(target), "restored": [], "renamed": [],
           "missing": [], "failed": [], "removed_dirs": [], "kept_dirs": []}
    log = None if dry_run else _Log(log_path, exclusive=False)
    gone: set = set()  # paths that are, or in a dry run would be, no longer there
    claimed: set = set()

    def fail(path, why):
        res["failed"].append({"path": str(path), "error": str(why)})

    try:
        for src_s, dst_s in reversed(_effective_moves(lines)):
            src, dst = Path(src_s), Path(dst_s)
            if not (_under(src, target) and _under(dst, target)):
                raise PlanError("run log %s points outside %s" % (run_id, target))
            dst_here = os.path.lexists(dst) and dst not in gone
            src_here = os.path.lexists(src) or _key(src) in claimed
            if not dst_here:
                if not src_here:
                    res["missing"].append(str(dst))
                continue
            if not src_here:
                try:
                    ok = _undo_move(log, dst, src, dry_run)
                except OSError as e:  # locked, no permission, ...: report it, go on
                    fail(dst, e.strerror or e)
                    continue
                if ok:
                    res["restored"].append([str(dst), str(src)])
                    claimed.add(_key(src))
                    gone.add(dst)
                    continue
            for _ in range(MAX_ATTEMPTS):
                new = src.parent / _restored_name(src.parent, src.name, claimed)
                try:
                    ok = _undo_move(log, dst, new, dry_run)
                except OSError as e:
                    fail(dst, e.strerror or e)
                    break
                if ok:
                    res["renamed"].append([str(dst), str(new)])
                    gone.add(dst)
                    break
            else:
                fail(dst, "the original name and every new name were taken")
        for path_s in reversed([ln["path"] for ln in lines if ln.get("type") == "mkdir"]):
            d = Path(path_s)
            if not (_under(d, target) and d != target) or d.is_symlink() or not d.is_dir():
                continue
            left = [n for n in os.listdir(d) if d / n not in gone]
            if any(not _housekeeping(n) for n in left):
                continue
            if not dry_run:
                try:
                    for n in left:  # only the OS's own housekeeping files, in a folder this run made
                        os.unlink(d / n)
                    os.rmdir(d)
                except OSError:
                    res["kept_dirs"].append(str(d))  # kept, which is not a failure
                    continue
                log.write(type="rmdir", path=str(d))
            gone.add(d)
            res["removed_dirs"].append(str(d))
        if log and not res["failed"]:
            log.write(type="undone")
    finally:
        if log:
            log.close()
    return res


def _housekeeping(name: str) -> bool:
    """A file the OS drops into folders by itself (.DS_Store; desktop.ini and Thumbs.db on Windows)."""
    return name == ".DS_Store" or (platforms.IS_WINDOWS and name.lower() in ("desktop.ini", "thumbs.db"))


def _undo_move(log, frm: Path, to: Path, dry_run: bool) -> bool:
    """Move frm to to without replacing anything; False if `to` turned out taken."""
    if dry_run:
        return True
    log.write(type="undo-move", src=str(frm), dst=str(to))
    try:
        safe_rename(frm, to)
    except FileExistsError:
        return False
    return True
