import json
import shutil
import unittest
from pathlib import Path

from helpers import ProjectCase, git, init_repo, run_cli

import fm
from test_formations import CUSTOM_SOLO


def deep_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from deep_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from deep_keys(v)


def bash(project, cmd, code, output="", agent="builder", duration=None):
    data = {"tool_name": "Bash", "command": cmd, "exit_code": code, "output": output}
    if duration is not None:
        data["duration"] = duration
    return fm.log_event(project, "tool", data, agent)["i"]


class TestRoundCap(ProjectCase):
    def rounds(self, name, max_rounds, ns, risky=False):
        fm.start_run(self.project, name, "t", "person", "", max_rounds, None, None, risky=risky)
        return [fm.next_shrink_step(self.project, n) for n in ns]

    def test_max_rounds_triggers_shrink_in_order(self):
        self.assertEqual(self.rounds("critic-pair", 2, (1, 2, 3, 3, 4, 5)),
                         [None, None, "fewer-rounds", "fewer-rounds", "solo", "stop"])
        steps = [e for e in fm.read_events(self.project) if e["kind"] == "budget-step"]
        self.assertEqual([e["data"]["action"] for e in steps], ["fewer-rounds", "solo", "stop"])
        self.assertIn("round cap reached", steps[0]["data"]["reason"])
        self.assertEqual(fm.load_run(self.project)["round_cap"], 2)

    def test_contest_drops_entries_first(self):
        self.assertEqual(self.rounds("contest", None, (1, 2, 3, 4)), [None, "drop-entry", "drop-entry", "solo"])

    def test_formation_round_limit_is_the_cap(self):
        # --max-rounds above the formation's own limit does not raise it
        self.assertEqual(self.rounds("critic-pair", 9, (3, 4)), [None, "fewer-rounds"])

    def test_round_cap_risky_asks(self):
        self.assertEqual(self.rounds("critic-pair", 1, (2, 3), risky=True), ["fewer-rounds", "ask:solo"])

    def test_round_cap_risky_from_touched_paths(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", 1, None, None)
        fm.log_event(self.project, "tool", {"tool_name": "Edit", "file_path": "src/login.py"}, "builder")
        self.assertEqual([fm.next_shrink_step(self.project, n) for n in (2, 3)], ["fewer-rounds", "ask:solo"])

    def test_cli_round_prints_shrink(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", 2, None, None)
        r = run_cli(self.project, "round", "2")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "round 2"))
        r = run_cli(self.project, "round", "3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], "shrink: fewer-rounds (round cap reached: 2 rounds)")
        self.assertEqual(fm.load_run(self.project)["round"], 2)  # the round was not started

    def test_bad_max_rounds(self):
        for bad in (0, "-1", "lots"):
            with self.assertRaises(fm.FormationError):
                fm.parse_max_rounds(bad)
        self.assertEqual(fm.parse_max_rounds("2"), 2)
        self.assertIsNone(fm.parse_max_rounds(None))

    def test_no_run_no_action(self):
        self.assertIsNone(fm.next_shrink_step(self.project, 5))
        self.assertFalse((self.project / ".formations").exists())


class TestHandoff(ProjectCase):
    def test_handoff_unsupported_claim(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        ok = bash(self.project, "python3 -m unittest", 0, "OK")
        path = fm.write_handoff(self.project, "builder", [
            {"status": "done", "text": "tests pass", "fact": ok},
            {"status": "done", "text": "refactored parser", "fact": None},
        ])
        text = path.read_text(encoding="utf-8")
        self.assertEqual(path.name, "handoff-builder.md")
        self.assertIn("## FACTS", text)
        self.assertIn("## CLAIMS", text)
        self.assertIn("## VERIFICATION", text)
        self.assertIn("python3 -m unittest", text)
        verif = text.split("## VERIFICATION", 1)[1]
        self.assertIn("tests pass: supported", verif)
        self.assertIn("refactored parser: unsupported (shown as half-done)", verif)

    def test_handoff_contradicted_claim(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        out = "\n".join(f"line {k}" for k in range(30)) + "\nFAILED (failures=1)"
        bad = bash(self.project, "python3 -m unittest", 1, out)
        claims = self.project / "claims.json"
        claims.write_text(json.dumps([{"status": "done", "text": "all green", "fact": bad},
                                      {"status": "next", "text": "fix the test", "fact": None}]), encoding="utf-8")
        r = run_cli(self.project, "handoff", "builder", "--claims", str(claims))
        self.assertEqual(r.returncode, 0, r.stderr)
        text = Path(r.stdout.strip()).read_text(encoding="utf-8")
        verif = text.split("## VERIFICATION", 1)[1]
        self.assertIn("all green: contradicted", verif)
        self.assertIn("fix the test: unsupported", verif)
        facts = text.split("## CLAIMS", 1)[0]
        self.assertIn("exit 1", facts)
        self.assertIn("FAILED (failures=1)", facts)
        self.assertNotIn("line 5\n", facts)  # only the last 20 lines
        self.assertIn("Last errors", facts)

    def test_handoff_bad_claims_clear_error(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        claims = self.project / "claims.json"
        claims.write_text('[{"status": "maybe", "text": "x"}]', encoding="utf-8")
        r = run_cli(self.project, "handoff", "worker", "--claims", str(claims))
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_handoff_git_facts(self):
        init_repo(self.project, {"app.py": "v1\n"})
        rid = fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        (self.project / "app.py").write_text("v2\n", encoding="utf-8")
        git(self.project, "commit", "-qam", "change")
        (self.project / "extra.py").write_text("x\n", encoding="utf-8")
        text = fm.write_handoff(self.project, "worker", []).read_text(encoding="utf-8")
        self.assertIn(f"formation/{rid}", text)
        self.assertIn("app.py", text)
        self.assertIn("extra.py", text)


class TestSwitchAndRecords(ProjectCase):
    def test_switch_links_runs(self):
        init_repo(self.project)
        old = fm.start_run(self.project, "solo", "fix it", "person", "", 2, None, None)
        fm.set_agent(self.project, "worker", "working")
        new = fm.switch_run(self.project, "critic-pair", "solo is struggling", "ai")
        self.assertNotEqual(old, new)
        self.assertEqual(fm.active_id(self.project), new)
        old_run = fm.load_run(self.project, old)
        self.assertEqual(old_run["agents"][0]["state"], "stopped")
        rec = json.loads((fm.run_dir(self.project, old) / "record.json").read_text(encoding="utf-8"))
        self.assertEqual(rec["switches"][0]["to_run"], new)
        self.assertEqual(rec["switches"][0]["reason"], "solo is struggling")
        new_run = fm.load_run(self.project, new)
        self.assertEqual(new_run["max_rounds"], 2)
        self.assertEqual(new_run["from_run"], old)
        self.assertEqual(new_run["task"], "fix it")
        self.assertEqual(new_run["picked_by"], "ai")
        self.assertEqual(new_run["branch"], old_run["branch"])
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), f"formation/{old}")
        r = run_cli(self.project, "switch", "solo", "--reason", "back")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(fm.load_run(self.project)["from_run"], new)

    def test_record_written_on_stop(self):
        rid = fm.start_run(self.project, "critic-pair", "fix login", "ai", "risky code", None,
                           "builder=Ada", None, session_model="opus")
        fm.set_round(self.project, 2)
        fm.log_event(self.project, "tool", {"tool_name": "Edit", "file_path": "src/login.py"}, "builder")
        bash(self.project, "make test", 0)
        bash(self.project, "make test", 2)
        bash(self.project, "make test", 0)
        path = fm.stop_run(self.project, "done")
        self.assertIsNone(fm.active_id(self.project))
        rec = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(path, fm.run_dir(self.project, rid) / "record.json")
        self.assertEqual((rec["task"], rec["formation"], rec["picked_by"], rec["reason"]),
                         ("fix login", "critic-pair", "ai", "risky code"))
        self.assertTrue(rec["risky"])
        self.assertEqual(rec["result"], "done")
        self.assertEqual((rec["rounds"], rec["round_cap"]), (2, 3))
        self.assertEqual(rec["checks"], {"passed": 2, "failed": 1})
        self.assertFalse(rec["custom"])
        self.assertEqual([(a["id"], a["name"], a["model"]) for a in rec["roles"]],
                         [("builder", "Ada", "inherit"), ("critic", "critic", "fable")])
        self.assertIn("seconds", rec["time"])
        self.assertEqual(rec["fallback_notes"], [])
        self.assertEqual(rec["switches"], [])
        r = run_cli(self.project, "off")  # nothing running: off is a no-op
        self.assertEqual(r.returncode, 0)
        self.assertIn("no formation is running", r.stdout)

    def test_record_has_no_tokens(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", 1, None, None)
        fm.next_shrink_step(self.project, 2)
        rec = json.loads(fm.stop_run(self.project, "stopped").read_text(encoding="utf-8"))
        self.assertFalse([k for k in deep_keys(rec) if "token" in k.lower()], rec)
        self.assertNotIn("budget", rec)
        self.assertEqual((rec["max_rounds"], rec["round_cap"], rec["budget_steps"]), (1, 1, ["fewer-rounds"]))
        self.assertEqual(fm.list_records(self.project)[0]["result"], "stopped")
        self.assertNotIn("tokens", fm.list_records(self.project)[0])

    def test_record_marks_custom(self):
        self.write_custom("solo", CUSTOM_SOLO)
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        r = run_cli(self.project, "stop", "--result", "failed")
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(Path(r.stdout.strip()).read_text(encoding="utf-8"))
        self.assertTrue(rec["custom"])
        self.assertEqual(rec["result"], "failed")

    def test_off_records_stopped(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        r = run_cli(self.project, "off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(Path(r.stdout.strip()).read_text(encoding="utf-8"))["result"], "stopped")

    def test_stop_missing_run_clear_error(self):
        rid = fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        shutil.rmtree(fm.run_dir(self.project, rid))
        # `off` and `switch` clear a stale run (see test_fixes.py); `stop --result` cannot record one
        r = run_cli(self.project, "stop", "--result", "done")
        self.assertEqual(r.returncode, 1)
        self.assertIn(rid, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_deadlines_default(self):
        self.assertEqual(fm.stop_deadlines(self.project), (90, 180))
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        for d in (100, 120, 110):
            bash(self.project, "make test", 0, duration=d)
        self.assertEqual(fm.stop_deadlines(self.project), (90, 180))

    def test_deadlines_from_history(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        for d in (100, 120, 110, 90, 130):
            bash(self.project, "make test", 0, duration=d)
        self.assertEqual(fm.stop_deadlines(self.project), (220, 440))

    def test_deadlines_minimum(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        for d in (1, 2, 3, 4, 5):
            bash(self.project, "true", 0, duration=d)
        self.assertEqual(fm.stop_deadlines(self.project), (90, 180))  # minimum


if __name__ == "__main__":
    unittest.main()
