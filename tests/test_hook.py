import json
import os
import subprocess
import sys
import time
from unittest import mock

from helpers import REPO, ProjectCase

import fm

HOOK = REPO / "scripts" / "hook.py"


class HookCase(ProjectCase):
    def hook(self, payload, raw=None, allow_error=False):
        env = dict(os.environ)
        env["HOME"] = env["USERPROFILE"] = str(self.project)
        env["CLAUDE_PROJECT_DIR"] = str(self.project)
        if isinstance(payload, dict):
            payload.setdefault("cwd", str(self.project))
            payload.setdefault("session_id", "s1")
        stdin = raw if raw is not None else json.dumps(payload)
        r = subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True,
                           env=env, cwd=self.project, timeout=20, encoding="utf-8")
        log = self.project / ".formations" / "hook-errors.log"
        if not allow_error:
            self.assertFalse(log.exists(), log.read_text(encoding="utf-8") if log.exists() else "")
        return r

    def pre(self, tool, path, **extra):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": tool,
                          "tool_input": {key: str(path), "new_string": "x", "content": "x"}, **extra})

    def denied(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        if not r.stdout.strip():
            return False
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PreToolUse")
        return out["permissionDecision"] == "deny" and bool(out["permissionDecisionReason"])

    def tool_events(self):
        return [e for e in fm.read_events(self.project) if e["kind"] == "tool"]

    def start(self, name="critic-pair", **kw):
        return fm.start_run(self.project, name, "t", "person", "", kw.pop("max_rounds", None), None, None, **kw)


class TestHookNoRun(HookCase):
    def test_hook_noop_without_run(self):
        payloads = [
            {"hook_event_name": "PreToolUse", "tool_name": "Edit",
             "tool_input": {"file_path": str(self.project / "tests" / "test_a.py")}},
            {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"},
             "tool_response": {"stdout": "x", "stderr": ""}},
            {"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "formations:builder"},
            {"hook_event_name": "SubagentStop", "agent_id": "a1", "agent_transcript_path": "/nope"},
        ]
        best = 10.0
        for p in payloads:
            t0 = time.perf_counter()
            r = self.hook(p)
            best = min(best, time.perf_counter() - t0)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertFalse((self.project / ".formations").exists())
        self.assertLess(best, 0.25)  # interpreter start-up included; the hook itself returns at once

    def test_hook_garbage_input_exits_zero(self):
        self.start()
        for raw in ("", "not json", "[1,2]", '{"hook_event_name": 5}'):
            r = self.hook(None, raw=raw)
            self.assertEqual(r.returncode, 0, raw)
            self.assertNotIn("Traceback", r.stderr)

    def test_hook_broken_run_exits_zero(self):
        rid = self.start()
        (fm.run_dir(self.project, rid) / "run.json").write_text("{bad", encoding="utf-8")
        r = self.hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"},
                       "tool_response": {"stdout": "", "stderr": ""}}, allow_error=True)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertIn("cannot be loaded", (self.project / ".formations" / "hook-errors.log").read_text(encoding="utf-8"))
        self.assertNotIn("Traceback", r.stderr)

    def test_hook_stale_active_noop(self):
        import shutil
        rid = self.start()
        shutil.rmtree(fm.run_dir(self.project, rid))
        r = self.pre("Edit", self.project / "app.py")
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse(fm.run_dir(self.project, rid).exists())


