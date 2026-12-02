"""Classify the entries of a folder: type, document purpose, and what to leave alone.

Standard library only. Inspects files; never modifies or moves anything.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import stat
import subprocess
import unicodedata
import zipfile
from dataclasses import dataclass
from html import unescape
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / "rules.json"
TIMEOUT = 15
SF_DATALESS = 0x40000000  # an iCloud file that is not downloaded; opening it would fetch it
NOT_DOWNLOADED = "in iCloud, not downloaded"
TEXT_EXTS = {"txt", "md", "markdown", "tex"}
TEXTUTIL_EXTS = {"doc", "rtf", "odt"}
MIME_PREFIXES = (("image/", "Images"), ("video/", "Videos"), ("audio/", "Audio"),
                 ("text/", "Documents"), ("font/", "Fonts"))


@dataclass
class Entry:
    name: str
    action: str  # "move" or "skip"
    category: str | None
    reason: str
    attention: bool = False


def load_rules(path: Path | None = None) -> dict:
    with open(path or RULES_PATH, encoding="utf-8") as f:
        return json.load(f)


def _ext(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


def _run(cmd: list[str]) -> str:
    """Run a helper tool and return its stdout; any failure gives ''."""
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""
    except Exception:
        return ""


def _head(path: Path, n: int) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except OSError:
        return b""


def is_alias(path: Path) -> bool:
    """A Finder alias file starts with 'book' and has 'mark' at bytes 8-12."""
    head = _head(path, 12)
    return len(head) == 12 and head[:4] == b"book" and head[8:12] == b"mark"


def _is_hidden(path: Path, st: os.stat_result) -> bool:
    if path.name.startswith(".") or path.name == "Icon\r":
        return True
    return bool(getattr(st, "st_flags", 0) & getattr(stat, "UF_HIDDEN", 0))


def _is_key_file(path: Path, rules: dict, dataless: bool = False) -> bool:
    ext = _ext(path)
    if path.name.lower() in rules["key_names"]:
        return True
    if ext == "key":  # a Keynote deck is a zip; anything else is a key
        return True if dataless else _head(path, 2) != b"PK"
    return ext in rules["key_exts"]


def content_type_tree(path: Path) -> list[str]:
    """macOS content types for the file, most specific first ([] elsewhere)."""
    if not shutil.which("mdls"):
        return []
    out = _run(["mdls", "-raw", "-name", "kMDItemContentTypeTree", str(path)])
    return re.findall(r'"([^"]+)"', out)


def _is_screenshot(path: Path, patterns: list[str], dataless: bool = False) -> bool:
    if not dataless and shutil.which("mdls"):
        if _run(["mdls", "-raw", "-name", "kMDItemIsScreenCapture", str(path)]).strip() == "1":
            return True
    return any(re.match(p, path.name, re.IGNORECASE) for p in patterns)


def file_type(path: Path, rules: dict, use_uti: bool = True) -> tuple[str, str]:
    ext = _ext(path)
    for category, exts in rules["types"].items():
        if ext and ext in exts:
            return category, "extension .%s" % ext
    for uti in (content_type_tree(path) if use_uti else []):
        if uti in rules["uti_map"]:
            return rules["uti_map"][uti], "macOS type %s" % uti
    mime = mimetypes.guess_type(path.name)[0] or ""
    for prefix, category in MIME_PREFIXES:
        if mime.startswith(prefix):
            return category, "mime type %s" % mime
    return "Other", "unknown type"


def _words(name: str) -> str:
    """Lowercase, accent-free name with non-alphanumerics collapsed to single spaces."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.split(r"[^a-z0-9]+", s)).strip()


