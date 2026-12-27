"""The private lessons file."""
import subprocess
import unittest

from helpers import ProjectCase, init_repo, run_cli

import fm
from fmlib import lessons as L


class TestLessons(ProjectCase):
    def test_add_list_and_git_ignores_it(self):
        init_repo(self.project, {"app.py": "x = 1\n"})
        line, dropped = fm.add_lesson(self.project, "Don't pipe test runs into tail:  the exit code lies.",
                                      "20261215-090010-factory-line")
        self.assertTrue(line.startswith("Don't pipe test runs into tail: the exit code lies. ("))
        self.assertEqual(dropped, [])
        self.assertEqual(len(fm.read_lessons(self.project)), 1)
        status = subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=self.project,
                                capture_output=True, text=True, encoding="utf-8").stdout
        self.assertNotIn("?? .formations", status)  # never offered for a commit
        check = subprocess.run(["git", "check-ignore", "-q", ".formations/lessons.md"], cwd=self.project)
        self.assertEqual(check.returncode, 0)

    def test_same_lesson_once_and_oldest_drop(self):
        fm.add_lesson(self.project, "one")
        fm.add_lesson(self.project, "one")
        self.assertEqual(len(fm.read_lessons(self.project)), 1)
        for k in range(L.LESSONS_MAX):
            _, dropped = fm.add_lesson(self.project, f"lesson {k}")
        self.assertTrue(dropped and dropped[0].startswith("one ("))
        self.assertEqual(len(fm.read_lessons(self.project)), L.LESSONS_MAX)

    def test_secrets_are_redacted_and_empty_refused(self):
        fm.add_lesson(self.project, "token ghp_" + "a" * 36 + " leaked in a log")
        self.assertNotIn("ghp_", L.lessons_path(self.project).read_text(encoding="utf-8"))
        with self.assertRaises(fm.FormationError):
            fm.add_lesson(self.project, "   ")

    def test_cli(self):
        r = run_cli(self.project, "lessons")
        self.assertIn("no lessons yet", r.stdout)
        r = run_cli(self.project, "lessons", "add", "Check", "the", "empty", "box", "case", "--source", "run-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("git ignores it", r.stdout)
        self.assertIn("1. Check the empty box case (", run_cli(self.project, "lessons").stdout)


if __name__ == "__main__":
    unittest.main()