class TestHookProtects(HookCase):
    def test_hook_denies_existing_test_edit(self):
        for rel in ("tests/test_a.py", "spec/a.rb", "pkg/calc_test.go", "src/a.test.ts", "lib/test_b.py"):
            p = self.project / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("old\n", encoding="utf-8")
        self.start()
        for rel in ("tests/test_a.py", "spec/a.rb", "pkg/calc_test.go", "src/a.test.ts", "lib/test_b.py"):
            self.assertTrue(self.denied(self.pre("Edit", self.project / rel)), rel)
        self.assertTrue(self.denied(self.pre("Write", "tests/test_a.py")))  # relative path too
        self.assertFalse(self.denied(self.pre("Edit", self.project / "app.py")))
        denials = [e for e in fm.read_events(self.project) if e["kind"] == "denied"]
        self.assertEqual(len(denials), 6)

    def test_ordinary_names_are_not_tests(self):
        for rel in ("contest.py", "latest.py", "src/attest.js", "Latest.java", "protester.rb", "specs.md"):
            p = self.project / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("old\n", encoding="utf-8")
        self.start()
        for rel in ("contest.py", "latest.py", "src/attest.js", "Latest.java", "protester.rb", "specs.md"):
            self.assertFalse(self.denied(self.pre("Edit", self.project / rel)), rel)

    def test_read_only_mcp_tool_passes(self):
        self.start()
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "c1", "agent_type": "formations:critic"})
        r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__files__read_file", "agent_id": "c1",
                       "agent_type": "formations:critic",
                       "tool_input": {"path": str(self.project / "app.py")}})
        self.assertFalse(self.denied(r))

    def test_project_folder_named_tests_is_not_protected(self):
        self.project = self.project / "tests" / "proj"
        self.project.mkdir(parents=True)
        (self.project / "app.py").write_text("x\n", encoding="utf-8")
        self.start()
        self.assertFalse(self.denied(self.pre("Edit", self.project / "app.py")))

    def test_hook_allows_new_test_file(self):
        self.start()
        new = self.project / "tests" / "test_new.py"
        self.assertFalse(self.denied(self.pre("Write", new)))
        new.parent.mkdir()
        new.write_text("def test(): pass\n", encoding="utf-8")
        self.assertFalse(self.denied(self.pre("Edit", new)))  # created during this run

    def test_hook_denies_critic_edit(self):
        self.start()
        for agent_type in ("formations:critic", "formations:judge"):
            r = self.pre("Edit", self.project / "app.py", agent_id="c1", agent_type=agent_type)
            self.assertTrue(self.denied(r), agent_type)
        r = self.pre("Edit", self.project / "app.py", agent_id="b1", agent_type="formations:builder")
        self.assertFalse(self.denied(r))

    def test_hook_denies_mapped_critic_without_type(self):
        self.start()
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "c9", "agent_type": "formations:critic"})
        self.assertTrue(self.denied(self.pre("Write", self.project / "x.py", agent_id="c9")))


