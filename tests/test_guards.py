"""The hook's guards, normal behaviour."""
import unittest

import fm
from test_hook import HookCase


class TestGuards(HookCase):
    def test_run_files_are_the_main_sessions(self):
        rid = self.start()
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "b1",
                   "agent_type": "formations:builder"})
        r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Write", "agent_id": "b1",
                       "agent_type": "formations:builder",
                       "tool_input": {"file_path": str(self.project / ".formations" / "active"), "content": ""}})
        self.assertTrue(self.denied(r))
        self.assertEqual(fm.active_id(self.project), rid)

    def test_worker_may_take_its_own_queue_task(self):
        self.start("swarm")
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "w1", "agent_type": "formations:worker"})
        base = 'python3 "/p/scripts/fm.py" --project "/q"'
        for cmd, denied in ((f"{base} queue next worker-1", False), (f"{base} queue done worker-1 q1", False),
                            (f"{base} stop --result done", True)):
            r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_id": "w1",
                           "agent_type": "formations:worker", "tool_input": {"command": cmd},
                           "tool_use_id": "t"})
            self.assertEqual(self.denied(r), denied, cmd)


if __name__ == "__main__":
    unittest.main()
