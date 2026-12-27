"""Fixes from the first real Factory line run: reviewers started together credited by the Agent call's
reply, and piped commands that can't prove anything by their exit code."""
import json
import subprocess
import unittest

from helpers import REPO, ProjectCase, init_repo

CARDS = REPO / "hooks" / "panel" / "cards.js"
from test_hook import HookCase
from test_view import run_js

import fm
from fmlib.runs import piped, verify_claim

CRITIC = "formations:critic"
REVIEWERS = ("security-review", "code-review", "ux-review")


class TestReviewersStartedTogether(HookCase):
    def setUp(self):
        super().setUp()
        init_repo(self.project, {"app.py": "x = 1\n"})
        fm.start_run(self.project, "factory-line", "add a feature", "person", "", None, None, None)
        for k, name in enumerate(REVIEWERS, 1):
            self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": f"t{k}",
                       "tool_input": {"description": name, "prompt": "Review.", "subagent_type": CRITIC}})

    def begin(self, cc):
        self.hook({"hook_event_name": "SubagentStart", "agent_id": cc, "agent_type": CRITIC})

    def launched(self, tid, cc):
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": tid,
                   "tool_input": {"description": "x", "prompt": "Review.", "subagent_type": CRITIC},
                   "tool_response": {"status": "async_launched", "agentId": cc}})

    def bash(self, cc, command, code):
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "agent_id": cc, "agent_type": CRITIC,
                   "tool_input": {"command": command}, "tool_response": {"exit_code": code}})

    def test_reply_corrects_a_wrong_guess_and_earlier_events(self):
        # they start in another order than the calls were made, so the start-up guess is wrong
        for cc in ("c3", "c1", "c2"):
            self.begin(cc)
        self.assertEqual(fm.load_run(self.project)["agent_map"]["c3"], "security-review")  # the guess
        self.bash("c3", "python3 -c 'assert False'", 1)  # logged before the reply arrives
        for k, cc in enumerate(("c1", "c2", "c3"), 1):
            self.launched(f"t{k}", cc)
        self.bash("c3", "python3 -m unittest", 0)
        amap = fm.load_run(self.project)["agent_map"]
        self.assertEqual({cc: amap[cc] for cc in ("c1", "c2", "c3")},
                         {"c1": "security-review", "c2": "code-review", "c3": "ux-review"})
        tools = [e for e in self.tool_events() if e["data"]["tool_name"] == "Bash"]
        self.assertEqual([e["agent"] for e in tools], ["ux-review", "ux-review"])
        self.assertEqual(tools[0]["data"]["logged_as"], "security-review")
        events = fm.read_events(self.project)
        claim = {"status": "failed", "text": "bug", "fact": tools[0]["i"]}
        self.assertEqual(verify_claim(claim, events, "ux-review"), "supported")
        self.assertEqual(verify_claim(claim, events, "security-review"), "unsupported")

    def test_reply_before_start(self):
        self.launched("t2", "c7")
        self.begin("c7")
        self.assertEqual(fm.load_run(self.project)["agent_map"]["c7"], "code-review")
        self.assertNotIn("c7", fm.load_run(self.project).get("unsure") or {})

    def test_reply_with_agent_prefix(self):
        self.begin("agent-c1")
        self.begin("agent-c2")
        self.launched("t2", "c1")
        self.assertEqual(fm.load_run(self.project)["agent_map"]["agent-c1"], "code-review")


class TestPipedProof(unittest.TestCase):
    def test_what_counts_as_piped(self):
        self.assertTrue(piped("npm test 2>&1 | tail -5"))
        self.assertTrue(piped("git diff main | grep calculateTip"))
        self.assertFalse(piped("set -o pipefail; npm test | tail -5"))
        self.assertFalse(piped("npm test || true"))
        self.assertFalse(piped("grep 'a|b' file.txt"))
        self.assertFalse(piped("python3 -m unittest"))
        self.assertFalse(piped(None))

    def ev(self, command, code, agent="code-review"):
        return [{"i": 0, "kind": "tool", "agent": agent, "data": {"command": command, "exit_code": code}}]

    def test_piped_exit_0_proves_nothing(self):
        for status in ("done", "failed"):
            claim = {"status": status, "text": "x", "fact": 0}
            self.assertEqual(verify_claim(claim, self.ev("npm test | tail -5", 0), "code-review"), "unsupported")
        ok = {"status": "done", "text": "x", "fact": 0}
        self.assertEqual(verify_claim(ok, self.ev("set -o pipefail; npm test | tail -5", 0), "code-review"),
                         "supported")

    def test_piped_failure_still_counts(self):
        claim = {"status": "failed", "text": "x", "fact": 0}
        self.assertEqual(verify_claim(claim, self.ev("npm test | tail -5", 1), "code-review"), "supported")