class TestHookRecords(HookCase):
    def post_bash(self, resp, **extra):
        return self.hook({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                          "tool_input": {"command": "python3 -m unittest"}, "tool_response": resp, **extra})

    def test_hook_logs_bash_exit_code(self):
        self.start()
        out = "\n".join(f"line {k}" for k in range(40))
        r = self.post_bash({"stdout": out, "stderr": "FAILED", "interrupted": False, "exit_code": 1})
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        self.post_bash({"stdout": "ok", "stderr": "", "returncode": 0})
        self.post_bash({"stdout": "", "stderr": "boom"})
        self.post_bash("plain text response")
        evs = self.tool_events()
        self.assertEqual([e["data"]["exit_code"] for e in evs], [1, 0, 0, 0])
        d = evs[0]["data"]
        self.assertEqual(d["tool_name"], "Bash")
        self.assertEqual(d["command"], "python3 -m unittest")
        lines = d["output"].splitlines()
        self.assertEqual(len(lines), 20)
        self.assertEqual(lines[-1], "FAILED")
        self.assertNotIn("line 5", d["output"])

    def post_fail(self, tool="Bash", error="Exit code 1\nboom", **extra):
        return self.hook({"hook_event_name": "PostToolUseFailure", "tool_name": tool,
                          "tool_input": {"command": "python3 -m unittest"}, "tool_use_id": "f1",
                          "error": error, **extra})

    def test_post_tool_use_bash_success_is_exit_0(self):
        self.start()
        self.post_bash({"stdout": "ok", "stderr": "", "interrupted": False, "isImage": False})
        self.post_bash({"stdout": "", "stderr": "", "interrupted": False, "returnCodeInterpretation": "No matches"})
        self.assertEqual([e["data"]["exit_code"] for e in self.tool_events()], [0, 0])

    def test_post_tool_use_failure_parses_exit_code(self):
        self.start()
        err = "\n".join(f"line {k}" for k in range(40)) + "\nError: exit CODE 3"
        r = self.post_fail(error="Exit code 2\n" + err)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        self.post_fail(error="tests failed\nexit code 5")
        evs = self.tool_events()
        self.assertEqual([e["data"]["exit_code"] for e in evs], [2, 5])
        d = evs[0]["data"]
        self.assertEqual((d["tool_name"], d["command"], d["failed"]), ("Bash", "python3 -m unittest", True))
        lines = d["output"].splitlines()
        self.assertEqual(len(lines), 20)
        self.assertEqual(lines[-1], "Error: exit CODE 3")

    def test_post_tool_use_failure_without_code_is_1(self):
        self.start()
        self.post_fail(error="Command failed")
        self.post_fail(error=None)
        self.hook({"hook_event_name": "PostToolUseFailure", "tool_name": "Edit",
                   "tool_input": {"file_path": str(self.project / "a.py"), "old_string": "a", "new_string": "b"},
                   "error": "String to replace not found"})
        a, b, c = self.tool_events()
        self.assertEqual([a["data"]["exit_code"], b["data"]["exit_code"]], [1, 1])
        self.assertEqual(c["data"]["tool_name"], "Edit")
        self.assertTrue(c["data"]["failed"])
        self.assertEqual(c["data"]["error"], "String to replace not found")
        self.assertNotIn("exit_code", c["data"])
        self.assertNotIn("text", c["data"])  # a failed edit changed nothing

    def test_interrupted_is_unknown(self):
        self.start()
        self.post_bash({"stdout": "", "stderr": "", "interrupted": True})
        self.post_fail(error="Interrupted by user", is_interrupt=True)
        evs = self.tool_events()
        self.assertEqual([e["data"]["exit_code"] for e in evs], [None, None])
        self.assertTrue(all(e["data"].get("interrupted") for e in evs))

    def test_record_counts_checks_from_real_shape(self):
        self.start()
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "b1", "agent_type": "formations:builder"})
        self.post_bash({"stdout": "OK", "stderr": "", "interrupted": False, "isImage": False}, agent_id="b1")
        self.post_fail(error="Exit code 1\nFAILED (failures=1)", agent_id="b1")
        self.post_bash({"stdout": "", "stderr": "", "interrupted": True}, agent_id="b1")
        evs = fm.read_events(self.project)
        ok = next(e["i"] for e in evs if e["data"].get("exit_code") == 0)
        bad = next(e["i"] for e in evs if e["data"].get("exit_code") == 1)
        note = fm.write_handoff(self.project, "builder", [{"text": "tests pass", "status": "done", "fact": bad},
                                                          {"text": "ran it", "status": "done", "fact": ok}])
        text = note.read_text(encoding="utf-8")
        self.assertIn("-> exit 0", text)
        self.assertIn("-> exit 1", text)
        self.assertIn("tests pass: contradicted", text)
        self.assertIn("ran it: supported", text)
        self.assertIn("FAILED (failures=1)", text)
        rec = json.loads(fm.stop_run(self.project, "done").read_text(encoding="utf-8"))
        self.assertEqual(rec["checks"], {"passed": 1, "failed": 1})

    def test_hook_logs_edit_text_and_relative_path(self):
        self.start()
        long = "y" * 5000
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Edit",
                   "tool_input": {"file_path": str(self.project / "src" / "a.py"), "old_string": "a",
                                  "new_string": long}, "tool_response": {"filePath": "x"}})
        self.hook({"hook_event_name": "PostToolUse", "tool_name": "Write",
                   "tool_input": {"file_path": str(self.project / "b.py"), "content": "hello\n"},
                   "tool_response": {}})
        a, b = self.tool_events()
        self.assertEqual((a["data"]["file_path"], len(a["data"]["text"])), ("src/a.py", 4000))
        self.assertEqual((b["data"]["file_path"], b["data"]["text"]), ("b.py", "hello\n"))

    def test_hook_bash_duration(self):
        self.start()
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": "u1",
                   "tool_input": {"command": "sleep 0"}})
        time.sleep(0.05)
        self.post_bash({"stdout": "", "stderr": "", "exit_code": 0}, tool_use_id="u1")
        dur = self.tool_events()[0]["data"]["duration"]
        self.assertGreaterEqual(dur, 0.04)

    def test_attribution(self):
        self.start()
        self.post_bash({"stdout": "", "exit_code": 0})
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "b1", "agent_type": "formations:builder"})
        self.post_bash({"stdout": "", "exit_code": 0})                     # no id once agents have ids: main
        self.post_bash({"stdout": "", "exit_code": 0}, agent_id="b1")       # mapped id
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "c1", "agent_type": "formations:critic"})
        self.post_bash({"stdout": "", "exit_code": 0})                     # two working
        self.post_bash({"stdout": "", "exit_code": 0}, agent_type="formations:critic")
        got = [(e["agent"], e["data"]["attributed"]) for e in self.tool_events()]
        self.assertEqual(got, [("main", "main"), ("main", "main"), ("builder", "hook"),
                               ("main", "main"), ("critic", "hook")])


