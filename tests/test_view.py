import json
import os
import sys
from unittest import mock
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from helpers import REPO, ProjectCase, run_cli

import fm

VIEW = REPO / "view" / "view.html"


class TestView(ProjectCase):
    def test_view_escapes(self):
        page = VIEW.read_text(encoding="utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                    "http", "//cdn", "fetch(", "XMLHttpRequest", "WebSocket"):
            self.assertNotIn(bad, page, bad)
        self.assertIn("textContent", page)
        self.assertIn('aria-live="polite"', page)
        self.assertIn("prefers-reduced-motion", page)
        for icon, word in (("○", "waiting"), ("●", "working"), ("✓", "done"), ("✗", "failed"), ("■", "stopped")):
            self.assertRegex(page, re.escape(word) + r'\s*:\s*"' + re.escape(icon) + '"')
        for src in ("runs/index.js", "/live.js", "/events.js"):
            self.assertIn(src, page)
        for word in ("Replay", "Pause", "Previous", "Next", "1×", "2×", "4×", "Jump to first problem",
                     "Link to this step", "#step="):
            self.assertIn(word, page)
        # every setTimeout/setInterval gets a function, never a string
        self.assertNotRegex(page, r"set(Timeout|Interval)\(\s*['\"]")

    def test_view_has_no_token_bar(self):
        page = VIEW.read_text(encoding="utf-8")
        self.assertNotIn("token", page.lower())
        self.assertNotIn("budgetfill", page)
        self.assertIn('"Round " + st.round + " of " + rounds', page)
        self.assertIn("round_cap", page)

    def test_events_js_escapes_script_close(self):
        rid = fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "echo '</script><img src=x>'",
                                            "output": "</SCRIPT>\n</script>"}, "builder")
        for name in ("events.js", "live.js"):
            text = (fm.run_dir(self.project, rid) / name).read_text(encoding="utf-8")
            self.assertNotIn("</script", text.lower())
        text = (fm.run_dir(self.project, rid) / "events.js").read_text(encoding="utf-8")
        events = json.loads(text[len("window.FORMATION_EVENTS = "):].rstrip().rstrip(";"))
        self.assertEqual(events[-1]["data"]["command"], "echo '</script><img src=x>'")
        idx = (self.project / ".formations" / "runs" / "index.js").read_text(encoding="utf-8")
        self.assertTrue(idx.startswith("window.FORMATION_RUNS = "))

    def test_view_command_copies_page(self):
        r = run_cli(self.project, "view", "--no-open")
        self.assertEqual(r.returncode, 0, r.stderr)
        page = self.project / ".formations" / "view.html"
        self.assertEqual(page.read_bytes(), VIEW.read_bytes())
        self.assertEqual(r.stdout.strip(), page.resolve().as_uri())
        self.assertTrue((self.project / ".formations" / "runs" / "index.js").exists())
        self.assertEqual((self.project / ".formations" / ".gitignore").read_text(encoding="utf-8"), "*\n")

    def test_run_carries_wiring_for_the_view(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        live = fm.load_run(self.project)
        self.assertEqual(live["wiring"][0], {"from": "builder", "to": "critic", "carries": "change"})


# ---- the story layout: pure parts of the page run in node -------------------------

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _pure_js():
    page = VIEW.read_text(encoding="utf-8")
    start, end = page.index("/* pure:start"), page.index("/* pure:end */")
    return page[start:end]


def run_js(body, **data):
    """Run the page's pure functions in node with `data` bound as variables; return what `body` returns."""
    js = _pure_js() + "\n" + "".join(f"var {k} = {json.dumps(v)};\n" for k, v in data.items()) + \
        "process.stdout.write(JSON.stringify((function () {" + body + "})()));"
    r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def critic_pair_run(project, unsupported=True, contradicted=False):
    """A realistic critic-pair run through the real fm functions."""
    fm.start_run(project, "critic-pair", "fix average()", "person", "", None, None, None)
    fm.log_event(project, "tool", {"tool_name": "Bash", "exit_code": 0,
                                   "command": 'F="/x/scripts/fm.py"; python3 "$F" agent builder waiting'}, "main")
    fm.set_agent(project, "builder", "working")
    fm.log_event(project, "tool", {"tool_name": "Read", "file_path": "calc.py"}, "builder")
    fm.log_event(project, "tool", {"tool_name": "Edit", "file_path": "calc.py", "text": "x"}, "builder")
    fm.log_event(project, "tool", {"tool_name": "Write", "file_path": "tests/test_average.py", "text": "y"}, "builder")
    t = fm.log_event(project, "tool", {"tool_name": "Bash", "command": "python3 -m unittest discover -s tests",
                                       "exit_code": 1 if contradicted else 0}, "builder")["i"]
    fm.set_agent(project, "builder", "done")
    claims = [{"status": "done", "text": "fixed", "fact": t}, {"status": "done", "text": "4 tests", "fact": t}]
    if unsupported:
        claims.append({"status": "done", "text": "nothing else changed", "fact": None})
    fm.write_handoff(project, "builder", claims)
    fm.set_agent(project, "critic", "working")
    fm.log_event(project, "tool", {"tool_name": "Bash", "command": "pytest -q", "exit_code": 0}, "critic")
    fm.set_agent(project, "critic", "done", "VERDICT: DONE - no proven problems")
    fm.stop_run(project, "done")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestStory(ProjectCase):
    def load(self):
        rid = json.loads((self.project / ".formations" / "runs" / "index.js").read_text(encoding="utf-8")
                         [len("window.FORMATION_RUNS = "):].rstrip().rstrip(";"))[-1]["id"]
        d = fm.run_dir(self.project, rid)
        live = json.loads((d / "live.js").read_text(encoding="utf-8")[len("window.FORMATION_LIVE = "):].rstrip().rstrip(";"))
        events = json.loads((d / "events.js").read_text(encoding="utf-8")[len("window.FORMATION_EVENTS = "):].rstrip().rstrip(";"))
        return live, events

    def test_story_reads_as_plain_sentences(self):
        critic_pair_run(self.project)
        live, events = self.load()
        story = run_js("return buildStory(events, live).map(function (s) { return [s.status, s.text]; });",
                       live=live, events=events)
        self.assertEqual(story, [
            ["ok", "You agreed the plan."],
            ["info", "Builder started: making the change"],
            ["info", "Builder changed calc.py and 1 more file"],
            ["ok", "Builder ran the tests: passed"],
            ["ok", "Builder finished."],
            ["warn", "Builder reported: 2 claims proven, 1 without proof"],
            ["info", "Critic started: checking the fix"],
            ["ok", "Critic ran the tests: passed"],
            ["ok", "Critic finished."],
            ["ok", "Done. Work is on branch " + str(live["branch"]) + "."] if live.get("branch") else ["ok", "Done."],
        ])
        self.assertNotIn("fm.py", json.dumps(story))  # bookkeeping is hidden from the story

    def test_contradicted_claims_are_danger(self):
        critic_pair_run(self.project, unsupported=False, contradicted=True)
        live, events = self.load()
        step = run_js("return buildStory(events, live).filter(function (s) { return /reported/.test(s.text); })[0];",
                      live=live, events=events)
        self.assertEqual(step["status"], "bad")
        self.assertIn([", 2 contradicted", "danger"], step["parts"])
        self.assertEqual(step["text"], "Builder reported: 0 claims proven, 2 contradicted")

    def test_trust_pills_at_the_end(self):
        critic_pair_run(self.project)
        live, events = self.load()
        items = run_js("return trustItems(stateAt(events, live, events.length - 1, true), live);",
                       live=live, events=events)
        by = {i["key"]: i for i in items}
        self.assertEqual((by["tests"]["status"], by["tests"]["text"]), ("ok", "Tests passed"))
        self.assertEqual(by["verdict"], {"key": "verdict", "status": "ok", "text": "Critic found no proven problems"})
        self.assertEqual(by["unsupported"]["text"], "1 claim had no proof")
        self.assertEqual(by["unsupported"]["more"], "Unsupported means nothing recorded proves it — not that it's false.")
        self.assertEqual(by["branch"]["status"], "warn")  # the temp project is not a git repo

    def test_a_run_meant_to_fail_does_not_fail_the_tests_check(self):
        # A builder proves its new tests catch the bug by running them on the old code, where they must fail.
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        fm.set_agent(self.project, "worker", "working")
        ok = fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "python3 -m unittest",
                                                 "exit_code": 0}, "worker")["i"]
        old = fm.log_event(self.project, "tool", {"tool_name": "Bash", "exit_code": 1,
                                                  "command": "cd /tmp/old && python3 -m unittest tests.test_new"},
                           "worker")["i"]
        live, events = self.load()
        before = run_js("return trustItems(stateAt(events, live, events.length - 1, true), live);",
                        live=live, events=events)
        self.assertEqual({i["key"]: i for i in before}["tests"]["status"], "bad")  # until the note says it was meant to
        fm.set_agent(self.project, "worker", "done")
        fm.write_handoff(self.project, "worker", [
            {"status": "done", "text": "tests pass", "fact": ok},
            {"status": "done", "text": "new tests fail on the old code", "fact": old, "expect": "fail"}])
        # The main session's own check after the hand-off passes.
        fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "python3 -m unittest", "exit_code": 0}, "main")
        live, events = self.load()
        handoff = [e for e in events if e["kind"] == "handoff"][-1]
        self.assertEqual(handoff["data"]["expected_fail"], [old])
        items = run_js("return trustItems(stateAt(events, live, events.length - 1, true), live);",
                       live=live, events=events)
        tests = {i["key"]: i for i in items}["tests"]
        self.assertEqual((tests["status"], tests["text"]), ("ok", "Tests passed"))
        self.assertEqual(tests["sub"], "2 runs passed, 1 failed on purpose")

    def test_a_contradicted_expected_failure_still_counts(self):
        # A run said to fail on purpose that the facts don't back (it passed) is not set aside.
        fm.start_run(self.project, "solo", "t", "person", "", None, None, None)
        bad = fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "python3 -m unittest",
                                                  "exit_code": 1}, "worker")["i"]
        fm.write_handoff(self.project, "worker", [{"status": "done", "text": "tests pass", "fact": bad}])
        live, events = self.load()
        self.assertEqual([e for e in events if e["kind"] == "handoff"][-1]["data"]["expected_fail"], [])
        items = run_js("return trustItems(stateAt(events, live, events.length - 1, true), live);",
                       live=live, events=events)
        self.assertEqual({i["key"]: i for i in items}["tests"]["text"], "Tests failed")

    def test_arrow_lights_while_the_critic_works_on_the_fix(self):
        critic_pair_run(self.project)
        live, events = self.load()
        at = next(e["i"] for e in events if e["kind"] == "agent" and e["agent"] == "critic" and e["data"]["state"] == "working")
        out = run_js("var st = stateAt(events, live, at, false), story = buildStory(events, live);"
                     "return {plan: scenePlan(live), lit: st.lit, now: nowSentence(st, story, at, live),"
                     " critic: st.agents.critic, builder: st.agents.builder};",
                     live=live, events=events, at=at)
        self.assertEqual(out["plan"], {"layout": "pair", "left": "builder", "right": "critic", "forward": 0, "back": 1})
        self.assertEqual(out["lit"], [0])
        self.assertEqual(out["now"], "Critic is checking the fix.")
        self.assertEqual((out["builder"], out["critic"]), ("done", "working"))

    def test_other_events_in_plain_words(self):
        live = {"agents": [{"id": "builder", "role": "builder", "kind": "builder", "name": "Ash"}], "branch": "formation/r1"}
        ev = [
            {"kind": "tool", "agent": "builder", "data": {"tool_name": "Edit", "file_path": "a/x.py"}},
            {"kind": "tool", "agent": "builder", "data": {"tool_name": "Read", "file_path": "a/y.py"}},
            {"kind": "tool", "agent": "builder", "data": {"tool_name": "Edit", "file_path": "a/x.py"}},
            {"kind": "tool", "agent": "builder", "data": {"tool_name": "Write", "file_path": "b/z.py"}},
            {"kind": "tool", "agent": "builder", "data": {"tool_name": "Write", "file_path": "b/w.py"}},
            {"kind": "tool", "agent": "builder", "data": {"tool_name": "Bash", "command": "ls", "exit_code": 0}},
            {"kind": "budget-step", "agent": None, "data": {"action": "fewer-rounds"}},
            {"kind": "denied", "agent": "builder", "data": {"reason": "tests/t.py is an existing test file"}},
            {"kind": "switch", "agent": None, "data": {"to": "solo"}},
            {"kind": "tool", "agent": "builder", "data": {"tool_name": "Bash", "command": "npx eslint .", "exit_code": 2}},
            {"kind": "stop", "agent": None, "data": {"result": "stopped"}},
        ]
        story = run_js("return buildStory(events, live).map(function (s) { return [s.from, s.to, s.text]; });",
                       live=live, events=ev)
        self.assertEqual(story, [
            [0, 4, "Ash changed x.py and 2 more files"],
            [6, 6, "Round cap reached: no more rounds"],
            [7, 7, "Blocked: Ash tried to edit a locked test"],
            [8, 8, "Switched to Solo"],
            [9, 9, "Ash ran the checks: failed"],
            [10, 10, "Stopped. Work is on branch formation/r1."],
        ])

    def test_test_commands_are_recognised(self):
        cmds = ["pytest -q", "python3 -m unittest discover", "cd web && npm test", "npm run test -- --watch=false",
                "go test ./...", "cargo test", "make test", "npx tsc --noEmit", "ruff check .", "eslint src",
                "ls -la", "cat pytest.ini", "git commit -m 'make test pass'", "echo cargo"]
        kinds = run_js("return cmds.map(commandKind);", cmds=cmds)
        self.assertEqual(kinds, ["tests"] * 7 + ["checks"] * 3 + [None] * 4)

    def test_scene_layouts_per_engine(self):
        def plan(name):
            fm.start_run(self.project, name, "t", "person", "", None, None, None)
            live = fm.load_run(self.project)
            fm.stop_run(self.project, "done")
            return run_js("return scenePlan(live);", live=live)
        self.assertEqual(plan("contest"), {"layout": "contest", "entrants": ["entrant-a", "entrant-b", "entrant-c"],
                                           "judges": ["judge"], "wire": 0})
        self.assertEqual(plan("solo"), {"layout": "solo", "ids": ["worker"]})
        odd = {"agents": [{"id": "a", "role": "reader"}, {"id": "b", "role": "x"}, {"id": "c", "role": "y"}]}
        self.assertEqual(run_js("return [scenePlan(live), live.agents.map(function (a) { return characterOf(live, a); })];",
                                live=odd), [{"layout": "row", "ids": ["a", "b", "c"]}, ["reader", "base", "base"]])

    def test_swarm_fixture_renders_bees_round_a_hive(self):
        fx = json.loads((FIXTURES / "swarm_run.json").read_text(encoding="utf-8"))
        live, events = fx["live"], fx["events"]
        out = run_js("var st = stateAt(events, live, events.length - 1, true), story = buildStory(events, live);"
                     "return {plan: scenePlan(live), chars: live.agents.map(function (a) { return characterOf(live, a); }),"
                     " states: st.agents, now: nowSentence(st, story, events.length - 1, live),"
                     " trust: trustItems(st, live).map(function (i) { return [i.key, i.status]; })};",
                     live=live, events=events)
        self.assertEqual(out["plan"]["layout"], "swarm")
        self.assertEqual(len(out["plan"]["bees"]), 6)
        self.assertEqual(out["chars"], ["bee"] * 6)
        self.assertEqual(sorted(out["states"].values()), ["done", "done", "failed", "working", "working", "working"])
        self.assertEqual(out["now"], "3 agents are working: Worker 3, Worker 4, Worker 6.")
        self.assertIn(["contradicted", "bad"], out["trust"])


