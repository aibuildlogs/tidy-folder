from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "tests"))

from fixtures import CAN_SYMLINK, make_messy_folder, tree  # noqa: E402

import demo  # noqa: E402
import platforms  # noqa: E402
import runs  # noqa: E402
import server  # noqa: E402

TIDY = SKILL / "scripts" / "tidy.py"


class Resp:
    def __init__(self, status, body, headers):
        self.status, self.body, self.headers = status, body, headers

    @property
    def json(self):
        return json.loads(self.body.decode("utf-8"))


class ServerCase(unittest.TestCase):
    demo = False

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self._env = dict(os.environ)
        os.environ["TIDY_FOLDER_STATE"] = str(self.tmp / "state")
        os.environ["TIDY_FOLDER_AGENTS_DIR"] = str(self.tmp / "agents")
        os.environ["TIDY_FOLDER_NO_NOTIFY"] = "1"
        self.root = self.tmp / "messy"
        make_messy_folder(self.root)
        self.srv, self.url = server.make_server(port=0, demo=self.demo)
        self.port = self.srv.server_address[1]
        self.token = self.url.split("?t=")[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(5)
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, method, path, body=None, token="default", headers=None, raw=None):
        h = {}
        if token == "default":
            token = self.token
        if token:
            h["X-Tidy-Token"] = token
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            c.request(method, path, body=data, headers=h)
            r = c.getresponse()
            return Resp(r.status, r.read(), dict(r.getheaders()))
        finally:
            c.close()

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.req("POST", path, {} if body is None else body, **kw)

    def wait_run(self, run_id, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            run = self.get("/api/run?id=" + run_id).json
            if run["status"] != "running":
                return run
            time.sleep(0.02)
        self.fail("run did not finish")


class SecurityTests(ServerCase):
    def test_binds_loopback_and_url_shape(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")
        self.assertTrue(self.url.startswith("http://127.0.0.1:%d/?t=" % self.port))
        self.assertGreaterEqual(len(self.token), 30)

    def test_token_required(self):
        self.assertEqual(self.get("/api/state", token=None).status, 403)
        self.assertEqual(self.get("/api/state", token="wrong").status, 403)
        self.assertEqual(self.get("/api/state").status, 200)
        self.assertIn("error", self.get("/api/state", token=None).json)

    def test_host_header_checked(self):
        self.assertEqual(self.get("/api/state", headers={"Host": "evil.com"}).status, 403)
        self.assertEqual(self.get("/api/state",
                                  headers={"Host": "evil.com:%d" % self.port}).status, 403)
        ok = self.get("/api/state", headers={"Host": "localhost:%d" % self.port})
        self.assertEqual(ok.status, 200)
        # static files are protected from DNS rebinding too
        self.assertEqual(self.get("/", headers={"Host": "evil.com"}).status, 403)

    def test_origin_checked(self):
        r = self.post("/api/plan", {"folder": str(self.root)},
                      headers={"Origin": "https://evil.com"})
        self.assertEqual(r.status, 403)
        self.assertEqual(self.get("/api/state", headers={"Origin": "null"}).status, 403)
        good = "http://127.0.0.1:%d" % self.port
        self.assertEqual(self.get("/api/state", headers={"Origin": good}).status, 200)
        good = "http://localhost:%d" % self.port
        self.assertEqual(self.get("/api/state", headers={"Origin": good}).status, 200)

    def _bad_requests(self):
        """(label, kwargs) for every way a request can fail the guard."""
        good = self.token
        return [("no token", dict(token=None)),
                ("wrong token", dict(token="wrong" * 8)),
                ("token missing a character", dict(token=good[:-1])),
                ("Host evil.com", dict(headers={"Host": "evil.com"})),
                ("Host without port", dict(headers={"Host": "127.0.0.1"})),
                ("Origin evil.com", dict(headers={"Origin": "https://evil.com"})),
                ("Origin null", dict(headers={"Origin": "null"}))]

    def test_nothing_moves_without_token(self):
        plan = self.post("/api/plan", {"folder": str(self.root)}).json
        before = tree(self.root)
        log = Path(os.environ["TIDY_FOLDER_STATE"]) / "runs" / ("%s.jsonl" % plan["id"])
        for label, kw in self._bad_requests():
            r = self.post("/api/apply", {"plan_id": plan["id"]}, **kw)
            self.assertEqual(r.status, 403, "apply: " + label)
            r = self.post("/api/undo", {}, **kw)
            self.assertEqual(r.status, 403, "undo: " + label)
        self.assertEqual(tree(self.root), before)
        self.assertFalse(log.exists())
        # positive control: the correct token applies
        r = self.post("/api/apply", {"plan_id": plan["id"]})
        self.assertEqual(r.status, 200)
        self.assertEqual(self.wait_run(plan["id"])["status"], "done")
        applied = tree(self.root)
        self.assertNotEqual(applied, before)
        # and the guard still holds for undo once there is something to undo
        for label, kw in self._bad_requests():
            self.assertEqual(self.post("/api/undo", {}, **kw).status, 403, "undo: " + label)
        self.assertEqual(tree(self.root), applied)
        self.assertEqual(self.post("/api/undo", {}).status, 200)
        self.assertEqual(tree(self.root), before)

    def test_apply_only_accepts_the_plan_on_screen(self):
        before = tree(self.root)
        first = self.post("/api/plan", {"folder": str(self.root)}).json
        self.post("/api/plan", {"folder": str(self.root)})  # a newer plan is now current
        for pid in (first["id"], "latest", "no-such-plan"):
            r = self.post("/api/apply", {"plan_id": pid})
            self.assertEqual(r.status, 409, pid)
        self.assertEqual(tree(self.root), before)

    def test_static_files_and_traversal(self):
        r = self.get("/", token=None)
        self.assertEqual(r.status, 200)
        self.assertIn("text/html", r.headers["Content-Type"])
        self.assertEqual(self.get("/../scripts/runs.py", token=None).status, 404)
        self.assertEqual(self.get("/static/../scripts/runs.py", token=None).status, 404)
        self.assertEqual(self.get("/static/..%2fscripts/runs.py", token=None).status, 404)
        self.assertEqual(self.get("/static/%2e%2e/scripts/runs.py", token=None).status, 404)
        self.assertEqual(self.get("/scripts/runs.py", token=None).status, 404)
        self.assertEqual(self.get("/static/index.html", token=None).status, 200)
        self.assertEqual(self.get("/static/nope.js", token=None).status, 404)

    def test_symlink_out_of_dashboard_refused(self):
        dash = self.tmp / "dashboard"
        dash.mkdir()
        (dash / "index.html").write_text("<html></html>")
        try:
            os.symlink(str(SKILL / "scripts" / "runs.py"), str(dash / "_leak_test"))
        except OSError:
            self.skipTest("cannot symlink")
        srv, url = server.make_server(port=0, dashboard_dir=dash)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            port = srv.server_address[1]
            for path, want in (("/static/_leak_test", 404), ("/static/index.html", 200)):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
                try:
                    c.request("GET", path)
                    self.assertEqual(c.getresponse().status, want, path)
                finally:
                    c.close()
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(5)

    def test_body_limits_and_bad_json(self):
        self.assertEqual(self.req("POST", "/api/plan", raw=b"{not json").status, 400)
        self.assertEqual(self.req("POST", "/api/plan", raw=b"[1, 2]").status, 400)
        big = b'{"folder": "%s"}' % (b"x" * (1024 * 1024 + 10))
        self.assertEqual(self.req("POST", "/api/plan", raw=big).status, 413)

    def test_unknown_path_and_method(self):
        r = self.get("/api/nothing")
        self.assertEqual(r.status, 404)
        self.assertIn("error", r.json)
        self.assertEqual(self.req("DELETE", "/api/state").status, 405)
        self.assertEqual(self.get("/api/plan").status, 405)
        self.assertEqual(self.req("PUT", "/api/plan", {}).status, 405)

    def test_token_compare_is_constant_time(self):
        with mock.patch.object(server.hmac, "compare_digest", wraps=server.hmac.compare_digest) as m:
            self.get("/api/state")
        self.assertTrue(m.called)

    def test_token_not_in_error_bodies(self):
        r = self.get("/api/state", headers={"Host": "evil.com"})
        self.assertNotIn(self.token, r.body.decode())


class FlowTests(ServerCase):
    def test_state_starts_empty(self):
        s = self.get("/api/state").json
        self.assertEqual((s["demo"], s["plan"], s["run"]), (False, None, None))
        self.assertIn("version", s)

    def test_plan_apply_poll_undo(self):
        before = tree(self.root)
        plan = self.post("/api/plan", {"folder": str(self.root), "by": "none",
                                       "include_keys": False}).json
        self.assertIn("since", plan)
        self.assertEqual(tree(self.root), before)  # planning moves nothing
        self.assertEqual(self.get("/api/state").json["plan"]["id"], plan["id"])
        run_id = self.post("/api/apply", {"plan_id": plan["id"]}).json["run_id"]
        run = self.wait_run(run_id)
        self.assertEqual(run["status"], "done")
        self.assertEqual(run["total"], len(plan["moves"]))
        self.assertEqual(len(run["moves"]), len(plan["moves"]))
        self.assertTrue((self.root / "Images" / "holiday.jpg").exists())
        for src, dst in run["moves"]:
            self.assertFalse(os.path.isabs(src) or os.path.isabs(dst))
            self.assertTrue((self.root / dst).exists())
        self.assertEqual(self.get("/api/state").json["run"]["id"], run_id)
        # second apply of the same plan is refused
        self.assertEqual(self.post("/api/apply", {"plan_id": plan["id"]}).status, 409)
        hist = self.get("/api/history?folder=" + str(self.root)).json
        self.assertEqual(hist["runs"][0]["run_id"], run_id)
        self.assertTrue(hist["snapshots"])
        dry = self.post("/api/undo", {"run_id": run_id, "dry_run": True}).json
        self.assertTrue(dry["restored"])
        self.assertTrue((self.root / "Images" / "holiday.jpg").exists())
        self.post("/api/undo", {"run_id": run_id, "dry_run": False})
        self.assertEqual(tree(self.root), before)
        again = self.post("/api/undo", {"run_id": run_id})
        self.assertEqual(again.status, 409)

    def test_unsafe_target_is_400(self):
        r = self.post("/api/plan", {"folder": str(Path.home())})
        self.assertEqual(r.status, 400)
        self.assertIn("error", r.json)

    def test_errors_map_to_status(self):
        self.assertEqual(self.post("/api/plan", {"folder": str(self.root), "by": "decade"}).status, 409)
        self.assertEqual(self.post("/api/apply", {"plan_id": "no-such-plan"}).status, 409)
        self.assertEqual(self.post("/api/adjust", {"plan_id": "no-such-plan"}).status, 409)
        self.assertEqual(self.post("/api/plan", {}).status, 400)  # folder missing
        self.assertEqual(self.get("/api/run?id=nothing-here").status, 404)
        self.assertEqual(self.get("/api/run?id=../../etc/passwd").status, 404)
        with mock.patch.object(server.service, "make_plan", side_effect=RuntimeError("boom")):
            r = self.post("/api/plan", {"folder": str(self.root)})
        self.assertEqual(r.status, 500)
        self.assertIn("boom", r.json["error"])

    def test_adjust(self):
        plan = self.post("/api/plan", {"folder": str(self.root)}).json
        adj = self.post("/api/adjust", {"plan_id": plan["id"],
                                        "to": [["holiday.jpg", "Trips"]],
                                        "skip": ["notes.md"]}).json
        moved = {m["name"]: m for m in adj["moves"]}
        self.assertEqual(moved["holiday.jpg"]["dest_dir"], "Trips")
        self.assertNotIn("notes.md", moved)
        self.assertEqual(self.get("/api/state").json["plan"]["id"], adj["id"])
        run_id = self.post("/api/apply", {"plan_id": adj["id"]}).json["run_id"]
        self.assertEqual(self.wait_run(run_id)["status"], "done")
        self.assertTrue((self.root / "Trips" / "holiday.jpg").exists())
        self.assertTrue((self.root / "notes.md").exists())

    def test_run_log_reading_ignores_aborted_moves_and_reports_skips(self):
        state = Path(os.environ["TIDY_FOLDER_STATE"])
        (state / "runs").mkdir(parents=True)
        t = str(self.root)
        lines = [
            {"type": "run", "run_id": "r1", "target": t, "applied_at": "2026-12-01T10:00:00"},
            {"type": "move", "src": t + "/a.txt", "dst": t + "/Documents/a.txt"},
            {"type": "move-abort", "src": t + "/a.txt", "dst": t + "/Documents/a.txt"},
            {"type": "move", "src": t + "/a.txt", "dst": t + "/Documents/a (2).txt"},
            {"type": "skip", "src": t + "/b.txt", "why": "missing"},
        ]
        (state / "runs" / "r1.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
        run = self.get("/api/run?id=r1").json
        self.assertEqual(run["moves"], [["a.txt", "Documents/a (2).txt"]])
        self.assertEqual(run["skipped"], [["b.txt", "missing"]])
        self.assertNotEqual(run["status"], "done")  # no `done` line yet, nothing running
        with open(state / "runs" / "r1.jsonl", "a") as f:
            f.write(json.dumps({"type": "done"}) + "\n")
        self.assertEqual(self.get("/api/run?id=r1").json["status"], "done")

    def test_apply_in_background_keeps_server_responsive(self):
        plan = self.post("/api/plan", {"folder": str(self.root)}).json
        gate, entered = threading.Event(), threading.Event()
        real = server.service.run_apply

        def slow(plan_id):
            entered.set()
            gate.wait(10)
            return real(plan_id)

        with mock.patch.object(server.service, "run_apply", slow):
            run_id = self.post("/api/apply", {"plan_id": plan["id"]}).json["run_id"]
            self.assertTrue(entered.wait(5))
            self.assertEqual(self.get("/api/state").json["run"]["status"], "running")
            self.assertEqual(self.get("/api/run?id=" + run_id).json["status"], "running")
            # a second apply while one is running is refused
            self.assertEqual(self.post("/api/apply", {"plan_id": plan["id"]}).status, 409)
            gate.set()
            self.assertEqual(self.wait_run(run_id)["status"], "done")

    def test_apply_failure_reports_error(self):
        plan = self.post("/api/plan", {"folder": str(self.root)}).json
        with mock.patch.object(server.service, "run_apply", side_effect=RuntimeError("disk gone")):
            run_id = self.post("/api/apply", {"plan_id": plan["id"]}).json["run_id"]
            run = self.wait_run(run_id)
        self.assertEqual(run["status"], "error")
        self.assertIn("disk gone", run["error"])

    def test_changes_saves_nothing(self):
        self.assertIsNone(self.get("/api/changes?folder=" + str(self.root)).json)
        self.post("/api/plan", {"folder": str(self.root)})
        (self.root / "new.txt").write_text("hi")
        n = len(self.get("/api/history?folder=" + str(self.root)).json["snapshots"])
        diff = self.get("/api/changes?folder=" + str(self.root)).json
        self.assertIn("new.txt", diff["added"])
        self.assertEqual(len(self.get("/api/history?folder=" + str(self.root)).json["snapshots"]), n)
        self.assertEqual(self.get("/api/changes").status, 400)  # folder missing


class SchedulePickRevealDemoTests(ServerCase):
    @unittest.skipIf(platforms.SCHEDULES_NOTE, "schedules are Mac-only for now")
    def test_schedules_add_list_remove(self):
        self.assertEqual(self.get("/api/schedules").json["schedules"], [])
        with mock.patch.object(server.service.sched, "kickstart") as k:
            r = self.post("/api/schedules", {"folder": str(self.root), "every": "week",
                                             "weekday": "sun", "at": "09:30", "by": "none",
                                             "load": False})
        self.assertEqual(r.status, 200, r.body)
        self.assertFalse(k.called)  # load false: launchctl never touched
        self.assertTrue(r.json["label"].startswith("com.tidy-folder."))
        items = self.get("/api/schedules").json["schedules"]
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["every"], items[0]["weekday"], items[0]["at"]),
                         ("week", "sun", "09:30"))
        d = self.req("DELETE", "/api/schedules", {"folder": str(self.root), "unload": False})
        self.assertEqual(d.status, 200, d.body)
        self.assertEqual(self.get("/api/schedules").json["schedules"], [])

    def test_schedule_errors(self):
        r = self.post("/api/schedules", {"folder": str(self.root), "every": "day",
                                         "at": "25:99", "load": False})
        self.assertEqual(r.status, 400)
        r = self.post("/api/schedules", {"folder": str(Path.home()), "every": "day",
                                         "at": "09:00", "load": False})
        self.assertEqual(r.status, 400)
        r = self.req("DELETE", "/api/schedules", {"folder": "/nope", "unload": False})
        self.assertEqual(r.status, 400)

    def test_schedule_uses_shared_flow(self):
        with mock.patch.object(server.service, "add_schedule_flow",
                               return_value={"label": "com.tidy-folder.x", "plist": "p",
                                             "log": "l"}) as m:
            r = self.post("/api/schedules", {"folder": str(self.root), "every": "day",
                                             "at": "09:00"})
        self.assertEqual(r.status, 200)
        kw = m.call_args
        self.assertEqual(kw.kwargs.get("load", True), True)

    def test_pick_folder(self):
        with mock.patch.object(server, "_choose_folder", return_value="/tmp/x\n"):
            self.assertEqual(self.post("/api/pick-folder").json, {"folder": "/tmp/x"})
        with mock.patch.object(server, "_choose_folder", return_value="/tmp/y/"):
            self.assertEqual(self.post("/api/pick-folder").json, {"folder": "/tmp/y"})
        with mock.patch.object(server, "_choose_folder", return_value=None):
            self.assertEqual(self.post("/api/pick-folder").json, {"cancelled": True})
        with mock.patch.object(server, "_choose_folder", return_value=""):
            self.assertEqual(self.post("/api/pick-folder").json, {"cancelled": True})

    def test_choose_folder_runs_osascript(self):
        mac = mock.patch.multiple(platforms, IS_MAC=True, IS_WINDOWS=False)
        mac.start()
        self.addCleanup(mac.stop)
        cp = subprocess.CompletedProcess([], 0, stdout="/Users/x/Desktop/\n", stderr="")
        with mock.patch.object(server.subprocess, "run", return_value=cp) as m:
            self.assertEqual(server._choose_folder(), "/Users/x/Desktop/\n")
        argv = m.call_args[0][0]
        self.assertEqual(argv[:2], ["osascript", "-e"])
        self.assertIn("choose folder", argv[2])
        cancel = subprocess.CompletedProcess([], 1, stdout="",
                                             stderr="execution error: User canceled. (-128)")
        with mock.patch.object(server.subprocess, "run", return_value=cancel):
            self.assertIsNone(server._choose_folder())
        bad = subprocess.CompletedProcess([], 1, stdout="", stderr="something broke")
        with mock.patch.object(server.subprocess, "run", return_value=bad):
            with self.assertRaises(RuntimeError):
                server._choose_folder()

    def test_reveal_only_inside_plan_target(self):
        with mock.patch.object(server, "_reveal_path") as m:
            self.assertEqual(self.post("/api/reveal", {"path": str(self.root)}).status, 403)  # no plan
            self.post("/api/plan", {"folder": str(self.root)})
            ok = self.post("/api/reveal", {"path": str(self.root / "holiday.jpg")})
            self.assertEqual(ok.status, 200, ok.body)
            self.assertTrue(m.called)
            m.reset_mock()
            self.assertEqual(self.post("/api/reveal", {"path": "/etc/hosts"}).status, 403)
            self.assertEqual(self.post("/api/reveal", {"path": str(self.tmp)}).status, 403)
            esc = str(self.root / ".." / "state")
            self.assertEqual(self.post("/api/reveal", {"path": esc}).status, 403)
            if CAN_SYMLINK:
                link = self.root / "sneaky"
                os.symlink(str(self.tmp), link)
                self.assertEqual(self.post("/api/reveal", {"path": str(link / "state")}).status, 403)
            self.assertFalse(m.called)
            # a relative path is read as relative to the target
            rel = self.post("/api/reveal", {"path": "holiday.jpg"})
            self.assertEqual(rel.status, 200)

    def test_reveal_uses_open_dash_r(self):
        with mock.patch.multiple(platforms, IS_MAC=True, IS_WINDOWS=False), \
                mock.patch.object(server.subprocess, "run") as m:
            server._reveal_path(Path("/tmp/a b"))
        self.assertEqual(m.call_args[0][0], ["open", "-R", str(Path("/tmp/a b"))])

    def test_demo(self):
        plan = self.post("/api/demo").json
        self.assertGreaterEqual(len(plan["moves"]), 25)
        self.assertEqual([g["names"] for g in plan["duplicates"]],
                         [["Electricity Bill Nov (1).pdf", "Electricity Bill Nov.pdf"]])
        target = Path(plan["target"])
        self.assertTrue(target.is_dir())
        self.assertEqual(target.name, "Desktop")
        self.assertIn(str(Path(os.environ["TIDY_FOLDER_STATE"]).resolve() / "demo"), str(target))
        self.assertEqual(self.get("/api/state").json["plan"]["id"], plan["id"])
        before = tree(target)
        run_id = self.post("/api/apply", {"plan_id": plan["id"]}).json["run_id"]
        self.assertEqual(self.wait_run(run_id)["status"], "done")
        self.post("/api/undo", {"run_id": run_id})
        self.assertEqual(tree(target), before)


class PreloadedDemoTests(ServerCase):
    demo = True

    def test_demo_preloaded(self):
        s = self.get("/api/state").json
        self.assertTrue(s["demo"])
        self.assertGreaterEqual(len(s["plan"]["moves"]), 25)


class MakeServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self._env = dict(os.environ)
        os.environ["TIDY_FOLDER_STATE"] = str(self.tmp / "state")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_port_fallback_and_fresh_tokens(self):
        a, url_a = server.make_server(port=0)
        busy = a.server_address[1]
        b, url_b = server.make_server(port=busy)
        try:
            self.assertNotEqual(b.server_address[1], busy)
            self.assertLessEqual(b.server_address[1], busy + 20)
            self.assertNotEqual(url_a.split("?t=")[1], url_b.split("?t=")[1])
        finally:
            for s in (a, b):
                s.server_close()

    def test_no_free_port_raises(self):
        with mock.patch.object(server, "_Server", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                server.make_server(port=9000)


class DemoFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self._env = dict(os.environ)
        os.environ["TIDY_FOLDER_STATE"] = str(self.tmp / "state")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_demo_folder_contents(self):
        d = demo.make_demo_folder(self.tmp / "Desktop")
        names = os.listdir(d)
        self.assertGreaterEqual(len(names), 38)
        self.assertGreaterEqual(sum(n.startswith("Screenshot") for n in names), 10)
        for ext in (".p8", ".crdownload", ".docx", ".pdf", ".dmg", ".zip", ".mp4", ".mp3"):
            self.assertTrue(any(n.endswith(ext) for n in names), ext)
        self.assertTrue(any(n.startswith(".") for n in names))
        self.assertTrue((d / "Images" / "photo.png").exists() and (d / "photo.png").exists())
        self.assertEqual(sum((d / n).is_dir() for n in names), 3)  # 2 subfolders + Images
        png = next(d.glob("Screenshot*.png")).read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")

    def test_demo_has_no_personal_names_or_test_imports(self):
        src = (SKILL / "scripts" / "demo.py").read_text()
        self.assertNotIn("fixtures", src)
        d = demo.make_demo_folder(self.tmp / "Desktop")
        people = ("john", "mary", "alex", "david", "sarah", "michael")
        self.assertFalse(any(p in n.lower() for n in os.listdir(d) for p in people))

    def test_demo_plan_classifies_everything(self):
        d = demo.make_demo_folder(self.tmp / "state" / "demo" / "t1" / "Desktop")
        import service
        plan = service.make_plan(d)
        dests = {m["dest_dir"] for m in plan["moves"]}
        for want in ("Screenshots", "Images", "Videos", "Audio", "Installers", "Archives"):
            self.assertIn(want, dests)
        clash = next(m for m in plan["moves"] if m["name"] == "photo.png")
        self.assertEqual(clash["dest_name"], "photo (2).png")
        reasons = {s["reason"] for s in plan["skipped"]}
        self.assertTrue({"folder", "hidden", "key file", "unfinished download"} <= reasons)


class CheckTargetDemoExceptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self._env = dict(os.environ)
        os.environ["TIDY_FOLDER_STATE"] = str(self.tmp / "state")

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_only_demo_dir_under_state_is_allowed(self):
        state = self.tmp / "state"
        for sub in ("demo/t1/Desktop", "plans", "runs", "snapshots", "demo"):
            (state / sub).mkdir(parents=True, exist_ok=True)
        self.assertEqual(runs.check_target(state / "demo" / "t1" / "Desktop"),
                         state / "demo" / "t1" / "Desktop")
        for bad in ("plans", "runs", "snapshots", "demo"):
            with self.assertRaises(runs.UnsafeTarget, msg=bad):
                runs.check_target(state / bad)
        with self.assertRaises(runs.UnsafeTarget):
            runs.check_target(state)


class ServeCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.env = dict(os.environ, TIDY_FOLDER_STATE=str(self.tmp / "state"),
                        TIDY_FOLDER_AGENTS_DIR=str(self.tmp / "agents"),
                        TIDY_FOLDER_NO_NOTIFY="1")
        self.root = self.tmp / "messy"
        make_messy_folder(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, *args):
        p = subprocess.Popen([sys.executable, str(TIDY), "serve", "--port", "0"] + list(args),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             env=self.env)
        line = p.stdout.readline()
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(), p.stdout.close(),
                                 p.stderr.close()))
        return p, line.strip()

    def api(self, url, path):
        base, token = url.split("/?t=")
        c = http.client.HTTPConnection(base.replace("http://", ""), timeout=10)
        c.request("GET", path, headers={"X-Tidy-Token": token})
        r = c.getresponse()
        data = json.loads(r.read())
        c.close()
        return data

    def stop_clean(self, p):
        """Ctrl-C and a clean exit. Windows cannot send SIGINT to one process (Ctrl-C goes to
        the whole console), so there the process is terminated; the clean KeyboardInterrupt
        path is covered in-process by test_serve_open_uses_webbrowser."""
        if platforms.IS_WINDOWS:
            p.terminate()
            p.wait(10)
            return
        import signal
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.wait(10), 0)

    def test_serve_prints_url_preloads_folder_and_exits_clean_on_sigint(self):
        import signal
        p, url = self.start("--folder", str(self.root))
        self.assertRegex(url, r"^http://127\.0\.0\.1:\d+/\?t=[A-Za-z0-9_-]+$")
        state = self.api(url, "/api/state")
        self.assertEqual(Path(state["plan"]["target"]), self.root)
        self.assertFalse(state["demo"])
        self.stop_clean(p)

    def test_serve_demo(self):
        import signal
        p, url = self.start("--demo")
        state = self.api(url, "/api/state")
        self.assertTrue(state["demo"])
        self.assertGreaterEqual(len(state["plan"]["moves"]), 25)
        self.stop_clean(p)

    def test_serve_open_uses_webbrowser(self):
        import tidy
        with mock.patch.object(tidy.server, "make_server") as ms, \
                mock.patch.object(tidy.webbrowser, "open") as wo:
            srv = mock.Mock()
            srv.serve_forever.side_effect = KeyboardInterrupt
            ms.return_value = (srv, "http://127.0.0.1:1/?t=abc")
            self.assertEqual(tidy.main(["serve", "--open"]), 0)
        wo.assert_called_once_with("http://127.0.0.1:1/?t=abc")
        srv.server_close.assert_called()

    def test_serve_bad_folder_is_clean_error(self):
        p = subprocess.run([sys.executable, str(TIDY), "serve", "--port", "0", "--folder",
                            str(Path.home())], capture_output=True, text=True, env=self.env,
                           timeout=20)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
