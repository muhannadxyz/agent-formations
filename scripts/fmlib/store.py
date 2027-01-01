"""Run files under .formations/, events, agent state, mode, and git."""
from __future__ import annotations

import contextlib
import errno
import json
import os
import re
import tempfile
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .common import FormationError, _pos_int
from .formations import NAME_RE
from .planning import AGENT_STATES

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

# ---------------------------------------------------------------------------
# Run files
# ---------------------------------------------------------------------------

MODES = ("pick", "suggest", "decide")
_LOCK_DEPTH = 0


def fdir(project: Path) -> Path:
    return Path(project) / ".formations"


NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _no_links(path: Path) -> None:
    """Refuse to write through a symbolic link anywhere from `path` up to the .formations folder.

    A cloned repo could ship links in .formations/ that point at files elsewhere.
    """
    p = Path(path)
    while True:
        if p.is_symlink():
            raise FormationError(f"{p} is a symbolic link, so Agent Formations won't write there. "
                                 "Fix: delete the link (it may have come with a cloned repo).")
        if p.name == ".formations" or p.parent == p:
            return
        p = p.parent


def _open_new(path: Path, flags: int):
    """Open for writing without following a link at `path` itself (or above it, up to .formations)."""
    _no_links(path.parent)
    if path.is_symlink():
        path.unlink()
    return os.open(path, flags | os.O_CREAT | NOFOLLOW, 0o600)


def _ensure_fdir(project: Path) -> Path:
    d = fdir(project)
    _no_links(d)
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    _no_links(d / "runs")
    (d / "runs").mkdir(mode=0o700, exist_ok=True)
    gi = d / ".gitignore"
    if gi.is_symlink() or not gi.exists():
        _write_atomic(gi, "*\n")
    return d


# a run id is <date>-<time>-<formation name>, as _new_run_id makes it (a "-2" suffix is part of the name shape)
RUN_ID_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[a-z0-9]+(?:-[a-z0-9]+)*")
HEX_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
BRANCH_RE = re.compile(r"formation/[a-z0-9][a-z0-9._-]*")


def is_run_id(rid) -> bool:
    return isinstance(rid, str) and RUN_ID_RE.fullmatch(rid) is not None


def check_run_id(rid) -> str:
    if not is_run_id(rid):
        raise FormationError(f"{str(rid)[:80]!r} is not a run id. Fix: run ids look like 20250101-120000-solo; "
                             "see `fm.py records` for the runs in this project.")
    return rid


def run_dir(project: Path, rid: str) -> Path:
    return fdir(project) / "runs" / check_run_id(rid)


def is_under(path: Path, root: Path) -> bool:
    """`path`, with links and `..` resolved, is inside `root` (also resolved)."""
    try:
        Path(os.path.realpath(path)).relative_to(os.path.realpath(root))
        return True
    except ValueError:
        return False


def _is_name(v) -> bool:
    return isinstance(v, str) and NAME_RE.match(v) is not None


def _is_commit(v) -> bool:
    return v is None or (isinstance(v, str) and HEX_RE.fullmatch(v) is not None)


def _is_branch(v) -> bool:
    return v is None or (isinstance(v, str) and BRANCH_RE.fullmatch(v) is not None and ".." not in v)


def run_problems(project: Path, run, rid: str) -> list[str]:
    """What in a run's state breaks the rules for run files (empty list = fine).

    Ids are names (lower case letters, digits, dashes); commits are full hex ids;
    branches are formation/...; worktree folders sit where make_worktrees puts them.
    """
    if not isinstance(run, dict) or run.get("id") != rid:
        return ["its id does not match its folder"]
    out = []
    agents = run.get("agents")
    if not isinstance(agents, list) or not all(isinstance(a, dict) and _is_name(a.get("id")) for a in agents):
        out.append("agent ids must be lower case letters, digits and dashes")
    amap = run.get("agent_map", {})
    if not isinstance(amap, dict) or not all(_is_name(v) for v in amap.values()):
        out.append("agent_map values must be agent ids")
    parts = run.get("parts", {})
    if parts is not None and (not isinstance(parts, dict) or not all(_is_name(k) for k in parts)):
        out.append("parts must be keyed by agent ids")
    if not _is_commit(run.get("start_commit")):
        out.append("start_commit must be a full commit id")
    if not _is_branch(run.get("branch")):
        out.append("branch must be formation/<run>")
    if run.get("from_run") is not None and not is_run_id(run.get("from_run")):
        out.append("from_run must be a run id")
    prefix = run.get("git_prefix")
    if prefix is not None and (not isinstance(prefix, str) or not prefix or prefix.startswith("/")
                               or any(x in ("", ".", "..") for x in prefix.split("/"))):
        out.append("git_prefix must be a plain relative folder")
        prefix = None
    wts = run.get("worktrees", {})
    if wts is not None and not isinstance(wts, dict):
        out.append("worktrees must be a table")
        wts = {}
    top = os.path.join(os.path.realpath(project), ".formations", "worktrees", rid)
    for aid, w in (wts or {}).items():
        if not _is_name(aid) or not isinstance(w, dict):
            out.append("worktrees must be keyed by agent ids")
            continue
        root, path = w.get("root", w.get("path")), w.get("path")
        ok_root = isinstance(root, str) and os.path.realpath(root) == os.path.join(top, aid)
        ok_path = ok_root and isinstance(path, str) and os.path.normpath(path) in (
            {os.path.normpath(root), os.path.normpath(os.path.join(root, prefix))} if prefix
            else {os.path.normpath(root)})
        if not (ok_root and ok_path):
            out.append(f"worktree {aid} must be in .formations/worktrees/{rid}/{aid}")
        if not _is_commit(w.get("base")):
            out.append(f"worktree {aid} base must be a full commit id")
        if not (isinstance(w.get("branch"), str) and _is_branch(w["branch"])):
            out.append(f"worktree {aid} branch must be formation/<run>-<agent>")
    return out