class TestApproverVerdict(ProjectCase):
    def verdict(self, note):
        init_repo(self.project, {"app.py": "x = 1\n"})
        fm.start_run(self.project, "factory-line", "add a feature", "person", "", None, None, None)
        fm.set_agent(self.project, "approver", "working")
        fm.set_agent(self.project, "approver", "done", note)
        live, events = fm.load_run(self.project), fm.read_events(self.project)
        items = run_js("return trustItems(stateAt(events, live, events.length - 1, true), live);",
                       live=live, events=events)
        return {i["key"]: i for i in items}["verdict"]

    def test_ready(self):
        v = self.verdict("READY: all six criteria met")
        self.assertEqual((v["status"], v["text"]), ("ok", "Approver: ready for you to approve"))

    def test_needs_you(self):
        v = self.verdict("NEEDS YOU: adds a new dependency")
        self.assertEqual((v["status"], v["text"]), ("bad", "Approver: needs you (adds a new dependency)"))


class TestSwarmListsStartedWorkers(unittest.TestCase):
    def cards(self, v):
        js = (f"import * as m from {json.dumps(CARDS.as_uri())};\nconst v = {json.dumps(v)};\n"
              "process.stdout.write(JSON.stringify({ listed: m.listedOf(v).map(a => a.id), line: m.waitingLine(v) }));")
        r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_waiting_slots_are_counted_not_listed(self):
        from test_panel import view_of
        v = view_of("swarm", events_text="")
        base = v["agents"][0]
        v["agents"] = [dict(base, id=f"worker-{k}", name=f"Worker {k}",
                            state="working" if k <= 6 else "waiting") for k in range(1, 25)]
        out = self.cards(v)
        self.assertEqual(out["listed"], [f"worker-{k}" for k in range(1, 7)])
        self.assertEqual(out["line"], "+18 more worker slots, started only while tasks are left")

    def test_other_formations_list_everyone(self):
        from test_panel import view_of
        v = view_of("critic-pair", events_text="")
        out = self.cards(v)
        self.assertEqual(len(out["listed"]), len(v["agents"]))
        self.assertEqual(out["line"], "")


class TestFactoryLinePicture(ProjectCase):
    def view(self, states=None):
        from test_panel import VIEW_JS
        init_repo(self.project, {"app.py": "x = 1\n"})
        fm.start_run(self.project, "factory-line", "add a feature", "person", "", None, None, None)
        live = fm.load_run(self.project)
        for a in live["agents"]:
            a["state"] = (states or {}).get(a["id"], "waiting")
        js = (f"import {{ buildView }} from {json.dumps(VIEW_JS.as_uri())};\n"
              f"process.stdout.write(JSON.stringify(buildView({json.dumps(live)}, [])));")
        r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_stations_left_to_right_and_fit(self):
        from test_panel import stage_of
        v = self.view({"security-review": "working", "code-review": "working", "builder": "done"})
        self.assertEqual(v["layout"], "line")
        for width in (240, 380, 560, 900):
            out = stage_of(v, width)
            src = out["source"]
            for head in ("1 Spec", "2 Build", "3 Review", "4 Try app", "5 Approve"):
                if width >= 380:  # a narrow pane may shorten the station names
                    self.assertIn(head, src, (width, head))
            boxes = {b["id"]: b for b in out["boxes"]}
            self.assertEqual(len(boxes), 8)
            for b in boxes.values():
                self.assertGreaterEqual(b["x"], 0)
                self.assertLessEqual(b["x"] + b["w"], width + 0.1)
                self.assertGreaterEqual(b["y"], 0)
                self.assertLessEqual(b["y"] + b["h"], out["height"] + 0.1, (width, b))
            x = {k: boxes[k]["x"] for k in boxes}
            self.assertLess(x["spec-writer"], x["builder"])
            self.assertLess(x["builder"], min(x[r] for r in ("security-review", "code-review", "ux-review", "ui-review")))
            self.assertLess(max(x[r] for r in ("security-review", "code-review", "ux-review", "ui-review")),
                            x["app-check"])
            self.assertLess(x["app-check"], x["approver"])
            ids = list(boxes)
            for i, p in enumerate(ids):  # no two agents drawn on top of each other
                for q in ids[i + 1:]:
                    a, b = boxes[p], boxes[q]
                    apart = (a["x"] + a["w"] <= b["x"] + 0.1 or b["x"] + b["w"] <= a["x"] + 0.1 or
                             a["y"] + a["h"] <= b["y"] + 0.1 or b["y"] + b["h"] <= a["y"] + 0.1)
                    self.assertTrue(apart, (width, p, q, a, b))
            self.assertIn('data-link="station 2 3"', src)
            self.assertIn("fixes", src)


if __name__ == "__main__":
    unittest.main()
