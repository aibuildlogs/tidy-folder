from __future__ import annotations

import copy
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

import classify  # noqa: E402
from classify import extract_text, inspect_entry, is_alias, load_rules  # noqa: E402
import platforms  # noqa: E402
from fixtures import CAN_SYMLINK, make_docx, make_messy_folder, make_pdf, tree  # noqa: E402


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = Path(self.tmp)
        make_messy_folder(self.root)
        self.rules = load_rules()

    def cat(self, name):
        return inspect_entry(self.root / name, self.rules)

    def test_media_and_files_by_extension(self):
        self.assertEqual(self.cat("Screenshot 2026-11-30 at 10.01.22.png").category, "Screenshots")
        self.assertEqual(self.cat("holiday.jpg").category, "Images")
        self.assertEqual(self.cat("clip.mp4").category, "Videos")
        self.assertEqual(self.cat("song.mp3").category, "Audio")
        self.assertEqual(self.cat("Installer.dmg").category, "Installers")
        self.assertEqual(self.cat("backup.zip").category, "Archives")
        self.assertEqual(self.cat("budget.xlsx").category, "Spreadsheets")
        self.assertEqual(self.cat("deck.pptx").category, "Presentations")
        self.assertEqual(self.cat("font.ttf").category, "Fonts")
        self.assertEqual(self.cat("script.py").category, "Code")
        self.assertEqual(self.cat("weird.zzq").category, "Other")

    def test_keynote_zip_is_presentation(self):
        e = self.cat("Keynote Talk.key")
        self.assertEqual((e.action, e.category), ("move", "Presentations"))

    def test_key_files_are_skipped_with_attention(self):
        e = self.cat("AuthKey_ABC123.p8")
        self.assertEqual((e.action, e.reason, e.attention), ("skip", "key file", True))
        e = self.cat("id_rsa")
        self.assertEqual((e.action, e.reason, e.attention), ("skip", "key file", True))

    def test_non_zip_dot_key_is_a_key_file(self):
        p = self.root / "private.key"
        p.write_text("-----placeholder-----\n")
        self.assertEqual(inspect_entry(p, self.rules).reason, "key file")

    def test_more_common_secrets_are_key_files(self):
        for n in ("deploy.ppk", "release.jks", "app.keystore", "signing.asc", "mail.gpg",
                  "vault.kdbx", "work.ovpn", "credentials"):
            p = self.root / n
            p.write_text("placeholder\n")
            e = inspect_entry(p, self.rules)
            self.assertEqual((e.action, e.reason, e.attention), ("skip", "key file", True), n)

    def test_document_purposes(self):
        self.assertEqual(self.cat("Jane_Doe_Resume_2026.pdf").category, "Documents/Resumes")
        self.assertEqual(self.cat("Résumé – Jane Doe.pdf").category, "Documents/Resumes")
        self.assertEqual(self.cat("Statement of Purpose.pdf").category, "Documents/Other")

    def test_name_reason_quotes_the_word(self):
        self.assertIn('name: "resume"', self.cat("Jane_Doe_Resume_2026.pdf").reason)

    def test_invoice_pdf_classified_by_text(self):
        e = self.cat("scan_001.pdf")
        self.assertEqual(e.category, "Documents/Bills & Invoices")
        self.assertIn("amount due", e.reason)

    def test_invoice_pdf_text_via_mdimport_fallback(self):
        real_which = shutil.which

        def no_pdftotext(name, *a, **k):
            return None if name == "pdftotext" else real_which(name, *a, **k)

        with mock.patch.object(classify.shutil, "which", no_pdftotext):
            text = extract_text(self.root / "scan_001.pdf").lower()
        self.assertIn("amount due", text)

    def test_docx_resume_by_text(self):
        self.assertEqual(self.cat("document (3).docx").category, "Documents/Resumes")

    def test_extract_text_docx_and_txt(self):
        self.assertIn("Work Experience", extract_text(self.root / "document (3).docx"))
        self.assertIn("some notes", extract_text(self.root / "notes.md"))

    def test_extract_text_never_raises(self):
        self.assertEqual(extract_text(self.root / "missing.pdf"), "")
        bad = self.root / "bad.docx"
        bad.write_bytes(b"not a zip")
        self.assertEqual(extract_text(bad), "")

    def test_notes_md_is_documents_other(self):
        self.assertEqual(self.cat("notes.md").category, "Documents/Other")

    def test_extensionless_file_still_moves(self):
        e = self.cat("README")
        self.assertEqual(e.action, "move")
        self.assertTrue(e.category)

    def test_skip_reasons(self):
        names = [".hidden.txt", "partial.crdownload", "My Folder", "Tool.app"]
        want = ["hidden", "unfinished download", "folder", "bundle"]
        if CAN_SYMLINK:
            names.append("link.png")
            want.append("symlink")
        self.assertEqual([self.cat(n).reason for n in names], want)
        self.assertTrue(all(self.cat(n).action == "skip" for n in names))

    def test_git_repo_dir_is_a_folder(self):
        self.assertEqual(self.cat("repo").reason, "folder")

    def test_alias_detection_and_skip(self):
        p = self.root / "Alias to thing"
        p.write_bytes(b"book" + b"\0" * 4 + b"mark" + b"\0" * 20)
        self.assertTrue(is_alias(p))
        self.assertEqual(inspect_entry(p, self.rules).reason, "alias")
        self.assertFalse(is_alias(self.root / "notes.md"))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no FIFOs on Windows")
    def test_not_a_regular_file(self):
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        self.assertEqual(inspect_entry(fifo, self.rules).reason, "not a regular file")

    def test_mimetypes_fallback_when_table_lacks_extension(self):
        rules = copy.deepcopy(self.rules)
        rules["types"]["Audio"] = [e for e in rules["types"]["Audio"] if e != "flac"]
        with mock.patch.object(classify, "content_type_tree", lambda p: []):
            self.assertEqual(classify.file_type(self.root / "voice.flac", rules)[0], "Audio")

    def test_uti_fallback_for_unknown_extension(self):
        with mock.patch.object(classify, "content_type_tree",
                               lambda p: ["public.jpeg", "public.image", "public.data"]):
            self.assertEqual(classify.file_type(self.root / "weird.zzq", self.rules)[0], "Images")

    def test_doc_purpose_ambiguous_name_falls_to_text(self):
        p = self.root / "invoice receipt.pdf"
        make_pdf(p, "Amount Due 10 Invoice No 7 Bill Date 1 Nov")
        cat, reason = classify.doc_purpose(p, self.rules)
        self.assertEqual(cat, "Bills & Invoices")
        self.assertTrue(reason.startswith("text:"))

    def test_doc_purpose_low_score_is_other(self):
        p = self.root / "thing.pdf"
        make_pdf(p, "hello world")
        self.assertEqual(classify.doc_purpose(p, self.rules), ("Other", "no clear match"))

    def test_software_licence_is_not_an_id_but_driving_licence_is(self):
        lic = self.root / "LICENSE.txt"
        lic.write_text("MIT License\n")
        self.assertNotEqual(inspect_entry(lic, self.rules).category, "Documents/IDs")
        agr = self.root / "Software license agreement.txt"
        agr.write_text("terms\n")
        self.assertNotEqual(inspect_entry(agr, self.rules).category, "Documents/IDs")
        dl = self.root / "Driving Licence.pdf"
        make_pdf(dl, "hello")
        self.assertEqual(inspect_entry(dl, self.rules).category, "Documents/IDs")

    def test_inspection_changes_nothing(self):
        before = tree(self.root)
        for child in sorted(self.root.iterdir()):
            inspect_entry(child, self.rules)
        self.assertEqual(tree(self.root), before)


