"""Factory line's app check: apprun.py starts, tries and stops an app, and a run can't finish without it."""
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import time
import unittest

from helpers import SCRIPTS, ProjectCase, run_cli
from test_panel import stage_of, view_of

import fm

APPRUN = SCRIPTS / "apprun.py"
APP = """
import http.server, os, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/die": os._exit(3)
        self.send_response(500 if self.path == "/broken" else 404 if self.path == "/none" else 200)
        self.end_headers(); self.wfile.write(b"hello")
    def log_message(self, *a): pass
print("app log line", flush=True)
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestAppRun(ProjectCase):
    def setUp(self):
        super().setUp()
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/"
        self.py = shlex.quote(sys.executable)
        (self.project / "app.py").write_text(APP, encoding="utf-8")
        self.start = f"{self.py} app.py {self.port}"

    def get(self, path, want="200"):
        code = (f"import urllib.request as u; r = u.build_opener(u.ProxyHandler({{}})).open('{self.url}{path}'); "
                f"assert r.status == {want}")
        return f"{self.py} -c {shlex.quote(code)}"

    def apprun(self, *extra, start=None, ready=None, check="true"):
        r = subprocess.run([sys.executable, str(APPRUN), "--start", start or self.start, "--ready", ready or self.url,
                            "--check", check, *extra], cwd=self.project, capture_output=True, text=True, timeout=40, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def assert_stopped(self):
        with socket.socket() as s:
            self.assertNotEqual(s.connect_ex(("127.0.0.1", self.port)), 0, "the app was left running")

    def test_pass_and_fail(self):
        code, out = self.apprun(check=self.get(""))
        self.assertEqual(code, 0, out)
        self.assertIn("check passed", out)
        self.assert_stopped()
        code, out = self.apprun(check="exit 7")
        self.assertEqual(code, 7, out)
        self.assertIn("app log line", out)
        self.assert_stopped()

    def test_an_app_that_does_not_start(self):
        code, out = self.apprun(start="echo no such module; exit 4")
        self.assertEqual(code, 70, out)
        self.assertIn("stopped with exit 4", out)
        self.assertIn("no such module", out)
        code, out = self.apprun("--wait", "1", start="sleep 30")
        self.assertEqual(code, 70, out)
        self.assertIn("did not answer within 1 s", out)
        code, out = self.apprun("--wait", "1", ready=self.url + "broken")
        self.assertEqual(code, 70, out)
        self.assert_stopped()

    def test_a_404_still_means_it_is_up(self):
        self.assertEqual(self.apprun(ready=self.url + "none")[0], 0)

    def test_an_app_that_crashes_during_the_check(self):
        code, out = self.apprun(check=self.get("die") + "; true")  # the check itself says all is well
        self.assertEqual(code, 71, out)

    def test_a_check_that_hangs(self):
        code, out = self.apprun("--timeout", "1", check="sleep 30")
        self.assertEqual(code, 124, out)
        self.assert_stopped()

    def test_never_tests_an_app_that_was_already_there(self):
        other = subprocess.Popen([sys.executable, "app.py", str(self.port)], cwd=self.project,
                                 stdout=subprocess.DEVNULL)
        try:
            for _ in range(100):
                with socket.socket() as s:
                    if s.connect_ex(("127.0.0.1", self.port)) == 0:
                        break
                time.sleep(0.05)
            code, out = self.apprun()
            self.assertEqual(code, 72, out)
            self.assertIsNone(other.poll())  # and leaves it alone
        finally:
            other.kill()
            other.wait()

    @unittest.skipUnless(os.name == "posix", "process groups")
    def test_stops_what_the_start_command_started(self):
        code, out = self.apprun(start=f"{self.start} & wait")
        self.assertEqual(code, 0, out)
        self.assert_stopped()
        code, out = self.apprun(start=f"{self.start} &")  # the start command ends, the app stays
        self.assertEqual(code, 0, out)
        self.assert_stopped()

    def test_only_this_computer(self):
        for bad in ("https://example.com/", "localhost:3000", "http://localhost.example.com/", "file:///x",
                    "http://localhost:x/", "http://127.0.0.1@example.com/"):
            code, out = self.apprun(ready=bad)
            self.assertEqual(code, 64, (bad, out))


class TestAppCheckGate(ProjectCase):
    def setUp(self):
        super().setUp()
        fm.start_run(self.project, "factory-line", "add a page", "person", "", None, None, None)
        fm.write_handoff(self.project, "builder", [])

    def tried(self, code=0, agent="app-check", command=None):
        command = command or f'python3 "{APPRUN}" --start "npm start" --ready http://localhost:3000/ --check "node t.js"'
        fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": command, "exit_code": code}, agent)

    def refused(self, words):
        with self.assertRaises(fm.FormationError) as e:
            fm.stop_run(self.project, "done")
        self.assertIn(words, str(e.exception))
        self.assertIn("Fix:", str(e.exception))

    def test_done_needs_a_pass_on_the_final_code(self):
        self.refused("has not started the app")
        self.tried(agent="builder")          # the builder's own try doesn't count
        self.refused("has not started the app")
        self.tried(1)
        self.refused("its last try failed")
        self.tried(0)
        fm.write_handoff(self.project, "builder", [])  # a later build: the old pass is stale
        self.refused("has not started the app")
        self.tried(0)
        fm.stop_run(self.project, "done")

    def test_skipping_needs_a_reason(self):
        fm.set_agent(self.project, "app-check", "stopped")
        self.refused("has not started the app")
        fm.set_agent(self.project, "app-check", "stopped", "a library, nothing to start")
        self.assertIn("app not tried: a library, nothing to start", run_cli(self.project, "risk").stdout)
        fm.stop_run(self.project, "done")

    def test_a_failed_run_can_always_stop(self):
        fm.stop_run(self.project, "failed")

    def test_what_counts_as_an_app_run(self):
        good = f"python3 {APPRUN.as_posix()} --start 'a && b | c' --ready u --check d"
        for cmd in (good, f'cd "/my app" && {good}', f"PORT=3001 {good} 2>&1", good.replace(" --ready", " \\\n --ready")):
            self.assertTrue(fm.is_app_run({"data": {"command": cmd}}), cmd)
        for cmd in (good + " || true", good + "; true", good + " | tail -5", good + "\ntrue", f"echo {APPRUN}",
                    good.replace(APPRUN.as_posix(), "/tmp/apprun.py"), "npm test", "python3 'x", None):
            self.assertFalse(fm.is_app_run({"data": {"command": cmd}}), cmd)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_panel_shows_the_app_being_tried(self):
        fm.set_agent(self.project, "app-check", "working")
        self.tried(1)
        d = fm.run_dir(self.project, fm.load_run(self.project)["id"])
        v = view_of("solo", events_text=(d / "events.jsonl").read_text(encoding="utf-8"),
                    live_patch=json.loads((d / "run.json").read_text(encoding="utf-8")))
        self.assertIn("trying the running app", v["now"])
        step = v["details"]["app-check"]["steps"][-1]
        self.assertEqual((step["text"], step["failed"]), ("Started the app and tried it", True))
        self.assertIn("4 Try app", stage_of(v, 560)["source"])


if __name__ == "__main__":
    unittest.main()
