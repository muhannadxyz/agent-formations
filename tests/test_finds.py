"""Fan-out merged: every find keeps a number and an outcome, and an outcome needs a recorded test or a real quote."""
import json
import shutil
import sys
import unittest

from helpers import deep, run_cli
from test_hook import HookCase
from test_more_formations import RunCase
from test_panel import stage_of, view_of

import fm

A, B = "searcher-1", "searcher-2"


def find(text, file="src/a.py:2", **kw):
    return {"file": file, "text": text, **kw}


class Sweep(RunCase):
    def begin(self, files=("src/",)):
        self.start("fan-out-merged")
        fm.assign_parts(self.project, [{"agent": a, "task": "t", "files": list(files)} for a in (A, B)])

    def found(self):
        self.begin()
        fm.finds_add(self.project, A, [find("one"), find("two", input="x = 1")])
        fm.finds_add(self.project, B, [find("one again"), find("only b", "src/b.py")])

    def ran(self, printed, command="t1", code=0, agent="checker"):
        fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": command, "exit_code": code, "output": printed}, agent)

    def settle(self, *items):
        return fm.finds_settle(self.project, "checker", list(items))

    def one(self, ids, outcome, **kw):
        new, problems = self.settle({"ids": ids, "outcome": outcome, **kw})
        self.assertEqual(len(new) + len(problems), 1)
        return problems[0] if problems else ""


class TestFile(Sweep):
    def test_the_file(self):
        f = fm.load_formation("fan-out-merged", self.project)
        self.assertEqual(fm.validate(f), [])
        models, _ = fm.pick_models(f, "opus", False, None, set())
        self.assertEqual(models, {"searcher": "opus", "checker": "opus"})
        g = deep(f); g["roles"].pop(); g["wiring"] = []
        self.assertTrue(any("needs a checker" in p for p in fm.validate(g)))
        g = deep(f); g["roles"][0]["kind"] = "builder"
        self.assertTrue(any("uses only critic" in p for p in fm.validate(g)))

    def test_no_branch_shared_files_and_the_guard(self):
        self.start("fan-out-merged", watch=True)
        self.assertIsNone(fm.load_run(self.project)["branch"])
        fm.assign_parts(self.project, [{"agent": a, "task": "t", "files": ["src/"]} for a in (A, B)])
        self.refused("takes no part", fm.assign_parts, [{"agent": "checker", "task": "t", "files": ["src/"]}])

    def test_an_empty_file_needs_no_opening(self):
        (self.project / "src" / "__init__.py").write_text("")
        (self.project / "src" / "full.py").write_text("x = 1\n")
        self.begin()
        for c in fm.coverage(self.project).values():
            self.assertIn("src/full.py", c["unopened"])
            self.assertNotIn("src/__init__.py", c["unopened"])