def _lock_file(fh) -> None:
    """Wait until this process alone holds the lock file (`_unlock_file`, or closing it, lets go)."""
    if fcntl is not None:
        fcntl.flock(fh, fcntl.LOCK_EX)
        return
    while True:  # msvcrt's own waiting lock gives up after ten tries, one second apart
        try:
            fh.seek(0)  # the lock covers the byte at the current position
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EDEADLK):
                raise
            time.sleep(0.02)


def _unlock_file(fh) -> None:
    if fcntl is not None:
        fcntl.flock(fh, fcntl.LOCK_UN)
        return
    fh.seek(0)
    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


@contextlib.contextmanager
def _locked(project: Path, create: bool = False):
    """Process-wide, re-entrant lock on .formations/ (hooks may run in parallel).

    Without `create`, a project with no .formations/ folder gets the usual
    "no active run" error and nothing is written.
    """
    global _LOCK_DEPTH
    if _LOCK_DEPTH:
        _LOCK_DEPTH += 1
        try:
            yield
        finally:
            _LOCK_DEPTH -= 1
        return
    if not create and not fdir(project).is_dir():
        load_run(project)  # raises the clear "no active run" error
    d = _ensure_fdir(project)
    with os.fdopen(_open_new(d / ".lock", os.O_WRONLY | os.O_APPEND), "a") as fh:
        _lock_file(fh)
        _LOCK_DEPTH = 1
        try:
            yield
        finally:
            _LOCK_DEPTH = 0
            _unlock_file(fh)


def _replace(tmp, path) -> None:
    """os.replace, waiting up to two seconds on Windows, which refuses while another program (the live
    view, a virus scanner) has the file open."""
    for _ in range(100 if os.name == "nt" else 0):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.02)
    os.replace(tmp, path)


