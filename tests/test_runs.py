import json
import shutil
import unittest

from helpers import ProjectCase, git, init_repo, run_cli

import fm


def read_js(path, var):
    text = path.read_text(encoding="utf-8")
    prefix = f"window.{var} = "
    assert text.startswith(prefix), text[:60]
    return json.loads(text[len(prefix):].rstrip().rstrip(";"))


class TestNames(ProjectCase):
    def test_role_names_default(self):
        pair = fm.assign_names(fm.load_formation("critic-pair", self.project), None, False)
        self.assertEqual([a["id"] for a in pair], ["builder", "critic"])
        critic = pair[1]
        self.assertEqual(
            {k: critic[k] for k in ("id", "role", "name", "label", "model", "state")},
            {"id": "critic", "role": "critic", "name": "critic", "label": "critic",
             "model": "opus", "state": "waiting"},
        )
        contest = fm.assign_names(fm.load_formation("contest", self.project), None, False)
        self.assertEqual([a["id"] for a in contest], ["entrant-a", "entrant-b", "entrant-c", "judge"])
        self.assertEqual(contest[1]["role"], "entrant")

    def test_friendly_names(self):
        agents = fm.assign_names(fm.load_formation("contest", self.project), None, True)
        self.assertEqual([a["name"] for a in agents], ["Ash", "Bo", "Cy", "Dee"])
        self.assertEqual(agents[0]["label"], "Ash (entrant-a)")
        pair = fm.assign_names(fm.load_formation("critic-pair", self.project), None, True)
        self.assertEqual(pair[0]["label"], "Ash (builder)")

    def test_names_flag_wins(self):
        f = fm.load_formation("critic-pair", self.project)
        agents = fm.assign_names(f, "builder=Ada,critic=Rex", True)
        self.assertEqual([a["label"] for a in agents], ["Ada (builder)", "Rex (critic)"])
        agents = fm.assign_names(f, "critic=Rex", False)
        self.assertEqual([a["label"] for a in agents], ["builder", "Rex (critic)"])
        with self.assertRaises(fm.FormationError):
            fm.assign_names(f, "critic=Re:x", False)
        with self.assertRaises(fm.FormationError):
            fm.assign_names(f, "nobody=Rex", False)


class TestModels(ProjectCase):
    def test_critic_differs_from_builder(self):
        f = fm.load_formation("critic-pair", self.project)
        models, notes = fm.pick_models(f, "opus", False, None, set())
        self.assertEqual(models, {"builder": "inherit", "critic": "fable"})
        models, _ = fm.pick_models(f, "sonnet", False, None, set())
        self.assertEqual(models["critic"], "opus")
        models, _ = fm.pick_models(f, "sonnet", True, None, set())
        self.assertEqual(models["critic"], "fable")
        models, _ = fm.pick_models(f, "sonnet", False, "critic=haiku", set())
        self.assertEqual(models["critic"], "haiku")
        judge, _ = fm.pick_models(fm.load_formation("contest", self.project), "opus", False, None, set())
        self.assertEqual(judge, {"entrant": "inherit", "judge": "sonnet"})

    def test_model_fallback_logged(self):
        f = fm.load_formation("critic-pair", self.project)
        models, notes = fm.pick_models(f, "opus", False, None, {"fable"})
        self.assertEqual(models["critic"], "sonnet")
        self.assertEqual(len(notes), 1)
        self.assertIn("fable", notes[0])
        self.assertIn("sonnet", notes[0])
        rid = fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None,
                           session_model="opus", unavailable={"fable"})
        run = fm.load_run(self.project, rid)
        self.assertEqual(run["fallback_notes"], notes)
        critic = [a for a in run["agents"] if a["id"] == "critic"][0]
        self.assertEqual(critic["model"], "sonnet")

    def test_is_risky(self):
        self.assertTrue(fm.is_risky(["src/Auth/handler.py"]))
        self.assertTrue(fm.is_risky(["app.py", "billing/PAYMENT.ts"]))
        self.assertFalse(fm.is_risky(["src/calc.py", "README.md"]))


