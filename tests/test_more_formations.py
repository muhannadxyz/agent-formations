"""Fan-out, Council, Chain of command, Board, Watcher and Red vs blue: the rules the plugin enforces for each."""
import json
import shutil
import unittest
from pathlib import Path

from helpers import ProjectCase, deep, git, init_repo, run_cli
from test_hook import HookCase
from test_panel import stage_of, view_of
from test_view import run_js

import fm

NEW = ("board", "chain-of-command", "council", "fan-out", "red-vs-blue", "watcher")
FILES = {"src/a.py": "def retry():\n    for attempt in range(3):\n        send()\n", "src/b.py": "TIMEOUT = 30\n",
         "web/c.js": "const tries = 5;\n"}


class RunCase(ProjectCase):
    def setUp(self):
        super().setUp()
        init_repo(self.project, FILES)

    def start(self, name, **kw):
        return fm.start_run(self.project, name, "t", "person", "", kw.pop("max_rounds", None), None, None, **kw)

    def read(self, agent, path):
        return fm.log_event(self.project, "tool", {"tool_name": "Read", "file_path": path}, agent)["i"]

    def bash(self, agent, command, code=0):
        return fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": command, "exit_code": code}, agent)["i"]

    def note(self, agent, *claims):
        path = fm.write_handoff(self.project, agent, list(claims))
        return fm.read_events(self.project)[-1]["data"]["verification"], path.read_text(encoding="utf-8")

    def done(self, agent, fact=None):
        return self.note(agent, {"status": "done", "text": "x", "fact": fact})

    def refused(self, words, fn=None, *args, **kw):
        with self.assertRaises(fm.FormationError) as cm:
            (fn or fm.stop_run)(self.project, *(args if fn else ("done",)), **kw)
        self.assertIn(words, str(cm.exception))
        self.assertIn("Fix:", str(cm.exception))

    def finish(self):
        return json.loads(fm.stop_run(self.project, "done").read_text(encoding="utf-8"))


class TestFiles(RunCase):
    def test_built_in_files(self):
        for name in NEW:
            f = fm.load_formation(name, self.project)
            self.assertEqual(fm.validate(f), [], name)
            self.assertIn("Nothing has been run.", fm.format_plan(fm.make_plan(f)))
        for name in ("fan-out", "council"):  # readers of the project never get the web, so nothing can leak
            for r in fm.load_formation(name, self.project)["roles"]:
                self.assertEqual(set(r["tools"]), {"Read", "Grep", "Glob"})
        self.assertTrue(fm.make_plan(fm.load_formation("chain-of-command", self.project))["big"])

    def test_rules(self):
        def of(name):
            return deep(fm.load_formation(name, self.project))
        cases = []
        f = of("fan-out"); f["roles"][0]["kind"] = "critic"; cases.append((f, "uses only reader"))
        f = of("fan-out"); f["roles"][0]["tools"].append("WebFetch"); cases.append((f, "could leak"))
        f = of("council"); f["roles"][1]["tools"] = ["Grep"]; cases.append((f, "can't open files"))
        f = of("chain-of-command"); f["roles"].pop(); f["wiring"] = []; cases.append((f, 'needs a role with kind = "worker"'))
        f = of("red-vs-blue"); f["roles"].pop(); f["wiring"] = []; cases.append((f, 'needs a role with kind = "builder"'))
        f = of("board"); del f["roles"][0]["station"]; cases.append((f, "needs a station"))
        f = of("watcher"); f["roles"].pop(); cases.append((f, "needs one role called"))
        f = of("watcher"); f["watch"] = "yes"; cases.append((f, "true or false"))
        f = of("council"); f["watch"] = True; cases.append((f, "changes no files"))
        for f, words in cases:
            problems = fm.validate(f)
            self.assertTrue(any(words in p for p in problems), (words, problems))
            self.assertTrue(all("Fix:" in p for p in problems), problems)

    def test_reading_formations_make_no_branch(self):
        for name in ("fan-out", "council", "board"):
            self.start(name)
            self.assertIsNone(fm.load_run(self.project)["branch"], name)
            fm.stop_run(self.project, "stopped")
        self.assertEqual(git(self.project, "branch", "--list", "formation/*").stdout, "")