def _write_atomic(path: Path, text: str) -> None:
    """Write a new file and rename it over `path` (the rename replaces a link, never follows it)."""
    _no_links(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        _replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def js_dump(var: str, obj) -> str:
    """`window.<var> = <json>;` safe to load with a <script> tag."""
    return f"window.{var} = " + json.dumps(obj, ensure_ascii=True, indent=1).replace("</", "<\\/") + ";\n"


_TRACKED: dict[str, bool] = {}


def formations_tracked(project: Path) -> bool:
    """True when git tracks any file under the project's .formations/ folder (checked once per process).

    Run state, settings and custom formations must come from this machine, never from the repo itself.
    """
    key = os.path.realpath(project)
    if key not in _TRACKED:
        r = _git(Path(project), "ls-files", "--", ".formations")
        _TRACKED[key] = bool(r is not None and r.returncode == 0 and r.stdout.strip())
    return _TRACKED[key]


def tracked_error(what: str) -> FormationError:
    return FormationError(f"git tracks files under .formations/ in this project, so Agent Formations "
                          f"won't {what} here. Fix: remove them from git with `git rm -r --cached .formations` "
                          "and commit, then try again.")


def active_id(project: Path) -> str | None:
    if formations_tracked(project):
        return None
    p = fdir(project) / "active"
    try:
        rid = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return rid if is_run_id(rid) else None


def clear_active(project: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        (fdir(project) / "active").unlink()


def clear_stale_active(project: Path) -> str | None:
    """If .formations/active names a run whose folder is gone, clear it; return that id."""
    rid = active_id(project)
    if rid and not run_dir(project, rid).is_dir():
        clear_active(project)
        return rid
    return None


def stale_notice(rid: str) -> str:
    return f"notice: run {rid} was no longer active because its folder .formations/runs/{rid} is missing; cleared it."


def load_run(project: Path, rid: str | None = None) -> dict:
    """The run's state (the active run by default); clear FormationError if missing."""
    rid = rid or active_id(project)
    if not rid:
        raise FormationError("no active run. Fix: start one with `fm.py start <formation> --task \"...\"`.")
    p = run_dir(project, rid) / "run.json"
    try:
        run = json.loads(p.read_text(encoding="utf-8"))
        problems = run_problems(project, run, rid)
        if not problems:
            return run
        why = ("its file .formations/runs/{0}/run.json has values that are not allowed ({1})"
               .format(rid, "; ".join(problems)))
    except FileNotFoundError:
        why = "its folder .formations/runs/{0} was deleted".format(rid)
    except (OSError, ValueError):
        why = "its file .formations/runs/{0}/run.json is unreadable or damaged".format(rid)
    hint = ("delete the file .formations/active, then start a new run"
            if rid == active_id(project) else "pick another run")
    raise FormationError(f"run {rid} cannot be loaded: {why}. Fix: {hint}.")


def save_run(project: Path, run: dict) -> None:
    d = run_dir(project, run["id"])
    if not d.is_dir():
        raise FormationError(f"run {run['id']} folder is missing. Fix: delete .formations/active and start again.")
    run["updated"] = _now_iso()
    _write_atomic(d / "run.json", json.dumps(run, indent=1))
    _write_atomic(d / "live.js", js_dump("FORMATION_LIVE", run))
    _update_index(project)


def valid_run(project: Path, rid: str) -> dict | None:
    """The run's state if its id and run.json follow the rules, else None (no error)."""
    if not is_run_id(rid):
        return None
    try:
        r = json.loads((run_dir(project, rid) / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return None if run_problems(project, r, rid) else r


def _update_index(project: Path) -> None:
    runs_dir = fdir(project) / "runs"
    act = active_id(project)
    rows = []
    for d in sorted(p for p in runs_dir.iterdir() if p.is_dir() and not p.is_symlink()):
        r = valid_run(project, d.name)
        if r is None:
            continue
        rows.append({"id": r.get("id", d.name), "formation": r.get("formation"), "task": r.get("task"),
                     "started": r.get("started"), "state": r.get("state"),
                     "active": d.name == act, "from_run": r.get("from_run")})
    _write_atomic(runs_dir / "index.js", js_dump("FORMATION_RUNS", rows))


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_events(project: Path, rid: str | None = None) -> list[dict]:
    rid = rid or load_run(project)["id"]
    p = run_dir(project, rid) / "events.jsonl"
    out = []
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    for line in lines:
        with contextlib.suppress(ValueError):
            ev = json.loads(line)
            if isinstance(ev, dict):
                out.append(ev)
    return _settled_agents(project, rid, out)


def _settled_agents(project: Path, rid: str, events: list[dict]) -> list[dict]:
    """Credit each sub-agent's event to the run agent its sub-agent is now known to be.

    When several agents of one kind start together, the first match is a guess, and events logged before
    it was settled carry the guessed name. Each such event keeps the sub-agent's own id (data.cc), so the
    run's final map puts it right; the name it was logged under stays in data.logged_as."""
    if not any(isinstance(e.get("data"), dict) and e["data"].get("cc") for e in events):
        return events
    try:
        amap = load_run(project, rid).get("agent_map") or {}
    except (FormationError, OSError, ValueError):
        return events
    for ev in events:
        data = ev.get("data")
        cc = data.get("cc") if isinstance(data, dict) else None
        right = amap.get(cc) if isinstance(cc, str) else None
        if isinstance(right, str) and right != ev.get("agent"):
            data.setdefault("logged_as", ev.get("agent"))
            ev["agent"] = right
    return events


def log_event(project: Path, kind: str, data: dict, agent: str | None = None, rid: str | None = None) -> dict:
    """Append an event to the active run (or `rid`) and refresh events.js."""
    with _locked(project):
        run = load_run(project, rid)
        d = run_dir(project, run["id"])
        events = read_events(project, run["id"])
        ev = {"i": len(events), "t": _now_iso(), "ts": round(time.time(), 3), "kind": kind,
              "agent": agent, "round": run.get("round", 1), "data": data or {}}
        with os.fdopen(_open_new(d / "events.jsonl", os.O_WRONLY | os.O_APPEND), "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(ev) + "\n")
        events.append(ev)
        _write_atomic(d / "events.js", js_dump("FORMATION_EVENTS", events))
        return ev


def find_agent(run: dict, who: str) -> dict:
    for a in run["agents"]:  # an agent's id always wins over another agent's name
        if who == a["id"]:
            return a
    for a in run["agents"]:
        if who in (a["name"], a["label"]):
            return a
    raise FormationError(f"no agent '{who}' in run {run['id']}. "
                         f"Fix: use one of {', '.join(a['id'] for a in run['agents'])}.")


def full_id(run: dict, aid: str) -> str:
    """An agent's own ID: no other agent in any run of the project has it."""
    return f"{run['id']}/{aid}"


def tool_ids(run: dict, aid: str) -> list[tuple[str, bool]]:
    """(the ID the AI tool gave it, sure) for every sub-agent that worked as this agent, oldest first.
    A new round can start a new sub-agent. Not sure means it was matched by a guess at start-up."""
    guesses = {**(run.get("unsure") or {}), **(run.get("guessed") or {})}
    return [(cc, cc not in guesses) for cc, a in (run.get("agent_map") or {}).items() if a == aid]


def is_guess(run: dict, aid: str) -> bool:
    """Is the sub-agent working as this agent still matched only by a guess?"""
    ids = tool_ids(run, aid)
    return bool(ids) and not ids[-1][1]


def set_agent(project: Path, agent_id: str, state: str, note: str | None = None) -> dict:
    if state not in AGENT_STATES:
        raise FormationError(f"state '{state}' is unknown. Fix: use one of {', '.join(AGENT_STATES)}.")
    with _locked(project):
        run = load_run(project)
        a = find_agent(run, agent_id)
        a["state"] = state
        if note is not None:
            a["note"] = note
        save_run(project, run)
        log_event(project, "agent", {"state": state, "note": note}, a["id"])
        return a


def set_round(project: Path, n: int) -> None:
    if not _pos_int(n):
        raise FormationError("round must be a positive whole number. Fix: pass e.g. `fm.py round 2`.")
    with _locked(project):
        run = load_run(project)
        run["round"] = n
        save_run(project, run)
        log_event(project, "round", {"round": n, "of": run.get("round_cap") or run.get("limits", {}).get("rounds")})


def _settings_path(project: Path) -> Path:
    return fdir(project) / "settings.json"


def get_mode(project: Path) -> str:
    if formations_tracked(project):
        return "suggest"
    try:
        mode = json.loads(_settings_path(project).read_text(encoding="utf-8")).get("mode")
    except (OSError, ValueError, AttributeError):
        mode = None
    return mode if mode in MODES else "suggest"


def set_mode(project: Path, mode: str) -> None:
    if mode not in MODES:
        raise FormationError(f"mode '{mode}' is unknown. Fix: use one of {', '.join(MODES)}.")
    _ensure_fdir(project)
    try:
        settings = json.loads(_settings_path(project).read_text(encoding="utf-8"))
        if not isinstance(settings, dict):
            settings = {}
    except (OSError, ValueError):
        settings = {}
    settings["mode"] = mode
    _write_atomic(_settings_path(project), json.dumps(settings, indent=1))


# ---------------------------------------------------------------------------
# Git (only ever on the project; never writes to main)
# ---------------------------------------------------------------------------

def _git(project: Path, *args: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _git_out(project: Path, *args: str) -> str | None:
    r = _git(project, *args)
    return r.stdout.strip() if r is not None and r.returncode == 0 else None


def is_git_repo(project: Path) -> bool:
    return _git_out(project, "rev-parse", "--is-inside-work-tree") == "true"


def _prepare_branch(project: Path, rid: str, keep_branch: str | None) -> tuple[str | None, str | None, list[str]]:
    """Create and check out formation/<rid>, keeping uncommitted changes."""
    warnings: list[str] = []
    if not is_git_repo(project):
        warnings.append("this project is not a git repo, so no formation branch was made; "
                        "changes are made in place")
        return None, None, warnings
    start_commit = _git_out(project, "rev-parse", "HEAD")
    if _git_out(project, "status", "--porcelain"):
        warnings.append("uncommitted changes were kept and carried onto the formation branch")
    current = _git_out(project, "branch", "--show-current")
    if keep_branch and _is_branch(keep_branch) and current == keep_branch:
        return keep_branch, start_commit, warnings
    branch = f"formation/{rid}"
    r = _git(project, "checkout", "-q", "-b", branch)
    if r is None or r.returncode != 0:
        err = (r.stderr.strip() if r is not None else "git not found")
        raise FormationError(f"could not create branch {branch} ({err}), and the work must not land on "
                             f"{current or 'the current branch'}. Fix: resolve the git problem above (for example "
                             "a branch named 'formation' blocks formation/<id>), then start again.")
    return branch, start_commit, warnings