class TestPlan(ProjectCase):
    def test_plan_runs_nothing(self):
        r = run_cli(self.project, "plan", "critic-pair", "--max-rounds", "2", "--names", "friendly")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Ash (builder)", r.stdout)
        self.assertIn("Rounds: at most 2 (--max-rounds 2; formation limit 3)", r.stdout)
        self.assertIn("Agents limit: 2", r.stdout)
        self.assertIn("1.5x to 3.0x a Solo run", r.stdout)
        self.assertFalse((self.project / ".formations").exists())
        r = run_cli(self.project, "plan", "contest", "--json")
        plan = json.loads(r.stdout)
        self.assertEqual(plan["cost_x_solo"], [3.0, 4.0])
        self.assertEqual(plan["limits"], {"agents": 4, "rounds": 1})
        self.assertEqual(plan["round_cap"], 1)
        self.assertEqual(len(plan["agents"]), 4)
        self.assertIn("tools", plan["agents"][0])
        self.assertTrue(plan["done"] and plan["stop"])
        self.assertFalse((self.project / ".formations").exists())

    def test_plan_has_no_token_estimate(self):
        r = run_cli(self.project, "plan", "critic-pair")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("For actual usage, see Claude Code's /usage and /cost.", r.stdout)
        rest = r.stdout.replace("For actual usage, see Claude Code's /usage and /cost.", "")
        self.assertNotIn("token", rest.lower())
        self.assertNotIn("$", rest)
        for key in ("Agents:", "Rounds:", "Agents limit:", "Done when:", "Stops:", "model "):
            self.assertIn(key, rest)
        plan = json.loads(run_cli(self.project, "plan", "critic-pair", "--json").stdout)
        self.assertFalse([k for k in plan if "token" in k or "budget" in k], plan)
        r = run_cli(self.project, "plan", "critic-pair", "--budget", "$4")
        self.assertEqual(r.returncode, 2)  # the flag is gone


