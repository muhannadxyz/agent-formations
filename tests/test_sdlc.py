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


if __name__ == "__main__":
    unittest.main()
