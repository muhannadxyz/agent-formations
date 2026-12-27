"""Worktrees for agents that work at the same time (contest entrants, hub helpers, team
mates, swarm workers): one git worktree and branch each."""
from __future__ import annotations

import re
from pathlib import Path

from .common import FormationError
from .parallel import covers
from .store import (_git, _git_out, _locked, _no_links, fdir, find_agent, is_git_repo, is_under, load_run, log_event,
                    save_run)

# Files a test run or an install leaves behind: never part of an agent's work.
BUILD_RE = re.compile(r"(^|/)(__pycache__|node_modules|\.pytest_cache|\.venv)/|\.pyc$")
# Git hooks don't run for these commits: an agent could have changed one in its copy. The checks run after merging.
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")


def worktree_root(project: Path, rid: str) -> Path:
    return fdir(project) / "worktrees" / rid


def _safe_place(project: Path, path: Path) -> None:
    """Refuse a worktree folder that is (or goes through) a link, or that resolves outside .formations/worktrees."""
    _no_links(path)
    if not is_under(path, fdir(project) / "worktrees"):
        raise FormationError(f"{path} is not inside .formations/worktrees, so no worktree is made there. "
                             "Fix: delete whatever is at that path and try again.")


def _entrants(run: dict, n: int | None) -> list[dict]:
    builders = [a for a in run.get("agents", []) if a.get("kind") in ("builder", "worker")]
    if n is None:
        return builders
    if n < 1 or n > len(builders):
        raise FormationError(f"run {run['id']} has {len(builders)} agent(s) that change files, so {n} worktree(s) "
                             "cannot be made. "
                             f"Fix: ask for 1 to {len(builders)}.")
    parts = run.get("parts") or {}  # agents with a part come first, so nobody who has work is left without a copy
    return sorted(builders, key=lambda a: a["id"] not in parts)[:n]


