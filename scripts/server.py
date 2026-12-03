"""Local web server for tidy-folder. Standard library only.

A thin JSON API over service.py plus the static page in dashboard/. It listens on
127.0.0.1 only. Because it can move files, every /api/ request must carry the
random per-run token, a Host header naming this server, and (if the browser sends
one) an Origin naming this server. Files are moved only by runs.py, through
service.run_apply and service.run_undo.
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import os
import re
import secrets
import subprocess
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import demo as demo_mod
import platforms
import runs
import schedule as sched
import service
import snapshots

VERSION = 1
MAX_BODY = 1024 * 1024
DASHBOARD = (Path(__file__).resolve().parent.parent / "dashboard")
OSASCRIPT_PICK = 'POSIX path of (choose folder with prompt "Choose a folder to tidy")'
_RUN_ID = re.compile(r"[A-Za-z0-9._-]+")


class ApiError(Exception):
    def __init__(self, status, message):
        Exception.__init__(self, message)
        self.status = status


class _State:
    """The current plan and run. One lock guards both."""

    def __init__(self):
        self.lock = threading.Lock()
        self.plan = None
        self.run = None  # {"id", "status": running|done|error, "error"}


# ---------------------------------------------------------------- the desktop's own dialogs

POWERSHELL_PICK = (
    "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$o = New-Object System.Windows.Forms.Form; $o.TopMost = $true; $o.ShowInTaskbar = $false; "
    "$o.Opacity = 0; $o.Width = 0; $o.Height = 0; "
    "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
    "$d.Description = 'Choose a folder to tidy'; $d.ShowNewFolderButton = $false; "
    "if ($d.ShowDialog($o) -eq [System.Windows.Forms.DialogResult]::OK) "
    "{ [Console]::Out.Write($d.SelectedPath); exit 0 } else { exit 128 }")
PICK_CANCELLED = 128

# Content types for the page's own files. The registry on some Windows machines maps .js
# or .css to text/plain, and with nosniff the browser would then refuse them.
_STATIC_TYPES = {".html": "text/html", ".css": "text/css", ".js": "application/javascript",
                 ".mjs": "application/javascript", ".json": "application/json",
                 ".svg": "image/svg+xml", ".png": "image/png", ".gif": "image/gif",
                 ".ico": "image/x-icon", ".woff2": "font/woff2"}


def _static_type(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    ctype = _STATIC_TYPES.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
        ctype += "; charset=utf-8"
    return ctype


def _system_exe(*parts) -> str:
    """A Windows system program by its full path: a bare name is also looked up in the
    working folder, which may be the folder being tidied."""
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), *parts)


def _choose_folder():
    """Show the system's folder picker. The chosen path, or None if cancelled."""
    if platforms.IS_MAC:
        p = subprocess.run(["osascript", "-e", OSASCRIPT_PICK], capture_output=True, text=True)
        if p.returncode == 0:
            return p.stdout
        if "-128" in (p.stderr or ""):  # "User canceled."
            return None
        raise RuntimeError((p.stderr or "").strip() or "the folder picker failed")
    if platforms.IS_WINDOWS:
        exe = _system_exe("System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        p = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Sta", "-Command", POWERSHELL_PICK],
                           capture_output=True, timeout=600,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if p.returncode == 0:
            return platforms.web_path(p.stdout.decode("utf-8-sig", "replace")) or None
        if p.returncode == PICK_CANCELLED:
            return None
        raise RuntimeError(p.stderr.decode("utf-8", "replace").strip() or "the folder picker failed")
    raise RuntimeError("there is no folder picker here; type the folder's path instead")


def _reveal_path(path):
    """Show a path in Finder or Explorer. Reveals it; never opens or launches anything."""
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 15}
    if platforms.IS_MAC:
        subprocess.run(["open", "-R", str(path)], **quiet)
    elif platforms.IS_WINDOWS:
        subprocess.run('"%s" /select,"%s"' % (_system_exe("explorer.exe"), path), **quiet)
    else:
        subprocess.run(["xdg-open", str(Path(path).parent)], **quiet)


# ---------------------------------------------------------------- helpers

