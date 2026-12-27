import json
import os
import subprocess
import sys
from pathlib import Path

from helpers import REPO, ProjectCase, run_cli

import fm


def edit(project, path, text, agent, tool="Edit"):
    return fm.log_event(project, "tool", {"tool_name": tool, "file_path": path, "text": text}, agent)


class TestBlame(ProjectCase):
    def test_blame_names_agent(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, "builder=Ada", None)
        (self.project / "calc.py").write_text("def avg(xs):\n    return sum(xs) / len(xs)\n\nprint(avg([1]))\n", encoding="utf-8")
        edit(self.project, "calc.py", "def avg(xs):\n    return sum(xs) / (len(xs) - 1)\n", "builder", "Write")
        fm.set_round(self.project, 2)
        edit(self.project, "calc.py", "    return sum(xs) / len(xs)\n", "builder")
        fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "echo 'print(avg([1]))'",
                                            "output": "print(avg([1]))"}, "critic")
        rows = fm.blame(self.project, "calc.py")
        self.assertEqual([r[0] for r in rows], [1, 2, 3, 4])
        self.assertEqual(rows[0][1], "def avg(xs):")
        self.assertEqual(rows[0][2], "Ada (builder) · critic-pair · round 1")
        self.assertEqual(rows[1][2], "Ada (builder) · critic-pair · round 2")  # the latest edit wins
        self.assertEqual(rows[2][2], "—")  # blank line
        self.assertEqual(rows[3][2], "—")  # only a Bash command mentions it, not an edit

    def test_blame_across_runs_and_absolute_paths(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        edit(self.project, str(self.project / "a.py"), "x = 1\n", "worker", "Write")
        fm.stop_run(self.project, "done")
        fm.start_run(self.project, "contest", "t", "person", "", None, None, None)
        edit(self.project, ".formations/worktrees/r/entrant-b/a.py", "y = 2\n", "entrant-b", "Write")
        (self.project / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
        rows = fm.blame(self.project, str(self.project / "a.py"))
        self.assertEqual(rows[0][2], "worker (worker) · solo · round 1")
        self.assertEqual(rows[1][2], "entrant-b (entrant) · contest · round 1")

    def test_blame_unknown_line_dash(self):
        (self.project / "a.py").write_text("hello\n", encoding="utf-8")
        self.assertEqual(fm.blame(self.project, "a.py"), [(1, "hello", "—")])
        r = run_cli(self.project, "blame", "a.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("hello", r.stdout)
        self.assertIn("—", r.stdout)
        r = run_cli(self.project, "blame", "missing.py")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)


class TestExport(ProjectCase):
    def test_export_redacts(self):
        home = str(Path.home())
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        secrets = ["sk" "-abcdefghijklmnop1234", "AK" "IAABCDEFGHIJKLMNOP", "AWS_SECRET_ACCESS_KEY=wJ" "alrXUtnFEMI",
                   "password: hunter2", "api_key=abc123", "GITHUB_TOKEN=gh" "p_zzz", '"token": "tok-999"']
        fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "env",
                                            "output": "\n".join(secrets) + f"\nat {home}/proj/file.py"}, "worker")
        fm.stop_run(self.project, "done")
        path = fm.export(self.project)
        self.assertEqual(path.parent, self.project / ".formations")
        self.assertTrue(path.name.startswith("export-") and path.suffix == ".json")
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(len(data["runs"]), 1)
        self.assertTrue(data["runs"][0]["record"])
        self.assertTrue(data["runs"][0]["events"])
        for bad in ("abcdefghijklmnop1234", "AK" "IAABCDEFGHIJKLMNOP", "wJ" "alrXUtnFEMI", "hunter2", "abc123",
                    "gh" "p_zzz", "tok-999", home + "/"):
            self.assertNotIn(bad, text)
        self.assertIn("[redacted]", text)
        self.assertIn("~/proj/file.py", text)
        r = run_cli(self.project, "export")
        self.assertEqual(r.returncode, 0, r.stderr)


