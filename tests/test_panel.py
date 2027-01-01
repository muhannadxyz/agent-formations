"""The desktop agents panel: its shared model stays an exact copy of the replay page's pure functions."""
import json
import re
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

from helpers import REPO

SYNC = REPO / "scripts" / "sync_panel_model.py"
MODEL = REPO / "hooks" / "panel" / "model.js"
FIXTURES = REPO / "tests" / "fixtures" / "panel"
EXPORTS = sorted(["buildStory", "commandKind", "stateAt", "trustItems", "nowSentence", "scenePlan", "characterOf", "jobOf",
                  "nameOf", "isSwarm", "isGuess", "toolIds", "plainFormation", "plural", "siteOf", "stationWord", "isWatcher",
                  "STATION_ENGINES", "ICONS", "CARRIES"])


def node_module(body):
    """Run `body` as an ES module next to the panel's model; return what it prints, parsed as JSON."""
    js = f"import * as m from {json.dumps(MODEL.as_uri())};\n{body}"
    r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def load_fixture(name):
    d = FIXTURES / name
    live = json.loads((d / "run.json").read_text(encoding="utf-8"))
    events = [json.loads(line) for line in (d / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return live, events


class TestModelSync(unittest.TestCase):
    def test_model_matches_view(self):
        r = subprocess.run([sys.executable, str(SYNC), "--check"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_model_exports_load_in_node(self):
        names = node_module("process.stdout.write(JSON.stringify(Object.keys(m).sort()));")
        self.assertEqual(names, EXPORTS)

    def test_demo_run_now_sentences(self):
        live, events = load_fixture("critic-pair")
        last = len(events) - 1
        got = node_module(
            f"const live = {json.dumps(live)}; const events = {json.dumps(events)};\n"
            "const story = m.buildStory(events, live);\n"
            f"const out = [0, 4, 21, {last}].map(p => m.nowSentence(m.stateAt(events, live, p, p === {last}), "
            "story, p, live));\n"
            "process.stdout.write(JSON.stringify(out));")
        self.assertEqual(got, ["You agreed the plan.", "Ash is making the change.", "Bo is checking the fix.",
                               "Done. Work is on branch formation/20261213-075043-critic-pair."])


VIEW_JS = REPO / "hooks" / "panel" / "view.js"


def view_of(name, events_text=None, upto=None, live_patch=None):
    """buildView for a fixture run (optionally only its first `upto` events), computed in node."""
    d = FIXTURES / name
    live = json.loads((d / "run.json").read_text(encoding="utf-8"))
    live.update(live_patch or {})
    text = events_text if events_text is not None else (d / "events.jsonl").read_text(encoding="utf-8")
    if upto is not None:
        text = "\n".join(text.splitlines()[:upto]) + "\n"
    js = (f"import {{ buildView, parseEvents }} from {json.dumps(VIEW_JS.as_uri())};\n"
          f"const v = buildView({json.dumps(live)}, parseEvents({json.dumps(text)}));\n"
          "process.stdout.write(JSON.stringify(v));")
    r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


class TestDetails(unittest.TestCase):
    """What a click on an agent opens: its task, what it is doing now, its recent steps and files."""

    def test_builder_details_from_the_recorded_run(self):
        d = view_of("critic-pair")["details"]["builder"]
        self.assertTrue(d["task"].startswith("Add a median(xs) function to calc.py."))
        self.assertNotIn("Acceptance criteria", d["task"])
        texts = [s["text"] for s in d["steps"]]
        self.assertIn("Changed calc.py", texts)
        self.assertIn("Wrote tests/test_median.py", texts)
        self.assertIn("Ran the tests", texts)
        self.assertLessEqual(len(d["steps"]), 6)
        self.assertEqual(texts[-1], "Ran: git status --short")  # newest last, the cd prefix dropped
        failed = [s for s in d["steps"] if s.get("failed")]
        self.assertEqual([s["text"] for s in failed], ["Ran the tests"])
        self.assertEqual(d["files"], ["calc.py", "tests/test_median.py"])
        self.assertTrue(all(isinstance(s["ts"], (int, float)) for s in d["steps"]))

    def test_critic_and_helpers_get_their_own_task(self):
        critic = view_of("critic-pair")["details"]["critic"]
        self.assertTrue(critic["task"].startswith("Check the change and try to break it"))
        self.assertEqual(critic["files"], [])
        hub = view_of("hub")["details"]["helper-1"]
        self.assertEqual(hub["task"], "part helper-1 (in area0/)")
        self.assertEqual(hub["steps"], [])

    def test_swarm_worker_task_is_its_current_job(self):
        v = view_of("swarm")
        taken = [q for q in json.loads((FIXTURES / "swarm" / "run.json").read_text(encoding="utf-8"))["queue"] if q["state"] == "taken"]
        w = taken[0]["worker"]
        self.assertIn(taken[0]["task"], v["details"][w]["task"])

    def test_details_are_small(self):
        for name in ("critic-pair", "solo", "contest", "hub", "team", "swarm"):
            v = view_of(name)
            self.assertEqual(set(v["details"]), {a["id"] for a in v["agents"]})
            self.assertLess(len(json.dumps(v["details"])), 20000)


class TestView(unittest.TestCase):
    def test_critic_pair_matches_replay_at_the_end(self):
        v = view_of("critic-pair")
        self.assertEqual(v["layout"], "pair")
        self.assertEqual(v["pill"], "Done")
        self.assertFalse(v["isLive"])
        self.assertEqual([[a["name"], a["state"]] for a in v["agents"]], [["Ash", "done"], ["Bo", "done"]])
        self.assertTrue(v["now"].startswith("Done."))
        self.assertIn({"text": "Tests passed", "sub": "4 runs passed, 1 failed", "tone": "ok"}, v["chips"])

    def test_critic_pair_mid_run_lights_the_fix(self):
        v = view_of("critic-pair", upto=22, live_patch={"state": "active",
                    "agents": [{**a, "state": {"builder": "done", "critic": "working"}[a["id"]]} for a in
                               json.loads((FIXTURES / "critic-pair" / "run.json").read_text(encoding="utf-8"))["agents"]]})
        self.assertTrue(v["isLive"])
        self.assertEqual(v["pill"], "Round 1 of 3")
        self.assertEqual(v["now"], "Bo is checking the fix.")
        self.assertIn({"from": "builder", "to": "critic", "label": "the fix", "isLive": True}, v["wires"])
        self.assertIn({"from": "critic", "to": "builder", "label": "problems found", "isLive": False}, v["wires"])

    def test_half_written_last_line_is_skipped(self):
        good = (FIXTURES / "critic-pair" / "events.jsonl").read_text(encoding="utf-8")
        js = (f"import {{ parseEvents }} from {json.dumps(VIEW_JS.as_uri())};\n"
              f"const g = {json.dumps(good)};\n"
              "process.stdout.write(JSON.stringify([parseEvents(g).length, "
              "parseEvents(g + '{\"i\": 99, \"ki').length, parseEvents('').length]));")
        r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [30, 30, 0])

    def test_each_formation_gets_its_layout(self):
        for name, layout in (("solo", "solo"), ("critic-pair", "pair"), ("contest", "contest"), ("hub", "hub"),
                             ("team", "team"), ("swarm", "swarm")):
            with self.subTest(name):
                self.assertEqual(view_of(name)["layout"], layout)

    def test_swarm_queue_counts(self):
        v = view_of("swarm")
        self.assertEqual((v["queue"]["done"], v["queue"]["total"]), (9, 14))
        self.assertEqual(v["pill"], "9 of 14 done")
        self.assertAlmostEqual(v["band"]["progress"], 9 / 14, places=3)
        self.assertEqual([a["character"] for a in v["agents"]], ["bee"] * 4)

    def test_hub_folders_and_pill(self):
        v = view_of("hub")
        self.assertEqual(v["folders"], {"helper-1": "area0/", "helper-2": "area1/", "helper-3": "area2/"})
        self.assertEqual(v["pill"], "2 of 3 working")
        self.assertIn({"from": "lead", "to": "helper-1", "label": "area0/", "isLive": True, "both": True}, v["wires"])

    def team_with(self, *extra):
        """The Team fixture with extra team events (agent left out, as the hooks record them for teammates)."""
        text = (FIXTURES / "team" / "events.jsonl").read_text(encoding="utf-8")
        lines = [json.dumps({"i": 5 + k, "t": "2026-12-13T08:19:00-05:00", "ts": 1797167940.0 + k, "kind": "team",
                             "agent": None, "round": 1, "data": d}) for k, d in enumerate(extra)]
        return view_of("team", events_text=text + "".join(l + "\n" for l in lines))

    def test_teammates_say_what_they_are_doing(self):
        v = view_of("team")
        doing = {a["id"]: a["doing"] for a in v["agents"]}
        self.assertEqual(doing["teammate-1"], "done with parser ready for review")
        self.assertEqual(doing["teammate-2"], "working through the team's tasks")
        self.assertNotIn("doing the task", json.dumps(v))
        steps = [s["text"] for s in v["details"]["teammate-1"]["steps"]]
        self.assertIn("Finished the shared task: parser ready for review", steps)

    def test_the_teammate_named_in_the_event_is_the_one_it_is_about(self):
        text = (FIXTURES / "team" / "events.jsonl").read_text(encoding="utf-8") + json.dumps(
            {"i": 5, "ts": 1797167941.0, "kind": "team", "agent": "teammate-1", "round": 1,
             "data": {"event": "TaskCompleted", "task_subject": "the lexer", "teammate_name": "teammate-3"}}) + "\n"
        v = view_of("team", events_text=text)
        doing = {a["id"]: a["doing"] for a in v["agents"]}
        self.assertEqual(doing["teammate-3"], "done with the lexer")
        self.assertEqual(doing["teammate-1"], "done with parser ready for review")
        self.assertIn("Finished the shared task: the lexer", [s["text"] for s in v["details"]["teammate-3"]["steps"]])
        self.assertNotIn("Finished the shared task: the lexer", [s["text"] for s in v["details"]["teammate-1"]["steps"]])

    def test_an_idle_teammate_shows_as_waiting_until_it_works_again(self):
        idle = {"event": "TeammateIdle", "teammate_name": "teammate-2"}
        v = self.team_with(idle)
        bo = next(a for a in v["agents"] if a["id"] == "teammate-2")
        self.assertEqual(bo["state"], "waiting")
        self.assertIn("Went idle, waiting for a task", [s["text"] for s in v["details"]["teammate-2"]["steps"]])
        self.assertNotIn("Bo", v["now"])
        back = self.team_with(idle, {"event": "TaskCompleted", "task_id": "4", "task_subject": "tests for the parser",
                                     "teammate_name": "teammate-2"})
        bo = next(a for a in back["agents"] if a["id"] == "teammate-2")
        self.assertEqual((bo["state"], bo["doing"]), ("working", "done with tests for the parser"))

    def test_contest_and_team_pills(self):
        self.assertEqual(view_of("contest")["pill"], "Judging")
        team = view_of("team")
        self.assertEqual(team["pill"], "Working")
        self.assertEqual(team["lastTeamNote"], "Ash: parser ready for review")

    def test_band_text_while_live(self):
        v = view_of("solo")
        self.assertEqual(v["band"]["text"], "Solo · Working · Ash is changing calc.py.")


STAGE_JS = REPO / "hooks" / "panel" / "stage.js"


def stage_of(view, width):
    """stageSvg for a view, computed in node."""
    js = (f"import {{ stageSvg }} from {json.dumps(STAGE_JS.as_uri())};\n"
          f"process.stdout.write(JSON.stringify(stageSvg({json.dumps(view)}, {width})));")
    r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


def crowd(name, n, character):
    """A fixture's view with its agents cloned up to `n` of the given character (plus any others it had)."""
    v = view_of(name)
    base = next(a for a in v["agents"] if a["character"] == character)
    others = [a for a in v["agents"] if a["character"] != character]
    clones = [{**base, "id": f"{base['id']}-{k}", "name": f"{base['name']} {k}", "letter": chr(65 + k % 26)}
              for k in range(n)]
    v["agents"] = clones + others
    return v


class TestStage(unittest.TestCase):
    def assert_fits(self, out, width):
        self.assertLess(len(out["source"]), 131072)
        self.assertTrue(out["boxes"])
        for b in out["boxes"]:
            self.assertGreaterEqual(b["x"], 0, b)
            self.assertLessEqual(b["x"] + b["w"], width, b)
            self.assertGreaterEqual(b["y"], 0, b)
            self.assertLessEqual(b["y"] + b["h"], out["height"], b)

    def test_escapes_names(self):
        v = view_of("critic-pair")
        v["agents"][0]["name"] = 'A<b>&"c"'
        src = stage_of(v, 380)["source"]
        self.assertIn("A&lt;b&gt;&amp;&quot;c&quot;", src)
        self.assertNotIn("<b>", src)

    def test_stage_is_well_formed_with_control_characters(self):
        import xml.etree.ElementTree as ET
        swarm = view_of("swarm")
        swarm["queue"]["next"] = ["task\x00\x0b\ufffe one"] + swarm["queue"]["next"]
        pair = view_of("critic-pair")
        pair["agents"][0]["name"] = "Ash\x01\x1b[31m"
        pair["agents"][0]["doing"] = "x" * 30 + "\U0001F41D" * 40  # bees, cut mid-label
        for v in (swarm, pair):
            for width in (240, 380):
                ET.fromstring(stage_of(v, width)["source"])  # raises on a character XML does not allow
        src = stage_of(pair, 380)["source"]
        self.assertIn(">Ash[31m<", src)

    def assert_apart(self, out, ids):
        """The named agents' boxes (sprite, name and job) do not overlap one another."""
        boxes = [b for b in out["boxes"] if b["id"] in ids]
        self.assertEqual(len(boxes), len(ids))
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                apart = (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"] or
                         a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])
                self.assertTrue(apart, (a, b))

    def test_every_formation_is_tidy(self):
        """Every formation, at five pane widths, several sizes, and ordinary and very long text: each
        line joins the two agents it is for, no line runs over an agent or words, and no words overlap
        each other, an agent, or the edge (tests/tidy.mjs)."""
        r = subprocess.run(["node", str(REPO / "tests" / "tidy.mjs")], capture_output=True, text=True, timeout=120, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        problems = json.loads(r.stdout)
        self.assertEqual(problems, [], "\n".join(problems[:20]))

    def test_team_talks_to_its_lead_and_to_each_other(self):
        v = view_of("team")
        ids = [a["id"] for a in v["agents"]]
        lead = [w for w in v["wires"] if w["from"] == "lead"]
        self.assertEqual([w["to"] for w in lead], ids)  # every teammate reports to the lead
        peers = [(w["from"], w["to"]) for w in v["wires"] if w["from"] != "lead"]
        self.assertEqual(peers, list(zip(ids, ids[1:])))  # neighbours message each other
        for w in v["wires"]:
            self.assertTrue(w["both"])  # talk goes both ways
        src = stage_of(v, 380)["source"]
        root = ET.fromstring(src)
        words = ["".join(t.itertext()) for t in root.iter("{http://www.w3.org/2000/svg}text")]
        self.assertIn("Lead", words)
        self.assertIn("main session", words)
        self.assertIn('data-lead="main"', src)
        self.assertEqual(src.count("data-link="), len(lead) + len(peers))
        self.assertEqual(src.count("marker-start="), len(lead) + len(peers))
        live = {w["to"] for w in lead if w["isLive"]}
        self.assertEqual(live, {a["id"] for a in v["agents"] if a["state"] == "working"})

    def test_a_big_team_reaches_its_lead_without_crossing_anyone(self):
        v = crowd("team", 8, "worker")
        v["wires"] = [{"from": "lead", "to": a["id"], "label": "", "isLive": a["state"] == "working", "both": True}
                      for a in v["agents"]]
        out = stage_of(v, 380)
        boxes = [b for b in out["boxes"] if b["id"] in {a["id"] for a in v["agents"]}]
        root = ET.fromstring(out["source"])
        ns = "{http://www.w3.org/2000/svg}"
        segs = [(float(l.get("x1")), float(l.get("y1")), float(l.get("x2")), float(l.get("y2")))
                for l in root.iter(ns + "line")]
        for p in root.iter(ns + "path"):
            if p.get("data-rail") is None:
                continue
            pts = [tuple(map(float, xy.split(","))) for xy in p.get("data-points").split()]
            segs += [(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:])]
        self.assertTrue(segs)
        for x1, y1, x2, y2 in segs:  # every line is straight across or straight down
            self.assertTrue(abs(x1 - x2) < 0.2 or abs(y1 - y2) < 0.2, (x1, y1, x2, y2))
            for b in boxes:  # and none passes through an agent other than at its ends
                inside = lambda x, y: b["x"] + 1 < x < b["x"] + b["w"] - 1 and b["y"] + 1 < y < b["y"] + b["h"] - 1
                mid = ((x1 + x2) / 2, (y1 + y2) / 2)
                self.assertFalse(inside(*mid), (b["id"], x1, y1, x2, y2))

    def test_contest_lines_join_the_entrants_and_reach_the_judge(self):
        import re
        for width in (300, 380, 560):
            v = view_of("contest")
            src = stage_of(v, width)["source"]
            sprites = {m[3]: (float(m[1]), float(m[2])) for m in
                       re.findall(r'<g transform="translate\(([-\d.]+),([-\d.]+)\)"><g data-(agent|lead)="([^"]+)"', src)
                       for m in [(None, m[0], m[1], m[3])]}
            texts = re.findall(r'<text x="([-\d.]+)" y="[-\d.]+" text-anchor="start" font-size="(\d+)"([^>]*)>([^<]*)</text>', src)
            ends = max(float(x) + len(t) * int(size) * (0.62 if "font-weight" in rest else 0.57) for x, size, rest, t in texts)
            starts = [float(x) for x in re.findall(r'<line data-link="entrant-\w+ rail" x1="([-\d.]+)"', src)]
            self.assertEqual(len(starts), 3, width)
            for x in starts:  # each entrant's line starts just after the entrants' words, not across a gap
                self.assertLess(x - ends, 16, (width, x, ends))
            into = re.search(r'<line data-link="rail judge" x1="[-\d.]+" y1="[-\d.]+" x2="([-\d.]+)"', src)
            scale = float(re.search(r'data-agent="judge"[^>]*><g transform="scale\(([\d.]+)\)"', src)[1])
            painted_left = sprites["judge"][0] + 4 * scale  # the judge picture's first painted column
            self.assertLessEqual(painted_left - float(into[1]), 5, width)  # the arrow reaches the judge
            self.assertGreaterEqual(painted_left - float(into[1]), 0, width)

    def test_hub_lines_go_both_ways(self):
        src = stage_of(view_of("hub"), 380)["source"]
        self.assertEqual(src.count("marker-start="), 3)

    def test_a_big_team_keeps_everyone_apart(self):
        for n in (3, 5, 8):
            v = crowd("team", n, "worker")
            for width in (320, 560):
                with self.subTest(n=n, width=width):
                    out = stage_of(v, width)
                    self.assert_fits(out, width)
                    self.assert_apart(out, {a["id"] for a in v["agents"]})

    def test_hub_folders_sit_under_their_helper_not_on_the_lines(self):
        v = view_of("hub")
        root = ET.fromstring(stage_of(v, 560)["source"])
        texts = {"".join(t.itertext()): t for t in root.iter("{http://www.w3.org/2000/svg}text")}
        for a in v["agents"]:
            name = next(t for k, t in texts.items() if k == a["name"])
            folder = next(t for k, t in texts.items() if k.startswith("in area"))
            self.assertIsNotNone(folder)
        for k in range(3):
            name = texts[v["agents"][k]["name"]]
            folder = texts[f"in area{k}/"]
            self.assertEqual(folder.get("x"), name.get("x"))  # centred under the helper
            self.assertGreater(float(folder.get("y")), float(name.get("y")))
        out = stage_of(crowd("hub", 6, "worker"), 560)
        self.assert_apart(out, {b["id"] for b in out["boxes"] if b["id"] != "lead"})

    def test_contest_sits_in_the_middle_and_the_judge_job_is_whole(self):
        v = view_of("contest")
        out = stage_of(v, 560)
        entrant = next(b for b in out["boxes"] if b["id"] == v["agents"][0]["id"])
        judge = next(b for b in out["boxes"] if b["id"] == v["agents"][-1]["id"])
        left, right = entrant["x"], 560 - (judge["x"] + judge["w"])
        self.assertLess(abs(left - right), 60)  # balanced, not pressed to one side
        self.assertIn("comparing the entries<", out["source"])

    def test_working_helpers_say_their_part_not_doing_the_task(self):
        v = view_of("hub")
        working = [a for a in v["agents"] if a["state"] == "working"]
        self.assertTrue(working)
        for a in working:
            self.assertTrue(a["doing"].startswith("part helper-"), a["doing"])

    def test_fits_a_big_swarm(self):
        self.assert_fits(stage_of(crowd("swarm", 8, "bee"), 240), 240)

    def test_fits_the_largest_swarms(self):
        for n in (24, 50):
            for width in (240, 560):
                out = stage_of(crowd("swarm", n, "bee"), width)
                self.assert_fits(out, width)
                self.assertIn(f"+{n - 12} more", out["source"])  # 12 bees drawn, the rest counted
                self.assertEqual(sum(1 for b in out["boxes"] if b["id"] not in ("queue", "hive")), 12)

    def test_a_big_swarm_draws_its_working_bees(self):
        v = crowd("swarm", 30, "bee")
        for k, a in enumerate(v["agents"]):
            a["state"] = "working" if k >= 25 else "done"
        out = stage_of(v, 560)
        drawn = {b["id"] for b in out["boxes"]}
        for a in v["agents"][25:]:
            self.assertIn(a["id"], drawn)
        self.assertIn("+18 more (18 done)", out["source"])

    def test_fits_a_big_contest(self):
        self.assert_fits(stage_of(crowd("contest", 5, "entrant"), 240), 240)

    def test_every_layout_fits_wide_and_narrow(self):
        for name in ("solo", "critic-pair", "contest", "hub", "team", "swarm"):
            for width in (240, 380, 900):
                with self.subTest(name=name, width=width):
                    self.assert_fits(stage_of(view_of(name), width), width)

    def test_reduced_motion_in_every_layout(self):
        for name in ("solo", "critic-pair", "contest", "hub", "team", "swarm"):
            with self.subTest(name):
                self.assertIn("prefers-reduced-motion", stage_of(view_of(name), 380)["source"])

    def test_each_layout_draws_each_agent_once(self):
        for name in ("solo", "critic-pair", "contest", "hub", "team", "swarm"):
            with self.subTest(name):
                v = view_of(name)
                src = stage_of(v, 380)["source"]
                for a in v["agents"]:
                    self.assertEqual(src.count(f'data-agent="{a["id"]}"'), 1, a["id"])

    def test_swarm_lines_are_tidy_rails_into_one_arrow(self):
        for n, rows in ((3, 1), (8, 2)):
            v = crowd("swarm", n, "bee")
            for k, a in enumerate(v["agents"]):
                a["state"] = "working" if k == 0 else "waiting"
            v["wires"] = [{"from": a["id"], "to": "hive", "label": "", "isLive": a["state"] == "working"} for a in v["agents"]]
            src = stage_of(v, 380)["source"]
            self.assertEqual(src.count("data-rail="), rows + 1, n)  # a rail above each row, and the trunk
            self.assertEqual(src.count("marker-end="), 1, n)  # a single arrow into the hive
            self.assertEqual(src.count("<line"), n, n)  # one short drop from each bee to its rail
            self.assertRegex(src, r'data-rail="0"[^>]*class="f"')  # the first row has a working bee, so it flows
            if rows == 2:
                self.assertNotRegex(src, r'data-rail="1"[^>]*class="f"')  # the second row only waits

    def test_working_agents_bob_and_live_wires_flow(self):
        v = view_of("critic-pair", upto=22, live_patch={"state": "active", "agents": [
            {**a, "state": {"builder": "done", "critic": "working"}[a["id"]]}
            for a in json.loads((FIXTURES / "critic-pair" / "run.json").read_text(encoding="utf-8"))["agents"]]})
        out = stage_of(v, 380)
        self.assertIn('data-agent="critic" class="w"', out["source"])
        self.assertIn('class="f"', out["source"])
        self.assertEqual(out["alt"], "Critic pair: Bo is checking the fix.")


CARDS_JS = REPO / "hooks" / "panel" / "cards.js"
MID_RUN = {"state": "active", "agents": [{**a, "state": {"builder": "done", "critic": "working"}[a["id"]]} for a in
                                         json.loads((FIXTURES / "critic-pair" / "run.json").read_text(encoding="utf-8"))["agents"]]}


def cards_of(view, width, time="1m 32s", open_ids=(), now=0):
    """cardsSvg for a view, computed in node; `agents` comes back joined, `cards` as the list."""
    js = (f"import {{ cardsSvg }} from {json.dumps(CARDS_JS.as_uri())};\n"
          f"process.stdout.write(JSON.stringify(cardsSvg({json.dumps(view)}, {width}, {json.dumps(time)}, "
          f"{json.dumps(list(open_ids))}, {json.dumps(now)})));")
    r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=20, encoding="utf-8")
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    out = json.loads(r.stdout)
    out["cards"] = out["agents"]
    out["agents"] = {"source": "".join(c["source"] for c in out["cards"]),
                     "height": sum(c["height"] for c in out["cards"]),
                     "alt": "; ".join(c["alt"] for c in out["cards"])}
    return out


def svg_text(src):
    import xml.etree.ElementTree as ET
    root = ET.fromstring("<all>" + src + "</all>")  # one or more drawings
    return " ".join("".join(t.itertext()) for t in root.iter("{http://www.w3.org/2000/svg}text"))


class TestAgentIds(unittest.TestCase):
    """The panel says which agent is which by ID, and never shows a guessed name as certain."""
    GUESS = {**MID_RUN, "id": "r1", "agent_map": {"cc-old": "critic", "cc-b": "critic"}, "unsure": {}, "guessed": {"cc-b": 1}}

    NAME = "Bo"

    def row(self, patch, name="critic"):
        v = view_of("critic-pair", upto=22, live_patch=patch)
        return v, next(a for a in v["agents"] if a["id"] == name)

    def test_row_has_both_ids(self):
        _, row = self.row({**self.GUESS, "guessed": {}})
        self.assertEqual(row["fullId"], "r1/critic")
        self.assertEqual(row["toolId"], "cc-b")  # the one that works now, not an earlier round's
        self.assertNotIn("isGuess", row)
        self.assertEqual(row["name"], self.NAME)

    def test_no_id_from_the_tool(self):
        _, row = self.row({**self.GUESS, "agent_map": {}})
        self.assertEqual(row["toolId"], "")
        self.assertNotIn("isGuess", row)

    def test_a_guess_is_marked_wherever_the_name_shows(self):
        for patch in (self.GUESS, {**self.GUESS, "guessed": {}, "unsure": {"cc-b": {"seen": []}}}):
            v, row = self.row(patch)
            self.assertEqual(row["name"], self.NAME + "?")
            self.assertTrue(row["isGuess"])
            self.assertIn(self.NAME + "?", v["now"])
            self.assertIn(self.NAME + "?", v["band"]["text"])
            self.assertIn(self.NAME + "?", svg_text(stage_of(v, 380)["source"]))

    def test_card_shows_the_id_without_a_click(self):
        v, _ = self.row(self.GUESS)
        critic = cards_of(v, 380)["cards"][1]
        words = svg_text(critic["source"])
        self.assertIn("r1/critic", words)
        self.assertIn("name not confirmed yet", words)
        self.assertIn("r1/critic", critic["alt"])
        self.assertIn("name not confirmed yet", critic["alt"])
        sure, _ = self.row({**self.GUESS, "guessed": {}})
        self.assertNotIn("not confirmed", cards_of(sure, 380)["cards"][1]["source"])
        long = {**v, "agents": [{**a, "fullId": "20270101-022648-" + "x" * 60 + "/" + a["id"]} for a in v["agents"]]}
        self.assertIn("/critic", svg_text(cards_of(long, 240)["cards"][1]["source"]))  # the end tells them apart

    def test_details_show_the_id_from_the_tool(self):
        v, _ = self.row(self.GUESS)
        words = svg_text(cards_of(v, 380, open_ids=["critic"])["cards"][1]["source"])
        self.assertIn("cc-b (a guess)", words)

    def test_details_never_cut_an_id(self):
        v, _ = self.row(self.GUESS)
        v["agents"][1].update(fullId="20270101-022648-critic-pair/critic", toolId="a3d6348d3e6de89b2")
        words = svg_text(cards_of(v, 240, open_ids=["critic"])["cards"][1]["source"]).replace(" ", "")
        self.assertIn("20270101-022648-critic-pair/criticFrom", words)
        self.assertIn("a3d6348d3e6de89b2", words)

    def test_big_crowd_keeps_ids_in_the_details(self):
        v = crowd("swarm", 8, "bee")
        for a in v["agents"]:
            a.update(fullId="r1/" + a["id"], toolId="cc-" + a["id"])
        closed, opened = cards_of(v, 380), cards_of(v, 380, open_ids=["worker-1-0"])
        self.assertNotIn("r1/worker-1-0", svg_text(closed["agents"]["source"]))
        self.assertIn("r1/worker-1-0", svg_text(opened["cards"][0]["source"]))
        self.assertIn("r1/worker-1-0", closed["cards"][0]["alt"])


class TestCards(unittest.TestCase):
    FIXTURES = ("critic-pair", "solo", "contest", "hub", "team", "swarm")

    def test_header_boxes_fit_the_formation(self):
        swarm = svg_text(cards_of(view_of("swarm"), 380)["header"]["source"])
        self.assertIn("Jobs done", swarm)
        self.assertIn("9 of 14", swarm)
        self.assertIn("1m 32s", swarm)
        pair = svg_text(cards_of(view_of("critic-pair", upto=22, live_patch=MID_RUN), 380)["header"]["source"])
        self.assertIn("Round", pair)
        self.assertIn("1 of 3", pair)
        self.assertIn("Working", pair)
        self.assertIn("1 of 2", pair)

    def test_a_card_per_agent_and_lines_for_a_big_swarm(self):
        pair = cards_of(view_of("critic-pair"), 380)["agents"]["source"]
        self.assertEqual(pair.count("data-card="), 2)
        self.assertEqual(pair.count("data-line="), 0)
        big = cards_of(crowd("swarm", 8, "bee"), 380)["agents"]["source"]
        self.assertEqual(big.count("data-line="), 8)
        self.assertEqual(big.count("data-card="), 0)

    def test_finished_agents_do_not_repeat_themselves(self):
        text = svg_text(cards_of(view_of("swarm"), 380)["agents"]["source"])
        self.assertNotIn("done · done", text)
        self.assertNotIn("done · haiku · done", text)
        self.assertEqual(text.count("Worker 1"), 1)

    def test_checks_list_one_line_per_check(self):
        v = view_of("critic-pair")
        out = cards_of(v, 380)["checks"]
        self.assertEqual(out["source"].count("data-check="), len(v["chips"]))
        self.assertIn("Checks", svg_text(out["source"]))

    def test_checks_are_shown_in_full(self):
        import re
        v = view_of("critic-pair")
        v["chips"] = [
            {"text": "Tests passed", "tone": "ok", "sub": "2 runs passed, 1 failed on purpose"},
            {"text": "1 claim had no proof", "tone": "warn", "sub": "",
             "more": "Unsupported means nothing recorded proves it, not that it's false."},
            {"text": "Your main branch untouched", "tone": "ok",
             "sub": "work is on formation/20261213-132329-solo-with-a-long-name"},
        ]
        for width in (240, 300, 380):
            src = cards_of(v, width)["checks"]["source"]
            self.assertNotIn("…", src, width)
            groups = re.findall(r'<g data-check="\d+">(.*?)</g>', src)
            words = [" ".join(re.sub(r"<[^>]+>", " ", g).split()) for g in groups]
            self.assertEqual(len(words), 3)
            self.assertIn("2 runs passed, 1 failed on purpose", words[0])
            self.assertIn("not that it's false.", words[1].replace("&#39;", "'"))
            self.assertIn("formation/20261213-132329-solo-with-a-long-name", words[2].replace(" ", ""))
            for x, size, t in re.findall(r'<text x="([\d.]+)"[^>]*font-size="(\d+)"[^>]*>(?:<tspan[^>]*>)?([^<]*)', src):
                self.assertLessEqual(float(x) + len(t) * int(size) * 0.56, width + 0.5, (width, t))

    def test_every_formation_is_well_formed_and_fits(self):
        for name in self.FIXTURES:
            for width in (240, 380, 900):
                out = cards_of(view_of(name), width)
                for part in ["header", "checks"] + out["cards"]:
                    part = out[part] if isinstance(part, str) else part
                    if part is None:
                        continue
                    src = part["source"]
                    svg_text(src)  # parses
                    self.assertLess(len(src), 131072)
                    self.assertGreater(part["height"], 0)
                    self.assertTrue(part["alt"])
                    self.assertIn(f'viewBox="0 0 {width} ', src)
                    self.assertNotRegex(src.lower(), r"token|cost|\$", name)

    def test_light_dark_and_reduced_motion(self):
        out = cards_of(view_of("critic-pair", upto=22, live_patch=MID_RUN), 380)
        for part in ("header", "agents", "checks"):
            self.assertIn("prefers-color-scheme: dark", out[part]["source"])
            self.assertIn("prefers-reduced-motion: reduce", out[part]["source"])

    def test_each_agent_is_its_own_drawing_with_an_arrow(self):
        v = view_of("critic-pair")
        out = cards_of(v, 380, open_ids=["critic"])
        self.assertEqual([c["id"] for c in out["cards"]], ["builder", "critic"])
        builder, critic = out["cards"]
        self.assertIn('data-open="0"', builder["source"])
        self.assertIn('data-open="1"', critic["source"])
        self.assertIn('data-arrow=', builder["source"])
        big = cards_of(crowd("swarm", 8, "bee"), 380, open_ids=["worker-1-0"])
        self.assertEqual(len(big["cards"]), 8)
        self.assertIn('data-open="1"', big["cards"][0]["source"])
        self.assertIn('data-arrow=', big["cards"][0]["source"])

    def test_open_card_draws_its_details_lined_up_with_the_name(self):
        v = view_of("critic-pair")
        v["details"]["builder"]["task"] = "word " * 80  # long: wraps, never runs past the edge
        for width in (300, 560):
            out = cards_of(v, width, open_ids=["builder"], now=v["details"]["builder"]["steps"][-1]["ts"] + 30)
            card, closed = out["cards"]
            self.assertEqual(closed["height"], 70)
            self.assertGreater(card["height"], 150)
            root = ET.fromstring(card["source"])
            ns = "{http://www.w3.org/2000/svg}"
            texts = list(root.iter(ns + "text"))
            name_x = texts[0].get("x")
            det = root.find(f".//{ns}g[@data-details]")
            self.assertIsNotNone(det)
            words = ["".join(t.itertext()) for t in det.iter(ns + "text")]
            for label in ("Task", "Recent steps", "Files changed"):
                self.assertIn(label, words)
            for t in det.iter(ns + "text"):
                if t.get("text-anchor") != "end":
                    self.assertEqual(t.get("x"), name_x, "".join(t.itertext()))  # one left edge
            task_lines = [w for w in words if w.startswith("word")]
            self.assertGreater(len(task_lines), 1)
            self.assertLessEqual(len(task_lines), 4)
            for w in task_lines:
                self.assertLessEqual(len(w) * 12 * 0.56, width - 40)
            self.assertIn("Ran the tests", " ".join(words))
            self.assertIn("just now", words)  # to the minute, so the drawing holds still between steps
            self.assertIn("tests/test_median.py", words)
            self.assertIn("Task: ", card["alt"])  # the details are in what a reader hears too
        older = cards_of(v, 380, open_ids=["builder"], now=v["details"]["builder"]["steps"][-1]["ts"] + 150)
        self.assertIn("2m ago", svg_text(older["cards"][0]["source"]))
        big = crowd("swarm", 8, "bee")
        big["details"] = {a["id"]: {"task": "Job: fix lint db/", "steps": [], "files": []} for a in big["agents"]}
        out = cards_of(big, 380, open_ids=["worker-1-0", "worker-1-1"])
        self.assertEqual(sum(1 for c in out["cards"] if "data-details" in c["source"]), 2)
        self.assertIn("No steps yet", svg_text(out["cards"][0]["source"]))

    def test_each_picture_gets_whole_rows_never_fewer_than_it_needs(self):
        js = (f"import {{ rowsFor }} from {json.dumps(CARDS_JS.as_uri())};\n"
              "process.stdout.write(JSON.stringify([92, 200, 187, 86, 56, 1].map(rowsFor)));")
        r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, timeout=30, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        for h, n in zip([92, 200, 187, 86, 56, 1], rows):
            self.assertGreaterEqual(n * 18.6, h)  # the box holds the whole picture at the app's row size
            self.assertLess((n - 1) * 18.5, h)  # and is no more than a row too tall
        # The recorded Hub with three helpers open: the app counted 49 rows; it needs about 54 + 3 gaps.
        self.assertGreaterEqual(sum(rowsFor := rows[:3] + [rows[2], rows[2], rows[3]]), 54)

    def test_inherit_is_not_shown_as_a_model(self):
        v = view_of("solo")
        self.assertEqual(v["agents"][0]["model"], "inherit")
        self.assertNotIn("inherit", svg_text(stage_of(v, 380)["source"]))
        self.assertNotIn("inherit", svg_text(cards_of(v, 380)["agents"]["source"]))

    def test_big_swarm_lines_give_the_job_the_room(self):
        v = crowd("swarm", 8, "bee")
        for a in v["agents"]:
            a["state"], a["doing"] = "working", "task 10: fixing lint in packages/api"
        self.assertIn("task 10: fixing lint in packages", svg_text(cards_of(v, 380)["agents"]["source"]))

    def test_escapes_names_and_control_characters(self):
        v = view_of("critic-pair")
        v["agents"][0]["name"] = 'A<b>&"c"\x01'
        src = cards_of(v, 380)["agents"]["source"]
        svg_text(src)
        self.assertIn("A&lt;b&gt;&amp;&quot;c&quot;", src)


class TestPanelModule(unittest.TestCase):
    PANEL = REPO / "hooks" / "panel"

    def test_panel_only_reads_run_files(self):
        """PRIVACY.md says the panel reads only the run files and sends nothing anywhere."""
        src = "".join(p.read_text(encoding="utf-8") for p in sorted(self.PANEL.glob("*.ts*")) if ".test." not in p.name)
        src += "".join(p.read_text(encoding="utf-8") for p in sorted(self.PANEL.glob("*.js")))
        for bad in ("$.http", "$.network", "$.model", "$.process", "$.fs.write", "$.fs.remove", "$.fs.rename",
                    "$.fs.copy", "$.session.append", "fetch(", "import("):
            self.assertNotIn(bad, src, bad)
        reads = sorted(set(re.findall(r"(?:readText|readEvents|statOf)\(\$, ([^)]*)\)", src)))
        # The run files, plus the project's .git (a file in a worktree) and git index, which say whether
        # git tracks .formations (the plugin then ignores that run, as its own hooks do).
        self.assertEqual(reads, ["`${dir}${sep}active`", "dotGit", "eventsPath", "index", "path", "runPath"])
        self.assertIn("const runPath = [dir, 'runs', rid, 'run.json'].join(sep)", src)
        self.assertIn("const eventsPath = [dir, 'runs', rid, 'events.jsonl'].join(sep)", src)
        self.assertIn("const dir = folder + sep + '.formations'", src)
        self.assertIn("const dotGit = root + sep + '.git'", src)
        self.assertIn("const index = gitDir + sepOf(gitDir) + 'index'", src)
        self.assertIn("if (!RUN_ID.test(rid) || !dir)", src)  # a run id is checked before it is put in a path

    def test_manifest_names_the_contract(self):
        manifest = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["types"], "./types/index.d.ts")
        contract = (REPO / "types" / "index.d.ts").read_text(encoding="utf-8")
        self.assertNotRegex(contract, r"(?m)^\s*import ")


if __name__ == "__main__":
    unittest.main()