class TestSubagents(HookCase):
    def test_subagent_start_maps_name(self):
        self.start("contest")
        for k in (1, 2):
            self.hook({"hook_event_name": "SubagentStart", "agent_id": f"e{k}",
                       "agent_type": "formations:builder"})
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "j", "agent_type": "formations:judge"})
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "x", "agent_type": "Explore"})
        run = fm.load_run(self.project)
        states = {a["id"]: a["state"] for a in run["agents"]}
        self.assertEqual(states, {"entrant-a": "working", "entrant-b": "working",
                                  "entrant-c": "waiting", "judge": "working"})
        self.assertEqual(run["agent_map"], {"e1": "entrant-a", "e2": "entrant-b", "j": "judge"})

    def test_subagent_stop_sets_state_only(self):
        self.start(max_rounds=1)
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "b1", "agent_type": "formations:builder"})
        tr = self.project / "t.jsonl"
        tr.write_text(json.dumps({"type": "assistant", "message": {"id": "m1",
                                  "usage": {"input_tokens": 100, "output_tokens": 50}}}) + "\n", encoding="utf-8")
        before = len(fm.read_events(self.project))
        r = self.hook({"hook_event_name": "SubagentStop", "agent_id": "b1", "agent_type": "formations:builder",
                       "agent_transcript_path": str(tr)})
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        run = fm.load_run(self.project)
        self.assertEqual(run["agents"][0]["state"], "done")
        self.assertFalse([k for k in run if "token" in k or k == "pending_actions"], run)
        self.assertFalse([k for a in run["agents"] for k in a if "token" in k])
        new = fm.read_events(self.project)[before:]
        self.assertEqual([(e["kind"], e["data"]["state"]) for e in new], [("agent", "done")])
        r = self.hook({"hook_event_name": "PostToolUse", "tool_name": "Agent", "tool_input": {},
                       "tool_response": {}})
        self.assertEqual(r.stdout, "")  # no usage context is injected
        src = HOOK.read_text(encoding="utf-8")
        self.assertNotIn("agent_transcript_path", src)
        self.assertNotIn("token", src.lower())

    def test_subagent_stop_missing_transcript(self):
        self.start()
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "b1", "agent_type": "formations:builder"})
        r = self.hook({"hook_event_name": "SubagentStop", "agent_id": "b1", "agent_transcript_path": "/no/such"})
        self.assertEqual(r.returncode, 0)
        self.assertEqual(fm.load_run(self.project)["agents"][0]["state"], "done")


