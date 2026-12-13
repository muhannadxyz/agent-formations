"""Test files: the name pattern, and which locked (pre-existing) test files a run changed.

The hook stops the edit tools from changing a test file that existed before the
run, but a shell command can still change one. Git records every change, so the
check here compares the run's start commit with what the agent has now.
"""
from __future__ import annotations

import re
from pathlib import Path

from .store import _git, _git_out, _is_branch, _is_commit, is_git_repo

# Keep identical to TEST_RE in scripts/hook.py.
TEST_RE = re.compile(
    r"(^|/)(tests?|spec|__tests__|testdata|fixtures|__snapshots__)/"
    r"|(^|/)(test_[^/]*\.py|conftest\.py|pytest\.ini|tox\.ini|tests\.py)$"
    r"|_test\.(py|go|[jt]sx?|mjs|cjs)$|_spec\.rb$|\.test\.([jt]sx?|mjs|cjs)$|\.spec\.[^/]+$"
    r"|(?-i:[A-Za-z0-9_$](Tests?\.java|Test\.kt))$",  # Java/Kotlin names are case-sensitive: FooTest.java
    re.IGNORECASE)


def is_test_path(path: str) -> bool:
    return bool(TEST_RE.search(path))


def _diff_names(repo: Path, *args: str) -> list[str] | None:
    """Paths from `git diff --name-only -z --no-renames <args>`; a rename shows its old path too."""
    r = _git(repo, "diff", "--name-only", "-z", "--no-renames", "--end-of-options", *args)
    if r is None or r.returncode != 0:
        return None
    return [p for p in r.stdout.split("\0") if p]


def _existed(repo: Path, start: str, path: str) -> bool:
    r = _git(repo, "cat-file", "-e", "--end-of-options", f"{start}:{path}")
    return r is not None and r.returncode == 0


def locked_tests_changed(project: Path, run: dict, agent: str | None = None) -> list[str]:
    """Test files that existed at the run's start commit and differ now.

    For an agent with its own worktree this is its branch HEAD plus uncommitted
    changes in that worktree (or its branch alone once the worktree is gone);
    otherwise it is the main checkout's HEAD plus working tree. Deleted and
    renamed-away test files count. Paths are relative to the repo root.
    Outside git, or with no start commit, the answer is [].
    """
    project = Path(project)
    start = run.get("start_commit")
    if not start or not _is_commit(start) or not is_git_repo(project):
        return []
    wt = (run.get("worktrees") or {}).get(agent) if agent else None
    if wt:
        base = wt.get("base") or start
        if not _is_commit(base):
            return []
        place = wt.get("path")
        if isinstance(place, str) and place and Path(place).is_dir() and is_git_repo(Path(place)):
            repo, names = Path(place), _diff_names(Path(place), base)
        elif _is_branch(wt.get("branch")) and wt.get("branch") \
                and _git_out(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{wt['branch']}"):
            repo, names = project, _diff_names(project, base, f"refs/heads/{wt['branch']}")
        else:
            return []
    else:
        repo, names = project, _diff_names(project, start)
    return sorted({p for p in names or [] if is_test_path(p) and _existed(repo, start, p)})


__all__ = ["TEST_RE", "is_test_path", "locked_tests_changed"]