def _within(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


def _is_demo(plan) -> bool:
    if not plan:
        return False
    try:
        demo_root = runs.state_dir().expanduser().resolve() / "demo"
        return _within(Path(plan["target"]).resolve(), demo_root)
    except OSError:
        return False


def _make_demo_plan():
    stamp = "%s-%s" % (datetime.now().strftime("%Y%m%d-%H%M%S"), secrets.token_hex(2))
    folder = demo_mod.make_demo_folder(runs.state_dir() / "demo" / stamp / "Desktop")
    return service.make_plan(folder, "none", False, source="demo")


def _rel(path, base):
    try:
        return str(Path(path).relative_to(base))
    except ValueError:
        return str(path)


def _web_paths(obj):
    """The page splits paths on '/', so on Windows every string goes out with forward slashes
    (a backslash cannot be part of a Windows file name, so it is always a separator)."""
    if isinstance(obj, str):
        return platforms.web_path(obj)
    if isinstance(obj, list):
        return [_web_paths(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _web_paths(v) for k, v in obj.items()}
    return obj


def _need_str(body, key):
    v = body.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ApiError(400, "%s is required" % key)
    return v


# ---------------------------------------------------------------- API operations

class _Api:
    def __init__(self, state):
        self.s = state

    # -- state and plans
    def state(self, q, body):
        with self.s.lock:
            plan, run = self.s.plan, dict(self.s.run) if self.s.run else None
        return {"version": VERSION, "demo": _is_demo(plan), "plan": plan, "run": run,
                "os": platforms.KEY, "file_manager": platforms.FILE_MANAGER,
                "schedules_note": platforms.SCHEDULES_NOTE}

    def _set_plan(self, plan):
        with self.s.lock:
            self.s.plan = plan
        return plan

    def plan(self, q, body):
        by = body.get("by", "none")
        plan = service.make_plan(_need_str(body, "folder"), by if by else "none",
                                 bool(body.get("include_keys", False)))
        return self._set_plan(plan)

    def adjust(self, q, body):
        to = [tuple(t) for t in body.get("to") or []]
        skip = list(body.get("skip") or [])
        if any(len(t) != 2 for t in to):
            raise ApiError(400, "to must be a list of [name, destination] pairs")
        return self._set_plan(service.adjust(_need_str(body, "plan_id"), to=to, skip=skip))

    def demo(self, q, body):
        return self._set_plan(_make_demo_plan())

    # -- apply and run
    def apply(self, q, body):
        plan_id = _need_str(body, "plan_id")
        with self.s.lock:
            current = self.s.plan["id"] if self.s.plan else None
        if plan_id != current:
            raise ApiError(409, "that is not the plan on screen; plan again first")
        plan = service.load_applicable(plan_id)
        run_id = plan["id"]
        if (runs.state_dir() / "runs" / ("%s.jsonl" % run_id)).exists():
            raise runs.PlanError("plan %s has already been applied" % run_id)
        with self.s.lock:
            if self.s.run and self.s.run["status"] == "running":
                raise runs.PlanError("a tidy is already running")
            self.s.run = {"id": run_id, "status": "running", "error": None}
        threading.Thread(target=self._apply_bg, args=(run_id,), daemon=True).start()
        return {"run_id": run_id}

    def _apply_bg(self, run_id):
        try:
            service.run_apply(run_id)
            status, error = "done", None
        except Exception as e:  # reported through /api/run, never a crash
            status, error = "error", str(e) or type(e).__name__
        with self.s.lock:
            if self.s.run and self.s.run["id"] == run_id:
                self.s.run.update(status=status, error=error)

    def run(self, q, body):
        run_id = (q.get("id") or [""])[0]
        if not _RUN_ID.fullmatch(run_id):
            raise ApiError(404, "no such run")
        path = runs.state_dir() / "runs" / ("%s.jsonl" % run_id)
        lines = runs._read_log(path) if path.is_file() else []
        with self.s.lock:
            cur = dict(self.s.run) if self.s.run and self.s.run["id"] == run_id else None
        if not lines and not cur:
            raise ApiError(404, "no such run")
        head = next((ln for ln in lines if ln.get("type") == "run"), {})
        try:
            total = len(runs.load_plan(run_id)["moves"])
        except Exception:
            total = None
        target = head.get("target") or (self.s.plan or {}).get("target") or ""
        moves = [[_rel(a, target), _rel(b, target)] for a, b in runs._effective_moves(lines)]
        skipped = [[_rel(ln.get("src", ""), target), ln.get("why", "")]
                   for ln in lines if ln.get("type") == "skip"]
        error = None
        if cur and cur["status"] == "error":
            status, error = "error", cur["error"]
        elif any(ln.get("type") == "done" for ln in lines):
            status = "done"
        elif cur and cur["status"] == "running":
            status = "running"
        else:
            status, error = "error", "the run did not finish"
        return {"id": run_id, "status": status, "total": total, "moves": moves,
                "skipped": skipped, "error": error}

    def undo(self, q, body):
        with self.s.lock:
            if self.s.run and self.s.run["status"] == "running":
                raise runs.PlanError("a tidy is running; wait for it to finish")
        run_id = body.get("run_id")
        if run_id is not None and not isinstance(run_id, str):
            raise ApiError(400, "run_id must be a string")
        return service.run_undo(run_id, dry_run=bool(body.get("dry_run", False)))

    # -- history and changes
    def history(self, q, body):
        folder = (q.get("folder") or [""])[0]
        return {"runs": runs.list_runs(),
                "snapshots": snapshots.list_snapshots(folder) if folder else []}

    def changes(self, q, body):
        folder = (q.get("folder") or [""])[0]
        if not folder:
            raise ApiError(400, "folder is required")
        return service.changes(folder)

    # -- schedules
    def schedules_get(self, q, body):
        return {"schedules": sched.list_schedules(), "note": platforms.SCHEDULES_NOTE}

    def schedules_post(self, q, body):
        return service.add_schedule_flow(
            _need_str(body, "folder"), body.get("every"), body.get("at"),
            weekday=body.get("weekday") or None, day=body.get("day"),
            by=body.get("by") or "none", load=bool(body.get("load", True)))

    def schedules_delete(self, q, body):
        target = body.get("folder") or body.get("label")
        if not isinstance(target, str) or not target:
            raise ApiError(400, "folder is required")
        return sched.remove_schedule(target, unload=bool(body.get("unload", True)))

    # -- Finder
    def pick_folder(self, q, body):
        chosen = _choose_folder()
        chosen = (chosen or "").strip("\r\n")
        if not chosen:
            return {"cancelled": True}
        if len(chosen) > 1 and not re.fullmatch(r"[A-Za-z]:/", chosen):  # keep "C:/", a drive root
            chosen = chosen.rstrip("/")
        return {"folder": chosen}

    def reveal(self, q, body):
        raw = _need_str(body, "path")
        with self.s.lock:
            plan = self.s.plan
        if not plan:
            raise ApiError(403, "there is no current plan")
        target = Path(plan["target"]).resolve()
        p = Path(raw)
        if not p.is_absolute():
            p = target / p
        p = p.resolve()
        if not _within(p, target):
            raise ApiError(403, "that path is outside the folder being tidied")
        if not os.path.lexists(p):
            raise ApiError(404, "no such file")
        _reveal_path(p)
        return {"ok": True}


def _routes(api):
    return {
        "/api/state": {"GET": api.state},
        "/api/plan": {"POST": api.plan},
        "/api/adjust": {"POST": api.adjust},
        "/api/apply": {"POST": api.apply},
        "/api/run": {"GET": api.run},
        "/api/undo": {"POST": api.undo},
        "/api/history": {"GET": api.history},
        "/api/changes": {"GET": api.changes},
        "/api/schedules": {"GET": api.schedules_get, "POST": api.schedules_post,
                           "DELETE": api.schedules_delete},
        "/api/pick-folder": {"POST": api.pick_folder},
        "/api/reveal": {"POST": api.reveal},
        "/api/demo": {"POST": api.demo},
    }


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "TidyFolder"
    sys_version = ""

    def log_message(self, *args):  # silent: the token travels in a URL and headers
        pass

    # -- plumbing
    def _send(self, status, body, ctype, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj, extra=None):
        if platforms.IS_WINDOWS:
            obj = _web_paths(obj)
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, data, "application/json; charset=utf-8", extra)

    def _fail(self, status, message, extra=None):
        self._json(status, {"error": message}, extra)

    def _allowed_hosts(self):
        port = self.server.server_address[1]
        return ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _read_body(self):
        raw = self.headers.get("Content-Length")
        if raw is None:
            return {}
        try:
            n = int(raw)
        except ValueError:
            raise ApiError(400, "bad Content-Length")
        if n < 0:
            raise ApiError(400, "bad Content-Length")
        if n > MAX_BODY:
            left = min(n, 8 * MAX_BODY)  # drain so the client can read our answer
            while left > 0:
                chunk = self.rfile.read(min(65536, left))
                if not chunk:
                    break
                left -= len(chunk)
            raise ApiError(413, "request body is larger than 1 MB")
        data = self.rfile.read(n) if n else b""
        if not data.strip():
            return {}
        try:
            body = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "the body is not valid JSON")
        if not isinstance(body, dict):
            raise ApiError(400, "the body must be a JSON object")
        return body

    # -- dispatch
    def _dispatch(self, method):
        try:
            if self.headers.get("Host") not in self._allowed_hosts():
                return self._fail(403, "bad Host header")
            parts = urlsplit(self.path)
            path = parts.path
            if path.startswith("/api/") or path == "/api":
                return self._api(method, path, parts.query)
            if method != "GET":
                return self._fail(405, "method not allowed", {"Allow": "GET"})
            return self._static(path)
        except ApiError as e:
            self._fail(e.status, str(e))
        except runs.UnsafeTarget as e:
            self._fail(400, str(e))
        except runs.PlanError as e:
            self._fail(409, str(e))
        except ValueError as e:
            self._fail(400, str(e))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            self._fail(500, str(e) or type(e).__name__)

    def _api(self, method, path, query):
        origin = self.headers.get("Origin")
        if origin is not None and origin not in ["http://" + h for h in self._allowed_hosts()]:
            return self._fail(403, "bad Origin header")
        given = self.headers.get("X-Tidy-Token") or ""
        if not hmac.compare_digest(given.encode("utf-8"), self.server.token.encode("utf-8")):
            return self._fail(403, "missing or wrong token")
        handlers = self.server.routes.get(path)
        if handlers is None:
            return self._fail(404, "no such API path")
        fn = handlers.get(method)
        if fn is None:
            return self._fail(405, "method not allowed",
                              {"Allow": ", ".join(sorted(handlers))})
        body = self._read_body() if method in ("POST", "DELETE") else {}
        self._json(200, fn(parse_qs(query), body))

    def _static(self, path):
        if path == "/":
            rel = "index.html"
        elif path.startswith("/static/"):
            rel = unquote(path[len("/static/"):])
        else:
            return self._fail(404, "not found")
        base = self.server.dashboard.resolve()
        try:
            full = (base / rel).resolve()
        except (OSError, ValueError):
            return self._fail(404, "not found")
        if "\0" in rel or not _within(full, base) or not full.is_file():
            return self._fail(404, "not found")
        self._send(200, full.read_bytes(), _static_type(full.name))

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_OPTIONS(self):
        self._dispatch("OPTIONS")


class _Server(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets a second process bind a port that is already in use, so
    # the "try the next port" loop would never move on and a second launch would print a
    # URL whose token belongs to the first page.
    allow_reuse_address = not platforms.IS_WINDOWS


def make_server(port: int = 8777, demo: bool = False, folder=None, dashboard_dir=None):
    """Bind 127.0.0.1 (trying port .. port+20) and return (server, url with token).

    `folder` or `demo` preload a plan, made before anything is bound, so a refused
    folder raises cleanly. Port 0 asks the OS for a free port.
    """
    state = _State()
    if folder:
        state.plan = service.make_plan(folder)
    elif demo:
        state.plan = _make_demo_plan()
    token = secrets.token_urlsafe(24)
    last = None
    for p in ([0] if port == 0 else range(port, port + 21)):
        try:
            srv = _Server(("127.0.0.1", p), Handler)
            break
        except OSError as e:
            last = e
    else:
        raise last
    srv.daemon_threads = True
    srv.token = token
    srv.dashboard = Path(dashboard_dir) if dashboard_dir else DASHBOARD
    srv.routes = _routes(_Api(state))
    return srv, "http://127.0.0.1:%d/?t=%s" % (srv.server_address[1], token)