class TestHooksJson(HookCase):
    def test_hooks_json(self):
        h = json.loads((REPO / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(set(h), {"PreToolUse", "PostToolUse", "PostToolUseFailure", "SubagentStart", "SubagentStop",
                                  "TaskCreated", "TaskCompleted", "TeammateIdle"})
        cmd = 'sh "${CLAUDE_PLUGIN_ROOT}/scripts/python.sh" "${CLAUDE_PLUGIN_ROOT}/scripts/hook.py"'
        for event, groups in h.items():
            for g in groups:
                self.assertEqual([x["command"] for x in g["hooks"]], [cmd], event)
        self.assertEqual(h["PostToolUse"][0]["matcher"], ".*")
        self.assertEqual(h["PostToolUseFailure"][0]["matcher"], ".*")
        self.assertIn("Edit|Write|NotebookEdit", h["PreToolUse"][0]["matcher"])
        self.assertIn("mcp__.*", h["PreToolUse"][0]["matcher"])  # MCP tools that write files are checked too
        self.assertIn("|Agent|Task|", h["PreToolUse"][0]["matcher"])  # Agent calls name the agent they start
        modules = json.loads((REPO / "hooks" / "hooks.json").read_text(encoding="utf-8"))["modules"]
        self.assertEqual(modules, ["./panel/register.tsx"])  # the desktop agents panel


class TestTestPatternShared(ProjectCase):
    def test_hook_and_fmlib_use_the_same_test_pattern(self):
        import importlib.util
        from fmlib.testfiles import TEST_RE
        spec = importlib.util.spec_from_file_location("hook_mod", HOOK)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.TEST_RE.pattern, TEST_RE.pattern)
        self.assertEqual(mod.TEST_RE.flags, TEST_RE.flags)


class TestRoleToolLists(HookCase):
    """A sub-agent playing a role may use only the tools its role lists."""

    def setUp(self):
        super().setUp()
        text = (REPO / "formations" / "critic-pair.toml").read_text(encoding="utf-8").replace('name = "critic-pair"', 'name = "audit"')
        text = text.replace('tools = ["Read", "Grep", "Glob", "Edit", "Write", "Bash"]', 'tools = ["Read", "Grep"]', 1)
        d = self.project / ".formations" / "formations"
        d.mkdir(parents=True, exist_ok=True)
        (d / "audit.toml").write_text(text, encoding="utf-8")
        self.assertEqual(fm.validate(fm.load_formation("audit", self.project)), [])

    def use(self, tool, ti, agent_type="formations:builder", agent_id="b1"):
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti,
                          "agent_id": agent_id, "agent_type": agent_type})

    def begin_builder(self, name):
        self.start(name)
        fm.set_agent(self.project, "builder", "waiting")
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "b1", "agent_type": "formations:builder"})

    def test_listed_tools_only(self):
        self.begin_builder("audit")
        f = str(self.project / "a.py")
        self.assertFalse(self.denied(self.use("Read", {"file_path": f})))
        self.assertFalse(self.denied(self.use("Grep", {"pattern": "x"})))
        for tool, ti in (("Edit", {"file_path": f, "old_string": "a", "new_string": "b"}),
                         ("Write", {"file_path": f, "content": "x"}),
                         ("MultiEdit", {"file_path": f, "edits": []}),
                         ("Bash", {"command": "ls"}),
                         ("Glob", {"pattern": "*"}),
                         ("mcp__fs__write_file", {"path": f, "content": "x"})):
            self.assertTrue(self.denied(self.use(tool, ti)), tool)
        kinds = [e["kind"] for e in fm.read_events(self.project)]
        self.assertIn("denied", kinds)

    def test_built_in_roles_unchanged(self):
        self.begin_builder("critic-pair")
        f = str(self.project / "a.py")
        for tool, ti in (("Read", {"file_path": f}), ("Glob", {"pattern": "*"}), ("Bash", {"command": "ls"}),
                         ("Write", {"file_path": f, "content": "x"})):
            self.assertFalse(self.denied(self.use(tool, ti)), tool)

    def test_main_session_not_limited(self):
        self.start("audit")
        r = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}})
        self.assertFalse(self.denied(r))


class TestNoNestedSubAgents(HookCase):
    def test_run_agent_cannot_start_sub_agents(self):
        self.start("critic-pair")
        fm.set_agent(self.project, "builder", "waiting")
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "b1", "agent_type": "formations:builder"})
        call = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_use_id": "u9",
                "tool_input": {"description": "x", "prompt": "do it", "subagent_type": "general-purpose"}}
        self.assertTrue(self.denied(self.hook(dict(call, agent_id="b1", agent_type="formations:builder"))))
        self.assertFalse(self.denied(self.hook(dict(call))))  # the main session still can