class TestStart(ProjectCase):
    def test_start_creates_branch(self):
        init_repo(self.project)
        rid = fm.start_run(self.project, "critic-pair", "fix bug", "person", "asked", "2", None, None)
        self.assertRegex(rid, r"^\d{8}-\d{6}-critic-pair$")
        branch = git(self.project, "branch", "--show-current").stdout.strip()
        self.assertEqual(branch, f"formation/{rid}")
        self.assertIn("main", git(self.project, "branch").stdout)
        d = self.project / ".formations"
        self.assertEqual((d / ".gitignore").read_text(encoding="utf-8").strip(), "*")
        self.assertEqual((d / "active").read_text(encoding="utf-8").strip(), rid)
        run = json.loads((d / "runs" / rid / "run.json").read_text(encoding="utf-8"))
        self.assertEqual((run["task"], run["picked_by"], run["max_rounds"]), ("fix bug", "person", 2))
        self.assertEqual(run["branch"], f"formation/{rid}")
        self.assertTrue(run["start_commit"])
        live = read_js(d / "runs" / rid / "live.js", "FORMATION_LIVE")
        self.assertEqual(live["id"], rid)
        events = read_js(d / "runs" / rid / "events.js", "FORMATION_EVENTS")
        self.assertEqual(events[0]["kind"], "start")
        runs = read_js(d / "runs" / "index.js", "FORMATION_RUNS")
        self.assertEqual([(x["id"], x["active"]) for x in runs], [(rid, True)])
        self.assertEqual(git(self.project, "status", "--porcelain").stdout, "")

    def test_start_without_git(self):
        rid = fm.start_run(self.project, "solo", "t", "ai", "small task", None, None, None)
        run = fm.load_run(self.project, rid)
        self.assertIsNone(run["branch"])
        self.assertTrue(any("git" in w for w in run["warnings"]))
        fm.clear_active(self.project)
        r = run_cli(self.project, "start", "solo", "--task", "again")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("worker", r.stdout)
        self.assertIn("git", r.stdout + r.stderr)

    def test_start_dirty_tree_keeps_changes(self):
        init_repo(self.project, {"app.py": "v1\n"})
        (self.project / "app.py").write_text("v2 uncommitted\n", encoding="utf-8")
        (self.project / "new.txt").write_text("untracked\n", encoding="utf-8")
        rid = fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "v2 uncommitted\n")
        self.assertEqual((self.project / "new.txt").read_text(encoding="utf-8"), "untracked\n")
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), f"formation/{rid}")
        self.assertEqual(git(self.project, "show", "main:app.py").stdout, "v1\n")
        self.assertTrue(any("uncommitted" in w for w in fm.load_run(self.project, rid)["warnings"]))

    def test_second_start_refused(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        with self.assertRaises(fm.FormationError):
            fm.start_run(self.project, "solo", "t", "person", "", None, None, None)

    def test_agent_round_and_events(self):
        rid = fm.start_run(self.project, "critic-pair", "t", "person", "", None, "builder=Ada", None)
        fm.set_agent(self.project, "builder", "working")
        r = run_cli(self.project, "agent", "Ada", "done", "--note", "built it")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = run_cli(self.project, "round", "2")
        self.assertEqual(r.returncode, 0, r.stderr)
        fm.log_event(self.project, "note", {"text": "</script><b>x</b>"}, "critic")
        run = fm.load_run(self.project, rid)
        self.assertEqual(run["round"], 2)
        self.assertEqual(run["agents"][0]["state"], "done")
        events = fm.read_events(self.project, rid)
        self.assertEqual([e["i"] for e in events], list(range(len(events))))
        self.assertIn("note", [e["kind"] for e in events])
        js = (self.project / ".formations" / "runs" / rid / "events.js").read_text(encoding="utf-8")
        self.assertNotIn("</", js)
        with self.assertRaises(fm.FormationError):
            fm.set_agent(self.project, "builder", "sleeping")

    def test_no_run_writes_nothing(self):
        for call in (lambda: fm.log_event(self.project, "note", {}, None),
                     lambda: fm.set_agent(self.project, "worker", "done"),
                     lambda: fm.set_round(self.project, 2)):
            with self.assertRaises(fm.FormationError):
                call()
        self.assertFalse((self.project / ".formations").exists())

    def test_mode_default_suggest(self):
        self.assertEqual(fm.get_mode(self.project), "suggest")
        r = run_cli(self.project, "mode")
        self.assertEqual(r.stdout.strip(), "suggest")
        r = run_cli(self.project, "mode", "decide")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(fm.get_mode(self.project), "decide")
        settings = json.loads((self.project / ".formations" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["mode"], "decide")
        r = run_cli(self.project, "mode", "always")
        self.assertNotEqual(r.returncode, 0)

    def test_missing_run_clear_error(self):
        rid = fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        shutil.rmtree(self.project / ".formations" / "runs" / rid)
        for args in (["agent", "builder", "working"], ["round", "2"]):
            r = run_cli(self.project, *args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("error:", r.stderr)
            self.assertIn(rid, r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        # corrupt run.json
        fm.clear_active(self.project)
        rid2 = fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        (self.project / ".formations" / "runs" / rid2 / "run.json").write_text("{not json", encoding="utf-8")
        r = run_cli(self.project, "agent", "worker", "working")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        r = run_cli(self.project, "plan", "nope")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)


class TestWorktrees(ProjectCase):
    def _contest(self):
        init_repo(self.project, {"app.py": "v1\n"})
        return fm.start_run(self.project, "contest", "t", "person", "", None, None, None)

    def test_worktrees_created(self):
        rid = self._contest()
        r = run_cli(self.project, "worktrees", rid, "3")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertEqual(len(lines), 3)
        for letter, line in zip("abc", lines):
            aid = f"entrant-{letter}"
            path = self.project / ".formations" / "worktrees" / rid / aid
            branch = f"formation/{rid}-{aid}"
            self.assertEqual(line.split(), [aid, str(path), branch])
            self.assertEqual((path / "app.py").read_text(encoding="utf-8"), "v1\n")
            self.assertEqual(git(path, "branch", "--show-current").stdout.strip(), branch)
        # the main checkout stays on the run branch, untouched and clean
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), f"formation/{rid}")
        self.assertEqual(git(self.project, "status", "--porcelain").stdout, "")
        run = fm.load_run(self.project, rid)
        self.assertEqual(sorted(run["worktrees"]), ["entrant-a", "entrant-b", "entrant-c"])
        self.assertTrue(any(e["kind"] == "worktrees" for e in fm.read_events(self.project, rid)))
        # running it again reuses the same worktrees
        again = run_cli(self.project, "worktrees", rid, "3")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(again.stdout, r.stdout)

    def test_worktrees_fewer_and_too_many(self):
        rid = self._contest()
        self.assertEqual([w["id"] for w in fm.make_worktrees(self.project, rid, 2)], ["entrant-a", "entrant-b"])
        r = run_cli(self.project, "worktrees", rid, "4")
        self.assertEqual(r.returncode, 1)
        self.assertIn("error:", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_worktrees_need_git(self):
        rid = fm.start_run(self.project, "contest", "t", "person", "", None, None, None)
        r = run_cli(self.project, "worktrees", rid, "3")
        self.assertEqual(r.returncode, 1)
        self.assertIn("git", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse((self.project / ".formations" / "worktrees").exists())

    def test_worktrees_unknown_run(self):
        self._contest()
        r = run_cli(self.project, "worktrees", "nope", "3")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)

    def test_worktrees_dirty_tree_warns(self):
        rid = self._contest()
        (self.project / "app.py").write_text("v2 uncommitted\n", encoding="utf-8")
        r = run_cli(self.project, "worktrees", rid, "1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("uncommitted", r.stderr)
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "v2 uncommitted\n")

    def test_worktrees_remove_keeps_branches(self):
        rid = self._contest()
        fm.make_worktrees(self.project, rid, 3)
        r = run_cli(self.project, "worktrees", rid, "--remove")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.project / ".formations" / "worktrees" / rid / "entrant-a").exists())
        branches = git(self.project, "branch").stdout
        for letter in "abc":
            self.assertIn(f"formation/{rid}-entrant-{letter}", branches)


