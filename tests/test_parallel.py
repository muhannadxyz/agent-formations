"""Hub, Team and Swarm: file areas, the queue, the agent-teams fallback and the hook guards."""
import json
import os
import unittest
from unittest import mock

from helpers import ProjectCase, init_repo, run_cli

import fm
from test_hook import HookCase


def write_json(project, name, obj):
    p = project / name
    p.write_text(json.dumps(obj), encoding="utf-8")
    return str(p)


class TestBuiltIns(ProjectCase):
    def test_new_formations_valid(self):
        for name in ("hub", "team", "swarm"):
            f = fm.load_formation(name, self.project)
            self.assertEqual(fm.validate(f), [], name)
        self.assertEqual(fm.load_formation("team", self.project)["needs"], "agent-teams")
        self.assertTrue(fm.load_formation("swarm", self.project)["queue"])
        names = [x["name"] for x in fm.list_formations(self.project)]
        self.assertEqual(names, ["board", "chain-of-command", "check-up", "contest", "council", "critic-pair",
                                 "factory-line", "fan-out", "fan-out-merged",
                                 "hub", "red-vs-blue", "relay", "scout", "solo", "swarm", "team", "watcher"])

    def test_agent_names(self):
        for name, ids in (("hub", ["helper-1", "helper-2", "helper-3"]),
                          ("team", ["teammate-1", "teammate-2", "teammate-3"]),
                          ("swarm", [f"worker-{k}" for k in range(1, 25)])):
            f = fm.load_formation(name, self.project)
            self.assertEqual([a["id"] for a in fm.assign_names(f, None, False)], ids)

    def test_swarm_workers_use_haiku(self):
        plan = fm.make_plan(fm.load_formation("swarm", self.project), session_model="opus")
        self.assertEqual({a["model"] for a in plan["agents"]}, {"haiku"})

    def test_bad_needs_and_queue(self):
        f = fm.load_formation("hub", self.project)
        f["needs"] = "magic"
        self.assertTrue(any("needs" in p for p in fm.validate(f)))
        f = fm.load_formation("solo", self.project)
        f["queue"] = True
        self.assertTrue(any("queue = true needs engine" in p for p in fm.validate(f)))
        f["queue"] = "yes"
        self.assertTrue(any("queue must be true or false" in p for p in fm.validate(f)))


class TestTeamFallback(ProjectCase):
    def test_team_runs_as_hub_when_agent_teams_off(self):
        with mock.patch.dict(os.environ, {fm.TEAMS_ENV: ""}):
            rid = fm.start_run(self.project, "team", "t", "person", "", None, None, None)
        run = fm.load_run(self.project, rid)
        self.assertEqual(run["formation"], "hub")
        self.assertTrue(run["warnings"][0].startswith("team needs Claude Code's agent teams"))
        self.assertEqual([a["id"] for a in run["agents"]], ["helper-1", "helper-2", "helper-3"])

    def test_team_runs_when_agent_teams_on(self):
        with mock.patch.dict(os.environ, {fm.TEAMS_ENV: "1"}):
            rid = fm.start_run(self.project, "team", "t", "person", "", None, None, None)
        run = fm.load_run(self.project, rid)
        self.assertEqual(run["formation"], "team")
        self.assertEqual(run["needs"], "agent-teams")

    def test_plan_says_so(self):
        env = dict(os.environ)
        env.pop(fm.TEAMS_ENV, None)
        with mock.patch.dict(os.environ, env, clear=True):
            r = run_cli(self.project, "plan", "team")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("it would run as hub", r.stderr)
        self.assertIn("Formation: hub", r.stdout)

    def test_list_marks_team_when_agent_teams_off(self):
        env = dict(os.environ)
        env.pop(fm.TEAMS_ENV, None)
        with mock.patch.dict(os.environ, env, clear=True):
            r = run_cli(self.project, "list")
        self.assertEqual(r.returncode, 0, r.stderr)
        team = [line for line in r.stdout.splitlines() if line.startswith("team ")]
        self.assertEqual(len(team), 1, r.stdout)
        self.assertIn("(agent teams are off, so it runs as hub)", team[0])
        hub = [line for line in r.stdout.splitlines() if line.startswith("hub ")]
        self.assertNotIn("agent teams", hub[0])

    def test_list_plain_when_agent_teams_on(self):
        with mock.patch.dict(os.environ, {fm.TEAMS_ENV: "1"}):
            r = run_cli(self.project, "list")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("agent teams are off", r.stdout)