def doc_purpose(path: Path, rules: dict, name_only: bool = False) -> tuple[str, str]:
    stem = " %s " % _words(path.stem)
    hits = []
    for p in rules["purposes"]:
        if any(" %s " % x in stem for x in p["name_exclude"]):
            continue
        for term in list(p["name_words"]) + list(p["name_phrases"]):
            if " %s " % term in stem:
                hits.append((p["folder"], term))
                break
    if len(hits) == 1:
        return hits[0][0], 'name: "%s"' % hits[0][1]
    if name_only:  # reading the text would download an iCloud-only file
        return "Other", NOT_DOWNLOADED
    text = " ".join(extract_text(path).lower().split())
    scored = []
    for p in rules["purposes"]:
        found = [t for t in p["text_phrases"] if t in text]
        scored.append((len(found), p["folder"], found))
    scored.sort(key=lambda s: -s[0])
    top = scored[0]
    runner_up = scored[1][0] if len(scored) > 1 else 0
    if top[0] >= rules["min_text_score"] and top[0] > runner_up:
        return top[1], "text: " + ", ".join('"%s"' % t for t in top[2][:3])
    return "Other", "no clear match"


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    return unescape(re.sub(r"<[^>]+>", "", xml))


def _mdimport_text(path: Path) -> str:
    out = _run(["mdimport", "-t", "-d3", str(path)])
    m = re.search(r'kMDItemTextContent\s*=\s*"(.*?)";\n', out, re.DOTALL)
    return m.group(1).replace('\\"', '"').replace("\\n", "\n") if m else ""


def _pdf_text(path: Path) -> str:
    search = os.environ.get("PATH", "") + os.pathsep + "/opt/homebrew/bin" + os.pathsep + "/usr/local/bin"
    exe = shutil.which("pdftotext", path=search)
    text = _run([exe, "-l", "2", "-q", str(path), "-"]) if exe else ""
    return text if text.strip() else _mdimport_text(path)


def extract_text(path: Path, limit: int = 6000) -> str:
    """Text of the file (first pages), or '' on any failure."""
    try:
        ext = _ext(path)
        if ext in TEXT_EXTS:
            text = _head(path, limit * 4).decode("utf-8", "replace")
        elif ext == "docx":
            text = _docx_text(path)
        elif ext == "pdf":
            text = _pdf_text(path)
        elif ext in TEXTUTIL_EXTS:
            text = _run(["textutil", "-convert", "txt", "-stdout", str(path)])
        else:
            text = ""
        if not text.strip():
            text = _mdimport_text(path)
        return text[:limit]
    except Exception:
        return ""


def _skip(path: Path, reason: str, attention: bool = False) -> Entry:
    return Entry(path.name, "skip", None, reason, attention)


def inspect_entry(path: Path, rules: dict) -> Entry:
    try:
        st = os.lstat(path)
    except OSError:
        return _skip(path, "not a regular file")
    if stat.S_ISLNK(st.st_mode):
        return _skip(path, "symlink")
    if _is_hidden(path, st):
        return _skip(path, "hidden")
    if stat.S_ISDIR(st.st_mode):
        return _skip(path, "bundle" if _ext(path) in rules["bundle_exts"] else "folder")
    if not stat.S_ISREG(st.st_mode):
        return _skip(path, "not a regular file")
    dataless = bool(getattr(st, "st_flags", 0) & SF_DATALESS)
    if not dataless and is_alias(path):
        return _skip(path, "alias")
    if _ext(path) in rules["unfinished_exts"]:
        return _skip(path, "unfinished download")
    if _is_key_file(path, rules, dataless):
        return _skip(path, "key file", attention=True)
    category, reason = file_type(path, rules, use_uti=not dataless)
    if category == "Images":
        if _is_screenshot(path, rules["screenshot_name_patterns"], dataless):
            category, reason = "Screenshots", "screenshot"
    elif category == "Documents":
        if _ext(path) in rules["document_exts"]:
            purpose, reason = doc_purpose(path, rules, name_only=dataless)
        else:
            purpose = "Other"
        category = "Documents/" + purpose
    return Entry(path.name, "move", category, reason)
