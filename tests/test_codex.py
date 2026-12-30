import json
import os
import unittest
from unittest import mock

import fm
from fmlib import codex
from test_hook import HookCase

IN_CODEX = mock.patch.dict("os.environ", {"CODEX_THREAD_ID": "t1"})


class TestCommands(unittest.TestCase):
    def test_wrap_and_back(self):
        for cmd in ("true", "cat <<'EOF'\nhi\nEOF", "echo a; exit 3"):
            w = codex.wrap(cmd, "ab12")
            self.assertEqual(codex.unwrap(w, "ab12"), cmd)
            self.assertEqual(codex.unwrap(cmd, "ab12"), cmd)

    @unittest.skipIf(os.name == "nt", "POSIX shell")
    def test_wrapped_command_reports_its_real_exit_code(self):
        import shutil
        import subprocess
        if not shutil.which("sh"):
            self.skipTest("no sh")
        for cmd, code, out in (("exit 7", 7, ""), ("echo hi", 0, "hi\n"), ("printf x; false", 1, "x"),
                               ("cat <<'EOF'\nhey\nEOF", 0, "hey\n")):
            r = subprocess.run(["sh", "-c", codex.wrap(cmd, "ab12")], capture_output=True, text=True)
            self.assertEqual(r.returncode, code, cmd)
            self.assertEqual(codex.read_exit(r.stdout, "ab12"), (out, code), cmd)

    def test_another_mark_or_none_is_unknown(self):
        self.assertEqual(codex.read_exit("x\n[formations zz exit 0]\n", "ab12")[1], None)
        self.assertEqual(codex.read_exit("cut short", "ab12")[1], None)

    def test_opened_files(self):
        for cmd, want in {
            "cat a.py b.py": ["a.py", "b.py"],
            "sed -n '1,80p' src/a.py": ["src/a.py"],
            "nl -ba a.py | sed -n '1,9p'": ["a.py"],
            "head -n 5 a.py && tail -20 b.py": ["a.py", "b.py"],
            "cd src && cat a.py": ["src/a.py"],
            "cat a.py | wc -l": [],
            "rg foo src": [], "rg --files": [], "git diff HEAD": [], "find . -name '*.py'": [],
        }.items():
            self.assertEqual(codex.opened_files(cmd), want, cmd)

    def test_anything_that_could_do_more_is_not_reading(self):
        for cmd in ("cat a > b", "cat $(ls)", "cat `ls`", "cat $HOME/x", "sed -i s/a/b/ f", "sed -n 'w out' f",
                    "sed -n -i 1p f", "find . -delete", "find . -exec rm {} +", "rg --pre sh x", "git commit -m x",
                    "git diff --output=x", "git -c a=b log", "python3 x.py", "cat a & rm b", "cat a | sh",
                    "(rm a)", "cat a\nrm b", "tail -f a", "", "cat 'a", None):
            self.assertIsNone(codex.opened_files(cmd), cmd)

    def test_patch(self):
        patch = ("*** Begin Patch\n*** Update File: a.py\n*** Move to: c.py\n@@\n-x\n+y\n+z\n"
                 "*** Add File: d/n.py\n+new\n*** Delete File: old.py\n*** End Patch")
        self.assertEqual(codex.patch_files(patch), ["a.py", "c.py", "d/n.py", "old.py"])
        self.assertEqual(codex.patch_parts(patch), [
            {"tool": "Edit", "path": "c.py", "text": "y\nz"}, {"tool": "Write", "path": "d/n.py", "text": "new"},
            {"tool": "Edit", "path": "old.py", "text": ""}])


