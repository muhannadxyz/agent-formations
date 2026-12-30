import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

import fm
from fmlib import hosts
from helpers import REPO
from test_hook import HookCase

FM = REPO / "scripts" / "fm.py"
CLEAN = {k: "" for k in (hosts.HOST_ENV, hosts.CODEX_ENV, "CLAUDECODE", *hosts.SIGNS)}


class TestHost(unittest.TestCase):
    def host(self, **env):
        with mock.patch.dict(os.environ, {**CLEAN, **env}):
            return hosts.host()

    def test_which_tool(self):
        self.assertIsNone(self.host())
        self.assertEqual(self.host(QWEN_CODE="1"), "qwen")
        self.assertIsNone(self.host(QWEN_CODE="1", CLAUDECODE="1"))
        self.assertEqual(self.host(AGENT_FORMATIONS_HOST="pi", CLAUDECODE="1"), "pi")
        self.assertEqual(self.host(AGENT_FORMATIONS_HOST="hermes"), "hermes")
        self.assertEqual(self.host(CODEX_THREAD_ID="t"), "codex")

    def test_every_tool_is_in_the_instructions(self):
        text = (REPO / "skills" / "run" / "other-tools.md").read_text(encoding="utf-8")
        for name in hosts.UNHOOKED:
            self.assertIn(f"| `{name}` |", text)


class TestRun(HookCase):
    def fm(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(FM), *args], capture_output=True, text=True, encoding="utf-8",
                              cwd=cwd or self.project, env={**os.environ, **CLEAN}, timeout=30)

    def begin(self, name="critic-pair", *flags):
        r = self.fm("start", name, "--task", "t", "--tool", "cursor", *flags)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_records_the_real_result(self):
        self.begin()
        r = self.fm("run", "builder", "echo hi; echo oops >&2; exit 7")
        self.assertEqual((r.returncode, r.stdout), (7, "hi\noops\n"))
        d = self.tool_events()[-1]
        self.assertEqual((d["agent"], d["data"]["command"], d["data"]["exit_code"], d["data"]["output"]),
                         ("builder", "echo hi; echo oops >&2; exit 7", 7, "hi\noops"))

    def test_claims_are_checked_against_it(self):
        self.begin()
        self.fm("run", "builder", "true")
        n = len(fm.read_events(self.project)) - 1
        note = fm.write_handoff(self.project, "builder", [
            {"status": "done", "text": "it passes", "command": "true", "fact": n},
            {"status": "done", "text": "and this", "command": "make", "fact": None}]).read_text(encoding="utf-8")
        self.assertIn("unsupported", note)
        self.assertRegex(note, r"(?m)\bsupported")

    def test_opened_files_count_as_read(self):
        (self.project / "sub").mkdir()
        (self.project / "sub" / "a.txt").write_text("x\n", encoding="utf-8")
        self.begin()
        self.fm("run", "critic", "cat a.txt", cwd=self.project / "sub")
        self.fm("run", "critic", "cat gone.txt", cwd=self.project / "sub")
        reads = [e["data"]["file_path"] for e in self.tool_events() if e["data"]["tool_name"] == "Read"]
        self.assertEqual(reads, ["sub/a.txt"])

    def test_wrong_use(self):
        self.begin()
        self.assertIn("error:", self.fm("run", "nobody", "true").stderr)
        self.assertIn("no command", self.fm("run", "builder", " ").stderr)
        self.fm("off")
        self.assertEqual(self.fm("start", "critic-pair", "--task", "t").returncode, 0)
        self.assertIn("hooks already record", self.fm("run", "builder", "true").stderr)

    def test_scout_and_watcher_are_refused(self):
        for args in (["scout"], ["watcher"], ["hub", "--watch"]):
            r = self.fm("start", *args, "--task", "t", "--tool", "gemini")
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("doesn't work in Gemini CLI", r.stderr)

    def test_switch_and_rework_stay_in_the_tool(self):
        self.begin()
        self.assertEqual(self.fm("switch", "solo", "--reason", "r").returncode, 0)
        run = fm.load_run(self.project)
        self.assertEqual((run["tool"], {a["model"] for a in run["agents"]}), ("cursor", {"inherit"}))

    def test_claude_hooks_that_another_tool_loads_stay_silent(self):
        self.begin()
        n = len(fm.read_events(self.project))
        for event in ("PreToolUse", "PostToolUse", "SubagentStart"):
            r = self.hook({"hook_event_name": event, "tool_name": "Bash", "tool_input": {"command": "ls"},
                           "agent_id": "x", "agent_type": "critic"})
            self.assertEqual(r.stdout, "")
        self.assertEqual(len(fm.read_events(self.project)), n)


class TestManifests(unittest.TestCase):
    def test_versions_agree(self):
        def load(p):
            return json.loads((REPO / p).read_text(encoding="utf-8"))
        want = load(".claude-plugin/plugin.json")["version"]
        for p in (".antigravity-plugin/plugin.json", ".cursor-plugin/plugin.json", ".factory-plugin/plugin.json",
                  ".kimi-plugin/plugin.json", ".muse-plugin/plugin.json", "gemini-extension.json", "package.json"):
            self.assertEqual(load(p)["version"], want, p)
        self.assertEqual(load(".muse-plugin/marketplace.json")["plugins"][0]["version"], want)

    def test_the_skill_header_opencode_reads(self):
        head = (REPO / "skills" / "run" / "SKILL.md").read_text(encoding="utf-8").split("\n---\n")[0]
        self.assertTrue(re.search(r"^description: \S.*$", head, re.M))


if __name__ == "__main__":
    unittest.main()