class TestAreas(ProjectCase):
    def setUp(self):
        super().setUp()
        fm.start_run(self.project, "hub", "t", "person", "", None, None, None)

    def test_assign_ok(self):
        out = fm.assign_parts(self.project, [
            {"agent": "helper-1", "task": "parser", "files": ["src/parse.py", "tests/test_parse.py"]},
            {"agent": "helper-2", "task": "cli", "files": ["src/cli/"]}])
        self.assertEqual(out["helper-2"]["files"], ["src/cli/"])
        self.assertEqual(fm.load_run(self.project)["parts"], out)

    def test_overlap_refused(self):
        for a, b in ((["src/a.py"], ["src/a.py"]), (["src/"], ["src/a.py"]), (["src/a.py"], ["./src/a.py"]),
                     (["src/x/"], ["src/x/y/"])):
            with self.assertRaises(fm.FormationError) as cm:
                fm.assign_parts(self.project, [{"agent": "helper-1", "task": "a", "files": a},
                                               {"agent": "helper-2", "task": "b", "files": b}])
            self.assertIn("Parallel work on the same files is refused", str(cm.exception))
        # near names are not overlaps
        fm.assign_parts(self.project, [{"agent": "helper-1", "task": "a", "files": ["src/a.py"]},
                                       {"agent": "helper-2", "task": "b", "files": ["src/a.pyc", "src/ab/"]}])

    def test_bad_parts(self):
        bad = [
            [{"agent": "nobody", "task": "a", "files": ["a.py"]}],
            [{"agent": "helper-1", "task": "", "files": ["a.py"]}],
            [{"agent": "helper-1", "task": "a", "files": []}],
            [{"agent": "helper-1", "task": "a", "files": ["../outside.py"]}],
            [{"agent": "helper-1", "task": "a", "files": ["/etc/passwd"]}],
            [{"agent": "helper-1", "task": "a", "files": [".formations/runs/x"]}],
            [{"agent": "helper-1", "task": "a", "files": ["a.py"]}, {"agent": "helper-1", "task": "b", "files": ["b.py"]}],
            "not a list",
        ]
        for parts in bad:
            with self.assertRaises(fm.FormationError, msg=parts):
                fm.assign_parts(self.project, parts)
        self.assertNotIn("parts", fm.load_run(self.project))

    def test_cli(self):
        path = write_json(self.project, "parts.json",
                          [{"agent": "helper-1", "task": "a", "files": ["a.py"]}])
        r = run_cli(self.project, "assign", path)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("helper-1: a.py - a", r.stdout)


class TestQueue(ProjectCase):
    def setUp(self):
        super().setUp()
        fm.start_run(self.project, "swarm", "t", "person", "", None, None, None)

    def test_starts_empty(self):
        run = fm.load_run(self.project)
        self.assertEqual(run["queue"], [])
        self.assertEqual(run["owners"], {})

    def test_owners_keep_workers_apart(self):
        fm.queue_add(self.project, [{"task": "a1", "files": ["a.py"]}, {"task": "a2", "files": ["a.py"]},
                                    {"task": "b", "files": ["b.py"]}, {"task": "dir", "files": ["pkg/"]},
                                    {"task": "in dir", "files": ["pkg/m.py"]}])
        self.assertEqual(fm.queue_next(self.project, "worker-1")["id"], "q1")
        self.assertEqual(fm.queue_next(self.project, "worker-1")["id"], "q1")  # holds it until done
        self.assertEqual(fm.queue_next(self.project, "worker-2")["id"], "q3")  # q2 is worker-1's file
        self.assertEqual(fm.queue_next(self.project, "worker-3")["id"], "q4")
        self.assertIsNone(fm.queue_next(self.project, "worker-4"))           # q2 and q5 belong to others
        fm.queue_done(self.project, "worker-1", "q1")
        self.assertEqual(fm.queue_next(self.project, "worker-1")["id"], "q2")
        fm.queue_done(self.project, "worker-3", "q4", failed=True, note="no idea")
        self.assertEqual(fm.queue_next(self.project, "worker-3")["id"], "q5")  # still owns pkg/
        self.assertEqual(fm.queue_counts(fm.load_run(self.project)),
                         {"open": 0, "taken": 3, "done": 1, "failed": 1})

    def test_done_only_by_holder(self):
        fm.queue_add(self.project, [{"task": "a", "files": ["a.py"]}])
        with self.assertRaises(fm.FormationError):
            fm.queue_done(self.project, "worker-1", "q1")  # not taken
        fm.queue_next(self.project, "worker-1")
        with self.assertRaises(fm.FormationError):
            fm.queue_done(self.project, "worker-2", "q1")
        with self.assertRaises(fm.FormationError):
            fm.queue_done(self.project, "worker-1", "q9")

    def test_release_and_merged(self):
        fm.queue_add(self.project, [{"task": "a", "files": ["a.py"]}, {"task": "a2", "files": ["a.py"]}])
        fm.queue_next(self.project, "worker-1")
        self.assertEqual(fm.queue_release(self.project, "worker-1"), ["q1"])
        self.assertIsNone(fm.queue_next(self.project, "worker-2"))  # worker-1 still owns a.py
        self.assertEqual(fm.queue_merged(self.project), 2)
        self.assertEqual(fm.queue_next(self.project, "worker-2")["id"], "q1")

    def test_bad_tasks(self):
        for tasks in ([{"task": "a"}], [{"files": ["a.py"]}], [{"task": "a", "files": ["../a.py"]}], {}):
            with self.assertRaises(fm.FormationError):
                fm.queue_add(self.project, tasks)
        with self.assertRaises(fm.FormationError):
            fm.queue_next(self.project, "nobody")

    def test_no_queue_on_other_formations(self):
        fm.stop_run(self.project, "stopped")
        fm.start_run(self.project, "hub", "t", "person", "", None, None, None)
        with self.assertRaises(fm.FormationError) as cm:
            fm.queue_next(self.project, "helper-1")
        self.assertIn("no task queue", str(cm.exception))

    def test_cli(self):
        path = write_json(self.project, "tasks.json", [{"task": "fix a", "files": ["a.py"]}])
        self.assertEqual(run_cli(self.project, "queue", "add", path).returncode, 0)
        r = run_cli(self.project, "queue", "next", "worker-2")
        self.assertIn("task q1: fix a", r.stdout)
        self.assertIn("files: a.py", r.stdout)
        self.assertIn("empty", run_cli(self.project, "queue", "next", "worker-1").stdout)
        self.assertEqual(run_cli(self.project, "queue", "done", "worker-2", "q1").returncode, 0)
        self.assertIn("done 1", run_cli(self.project, "queue", "status").stdout)
        r = run_cli(self.project, "queue", "done", "worker-2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Fix:", r.stderr)


