#!/usr/bin/env python3
"""Start the project's app, wait until it answers, run one check against it, then stop it.

    python3 apprun.py --start "npm run dev" --ready http://localhost:3000/ --check "python3 /tmp/check.py"

One command with one exit code, so the plugin can record it as proof:

    0        the app answered, stayed up, and the check passed
    70       the app never answered (it stopped, or the time ran out)
    71       the app stopped while the check ran
    72       something already answers at --ready, so the check would test the wrong app
    64       the command line is wrong
    other    the check's own exit code (124: the check ran out of time)

It only ever contacts this computer: --ready must be a localhost address.
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

USAGE, NOT_READY, APP_DIED, PORT_TAKEN, CHECK_TIMEOUT = 64, 70, 71, 72, 124
LOCAL = ("localhost", "127.0.0.1", "::1")
POSIX = os.name == "posix"


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # a redirect is an answer; following it could leave this computer
        return None


_OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)


def answers(url: str) -> bool:
    """The app gives any answer that isn't a server error (a login page or a 404 still means it is up)."""
    try:
        with _OPEN.open(url, timeout=2):
            return True
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (OSError, ValueError, urllib.error.URLError):
        return False
    except Exception:  # not HTTP at all, or a broken answer
        return False


def port_taken(url: str) -> bool:
    u = urlsplit(url)
    try:
        with socket.create_connection((u.hostname, u.port or (443 if u.scheme == "https" else 80)), timeout=1):
            return True
    except OSError:
        return False


def launch(command: str, **kw) -> subprocess.Popen:
    """Run a shell command in its own process group, so everything it starts can be stopped with it.

    Agents write commands for a Unix shell, so on Windows Git Bash's sh runs them when it is there."""
    sh = None if POSIX else shutil.which("sh")
    group = {"start_new_session": True} if POSIX else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return subprocess.Popen([sh, "-c", command] if sh else command, shell=not sh, stdin=subprocess.DEVNULL, **group, **kw)


def stop(proc: subprocess.Popen) -> None:
    """Stop the command and everything it started, even when the command itself has already ended."""
    if not POSIX:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        return
    for sig, wait in ((signal.SIGTERM, 5.0), (signal.SIGKILL, 2.0)):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            break
        end = time.monotonic() + wait
        while time.monotonic() < end:
            proc.poll()  # collect it, or its group never looks empty
            try:
                os.killpg(proc.pid, 0)
            except (ProcessLookupError, PermissionError):
                return
            time.sleep(0.05)
    proc.poll()


def tail(log, lines: int = 20) -> str:
    log.flush()
    log.seek(0, os.SEEK_END)
    log.seek(max(0, log.tell() - 20000))
    return "\n".join(log.read().decode("utf-8", "replace").splitlines()[-lines:])


def say(text: str) -> None:
    print(f"apprun: {text}", flush=True)


def run(start: str, ready: str, check: str, wait: float, timeout: float) -> int:
    if port_taken(ready):
        say(f"something already answers at {ready}, so this would test that app and not this code. "
            "Fix: stop it, or start the app on another port.")
        return PORT_TAKEN
    with tempfile.TemporaryFile() as log:
        app = launch(start, stdout=log, stderr=subprocess.STDOUT)
        checker = None
        try:
            end = time.monotonic() + wait
            while not answers(ready):
                gone = app.poll() is not None and not port_taken(ready)  # a start script may hand over and end
                if (gone and app.returncode != 0) or time.monotonic() > end:
                    why = f"stopped with exit {app.returncode}" if gone else f"did not answer within {wait:g} s"
                    say(f"the app {why} at {ready}. Its last output:")
                    print(tail(log), flush=True)
                    return NOT_READY
                time.sleep(0.2)
            say(f"the app answers at {ready}; running the check")
            checker = launch(check)
            try:
                code = checker.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                say(f"the check did not finish within {timeout:g} s")
                code = CHECK_TIMEOUT
            if not port_taken(ready):
                say("the app stopped while the check ran. Its last output:")
                print(tail(log), flush=True)
                return APP_DIED
            say(f"check {'passed' if code == 0 else f'failed (exit {code})'}")
            if code:
                print("apprun: the app's last output:\n" + tail(log), flush=True)
            return code if 0 <= code < 256 else 1
        finally:
            if checker is not None:
                stop(checker)
            stop(app)


def _seconds(text: str) -> float:
    n = float(text)
    if not 0 < n <= 540:
        raise argparse.ArgumentTypeError("must be more than 0 and at most 540 seconds")
    return n


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(USAGE, f"apprun: {message}\n")


def main(argv: list[str] | None = None) -> int:
    p = _Parser(prog="apprun.py", description="Start the app, check it, stop it. One exit code.")
    p.add_argument("--start", required=True, help="the command that starts the app")
    p.add_argument("--ready", required=True, help="a localhost address that answers once the app is up")
    p.add_argument("--check", required=True, help="the command that tries the app; exit 0 means it works")
    p.add_argument("--wait", type=_seconds, default=60, help="seconds the app may take to start (60)")
    p.add_argument("--timeout", type=_seconds, default=50, help="seconds the check may take (50)")
    a = p.parse_args(argv)
    try:
        u = urlsplit(a.ready)
        ok = u.scheme in ("http", "https") and u.hostname in LOCAL and (u.port is None or u.port > 0)
    except ValueError:
        ok = False
    if not ok:
        p.error("--ready must be an address on this computer, for example http://localhost:3000/")
    # being stopped from outside must stop the app too
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    return run(a.start, a.ready, a.check, a.wait, a.timeout)


if __name__ == "__main__":
    sys.exit(main())
