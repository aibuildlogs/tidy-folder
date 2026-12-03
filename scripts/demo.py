"""A fake messy folder for trying tidy-folder safely. Standard library only.

make_demo_folder writes about 40 small files with generic names, so first-time
users and screen recordings never touch real files. Nothing here imports from
tests/: the tiny PDF, DOCX and PNG writers are the module's own.
"""
from __future__ import annotations

import os
import struct
import time
import zipfile
import zlib
from pathlib import Path


def _png(path, rgb=(120, 160, 220), size=24):
    row = b"\x00" + bytes(rgb) * size
    raw = row * size

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    data = (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))
    Path(path).write_bytes(data)


def _pdf(path, text):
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


def _docx(path, text):
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body><w:p><w:r><w:t>%s</w:t></w:r></w:p></w:body></w:document>' % esc)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def _zip(path, member="notes.txt"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(member, "demo")


def make_demo_folder(root) -> Path:
    """Create `root` (it may already exist) holding about 40 fake loose files."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    made = []

    def put(name, data=None):
        p = root / name
        if data is None:  # distinct bytes per file, so only the deliberate pair below is identical
            data = name.encode("utf-8") + b"\0" * 32
        if isinstance(data, str):
            p.write_text(data)
        else:
            p.write_bytes(data)
        made.append(p)

    for i in range(10):
        p = root / ("Screenshot 2026-11-%02d at 10.%02d.%02d.png" % (i + 2, 10 + i, 7 + i))
        _png(p, (60 + i * 15, 140, 220 - i * 12))
        made.append(p)
    _png(root / "IMG_2042.jpg", (200, 120, 90))
    _png(root / "beach_trip.jpg", (90, 180, 200))
    put("IMG_2041.HEIC", b"\0" * 64)
    _png(root / "photo.png", (230, 200, 80))
    made.append(root / "photo.png")
    put("clip.mp4")
    put("screen_recording.mov")
    put("song.mp3")
    put("voice_note.m4a")
    put("Installer.dmg")
    put("helper-tool.pkg")
    for name, member in (("backup.zip", "notes.txt"), ("photos_archive.zip", "pic.txt")):
        _zip(root / name, member)
        made.append(root / name)
    _pdf(root / "scan_001.pdf",
         "TAX INVOICE Invoice No 4471 Amount Due Rs 1,299 Bill Date 01 Nov 2026")
    _pdf(root / "scan_002.pdf",
         "Account Statement Statement Period Nov 2026 Opening Balance Closing Balance")
    _pdf(root / "scan_003.pdf",
         "Payslip Pay Period Nov 2026 Gross Pay Net Pay Total Deductions")
    _pdf(root / "Electricity Bill Nov.pdf", "Electricity")
    _pdf(root / "Electricity Bill Nov (1).pdf", "Electricity")  # a re-download: identical content
    _pdf(root / "Jane_Doe_Resume_2026.pdf", "Curriculum vitae")
    _docx(root / "document (3).docx",
          "Work Experience Education Skills Projects Professional Summary")
    made += [root / n for n in ("scan_001.pdf", "scan_002.pdf", "scan_003.pdf",
                                "Electricity Bill Nov.pdf", "Electricity Bill Nov (1).pdf",
                                "Jane_Doe_Resume_2026.pdf",
                                "document (3).docx")]
    put("budget.xlsx")
    put("quarterly_deck.pptx")
    put("Handwriting.ttf")
    put("script.py", "print('hello')\n")
    put("notes.md", "# Notes\nsome notes\n")
    put("weird.zzq")
    put("AuthKey_DEMO01.p8", "placeholder key material\n")
    (root / ".hidden_settings").write_text("hidden\n")
    put("partial.crdownload", b"\0" * 8)
    for sub in ("Old Stuff", "Project Photos"):
        (root / sub).mkdir(exist_ok=True)
        (root / sub / "inside.txt").write_text("already organised\n")
    # a name clash: the destination already holds a different photo.png
    (root / "Images").mkdir(exist_ok=True)
    _png(root / "Images" / "photo.png", (40, 40, 40))
    # spread the dates over the last year so "by year / month" looks real
    now = time.time()
    for i, p in enumerate(made):
        if p.exists():
            t = now - (i * 9 + 1) * 86400
            os.utime(p, (t, t))
    return root
