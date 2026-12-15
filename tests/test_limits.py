"""Agents in total, agents at once, and a worker's share of the queue."""
import json
import unittest

from helpers import ProjectCase, deep, init_repo, run_cli
from test_hook import HookCase

import fm

BIG = """
name = "big-swarm"
engine = "split"
queue = true
tasks_per_worker = 2
summary = "Many workers."
done = "queue empty"
avoid_when = "few tasks"
shrink = ["fewer-workers", "solo"]
cost_x_solo = [2.0, 12.0]
[limits]
agents = 40
parallel = 12
rounds = 2
[[roles]]
name = "worker"
kind = "worker"
model = "haiku"
copies = 40
tools = ["Read", "Edit"]
"""


class TestLimitRules(ProjectCase):
    def swarm(self):
        return deep(fm.load_formation("swarm", self.project))

    def test_swarm_has_many_workers_a_few_at_a_time(self):
        f = self.swarm()
        self.assertEqual(fm.validate(f), [])
        self.assertEqual(f["limits"], {"agents": 24, "parallel": 6, "rounds": 2})
        self.assertEqual(f["tasks_per_worker"], 5)
        self.assertEqual(fm.parallel_of(fm.limits_of(f)), 6)

    def test_parallel_defaults_keep_old_behaviour(self):
        self.assertEqual(fm.parallel_of({"agents": 3, "rounds": 1}), 3)
        self.assertEqual(fm.parallel_of({"agents": 30, "rounds": 1}), 8)
        self.assertEqual(fm.parallel_of({}), 8)

    def test_parallel_checked(self):
        for value, words in ((17, "parallel = 16 or lower"), (30, "parallel = 16 or lower"),
                             (0, "positive whole number"), ("6", "positive whole number"),
                             (True, "positive whole number")):
            f = self.swarm()
            f["limits"]["parallel"] = value
            problems = fm.validate(f)
            self.assertEqual(len(problems), 1, (value, problems))
            self.assertIn(words, problems[0])
            self.assertIn("Fix:", problems[0])
        f = self.swarm()
        f["limits"]["agents"], f["roles"][0]["copies"], f["limits"]["parallel"] = 4, 4, 6
        problems = fm.validate(f)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("parallel = 4 or lower", problems[0])

    def test_total_agents_up_to_50(self):
        f = self.swarm()
        f["limits"]["agents"] = f["roles"][0]["copies"] = 50
        self.assertEqual(fm.validate(f), [])
        f["limits"]["agents"] = f["roles"][0]["copies"] = 51
        self.assertTrue(any("agents = 50 or lower" in p for p in fm.validate(f)))

    def test_tasks_per_worker_checked(self):
        for value in (0, 51, "5", 2.5):
            f = self.swarm()
            f["tasks_per_worker"] = value
            self.assertTrue(any("tasks_per_worker" in p for p in fm.validate(f)), value)
        f = deep(fm.load_formation("hub", self.project))
        f["tasks_per_worker"] = 3
        self.assertTrue(any("needs queue = true" in p for p in fm.validate(f)))

    def test_old_limit_keys_still_noticed(self):
        f = self.swarm()
        f["limits"]["tokens"] = 5
        self.assertEqual(fm.validate(f), [])
        self.assertIn("agents, rounds and parallel", fm.formation_notices(f)[0])
        self.assertNotIn("tokens", fm.limits_of(f))


class TestPlan(ProjectCase):
    def test_big_plan_groups_copies_and_asks(self):
        text = fm.format_plan(fm.make_plan(fm.load_formation("swarm", self.project)))
        self.assertIn("worker-1 to worker-24 (24)", text)
        self.assertNotIn("worker-2 ", text)
        self.assertIn("Agents limit: 24 in total, at most 6 at once", text)
        self.assertIn("at most 5 tasks", text)
        self.assertIn("Large run: up to 24 agents", text)

    def test_small_plan_unchanged(self):
        text = fm.format_plan(fm.make_plan(fm.load_formation("contest", self.project)))
        for line in ("entrant-a", "entrant-b", "entrant-c", "judge", "Agents limit: 4 in total"):
            self.assertIn(line, text)
        self.assertNotIn("at once", text)
        self.assertNotIn("Large run", text)

    def test_custom_big_formation(self):
        self.write_custom("big-swarm", BIG)
        r = run_cli(self.project, "plan", "big-swarm")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Agents limit: 40 in total, at most 12 at once", r.stdout)
        self.assertIn("Large run", r.stdout)