class TestWorkerWorktrees(ProjectCase):
    def test_hub_helpers_get_worktrees(self):
        init_repo(self.project)
        rid = fm.start_run(self.project, "hub", "t", "person", "", None, None, None)
        made = fm.make_worktrees(self.project, rid, 3)
        self.assertEqual([w["id"] for w in made], ["helper-1", "helper-2", "helper-3"])
        for w in made:
            self.assertTrue((self.project / ".formations" / "worktrees" / rid / w["id"] / "app.py").exists())


class TestParallelHook(HookCase):
    def setUp(self):
        super().setUp()
        init_repo(self.project, {"a.py": "a\n", "b.py": "b\n", "tests/test_a.py": "t\n"})

    def _hub(self):
        rid = self.start("hub")
        fm.make_worktrees(self.project, rid, 2)
        fm.assign_parts(self.project, [{"agent": "helper-1", "task": "a", "files": ["a.py", "tests/test_new.py"]},
                                       {"agent": "helper-2", "task": "b", "files": ["b.py"]}])
        return self.project / ".formations" / "worktrees" / rid

    def edit(self, path, cwd, agent="h1"):
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": "Edit", "agent_id": agent,
                          "agent_type": "formations:worker", "cwd": str(cwd),
                          "tool_input": {"file_path": str(path), "new_string": "x"}})

    def test_own_part_allowed_others_denied(self):
        wt = self._hub()
        self.assertFalse(self.denied(self.edit(wt / "helper-1" / "a.py", wt / "helper-1")))
        self.assertFalse(self.denied(self.edit(wt / "helper-1" / "tests" / "test_new.py", wt / "helper-1")))
        self.assertTrue(self.denied(self.edit(wt / "helper-1" / "b.py", wt / "helper-1")))       # not its part
        self.assertTrue(self.denied(self.edit(wt / "helper-2" / "b.py", wt / "helper-1")))       # other's copy
        self.assertTrue(self.denied(self.edit(self.project / "a.py", wt / "helper-1")))          # main checkout
        self.assertTrue(self.denied(self.edit(self.project / "a.py", self.project)))             # sub-agent, no copy
        reasons = [e["data"]["reason"] for e in fm.read_events(self.project) if e["kind"] == "denied"]
        self.assertEqual(len(reasons), 4)
        self.assertTrue(any("outside your part" in r for r in reasons))

    def test_existing_tests_still_locked_in_copies(self):
        wt = self._hub()
        fm.assign_parts(self.project, [{"agent": "helper-1", "task": "a", "files": ["a.py", "tests/"]}])
        self.assertTrue(self.denied(self.edit(wt / "helper-1" / "tests" / "test_a.py", wt / "helper-1")))

    def test_main_session_not_limited(self):
        self._hub()
        r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Edit",
                       "tool_input": {"file_path": str(self.project / "a.py"), "new_string": "x"}})
        self.assertFalse(self.denied(r))

    def test_swarm_edits_only_held_files(self):
        rid = self.start("swarm")
        fm.make_worktrees(self.project, rid, 2)
        wt = self.project / ".formations" / "worktrees" / rid
        fm.queue_add(self.project, [{"task": "a", "files": ["a.py"]}, {"task": "b", "files": ["b.py"]}])
        self.assertTrue(self.denied(self.edit(wt / "worker-1" / "a.py", wt / "worker-1")))  # holds nothing yet
        fm.queue_next(self.project, "worker-1")
        self.assertFalse(self.denied(self.edit(wt / "worker-1" / "a.py", wt / "worker-1")))
        self.assertTrue(self.denied(self.edit(wt / "worker-1" / "b.py", wt / "worker-1")))
        fm.queue_done(self.project, "worker-1", "q1")
        self.assertTrue(self.denied(self.edit(wt / "worker-1" / "a.py", wt / "worker-1")))  # task finished

    def test_team_events_recorded(self):
        with mock.patch.dict(os.environ, {fm.TEAMS_ENV: "1"}):
            self.start("team")
        for ev in ("TaskCreated", "TaskCompleted"):
            self.hook({"hook_event_name": ev, "task_id": "7", "task_subject": "parser",
                       "teammate_name": "teammate-2"})
        self.hook({"hook_event_name": "TeammateIdle", "teammate_name": "teammate-1"})
        got = [(e["data"]["event"], e["data"].get("task_subject")) for e in fm.read_events(self.project)
               if e["kind"] == "team"]
        self.assertEqual(got, [("TaskCreated", "parser"), ("TaskCompleted", "parser"), ("TeammateIdle", None)])


