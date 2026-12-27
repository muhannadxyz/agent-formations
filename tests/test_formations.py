import json
import unittest

from helpers import REPO, ProjectCase, deep, run_cli

import fm

CUSTOM_SOLO = """
name = "solo"
engine = "one"
summary = "My own solo."
done = "tests pass"
avoid_when = "never"
shrink = []
cost_x_solo = [1.0, 1.0]
[limits]
agents = 1
rounds = 2
[[roles]]
name = "worker"
kind = "worker"
model = "inherit"
tools = ["Read", "Edit"]
"""


class TestFormations(ProjectCase):
    def test_builtins_valid(self):
        for name in ("solo", "critic-pair", "contest"):
            f = fm.load_formation(name, self.project)
            self.assertEqual(fm.validate(f), [], name)
            self.assertEqual(f["name"], name)

    def test_builtin_shapes(self):
        c = fm.load_formation("contest", self.project)
        self.assertEqual(c["engine"], "copies-judge")
        self.assertEqual(c["limits"], {"agents": 4, "rounds": 1})
        self.assertEqual(c["shrink"], ["drop-entry", "drop-entry", "solo"])
        entrant = [r for r in c["roles"] if r["name"] == "entrant"][0]
        self.assertEqual(entrant["copies"], 3)
        judge = [r for r in c["roles"] if r["name"] == "judge"][0]
        self.assertEqual(judge["model"], "sonnet")
        s = fm.load_formation("solo", self.project)
        self.assertEqual((s["engine"], s["shrink"], s["cost_x_solo"]), ("one", [], [1.0, 1.0]))
        p = fm.load_formation("critic-pair", self.project)
        self.assertEqual(p["limits"], {"agents": 2, "rounds": 3})

    def test_relay_shape(self):
        r = fm.load_formation("relay", self.project)
        self.assertEqual(fm.validate(r), [])
        self.assertEqual((r["engine"], r["limits"]), ("steps", {"agents": 3, "rounds": 2}))
        self.assertEqual([(x["name"], x["kind"]) for x in r["roles"]],
                         [("planner", "reader"), ("builder", "builder"), ("tester", "critic")])
        self.assertNotIn("Bash", r["roles"][0]["tools"])
        plan = fm.make_plan(r, session_model="opus")
        self.assertEqual([a["id"] for a in plan["agents"]], ["planner", "builder", "tester"])
        tester = [a for a in plan["agents"] if a["id"] == "tester"][0]
        self.assertNotEqual(tester["model"], "opus")

    def test_validate_ignores_tokens_with_notice(self):
        f = deep(fm.load_formation("solo", self.project))
        f["limits"]["tokens"] = 1000
        self.assertEqual(fm.validate(f), [])
        notes = fm.formation_notices(f)
        self.assertEqual(len(notes), 1)
        self.assertIn("ignored", notes[0])
        self.assertNotIn("\n", notes[0])
        self.assertEqual(fm.formation_notices(fm.load_formation("solo", self.project)), [])
        self.write_custom("old", CUSTOM_SOLO.replace('name = "solo"', 'name = "old"')
                          .replace("rounds = 2", "rounds = 2\ntokens = 1000"))
        r = run_cli(self.project, "validate", "old")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertIn("notice:", r.stderr)
        rid = fm.start_run(self.project, "old", "t", "person", "", None, None, None)
        self.assertEqual(fm.load_run(self.project, rid)["limits"], {"agents": 1, "rounds": 2})

    def test_limits_need_agents_and_rounds(self):
        f = deep(fm.load_formation("solo", self.project))
        del f["limits"]["rounds"]
        problems = fm.validate(f)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("limits.rounds", problems[0])

    def test_no_limits_rejected(self):
        f = deep(fm.load_formation("solo", self.project))
        del f["limits"]
        problems = fm.validate(f)
        self.assertTrue(problems)
        self.assertTrue(any("limits" in p and "Fix:" in p for p in problems), problems)

    def test_reader_cannot_edit(self):
        f = deep(fm.load_formation("solo", self.project))
        f["roles"] = [{"name": "reader", "kind": "reader", "tools": ["Read", "WebFetch", "Edit"]}]
        problems = fm.validate(f)
        self.assertTrue(any("Edit" in p for p in problems), problems)
        self.assertTrue(all("Fix:" in p for p in problems))

    def test_web_role_cannot_run_bash(self):
        f = deep(fm.load_formation("solo", self.project))
        f["roles"] = [{"name": "w", "kind": "worker", "tools": ["Read", "WebSearch", "Bash"]}]
        problems = fm.validate(f)
        self.assertTrue(any("WebSearch" in p for p in problems), problems)

    def test_extra_tool_rejected(self):
        f = deep(fm.load_formation("critic-pair", self.project))
        for r in f["roles"]:
            if r["kind"] == "critic":
                r["tools"].append("Edit")
        problems = fm.validate(f)
        self.assertTrue(any("critic" in p and "Edit" in p for p in problems), problems)

    def test_colon_in_name_rejected(self):
        f = deep(fm.load_formation("critic-pair", self.project))
        f["roles"][0]["name"] = "my:builder"
        self.assertTrue(any(":" in p for p in fm.validate(f)))
        g = deep(fm.load_formation("solo", self.project))
        g["name"] = "my:solo"
        self.assertTrue(fm.validate(g))

    def test_too_many_agents_rejected(self):
        f = deep(fm.load_formation("contest", self.project))
        f["limits"]["agents"] = 3
        self.assertTrue(any("agents" in p for p in fm.validate(f)))

    def test_bad_wiring_rejected(self):
        f = deep(fm.load_formation("critic-pair", self.project))
        f["wiring"][0]["to"] = "nobody"
        self.assertTrue(any("nobody" in p for p in fm.validate(f)))

    def test_custom_overrides_builtin(self):
        self.write_custom("solo", CUSTOM_SOLO)
        f = fm.load_formation("solo", self.project)
        self.assertEqual(f["summary"], "My own solo.")
        self.assertTrue(fm.is_custom(f))
        self.assertFalse(fm.is_custom(fm.load_formation("contest", self.project)))

    def test_unknown_formation_clear_error(self):
        with self.assertRaises(fm.FormationError):
            fm.load_formation("nope", self.project)

    def test_cli_validate(self):
        r = run_cli(self.project, "validate", "critic-pair")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"))
        bad = self.project / "bad.toml"
        bad.write_text('name = "bad"\nengine = "one"\n', encoding="utf-8")
        r = run_cli(self.project, "validate", str(bad))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Fix:", r.stdout)
        broken = self.project / "broken.toml"
        broken.write_text("name = = \n", encoding="utf-8")
        r = run_cli(self.project, "validate", str(broken))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stdout + r.stderr)

    def test_cli_list(self):
        r = run_cli(self.project, "list")
        self.assertEqual(r.returncode, 0)
        for name in ("solo", "critic-pair", "contest"):
            self.assertIn(name, r.stdout)

    def test_limits_have_a_ceiling(self):
        f = deep(fm.load_formation("contest", self.project))
        f["limits"]["rounds"] = 11
        problems = fm.validate(f)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("limits.rounds", problems[0])
        self.assertIn("Fix: set rounds = 10 or lower", problems[0])
        f["limits"]["rounds"], f["limits"]["agents"] = 10, 51
        problems = fm.validate(f)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("Fix: set agents = 50 or lower", problems[0])
        for x in fm.list_formations(self.project):
            self.assertEqual(fm.validate(fm.load_formation(x["name"], self.project)), [], x["name"])

    def test_custom_file_with_a_built_in_name_warns(self):
        self.write_custom("solo", (REPO / "formations" / "solo.toml").read_text(encoding="utf-8"))
        for args in (("plan", "solo"), ("start", "solo", "--task", "t")):
            r = run_cli(self.project, *args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("warning: the project file .formations/formations/solo.toml replaces the built-in solo",
                          r.stderr)
        self.assertTrue(fm.load_run(self.project)["custom"])
        r = run_cli(self.project, "plan", "critic-pair")
        self.assertNotIn("warning:", r.stderr)

    def test_plugin_manifests(self):
        p = json.loads((REPO / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual((p["name"], p["version"], p["license"]), ("formations", "0.4.2", "Apache-2.0"))
        m = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(m["plugins"][0]["source"], "./")
        self.assertIn("Apache License", (REPO / "LICENSE").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