class TestPageParts(unittest.TestCase):
    page = VIEW.read_text(encoding="utf-8")

    def test_sections_in_order(self):
        ids = ['id="title"', 'id="scene"', 'id="now"', 'id="story"', 'id="controls"', 'id="trust"', '<details id="details"']
        pos = [self.page.index(i) for i in ids]
        self.assertEqual(pos, sorted(pos))
        self.assertIn("Can you trust it?", self.page)
        self.assertIn('id="now" aria-live="polite"', self.page)
        self.assertRegex(self.page, r'<details id="details">\s*<summary>')  # raw log starts collapsed
        self.assertIn('id="log"', self.page.split('<details id="details">')[1])

    def test_pixel_characters_are_built_from_grids(self):
        self.assertIn('"shape-rendering": "crispEdges"', self.page)
        self.assertIn("createElementNS", self.page)
        for role, props in (("builder", '["hardhat", "hammer"]'), ("critic", '["glass"]'),
                            ("judge", '["wig", "gavel"]'), ("entrant", '["bib"]'), ("worker", '["wrench"]'),
                            ("reader", '["book"]'), ("base", "[]")):
            self.assertRegex(self.page, role + r": \{[^}]*props: " + re.escape(props))
        self.assertIn("var BEE = [", self.page)
        self.assertIn("function drawHive()", self.page)
        m = re.search(r"var BLOB = \[(.*?)\];", self.page, re.S)
        rows = re.findall(r'"([^"]*)"', m.group(1))
        self.assertEqual({len(r) for r in rows}, {16})

    def test_motion_and_colour_scheme(self):
        self.assertIn("prefers-color-scheme: dark", self.page)
        self.assertRegex(self.page, r"\.agent\.working \.pic svg \{ animation: bob")
        rm = self.page[self.page.index("prefers-reduced-motion"):]
        self.assertIn("animation: none !important", rm[:200])
        for state in ("waiting", "working", "done", "failed", "stopped"):
            self.assertIn(".agent." + state, self.page)


