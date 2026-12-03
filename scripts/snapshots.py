"""Snapshots of a folder's top level, and change reports between them.

Standard library only. Snapshots only read the folder; they are written under
the state directory, never into the folder itself.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

import platforms
from classify import load_rules
from runs import resolve_folder, state_dir


def folder_key(folder) -> str:
    """Stable, filesystem-safe key: name slug plus 8 chars of the path's sha1."""
    p = resolve_folder(folder)
    slug = re.sub(r"[^a-z0-9]+", "-", p.name.lower()).strip("-") or "folder"
    digest = hashlib.sha1(str(p).encode("utf-8", "surrogateescape")).hexdigest()[:8]
    return "%s-%s" % (slug, digest)


def _snap_dir(folder) -> Path:
    return state_dir() / "snapshots" / folder_key(folder)


def _count_items(path: str) -> int:
    try:
        with os.scandir(path) as it:
            return sum(1 for e in it if not platforms.hidden_name(e.name))
    except OSError:
        return 0


def take_snapshot(folder, event: str) -> dict:
    p = resolve_folder(folder)
    bundle_exts = {x.lower().lstrip(".") for x in load_rules()["bundle_exts"]}
    entries = {}
    with os.scandir(str(p)) as it:
        for e in sorted(it, key=lambda x: x.name):
            if platforms.hidden_name(e.name):
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if platforms.hidden_flag(st):
                continue
            if e.is_symlink():
                entries[e.name] = {"kind": "link"}
            elif e.is_dir(follow_symlinks=False):
                ext = os.path.splitext(e.name)[1].lower().lstrip(".")
                kind = "bundle" if ext and ext in bundle_exts else "folder"
                entries[e.name] = {"kind": kind, "items": _count_items(e.path)}
            else:
                entries[e.name] = {"kind": "file", "size": st.st_size,
                                   "mtime": st.st_mtime}
    return {"folder": str(p), "taken": datetime.now().isoformat(timespec="microseconds"),
            "event": event, "entries": entries}


def save_snapshot(snap: dict) -> Path:
    d = _snap_dir(snap["folder"])
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(snap["taken"]).strftime("%Y%m%d-%H%M%S-%f")
    event = re.sub(r"[^A-Za-z0-9_-]+", "-", snap["event"]) or "event"
    path = d / ("%s-%s.json" % (stamp, event))
    n = 1
    while True:
        try:
            with open(path, "x", encoding="utf-8") as f:
                json.dump(snap, f, indent=1)
            return path
        except FileExistsError:
            n += 1
            path = d / ("%s-%s~%d.json" % (stamp, event, n))


def _files(folder) -> list:
    d = _snap_dir(folder)
    return sorted(d.glob("*.json")) if d.is_dir() else []


def _load(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def last_snapshot(folder):
    for path in reversed(_files(folder)):
        snap = _load(path)
        if snap is not None:
            return snap
    return None


def list_snapshots(folder) -> list:
    out = []
    for path in reversed(_files(folder)):
        snap = _load(path)
        if snap is None:
            continue
        kinds = [v.get("kind") for v in snap.get("entries", {}).values()]
        out.append({"taken": snap["taken"], "event": snap["event"],
                    "files": sum(1 for k in kinds if k in ("file", "link")),
                    "folders": sum(1 for k in kinds if k == "folder")})
    return out


def diff_snapshots(old: dict, new: dict) -> dict:
    o, n = old["entries"], new["entries"]
    changed, folders = [], []
    for name in sorted(set(o) & set(n)):
        a, b = o[name], n[name]
        if a.get("kind") != b.get("kind"):
            changed.append(name)
        elif a["kind"] == "file":
            if a.get("size") != b.get("size") or a.get("mtime") != b.get("mtime"):
                changed.append(name)
        elif a["kind"] in ("folder", "bundle"):
            if a.get("items") != b.get("items"):
                folders.append([name, a.get("items"), b.get("items")])
    return {"since": old["taken"], "event": old["event"],
            "added": sorted(set(n) - set(o)), "removed": sorted(set(o) - set(n)),
            "changed": changed, "folders_changed": folders}