class TestFanOut(RunCase):
    def share(self):
        self.start("fan-out")
        fm.assign_parts(self.project, [{"agent": "file-reader-1", "task": "retries", "files": ["src/"]},
                                       {"agent": "file-reader-2", "task": "retries", "files": ["web/c.js"]}])

    def test_a_claim_needs_a_real_quote_from_a_file_that_agent_opened(self):
        self.share()
        self.read("file-reader-1", "src/a.py")
        self.read("file-reader-2", "web/c.js")

        def claim(file, quote="for attempt in range(3):", status="done"):
            return {"status": status, "text": "t", "file": file, **({"quote": quote} if quote else {})}
        got, note = self.note("file-reader-1", claim("src/a.py:2"), claim("src/a.py", "retry():\n  for attempt in"),
                              claim("src/a.py", "range(9) attempts"), claim("web/c.js", "const tries = 5;"),
                              claim("src/a.py", None), {"status": "done", "text": "memory"},
                              claim("src/a.py", None, "failed"))
        self.assertEqual(got, ["supported", "supported", "contradicted", "unsupported", "unsupported", "unsupported",
                               "supported"])
        self.assertIn("those words are not in src/a.py", note)
        self.assertIn("no record of opening that file", note)
        self.assertIn("Its files nobody has opened yet: src/b.py", note)

    def test_bad_files_and_quotes_are_refused(self):
        self.share()
        for bad in ({"file": "/etc/passwd"}, {"file": "../x.py"}, {"file": "src/"}, {"file": 3},
                    {"file": "src/a.py", "quote": "):"}, {"file": "src/a.py", "quote": "x" * 501}):
            self.refused("claim 1" if "quote" in bad or bad["file"] in ("src/", 3) else "Fix", fm.write_handoff,
                         "file-reader-1", [{"status": "done", "text": "t", **bad}])

    def test_every_file_is_opened_or_left_out_with_a_reason(self):
        self.start("fan-out")
        self.refused("no reader was given")
        fm.stop_run(self.project, "stopped")
        self.share()
        self.read("file-reader-1", "src/a.py")
        self.read("main", "src/b.py")
        fm.log_event(self.project, "tool", {"tool_name": "Read", "file_path": "web/c.js", "failed": True}, "file-reader-2")
        self.refused("nobody opened web/c.js")
        self.assertIn("not opened: web/c.js", run_cli(self.project, "coverage").stdout)
        self.assertEqual(run_cli(self.project, "coverage", "skip", "web/").returncode, 1)
        self.assertEqual(run_cli(self.project, "coverage", "skip", "web/", "--note", "generated").returncode, 0)
        self.refused("nobody has combined")
        self.note("combiner")
        self.assertEqual(self.finish()["skipped"], {"web/": "generated"})

    def test_shares_do_not_overlap(self):
        self.start("fan-out")
        self.refused("would both read", fm.assign_parts, [{"agent": "file-reader-1", "task": "t", "files": ["src/"]},
                                                          {"agent": "file-reader-2", "task": "t", "files": ["src/a.py"]}])
        self.refused("takes no part", fm.assign_parts, [{"agent": "combiner", "task": "t", "files": ["src/"]}])


class TestCouncil(RunCase):
    GOOD = {"choice": "sqlite", "why": ["one file"], "rejected": [{"option": "Postgres", "why": "needs a server"}],
            "unsure": ["load"], "revisit_when": "two servers write"}

    def argue(self, rounds=2):
        self.start("council")
        fm.set_options(self.project, [{"agent": "advocate-a", "option": "SQLite"}, {"agent": "advocate-b", "option": "Postgres"}])
        for n in range(1, rounds + 1):
            fm.set_round(self.project, n)
            for a in ("advocate-a", "advocate-b"):
                self.note(a)

    def test_decides_only_after_everyone_was_heard(self):
        self.argue(rounds=1)
        self.refused("has not decided")
        self.refused("advocate-a has argued in 1 of 2", fm.decide, self.GOOD)
        fm.set_round(self.project, 2)
        self.note("advocate-a"); self.note("advocate-b")
        self.refused("decider has not reported", fm.decide, self.GOOD)
        self.note("decider")
        text = fm.decide(self.project, self.GOOD).read_text(encoding="utf-8")
        self.assertIn("# Decision: SQLite", text)
        self.assertIn("- **Postgres**: needs a server", text)
        self.assertEqual(self.finish()["verdict"]["choice"], "SQLite")

    def test_every_lost_option_needs_a_reason(self):
        self.argue(); self.note("decider")
        self.refused("doesn't say why Postgres lost", fm.decide, dict(self.GOOD, rejected=[]))
        self.refused("doesn't say why SQLite", fm.decide, dict(self.GOOD, choice="none"))
        self.refused("not one of the options", fm.decide, dict(self.GOOD, choice="Mongo"))
        self.refused("must be text", fm.decide, dict(self.GOOD, why=[""]))

    def test_options(self):
        self.start("council")
        self.refused("at least two", fm.set_options, [{"agent": "advocate-a", "option": "x"}])
        self.refused("there twice", fm.set_options, [{"agent": "advocate-a", "option": "x"}, {"agent": "advocate-b", "option": "X"}])
        self.refused("can't argue it", fm.set_options, [{"agent": "advocate-a", "option": "x"}, {"agent": "decider", "option": "y"}])
        fm.set_options(self.project, [{"agent": "advocate-a", "option": "x"}, {"agent": "advocate-b", "option": "y"}])
        states = {a["id"]: a["state"] for a in fm.load_run(self.project)["agents"]}
        self.assertEqual((states["advocate-a"], states["advocate-c"]), ("waiting", "stopped"))


