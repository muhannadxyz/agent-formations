"""Scout: read-only web research where a claim counts only with a page its agent really opened."""
import json
import shutil
import unittest

from helpers import ProjectCase, deep, git, init_repo, run_cli
from test_hook import HookCase
from test_panel import stage_of, view_of
from test_view import run_js

import fm

DOCS = "https://example.com/docs"


def opened(project, agent, url, ok=True, **extra):
    return fm.log_event(project, "tool", {"tool_name": "WebFetch", "url": url, "opened": ok, **extra}, agent)["i"]


def scout_run(project):
    """A short Scout run through the real fm functions; returns its id."""
    rid = fm.start_run(project, "scout", "Which plan is cheapest?", "person", "", None, None, None)
    for aid in ("scout-4", "scout-5", "scout-6"):
        fm.set_agent(project, aid, "stopped", "not needed, fewer angles")
    for k in (1, 2, 3):
        aid = f"scout-{k}"
        fm.set_agent(project, aid, "working")
        fm.log_event(project, "tool", {"tool_name": "WebSearch", "query": f"plans {k}"}, aid)
        opened(project, aid, f"https://www.site{k}.example/pricing")
        fm.set_agent(project, aid, "done")
        fm.write_handoff(project, aid, [{"status": "done", "text": f"plan {k}", "source": f"https://www.site{k}.example/pricing"}])
    fm.set_agent(project, "source-check", "working")
    opened(project, "source-check", "https://www.site1.example/pricing")
    return rid


class TestScoutFile(ProjectCase):
    def scout(self):
        return deep(fm.load_formation("scout", self.project))

    def test_built_in_file(self):
        f = self.scout()
        self.assertEqual(fm.validate(f), [])
        self.assertEqual([[r["name"] for r in st] for st in fm.stations_of(f)], [["scout"], ["source-check"]])
        for r in f["roles"]:  # nothing that reads or changes the project, so nothing can leak to a page
            self.assertLessEqual(set(r["tools"]), {"WebSearch", "WebFetch"})
        self.assertIn("Stations: 1 scout x6 -> 2 source-check", fm.format_plan(fm.make_plan(f)))

    def test_gather_rules(self):
        cases = []
        f = self.scout(); f["roles"][1]["kind"] = "critic"; f["roles"][1]["tools"] = ["Read"]; cases.append((f, "only reads"))
        f = self.scout(); f["roles"][0]["tools"] = ["WebSearch"]; cases.append((f, "can't open web pages"))
        f = self.scout(); del f["roles"][1]["station"]; cases.append((f, "needs a station"))
        f = self.scout(); f["limits"]["parallel"] = 4; cases.append((f, "station 1 has 6 agents"))
        f = self.scout(); f["always_ask"] = ["ci"]; cases.append((f, "always_ask only works"))
        for f, words in cases:
            problems = fm.validate(f)
            self.assertTrue(any(words in p for p in problems), (words, problems))
            self.assertTrue(all("Fix:" in p for p in problems), problems)


class TestScoutRun(ProjectCase):
    def test_makes_no_branch_and_keeps_the_persons_edits(self):
        init_repo(self.project)
        (self.project / "app.py").write_text("mine\n", encoding="utf-8")
        rid = scout_run(self.project)
        self.assertEqual(git(self.project, "branch", "--show-current").stdout.strip(), "main")
        self.assertIsNone(fm.load_run(self.project)["branch"])
        note = (fm.run_dir(self.project, rid) / "handoff-scout-1.md").read_text(encoding="utf-8")
        self.assertIn("Files changed: none recorded", note)  # not the person's own app.py edit
        fm.stop_run(self.project, "done")
        self.assertEqual(git(self.project, "branch", "--list", "formation/*").stdout, "")
        self.assertEqual((self.project / "app.py").read_text(encoding="utf-8"), "mine\n")

    def test_switching_to_a_building_formation_makes_a_branch(self):
        init_repo(self.project)
        scout_run(self.project)
        fm.switch_run(self.project, "solo", "", "person")
        self.assertTrue(git(self.project, "branch", "--show-current").stdout.startswith("formation/"))

    def verdicts(self, claims, agent="scout-1"):
        path = fm.write_handoff(self.project, agent, claims)
        return fm.read_events(self.project)[-1]["data"]["verification"], path.read_text(encoding="utf-8")

    def test_a_claim_needs_a_page_that_agent_opened(self):
        fm.start_run(self.project, "scout", "q", "person", "", None, None, None)
        good = opened(self.project, "scout-1", "http://Example.com/docs/#limits")
        opened(self.project, "scout-2", "https://example.com/other")
        opened(self.project, "scout-1", "https://moved.example/", ok=False)
        fm.log_event(self.project, "tool", {"tool_name": "WebSearch", "query": "docs"}, "scout-1")

        def claim(source, status="done", **kw):
            return {"status": status, "text": "t", "source": source, **kw}
        got, note = self.verdicts([
            claim(DOCS), claim("https://example.com/other"), claim("https://moved.example/"),
            claim("https://example.com/docs?page=2"), claim("https://never.example/", fact=good),
            {"status": "done", "text": "from memory"}, claim(DOCS, "failed")])
        self.assertEqual(got, ["supported"] + ["unsupported"] * 5 + ["supported"])
        self.assertIn(f"(fact #{good}) Source: {DOCS}", note)
        self.assertIn("no record of opening that page", note)
        self.assertIn("no source page given", note)
        self.assertIn(f"### Web pages opened\n\n- [#{good}] http://Example.com/docs/#limits\n", note)

    def test_bad_sources_are_refused(self):
        fm.start_run(self.project, "scout", "q", "person", "", None, None, None)
        for bad in ("example.com", "file:///etc/passwd", "https://a.example b", "https://", "http://[", 5,
                    "https://a.example/" + "x" * 2000):
            with self.assertRaises(fm.FormationError, msg=bad):
                fm.write_handoff(self.project, "scout-1", [{"status": "done", "text": "t", "source": bad}])

    def test_secrets_in_addresses_stay_out_of_the_note(self):
        fm.start_run(self.project, "scout", "q", "person", "", None, None, None)
        url = "https://a.example/x?token=hunter2hunter2"
        opened(self.project, "scout-1", url)
        got, note = self.verdicts([{"status": "done", "text": "t", "source": url}])
        self.assertEqual(got, ["supported"])
        self.assertNotIn("hunter2", note)

    def test_events_show_the_address(self):
        fm.start_run(self.project, "scout", "q", "person", "", None, None, None)
        opened(self.project, "scout-1", DOCS)
        self.assertIn(DOCS, run_cli(self.project, "events", "--agent", "scout-1").stdout)