class TestViewOpens(ProjectCase):
    """`fm view` opens the page with the system's own opener on each platform."""

    def opened(self, platform):
        calls = []
        real = subprocess.Popen

        def popen(args, *a, **kw):
            if args and args[0] in ("open", "xdg-open"):
                calls.append(("popen", args[0]))
                return None
            return real(args, *a, **kw)
        with mock.patch.object(sys, "platform", platform), mock.patch("subprocess.Popen", side_effect=popen), \
                mock.patch.object(os, "startfile", side_effect=lambda p: calls.append(("startfile", p)), create=True):
            url = fm.view(self.project)
        return url, calls

    def test_each_platform_opens_the_page(self):
        url, calls = self.opened("darwin")
        self.assertEqual(calls, [("popen", "open")])
        url, calls = self.opened("linux")
        self.assertEqual(calls, [("popen", "xdg-open")])
        url, calls = self.opened("win32")
        self.assertEqual(calls, [("startfile", str(self.project / ".formations" / "view.html"))])
        self.assertTrue(url.startswith("file://"))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestFactoryLineScene(ProjectCase):
    def live(self):
        fm.start_run(self.project, "factory-line", "add a toggle", "person", "", None, None, None)
        rid = (self.project / ".formations" / "active").read_text(encoding="utf-8").strip()
        return json.loads((fm.run_dir(self.project, rid) / "run.json").read_text(encoding="utf-8"))

    def test_stations_in_order(self):
        plan = run_js("return scenePlan(live);", live=self.live())
        self.assertEqual(plan["layout"], "line")
        self.assertEqual([(s["n"], s["kind"]) for s in plan["stations"]],
                         [(1, "reader"), (2, "builder"), (3, "critic"), (4, "critic"), (5, "judge")])
        self.assertEqual(plan["stations"][2]["ids"], ["security-review", "code-review", "ux-review", "ui-review"])

    def test_each_reviewer_has_its_own_character(self):
        chars = run_js("return live.agents.map(function (a) { return characterOf(live, a); });", live=self.live())
        self.assertEqual(chars, ["spec-writer", "builder", "security-review", "code-review", "ux-review", "ui-review",
                                 "app-check", "judge"])

    def test_story_steps_know_their_round_and_result(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        fm.set_round(self.project, 2)
        fm.stop_run(self.project, "done")
        rid = json.loads((self.project / ".formations" / "runs" / "index.js").read_text(encoding="utf-8")
                         [len("window.FORMATION_RUNS = "):].rstrip().rstrip(";"))[-1]["id"]
        d = fm.run_dir(self.project, rid)
        live = json.loads((d / "live.js").read_text(encoding="utf-8")[len("window.FORMATION_LIVE = "):].rstrip().rstrip(";"))
        events = json.loads((d / "events.js").read_text(encoding="utf-8")[len("window.FORMATION_EVENTS = "):].rstrip().rstrip(";"))
        marks = run_js("return buildStory(events, live).filter(function (s) { return s.round !== undefined || "
                       "s.result !== undefined; }).map(function (s) { return [s.round, s.result]; });",
                       live=live, events=events)
        self.assertEqual(marks[-1], [None, "done"])
        self.assertIn([2, None], marks)

    def test_page_and_panel_draw_the_same_characters(self):
        page = VIEW.read_text(encoding="utf-8")
        panel = (REPO / "hooks" / "panel" / "sprites.js").read_text(encoding="utf-8")
        for name in ("spec-writer", "security-review", "code-review", "ux-review", "ui-review", "app-check"):
            self.assertIn(f'"{name}": {{', page)
            self.assertIn(f'"{name}": {{', panel)
        for prop in ("specs", "pencil", "clipboard", "helmet", "shield", "codetag", "cap", "pointer", "beret", "brush", "headset", "screen"):
            row = re.search(prop + r': \{ x: (\d+), y: (\d+), rows: (\[[^\]]*\])', page)
            prow = re.search(prop + r': \[(\d+), (\d+), (\[[^\]]*\])\]', panel)
            self.assertIsNotNone(row, prop)
            self.assertIsNotNone(prow, prop)
            self.assertEqual(row.groups(), prow.groups(), prop)

    def test_no_wiring_text_list(self):
        self.assertNotIn('"wires"', VIEW.read_text(encoding="utf-8"))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestDesktopTeamRun(ProjectCase):
    def test_node_test_runner_counts_as_tests(self):
        kinds = run_js('return ["cd /x && node --test --test-reporter=dot test/", "cd /x; node --test test/"]'
                       '.map(commandKind);')
        self.assertEqual(kinds, ["tests", "tests"])

    def test_headline_after_the_teammates_finish_is_the_lead(self):
        live = {"id": "r", "formation": "team", "engine": "shared", "state": "active", "round": 1,
                "agents": [{"id": "teammate-1", "role": "teammate", "kind": "worker", "state": "done"}]}
        events = [{"i": 0, "kind": "start", "agent": None, "data": {}},
                  {"i": 1, "kind": "agent", "agent": "teammate-1", "data": {"state": "working"}},
                  {"i": 2, "kind": "agent", "agent": "teammate-1", "data": {"state": "done"}},
                  {"i": 3, "kind": "tool", "agent": "main", "data": {"tool_name": "Write", "file_path": ".claude/launch.json"}}]
        text = run_js("var st = stateAt(events, live, events.length - 1, true); var story = buildStory(events, live);"
                      "return nowSentence(st, story, events.length - 1, live);", live=live, events=events)
        self.assertEqual(text, "The lead is checking the work.")