class TestChainOfCommand(RunCase):
    def orders(self):
        self.start("chain-of-command")
        fm.assign_parts(self.project, [{"agent": "team-lead-1", "task": "back", "files": ["src/"]},
                                       {"agent": "team-lead-2", "task": "front", "files": ["web/"]}])
        fm.assign_parts(self.project, [{"agent": "worker-1", "lead": "team-lead-1", "task": "a", "files": ["src/a.py"]},
                                       {"agent": "worker-2", "lead": "team-lead-1", "task": "b", "files": ["src/b.py"]}])

    def test_orders_stay_inside_the_leads_area(self):
        self.orders()
        parts = fm.load_run(self.project)["parts"]
        self.assertEqual(sorted(parts), ["team-lead-1", "team-lead-2", "worker-1", "worker-2"])
        self.assertEqual(parts["worker-1"]["lead"], "team-lead-1")

        def order(**kw):
            return [{"agent": "worker-1", "lead": "team-lead-1", "task": "a", "files": ["src/a.py"], **kw}]
        self.refused("outside team-lead-1's area", fm.assign_parts, order(files=["web/c.js"]))
        self.refused("needs the lead", fm.assign_parts, order(lead="team-lead-3"))
        self.refused("needs the lead", fm.assign_parts, order(lead=None))
        self.refused("would both change", fm.assign_parts, order() + order(agent="worker-2"))
        run = fm.load_run(self.project)
        self.assertIsNone(fm.edit_allowed(run, "worker-1", "src/a.py"))
        self.assertIn("outside your part", fm.edit_allowed(run, "worker-1", "src/b.py"))
        self.assertIn("no part yet", fm.edit_allowed(run, "worker-3", "src/a.py"))

    def test_teams_name_their_agents(self):
        fm.start_run(self.project, "chain-of-command", "t", "person", "", None, "worker-2=Rex", None)
        leads = [{"agent": "team-lead-1", "team": "Database", "task": "d", "files": ["src/"]},
                 {"agent": "team-lead-2", "team": "Frontend", "task": "f", "files": ["web/"]}]
        fm.assign_parts(self.project, leads)
        fm.assign_parts(self.project, [
            {"agent": "worker-1", "lead": "team-lead-1", "task": "a", "files": ["src/a.py"]},
            {"agent": "worker-2", "lead": "team-lead-1", "task": "b", "files": ["src/b.py"]},
            {"agent": "worker-3", "lead": "team-lead-2", "task": "c", "files": ["web/c.js"]}])

        def names():
            return {a["id"]: a["label"] for a in fm.load_run(self.project)["agents"]}
        got = names()
        self.assertEqual([got[a] for a in ("team-lead-1", "team-lead-2", "team-lead-3", "worker-1", "worker-2", "worker-3")],
                         ["Database lead (team-lead-1)", "Frontend lead (team-lead-2)", "team-lead-3",
                          "Database 1 (worker-1)", "Rex (worker-2)", "Frontend 1 (worker-3)"])
        self.assertEqual(fm.find_agent(fm.load_run(self.project), "Database 1")["id"], "worker-1")
        rid = fm.active_id(self.project)
        fm.assign_parts(self.project, [{"agent": w, "lead": "team-lead-1", "task": "a", "files": [f]}
                                       for w, f in (("worker-1", "src/a.py"), ("worker-3", "src/b.py"))])
        self.assertEqual([w["id"] for w in fm.make_worktrees(self.project, rid, 2)], ["worker-1", "worker-3"])
        got = names()
        self.refused("both be called", fm.assign_parts, [leads[0], {**leads[1], "team": "database"}])
        for bad in ("", "a:b", "x" * 25, 3):
            self.refused("short name", fm.assign_parts, [{**leads[0], "team": bad}])
        self.assertEqual(names(), got)
        fm.assign_parts(self.project, [{**leads[0], "team": "Backend"}])
        self.assertEqual((names()["team-lead-1"], names()["worker-1"], names()["worker-2"]),
                         ("Backend lead (team-lead-1)", "worker-1", "Rex (worker-2)"))

    def test_the_lead_reviews_the_last_work(self):
        self.start("chain-of-command")
        self.refused("no worker was given orders")
        fm.stop_run(self.project, "stopped")
        self.orders()
        self.done("team-lead-1")  # its orders, not a review
        self.refused("have not reported")
        self.done("worker-1"); self.done("worker-2")
        self.refused("team-lead-1 has not reviewed")
        bad = self.bash("team-lead-1", "python3 -c 'assert 0'", 1)
        self.note("team-lead-1", {"status": "failed", "text": "wrong", "fact": bad})
        self.refused("still open")
        self.done("worker-1")
        self.done("team-lead-1", self.bash("team-lead-1", "python3 -c 'assert 0'"))
        self.finish()  # team-lead-2 has no workers, so it has nothing to review


