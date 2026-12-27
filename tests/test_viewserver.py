"""The view page served on 127.0.0.1: only the page and the run files, only to 127.0.0.1."""
import http.client
import os
import threading
import time
import unittest

from helpers import ProjectCase, run_cli

import fm
from fmlib import viewserver


class TestViewServer(ProjectCase):
    def setUp(self):
        super().setUp()
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        fm.view(self.project, open_page=False)
        self.port = viewserver._free_port()
        self.thread = threading.Thread(target=viewserver.serve, args=(self.project, self.port, 3), daemon=True)
        self.thread.start()
        for _ in range(50):
            if viewserver._answers(self.port):
                break
            time.sleep(0.05)

    def get(self, path, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        c.request("GET", path, headers={"Host": host or f"127.0.0.1:{self.port}"})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, body

    def test_page_and_run_files(self):
        status, body = self.get("/view.html")
        self.assertEqual(status, 200)
        self.assertIn(b"FORMATION_RUNS", body)
        status, body = self.get("/runs/index.js?t=1")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"window.FORMATION_RUNS"))
        rid = fm.load_run(self.project)["id"]
        self.assertEqual(self.get(f"/runs/{rid}/live.js")[0], 200)
        self.assertEqual(self.get("/")[0], 200)  # the page itself

    def test_refuses_everything_else(self):
        rid = fm.load_run(self.project)["id"]
        for path in ("/runs/", f"/runs/{rid}/run.json", f"/runs/{rid}/events.jsonl", "/.gitignore",
                     "/../app.py", "/runs/../../app.py", "/lessons.md"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.get("/view.html", host="evil.example:80")[0], 403)
        self.assertEqual(self.get("/view.html", host=f"evil.example:{self.port}")[0], 403)

    def test_no_link_out_of_formations(self):
        rid = fm.load_run(self.project)["id"]
        secret = self.project.parent / "secret.js"
        secret.write_text("window.SECRET = 1;", encoding="utf-8")
        os.symlink(secret, self.project / ".formations" / "runs" / rid / "x.js")
        self.assertEqual(self.get(f"/runs/{rid}/x.js")[0], 404)

    def test_stops_when_idle(self):
        self.thread.join(timeout=15)
        self.assertFalse(self.thread.is_alive())


class TestViewCommand(ProjectCase):
    def test_view_serves_and_reuses_its_server(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        url = fm.view(self.project, open_page=False, serve=True)
        self.assertTrue(url.startswith("http://127.0.0.1:"), url)
        self.assertEqual(fm.view(self.project, open_page=False, serve=True), url)
        port = int(url.split(":")[2].split("/")[0])
        self.assertTrue(viewserver._answers(port))

    def test_no_open_still_prints_the_file_address(self):
        r = run_cli(self.project, "view", "--no-open")
        self.assertTrue(r.stdout.strip().startswith("file://"))


if __name__ == "__main__":
    unittest.main()