class TestSpawnMatching(HookCase):
    """The main session's Agent calls tell identical parallel agents apart at start-up."""
    WORKER = "formations:worker"

    def setUp(self):
        super().setUp()
        init_repo(self.project, {"a.py": "a\n", "b.py": "b\n"})
        self.tr = self.project / "cc" / "s1.jsonl"

    def spawn(self, tid, desc, prompt="Do the task."):
        r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": tid,
                       "tool_input": {"description": desc, "prompt": prompt, "subagent_type": self.WORKER}})
        self.assertFalse(self.denied(r))  # never blocked

    def begin(self, cc, meta_tid=None):
        if meta_tid:
            d = self.tr.parent / "s1" / "subagents"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"agent-{cc}.meta.json").write_text(json.dumps(
                {"agentType": self.WORKER, "description": "x", "toolUseId": meta_tid, "spawnDepth": 1}), encoding="utf-8")
        self.hook({"hook_event_name": "SubagentStart", "agent_id": cc, "agent_type": self.WORKER,
                   "transcript_path": str(self.tr)})

    def run_state(self):
        run = fm.load_run(self.project)
        return run.get("agent_map", {}), run.get("unsure") or {}

    def test_description_maps_parallel_workers_exactly(self):
        self.start("swarm")
        for tid, cc, aid in (("t1", "A", "worker-3"), ("t2", "B", "Worker-1"), ("t3", "C", "worker-2")):
            self.spawn(tid, aid)  # each call is followed by its start, as Claude Code does
            self.begin(cc)
        amap, unsure = self.run_state()
        self.assertEqual(amap, {"A": "worker-3", "B": "worker-1", "C": "worker-2"})
        self.assertEqual(unsure, {})
        self.assertEqual(fm.load_run(self.project).get("spawns"), [])

    def test_teammates_whose_start_call_returns_first(self):
        """Agent teams: the lead's Agent call returns as soon as the teammate is spawned, so its
        PostToolUse comes before the teammate's SubagentStart, whose agent type is the teammate's name."""
        with mock.patch.dict(os.environ, {fm.TEAMS_ENV: "1"}):
            self.start("team")
        for a in ("teammate-1", "teammate-2", "teammate-3"):
            fm.set_agent(self.project, a, "waiting")
        for tid, aid in (("t1", "teammate-1"), ("t2", "teammate-2"), ("t3", "teammate-3")):
            self.hook({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": tid,
                       "tool_input": {"name": aid, "description": aid, "prompt": "Work.", "subagent_type": self.WORKER}})
        order = [("post", "t2", None), ("post", "t3", None), ("start", "X3", "teammate-3"),
                 ("start", "X2", "teammate-2"), ("start", "X1", "teammate-1"), ("post", "t1", None)]
        for what, key, name in order:
            if what == "post":
                self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": key,
                           "tool_input": {"name": key}, "tool_response": {"status": "teammate_spawned"}})
            else:
                self.hook({"hook_event_name": "SubagentStart", "agent_id": key, "agent_type": name,
                           "transcript_path": str(self.tr)})
        amap, unsure = self.run_state()
        self.assertEqual(amap, {"X1": "teammate-1", "X2": "teammate-2", "X3": "teammate-3"})
        self.assertEqual(unsure, {})

    def test_unknown_sub_agent_never_borrows_a_mapped_agent(self):
        self.start("swarm")
        self.spawn("t1", "worker-1")
        self.begin("A")
        r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"},
                       "agent_id": "Z", "agent_type": self.WORKER, "tool_use_id": "u1"})
        self.assertFalse(self.denied(r))
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"},
                   "agent_id": "Z", "agent_type": self.WORKER, "tool_use_id": "u1", "tool_response": {"stdout": ""}})
        ev = [e for e in fm.read_events(self.project) if e["kind"] == "tool" and e["data"].get("command") == "ls"]
        self.assertNotEqual(ev[-1].get("agent"), "worker-1")

    def test_main_session_calls_stay_main_once_agents_have_ids(self):
        self.start("swarm")
        self.spawn("t1", "worker-1")
        self.begin("A")
        fm.set_agent(self.project, "worker-1", "working")
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                   "tool_input": {"command": "python3 -m unittest"}, "tool_response": {}})
        ev = [e for e in fm.read_events(self.project) if e.get("kind") == "tool"][-1]
        self.assertEqual(ev["agent"], "main")

    def test_prompt_first_line_names_the_agent(self):
        self.start("swarm")
        self.spawn("t1", "fix the parser", "You are worker-2 (worker), in run x-swarm.\nworker-1 does b.")
        self.begin("A")
        self.assertEqual(self.run_state(), ({"A": "worker-2"}, {}))

    def test_start_record_used_when_present(self):
        self.start("swarm")
        self.spawn("t1", "worker-1")
        self.spawn("t2", "worker-2")
        self.begin("A", meta_tid="t2")
        self.begin("B", meta_tid="t1")
        self.assertEqual(self.run_state(), ({"A": "worker-2", "B": "worker-1"}, {}))

    def test_oldest_call_first_without_start_record(self):
        self.start("swarm")
        self.spawn("t1", "worker-1")
        self.spawn("t2", "worker-2")
        self.begin("A")
        self.begin("B")
        amap, unsure = self.run_state()
        self.assertEqual(amap, {"A": "worker-1", "B": "worker-2"})
        self.assertEqual(set(unsure), {"A", "B"})  # two calls were waiting: a guess
        # the start records turn up later: the first call settles who is who
        for cc, tid in (("A", "t2"), ("B", "t1")):
            d = self.tr.parent / "s1" / "subagents"
            d.mkdir(parents=True, exist_ok=True)
            (d / f"agent-{cc}.meta.json").write_text(json.dumps({"agentType": self.WORKER, "toolUseId": tid}), encoding="utf-8")
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Read", "agent_id": "A",
                   "agent_type": self.WORKER, "tool_input": {"file_path": "a.py"}, "tool_response": {}})
        self.assertEqual(self.run_state(), ({"A": "worker-2", "B": "worker-1"}, {"B": unsure["B"]}))

    def finish(self, cc, tid):
        """A sub-agent the main session waited for: it stops, then the Agent call comes back with its id."""
        self.hook({"hook_event_name": "SubagentStop", "agent_id": cc, "agent_type": self.WORKER})
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_use_id": tid, "tool_input": {},
                   "tool_response": {"status": "completed", "agentId": cc}})

    def states(self, *aids):
        return [a["state"] for a in fm.load_run(self.project)["agents"] if a["id"] in aids]

    def start_swapped_scouts(self):
        """scout-1 and scout-2 start together and are guessed the wrong way round: A is really scout-2."""
        self.WORKER = "formations:reader"
        self.start("scout")
        self.spawn("t1", "scout-1")
        self.spawn("t2", "scout-2")
        self.begin("A")
        self.begin("B")
        self.assertEqual(self.run_state()[0], {"A": "scout-1", "B": "scout-2"})
        for cc, url in (("A", "https://two.example/"), ("B", "https://one.example/")):
            self.hook({"hook_event_name": "PostToolUse", "tool_name": "WebFetch", "agent_id": cc,
                       "agent_type": self.WORKER, "tool_input": {"url": url},
                       "tool_response": {"code": 200, "url": url, "result": "ok"}})

    def test_id_that_comes_after_the_finish_still_names_the_scout(self):
        self.start_swapped_scouts()
        self.finish("A", "t2")
        # only scout-2 has finished, so only scout-2 says so
        self.assertEqual(self.run_state()[0], {"A": "scout-2", "B": "scout-1"})
        self.assertEqual(self.states("scout-1", "scout-2"), ["working", "done"])
        self.finish("B", "t1")
        self.assertEqual(self.run_state()[0], {"A": "scout-2", "B": "scout-1"})
        self.assertEqual(self.states("scout-1", "scout-2"), ["done", "done"])
        for aid, url in (("scout-1", "https://one.example/"), ("scout-2", "https://two.example/")):
            note = fm.write_handoff(self.project, aid, [{"status": "done", "text": "a fact", "source": url}])
            self.assertNotIn("unsupported", note.read_text(encoding="utf-8"))

    def test_ids_that_come_after_both_finished(self):
        self.start_swapped_scouts()
        for cc in ("A", "B"):
            self.hook({"hook_event_name": "SubagentStop", "agent_id": cc, "agent_type": self.WORKER})
        for cc, tid in (("B", "t1"), ("A", "t2")):
            self.finish(cc, tid)
        self.assertEqual(self.run_state()[0], {"A": "scout-2", "B": "scout-1"})
        self.assertEqual(self.states("scout-1", "scout-2"), ["done", "done"])

    def test_scout_that_finishes_before_the_other_starts(self):
        self.WORKER = "formations:reader"
        self.start("scout")
        self.spawn("t1", "scout-1")
        self.spawn("t2", "scout-2")
        self.begin("A")  # guessed scout-1, really scout-2
        self.finish("A", "t2")
        self.assertEqual(self.states("scout-1", "scout-2"), ["waiting", "done"])
        self.begin("B")
        self.assertEqual(self.run_state()[0], {"A": "scout-2", "B": "scout-1"})
        self.assertEqual(self.states("scout-1", "scout-2"), ["working", "done"])

    def test_failed_agent_call_is_forgotten(self):
        self.start("swarm")
        self.spawn("t1", "worker-1")
        self.hook({"hook_event_name": "PostToolUseFailure", "tool_name": "Agent", "tool_use_id": "t1",
                   "tool_input": {"description": "worker-1"}, "error": "denied"})
        self.assertEqual(fm.load_run(self.project).get("spawns"), [])