class TestTeamIdle(HookCase):
    def test_idle_teammate_is_waiting_not_done(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}):
            self.start("team")
        self.assertEqual(fm.load_run(self.project)["engine"], "shared")
        for k in (1, 2):
            self.hook({"hook_event_name": "SubagentStart", "agent_id": f"t{k}", "agent_type": "formations:worker"})
        self.hook({"hook_event_name": "SubagentStop", "agent_id": "t1"})
        self.hook({"hook_event_name": "TeammateIdle", "teammate_name": "teammate-1"})  # idle: waiting
        states = {a["id"]: a["state"] for a in fm.load_run(self.project)["agents"]}
        self.assertEqual(states, {"teammate-1": "waiting", "teammate-2": "working", "teammate-3": "waiting"})
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "t1", "agent_type": "formations:worker"})
        self.assertEqual(fm.load_run(self.project)["agents"][0]["state"], "working")  # a message woke it
        self.hook({"hook_event_name": "SubagentStop", "agent_id": "t1"})
        self.hook({"hook_event_name": "TeammateIdle", "teammate_name": "teammate-1"})
        fm.stop_run(self.project, "done")
        rec = json.loads(next((self.project / ".formations" / "runs").glob("*/run.json")).read_text(encoding="utf-8"))
        states = {a["id"]: a["state"] for a in rec["agents"]}
        self.assertEqual(states, {"teammate-1": "done", "teammate-2": "stopped", "teammate-3": "stopped"})


class TestOtherSession(HookCase):
    def bash(self, sid, cmd, **kw):
        return self.hook({"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": sid,
                          "tool_input": {"command": cmd}, "tool_response": {"stdout": "", "stderr": ""}, **kw})

    def test_only_the_session_running_the_formation_is_recorded(self):
        self.start()
        self.bash("lead", 'python3 "/x/scripts/fm.py" start critic-pair')  # claims the run
        self.assertEqual(fm.load_run(self.project)["session"], "lead")
        self.bash("other", "ls /Applications")  # another chat in the same folder
        self.bash("lead", "npm test")
        self.bash("other", "git status", agent_id="sub1")  # a sub-agent belongs to the run
        cmds = [e["data"].get("command") for e in self.tool_events()]
        self.assertNotIn("ls /Applications", cmds)
        self.assertIn("npm test", cmds)
        self.assertIn("git status", cmds)

    def test_unclaimed_run_records_as_before(self):
        self.start()
        self.bash("any", "npm test")
        self.assertIn("npm test", [e["data"].get("command") for e in self.tool_events()])
        self.assertNotIn("session", fm.load_run(self.project))


class TestHabits(HookCase):
    def run_bash(self, cmd):
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_id": "w1",
                          "agent_type": "formations:worker", "tool_use_id": "t1", "tool_input": {"command": cmd}})

    def test_piped_test_run_is_refused(self):
        self.start("solo")
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "w1", "agent_type": "formations:worker"})
        self.assertTrue(self.denied(self.run_bash("cd x && node --test test/ 2>&1 | tail -8")))
        self.assertTrue(self.denied(self.run_bash("npm test | grep -E '^# (pass|fail)'")))
        self.assertFalse(self.denied(self.run_bash("node --test test/")))
        self.assertFalse(self.denied(self.run_bash("set -o pipefail; npm test | tail -5")))
        self.assertFalse(self.denied(self.run_bash("git log --oneline | head -3")))
        self.assertFalse(self.denied(self.run_bash("sleep 60")))  # only teammates are woken by messages

    def test_teammate_waiting_with_sleep_is_refused(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}):
            self.start("team")
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "w1", "agent_type": "formations:worker"})
        self.assertTrue(self.denied(self.run_bash("sleep 90; ls ../teammate-1/src")))
        self.assertFalse(self.denied(self.run_bash("sleep 2")))


    def test_plain_subagent_teammate_that_finished_is_done(self):
        # the desktop app starts teammates as plain sub-agents: no TeammateIdle comes
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}):
            self.start("team")
        self.hook({"hook_event_name": "SubagentStart", "agent_id": "t1", "agent_type": "formations:worker"})
        self.hook({"hook_event_name": "SubagentStop", "agent_id": "t1"})
        self.assertEqual(fm.load_run(self.project)["agents"][0]["state"], "done")
