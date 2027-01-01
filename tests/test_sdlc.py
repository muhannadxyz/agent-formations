"""AI SDLC: the job file, the person's OK at each step, and the feature branch."""
import json
import re
import unittest

from helpers import REPO, ProjectCase, git, init_repo, run_cli

import fm

BRIEF = {"for": "shop staff", "problem": "finding one order takes minutes",
         "does": ["search orders by customer name"], "wont": ["search inside notes"],
         "done_when": ["typing a name lists that customer's orders"], "checks": ["python3 -m unittest"]}


def piece(title="Search box", **more):
    return {"title": title, "does": "adds it to the orders page", "done_when": ["a test finds one order"],
            "files": ["orders.py"], **more}


def plan(*pieces, route="normal", **more):
    return {"route": route, "why": "a new feature on one page", "risks": ["slow on many orders"],
            "undo": "revert the merge", "pieces": list(pieces) or [piece()], **more}


class SdlcCase(ProjectCase):
    def setUp(self):
        super().setUp()
        init_repo(self.project)
        git(self.project, "config", "user.name", "test")
        git(self.project, "config", "user.email", "test@example.invalid")

    def to_plan(self, idea="search box for orders"):
        fm.start_job(self.project, "orders-search", idea)
        fm.set_brief(self.project, BRIEF)
        return fm.ok_step(self.project)

    def refuses(self, words, fn, *args, **kw):
        with self.assertRaises(fm.FormationError) as e:
            fn(self.project, *args, **kw)
        self.assertIn(words, str(e.exception))
        self.assertIn("Fix:", str(e.exception))


class TestSteps(SdlcCase):
    def test_idea_to_build(self):
        job = self.to_plan()
        self.assertEqual(job["step"], "plan")
        fm.set_plan(self.project, plan(piece(), piece("Empty state")))
        job = fm.ok_step(self.project, "looks right")
        self.assertEqual((job["step"], job["branch"], job["base"]), ("build", "sdlc/orders-search", "main"))
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), "sdlc/orders-search")
        self.assertEqual([d["step"] for d in job["decisions"]], ["idea", "plan"])
        text = fm.format_job(fm.load_job(self.project))
        self.assertIn("[>] 3. build", text)
        self.assertIn("piece 2: Empty state", text)
        self.assertIn("security (not needed on this route)", text)

    def test_no_ok_without_something_to_approve(self):
        fm.start_job(self.project, "a", "an idea")
        self.refuses("no brief", fm.ok_step)
        self.refuses("at the idea step", fm.set_plan, plan())
        fm.set_brief(self.project, BRIEF)
        fm.ok_step(self.project)
        self.refuses("no plan", fm.ok_step)

    def test_risky_work_needs_the_risky_route_or_a_clear_yes(self):
        self.to_plan("let people reset their password")
        _, light = fm.set_plan(self.project, plan(route="small"))
        self.assertIn("password", light)
        self.refuses("looks like risky work", fm.ok_step)
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), "main")
        job = fm.ok_step(self.project, lighter=True)
        self.assertEqual(job["decisions"][-1]["choice"], "ok, lighter route")

    def test_risky_route_has_no_warning(self):
        self.to_plan("let people reset their password")
        self.assertIsNone(fm.set_plan(self.project, plan(route="risky"))[1])

    def test_an_author_is_not_a_login(self):
        self.to_plan("list books by author")
        self.assertIsNone(fm.set_plan(self.project, plan(route="small"))[1])

    def test_uncommitted_changes_stop_the_branch(self):
        self.to_plan()
        fm.set_plan(self.project, plan())
        (self.project / "app.py").write_text("changed\n", encoding="utf-8")
        self.refuses("uncommitted changes", fm.ok_step)
        self.assertEqual(fm.load_job(self.project)["step"], "plan")

    def test_back_keeps_merged_pieces(self):
        self.to_plan()
        fm.set_plan(self.project, plan(piece(), piece("Empty state")))
        fm.ok_step(self.project)
        p = self.project / ".formations" / "sdlc" / "orders-search.json"
        job = json.loads(p.read_text(encoding="utf-8"))
        job["pieces"][0]["state"] = "merged"
        p.write_text(json.dumps(job), encoding="utf-8")
        self.refuses("say why", fm.back_to, "plan", " ")
        fm.back_to(self.project, "plan", "the list is too long")
        self.refuses("no plan", fm.ok_step)
        job, _ = fm.set_plan(self.project, plan(piece("Pages")))
        self.assertEqual([x["title"] for x in job["pieces"]], ["Search box", "Pages"])
        self.assertEqual(fm.ok_step(self.project)["branch"], "sdlc/orders-search")

    def test_every_planner_has_an_id(self):
        job = self.to_plan()
        self.assertEqual(job["planners"], [{"id": "sdlc/orders-search/planner", "tool_id": None}])
        self.assertIn("planner: sdlc/orders-search/planner (ID from the AI tool: none recorded)", fm.format_job(job))
        self.refuses("can't be", fm.set_plan, plan(), "two words\n")
        fm.set_plan(self.project, plan(), "a1b2")
        job, _ = fm.set_plan(self.project, plan(piece("Smaller")))  # the same planner's plan, corrected
        self.assertEqual(job["planners"], [{"id": "sdlc/orders-search/planner", "tool_id": "a1b2"}])
        fm.ok_step(self.project)
        job = fm.back_to(self.project, "plan", "too big")
        self.assertEqual([x["id"] for x in job["planners"]],
                         ["sdlc/orders-search/planner", "sdlc/orders-search/planner-2"])
        self.assertIn("planner-2 (ID from the AI tool: none recorded)", fm.format_job(fm.load_job(self.project)))

    def test_a_job_from_before_planner_ids(self):
        self.to_plan()
        p = self.project / ".formations" / "sdlc" / "orders-search.json"
        job = json.loads(p.read_text(encoding="utf-8"))
        del job["planners"]
        p.write_text(json.dumps(job), encoding="utf-8")
        job, _ = fm.set_plan(self.project, plan(), "a1b2")
        self.assertEqual(job["planners"], [{"id": "sdlc/orders-search/planner", "tool_id": "a1b2"}])

    def test_the_examples_in_the_instructions_work(self):
        text = (REPO / "skills" / "run" / "sdlc.md").read_text(encoding="utf-8")
        brief, example = (json.loads(x) for x in re.findall(r"```json\n(.*?)```", text, re.S)[:2])
        fm.start_job(self.project, "a", "an idea")
        fm.set_brief(self.project, brief)
        fm.ok_step(self.project)
        self.assertIsNone(fm.set_plan(self.project, example)[1])
        for route in fm.ROUTES:
            self.assertIn(f"| `{route}` |", text)