class TestFinds(Sweep):
    def test_a_bad_item_refuses_the_whole_list(self):
        self.begin()
        for bad in ("x", [find("ok"), "x"], [find("ok"), find(" ")], [find("ok"), {"text": "no file"}], [find("x", "/etc/passwd")]):
            self.refused("Fix", fm.finds_add, A, bad)
        self.assertNotIn(A, (fm.load_run(self.project).get("finds") or {}).get("by", {}))
        self.refused("doesn't search", fm.finds_add, "checker", [])
        fm.finds_add(self.project, A, [find("ok")])
        self.assertEqual(fm.finds_add(self.project, A, [find("ok"), find("new")])[0]["id"], "f2")  # sent twice, kept once

    def test_shown_needs_a_recorded_test_by_the_checker(self):
        self.found()
        self.assertIn("no recorded test", self.one(["f1"], "shown"))
        self.ran("f1 SHOWN", agent=A)
        self.ran("f1 SHOWN", code=1)
        self.assertIn("no recorded test", self.one(["f1"], "shown"))
        self.ran("a\nf1 SHOWN\nf2 NO\nf3: SHOWN")
        self.assertIn("printed NO", self.one(["f1", "f2"], "shown"))
        self.assertEqual(self.one(["f1", "f3"], "shown"), "")
        self.assertIn("already has an outcome", self.one(["f3"], "shown"))

    def test_not_confirmed_needs_two_tests_or_the_documentation(self):
        self.found()
        self.ran("f1 NO\nf2 NO\nf4 SHOWN")
        self.ran("f1 NO")
        self.assertIn("two different tests", self.one(["f1"], "not-confirmed", why="w"))  # the same command twice
        self.ran("f1 NO", "t2")
        self.assertIn("doesn't say why", self.one(["f1"], "not-confirmed"))
        self.assertEqual(self.one(["f1"], "not-confirmed", why="w"), "")
        self.assertIn("did show", self.one(["f4"], "not-confirmed", why="w"))
        doc = {"why": "on purpose", "quote": "TIMEOUT = 30", "quote_file": "src/b.py"}
        self.assertIn("never opened", self.one(["f4"], "not-confirmed", **doc))
        self.read("checker", "src/b.py")
        self.assertEqual(self.one(["f4"], "not-confirmed", **doc), "")

    def test_read_needs_a_quote(self):
        self.found()
        self.assertIn("needs a quote", self.one(["f4"], "read"))
        self.read("checker", "src/b.py")
        self.assertIn("isn't in", self.one(["f4"], "read", quote="TIMEOUT = 31"))
        self.assertEqual(self.one(["f4"], "read", quote="TIMEOUT = 30"), "")

    def test_odd_outcomes_leave_the_find_open(self):
        self.found()
        new, problems = self.settle("x", {"ids": []}, {"ids": ["f9"], "outcome": "shown"}, {"ids": ["f1"], "outcome": "maybe"},
                                    {"ids": [["f1"]], "outcome": "shown"}, {"ids": ["f1"], "outcome": ["shown"]})
        self.assertEqual((new, len(problems)), ([], 6))
        self.assertEqual(fm.load_run(self.project)["finds"]["open"], 4)
        self.refused("can't judge", fm.finds_settle, A, [])

    def test_one_line_that_shows_it_is_enough(self):
        self.assertEqual(fm.tested_in("f1 SHOWN\nf1 NO\nf2 NO\nf3 NOT\nxf4 SHOWN"), {"f1": "SHOWN", "f2": "NO"})

    def test_nothing_disappears(self):
        self.begin()
        self.refused("not every searcher opened every file: searcher-1 (2), searcher-2 (2)")
        for a in (A, B, "checker"):
            self.read(a, "src/a.py")
        self.read("checker", "src/b.py")  # the checker's reading doesn't count for a searcher
        self.read(A, "src/b.py")
        self.refused("searcher-2 (1)")
        self.read(B, "src/b.py")
        self.refused("searcher-1, searcher-2 has not reported")
        fm.finds_add(self.project, A, [find("one")])
        fm.finds_add(self.project, B, [])
        self.refused("1 find(s) have no outcome")
        self.assertEqual(run_cli(self.project, "finds", "leave").returncode, 1)
        self.assertEqual(run_cli(self.project, "finds", "leave", "--note", "no round left").returncode, 0)
        self.assertIn("## Not tested (1)", run_cli(self.project, "finds", "list").stdout)
        self.finish()

    def test_the_checker_reads_pages_and_only_open_finds(self):
        self.begin()
        fm.finds_add(self.project, A, [find(f"{k} " + "x" * 900, f"src/a.py:{100 - k}") for k in range(60)])
        out = run_cli(self.project, "finds", "read", "checker").stdout
        self.assertLess(len(out), 30_000)
        self.assertIn("Page 1 of 3. Next: page 2.", out)
        self.assertLess(out.index("f60 "), out.index("f59 "))  # file order, not searcher order
        pages = "".join(run_cli(self.project, "finds", "read", "checker", str(p)).stdout for p in (1, 2, 3))
        self.assertTrue(all(f"\nf{k} " in pages for k in range(1, 61)))
        self.assertNotIn(A, pages)
        self.assertEqual(run_cli(self.project, "finds", "read", "checker", "4").returncode, 1)
        self.assertEqual(run_cli(self.project, "finds", "read", A).returncode, 1)
        self.ran("f60 SHOWN")
        self.one(["f60"], "shown")
        self.assertNotIn("\nf60 ", run_cli(self.project, "finds", "read", "checker").stdout)

    def test_files_from_the_command_line(self):
        self.begin()
        p = self.project.parent / f"{self.project.name}.json"
        self.addCleanup(p.unlink)
        p.write_text(json.dumps([find("one")]), encoding="utf-8")
        self.assertEqual(run_cli(self.project, "finds", "add", A, str(p)).returncode, 0)
        p.write_text(json.dumps([{"ids": ["f1"], "outcome": "shown"}]), encoding="utf-8")
        r = run_cli(self.project, "finds", "settle", "checker", str(p))
        self.assertEqual(r.returncode, 1)
        self.assertIn("refused: f1", r.stdout)
        self.assertIn("problem, checker", run_cli(self.project, "finds").stdout)

    def test_tools_without_hooks_keep_every_test_result(self):
        fm.set_host("other")
        self.addCleanup(fm.os.environ.pop, "AGENT_FORMATIONS_HOST", None)
        self.found()
        script = "print('f1 SHOWN'); [print('other') for _ in range(50)]; print('f1 NO')"
        self.assertEqual(run_cli(self.project, "run", "checker", f'"{sys.executable}" -c "{script}"').returncode, 0)
        self.assertEqual(self.one(["f1"], "shown"), "")

    def test_other_formations_have_no_finds(self):
        self.start("fan-out")
        self.refused("keeps no list", fm.finds_add, "file-reader-1", [])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_the_picture(self):
        self.found()
        self.ran("f1 SHOWN")
        self.one(["f1"], "shown")
        d = fm.run_dir(self.project, fm.active_id(self.project))
        v = view_of("solo", events_text=(d / "events.jsonl").read_text(encoding="utf-8"),
                    live_patch=json.loads((d / "run.json").read_text(encoding="utf-8")))
        self.assertEqual({a["character"] for a in v["agents"]}, {"searcher", "checker"})
        self.assertIn("4 finds, 3 to test", [c["text"] for c in v["chips"]])
        svg = stage_of(v, 460)["source"]
        self.assertIn("1 Search", svg)
        self.assertIn("2 Test", svg)


