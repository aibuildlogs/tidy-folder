"""Test fixtures for tidy-folder: tiny real PDFs and DOCX files and a messy folder."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

if sys.platform == "win32":
    # Windows keeps the temp folder under AppData, which is hidden, and check_target refuses
    # hidden settings folders on purpose. So the tests make their folders somewhere visible.
    _base = os.environ.get("RUNNER_TEMP") or os.path.join(os.path.expanduser("~"), "tidy-folder-tests")
    os.makedirs(_base, exist_ok=True)
    tempfile.tempdir = _base


def _can_symlink() -> bool:
    """Windows allows symlinks only in Developer Mode or as an administrator."""
    d = tempfile.mkdtemp()
    try:
        os.symlink("a", os.path.join(d, "b"))
        return True
    except (OSError, NotImplementedError):
        return False
    finally:
        shutil.rmtree(d, ignore_errors=True)


CAN_SYMLINK = _can_symlink()


def make_pdf(path, text):
    """Write a minimal valid one-page PDF with `text` in Helvetica (one Tj)."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = "BT /F1 12 Tf 50 700 Td (%s) Tj ET" % escaped
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        "<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out.encode("latin-1")))
        out += "%d 0 obj\n%s\nendobj\n" % (i, body)
    xref_at = len(out.encode("latin-1"))
    out += "xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += "%010d 00000 n \n" % off
    out += "trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref_at)
    Path(path).write_bytes(out.encode("latin-1"))


def make_docx(path, text):
    """Write a zip holding word/document.xml with `text` in one paragraph."""
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body><w:p><w:r><w:t>%s</w:t></w:r></w:p></w:body></w:document>' % esc)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def _zip(path, member="data.txt"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(member, "x")


def make_messy_folder(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
    for name in ("Screenshot 2026-11-30 at 10.01.22.png", "holiday.jpg"):
        (root / name).write_bytes(png)
    for name in ("clip.mp4", "song.mp3", "voice.flac", "Installer.dmg",
                 "budget.xlsx", "deck.pptx", "font.ttf", "weird.zzq"):
        (root / name).write_bytes(b"\0" * 32)
    _zip(root / "backup.zip")
    _zip(root / "Keynote Talk.key", "Index/Document.iwa")
    (root / "AuthKey_ABC123.p8").write_text("placeholder key material\n")
    (root / "id_rsa").write_text("placeholder key material\n")
    make_pdf(root / "Jane_Doe_Resume_2026.pdf", "Curriculum vitae")
    make_pdf(root / "Résumé – Jane Doe.pdf", "Curriculum vitae")
    make_pdf(root / "scan_001.pdf",
             "TAX INVOICE Invoice No 4471 Amount Due Rs 1,299 Bill Date 01 Nov 2026")
    make_docx(root / "document (3).docx",
              "Work Experience Acme Education BSc Skills Python Projects Tidy")
    make_pdf(root / "Statement of Purpose.pdf", "I want to study")
    (root / "notes.md").write_text("# Notes\nsome notes\n")
    (root / "README").write_text("read me\n")
    (root / "script.py").write_text("print('hi')\n")
    (root / ".hidden.txt").write_text("hidden\n")
    (root / "partial.crdownload").write_bytes(b"\0" * 8)
    if CAN_SYMLINK:
        os.symlink("holiday.jpg", root / "link.png")
    (root / "My Folder").mkdir()
    (root / "My Folder" / "inside.txt").write_text("inside\n")
    (root / "Tool.app").mkdir()
    (root / "repo" / ".git").mkdir(parents=True)


def tree(root):
    """Set of (relpath, size) for every file under root, symlinks not followed."""
    root = str(root)
    found = set()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in filenames + [d for d in dirnames
                                 if os.path.islink(os.path.join(dirpath, d))]:
            full = os.path.join(dirpath, name)
            found.add((os.path.relpath(full, root), os.lstat(full).st_size))
    return found