class TestJobs(SdlcCase):
    def test_one_active_job_pause_and_resume(self):
        fm.start_job(self.project, "first", "one")
        self.refuses("first is still at the idea step", fm.start_job, "second", "two")
        fm.pause_job(self.project)
        fm.start_job(self.project, "second", "two")
        self.refuses("second is active", fm.resume_job, "first")
        fm.pause_job(self.project)
        self.assertEqual(fm.resume_job(self.project, "first")["state"], "active")
        self.assertEqual(fm.load_job(self.project)["name"], "first")
        self.assertEqual(len(fm.list_jobs(self.project)), 2)

    def test_names_cannot_leave_the_folder(self):
        for bad in ("../x", "A b", "", "x" * 41):
            self.refuses("can't be a job name", fm.start_job, bad, "idea")

    def test_damaged_or_changed_file(self):
        fm.start_job(self.project, "a", "idea")
        p = self.project / ".formations" / "sdlc" / "a.json"
        good = json.loads(p.read_text(encoding="utf-8"))
        for change in ({"branch": "--force"}, {"step": "deploy"}, {"pieces": ["x"]}):
            p.write_text(json.dumps({**good, **change}), encoding="utf-8")
            self.refuses("damaged", fm.load_job)
        p.write_text("{", encoding="utf-8")
        self.refuses("damaged", fm.load_job)

    def test_secrets_are_redacted_and_git_ignores_the_file(self):
        fm.start_job(self.project, "a", "use ghp_" + "a" * 36)
        self.assertNotIn("ghp_", (self.project / ".formations" / "sdlc" / "a.json").read_text(encoding="utf-8"))
        self.assertEqual(git(self.project, "status", "--porcelain").stdout, "")

    def test_bad_brief_and_plan(self):
        fm.start_job(self.project, "a", "idea")
        self.refuses("hides a failure", fm.set_brief, {**BRIEF, "checks": ["npm test | tail"]})
        self.refuses("wont must be a list", fm.set_brief, {**BRIEF, "wont": []})
        self.refuses("the problem it solves is missing", fm.set_brief, {**BRIEF, "problem": ""})
        fm.set_brief(self.project, BRIEF)
        fm.ok_step(self.project)
        self.refuses("route 'huge' is unknown", fm.set_plan, plan(route="huge"))
        self.refuses("1 to 12 pieces", fm.set_plan, plan(*[piece()] * 13))
        self.refuses("piece 1's done_when", fm.set_plan, plan(piece(done_when=[])))

    def test_needs_git(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            r = run_cli(d, "sdlc")
            self.assertIn("no AI SDLC job yet", r.stderr)
            self.assertIn("no AI SDLC job yet", run_cli(d, "sdlc", "ok").stderr)
            with self.assertRaises(fm.FormationError) as e:
                fm.start_job(d, "a", "idea")
            self.assertIn("needs a git project", str(e.exception))

    def test_cli(self):
        def file(name, data):
            p = self.project.parent / f"{self.project.name}-{name}"
            p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            self.addCleanup(p.unlink)
            return str(p)
        r = run_cli(self.project, "sdlc", "start", "pw")
        self.assertIn("add --file", r.stderr)
        r = run_cli(self.project, "sdlc", "start", "pw", "--file", file("idea", "reset a password"))
        self.assertIn("next: write the brief", r.stdout, r.stderr)
        run_cli(self.project, "sdlc", "brief", "--file", file("brief", BRIEF))
        run_cli(self.project, "sdlc", "ok")
        r = run_cli(self.project, "sdlc", "plan", "--file", file("plan", plan()))
        self.assertIn("looks like risky work", r.stderr)
        r = run_cli(self.project, "sdlc", "ok", "--lighter", "--note", "yes")
        self.assertIn("branch: sdlc/pw, made from main", r.stdout, r.stderr)
        self.assertIn("pw", run_cli(self.project, "sdlc", "list").stdout)


class TestBuildAndShip(SdlcCase):
    def setUp(self):
        super().setUp()
        self.n = 0

    def building(self, *pieces, route="small", checks=("true",)):
        fm.start_job(self.project, "orders-search", "search box for orders")
        fm.set_brief(self.project, {**BRIEF, "checks": list(checks)})
        fm.ok_step(self.project)
        fm.set_plan(self.project, plan(*pieces, route=route))
        return fm.ok_step(self.project)

    def run_of(self, formation, path="orders.py", lines=3, result="done"):
        """A finished run that changed `path`, as a formation would leave it (path None: changed nothing)."""
        rid = fm.start_run(self.project, formation, "build it", "person", "", None, None, None)
        if path:
            self.n += 1
            p = self.project / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("".join(f"x{self.n}_{k} = 1\n" for k in range(lines)), encoding="utf-8")
            git(self.project, "add", "-A")
            git(self.project, "commit", "-q", "-m", "work")
        if result == "done" and formation in ("factory-line", "red-vs-blue"):  # their own done rules have their own tests
            run = fm.load_run(self.project, rid)
            fm.stop_run(self.project, "failed")
            run = fm.load_run(self.project, rid)
            run["state"] = "done"
            fm.save_run(self.project, run)
        else:
            fm.stop_run(self.project, result)
        return rid

    def test_pieces_to_ship(self):
        self.building(piece(), piece("Empty state"))
        one = self.run_of("critic-pair")
        job, warnings = fm.attach_run(self.project, one)
        self.assertEqual((job["pieces"][0]["state"], job["pieces"][0]["lines"], warnings), ("built", 3, []))
        self.assertIn(f"approve {one}", fm.next_line(job))
        self.refuses("approves a run, not the step", fm.ok_step)
        fm.approve_run(self.project, one)
        job = fm.sync_job(self.project)
        self.assertEqual([p["state"] for p in job["pieces"]], ["merged", "open"])
        self.assertIn("build piece 2", fm.next_line(job))
        two = self.run_of("critic-pair", "empty.py")
        fm.approve_run(self.project, two)  # approved before it was attached
        job, _ = fm.attach_run(self.project, two)
        self.assertEqual(job["step"], "ship")
        self.refuses("not every check has passed", fm.ok_step)
        self.refuses("not every check has passed", fm.pull_request)
        self.refuses("not one of the checks", fm.run_check, "rm -rf x")
        self.assertEqual(fm.run_check(self.project, "true"), 0)
        text = fm.pull_request(self.project).read_text(encoding="utf-8")
        for words in ("finding one order takes minutes", "2. Empty state", "- `true` passed", "revert the merge"):
            self.assertIn(words, text)
        self.assertEqual(fm.ok_step(self.project)["state"], "shipped")
        self.assertEqual(git(self.project, "log", "--oneline", "main").stdout.count("\n"), 1)  # main untouched
        fm.start_job(self.project, "next-one", "another idea")

    def test_a_check_counts_only_for_the_code_it_ran_on(self):
        self.building(checks=["test -f orders.py", "test ! -f late.py"])
        fm.approve_run(self.project, rid := self.run_of("critic-pair"))
        fm.attach_run(self.project, rid)
        for c in ("test -f orders.py", "test ! -f late.py"):
            self.assertEqual(fm.run_check(self.project, c), 0)
        (self.project / "late.py").write_text("x = 1\n", encoding="utf-8")
        git(self.project, "add", "-A")
        self.refuses("uncommitted changes", fm.run_check, "test -f orders.py")
        git(self.project, "commit", "-q", "-m", "late")
        self.refuses("not every check has passed", fm.ok_step)
        self.assertEqual(fm.run_check(self.project, "test ! -f late.py"), 1)
        self.refuses("test ! -f late.py", fm.ok_step)
        git(self.project, "checkout", "-q", "main")
        self.refuses("not on sdlc/orders-search", fm.run_check, "test -f orders.py")

    def test_rework_and_reject_reopen_the_piece(self):
        self.building()
        one = self.run_of("critic-pair")
        fm.attach_run(self.project, one)
        two = fm.rework_run(self.project, one, "sort the list")
        self.assertEqual(fm.sync_job(self.project)["pieces"][0]["state"], "open")
        self.refuses("still running", fm.attach_run, two)
        out = run_cli(self.project, "sdlc").stdout  # not "build piece 1", which would start it twice
        self.assertIn(f"next: finish run {two} (critic-pair), then attach it", out)
        fm.stop_run(self.project, "done")
        fm.attach_run(self.project, two)
        fm.reject_run(self.project, two)
        self.assertIsNone(fm.sync_job(self.project)["pieces"][0]["run"])

    def test_runs_that_do_not_fit(self):
        self.building(route="normal")
        self.refuses("critic-pair is too light", fm.attach_run, self.run_of("critic-pair"))
        git(self.project, "checkout", "-q", "sdlc/orders-search")
        self.refuses("finished as failed", fm.attach_run, self.run_of("factory-line", result="failed"))
        git(self.project, "checkout", "-q", "main")
        self.refuses("not started from sdlc/orders-search", fm.attach_run, self.run_of("factory-line"))
        self.refuses("there is no run", fm.attach_run, "../x")

    def test_warns_about_a_big_piece_and_risky_files(self):
        self.building()
        _, warnings = fm.attach_run(self.project, self.run_of("critic-pair", "src/login.py", 401))
        self.assertIn("changes 401 lines", warnings[0])
        self.assertIn("src/login.py", warnings[1])

    def test_lock_files_do_not_count_as_size(self):
        self.building()
        job, warnings = fm.attach_run(self.project, self.run_of("critic-pair", "package-lock.json", 900))
        self.assertEqual((job["pieces"][0]["lines"], warnings), (0, []))

    def risky_built(self):
        self.building(route="risky")
        rid = self.run_of("factory-line")
        fm.attach_run(self.project, rid)
        fm.approve_run(self.project, rid)
        job = fm.sync_job(self.project)
        self.assertEqual(job["step"], "security")
        self.assertIn("red-vs-blue", fm.next_line(job))

    def test_risky_route_waits_for_the_security_fixes(self):
        self.risky_built()
        self.refuses("runs as Red vs blue", fm.attach_run, self.run_of("critic-pair", None))
        git(self.project, "checkout", "-q", "sdlc/orders-search")
        rid = self.run_of("red-vs-blue", "fix.py")
        job, _ = fm.attach_run(self.project, rid)
        self.assertEqual(job["step"], "security")
        fm.approve_run(self.project, rid)
        self.assertEqual(fm.sync_job(self.project)["step"], "ship")

    def test_attacks_that_change_nothing_need_no_approval(self):
        self.risky_built()
        job, _ = fm.attach_run(self.project, self.run_of("red-vs-blue", None))
        self.assertEqual(job["step"], "ship")

    def test_back_from_ship_adds_a_piece_and_forgets_the_checks(self):
        self.building()
        fm.approve_run(self.project, rid := self.run_of("critic-pair"))
        fm.attach_run(self.project, rid)
        fm.run_check(self.project, "true")
        job = fm.back_to(self.project, "plan", "the box is hard to find")
        self.assertEqual((len(job["pieces"]), job["checked"]), (1, {}))

    def test_cli(self):
        self.building(checks=["exit 3"])
        rid = self.run_of("critic-pair")
        self.assertIn("piece 1", run_cli(self.project, "sdlc", "attach", rid).stdout)
        run_cli(self.project, "approve", rid)
        self.assertIn("[>] 5. ship", run_cli(self.project, "sdlc").stdout)
        r = run_cli(self.project, "sdlc", "check", "exit 3")
        self.assertEqual((r.returncode, r.stdout.strip()), (1, "FAILED (exit 3): exit 3"))
        self.assertIn("not every check", run_cli(self.project, "sdlc", "pr").stderr)


if __name__ == "__main__":
    unittest.main()
