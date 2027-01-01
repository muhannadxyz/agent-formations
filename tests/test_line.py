"""Factory line: stations, proven findings, the risk check, and approve, rework and reject."""
import json
import unittest

from helpers import ProjectCase, deep, git, init_repo, run_cli

import fm
from fmlib.runs import _check_claims



def bash(project, agent, command, code):
    return fm.log_event(project, "tool", {"tool_name": "Bash", "command": command, "exit_code": code}, agent)["i"]


class TestLineFile(ProjectCase):
    def line(self):
        return deep(fm.load_formation("factory-line", self.project))

    def test_built_in_file(self):
        f = self.line()
        self.assertEqual(fm.validate(f), [])
        self.assertEqual(f["engine"], "line")
        self.assertEqual([[r["name"] for r in st] for st in fm.stations_of(f)],
                         [["spec-writer"], ["builder"], ["security-review", "code-review", "ux-review", "ui-review"],
                          ["app-check"], ["approver"]])
        self.assertEqual(f["limits"], {"agents": 8, "rounds": 3, "parallel": 4})

    def test_plan_shows_stations(self):
        text = fm.format_plan(fm.make_plan(self.line()))
        self.assertIn("Stations: 1 spec-writer -> 2 builder -> 3 security-review, code-review, "
                      "ux-review (if screen files changed), ui-review (if screen files changed) -> 4 app-check (if the app can be started) "
                      "-> 5 approver", text)

    def test_station_rules(self):
        cases = []
        f = self.line(); del f["roles"][0]["station"]; cases.append((f, "needs a station"))
        f = self.line(); f["roles"][7]["station"] = 7; cases.append((f, "no gap"))
        f = self.line(); f["roles"][2]["only_if"] = "always"; cases.append((f, "only_if"))
        f = self.line(); f["always_ask"] = ["payments"]; cases.append((f, "always_ask"))
        f = self.line(); f["limits"]["parallel"] = 3; cases.append((f, "station 3 has 4 agents"))
        f = self.line(); f["roles"][2]["focus"] = 5; cases.append((f, "focus must be text"))
        f = self.line(); f["roles"] = [r for r in f["roles"] if r["kind"] != "builder"]
        f["wiring"] = []; f["limits"]["agents"] = 7
        for r in f["roles"]:
            r["station"] = {"spec-writer": 1, "approver": 3}.get(r["name"], 2)
        cases.append((f, "role that builds"))
        for f, words in cases:
            problems = fm.validate(f)
            self.assertTrue(any(words in p for p in problems), (words, problems))
            self.assertTrue(all("Fix:" in p for p in problems), problems)

    def test_line_keys_need_the_line_engine(self):
        f = deep(fm.load_formation("critic-pair", self.project))
        f["roles"][0]["station"] = 1
        f["always_ask"] = ["ci"]
        problems = " ".join(fm.validate(f))
        self.assertIn("only engine \"line\" uses", problems)
        self.assertIn("always_ask only works", problems)


class TestProofRules(unittest.TestCase):
    EVENTS = [{"i": 0, "kind": "start"},
              {"i": 1, "kind": "tool", "agent": "critic", "data": {"command": "pytest -q", "exit_code": 1}},
              {"i": 2, "kind": "tool", "agent": "critic", "data": {"command": "python3 -c 'print(f(-1))'",
                                                                   "exit_code": 0}},
              {"i": 3, "kind": "tool", "agent": "critic", "data": {"tool_name": "Read", "file_path": "a.py"}},
              {"i": 4, "kind": "tool", "agent": "builder", "data": {"command": "pytest -q", "exit_code": 1}}]

    def check(self, fact, **extra):
        claim = {"status": "failed", "text": "x", "fact": fact, **extra}
        return fm.verify_claim(claim, self.EVENTS, "critic")

    def test_a_finding_needs_a_failing_command(self):
        self.assertEqual(self.check(1), "supported")
        self.assertEqual(self.check(2), "unsupported")              # passed: shows nothing by itself
        self.assertEqual(self.check(2, expect="pass"), "supported")  # the output is the proof
        self.assertEqual(self.check(3), "unsupported")              # a file read is not a command
        self.assertEqual(self.check(4), "unsupported")              # someone else's command
        self.assertEqual(self.check(None), "unsupported")

    def test_expect_pass_kept_only_on_findings(self):
        claims = _check_claims([{"status": "failed", "text": "a", "fact": 2, "expect": "pass"},
                                   {"status": "done", "text": "b", "fact": 1, "expect": "pass"}])
        self.assertEqual(claims[0]["expect"], "pass")
        self.assertNotIn("expect", claims[1])