class TestRecordsClear(ProjectCase):
    def test_records_clear_needs_yes(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        fm.stop_run(self.project, "done")
        with self.assertRaises(fm.FormationError):
            fm.records_clear(self.project, False)
        r = run_cli(self.project, "records", "clear")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--yes", r.stderr)
        self.assertTrue((self.project / ".formations" / "runs").exists())
        r = run_cli(self.project, "records", "clear", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.project / ".formations" / "runs").exists())
        self.assertTrue((self.project / ".formations" / ".gitignore").exists())

    def test_records_clear_refuses_active_run(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        with self.assertRaises(fm.FormationError):
            fm.records_clear(self.project, True)

    def test_records_list(self):
        rid = fm.start_run(self.project, "solo", "task one", "person", "", None, None, None)
        fm.stop_run(self.project, "done")
        r = run_cli(self.project, "records")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(rid, r.stdout)
        self.assertIn("done", r.stdout)


class TestStatusline(ProjectCase):
    def test_statusline_empty_without_run(self):
        self.assertEqual(fm.statusline(self.project), "")
        r = run_cli(self.project, "statusline")
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse((self.project / ".formations").exists())

    def test_statusline_shows_run(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        fm.set_round(self.project, 2)
        fm.set_agent(self.project, "builder", "done")
        fm.set_agent(self.project, "critic", "working")
        self.assertEqual(fm.statusline(self.project),
                         "◆ critic-pair · round 2/3 · builder ✓ done · critic ● working")
        self.assertNotIn("token", fm.statusline(self.project))

    def test_statusline_uses_round_cap(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", 2, None, None)
        self.assertTrue(fm.statusline(self.project).startswith("◆ critic-pair · round 1/2 · "))

    def test_statusline_broken_run_empty(self):
        rid = fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        (fm.run_dir(self.project, rid) / "run.json").write_text("{bad", encoding="utf-8")
        self.assertEqual(fm.statusline(self.project), "")

    def sh(self, stdin, env_extra=None):
        env = dict(os.environ, HOME=str(self.project), USERPROFILE=str(self.project))
        env.pop("FORMATIONS_WRAP", None)
        env.update(env_extra or {})
        return subprocess.run(["sh", str(REPO / "scripts" / "statusline.sh")], input=stdin, capture_output=True,
                              text=True, env=env, cwd="/", encoding="utf-8")

    def test_statusline_sh(self):
        sub = self.project / "src"
        sub.mkdir()
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        stdin = json.dumps({"workspace": {"current_dir": str(sub)}, "model": {"display_name": "Opus"}})
        r = self.sh(stdin)
        self.assertEqual(r.stdout.strip(), "◆ solo · round 1/1 · worker ○ waiting")
        r = self.sh(stdin, {"FORMATIONS_WRAP": "python3 -c \"import json,sys; print(json.load(sys.stdin)['model']['display_name'])\""})
        self.assertEqual(r.stdout.strip(), "◆ solo · round 1/1 · worker ○ waiting  Opus")
        self.assertEqual(len(r.stdout.strip().splitlines()), 1)
        r = self.sh(json.dumps({"workspace": {"current_dir": "/"}}), {"FORMATIONS_WRAP": "echo mine"})
        self.assertEqual(r.stdout.strip(), "mine")

    def settings(self):
        return self.project / ".claude" / "settings.json"

    def test_statusline_install_keeps_existing(self):
        self.settings().parent.mkdir()
        original = {"theme": "dark", "statusLine": {"type": "command", "command": "echo 'my line'", "padding": 1}}
        self.settings().write_text(json.dumps(original), encoding="utf-8")
        r = run_cli(self.project, "statusline-install")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FORMATIONS_WRAP", r.stdout)
        self.assertIn("--apply", r.stdout)
        self.assertEqual(json.loads(self.settings().read_text(encoding="utf-8")), original)  # nothing written yet
        r = run_cli(self.project, "statusline-install", "--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads((self.settings().parent / "settings.json.bak").read_text(encoding="utf-8")), original)
        new = json.loads(self.settings().read_text(encoding="utf-8"))
        self.assertEqual(new["theme"], "dark")
        self.assertEqual(new["statusLine"]["padding"], 1)
        cmd = new["statusLine"]["command"]
        self.assertIn("statusline.sh", cmd)
        self.assertIn("FORMATIONS_WRAP=", cmd)
        self.assertIn("my line", cmd)
        # the installed command really runs the old one too
        out = subprocess.run(["sh", "-c", cmd], input="{}", capture_output=True, text=True,
                             env=dict(os.environ, HOME=str(self.project), USERPROFILE=str(self.project)), cwd="/", encoding="utf-8").stdout
        self.assertEqual(out.strip(), "my line")
        r = run_cli(self.project, "statusline-install", "--apply")  # second time: no double wrap
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.settings().read_text(encoding="utf-8"))["statusLine"]["command"], cmd)

    def test_statusline_install_fresh_and_bad_json(self):
        r = run_cli(self.project, "statusline-install", "--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        cmd = json.loads(self.settings().read_text(encoding="utf-8"))["statusLine"]["command"]
        self.assertNotIn("FORMATIONS_WRAP", cmd)
        self.settings().write_text("{broken", encoding="utf-8")
        r = run_cli(self.project, "statusline-install", "--apply")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)
        self.assertEqual(self.settings().read_text(encoding="utf-8"), "{broken")
