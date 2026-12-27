"""Shared helpers for the test suite. Every test project lives in a temp dir."""
import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
FM = SCRIPTS / "fm.py"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

GIT_ID = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]


def git(project, *args, check=True):
    """Run git inside a temp test project only."""
    return subprocess.run(
        ["git", *GIT_ID, *args], cwd=project, capture_output=True, text=True, check=check,
        encoding="utf-8",
    )


def init_repo(project, files=None):
    git(project, "init", "-q", "-b", "main")
    for rel, text in (files or {"app.py": "print('hi')\n"}).items():
        p = Path(project) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "first")


def run_cli(project, *args):
    env = dict(os.environ)
    env["HOME"] = env["USERPROFILE"] = str(project)  # never touch the real home dir
    return subprocess.run(
        [sys.executable, str(FM), "--project", str(project), *args],
        capture_output=True, text=True, env=env, encoding="utf-8",
    )


class ProjectCase(unittest.TestCase):
    """A test case with a fresh temp project directory (not a git repo)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name).resolve()

    def tearDown(self):
        self._tmp.cleanup()

    def write_custom(self, name, text):
        d = self.project / ".formations" / "formations"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.toml").write_text(text, encoding="utf-8")


def deep(f):
    return copy.deepcopy(f)