if __name__ == "__main__":
    unittest.main()


import shutil  # noqa: E402

from test_view import run_js  # noqa: E402


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TestParallelStory(ProjectCase):
    def test_swarm_story_and_queue_count(self):
        fm.start_run(self.project, "swarm", "fix lint", "person", "", None, None, None)
        fm.queue_add(self.project, [{"task": "lint a.py", "files": ["a.py"]}, {"task": "lint b.py", "files": ["b.py"]}])
        fm.queue_next(self.project, "worker-1")
        fm.queue_done(self.project, "worker-1", "q1", failed=True, note="needs a design change")
        fm.log_event(self.project, "denied", {"tool_name": "Edit", "file_path": "b.py",
                                              "reason": "Agent Formations: b.py is not a file of the queue task "
                                                        "you hold (a.py)."}, "worker-1")
        live, events = fm.load_run(self.project), fm.read_events(self.project)
        story = run_js("return buildStory(events, live).map(function (s) { return s.text; });",
                       live=live, events=events)
        self.assertEqual(story[1:], ["2 jobs added to the queue.", "Worker 1 took a job: lint a.py",
                                     "Worker 1 could not finish job q1 (needs a design change).",
                                     "Blocked: Worker 1 tried to change b.py, which is not one of its files"])
        plan = run_js("return scenePlan(live).layout;", live=live)
        self.assertEqual(plan, "swarm")

    def test_hub_parts_story(self):
        fm.start_run(self.project, "hub", "t", "person", "", None, None, None)
        fm.assign_parts(self.project, [{"agent": "helper-1", "task": "a", "files": ["a.py"]},
                                       {"agent": "helper-2", "task": "b", "files": ["b.py"]}])
        live, events = fm.load_run(self.project), fm.read_events(self.project)
        story = run_js("return buildStory(events, live).map(function (s) { return s.text; });",
                       live=live, events=events)
        self.assertEqual(story[-1], "The task was split into 2 parts, one each for Helper 1, Helper 2.")