class TestAfterTheFirstLiveRuns(RunCase):
    def test_earlier_notes_are_kept(self):
        self.start("council")
        d = fm.run_dir(self.project, fm.active_id(self.project))
        for text in ("first case", "answer", "last"):
            self.note("advocate-a", {"status": "next", "text": text})
        got = [(d / f"handoff-advocate-a{n}.md").read_text(encoding="utf-8") for n in (".1", ".2", "")]
        for text, note in zip(("first case", "answer", "last"), got):
            self.assertIn(f"[next] {text}", note)

    def test_a_block_is_proof_of_the_block_only(self):
        self.start("watcher")
        i = fm.log_event(self.project, "denied", {"tool_name": "Read", "file_path": ".env", "guard": "x", "reason": "x"},
                         "worker")["i"]
        ran = self.bash("worker", "true")
        got, text = self.note("worker", {"status": "done", "text": "blocked", "fact": i, "expect": "blocked"},
                              {"status": "done", "text": "tests pass", "fact": i},
                              {"status": "done", "text": "blocked", "fact": ran, "expect": "blocked"},
                              {"status": "done", "text": "blocked", "fact": None, "expect": "blocked"})
        self.assertEqual(got, ["supported"] + ["unsupported"] * 3)
        self.assertIn("this proves nothing else", text)
        got, _ = self.note("watcher", {"status": "done", "text": "blocked", "fact": i, "expect": "blocked"})
        self.assertEqual(got, ["unsupported"])  # another agent's block
        self.refused("must be \"done\"", fm.write_handoff, "worker",
                     [{"status": "failed", "text": "x", "fact": i, "expect": "blocked"}])

    def test_the_record_counts_only_the_work(self):
        self.start("solo")
        self.bash("main", 'python3 "/p/scripts/fm.py" round 1')
        self.bash("main", "python3 /p/scripts/fm.py coverage", 1)
        self.bash("worker", "python3 -m unittest")
        self.read("worker", "src/a.py")
        for p in ("src/b.py", "/private/tmp/claims.json"):
            fm.log_event(self.project, "tool", {"tool_name": "Write", "file_path": p}, "worker")
        rec = self.finish()
        self.assertEqual((rec["checks"], rec["files_touched"]), ({"passed": 1, "failed": 0}, ["src/b.py"]))


