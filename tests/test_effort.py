"""Effort level per role: formation files, --effort, plans, runs and records."""
import json
import unittest

from helpers import ProjectCase, init_repo, run_cli

import fm


CUSTOM = """name = "tidy"
summary = "a worker and a critic"
engine = "loop"
done = "all checks pass"

[limits]
agents = 2
rounds = 2

[[roles]]
name = "builder"
kind = "builder"
effort = "low"
tools = ["Read", "Grep", "Glob", "Edit", "Write", "Bash"]

[[roles]]
name = "critic"
kind = "critic"
effort = "high"
tools = ["Read", "Grep", "Glob", "Bash"]
"""


class TestPickEfforts(ProjectCase):
    def test_built_in_formations_leave_effort_to_claude_code(self):
        for name in ("solo", "critic-pair", "contest", "hub", "team", "swarm"):
            self.assertEqual(fm.pick_efforts(fm.load_formation(name, self.project), None), {}, name)

    def test_flag_sets_effort_per_role(self):
        f = fm.load_formation("critic-pair", self.project)
        self.assertEqual(fm.pick_efforts(f, "critic=high"), {"critic": "high"})
        self.assertEqual(fm.pick_efforts(f, "builder=low,critic=max"), {"builder": "low", "critic": "max"})

    def test_flag_overrides_the_formation_file(self):
        self.write_custom("tidy", CUSTOM)
        f = fm.load_formation("tidy", self.project)
        self.assertEqual(fm.pick_efforts(f, None), {"builder": "low", "critic": "high"})
        self.assertEqual(fm.pick_efforts(f, "critic=xhigh"), {"builder": "low", "critic": "xhigh"})

    def test_bad_flags_are_refused_with_a_fix(self):
        f = fm.load_formation("critic-pair", self.project)
        for flag, words in (("critic=hard", "not an effort level"), ("judge=high", "no role called"),
                            ("high", "has no '='")):
            with self.assertRaises(fm.FormationError) as e:
                fm.pick_efforts(f, flag)
            self.assertIn(words, str(e.exception))
            self.assertIn("Fix:", str(e.exception))

    def test_bad_effort_in_a_formation_file(self):
        self.write_custom("tidy", CUSTOM.replace('effort = "high"', 'effort = "extreme"'))
        problems = fm.validate(fm.load_formation("tidy", self.project))
        self.assertTrue(any("effort 'extreme'" in p and "Fix:" in p for p in problems), problems)


class TestEffortInPlansAndRuns(ProjectCase):
    def test_plan_shows_effort_only_when_set(self):
        f = fm.load_formation("critic-pair", self.project)
        plan = fm.make_plan(f, session_model="opus", effort="critic=high")
        by_id = {a["id"]: a for a in plan["agents"]}
        self.assertEqual(by_id["critic"]["effort"], "high")
        self.assertIsNone(by_id["builder"]["effort"])
        text = fm.format_plan(plan)
        critic_line = [l for l in text.splitlines() if l.strip().startswith("critic")][0]
        builder_line = [l for l in text.splitlines() if l.strip().startswith("builder")][0]
        self.assertIn("effort high", critic_line)
        self.assertNotIn("effort", builder_line)

    def test_run_and_record_keep_effort(self):
        init_repo(self.project)
        rid = fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None,
                           session_model="opus", effort="critic=high")
        run = fm.load_run(self.project, rid)
        self.assertEqual(run["efforts"], {"critic": "high"})
        self.assertEqual({a["id"]: a["effort"] for a in run["agents"]}, {"builder": None, "critic": "high"})
        fm.stop_run(self.project, "done")
        record = json.loads((self.project / ".formations" / "runs" / rid / "record.json").read_text(encoding="utf-8"))
        self.assertEqual({r["id"]: r["effort"] for r in record["roles"]}, {"builder": None, "critic": "high"})

    def test_cli_prints_effort_next_to_the_model(self):
        init_repo(self.project)
        task = self.project.parent / f"{self.project.name}-task.txt"
        task.write_text("fix it\n", encoding="utf-8")
        try:
            r = run_cli(self.project, "start", "critic-pair", "--task-file", str(task),
                        "--session-model", "opus", "--effort", "critic=high")
        finally:
            task.unlink()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("critic - model fable, effort high", r.stdout)
        self.assertIn("builder - model inherit\n", r.stdout)
        r = run_cli(self.project, "plan", "solo", "--effort", "worker=hard")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not an effort level", r.stderr)


if __name__ == "__main__":
    unittest.main()