class TestRunFixes(ProjectCase):
    """Bugs found by the first real runs of all formations."""

    def test_handoff_refuses_unknown_agent(self):
        rid = fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        with self.assertRaises(fm.FormationError):
            fm.write_handoff(self.project, rid, [])  # a run id is not an agent
        self.assertEqual(fm.write_handoff(self.project, "main", []).name, "handoff-main.md")

    def test_expected_failure_claim(self):
        fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, None)
        bad = fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "t", "exit_code": 1}, "builder")["i"]
        good = fm.log_event(self.project, "tool", {"tool_name": "Bash", "command": "t", "exit_code": 0}, "builder")["i"]
        claims = [{"status": "done", "text": "new test fails on old code", "fact": bad, "expect": "fail"},
                  {"status": "done", "text": "new test fails on old code (but it passed)", "fact": good,
                   "expect": "fail"},
                  {"status": "done", "text": "tests pass", "fact": bad}]
        text = fm.write_handoff(self.project, "builder", claims).read_text(encoding="utf-8")
        verif = text.split("## VERIFICATION")[1]
        self.assertIn("new test fails on old code: supported", verif)
        self.assertIn("(but it passed): contradicted", verif)
        self.assertIn("tests pass: contradicted", verif)
        with self.assertRaises(fm.FormationError):
            fm.write_handoff(self.project, "builder", [{"status": "done", "text": "x", "fact": None,
                                                        "expect": "maybe"}])

    def test_handoff_reads_the_agents_own_copy(self):
        init_repo(self.project, {"a.py": "a\n"})
        rid = fm.start_run(self.project, "hub", "t", "person", "", None, None, None)
        w = fm.make_worktrees(self.project, rid, 1)[0]
        wt = w["path"]
        from helpers import git
        with open(os.path.join(wt, "a.py"), "w") as fh:
            fh.write("changed\n")
        os.makedirs(os.path.join(wt, "__pycache__"))
        open(os.path.join(wt, "__pycache__", "a.cpython-311.pyc"), "w").close()
        git(wt, "add", "a.py")
        git(wt, "commit", "-qm", "helper-1 work")
        text = fm.write_handoff(self.project, "helper-1", []).read_text(encoding="utf-8")
        self.assertIn(f"- Branch: {w['branch']} (its own copy)", text)
        self.assertIn("- Files changed: a.py", text)
        self.assertNotIn("pyc", text)
        end = git(wt, "rev-parse", "HEAD").stdout.strip()
        self.assertIn(f"- End commit: {end}", text)

    def test_stop_puts_taken_tasks_back(self):
        fm.start_run(self.project, "swarm", "t", "person", "", None, None, None)
        fm.queue_add(self.project, [{"task": "a", "files": ["a.py"]}, {"task": "b", "files": ["b.py"]}])
        fm.queue_next(self.project, "worker-1")
        fm.queue_next(self.project, "worker-2")
        fm.queue_done(self.project, "worker-2", "q2")
        rid = fm.active_id(self.project)
        fm.stop_run(self.project, "stopped")
        q = fm.load_run(self.project, rid)["queue"]
        self.assertEqual([(x["id"], x["state"]) for x in q], [("q1", "open"), ("q2", "done")])

    def test_record_keeps_what_was_asked_for(self):
        with mock.patch.dict(os.environ, {fm.TEAMS_ENV: "0"}):
            rid = fm.start_run(self.project, "team", "t", "person", "", None, None, None)
        rec = json.loads(fm.stop_run(self.project, "done").read_text(encoding="utf-8"))
        self.assertEqual((rec["formation"], rec["requested"]), ("hub", "team"))
        self.assertTrue(any("agent teams" in w for w in rec["warnings"]))
        self.assertEqual(rec["id"], rid)

    def test_no_part_means_no_edits(self):
        fm.start_run(self.project, "hub", "t", "person", "", None, None, None)
        run = fm.load_run(self.project)
        self.assertIn("no part yet", fm.edit_allowed(run, "helper-1", "a.py"))
        fm.stop_run(self.project, "done")
        fm.start_run(self.project, "contest", "t", "person", "", None, None, None)
        self.assertIsNone(fm.edit_allowed(fm.load_run(self.project), "entrant-a", "a.py"))  # contest: no parts