def make_worktrees(project: Path, rid: str, n: int, warnings: list[str] | None = None) -> list[dict]:
    """Create (or reuse) `.formations/worktrees/<rid>/<entrant>` on branch `formation/<rid>-<entrant>`.

    Each worktree starts from the project's current commit (the run branch).
    The main checkout is never switched or changed. Returns
    [{"id", "path", "branch"}]; warnings are appended to `warnings` if given.
    """
    project = Path(project)
    with _locked(project):
        run = load_run(project, rid)
        if not is_git_repo(project):
            raise FormationError("agents working at the same time need git, and this project is not a git repo. "
                                 "Fix: run `git init` and commit, or use critic-pair or solo.")
        base = _git_out(project, "rev-parse", "HEAD")
        if not base:
            raise FormationError("the project has no commit yet, so there is nothing to copy into worktrees. "
                                 "Fix: make a first commit.")
        # a project can be a subfolder of a bigger repo: each copy holds the whole repo,
        # and the agent works in the same subfolder of its copy
        prefix = (_git_out(project, "rev-parse", "--show-prefix") or "").strip("/")
        warnings = warnings if warnings is not None else []
        if _git_out(project, "status", "--porcelain"):
            warnings.append("uncommitted changes are not in the entrant worktrees; "
                            f"commit them on {run.get('branch') or 'the current branch'} first if entrants need them")
        out = []
        top = fdir(project) / "worktrees"
        for a in _entrants(run, n):
            path = worktree_root(project, run["id"]) / a["id"]
            branch = f"formation/{run['id']}-{a['id']}"
            _safe_place(project, path)
            if not (path / ".git").exists():
                _no_links(top)
                top.mkdir(mode=0o700, exist_ok=True)
                _safe_place(project, path.parent)
                path.parent.mkdir(mode=0o700, exist_ok=True)
                _safe_place(project, path)
                has_branch = _git_out(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
                args = ["worktree", "add", "-q", str(path), branch] if has_branch else \
                       ["worktree", "add", "-q", "-b", branch, str(path), base]
                r = _git(project, *args)
                if r is None or r.returncode != 0:
                    err = r.stderr.strip() if r is not None else "git not found"
                    raise FormationError(f"could not create the worktree for {a['id']} ({err}). "
                                         "Fix: run `git worktree prune` and try again.")
            out.append({"id": a["id"], "path": str(path / prefix if prefix else path), "root": str(path),
                        "branch": branch,
                        "base": _git_out(path, "merge-base", "--end-of-options", "HEAD", base) or base})
        if prefix:
            run["git_prefix"] = prefix
        known = dict(run.get("worktrees") or {})  # asking for fewer copies never forgets the others
        known.update({w["id"]: {k: w[k] for k in ("path", "root", "branch", "base")} for w in out})
        run["worktrees"] = known
        save_run(project, run)
        log_event(project, "worktrees", {"base": base, "entrants": out, "warnings": warnings}, rid=run["id"])
    return out


def remove_worktrees(project: Path, rid: str) -> list[str]:
    """Remove a run's entrant worktrees, keeping their branches. Refuses to drop uncommitted work."""
    project = Path(project)
    with _locked(project):
        run = load_run(project, rid)
        removed, problems = [], []
        for aid, w in sorted((run.get("worktrees") or {}).items()):
            root = w.get("root", w["path"])
            if Path(root).exists():
                _safe_place(project, Path(root))
                r = _git(project, "worktree", "remove", root)
                if r is None or r.returncode != 0:
                    problems.append(f"{aid}: {r.stderr.strip() if r is not None else 'git not found'}")
                    continue
            removed.append(aid)
        _git(project, "worktree", "prune")
        if problems:
            raise FormationError("some worktrees were kept: " + "; ".join(problems)
                                 + ". Fix: commit or discard the work in them, then run this again.")
        run["worktrees"] = {}
        save_run(project, run)
        log_event(project, "worktrees-removed", {"entrants": removed}, rid=run["id"])
        return removed


def _copy_of(project: Path, run: dict, who: str) -> tuple[str, dict]:
    aid = find_agent(run, who)["id"]
    w = (run.get("worktrees") or {}).get(aid)
    if not w or not Path(w.get("root", w["path"])).is_dir():
        raise FormationError(f"{aid} has no copy of the project. Fix: make the copies with `fm.py worktrees <run> <n>`.")
    root = Path(w.get("root", w["path"]))
    _safe_place(project, root)
    if _git_out(root, "symbolic-ref", "--short", "HEAD") != w["branch"]:
        raise FormationError(f"{aid}'s copy is not on its own branch {w['branch']}. Fix: switch it back, then try again.")
    return aid, w


def _own_files(run: dict, aid: str) -> list[str] | None:
    """The files this agent was given (its part, or the queue tasks it finished); None means any file."""
    if isinstance(run.get("queue"), list):
        return [f for x in run["queue"] if x.get("worker") == aid and x.get("state") == "done"
                for f in x.get("files", [])]
    part = (run.get("parts") or {}).get(aid)
    return part.get("files", []) if part else None


def save_copy(project: Path, who: str, message: str | None = None) -> dict:
    """Commit an agent's work in its own copy, on its own branch: only the files it was given.

    Returns {"id", "commit" (None if there was nothing to save), "files", "left_out"}.
    """
    project = Path(project)
    with _locked(project):
        run = load_run(project)
        aid, w = _copy_of(project, run, who)
        root, prefix = w.get("root", w["path"]), (run.get("git_prefix") or "")
        r = _git(root, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
        if r is None or r.returncode != 0:
            raise FormationError(f"could not read {aid}'s copy. Fix: run `git status` in {root} to see why.")
        changed = [x[3:] for x in r.stdout.split("\0") if len(x) > 3]
        own = _own_files(run, aid)

        def is_own(p: str) -> bool:
            if prefix and not p.startswith(prefix + "/"):
                return False
            rel = p[len(prefix) + 1:] if prefix else p
            return own is None or any(covers(a, rel) for a in own)
        changed = [p for p in changed if not BUILD_RE.search(p)]
        files = [p for p in changed if is_own(p)]
        out = {"id": aid, "commit": None, "files": files, "left_out": [p for p in changed if p not in files]}
        if files:
            names = [f":(top,literal){p}" for p in files]
            text = " ".join(str(message or "work").split())[:200]
            for args in (("add", "-A", "--", *names),
                         (*NO_HOOKS, "commit", "-q", "-m", f"{aid}: {text}", "--", *names)):
                r = _git(root, *args)
                if r is None or r.returncode != 0:
                    err = (r.stderr.strip() or r.stdout.strip()) if r is not None else "git not found"
                    raise FormationError(f"could not save {aid}'s work ({err}). Fix: solve that in {root}, then try again.")
            out["commit"] = _git_out(root, "rev-parse", "--short", "HEAD")
        log_event(project, "copy-saved", out, aid)
        return out


def update_copy(project: Path, who: str) -> str:
    """Bring the run branch (the merged work of all agents) into an agent's copy, for its next round."""
    project = Path(project)
    with _locked(project):
        run = load_run(project)
        aid, w = _copy_of(project, run, who)
        root = w.get("root", w["path"])
        if not run.get("branch"):
            raise FormationError("this run has no branch to update from. Fix: start it in a git project.")
        r = _git(root, *NO_HOOKS, "merge", "-q", "--no-edit", run["branch"])
        if r is None or r.returncode != 0:
            err = (r.stderr.strip() or r.stdout.strip()) if r is not None else "git not found"
            _git(root, "merge", "--abort")
            raise FormationError(f"could not bring {run['branch']} into {aid}'s copy ({err}). "
                                 f"Fix: save its work first (`fm.py copy save {aid}`); if it still conflicts, ask the person.")
        head = _git_out(root, "rev-parse", "--short", "HEAD") or ""
        log_event(project, "copy-updated", {"commit": head}, aid)
        return head


__all__ = ["save_copy", "update_copy", "make_worktrees", "remove_worktrees", "worktree_root"]
