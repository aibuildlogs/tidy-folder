"""The platform layer: what Windows (and Linux) change, tested on every OS by patching the
flags. The few checks that need a real Windows file system are skipped elsewhere."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
import zlib
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

import classify  # noqa: E402
import platforms  # noqa: E402
import runs  # noqa: E402
import schedule  # noqa: E402
import server  # noqa: E402
import service  # noqa: E402
from fixtures import CAN_SYMLINK, make_messy_folder, make_pdf  # noqa: E402

UF_HIDDEN = getattr(stat, "UF_HIDDEN", 0x8000)


def fake_stat(**fields):
    return types.SimpleNamespace(**fields)


def windows(flag=True):
    return mock.patch.multiple(platforms, IS_WINDOWS=flag, IS_MAC=False if flag else platforms.IS_MAC)


class NamesAndFlags(unittest.TestCase):
    def test_hidden_names(self):
        for n in (".DS_Store", ".hidden", "desktop.ini", "Desktop.INI", "Thumbs.db", "Icon\r"):
            self.assertTrue(platforms.hidden_name(n), n)
        for n in ("notes.md", "Desktop", "thumbs.db.txt", "a.lnk"):
            self.assertFalse(platforms.hidden_name(n), n)

    def test_windows_hidden_and_system_attributes(self):
        with windows():
            self.assertTrue(platforms.hidden_flag(fake_stat(st_file_attributes=0x2)))
            self.assertFalse(platforms.hidden_flag(fake_stat(st_file_attributes=0x4)))  # system alone shows
            self.assertTrue(platforms.hidden_flag(fake_stat(st_file_attributes=0x6)))
            self.assertFalse(platforms.hidden_flag(fake_stat(st_file_attributes=0x20)))
            self.assertFalse(platforms.hidden_flag(fake_stat(st_flags=UF_HIDDEN)))  # a Mac flag means nothing here

    def test_mac_hidden_flag(self):
        with windows(False):
            self.assertTrue(platforms.hidden_flag(fake_stat(st_flags=UF_HIDDEN)))
            self.assertFalse(platforms.hidden_flag(fake_stat(st_file_attributes=0x2)))
            self.assertFalse(platforms.hidden_flag(fake_stat()))

    def test_cloud_placeholders(self):
        with windows():
            for attr in (0x1000, 0x40000, 0x400000):
                self.assertTrue(platforms.is_placeholder(fake_stat(st_file_attributes=attr)), hex(attr))
            self.assertFalse(platforms.is_placeholder(fake_stat(st_file_attributes=0x20)))
            self.assertFalse(platforms.is_placeholder(fake_stat(st_flags=platforms.SF_DATALESS)))
        with windows(False):
            self.assertTrue(platforms.is_placeholder(fake_stat(st_flags=platforms.SF_DATALESS)))
            self.assertFalse(platforms.is_placeholder(fake_stat(st_file_attributes=0x400000)))
        self.assertEqual(platforms.SF_DATALESS, 0x40000000)

    def test_system_dirs(self):
        env = {"SystemRoot": r"C:\Windows", "ProgramFiles": r"C:\Program Files", "SystemDrive": "C:"}
        with windows(), mock.patch.dict(os.environ, env):
            dirs = platforms.system_dirs()
        for d in (r"C:\Windows", r"C:\Program Files", r"C:\Program Files (x86)", r"C:\ProgramData",
                  r"C:\Users\Default"):
            self.assertIn(d, dirs)
        self.assertEqual(len(dirs), len(set(dirs)))
        with windows(False):
            self.assertIn("/System", platforms.system_dirs())
            self.assertIn("/etc", platforms.system_dirs())

    def test_web_path(self):
        with windows():
            self.assertEqual(platforms.web_path(r"C:\Users\x\Desktop"), "C:/Users/x/Desktop")
        with windows(False):
            self.assertEqual(platforms.web_path("a\\b"), "a\\b")  # a legal file name character here


class KnownFolders(unittest.TestCase):
    def test_names(self):
        self.assertIsNone(platforms.known_folder("Stuff"))
        with windows(False):
            self.assertEqual(platforms.known_folder("downloads"), Path.home() / "Downloads")
            self.assertEqual(platforms.known_folder("Desktop"), Path.home() / "Desktop")

    def test_windows_asks_the_registry_then_falls_back(self):
        with windows():
            with mock.patch.object(platforms, "_windows_known_folder", return_value=Path("D:/OneDrive/Desktop")):
                self.assertEqual(platforms.known_folder("desktop"), Path("D:/OneDrive/Desktop"))
            with mock.patch.object(platforms, "_windows_known_folder", return_value=None):
                self.assertEqual(platforms.known_folder("Desktop"), Path.home() / "Desktop")

    def test_registry_lookup_never_raises(self):
        self.assertIsNone(platforms._windows_known_folder("Movies"))  # kept nowhere in the registry
        if not platforms.IS_WINDOWS:
            self.assertIsNone(platforms._windows_known_folder("Desktop"))  # no winreg here

    def test_resolve_folder(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        real = tmp / "Real Desktop"
        real.mkdir()
        with mock.patch.object(platforms, "known_folder", return_value=real), \
                mock.patch.object(Path, "home", return_value=tmp):
            self.assertEqual(runs.resolve_folder("Desktop"), real)  # a bare name
            self.assertEqual(runs.resolve_folder(tmp / "Desktop"), real)  # ~/Desktop that is not there
            self.assertEqual(runs.resolve_folder(real), real)  # a folder that exists is itself
            (tmp / "Desktop").mkdir()
            self.assertEqual(runs.resolve_folder(tmp / "Desktop"), tmp / "Desktop")  # exists: untouched
        with mock.patch.object(platforms, "known_folder", return_value=None):
            self.assertEqual(runs.resolve_folder(tmp / "nope-xyz"), tmp / "nope-xyz")


class ClassifyAcrossPlatforms(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.rules = classify.load_rules()

    def _lstat_with(self, name, **extra):
        real = os.lstat

        def fake(path, *a, **k):
            st = real(path, *a, **k)
            if os.path.basename(str(path)) == name:
                fields = {n: getattr(st, n) for n in dir(st) if n.startswith("st_")}
                fields.update(extra)
                return types.SimpleNamespace(**fields)
            return st
        return mock.patch.object(classify.os, "lstat", side_effect=fake)

    def test_shortcuts_are_left_in_place(self):
        for n in ("Chrome.lnk", "site.url", "page.webloc"):
            (self.root / n).write_bytes(b"[InternetShortcut]\nURL=http://example.com\n")
            e = classify.inspect_entry(self.root / n, self.rules)
            self.assertEqual((e.action, e.reason), ("skip", "shortcut"), n)
        self.assertIn("shortcut", [r[0] for r in service._REASON_LABELS])

    def test_windows_housekeeping_files_are_hidden(self):
        for n in ("desktop.ini", "Thumbs.db"):
            (self.root / n).write_bytes(b"x")
            self.assertEqual(classify.inspect_entry(self.root / n, self.rules).reason, "hidden", n)

    def test_explorer_hidden_attribute_is_hidden(self):
        p = self.root / "flagged.txt"
        p.write_text("x")
        with windows(), self._lstat_with("flagged.txt", st_file_attributes=0x2):
            self.assertEqual(classify.inspect_entry(p, self.rules).reason, "hidden")
        with windows(False), self._lstat_with("flagged.txt", st_file_attributes=0x2):
            self.assertEqual(classify.inspect_entry(p, self.rules).action, "move")

    def test_onedrive_placeholder_is_never_opened(self):
        p = self.root / "scan_007.pdf"
        p.write_bytes(b"%PDF-1.4 would be read if this were a real file")
        with windows(), self._lstat_with("scan_007.pdf", st_file_attributes=0x400000), \
                mock.patch.object(classify, "_head") as head, \
                mock.patch.object(classify, "extract_text") as text, \
                mock.patch("builtins.open") as opened:
            e = classify.inspect_entry(p, self.rules)
        for m in (head, text, opened):
            m.assert_not_called()
        self.assertEqual((e.category, e.reason), ("Documents/Other", classify.NOT_DOWNLOADED))

    def test_windows_screenshot_names(self):
        pats = self.rules["screenshot_name_patterns"]
        for n in ("Screenshot 2026-11-23 105618.png", "Screenshot (3).png",
                  "Annotation 2020-05-05 123456.png", "Capture.PNG", "Capture (2).png",
                  "Screenshot 2026-11-30 at 10.01.22.png"):
            self.assertTrue(classify._is_screenshot(Path(n), pats, True), n)
        for n in ("Capture the flag notes.png", "IMG_2042.jpg", "captured.png"):
            self.assertFalse(classify._is_screenshot(Path(n), pats, True), n)

    def test_plain_pdf_text_reads_simple_pdfs(self):
        make_pdf(self.root / "a.pdf", "TAX INVOICE Invoice No 4471 Amount Due (Rs) 1,299")
        text = classify._plain_pdf_text(self.root / "a.pdf")
        self.assertIn("TAX INVOICE Invoice No 4471", text)
        self.assertIn("(Rs)", text)
        stream = b"BT /F1 12 Tf 50 700 Td [(Pay) -20 (slip)] TJ (Net \\(Pay\\)) Tj ET"
        comp = zlib.compress(stream)
        pdf = (b"%PDF-1.4\n1 0 obj\n<< /Length " + str(len(comp)).encode()
               + b" /Filter /FlateDecode >>\nstream\n" + comp + b"\nendstream\nendobj\n%%EOF\n")
        (self.root / "b.pdf").write_bytes(pdf)
        self.assertEqual(classify._plain_pdf_text(self.root / "b.pdf"), "Payslip Net (Pay)")  # -20 is kerning, not a gap
        (self.root / "c.pdf").write_bytes(b"not a pdf at all (Tj)")
        self.assertEqual(classify._plain_pdf_text(self.root / "c.pdf"), "")

    def test_plain_pdf_text_is_the_last_resort(self):
        make_pdf(self.root / "scan.pdf", "TAX INVOICE Invoice No 4471 Amount Due Rs 1,299 Bill Date 01 Nov 2026")
        with mock.patch.object(classify.shutil, "which", return_value=None), \
                mock.patch.object(classify, "_mdimport_text", return_value=""):
            self.assertEqual(classify.doc_purpose(self.root / "scan.pdf", self.rules)[0], "Bills & Invoices")
        with mock.patch.object(classify, "_plain_pdf_text") as plain, \
                mock.patch.object(classify.shutil, "which", return_value=None), \
                mock.patch.object(classify, "_mdimport_text", return_value="Payslip Net Pay Gross Pay"):
            self.assertEqual(classify.doc_purpose(self.root / "scan.pdf", self.rules)[0], "Payslips")
        plain.assert_not_called()


class RunsAcrossPlatforms(unittest.TestCase):
    def test_clean_dest_takes_backslashes_and_refuses_drives_on_windows(self):
        with windows():
            self.assertEqual(runs._clean_dest("Documents\\Bills & Invoices"), "Documents/Bills & Invoices")
            for bad in ("C:\\x", "\\x", "a:b", "..\\x"):
                with self.assertRaises(runs.PlanError, msg=bad):
                    runs._clean_dest(bad)
            self.assertFalse(runs._valid_move({"name": "a\\b.txt", "dest_dir": "Images", "dest_name": "a.txt"}))
        with windows(False):
            self.assertEqual(runs._clean_dest("Documents\\Bills"), "Documents\\Bills")  # one odd folder name
            self.assertTrue(runs._valid_move({"name": "a\\b.txt", "dest_dir": "Images", "dest_name": "a.txt"}))

    def test_file_date_prefers_birth_then_windows_ctime_then_mtime(self):
        with mock.patch.object(runs.os, "stat", return_value=fake_stat(st_birthtime=3.0, st_ctime=5.0, st_mtime=9.0)):
            self.assertEqual(runs.file_date("x"), 3.0)
        with windows(), mock.patch.object(runs.os, "stat", return_value=fake_stat(st_ctime=5.0, st_mtime=9.0)):
            self.assertEqual(runs.file_date("x"), 5.0)
        with windows(False), mock.patch.object(runs.os, "stat", return_value=fake_stat(st_ctime=5.0, st_mtime=9.0)):
            self.assertEqual(runs.file_date("x"), 9.0)

    def test_safe_rename_on_windows_is_a_plain_rename(self):
        with windows(), mock.patch.object(runs.os, "rename") as ren, mock.patch.object(runs, "_renamex") as rx:
            runs.safe_rename("a", "b")
        ren.assert_called_once_with("a", "b")
        rx.assert_not_called()

    @unittest.skipUnless(platforms.IS_WINDOWS, "needs the Windows file system")
    def test_windows_rename_never_replaces(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "a").write_text("A")
        (d / "b").write_text("B")
        with self.assertRaises(FileExistsError):
            runs.safe_rename(d / "a", d / "b")
        with self.assertRaises(FileExistsError):
            runs.safe_rename(d / "a", d / "B")  # a case-only difference is the same file here
        self.assertEqual((d / "b").read_text(), "B")
        runs.safe_rename(d / "a", d / "c")
        self.assertEqual((d / "c").read_text(), "A")

    def test_housekeeping_names(self):
        self.assertTrue(runs._housekeeping(".DS_Store"))
        with windows():
            for n in ("desktop.ini", "Desktop.ini", "Thumbs.db"):
                self.assertTrue(runs._housekeeping(n), n)
            self.assertFalse(runs._housekeeping("notes.txt"))
        with windows(False):
            self.assertFalse(runs._housekeeping("desktop.ini"))

    def test_hidden_ancestor_inside_home_is_refused(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        home = tmp / "home"
        appdata = home / "AppData"
        temp = appdata / "Local" / "Temp"
        temp.mkdir(parents=True)
        desk = home / "Desktop"
        desk.mkdir()
        hidden_ino = os.stat(appdata).st_ino
        with mock.patch.object(Path, "home", return_value=home), \
                mock.patch.object(platforms, "hidden_flag", side_effect=lambda st: st.st_ino == hidden_ino):
            with self.assertRaises(runs.UnsafeTarget) as cm:
                runs.check_target(temp)
            self.assertIn("hidden settings folder", str(cm.exception))
            self.assertEqual(runs.check_target(desk), desk)


class ServerAcrossPlatforms(unittest.TestCase):
    def test_state_reports_the_platform(self):
        st = server._Api(server._State()).state({}, {})
        self.assertEqual((st["os"], st["file_manager"], st["schedules_note"]),
                         (platforms.KEY, platforms.FILE_MANAGER, platforms.SCHEDULES_NOTE))
        self.assertIn(st["os"], ("mac", "windows", "linux"))

    def test_choose_folder_on_windows_uses_powershell(self):
        ok = subprocess.CompletedProcess([], 0, stdout=b"C:\\Users\\x\\OneDrive\\Desktop", stderr=b"")
        with windows(), mock.patch.object(server.subprocess, "run", return_value=ok) as m:
            self.assertEqual(server._choose_folder(), "C:/Users/x/OneDrive/Desktop")
        argv = m.call_args[0][0]
        self.assertTrue(argv[0].lower().endswith("powershell.exe"), argv[0])
        self.assertNotIn("-ExecutionPolicy", argv)
        self.assertIn("-Sta", argv)
        self.assertIn("FolderBrowserDialog", argv[-1])
        cancelled = subprocess.CompletedProcess([], server.PICK_CANCELLED, stdout=b"", stderr=b"")
        with windows(), mock.patch.object(server.subprocess, "run", return_value=cancelled):
            self.assertIsNone(server._choose_folder())
        bad = subprocess.CompletedProcess([], 1, stdout=b"", stderr=b"boom")
        with windows(), mock.patch.object(server.subprocess, "run", return_value=bad):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                server._choose_folder()

    def test_no_picker_elsewhere(self):
        with mock.patch.multiple(platforms, IS_WINDOWS=False, IS_MAC=False), \
                mock.patch.object(server.subprocess, "run") as m:
            with self.assertRaisesRegex(RuntimeError, "no folder picker"):
                server._choose_folder()
        m.assert_not_called()

    def test_reveal_on_windows_and_linux(self):
        with windows(), mock.patch.object(server.subprocess, "run") as m:
            server._reveal_path(Path("C:/x/a b"))
        cmd = m.call_args[0][0]
        self.assertTrue(cmd.startswith('"'), cmd)
        self.assertIn('explorer.exe" /select,"%s"' % Path("C:/x/a b"), cmd)
        with mock.patch.multiple(platforms, IS_WINDOWS=False, IS_MAC=False), \
                mock.patch.object(server.subprocess, "run") as m:
            server._reveal_path(Path("/tmp/a b/c.txt"))
        self.assertEqual(m.call_args[0][0], ["xdg-open", str(Path("/tmp/a b"))])

    def test_pick_folder_keeps_a_drive_root(self):
        api = server._Api(server._State())
        with mock.patch.object(server, "_choose_folder", return_value="C:/"):
            self.assertEqual(api.pick_folder({}, {}), {"folder": "C:/"})
        with mock.patch.object(server, "_choose_folder", return_value="C:/Users/x/"):
            self.assertEqual(api.pick_folder({}, {}), {"folder": "C:/Users/x"})

    def test_web_paths_only_on_windows(self):
        obj = {"a": ["C:\\x\\y", {"b": "q\\r"}], "n": 3, "t": True}
        with windows():
            self.assertEqual(server._web_paths(obj), {"a": ["C:/x/y", {"b": "q/r"}], "n": 3, "t": True})
        with windows(False):
            self.assertEqual(server._web_paths(obj), obj)


class SchedulesOffMac(unittest.TestCase):
    def test_schedules_are_refused_with_the_note(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        folder = tmp / "Downloads"
        make_messy_folder(folder)
        with mock.patch.object(platforms, "SCHEDULES_NOTE", "Schedules are only available on macOS for now."), \
                mock.patch.object(schedule, "add_schedule") as add:
            with self.assertRaisesRegex(ValueError, "only available on macOS"):
                service.add_schedule_flow(folder, "day", "09:00", load=False)
        add.assert_not_called()
        self.assertIsNone(platforms.SCHEDULES_NOTE) if platforms.IS_MAC else self.assertTrue(platforms.SCHEDULES_NOTE)

    def test_domain_does_not_need_getuid(self):
        with mock.patch.object(schedule, "os", types.SimpleNamespace()):  # Windows has no os.getuid
            self.assertEqual(schedule._domain(), "gui/0")
        self.assertTrue(schedule._domain().startswith("gui/"))


class ReviewFixes(unittest.TestCase):
    """Regressions found by the fresh-eyes review of the port."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        env = mock.patch.dict(os.environ, {"TIDY_FOLDER_STATE": str(self.root / "state")})
        env.start()
        self.addCleanup(env.stop)

    def _pdf(self, name, content):
        p = self.root / name
        p.write_bytes(b"%%PDF-1.4\n1 0 obj << /Length %d >>\nstream\n" % len(content)
                      + content + b"\nendstream\nendobj\n%%EOF\n")
        return p

    def _timed(self, path, limit=4.0):
        t = time.monotonic()
        text = classify._plain_pdf_text(path)
        self.assertLess(time.monotonic() - t, limit, "the PDF reader took too long")
        return text

    def test_pdf_reader_is_linear_on_hostile_input(self):
        # overlapping alternatives in the old regex made these take seconds or never finish
        self.assertEqual(self._timed(self._pdf("a.pdf", b"[" + b"(a)" * 2000 + b"X")), "")
        self.assertEqual(self._timed(self._pdf("b.pdf", b"(" * 200_000)), "")
        self.assertEqual(self._timed(self._pdf("c.pdf", b"stream\n" * 300_000)), "")
        self.assertEqual(self._timed(self._pdf("d.pdf", b"(x" + b"\\" * 100_000 + b") Tj")), "")

    def test_pdf_reader_caps_inflation(self):
        bomb = zlib.compress(b"A" * 40_000_000)  # 40 MB of nothing, a few KB on disk
        p = self.root / "bomb.pdf"
        p.write_bytes(b"%%PDF-1.4\n1 0 obj << /Filter /FlateDecode /Length %d >>\nstream\n" % len(bomb)
                      + bomb + b"\nendstream\nendobj\n%%EOF\n")
        self.assertEqual(self._timed(p), "")

    def test_pdf_reader_handles_odd_strings(self):
        p = self._pdf("odd.pdf", b"BT (Total \\8 due) Tj (a (nested) one) Tj "
                                 b"[(In) -20 (voice) -300 (No) 5 (4471)] TJ (next)' (last)\" "
                                 b"(not shown) 0 0 re [(nor) (this)] 1 ET")
        self.assertEqual(self._timed(p), "Total  due a (nested) one Invoice No4471 next last")

    def test_pdf_reader_still_reads_plain_and_flate(self):
        make_pdf(self.root / "plain.pdf", "TAX INVOICE (Rs) 1,299")
        self.assertEqual(self._timed(self.root / "plain.pdf"), "TAX INVOICE (Rs) 1,299")
        comp = zlib.compress(b"BT (Pay slip) Tj ET")
        p = self.root / "flate.pdf"
        p.write_bytes(b"%%PDF-1.4\n1 0 obj << /Filter /FlateDecode /Length %d >>\nstream\n" % len(comp)
                      + comp + b"\nendstream\nendobj\n%%EOF\n")
        self.assertEqual(self._timed(p), "Pay slip")

    def test_which_ignores_a_hit_in_the_working_folder_on_windows(self):
        here = os.getcwd()
        path_dir = str(self.root / "bin")
        with windows(), mock.patch.dict(os.environ, {"PATH": path_dir}), \
                mock.patch.object(classify.shutil, "which", return_value=os.path.join(here, "pdftotext.exe")):
            self.assertIsNone(classify._which("pdftotext"))
        with windows(), mock.patch.dict(os.environ, {"PATH": path_dir}), \
                mock.patch.object(classify.shutil, "which", return_value=os.path.join(path_dir, "pdftotext.exe")):
            self.assertEqual(classify._which("pdftotext"), os.path.join(path_dir, "pdftotext.exe"))

    def test_static_types_do_not_trust_the_registry(self):
        with mock.patch.object(server.mimetypes, "guess_type", return_value=("text/plain", None)):
            self.assertEqual(server._static_type("app.js"), "application/javascript; charset=utf-8")
            self.assertEqual(server._static_type("app.css"), "text/css; charset=utf-8")
            self.assertEqual(server._static_type("index.html"), "text/html; charset=utf-8")
            self.assertEqual(server._static_type("x.unknownext"), "text/plain; charset=utf-8")

    def test_server_does_not_reuse_a_busy_port_on_windows(self):
        self.assertEqual(server._Server.allow_reuse_address, not platforms.IS_WINDOWS)
        srv, _ = server.make_server(port=0)
        try:
            self.assertIsInstance(srv, server._Server)
        finally:
            srv.server_close()

    def test_valid_move_rejects_drive_relative_names_on_windows(self):
        with windows():
            self.assertFalse(runs._valid_move({"name": "D:x", "dest_dir": "Images", "dest_name": "a"}))
            self.assertFalse(runs._valid_move({"name": "a", "dest_dir": "Images", "dest_name": "C:a"}))
            self.assertTrue(runs._valid_move({"name": "a", "dest_dir": "Images", "dest_name": "a"}))

    def test_a_windows_junction_is_not_followed(self):
        target, outside = self.root / "t", self.root / "outside"
        target.mkdir()
        outside.mkdir()
        (target / "a.png").write_bytes(b"\x89PNG")
        (target / "Images").mkdir()  # to lstat a junction is a folder with the reparse-point attribute
        plan = runs.build_plan(target)
        runs.save_plan(plan)
        real_lstat = os.lstat

        def lstat_with_junction(p, *a, **k):
            st = real_lstat(p, *a, **k)
            if Path(p) == target / "Images":
                return types.SimpleNamespace(st_mode=st.st_mode, st_file_attributes=0x400)
            return st

        with mock.patch.object(runs.os, "lstat", side_effect=lstat_with_junction):
            res = runs.apply_plan(plan)
        self.assertEqual(res["moved"], [])
        self.assertTrue(any("in the way" in why for _, why in res["skipped"]), res["skipped"])
        self.assertTrue((target / "a.png").exists())
        self.assertEqual(list((target / "Images").iterdir()), [])
        if CAN_SYMLINK:  # the second net: a folder that resolves outside the target
            (target / "Elsewhere").symlink_to(outside, target_is_directory=True)
            self.assertFalse(runs._stays_inside(target / "Elsewhere", target))
            self.assertTrue(runs._stays_inside(target / "Images", target))

if __name__ == "__main__":
    unittest.main()