class TestHook(HookCase):
    def go(self, agent, cc):
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "t" + cc,
                   "tool_input": {"subagent_type": "formations:critic", "description": agent, "prompt": "p"}})
        self.hook({"hook_event_name": "SubagentStart", "agent_id": cc, "agent_type": "formations:critic"})

    def stop(self, cc, text):
        self.hook({"hook_event_name": "SubagentStop", "agent_id": cc, "agent_type": "formations:critic",
                   "last_assistant_message": text})

    def test_lists_come_from_the_replies_and_tests_from_the_whole_output(self):
        fm.start_run(self.project, "fan-out-merged", "t", "person", "", None, None, None)
        self.go(A, "s1")
        self.stop("s1", "Waiting for a command.")
        self.assertIn("without a readable json list", fm.finds_status(fm.load_run(self.project)))
        self.stop("s1", 'Here:\n```json\n[{"file": "app.py:1", "text": "a ```json fence inside"}]\n```\n')
        self.assertEqual(fm.load_run(self.project)["finds"]["by"], {A: 1})
        self.assertNotIn("problem", fm.finds_status(fm.load_run(self.project)))
        self.go("checker", "c1")
        me = {"agent_id": "c1", "agent_type": "formations:critic"}
        base = f"python3 /x/scripts/fm.py --project {self.project} finds"
        for cmd, ok in ((f"{base} read checker", True), (f"{base} read checker 2", True), (f"{base} read checker; ls", False),
                        (f"{base} read {A}", False), (f"{base} leave", False), (f"{base} settle checker x", False)):
            self.assertEqual(self.denied(self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                                    "tool_input": {"command": cmd}, **me})), not ok, cmd)
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "python3 t.py"},
                   "tool_response": {"stdout": "f1 SHOWN\n" + "other\n" * 50, "stderr": ""}, **me})
        self.stop("c1", '```json\n[{"ids": ["f1"], "outcome": "shown"}]\n```')
        run = fm.load_run(self.project)
        self.assertEqual((run["finds"]["open"], run["finds"]["shown"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