class TestSkillHelpers(ProjectCase):
    def test_events_cli(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "pytest -q", "exit_code": 1}, "builder")
        fm.log_event(self.project, "tool", {"tool_name": "Edit", "file_path": "app.py"}, "critic")
        r = run_cli(self.project, "events", "--agent", "builder")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("#1", r.stdout)
        self.assertIn("pytest -q", r.stdout)
        self.assertIn("exit 1", r.stdout)
        self.assertNotIn("app.py", r.stdout)

    def test_task_and_reason_from_files(self):
        task = self.project / "task.txt"
        task.write_text("fix the \"quoted\" bug; then `run` $(tests)\nsecond line\n", encoding="utf-8")
        reason = self.project / "reason.txt"
        reason.write_text("small change\n", encoding="utf-8")
        r = run_cli(self.project, "start", "solo", "--task-file", str(task), "--reason-file", str(reason))
        self.assertEqual(r.returncode, 0, r.stderr)
        run = fm.load_run(self.project)
        self.assertEqual(run["task"], "fix the \"quoted\" bug; then `run` $(tests)\nsecond line")
        self.assertEqual(run["reason"], "small change")
        r = run_cli(self.project, "switch", "critic-pair", "--reason-file", str(reason))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(fm.load_run(self.project)["reason"], "small change")
        self.assertEqual(fm.load_run(self.project)["task"], run["task"])

    def test_task_flags_are_exclusive_and_required(self):
        task = self.project / "task.txt"
        task.write_text("t", encoding="utf-8")
        r = run_cli(self.project, "start", "solo", "--task", "t", "--task-file", str(task))
        self.assertEqual(r.returncode, 2)
        self.assertIn("not allowed with", r.stderr)
        r = run_cli(self.project, "start", "solo")
        self.assertEqual(r.returncode, 2)
        r = run_cli(self.project, "start", "solo", "--task", "t", "--reason", "x", "--reason-file", str(task))
        self.assertEqual(r.returncode, 2)
        r = run_cli(self.project, "start", "solo", "--task-file", str(self.project / "missing.txt"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Fix:", r.stderr)
        self.assertIsNone(fm.active_id(self.project))

    def test_deadlines_cli(self):
        r = run_cli(self.project, "deadlines")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ["soft", "90", "hard", "180"])


if __name__ == "__main__":
    unittest.main()


class TestLockedTestsInHandoff(ProjectCase):
    def test_changed_existing_test_is_reported(self):
        init_repo(self.project, {"app.py": "v1\n", "tests/test_app.py": "old\n"})
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        (self.project / "tests" / "test_app.py").write_text("changed\n", encoding="utf-8")
        (self.project / "tests" / "test_new.py").write_text("new\n", encoding="utf-8")
        (self.project / "app.py").write_text("v2\n", encoding="utf-8")
        text = fm.write_handoff(self.project, "worker", []).read_text(encoding="utf-8")
        facts = text.split("## CLAIMS", 1)[0]
        self.assertIn("- Locked test files changed: tests/test_app.py\n", facts)
        self.assertIn("Locked test files were changed: ask the person", text.split("## VERIFICATION", 1)[1])
        rec = json.loads(fm.stop_run(self.project, "done").read_text(encoding="utf-8"))
        self.assertEqual(rec["locked_tests_changed"], ["tests/test_app.py"])

    def test_new_tests_and_other_files_are_not_locked(self):
        init_repo(self.project, {"app.py": "v1\n", "tests/test_app.py": "old\n"})
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        (self.project / "tests" / "test_new.py").write_text("new\n", encoding="utf-8")
        (self.project / "app.py").write_text("v2\n", encoding="utf-8")
        text = fm.write_handoff(self.project, "worker", []).read_text(encoding="utf-8")
        self.assertIn("- Locked test files changed: none\n", text)
        self.assertNotIn("ask the person", text)
        rec = json.loads(fm.stop_run(self.project, "done").read_text(encoding="utf-8"))
        self.assertEqual(rec["locked_tests_changed"], [])

    def test_outside_git_nothing_is_locked(self):
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        self.assertIn("- Locked test files changed: none\n", fm.write_handoff(self.project, "worker", []).read_text(encoding="utf-8"))
