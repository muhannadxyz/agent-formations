import importlib.util
import json
import os
import re
import unittest
from unittest import mock

import fm
from fmlib import hermes
from helpers import REPO
from test_hook import HookCase


def load_plugin():
    spec = importlib.util.spec_from_file_location("hermes_plugin_under_test", REPO / ".hermes-plugin" / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCalls(unittest.TestCase):
    def test_the_name_in_a_goal(self):
        for goal, want in {"entrant-a: do it": "entrant-a", " builder-r2 : x\ny: z": "builder-r2",
                           "fix it\nbuilder: x": None, "": None, None: None, ": x": None}.items():
            self.assertEqual(hermes.task_of(goal), want, goal)

    def test_terminal_exit_codes(self):
        def code(result, **args):
            r = hermes.calls("terminal", {"command": "x", **args}, json.dumps(result))[0]["tool_response"]
            return r["exit_code"], r["unknown"]
        self.assertEqual(code({"output": "", "exit_code": 7}), (7, False))
        self.assertEqual(code({"output": "", "exit_code": 0}), (0, False))
        self.assertEqual(code({"output": "", "exit_code": 0}, background=True), (None, True))
        self.assertEqual(code({"output": ""}), (None, True))
        self.assertEqual(code({"output": "", "exit_code": True}), (None, True))

    def test_only_pages_that_opened_count(self):
        got = hermes.calls("web_extract", {"urls": ["https://a", "https://b", "https://c"]}, json.dumps(
            {"results": [{"url": "https://a", "content": "hi"}, {"url": "https://b", "error": "404", "content": ""}]}))
        self.assertEqual([(c["tool_input"]["url"], c["failed"]) for c in got],
                         [("https://a", False), ("https://b", True), ("https://c", True)])

    def test_one_call_can_start_several_agents(self):
        got = hermes.calls("delegate_task", {"tasks": [{"goal": "entrant-a: x"}, {"goal": "entrant-b: y"}]})
        self.assertEqual([(c["tool_name"], c["tool_input"]["task_name"]) for c in got],
                         [("Agent", "entrant-a"), ("Agent", "entrant-b")])


@unittest.skipIf(os.name == "nt", "Hermes on Windows is not supported")
class TestHermesPlugin(HookCase):
    """Calls the plugin's hooks with the arguments Hermes 1.0.6 passes, through the real scripts/hook.py."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"TERMINAL_CWD": str(self.project)})
        env.start()
        self.addCleanup(env.stop)
        self.plugin = load_plugin()

    def tearDown(self):
        log = self.project / ".formations" / "hook-errors.log"
        self.assertFalse(log.exists(), log.read_text(encoding="utf-8") if log.exists() else "")
        super().tearDown()

    def call(self, tool, args, result=None, sub=None):
        """The whole call. The refusal, or None if it ran."""
        ids = {"session_id": sub or "main", "conversation_id": "main", "tool_call_id": "t1"}
        held = self.plugin.pre_tool_call(tool_name=tool, args=args, **ids)
        self.plugin.post_tool_call(tool_name=tool, args=args, result=json.dumps(result or {}),
                                   status="blocked" if held else "ok", **ids)
        return held

    def agent(self, aid, sub, goal=None):
        fm.set_agent(self.project, aid, "waiting")
        self.plugin.subagent_start(parent_session_id="main", child_session_id=sub, child_goal=goal or f"{aid}: x")

    def state(self, aid):
        return next(a["state"] for a in fm.load_run(self.project)["agents"] if a["id"] == aid)

    def test_silent_without_a_run(self):
        with mock.patch.object(self.plugin, "_send") as send:
            self.assertIsNone(self.call("terminal", {"command": "ls"}, {"exit_code": 0}))
        send.assert_not_called()

    def test_commands_and_edits_are_recorded(self):
        self.start()
        self.agent("builder", "c1")
        self.assertEqual(self.state("builder"), "working")
        self.assertIsNone(self.call("terminal", {"command": "npm test"}, {"output": "bad", "exit_code": 3}, "c1"))
        self.assertIsNone(self.call("write_file", {"path": str(self.project / "a.py"), "content": "x"}, {}, "c1"))
        self.assertIsNone(self.call("terminal", {"command": "ls"}, {"output": "", "exit_code": 0}))
        got = [(e["agent"], e["data"]["tool_name"], e["data"].get("exit_code"), e["data"].get("file_path"))
               for e in self.tool_events()]
        self.assertEqual(got[:2], [("builder", "Bash", 3, None), ("builder", "Write", None, "a.py")])
        self.assertNotEqual(got[2][0], "builder")
        self.plugin.subagent_stop(child_session_id="c1")
        self.assertEqual(self.state("builder"), "done")

    def test_agents_started_together_and_later_rounds(self):
        self.start("contest")
        for a in ("entrant-a", "entrant-b", "entrant-c"):
            fm.set_agent(self.project, a, "waiting")
        for sub, name in (("c2", "entrant-b"), ("c1", "entrant-a")):
            self.plugin.subagent_start(parent_session_id="main", child_session_id=sub, child_goal=f"{name}: x")
        self.assertEqual(fm.load_run(self.project)["agent_map"], {"c2": "entrant-b", "c1": "entrant-a"})
        self.plugin.subagent_stop(child_session_id="c1")
        self.agent("entrant-a", "c3", "entrant-a-r2: again")
        self.assertEqual(fm.load_run(self.project)["agent_map"]["c3"], "entrant-a")

    def test_refusals(self):
        (self.project / "tests").mkdir(exist_ok=True)
        (self.project / "tests" / "test_old.py").write_text("x", encoding="utf-8")
        self.start()
        self.agent("builder", "c1")
        old = str(self.project / "tests" / "test_old.py")
        patch = f"*** Begin Patch\n*** Update File: {old}\n@@\n+x\n*** End Patch"
        for tool, args in (("write_file", {"path": old, "content": "y"}),
                           ("patch", {"mode": "replace", "path": old, "old_string": "x", "new_string": "y"}),
                           ("patch", {"mode": "patch", "patch": patch}),
                           ("write_file", {"path": "a.py", "content": "y"}),
                           ("execute_code", {"code": "1"}), ("browser_exec", {"code": "1"}),
                           ("delegate_task", {"tasks": [{"goal": "x: y"}]})):
            held = self.call(tool, args, {}, "c1")
            self.assertEqual((held or {}).get("action"), "block", (tool, args))
        self.assertEqual(self.tool_events(), [])
        self.assertIsNone(self.call("execute_code", {"code": "1"}))
        self.agent("critic", "c2")
        self.assertEqual(self.call("write_file", {"path": str(self.project / "b.py")}, {}, "c2")["action"], "block")

    def test_a_check_that_breaks_holds_back_changes_by_agents_only(self):
        self.start()
        self.agent("builder", "c1")
        with mock.patch.object(self.plugin, "_send", side_effect=OSError("x")):
            args = {"command": "ls"}
            self.assertEqual(self.plugin.pre_tool_call("terminal", args, "c1", "t")["action"], "block")
            self.assertIsNone(self.plugin.pre_tool_call("terminal", args, "main", "t"))
            self.assertIsNone(self.plugin.pre_tool_call("read_file", {"path": "/x"}, "c1", "t"))

    def test_watcher_asks_the_person(self):
        self.start(watch=True)
        held = self.call("terminal", {"command": "cat .env"})
        self.assertEqual(held["action"], "approve")

    def test_a_sub_agent_uses_its_chats_folder(self):
        self.start()
        self.agent("builder", "c1")
        with mock.patch.dict(os.environ, {"TERMINAL_CWD": "/"}):
            self.assertIsNone(self.call("terminal", {"command": "ls"}, {"output": "", "exit_code": 0}, "c1"))
        self.assertEqual([e["agent"] for e in self.tool_events()], ["builder"])


class TestHermesStart(HookCase):
    @mock.patch.dict(os.environ, {"AGENT_FORMATIONS_HOST": "hermes"})
    def test_agents_use_the_session_model(self):
        os.environ.pop("CODEX_THREAD_ID", None)
        self.start("critic-pair")
        self.assertEqual({a["model"] for a in fm.load_run(self.project)["agents"]}, {"inherit"})

    def test_manifest_agrees(self):
        text = (REPO / ".hermes-plugin" / "plugin.yaml").read_text(encoding="utf-8")
        version = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        self.assertEqual(re.search(r"^version: (.+)$", text, re.M)[1], version)
        # Hermes enables a plugin under its folder's name, which is the repository's
        self.assertEqual(re.search(r"^name: (.+)$", text, re.M)[1], "agent-formations")


if __name__ == "__main__":
    unittest.main()
