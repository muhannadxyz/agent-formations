"""Critic findings, round 1."""
import json
import shutil
import unittest

from helpers import ProjectCase, deep, run_cli

import fm
from test_switch import bash


class TestValidateRejectsCrashes(ProjectCase):
    def contest(self):
        return deep(fm.load_formation("contest", self.project))

    def test_repro_plan_does_not_crash(self):
        f = self.contest()
        f["roles"][0]["copies"] = 30
        f["roles"][0]["copy_names"] = "letters"
        f["roles"][0]["model"] = 5
        f["shrink"] = 5
        f["limits"]["agents"] = 40
        problems = fm.validate(f)
        text = " ".join(problems)
        self.assertIn("copy_names", text)
        self.assertIn("model", text)
        self.assertIn("shrink", text)
        self.assertTrue(all("Fix:" in p for p in problems))
        with self.assertRaises(fm.FormationError):
            fm.make_plan(f, None)

    def test_letters_up_to_26_ok(self):
        f = self.contest()
        f["roles"][0]["copies"] = 26
        f["limits"]["agents"] = 26
        problems = fm.validate(f)  # only the agents cap; letters themselves reach z
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("limits.agents", problems[0])
        self.assertNotIn("copy_names", problems[0])
        self.assertEqual(fm.expand_agents(f)[25][0], "entrant-z")

    def test_unknown_copy_names(self):
        f = self.contest()
        f["roles"][0]["copy_names"] = "greek"
        self.assertTrue(any("copy_names" in p for p in fm.validate(f)))

    def test_shrink_unknown_action(self):
        f = self.contest()
        f["shrink"] = ["drop-entry", "panic"]
        problems = fm.validate(f)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("panic", problems[0])
        f["shrink"] = ["fewer-rounds", "drop-entry", "fewer-workers", "solo"]
        self.assertEqual(fm.validate(f), [])

    def test_wiring_not_a_list_reported_once(self):
        f = deep(fm.load_formation("critic-pair", self.project))
        f["wiring"] = "builder->critic"
        problems = fm.validate(f)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("wiring", problems[0])

    def test_cli_plan_bad_custom_no_traceback(self):
        self.write_custom("big", """
name = "big"
engine = "copies-judge"
shrink = 5
[limits]
agents = 40
rounds = 1
[[roles]]
name = "entrant"
kind = "builder"
model = 5
copies = 30
copy_names = "letters"
tools = ["Read"]
""")
        r = run_cli(self.project, "plan", "big")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("unexpected", r.stderr)


class TestStaleActive(ProjectCase):
    def stale(self):
        rid = fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        shutil.rmtree(fm.run_dir(self.project, rid))
        return rid

    def test_start_clears_stale(self):
        rid = self.stale()
        r = run_cli(self.project, "start", "solo", "--task", "again")
        self.assertEqual(r.returncode, 0, r.stderr)
        notices = [line for line in r.stderr.splitlines() if rid in line]
        self.assertEqual(len(notices), 1, r.stderr)
        self.assertEqual(fm.load_run(self.project)["task"], "again")

    def test_start_run_library_clears_stale(self):
        self.stale()
        new = fm.start_run(self.project, "solo", "t2", "person", "", None, None, None)
        self.assertEqual(fm.active_id(self.project), new)
        self.assertEqual(fm.load_run(self.project)["task"], "t2")

    def test_off_clears_stale(self):
        rid = self.stale()
        r = run_cli(self.project, "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(rid, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIsNone(fm.active_id(self.project))

    def test_switch_clears_stale(self):
        rid = self.stale()
        r = run_cli(self.project, "switch", "contest")
        self.assertIn(rid, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIsNone(fm.active_id(self.project))
        self.assertIn("start", r.stderr)  # tells the person what to do next

    def test_corrupt_run_is_not_stale(self):
        rid = fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        (fm.run_dir(self.project, rid) / "run.json").write_text("{bad", encoding="utf-8")
        r = run_cli(self.project, "off")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(fm.active_id(self.project), rid)  # never thrown away silently


class TestClaimsNeedOwnToolFacts(ProjectCase):
    def verif(self, path):
        return path.read_text(encoding="utf-8").split("## VERIFICATION", 1)[1]

    def test_start_event_does_not_support(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        v = self.verif(fm.write_handoff(self.project, "builder",
                                        [{"status": "done", "text": "did it", "fact": 0}]))
        self.assertIn("did it: unsupported", v)

    def test_other_agents_event_does_not_support(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        theirs = bash(self.project, "make test", 0, "OK", agent="critic")
        mine = bash(self.project, "make test", 0, "OK", agent="builder")
        v = self.verif(fm.write_handoff(self.project, "builder", [
            {"status": "done", "text": "borrowed", "fact": theirs},
            {"status": "done", "text": "own", "fact": mine}]))
        self.assertIn("borrowed: unsupported", v)
        self.assertIn("own: supported", v)

    def test_non_tool_event_by_same_agent(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        ev = fm.log_event(self.project, "note", {"text": "trust me"}, "builder")["i"]
        v = self.verif(fm.write_handoff(self.project, "builder",
                                        [{"status": "done", "text": "noted", "fact": ev}]))
        self.assertIn("noted: unsupported", v)


class TestCliErrors(ProjectCase):
    def test_validate_missing_file(self):
        r = run_cli(self.project, "validate", "nope.toml")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith("error:"), r.stderr)
        self.assertIn("nope.toml", r.stderr)

    def test_missing_project_dir(self):
        missing = self.project / "not-here"
        for args in (["start", "solo", "--task", "t"], ["mode", "pick"], ["list"]):
            r = run_cli(missing, *args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("error:", r.stderr)
            self.assertIn("not-here", r.stderr)
            self.assertFalse(missing.exists(), args)


if __name__ == "__main__":
    unittest.main()
