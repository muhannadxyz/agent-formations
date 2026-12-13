"""Worktrees for agents that work at the same time (contest entrants, hub helpers, team
mates, swarm workers): one git worktree and branch each."""
from __future__ import annotations

from pathlib import Path

from .common import FormationError
from .store import _git, _git_out, _locked, _no_links, fdir, is_git_repo, is_under, load_run, log_event, save_run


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
    return builders[:n]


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


__all__ = ["make_worktrees", "remove_worktrees", "worktree_root"]