class LineRun(ProjectCase):
    def setUp(self):
        super().setUp()
        init_repo(self.project, {"app.py": "x = 1\n"})
        git(self.project, "config", "user.name", "test")  # approve's merge commit needs a name
        git(self.project, "config", "user.email", "test@example.invalid")
        self.rid = fm.start_run(self.project, "factory-line", "add a feature", "person", "", None, None, None)

    def handoff(self, agent, claims):
        path = self.project.parent / f"claims-{agent}.json"
        path.write_text(json.dumps(claims), encoding="utf-8")
        return fm.write_handoff(self.project, agent, json.loads(path.read_text(encoding="utf-8")))

    def commit(self, rel, text, msg="change"):
        (self.project / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.project / rel).write_text(text, encoding="utf-8")
        git(self.project, "add", "-A")
        git(self.project, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", msg)


class TestFindings(LineRun):
    def test_open_until_the_same_command_passes(self):
        run = fm.load_run(self.project)
        self.assertEqual((run["findings"], run["base_branch"]), ([], "main"))
        bad = bash(self.project, "code-review", "pytest -q tests/test_new.py", 1)
        note = self.handoff("code-review", [{"status": "failed", "text": "empty input crashes", "fact": bad}])
        self.assertIn("f1 open: empty input crashes", note.read_text(encoding="utf-8"))
        self.assertEqual([f["id"] for f in fm.open_findings(fm.load_run(self.project))], ["f1"])
        with self.assertRaises(fm.FormationError) as e:
            fm.stop_run(self.project, "done")
        self.assertIn("still open (f1)", str(e.exception))
        other = bash(self.project, "code-review", "pytest -q", 0)        # a different command closes nothing
        self.handoff("code-review", [{"status": "done", "text": "suite passes", "fact": other}])
        self.assertEqual(len(fm.open_findings(fm.load_run(self.project))), 1)
        good = bash(self.project, "code-review", "pytest -q tests/test_new.py", 0)
        note = self.handoff("code-review", [{"status": "done", "text": "fixed", "fact": good}])
        self.assertIn(f"f1 closed by #{good}", note.read_text(encoding="utf-8"))
        self.assertEqual(fm.open_findings(fm.load_run(self.project)), [])
        fm.set_agent(self.project, "app-check", "stopped", "no app to start")
        record = json.loads(fm.stop_run(self.project, "done").read_text(encoding="utf-8"))
        self.assertEqual(record["findings"][0]["state"], "closed")

    def test_unproven_findings_never_open(self):
        ok = bash(self.project, "security-review", "grep -rn password .", 0)
        note = self.handoff("security-review", [{"status": "failed", "text": "secret in code", "fact": ok}])
        self.assertIn("not proven", note.read_text(encoding="utf-8"))
        self.assertEqual(fm.load_run(self.project)["findings"], [])
        note = self.handoff("security-review", [{"status": "failed", "text": "secret in code", "fact": ok,
                                                 "expect": "pass"}])
        self.assertIn("read it before acting", note.read_text(encoding="utf-8"))
        self.assertEqual(len(fm.open_findings(fm.load_run(self.project))), 1)

    def test_builder_claims_never_open_findings(self):
        bad = bash(self.project, "builder", "pytest -q", 1)
        self.handoff("builder", [{"status": "failed", "text": "could not finish", "fact": bad}])
        self.assertEqual(fm.load_run(self.project)["findings"], [])

    def test_a_finding_that_comes_back_is_a_repeat(self):
        cmd = "pytest -q tests/test_edge.py"
        self.handoff("code-review", [{"status": "failed", "text": "edge", "fact": bash(self.project, "code-review", cmd, 1)}])
        self.handoff("code-review", [{"status": "done", "text": "ok", "fact": bash(self.project, "code-review", cmd, 0)}])
        self.handoff("code-review", [{"status": "failed", "text": "edge", "fact": bash(self.project, "code-review", cmd, 1)}])
        rows = fm.load_run(self.project)["findings"]
        self.assertEqual([(f["id"], f["state"], f["repeat"]) for f in rows],
                         [("f1", "closed", False), ("f2", "open", True)])
        r = run_cli(self.project, "findings")
        self.assertIn("REPEAT", r.stdout)
        self.assertIn("came back after it was fixed", " ".join(fm.risk_report(self.project)["reasons"]))

    def test_two_reviewers_one_problem_is_one_finding(self):
        cmd = "pytest -q"
        self.handoff("code-review", [{"status": "failed", "text": "a", "fact": bash(self.project, "code-review", cmd, 1)}])
        self.handoff("security-review", [{"status": "failed", "text": "b", "fact": bash(self.project, "security-review", cmd, 1)}])
        self.assertEqual(len(fm.load_run(self.project)["findings"]), 1)

    def test_the_same_reviewer_closes_a_stale_proof_with_a_new_check(self):
        # Run 104056: the proof hard-coded the old colours, so it could never pass after the fix.
        stale = "python3 -c 'assert COLOUR == \"#ff0000\"'"
        self.handoff("ui-review", [{"status": "failed", "text": "wrong colour", "fact": bash(self.project, "ui-review", stale, 1)}])
        fresh = bash(self.project, "ui-review", "python3 -c 'import theme; assert theme.ok()'", 0)
        other = bash(self.project, "code-review", "python3 -c 'import theme; assert theme.ok()'", 0)
        self.handoff("code-review", [{"status": "done", "text": "colour ok", "fact": other, "closes": "f1"}])
        self.assertEqual(len(fm.open_findings(fm.load_run(self.project))), 1)  # not its finding
        note = self.handoff("ui-review", [{"status": "done", "text": "colour ok", "fact": fresh, "closes": "f1"}])
        self.assertIn(f"f1 closed by #{fresh} (ui-review's re-check)", note.read_text(encoding="utf-8"))
        self.assertEqual(fm.open_findings(fm.load_run(self.project)), [])

    def test_closes_needs_a_passing_run_after_the_finding(self):
        early = bash(self.project, "ui-review", "python3 -c 'assert 1'", 0)
        self.handoff("ui-review", [{"status": "failed", "text": "x", "fact": bash(self.project, "ui-review", "false", 1)}])
        self.handoff("ui-review", [{"status": "done", "text": "ok", "fact": early, "closes": "f1"}])
        bad = bash(self.project, "ui-review", "python3 -c 'assert 0'", 1)
        self.handoff("ui-review", [{"status": "done", "text": "ok", "fact": bad, "closes": "f1"}])
        self.assertEqual(len(fm.open_findings(fm.load_run(self.project))), 1)
        with self.assertRaises(fm.FormationError):
            self.handoff("ui-review", [{"status": "done", "text": "ok", "fact": early, "closes": "../x"}])

    def test_main_session_closes_with_its_own_rerun(self):
        cmd = "pytest -q tests/test_x.py"
        early = bash(self.project, None, cmd, 0)
        self.handoff("code-review", [{"status": "failed", "text": "x", "fact": bash(self.project, "code-review", cmd, 1)}])
        for fact in (early, bash(self.project, None, "pytest -q", 0), bash(self.project, None, cmd, 1)):
            r = run_cli(self.project, "findings", "close", "f1", "--fact", str(fact))
            self.assertEqual(r.returncode, 1, fact)
            self.assertIn("Fix:", r.stderr)
        good = bash(self.project, None, cmd, 0)
        r = run_cli(self.project, "findings", "close", "f1", "--fact", str(good))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "f1: closed"), r.stderr)


