"""Serve the live view page on 127.0.0.1, so it can read the run files.

Some browsers and app panes won't let a page opened from a file:// address load the run files beside
it (it then says "No runs yet"). `fm view` instead starts this small server for the project: it answers
only on 127.0.0.1, only for requests whose Host is that address (so a web page can't reach it by a DNS
trick), only for view.html and the runs' .js files, never through a link out of .formations/, and it
stops by itself after an hour with no requests.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import _write_atomic, fdir

IDLE_SECONDS = 3600
STATE_FILE = "view-server.json"


def _allowed(rel: str) -> bool:
    parts = rel.split("/")
    if rel == "view.html":
        return True
    return (len(parts) in (2, 3) and parts[0] == "runs" and rel.endswith(".js")
            and all(p and not p.startswith(".") for p in parts))


def make_handler(root: Path, port: int):
    real_root = os.path.realpath(root)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(root), **kw)

        def _refuse(self, code: int) -> None:
            self.send_error(code)

        def send_head(self):
            if self.headers.get("Host", "") not in hosts:
                self._refuse(403)
                return None
            rel = self.path.split("?", 1)[0].split("#", 1)[0].lstrip("/") or "view.html"
            if not _allowed(rel):
                self._refuse(404)
                return None
            full = os.path.realpath(os.path.join(real_root, rel))
            if not full.startswith(real_root + os.sep) or not os.path.isfile(full):
                self._refuse(404)
                return None
            self.path = "/" + rel
            return super().send_head()

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def list_directory(self, path):
            self._refuse(404)
            return None

        def do_POST(self):
            self._refuse(405)

        def log_message(self, *a):
            pass

    return Handler


def serve(project: Path, port: int, idle: float = IDLE_SECONDS) -> None:
    """Run the server in the foreground until it has had no request for `idle` seconds."""
    root = fdir(project)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(root, port))
    server.timeout = 5
    last = [time.time()]
    orig = server.finish_request

    def finish(request, address):
        last[0] = time.time()
        orig(request, address)

    server.finish_request = finish
    try:
        while time.time() - last[0] < idle:
            server.handle_request()
    finally:
        server.server_close()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _answers(port: int) -> bool:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy
        with opener.open(f"http://127.0.0.1:{port}/view.html", timeout=1) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def start_server(project: Path, fm_script: Path) -> str | None:
    """The http:// address of the project's view server, starting one if none answers. None if it
    can't start (the caller falls back to the file:// address)."""
    state = fdir(project) / STATE_FILE
    try:
        port = int(json.loads(state.read_text(encoding="utf-8")).get("port"))
        if _answers(port):
            return f"http://127.0.0.1:{port}/view.html"
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    port = _free_port()
    # no proxy for our own address
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
    own = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt"
           else {"start_new_session": True})
    try:
        subprocess.Popen([sys.executable, str(fm_script), "--project", str(project), "serve", "--port", str(port)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, **own)
    except OSError:
        return None
    for _ in range(30):
        if _answers(port):
            _write_atomic(state, json.dumps({"port": port}))
            return f"http://127.0.0.1:{port}/view.html"
        time.sleep(0.1)
    return None
