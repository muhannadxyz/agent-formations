"""Every agent in every formation has an ID of its own, and notes say whose work they show."""
import unittest

from helpers import REPO, ProjectCase
from test_hook import HookCase

import fm

FORMATIONS = sorted(p.stem for p in (REPO / "formations").glob("*.toml"))


def facts(project, aid):
    return fm.write_handoff(project, aid, []).read_text(encoding="utf-8").split("## CLAIMS")[0]


class TestEveryAgentHasAnId(ProjectCase):
    def test_all_formations(self):
        seen = set()
        for name in FORMATIONS:
            with self.subTest(name):
                rid = fm.start_run(self.project, name, "a task", "person", "", None, None, None)
                for a in fm.load_run(self.project)["agents"]:
                    own = f"{rid}/{a['id']}"
                    self.assertIn(f"- Agent ID: {own}\n", facts(self.project, a["id"]))
                    self.assertNotIn(own, seen)
                    seen.add(own)
                fm.stop_run(self.project, "stopped")
        self.assertEqual(len(FORMATIONS), 15)


class TestIdFromTheTool(HookCase):
    def begin(self, cc):
        self.hook({"hook_event_name": "SubagentStart", "agent_id": cc, "agent_type": "formations:reader"})

    def test_sure_guess_and_late(self):
        self.start("scout")
        self.assertIn("- ID from Claude Code: none recorded\n", facts(self.project, "scout-1"))
        for tid, aid in (("t1", "scout-1"), ("t2", "scout-2")):
            self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": tid,
                       "tool_input": {"subagent_type": "formations:reader", "description": aid, "prompt": "p"}})
        self.begin("A")
        self.begin("B")
        self.assertIn("ID from Claude Code: A (a guess", facts(self.project, "scout-1"))
        self.hook({"hook_event_name": "SubagentStop", "agent_id": "A", "agent_type": "formations:reader"})
        self.assertIn("ID from Claude Code: A (a guess", facts(self.project, "scout-1"))
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": "t2", "tool_input": {},
                   "tool_response": {"status": "completed", "agentId": "A"}})
        self.assertIn("- ID from Claude Code: A\n", facts(self.project, "scout-2"))


if __name__ == "__main__":
    unittest.main()