class TestRisk(LineRun):
    def test_low_risk(self):
        self.commit("lib/math.py", "y = 2\n")
        rep = fm.risk_report(self.project)
        self.assertEqual((rep["reasons"], rep["screens"], rep["files"]), ([], False, ["lib/math.py"]))
        r = run_cli(self.project, "risk")
        self.assertIn("low risk", r.stdout)

    def test_always_ask_and_risky_code(self):
        self.commit(".github/workflows/ci.yml", "on: push\n")
        self.commit("package.json", "{}\n")
        self.commit("src/auth/login.py", "ok = 1\n")
        self.commit("db/migrations/001_add.sql", "select 1;\n")
        self.commit("web/components/Button.tsx", "export {}\n")
        rep = fm.risk_report(self.project)
        text = " ".join(rep["reasons"])
        for words in ("CI configuration", "dependencies", "login, payments", "database migration"):
            self.assertIn(words, text)
        self.assertTrue(rep["screens"])
        r = run_cli(self.project, "risk")
        self.assertIn("needs the person:", r.stdout)
        self.assertIn("screen files changed: yes", r.stdout)


class TestDecision(LineRun):
    def finish(self):
        self.commit("feature.py", "def f():\n    return 1\n", "builder: round 1")
        fm.set_agent(self.project, "app-check", "stopped", "no app to start")
        fm.stop_run(self.project, "done")

    def test_approve_merges_into_the_start_branch_and_never_pushes(self):
        with self.assertRaises(fm.FormationError):
            fm.approve_run(self.project, self.rid)  # still running
        self.finish()
        r = run_cli(self.project, "approve", self.rid)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("into main", r.stdout)
        self.assertIn("Nothing was pushed", r.stdout)
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), "main")
        self.assertTrue((self.project / "feature.py").exists())
        self.assertIn(f"Merge formation/{self.rid}", git(self.project, "log", "-1", "--format=%s").stdout)
        record = json.loads((fm.run_dir(self.project, self.rid) / "record.json").read_text(encoding="utf-8"))
        self.assertEqual(record["decision"]["choice"], "approved")
        self.assertEqual(record["end_commit"], git(self.project, "rev-parse", f"formation/{self.rid}").stdout.strip())

    def test_approve_refuses_uncommitted_changes(self):
        self.finish()
        (self.project / "app.py").write_text("x = 2\n", encoding="utf-8")
        r = run_cli(self.project, "approve", self.rid)
        self.assertEqual(r.returncode, 1)
        self.assertIn("uncommitted", r.stderr)
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), f"formation/{self.rid}")

    def test_conflict_merges_nothing(self):
        self.finish()
        git(self.project, "checkout", "-q", "main")
        self.commit("feature.py", "def f():\n    return 2\n", "main moved on")
        before = git(self.project, "rev-parse", "main").stdout
        r = run_cli(self.project, "approve", self.rid)
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not merge cleanly", r.stderr)
        self.assertEqual(git(self.project, "rev-parse", "main").stdout, before)
        self.assertEqual(git(self.project, "status", "--porcelain").stdout.strip(), "")

    def test_reject_keeps_the_branch(self):
        self.finish()
        r = run_cli(self.project, "reject", self.rid, "--note", "not needed")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(fm.load_run(self.project, self.rid)["decision"]["choice"], "rejected")
        self.assertTrue(git(self.project, "rev-parse", "--verify", f"formation/{self.rid}").stdout.strip())

    def test_rework_keeps_the_models_and_efforts(self):
        self.finish()
        rid = fm.start_run(self.project, "factory-line", "t", "person", "", None, None,
                           "security-review=haiku,builder=sonnet", session_model="opus", effort="builder=high")
        fm.stop_run(self.project, "failed")
        before = fm.load_run(self.project, rid)
        after = fm.load_run(self.project, fm.rework_run(self.project, rid, "again"))
        self.assertEqual((after["models"], after["efforts"]), (before["models"], before["efforts"]))
        self.assertEqual(next(a["model"] for a in after["agents"] if a["id"] == "security-review"), "haiku")

    def test_rework_starts_again_on_the_same_branch(self):
        self.finish()
        git(self.project, "checkout", "-q", "main")
        r = run_cli(self.project, "rework", self.rid, "--note", "also handle negative numbers")
        self.assertEqual(r.returncode, 0, r.stderr)
        new = fm.load_run(self.project)
        self.assertNotEqual(new["id"], self.rid)
        self.assertEqual((new["from_run"], new["branch"], new["base_branch"]),
                         (self.rid, f"formation/{self.rid}", "main"))
        self.assertIn("also handle negative numbers", new["task"])
        self.assertEqual(fm.load_run(self.project, self.rid)["decision"]["choice"], "rework")
        self.assertEqual(run_cli(self.project, "rework", self.rid, "--note", "x").returncode, 1)  # one run at a time


class TestPanel(LineRun):
    def test_a_line_run_draws_in_the_panel(self):
        from test_panel import VIEW_JS, TestStage, stage_of
        import subprocess
        d = fm.run_dir(self.project, self.rid)
        js = (f"import {{ buildView, parseEvents }} from {json.dumps(VIEW_JS.as_uri())};\n"
              f"const v = buildView({(d / 'run.json').read_text(encoding='utf-8')}, parseEvents({json.dumps((d / 'events.jsonl').read_text(encoding='utf-8'))}));\n"
              "process.stdout.write(JSON.stringify(v));")
        r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        view = json.loads(r.stdout)
        self.assertEqual(len(view["agents"]), 8)
        for width in (240, 560):
            TestStage.assert_fits(self, stage_of(view, width), width)


if __name__ == "__main__":
    unittest.main()