class DatalessTests(unittest.TestCase):
    """A file that lives only in iCloud must never be opened, read or sent to mdls."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = Path(self.tmp)
        self.rules = load_rules()
        self.names = ["photo.jpg", "scan_007.pdf", "invoice march.pdf", "secret.key",
                      "Screenshot 2026-11-30 at 10.01.22.png", "odd.zzq", "deck.key"]
        for n in self.names:
            (self.root / n).write_bytes(b"book\0\0\0\0mark")  # would look like an alias if read
        self.real_lstat = classify.os.lstat

    def _fake_lstat(self, path, *a, **k):
        st = self.real_lstat(path, *a, **k)
        if os.path.basename(str(path)) in self.names:
            fields = {n: getattr(st, n) for n in dir(st) if n.startswith("st_")}
            if platforms.IS_WINDOWS:
                fields["st_file_attributes"] = platforms.PLACEHOLDER_ATTRS
            else:
                fields["st_flags"] = classify.SF_DATALESS
            return types.SimpleNamespace(**fields)
        return st

    def inspect(self, name):
        with mock.patch.object(classify.os, "lstat", side_effect=self._fake_lstat), \
                mock.patch.object(classify, "_head") as head, \
                mock.patch.object(classify, "extract_text") as text, \
                mock.patch.object(classify, "_run") as run, \
                mock.patch.object(classify.subprocess, "run") as sub, \
                mock.patch.object(classify, "content_type_tree") as uti, \
                mock.patch("builtins.open") as opened:
            entry = inspect_entry(self.root / name, self.rules)
        for m in (head, text, run, sub, uti, opened):
            m.assert_not_called()
        return entry

    def test_constant(self):
        self.assertEqual(classify.SF_DATALESS, 0x40000000)

    def test_type_comes_from_the_extension(self):
        e = self.inspect("photo.jpg")
        self.assertEqual((e.action, e.category), ("move", "Images"))

    def test_document_purpose_by_name_only(self):
        self.assertEqual(self.inspect("invoice march.pdf").category,
                         "Documents/Bills & Invoices")
        e = self.inspect("scan_007.pdf")
        self.assertEqual((e.category, e.reason), ("Documents/Other", classify.NOT_DOWNLOADED))
        self.assertIn(classify.NOT_DOWNLOADED, ("in iCloud, not downloaded", "in OneDrive, not downloaded",
                                                "in the cloud, not downloaded"))

    def test_dot_key_is_a_key_file_and_never_an_alias(self):
        for n in ("secret.key", "deck.key"):
            e = self.inspect(n)
            self.assertEqual((e.action, e.reason, e.attention), ("skip", "key file", True), n)
        self.assertNotEqual(self.inspect("photo.jpg").reason, "alias")

    def test_screenshot_by_name_and_unknown_type_without_uti(self):
        self.assertEqual(self.inspect("Screenshot 2026-11-30 at 10.01.22.png").category,
                         "Screenshots")
        self.assertEqual(self.inspect("odd.zzq").category, "Other")


if __name__ == "__main__":
    unittest.main()