class TestScoutHook(HookCase):
    def setUp(self):
        super().setUp()
        self.start("scout")
        fm.set_agent(self.project, "scout-1", "waiting")
        self.sub = {"agent_id": "a1", "agent_type": "formations:reader"}
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "t1",
                   "tool_input": {"subagent_type": "formations:reader", "description": "scout-1", "prompt": "p"}})
        self.hook({"hook_event_name": "SubagentStart", **self.sub})

    def web(self, tool, tool_input, response):
        self.hook({"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": tool_input,
                   "tool_response": response, **self.sub})
        ev = self.tool_events()[-1]
        self.assertEqual(ev["agent"], "scout-1")
        return ev["data"]

    def test_records_pages_and_searches_but_never_page_text(self):
        d = self.web("WebFetch", {"url": DOCS, "prompt": "p"}, {"code": 200, "result": "PAGE TEXT", "url": DOCS})
        self.assertEqual((d["url"], d["opened"]), (DOCS, True))
        self.assertNotIn("PAGE TEXT", json.dumps(d))
        self.assertTrue(self.web("WebFetch", {"url": DOCS}, "plain text answer")["opened"])
        self.assertEqual(self.web("WebSearch", {"query": "best plan"}, {"results": []})["query"], "best plan")

    def test_redirects_and_error_pages_are_not_opened(self):
        for resp in ({"code": 404, "result": "Not here"}, {"code": 302, "result": "x"}, None,
                     {"code": 200, "result": "REDIRECT DETECTED: The URL redirects"}, "REDIRECT DETECTED: x"):
            self.assertFalse(self.web("WebFetch", {"url": DOCS}, resp)["opened"], resp)

    def test_a_failed_fetch_is_not_opened(self):
        self.hook({"hook_event_name": "PostToolUseFailure", "tool_name": "WebFetch", "tool_input": {"url": DOCS},
                   "error": "timeout", **self.sub})
        d = self.tool_events()[-1]["data"]
        self.assertEqual((d["url"], d["opened"], d["failed"]), (DOCS, False, True))

    def test_scouts_can_not_touch_the_project(self):
        for tool, ti in (("Read", {"file_path": str(self.project / "a.py")}), ("Bash", {"command": "ls"}),
                         ("Write", {"file_path": str(self.project / "a.py"), "content": "x"}),
                         ("mcp__x__send", {})):
            r = self.hook({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti, **self.sub})
            self.assertTrue(self.denied(r), tool)
        r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "WebFetch", "tool_input": {"url": DOCS}, **self.sub})
        self.assertFalse(self.denied(r))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestScoutPictures(ProjectCase):
    def view(self):
        rid = scout_run(self.project)
        d = fm.run_dir(self.project, rid)
        live = json.loads((d / "run.json").read_text(encoding="utf-8"))
        return live, (d / "events.jsonl").read_text(encoding="utf-8")

    def test_panel_and_page(self):
        live, text = self.view()
        v = view_of("solo", events_text=text, live_patch=live)
        self.assertEqual(v["layout"], "line")
        self.assertEqual({a["character"] for a in v["agents"]}, {"scout", "source-check"})
        self.assertIn("Opened site1.example", [s["text"] for s in v["details"]["scout-1"]["steps"]])
        self.assertEqual([c["text"] for c in v["chips"]],
                         ["3 web pages opened", "Every claim had proof", "Your files untouched"])
        self.assertIn("reading site1.example", v["now"])
        svg = stage_of(v, 380)["source"]
        self.assertIn("1 Search", svg)
        self.assertNotIn("fix rounds", svg)

    def test_blocked_tool_reads_right(self):
        live, _ = self.view()
        ev = [{"i": 0, "kind": "denied", "agent": "scout-1", "data": {
            "tool_name": "Bash", "reason": "Agent Formations: the scout role may only use WebSearch, WebFetch; Bash is not one of them."}}]
        self.assertEqual(run_js("return buildStory(events, live)[0].text;", live=live, events=ev),
                         "Blocked: Scout 1 tried to use Bash, which its role may not do")


if __name__ == "__main__":
    unittest.main()