class TestSecondReviewBugs(HookCase):
    """Bugs found by the second review."""

    def start_hook(self, cc_id, agent_type="formations:worker"):
        self.hook({"hook_event_name": "SubagentStart", "agent_id": cc_id, "agent_type": agent_type})

    def stop_hook(self, cc_id):
        self.hook({"hook_event_name": "SubagentStop", "agent_id": cc_id})

    def write(self, cc_id, path, cwd=None, agent_type="formations:worker"):
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": "Write", "agent_id": cc_id,
                          "agent_type": agent_type, "cwd": str(cwd or self.project),
                          "tool_input": {"file_path": str(path), "content": "x"}})

    def test_project_inside_a_bigger_repo(self):
        init_repo(self.project, {"svc/a.py": "a\n", "other.txt": "o\n"})
        self.project = self.project / "svc"
        rid = self.start("hub")
        w = fm.make_worktrees(self.project, rid, 1)[0]
        self.assertTrue(os.path.basename(w["path"]) == "svc")
        fm.assign_parts(self.project, [{"agent": "helper-1", "task": "a", "files": ["a.py"]}])
        self.start_hook("h1")
        copy = os.path.join(w["path"])
        self.assertFalse(self.denied(self.write("h1", os.path.join(copy, "a.py"), copy)))
        self.assertTrue(self.denied(self.write("h1", os.path.join(w["root"], "other.txt"), copy)))
        self.assertEqual(fm.remove_worktrees(self.project, rid), ["helper-1"])

    def test_round_two_agents_get_their_own_copies(self):
        init_repo(self.project, {"a.py": "a\n", "b.py": "b\n"})
        rid = self.start("hub")
        wts = {w["id"]: w["path"] for w in fm.make_worktrees(self.project, rid, 2)}
        fm.assign_parts(self.project, [{"agent": "helper-1", "task": "a", "files": ["a.py"]},
                                       {"agent": "helper-2", "task": "b", "files": ["b.py"]}])
        for cc, aid in (("r1a", "helper-1"), ("r1b", "helper-2")):
            self.start_hook(cc)
            self.assertFalse(self.denied(self.write(cc, os.path.join(wts[aid], aid[-1] == "1" and "a.py" or "b.py"),
                                                    wts[aid])))
            self.stop_hook(cc)
        fm.set_agent(self.project, "helper-1", "waiting")
        fm.set_agent(self.project, "helper-2", "waiting")
        self.start_hook("r2a")
        self.start_hook("r2b")
        # started in the other order: the first call in a copy settles who is who
        self.assertFalse(self.denied(self.write("r2a", os.path.join(wts["helper-2"], "b.py"), wts["helper-2"])))
        self.assertFalse(self.denied(self.write("r2b", os.path.join(wts["helper-1"], "a.py"), wts["helper-1"])))

    def test_general_purpose_fallback_is_matched(self):
        init_repo(self.project, {"a.py": "a\n"})
        self.start("critic-pair")
        self.start_hook("gp1", "general-purpose")
        self.assertEqual(fm.find_agent(fm.load_run(self.project), "builder")["state"], "working")
        self.stop_hook("gp1")
        self.start_hook("gp2", "general-purpose")
        r = self.write("gp2", self.project / "a.py", agent_type="general-purpose")
        self.assertTrue(self.denied(r))  # it is the critic, and critics never edit

    def test_queue_command_with_odd_project_path(self):
        odd = self.project / "My Proj (copy) & more"
        odd.mkdir()
        init_repo(odd, {"a.py": "a\n"})
        self.project = odd
        self.start("swarm")
        self.start_hook("w1")
        fm_py = str(fm.FM_PATH) if hasattr(fm, "FM_PATH") else os.path.join(
            os.path.dirname(os.path.abspath(fm.__file__)), "fm.py")
        ok = f'python3 "{fm_py}" --project "{odd}" queue next worker-1'

        def bash(cmd):
            return self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_id": "w1",
                              "agent_type": "formations:worker", "tool_input": {"command": cmd},
                              "tool_use_id": "t"})
        self.assertFalse(self.denied(bash(ok)))
        self.assertTrue(self.denied(bash(ok + " ; true")))

    def test_fewer_copies_does_not_forget_the_others(self):
        init_repo(self.project, {"a.py": "a\n"})
        rid = self.start("swarm")
        fm.make_worktrees(self.project, rid, 3)
        fm.make_worktrees(self.project, rid, 1)
        self.assertEqual(len(fm.load_run(self.project)["worktrees"]), 3)
        self.assertEqual(len(fm.remove_worktrees(self.project, rid)), 3)

    def test_names_cannot_take_another_agents_id(self):
        for names in ("builder=critic,critic=Bo", "builder=Al,critic=Al"):
            with self.assertRaises(fm.FormationError):
                fm.start_run(self.project, "critic-pair", "t", "person", "", None, names, None)
        with self.assertRaises(fm.FormationError):
            fm.start_run(self.project, "critic-pair", "t", "person", "", None, None, "critic:opus")

    def test_switch_shows_warnings(self):
        init_repo(self.project, {"a.py": "a\n"})
        self.start("solo")
        with mock.patch.dict(os.environ, {fm.TEAMS_ENV: "0"}):
            r = run_cli(self.project, "switch", "team")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("agent teams", r.stderr)