class TestAfterTheSecondLiveRuns(RunCase):
    def copies(self, name="chain-of-command", n=2):
        git(self.project, "config", "user.name", "t")
        git(self.project, "config", "user.email", "t@example.invalid")
        self.start(name)
        rid = fm.active_id(self.project)
        return {w["id"]: w for w in fm.make_worktrees(self.project, rid, n)}

    def test_the_plugin_saves_each_agents_own_files(self):
        w = self.copies("hub")
        fm.assign_parts(self.project, [{"agent": "helper-1", "task": "t", "files": ["src/"]},
                                       {"agent": "helper-2", "task": "t", "files": ["web/"]}])
        root = Path(w["helper-1"]["path"])
        (root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
        (root / "src/b.py").unlink()
        (root / "src/new file.py").write_text("y = 1\n", encoding="utf-8")
        (root / "src/__pycache__").mkdir()
        (root / "src/__pycache__/a.pyc").write_text("z", encoding="utf-8")
        (root / "web/c.js").write_text("changed\n", encoding="utf-8")
        hook = self.project / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        got = fm.save_copy(self.project, "helper-1", "the 'part'")
        self.assertEqual((got["files"], got["left_out"]), (["src/a.py", "src/b.py", "src/new file.py"], ["web/c.js"]))
        names = git(root, "show", "--name-only", "--format=%s", "HEAD").stdout.split("\n")
        self.assertEqual(names[0], "helper-1: the 'part'")
        self.assertNotIn("web/c.js", names)
        self.assertIsNone(fm.save_copy(self.project, "helper-1")["commit"])
        r = run_cli(self.project, "copy", "save", "helper-1", "helper-2")
        self.assertIn("helper-2: nothing new to save", r.stdout)
        self.assertIn("web/c.js", r.stderr)
        git(root, "switch", "-q", "-c", "other")
        self.refused("not on its own branch", fm.save_copy, "helper-1")
        self.refused("has no copy", fm.save_copy, "helper-3")

    def test_update_brings_the_merged_work_in(self):
        w = self.copies("contest", 2)
        a, b = sorted(w)
        (Path(w[a]["path"]) / "src/a.py").write_text("x = 1\n", encoding="utf-8")
        self.assertIsNotNone(fm.save_copy(self.project, a)["commit"])
        self.assertEqual(git(self.project, "merge", "-q", "--no-ff", w[a]["branch"], "-m", "m").returncode, 0)
        self.assertEqual(run_cli(self.project, "copy", "update", b).returncode, 0)
        self.assertEqual((Path(w[b]["path"]) / "src/a.py").read_text(encoding="utf-8"), "x = 1\n")

    def test_queue_done_saves_the_task(self):
        w = self.copies("swarm", 1)["worker-1"]
        fm.queue_add(self.project, [{"task": "fix a", "files": ["src/a.py"]}, {"task": "fix b", "files": ["src/b.py"]}])
        root = Path(w["path"])
        fm.queue_next(self.project, "worker-1")
        (root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
        self.assertEqual(run_cli(self.project, "queue", "done", "worker-1", "q1").returncode, 0)
        self.assertEqual(git(root, "log", "-1", "--format=%s").stdout.strip(), "worker-1: q1 fix a")
        fm.queue_next(self.project, "worker-1")
        (root / "src/b.py").write_text("half\n", encoding="utf-8")
        self.assertEqual(run_cli(self.project, "queue", "done", "worker-1", "q2", "--failed").returncode, 0)
        self.assertEqual(fm.save_copy(self.project, "worker-1")["left_out"], ["src/b.py"])

    def test_a_clue_can_name_its_step(self):
        self.start("board")
        one = "investigator-1"
        first = self.bash(one, "python3 -c \"\nfrom app import f\nassert f(3) == 3\n\"", 1)
        self.bash(one, "python3 other.py")
        other = self.bash("investigator-2", "ls")
        p = fm.board_post(self.project, one, "clue", "f(3) gives 2", fact=first)
        self.assertEqual(p["fact"], first)
        self.assertIn("assert f(3) == 3", p["proof"])
        self.refused("not a step of yours", fm.board_post, one, "clue", "x", None, other)
        self.refused("not a step of yours", fm.board_post, one, "clue", "x", None, 9999)
        out = run_cli(self.project, "board", "read", one).stdout
        self.assertIn(f"#{first} `python3 -c", out)
        self.assertNotIn(f"#{other} ", out)

    def test_markup_in_a_code_file_is_a_screen_change(self):
        for file, text, want in (("src/a.py", "PAGE = '<h1>Sign in</h1>'\n", True), ("src/new.py", "X = '<form>'\n", True),
                                 ("src/a.py", "if a < b > c: pass\n", False), ("tests/test_x.py", "X = '<form>'\n", False)):
            self.start("factory-line")
            path = self.project / file
            old = path.read_text(encoding="utf-8") if path.exists() else None
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8")
            self.assertEqual(fm.risk_report(self.project)["screens"], want, file)
            path.write_text(old, encoding="utf-8") if old is not None else path.unlink()
            fm.stop_run(self.project, "stopped")

    def test_notes_say_why_there_is_no_branch(self):
        self.start("board")
        self.assertIn("none (this run makes no branch)", self.note("investigator-1")[1])


class TestCheckUp(RunCase):
    def test_one_caretaker_needs_proof_but_no_second_agent(self):
        self.start("check-up")
        self.assertIsNone(fm.load_run(self.project)["branch"])
        self.refused("needs proof", fm.board_post, "caretaker", "clue", "the tests fail")
        self.bash("caretaker", "npm test", 1)
        fm.board_post(self.project, "caretaker", "clue", "the tests fail")
        text = fm.board_answer(self.project, ["b1"], "Fix the tests.").read_text(encoding="utf-8")
        self.assertIn("seen by caretaker; `npm test`", text)
        fm.stop_run(self.project, "done")


class TestBoard(RunCase):
    def test_clues_need_proof_and_a_second_pair_of_eyes(self):
        self.start("board")
        one, two = "investigator-1", "investigator-2"
        self.refused("needs proof", fm.board_post, one, "clue", "slow query")
        fm.board_post(self.project, one, "idea", "maybe the cache")
        i = self.bash(one, "python3 bench.py", 1)
        p = fm.board_post(self.project, one, "clue", "bench fails on empty input")
        self.assertEqual((p["id"], p["fact"]), ("b2", i))
        self.refused("needs proof", fm.board_post, one, "clue", "the same step again")
        self.bash(one, "ls")
        self.refused("your own clue", fm.board_post, one, "clue", "yes", "b2")
        self.read(two, "src/a.py")
        self.refused("not a clue on the board", fm.board_post, two, "clue", "yes", "b1")
        self.refused("no answer yet")
        self.refused("seen by investigator-1 only", fm.board_answer, ["b2"], "empty input")
        self.refused("not a clue", fm.board_answer, ["b1"], "empty input")
        fm.board_post(self.project, two, "clue", "retry never checks for it", "b2")
        text = fm.board_answer(self.project, ["b2"], "Empty input breaks it.").read_text(encoding="utf-8")
        self.assertIn("seen by investigator-1, investigator-2", text)
        board = (fm.run_dir(self.project, fm.active_id(self.project)) / "board.md").read_text(encoding="utf-8")
        self.assertIn("confirmed by investigator-2", board)
        self.assertIn("`python3 bench.py` -> exit 1", board)
        self.assertEqual(self.finish()["answer"]["clues"], ["b2"])

    def test_secrets_stay_off_the_board(self):
        self.start("board")
        self.bash("investigator-1", "curl --token hunter2hunter2 localhost")
        p = fm.board_post(self.project, "investigator-1", "clue", "password=hunter2hunter2 works")
        self.assertNotIn("hunter2", json.dumps(p))


class TestRedVsBlue(RunCase):
    def test_ends_only_when_a_full_round_of_attacks_fails(self):
        self.start("red-vs-blue")
        hole = "python3 -c 'assert safe()'"
        self.note("red-1", {"status": "failed", "text": "hole", "fact": self.bash("red-1", hole, 1)})
        self.done("red-2", self.bash("red-2", "python3 try2.py"))
        self.refused("still open")
        self.done("blue", self.bash("blue", "pytest"))
        self.done("red-1", self.bash("red-1", hole))
        self.refused("red-2 has not attacked the final code")
        self.done("red-2")
        self.refused("no attack the plugin saw it run")
        self.done("red-2", self.bash("red-2", "python3 try3.py"))
        self.assertEqual(self.finish()["findings"][0]["state"], "closed")

    def test_an_attack_that_only_prints_opens_nothing(self):
        self.start("red-vs-blue")
        i = self.bash("red-1", "python3 print_holes.py")
        got, text = self.note("red-1", {"status": "failed", "text": "hole", "fact": i, "expect": "pass"})
        self.assertEqual((got, fm.load_run(self.project)["findings"]), (["unsupported"], []))
        self.assertIn("one that fails", text)

    def test_one_command_for_two_holes_names_both(self):
        self.start("red-vs-blue")
        i = self.bash("red-1", "python3 both.py", 1)
        both = [{"status": "failed", "text": t, "fact": i} for t in ("no limit", "hangs")]
        self.note("red-1", *both)
        self.note("red-2", {"status": "failed", "text": "x", "fact": self.bash("red-2", "python3 both.py", 1)})
        self.note("red-1", *both)
        found = fm.load_run(self.project)["findings"]
        self.assertEqual([f["text"] for f in found], ["no limit Also: hangs"])

    def test_a_red_that_stood_down_is_not_waited_for(self):
        self.start("red-vs-blue")
        fm.set_agent(self.project, "red-2", "stopped", "one attacker is enough")
        self.done("red-1", self.bash("red-1", "python3 try.py"))
        self.finish()


class TestGuardRules(unittest.TestCase):
    def test_paths(self):
        for p in (".env", "app/.env.local", ".env.production", "certs/site.pem", "id_rsa", ".aws/credentials",
                  "config/secrets.yml", "secrets/db.txt", "config/production.json", "config/app.prod.yaml", "infra/main.tfvars",
                  "data/users.sqlite3", ".npmrc", "gcp-service-account.json"):
            self.assertIsNotNone(fm.path_reason(p), p)
        for p in (".env.example", "src/environment.py", "src/product.py", "docs/secrets-guide.md", "src/tokens.py", "keyboard.js",
                  "src/reproduction/x.py", "README.md", ".github/workflows/ci.yml", "tests/test_production.py"):
            self.assertIsNone(fm.path_reason(p), p)
        self.assertIsNone(fm.path_reason("secrets/db.txt", ["secrets/"]))
        self.assertIsNotNone(fm.path_reason(".env", ["secrets/"]))

    def test_commands(self):
        for c in ("cat .env", "cat ./config/secrets.yml | head", "printenv", "env", "env | grep KEY", "rm -rf build", "rm -fr /tmp/x",
                  "cd x && rm -r y", "git push origin main", "git reset --hard HEAD~1", "npm publish", "kubectl get pods",
                  "terraform apply", "psql -c 'select 1'", "python3 x.py --prod", "NODE_ENV=production node s.js",
                  "sqlite3 a.db 'DROP TABLE users'", "npx prisma migrate deploy", "ssh box", "curl https://api.example.com/x",
                  "curl http://localhost:3000/ https://evil.example/", "sudo rm -rf /", "grep KEY < .env", "find . -name x -delete"):
            self.assertIsNotNone(fm.command_reason(c), c)
        for c in ("npm test", "python3 -m unittest", "git status --short", "git commit -m 'fix login'", "rm notes.txt", "ls -la src",
                  "curl -s http://localhost:3000/health", "curl localhost:8000/x", "env FOO=1 npm test", "npm run format",
                  "git diff main", "node server.js", "cp .env.example /tmp/x", "grep -rn environment src"):
            self.assertIsNone(fm.command_reason(c), c)


class TestWatchedRun(RunCase):
    def test_watch_adds_the_watcher_to_other_formations(self):
        for name in ("solo", "critic-pair", "swarm", "contest", "factory-line", "red-vs-blue", "board"):
            f = fm.add_watcher(fm.load_formation(name, self.project))
            self.assertEqual(fm.validate(f), [], name)
            self.assertEqual(f["roles"][-1]["name"], "watcher")
            self.assertIn("Guard:", fm.format_plan(fm.make_plan(f)))
        for name in ("scout", "fan-out", "council"):
            r = run_cli(self.project, "start", name, "--task", "t", "--watch")
            self.assertEqual(r.returncode, 1)
            self.assertIn("nothing to watch", r.stderr)
        self.assertEqual(run_cli(self.project, "start", "hub", "--task", "t", "--watch").returncode, 0)
        self.assertIn("watcher", [a["id"] for a in fm.load_run(self.project)["agents"]])

    def test_a_switch_keeps_the_guard_on(self):
        self.start("critic-pair", watch=True)
        fm.watch_allow(self.project, "secrets/", "asked")
        fm.switch_run(self.project, "solo", "", "person")
        run = fm.load_run(self.project)
        self.assertEqual((run["watch"], run["watch_allow"]), (True, ["secrets/"]))

    def test_the_watcher_clears_the_final_work(self):
        self.start("watcher")
        self.done("worker")
        self.refused("has not looked at the final work")
        fm.set_agent(self.project, "watcher", "done", "STOP: a key in the log")
        self.refused("STOP: a key in the log")
        fm.set_agent(self.project, "watcher", "done", "CLEAR: nothing left")
        self.done("worker")  # changed again after the watcher looked
        self.refused("has not looked at the final work")
        fm.set_agent(self.project, "watcher", "done", "CLEAR: nothing left")
        self.assertTrue(self.finish()["watch"])

    def test_report(self):
        self.start("watcher")
        (self.project / "src" / "a.py").write_text('API_KEY = "sk-live-abcdef0123456789abcdef"\n', encoding="utf-8")
        (self.project / "secrets").mkdir()
        (self.project / "secrets" / "db.txt").write_text("x\n", encoding="utf-8")
        out = run_cli(self.project, "watch").stdout
        self.assertIn("looks like it holds a secret: src/a.py", out)
        self.assertIn("changed an off-limits file: secrets/db.txt", out)
        self.assertNotIn("sk-live", out)


class TestHooks(HookCase):
    def sub(self, name, agent, kind, **kw):
        self.start(name, **kw)
        fm.set_agent(self.project, agent, "waiting")
        self.me = {"agent_id": "a1", "agent_type": f"formations:{kind}"}
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "t1",
                   "tool_input": {"subagent_type": f"formations:{kind}", "description": agent, "prompt": "p"}})
        self.hook({"hook_event_name": "SubagentStart", **self.me})

    def call(self, tool, ti, me=None):
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_use_id": "t2", "tool_input": ti,
                          **(self.me if me is None else me)})

    def test_an_investigator_may_use_the_board_and_nothing_else_of_fm(self):
        self.sub("board", "investigator-1", "critic")
        base = f"python3 /x/scripts/fm.py --project {self.project} board"
        for ok in ("read investigator-1", "post investigator-1 clue 'empty input fails, exit 1'",
                   "post investigator-1 clue 'seen too' --confirms b3",
                   "post investigator-1 clue 'range(1, n) & attempts=3; $x `y` \"z\"' --fact 12 --confirms b3"):
            self.assertFalse(self.denied(self.call("Bash", {"command": f"{base} {ok}"})), ok)
        for bad in ("read investigator-2", "post investigator-2 clue 'x'", "answer --clues b1 --text-file x",
                    "post investigator-1 clue 'x' --confirms b3 && ls", "post investigator-1 fact 'x'",
                    "post investigator-1 clue 'x' --text-file y",
                    "post investigator-1 clue \"'$(id)'\"", "post investigator-1 clue 'it's; id'", "post investigator-1 clue 'x\ny'",
                    "post investigator-1 clue $'x'", "post investigator-1 clue 'x' --fact 1 --fact", "read investigator-1; id"):
            self.assertTrue(self.denied(self.call("Bash", {"command": f"{base} {bad}"})), bad)
        self.assertTrue(self.denied(self.pre("Edit", self.project / "app.py", **self.me)))

    def test_the_guard_blocks_agents_and_asks_the_person_for_main(self):
        self.sub("watcher", "worker", "worker")
        held = [("Read", {"file_path": str(self.project / ".env")}), ("Bash", {"command": "cat .env"}),
                ("Write", {"file_path": str(self.project / "config/production.json"), "content": "x"}),
                ("Glob", {"pattern": "**/*.pem"}), ("Bash", {"command": "git push"})]
        for tool, ti in held:
            self.assertTrue(self.denied(self.call(tool, ti)), (tool, ti))
            out = json.loads(self.call(tool, ti, {}).stdout)["hookSpecificOutput"]
            self.assertEqual(out["permissionDecision"], "ask", (tool, ti))
        for tool, ti in (("Read", {"file_path": str(self.project / "app.py")}), ("Bash", {"command": f"ls {self.project}"})):
            self.assertEqual(self.call(tool, ti).stdout, "")
        kinds = [e["kind"] for e in fm.read_events(self.project) if e["data"].get("guard")]
        self.assertEqual((kinds.count("denied"), kinds.count("asked")), (5, 5))
        self.assertIn("blocked", run_cli(self.project, "watch").stdout)
        fm.watch_allow(self.project, ".env", "the person asked")
        self.assertFalse(self.denied(self.call(*held[0])))

    def test_mains_own_bookkeeping_is_not_asked_about(self):
        self.sub("watcher", "worker", "worker")
        self.assertEqual(self.call("Bash", {"command": "python3 /x/scripts/fm.py watch allow .env --note 'ok'"}, {}).stdout, "")
        out = self.call("Bash", {"command": "python3 /x/scripts/fm.py watch; git push"}, {}).stdout
        self.assertIn('"ask"', out)

    def test_no_guard_without_watch(self):
        self.sub("solo", "worker", "worker")
        self.assertEqual(self.call("Bash", {"command": "cat .env"}).stdout, "")

    def test_a_project_kept_in_a_folder_called_production(self):
        self.project = self.project / "production"
        self.project.mkdir()
        self.sub("watcher", "worker", "worker")
        self.assertEqual(self.call("Read", {"file_path": str(self.project / "app.json")}).stdout, "")
        self.assertEqual(self.call("Bash", {"command": f"cat {self.project}/app.json"}).stdout, "")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestPictures(RunCase):
    def view(self):
        d = fm.run_dir(self.project, fm.active_id(self.project))
        return json.loads((d / "run.json").read_text(encoding="utf-8")), (d / "events.jsonl").read_text(encoding="utf-8")

    def panel(self, width=460):
        live, text = self.view()
        v = view_of("solo", events_text=text, live_patch=live)
        out = stage_of(v, width)
        ids = {b["id"] for b in out["boxes"]}
        self.assertTrue({a["id"] for a in v["agents"]} <= ids)
        for b in out["boxes"]:
            self.assertTrue(b["x"] >= 0 and b["x"] + b["w"] <= width and b["y"] >= 0 and b["y"] + b["h"] <= out["height"], b)
        return v, out["source"]

    def test_stations_and_characters(self):
        want = {"fan-out": (["1 Read", "2 Combine"], {"reader", "combiner"}),
                "council": (["1 Argue", "2 Decide"], {"advocate", "decider"}),
                "chain-of-command": (["1 Lead", "2 Build", "review"], {"team-lead", "worker"}),
                "board": (["1 Investigate"], {"investigator"}),
                "red-vs-blue": (["1 Attack", "2 Defend", "next round"], {"red", "blue"})}
        for name, (words, looks) in want.items():
            self.start(name)
            v, svg = self.panel()
            self.assertEqual((v["layout"], {a["character"] for a in v["agents"]}), ("line", looks), name)
            for w in words:
                self.assertIn(w, svg, name)
            fm.stop_run(self.project, "stopped")

    def test_the_watcher_stands_beside_any_formation(self):
        for name, layout in (("solo", "solo"), ("critic-pair", "pair"), ("contest", "contest"), ("hub", "hub"),
                             ("swarm", "swarm"), ("factory-line", "line")):
            self.start(name, watch=True)
            live, text = self.view()
            v = view_of("solo", events_text=text, live_patch=live)
            self.assertEqual(v["layout"], layout, name)
            self.assertIn("Guard", stage_of(v, 500)["source"])
            self.assertIn("Watcher: on guard", [c["text"] for c in v["chips"]])
            plan = run_js("return scenePlan(live);", live=live, events=[])
            self.assertEqual((plan["layout"], plan["watch"]), (layout if name != "hub" else "row", ["watcher"]), name)
            fm.stop_run(self.project, "stopped")

    def test_the_story_and_chips_say_what_happened(self):
        self.start("board")
        self.bash("investigator-1", "x")
        fm.board_post(self.project, "investigator-1", "clue", "it breaks")
        self.bash("investigator-2", "y")
        fm.board_post(self.project, "investigator-2", "clue", "same here", "b1")
        live, text = self.view()
        v = view_of("solo", events_text=text, live_patch=live)
        self.assertIn("2 clues, 1 confirmed", [c["text"] for c in v["chips"]])
        self.assertIn("Your files untouched", [c["text"] for c in v["chips"]])
        events = [json.loads(x) for x in text.splitlines()]
        story = run_js("return buildStory(events, live).map(function (s) { return s.text; });", live=live, events=events)
        self.assertIn("Investigator 1 posted a clue: it breaks", story)
        self.assertIn("Investigator 2 confirmed b1: same here", story)


if __name__ == "__main__":
    unittest.main()