class TestCodexHook(HookCase):
    """Payloads as Codex 0.180 sends them."""

    def cx(self, event, sub=None, name=None, **extra):
        p = {"hook_event_name": event, "turn_id": "turn-1", "model": "m", "permission_mode": "default", **extra}
        if sub:
            log = self.project.parent / f"{self.project.name}-{sub}.jsonl"
            if name:
                log.write_text(json.dumps({"type": "session_meta", "payload": {
                    "id": sub, "agent_path": f"/root/{name}"}}) + "\n", encoding="utf-8")
                self.addCleanup(log.unlink, missing_ok=True)
            p.update(agent_id=sub, agent_type="default", transcript_path=str(log))
        return self.hook(p)

    def agent(self, aid, sub, name=None):
        fm.set_agent(self.project, aid, "waiting")
        self.cx("SubagentStart", sub, name or aid.replace("-", "_"))

    def bash(self, command, output, sub=None, code=0, cut=False):
        """The whole call, the way Codex makes it: ask, rewrite, run, report."""
        r = self.cx("PreToolUse", sub, tool_name="Bash", tool_input={"command": command}, tool_use_id="t9")
        if self.denied(r):
            return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        new = json.loads(r.stdout)["hookSpecificOutput"]["updatedInput"]["command"]
        mark = fm.load_run(self.project)["codex_marks"]["t9"]
        self.assertEqual(new, codex.wrap(command, mark))
        self.cx("PostToolUse", sub, tool_name="Bash", tool_input={"command": new}, tool_use_id="t9",
                tool_response=output if cut else f"{output}\n[formations {mark} exit {code}]\n")
        return None

    def patch(self, sub, *files, event="PreToolUse"):
        text = "*** Begin Patch\n" + "\n".join(f"*** Update File: {f}\n@@\n+x" for f in files) + "\n*** End Patch"
        return self.cx(event, sub, tool_name="apply_patch", tool_input={"command": text}, tool_use_id="p1")

    def state(self, aid):
        return next(a["state"] for a in fm.load_run(self.project)["agents"] if a["id"] == aid)

    @unittest.skipIf(os.name == "nt", "Codex on Windows is not supported")
    def test_exit_codes_are_recorded(self):
        self.start()
        self.agent("builder", "c1")
        self.assertEqual(self.state("builder"), "working")
        self.bash("npm test", "bad", "c1", code=3)
        self.bash("sleep 99", "part", "c1", cut=True)
        got = [(e["agent"], e["data"]["command"], e["data"]["exit_code"], e["data"]["output"])
               for e in self.tool_events()]
        self.assertEqual(got, [("builder", "npm test", 3, "bad"), ("builder", "sleep 99", None, "part")])

    @unittest.skipIf(os.name == "nt", "Codex on Windows is not supported")
    def test_unknown_exit_code_proves_nothing(self):
        self.start()
        self.agent("builder", "c1")
        self.bash("npm test", "ok", "c1", cut=True)
        n = len(fm.read_events(self.project)) - 1
        note = fm.write_handoff(self.project, "builder", [{"status": "done", "text": "passes", "command": "npm test",
                                                          "fact": n}]).read_text(encoding="utf-8")
        self.assertIn("unsupported", note)

    def test_agents_started_together_are_told_apart_by_name(self):
        self.start("contest")
        for a in ("entrant-a", "entrant-b", "entrant-c"):
            fm.set_agent(self.project, a, "waiting")
        self.cx("SubagentStart", "c2", "entrant_b")
        self.cx("SubagentStart", "c1", "entrant_a")
        self.assertEqual(fm.load_run(self.project)["agent_map"], {"c2": "entrant-b", "c1": "entrant-a"})

    def test_second_round_agent(self):
        self.start()
        self.agent("builder", "c1")
        self.cx("SubagentStop", "c1")
        self.assertEqual(self.state("builder"), "done")
        self.agent("builder", "c2", "builder_r2")
        self.assertEqual((self.state("builder"), fm.load_run(self.project)["agent_map"]["c2"]), ("working", "builder"))

    def test_a_live_agent_keeps_its_slot(self):
        self.start()
        self.agent("builder", "c1")
        self.cx("SubagentStart", "c2", "builder_r2")
        self.assertNotIn("c2", fm.load_run(self.project)["agent_map"])

    def test_patches(self):
        (self.project / "tests").mkdir(exist_ok=True)
        (self.project / "tests" / "test_old.py").write_text("x", encoding="utf-8")
        self.start()
        self.agent("builder", "c1")
        self.assertFalse(self.denied(self.patch("c1", "app.py")))
        self.assertTrue(self.denied(self.patch("c1", "app.py", "tests/test_old.py")))
        self.patch("c1", "app.py", "b.py", event="PostToolUse")
        self.assertEqual([(e["agent"], e["data"]["file_path"], e["data"]["text"]) for e in self.tool_events()],
                         [("builder", "app.py", "x"), ("builder", "b.py", "x")])
        self.agent("critic", "c2")
        self.assertTrue(self.denied(self.patch("c2", "app.py")))

    @unittest.skipIf(os.name == "nt", "Codex on Windows is not supported")
    def test_reader_opens_files_and_does_nothing_else(self):
        (self.project / "app.py").write_text("answer = 42\n", encoding="utf-8")
        self.start("relay")
        self.agent("planner", "c1")
        self.assertIsNone(self.bash("sed -n '1,9p' app.py", "answer = 42", "c1"))
        self.assertIn("only opens files", self.bash("python3 app.py", "", "c1"))
        reads = [e["data"]["file_path"] for e in self.tool_events() if e["data"]["tool_name"] == "Read"]
        self.assertEqual(reads, ["app.py"])
        self.bash("cat gone.py", "no such file", "c1", code=1)
        self.assertEqual(len([e for e in self.tool_events() if e["data"]["tool_name"] == "Read"]), 1)

    def test_agents_do_not_start_agents(self):
        self.start()
        self.agent("builder", "c1")
        r = self.cx("PreToolUse", "c1", tool_name="collaborationspawn_agent", tool_input={"task_name": "x"},
                    tool_use_id="s1")
        self.assertTrue(self.denied(r))

    def test_watcher_refuses_the_main_session_instead_of_asking(self):
        self.start(watch=True)
        self.assertTrue(self.denied(self.patch(None, ".env")))
        self.assertTrue(self.denied(self.cx("PreToolUse", tool_name="Bash", tool_input={"command": "cat .env"},
                                            tool_use_id="t1")))

    def test_fm_commands_are_left_alone(self):
        self.start()
        r = self.cx("PreToolUse", tool_name="Bash", tool_input={"command": "python3 /x/scripts/fm.py round 1"},
                    tool_use_id="t1")
        self.assertEqual(r.stdout, "")


class TestCodexStart(HookCase):
    @IN_CODEX
    def test_scout_is_refused(self):
        with self.assertRaisesRegex(fm.FormationError, "doesn't work in Codex"):
            self.start("scout")

    @unittest.skipIf(os.name == "nt", "Codex on Windows is not supported")
    @IN_CODEX
    def test_agents_use_the_session_model(self):
        self.start("critic-pair")
        run = fm.load_run(self.project)
        self.assertEqual({a["model"] for a in run["agents"]}, {"inherit"})
        self.assertIn("critic: same model as this session", run["fallback_notes"][0])

    def test_manifests_agree(self):
        from helpers import REPO
        a, b = (json.loads((REPO / d / "plugin.json").read_text(encoding="utf-8"))
                for d in (".claude-plugin", ".codex-plugin"))
        self.assertEqual((a["name"], a["version"]), (b["name"], b["version"]))


if __name__ == "__main__":
    unittest.main()