class TestAtOnce(HookCase):
    """The hook refuses the main session's Agent call that would go past limits.parallel."""
    WORKER = "formations:worker"

    def setUp(self):
        super().setUp()
        init_repo(self.project)
        self.write_custom("big-swarm", BIG)
        fm.start_run(self.project, "big-swarm", "t", "person", "", None, None, None)

    def spawn(self, tid, aid):
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": tid,
                          "tool_input": {"description": aid, "prompt": "Do it.", "subagent_type": self.WORKER}})

    def begin(self, cc):
        self.hook({"hook_event_name": "SubagentStart", "agent_id": cc, "agent_type": self.WORKER})

    def stop(self, cc):
        self.hook({"hook_event_name": "SubagentStop", "agent_id": cc, "agent_type": self.WORKER})

    def test_no_more_than_parallel_at_once(self):
        for k in range(1, 13):  # 12 calls on their way, none started yet
            self.assertFalse(self.denied(self.spawn(f"t{k}", f"worker-{k}")), k)
        r = self.spawn("t13", "worker-13")
        self.assertTrue(self.denied(r))
        reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("allows 12 agents at once", reason)
        self.assertNotEqual(fm.find_agent(fm.load_run(self.project), "worker-13")["state"], "working")
        self.assertNotIn("t13", [x["tool_use_id"] for x in fm.load_run(self.project).get("spawns") or []])
        for k in range(1, 13):
            self.begin(f"c{k}")
        self.assertTrue(self.denied(self.spawn("t13", "worker-13")))  # 12 working now
        self.stop("c1")
        self.assertNotEqual(fm.find_agent(fm.load_run(self.project), "worker-1")["state"], "working")
        self.assertFalse(self.denied(self.spawn("t13", "worker-13")))  # a slot came free
        self.assertTrue(self.denied(self.spawn("t14", "worker-14")))

    def test_the_same_agent_again_is_not_counted_twice(self):
        for k in range(1, 13):
            self.spawn(f"t{k}", f"worker-{k}")
        self.assertFalse(self.denied(self.spawn("t1b", "worker-1")))  # a retry of a call already counted

    def test_failed_agent_frees_its_slot(self):
        for k in range(1, 13):
            self.spawn(f"t{k}", f"worker-{k}")
            self.begin(f"c{k}")
        fm.set_agent(self.project, "worker-5", "failed", note="stopped")
        self.assertFalse(self.denied(self.spawn("t13", "worker-13")))


class TestSmallRunsUnchanged(HookCase):
    def test_every_entrant_of_a_contest_starts_together(self):
        init_repo(self.project)
        fm.start_run(self.project, "contest", "t", "person", "", None, None, None)
        for k, a in enumerate(fm.load_run(self.project)["agents"]):
            r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": f"t{k}",
                           "tool_input": {"description": a["id"], "prompt": "Go.", "subagent_type": "x"}})
            self.assertFalse(self.denied(r), a["id"])


class TestShare(ProjectCase):
    def setUp(self):
        super().setUp()
        self.write_custom("big-swarm", BIG)
        fm.start_run(self.project, "big-swarm", "t", "person", "", None, None, None)
        fm.queue_add(self.project, [{"task": f"t{k}", "files": [f"f{k}.py"]} for k in range(1, 6)])

    def test_worker_stops_after_its_share(self):
        self.assertEqual(fm.load_run(self.project)["tasks_per_worker"], 2)
        q = fm.queue_next(self.project, "worker-1")
        self.assertEqual(fm.queue_next(self.project, "worker-1"), q)  # still holds it
        fm.queue_done(self.project, "worker-1", q["id"])
        q2 = fm.queue_next(self.project, "worker-1")
        fm.queue_done(self.project, "worker-1", q2["id"], failed=True, note="no")
        self.assertFalse(fm.queue_share_used(self.project, "worker-2"))
        self.assertTrue(fm.queue_share_used(self.project, "worker-1"))
        self.assertIsNone(fm.queue_next(self.project, "worker-1"))
        r = run_cli(self.project, "queue", "next", "worker-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("done your share", r.stdout)
        self.assertEqual(fm.queue_next(self.project, "worker-2")["id"], "q3")
        r = run_cli(self.project, "queue", "status")
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
