#!/usr/bin/env python3
"""Agent Formations hook (stdlib only). Claude Code runs it for
PreToolUse, PostToolUse, PostToolUseFailure, SubagentStart, SubagentStop,
TaskCreated, TaskCompleted and TeammateIdle with the hook JSON on stdin.

- No active run: exit 0 at once and write nothing.
- PreToolUse: deny edits to test files that existed before the run, and any
  edit by a critic, judge or reader (a reader runs no commands either);
  remember Bash start times (for check durations). MCP tools that write
  files count as edits.
- PostToolUse: record a `tool` event (the facts hand-off notes and blame use).
  Claude Code sends no exit code for Bash here: success means exit 0, unless
  the response names a code or says the command was interrupted (unknown).
- PostToolUseFailure: record a failed `tool` event; for Bash the exit code is
  read from the error text ("Exit code N"), else 1.
- SubagentStart / SubagentStop: map Claude Code's agent id to the run's agent
  and set its state. The main session's Agent call (PreToolUse, blocked only
  when the run's agents-at-once limit is full) names the run agent in its
  `description`; SubagentStart pairs the
  new sub-agent with that call through Claude Code's start record
  (`subagents/agent-<id>.meta.json`) when it is there, else with the oldest
  waiting call that fits.
- PreToolUse also keeps parallel agents apart: while agents work in their own
  worktrees, a sub-agent edits only inside its own copy and only the files of
  its part or queue task; and a sub-agent may run fm.py only for
  `queue next` / `queue done`.
- In a watched run (`--watch`) PreToolUse also denies a sub-agent's call that reaches for secrets,
  production or something destructive, and asks the person when the main session makes one.
- TaskCreated / TaskCompleted / TeammateIdle (agent teams): recorded, never
  blocked. Usage is not measured here; Claude Code's /usage and
  /cost show it.

- Codex and Hermes Agent send the same events in slightly different words; `fmlib/codex.py` and
  `.hermes-plugin/` turn them into these and add `host` and `task` (the name the agent was started with).

It must never break Claude Code: every internal problem ends in exit 0. If
the run can't be checked, a sub-agent's edits and commands are denied (the
main session is never blocked).
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

TEST_RE = re.compile(
    r"(^|/)(tests?|spec|__tests__|testdata|fixtures|__snapshots__)/"
    r"|(^|/)(test_[^/]*\.py|conftest\.py|pytest\.ini|tox\.ini|tests\.py)$"
    r"|_test\.(py|go|[jt]sx?|mjs|cjs)$|_spec\.rb$|\.test\.([jt]sx?|mjs|cjs)$|\.spec\.[^/]+$"
    r"|(?-i:[A-Za-z0-9_$](Tests?\.java|Test\.kt))$",  # Java/Kotlin names are case-sensitive: FooTest.java
    re.IGNORECASE)
WINDOWS = os.name == "nt"
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")
NO_EDIT_KINDS = ("critic", "judge", "reader")
NO_BASH_KINDS = ("reader",)
WRITER_KINDS = ("builder", "worker")
# other tools (MCP): an edit if they name a path and carry content, or their name says they change files
PATH_KEYS = ("file_path", "path", "notebook_path", "filename", "destination", "target", "source")
WRITE_KEYS = ("content", "new_string", "edits", "text", "data", "new_source")
WRITE_WORDS = {"write", "edit", "create", "move", "delete", "rename", "remove"}
TEXT_MAX = 4000
OUTPUT_LINES = 20
OUTPUT_MAX = 8000
SPAWN_TOOLS = ("Agent", "Task")  # "Task" is the Agent tool's older name
SPAWN_KEEP = 600      # seconds a main-session Agent call waits for its SubagentStart
SPAWN_MAX = 20
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
META_MAX = 65536


def find_project(payload: dict) -> Path | None:
    """The project with an active run: CLAUDE_PROJECT_DIR, else cwd or a parent of it."""
    cands = []
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        cands.append(Path(env))
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        p = Path(cwd)
        cands += [p, *p.parents]
    for c in cands:
        try:
            if (c / ".formations" / "active").is_file():
                return c
        except OSError:
            continue
    return None


def rel_path(project: Path, cwd: str | None, path) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        p = Path(cwd or project) / p
    p = Path(os.path.normpath(p))
    try:
        return p.relative_to(project.resolve()).as_posix()
    except ValueError:
        try:
            return p.resolve().relative_to(project.resolve()).as_posix()
        except (ValueError, OSError):
            return str(p)


def _abs(project: Path, cwd, path) -> Path | None:
    if not isinstance(path, str) or not path:
        return None
    p = Path(path)
    if not p.is_absolute():
        p = Path(cwd or project) / p
    return Path(os.path.normpath(p))


def _rel_to(project: Path, p: Path) -> str | None:
    """`p` relative to the project, or None. Matches the project folder by identity, not by spelling,
    so a path spelled in another letter case (macOS, Windows) still counts."""
    for base in (project, project.resolve()):
        try:
            return p.relative_to(base).as_posix()
        except ValueError:
            continue
    try:
        proj = os.stat(project)
    except OSError:
        return None
    parts = []
    q = Path(os.path.normpath(p))
    while q.parent != q:
        try:
            st = os.stat(q)
            if (st.st_dev, st.st_ino) == (proj.st_dev, proj.st_ino):
                return "/".join(reversed(parts)) or "."
        except OSError:
            pass
        parts.append(q.name)
        q = q.parent
    return None


def _place_of(project: Path, run: dict, p: Path) -> tuple[str, str] | None:
    rel = _rel_to(project, p)
    parts = rel.split("/") if rel else []
    ids = {a["id"] for a in run["agents"]}
    if (len(parts) >= 4 and parts[:2] == [".formations", "worktrees"]
            and parts[2] == run.get("id") and parts[3] in ids):
        inner = "/".join(parts[4:])
        prefix = run.get("git_prefix")
        if prefix:  # the project is a subfolder of the repo: paths count from that subfolder
            inner = inner[len(prefix) + 1:] if inner.startswith(prefix + "/") else "../" + inner
        return parts[3], inner
    return None


def worktree_place(project: Path, run: dict, path: Path | None) -> tuple[str, str] | None:
    """(agent id, path inside its copy) if `path` is in `.formations/worktrees/<run>/<agent>/`.
    The path as written decides; `real_place` gives the place after following links."""
    if path is None:
        return None
    return _place_of(project, run, path)


def real_place(project: Path, run: dict, path: Path | None) -> tuple[str, str] | None:
    """Like `worktree_place`, for the real location (links followed; a new file's deepest existing folder)."""
    if path is None:
        return None
    return _place_of(project, run, Path(os.path.realpath(path)))


def _places(project: Path, run: dict, payload: dict) -> tuple:
    """(worktree place of the tool's cwd, worktree place of its file path); each (agent, inner path) or None."""
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    in_cwd = worktree_place(project, run, _abs(project, None, cwd))
    in_file = None
    if payload.get("host") and in_cwd is None and _is_sub(payload):
        in_cwd = _cd_place(project, run, cwd, ti.get("command"))
    for k in PATH_KEYS:
        in_file = in_file or worktree_place(project, run, _abs(project, cwd, ti.get(k)))
    return in_cwd, in_file


def _cd_place(project: Path, run: dict, cwd, command) -> tuple[str, str] | None:
    """Codex and Hermes agents all start in the project folder: a command that begins with `cd <copy>` works there."""
    m = re.match(r"\s*cd\s+(?:'([^']+)'|\"([^\"$`]+)\"|([^\s;&|'\"$`]+))\s*(?:&&|;|\n|$)", command) \
        if isinstance(command, str) else None
    return worktree_place(project, run, _abs(project, cwd, next(g for g in m.groups() if g))) if m else None


def _suffix(agent_type) -> str | None:
    if not isinstance(agent_type, str) or not agent_type:
        return None
    return agent_type.rsplit(":", 1)[-1]


def _is_sub(payload: dict) -> bool:
    return isinstance(payload.get("agent_id"), str) and bool(payload.get("agent_id"))


def _agent(run: dict, aid) -> dict | None:
    return next((a for a in run["agents"] if a["id"] == aid), None)


def _observe(run: dict, aid: str, places: list) -> str | None:
    """An agent whose start-up match was a guess: a call inside the copy it was matched to confirms the
    match (returns that agent); calls elsewhere are only noted."""
    unsure = run.get("unsure") or {}
    mine = (run.get("agent_map") or {}).get(aid)
    if aid not in unsure or mine is None:
        return None
    if any(p == mine for p in places):
        del unsure[aid]
        run["_dirty"] = True
        return mine
    seen = unsure[aid].setdefault("seen", [])
    for p in places:
        if p not in seen:
            seen.append(p)
            run["_dirty"] = True
    return None


def _in_use(run: dict, target: str, aid: str) -> bool:
    """Has someone other than `aid` already acted as `target`?"""
    amap = run.get("agent_map") or {}
    unsure = run.get("unsure") or {}
    finished = run.get("finished") or []
    for k, v in amap.items():
        if v != target or k == aid or k in finished:
            continue
        if k not in unsure or target in unsure[k].get("seen", []):
            return True
    return any(isinstance(x, dict) and x.get("worker") == target for x in run.get("queue") or [])


def _settle(run: dict, aid: str, target: str, payload: dict) -> bool:
    """Match an agent that was not told apart at start-up (or not matched at all) to the copy it works in.

    Only into a copy of the same kind of agent, never for checkers, never into a finished agent's slot
    or one someone else already uses. Returns True if the map changed."""
    suffix = _suffix(payload.get("agent_type"))
    if suffix in NO_EDIT_KINDS:
        return False
    amap = run.setdefault("agent_map", {})
    unsure = run.setdefault("unsure", {})
    mine = amap.get(aid)
    if (mine is not None and aid not in unsure) or mine == target or aid in (run.get("finished") or []):
        return False
    tgt = _agent(run, target)
    if tgt is None or tgt.get("kind") not in WRITER_KINDS or tgt.get("state") not in ("waiting", "working"):
        return False
    finished = run.get("finished") or []
    holders = [k for k, v in amap.items() if v == target and k != aid and k not in finished]
    if mine is not None:
        cur = _agent(run, mine) or {}
        if (cur.get("kind"), cur.get("role")) != (tgt.get("kind"), tgt.get("role")):
            return False
    elif holders or (payload.get("agent_type") not in ("general-purpose", None, "")
                     and suffix not in (tgt.get("kind"), tgt.get("role"))):
        return False
    if _in_use(run, target, aid):
        return False
    for h in holders:  # an unconfirmed guess: swap
        amap[h] = mine
    amap[aid] = target
    unsure.pop(aid, None)
    if tgt["state"] == "waiting":
        tgt["state"] = "working"
        run.setdefault("_wake", []).append(target)
    run["_dirty"] = True
    return True


# --- Agent calls: the main session names the run agent each sub-agent is for ---------------------------

def _agent_names(a: dict) -> set[str]:
    return {x.lower() for x in (a.get("id"), a.get("name"), a.get("label")) if isinstance(x, str) and x}


def spawn_target(run: dict, ti: dict) -> str | None:
    """The run agent an Agent call is for: its `description` (or team `name`) equal to an agent's id, name
    or label (any letter case), else the first prompt line naming an agent, if it names exactly one."""
    agents = run.get("agents") or []
    if ti.get("task_name"):
        from fmlib import codex
        return codex.agent_for(run, ti["task_name"])
    for key in ("description", "name"):
        v = ti.get(key)
        if isinstance(v, str) and v.strip():
            hits = [a["id"] for a in agents if v.strip().lower() in _agent_names(a)]
            if len(hits) == 1:
                return hits[0]
    prompt = ti.get("prompt")
    if not isinstance(prompt, str):
        return None
    for line in prompt.splitlines()[:50]:
        hits = set()
        for a in agents:
            for n in (a.get("id"), a.get("name")):
                if isinstance(n, str) and n and re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", line,
                                                          re.IGNORECASE):
                    hits.add(a["id"])
        if hits:
            return hits.pop() if len(hits) == 1 else None
    return None


def _live_spawns(run: dict) -> list:
    now = time.time()
    out = []
    for s in run.get("spawns") or []:
        if (isinstance(s, dict) and isinstance(s.get("tool_use_id"), str) and isinstance(s.get("aid"), str)
                and isinstance(s.get("time"), (int, float)) and 0 <= now - s["time"] <= SPAWN_KEEP):
            out.append(s)
    return out


def _fits(run: dict, target: str, agent_type) -> bool:
    """Could a sub-agent of `agent_type` be the run agent `target`?"""
    a = _agent(run, target)
    if a is None:
        return False
    suffix = _suffix(agent_type)
    if suffix in (a.get("kind"), a.get("role"), a.get("id")):
        return True
    # the documented general-purpose fallback is only for builders and workers
    return agent_type in ("general-purpose", None, "") and a.get("kind") in WRITER_KINDS


def _free(run: dict, target: str, cc: str) -> bool:
    """`target` waits for a new sub-agent and no other live sub-agent holds it."""
    a = _agent(run, target)
    if a is None or a.get("state") != "waiting":
        return False
    finished = run.get("finished") or []
    return not any(v == target and k != cc and k not in finished for k, v in (run.get("agent_map") or {}).items())


def meta_path(payload: dict, cc) -> Path | None:
    """Where Claude Code keeps a sub-agent's start record: next to the main transcript,
    `<session id>/subagents/agent-<agent id>.meta.json`."""
    tp = payload.get("transcript_path")
    if not (isinstance(tp, str) and tp and isinstance(cc, str) and SAFE_ID.match(cc)):
        return None
    sid = payload.get("session_id")
    if not (isinstance(sid, str) and SAFE_ID.match(sid)):
        sid = Path(tp).stem
        if not SAFE_ID.match(sid):
            return None
    return Path(tp).parent / sid / "subagents" / f"agent-{cc}.meta.json"


def read_meta(path, agent_type) -> str | None:
    """The Agent call id in a start record, or None. The format is not documented: anything unexpected
    (missing, too big, not JSON, another agent type) gives None."""
    if not isinstance(path, (str, Path)) or not path:
        return None
    try:
        with open(path, "rb") as fh:
            raw = fh.read(META_MAX + 1)
        if len(raw) > META_MAX:
            return None
        meta = json.loads(raw)
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    tid, at = meta.get("toolUseId"), meta.get("agentType")
    if not (isinstance(tid, str) and tid):
        return None
    if at is not None and _suffix(at) != _suffix(agent_type):
        return None
    return tid


def _same_call_type(entry: dict, agent_type) -> bool:
    """Could a sub-agent of `agent_type` come from this Agent call? Its type matches the call's
    subagent_type, or (a teammate) the call's name."""
    want = entry.get("type")
    if not isinstance(want, str):
        return True  # noted before calls carried their type
    if _suffix(agent_type) == _suffix(want):
        return True
    return isinstance(entry.get("name"), str) and agent_type == entry["name"]


def _take_spawn(run: dict, payload: dict, cc: str) -> tuple[str, bool, str] | None:
    """(run agent, sure, Agent call id) for a starting sub-agent from the main session's Agent calls.
    The start record names the call when it exists; else the oldest waiting call that fits, sure only
    when it is the only one and no other agent of that kind is still a guess."""
    agent_type = payload.get("agent_type")
    spawns = _live_spawns(run)
    ok = [s for s in spawns
          if _same_call_type(s, agent_type) and _fits(run, s["aid"], agent_type) and _free(run, s["aid"], cc)]
    if not ok:
        return None
    tid = read_meta(meta_path(payload, cc), agent_type)
    pick = next((s for s in ok if s["tool_use_id"] == tid), None) if tid else None
    if tid and pick is None:
        return None  # its start record names another call: not one of these
    sure = pick is not None
    if pick is None:
        pick = ok[0]
        unsure, amap, finished = run.get("unsure") or {}, run.get("agent_map") or {}, run.get("finished") or []
        kind = _kind_of(run, pick["aid"])
        batch = [k for k in unsure if k != cc and k not in finished and _kind_of(run, amap.get(k)) == kind]
        sure = len(ok) == 1 and not batch
    run["spawns"] = [s for s in spawns if s is not pick]
    used = run.setdefault("spawned", {})
    used[pick["tool_use_id"]] = pick["aid"]
    for k in list(used)[:-50]:
        used.pop(k, None)
    return pick["aid"], sure, pick["tool_use_id"]


def _confirm_by_meta(run: dict, cc: str) -> None:
    """A sub-agent whose start-up match was a guess: if its start record now names the Agent call it came
    from, take that call's agent (swapping with a guessed holder). A slot someone else is sure of, or
    already uses, is never taken."""
    unsure = run.get("unsure") or {}
    u = unsure.get(cc)
    if not isinstance(u, dict) or not u.get("meta"):
        return
    tid = read_meta(u["meta"], u.get("type"))
    if not tid:
        return
    pend = next((s for s in _live_spawns(run) if s["tool_use_id"] == tid), None)
    target = pend["aid"] if pend else (run.get("spawned") or {}).get(tid)
    amap = run.setdefault("agent_map", {})
    mine = amap.get(cc)
    if not isinstance(target, str):
        return
    if target == mine:
        del unsure[cc]
        run["_dirty"] = True
        return
    tgt = _agent(run, target)
    if tgt is None or tgt.get("state") not in ("waiting", "working") or not _fits(run, target, u.get("type")):
        return
    if mine is not None:
        cur = _agent(run, mine) or {}
        if (cur.get("kind"), cur.get("role")) != (tgt.get("kind"), tgt.get("role")):
            return
    finished = run.get("finished") or []
    holders = [k for k, v in amap.items() if v == target and k != cc and k not in finished]
    if any(h not in unsure for h in holders) or _in_use(run, target, cc):
        return
    for h in holders:
        if mine is None:
            amap.pop(h, None)
        else:
            amap[h] = mine
    amap[cc] = target
    del unsure[cc]
    if pend:
        run["spawns"] = [s for s in _live_spawns(run) if s is not pend]
    if tgt["state"] == "waiting":
        tgt["state"] = "working"
        run.setdefault("_wake", []).append(target)
    run["_dirty"] = True


def _over_parallel(fm, run: dict, target: str) -> str | None:
    """A reason to refuse starting `target` when the run's agents-at-once limit is already full, else None.
    Busy = agents working now plus Agent calls still on their way to a SubagentStart."""
    busy = {a["id"] for a in run.get("agents") or [] if a.get("state") == "working"}
    busy |= {s["aid"] for s in _live_spawns(run)}
    busy.discard(target)
    most = fm.parallel_of(run.get("limits") or {})
    if len(busy) < most:
        return None
    return (f"Agent Formations: this run allows {most} agents at once and {len(busy)} are already started "
            f"({', '.join(sorted(busy))}), so {target} was not started. Start it when one of them has "
            "stopped. If one has really stopped but still shows as working, mark it with "
            "`fm.py agent <id> failed --note 'stopped'` first.")


def pre_spawn(fm, project: Path, payload: dict, ti: dict) -> None:
    """The main session is starting a sub-agent: note which run agent it is for. The only refusal is a
    start past the run's agents-at-once limit; sub-agents' Agent calls are not noted."""
    tid = payload.get("tool_use_id")
    if _is_sub(payload) or not (isinstance(tid, str) and tid):
        return
    with fm.locked(project):
        run = fm.load_run(project)
        target = spawn_target(run, ti)
        if target:
            reason = _over_parallel(fm, run, target)
            if reason:
                _deny(reason)
                return
        old = run.get("spawns") or []
        spawns = [s for s in _live_spawns(run) if s["tool_use_id"] != tid and s["aid"] != target]
        if target:
            st = ti.get("subagent_type") if isinstance(ti.get("subagent_type"), str) else "general-purpose"
            entry = {"tool_use_id": tid, "aid": target, "time": time.time(), "type": st}
            if isinstance(ti.get("name"), str) and ti["name"]:
                entry["name"] = ti["name"]
            spawns.append(entry)
        spawns = spawns[-SPAWN_MAX:]
        if spawns != old:
            run["spawns"] = spawns
            run["_dirty"] = True
        _commit(fm, project, run, quiet=True)


def _cc_key(x) -> str | None:
    """A sub-agent id as hooks and the Agent tool's reply spell it, with or without an `agent-` prefix."""
    if not isinstance(x, str) or not x:
        return None
    return x[6:] if x.startswith("agent-") else x


def _claim_slot(run: dict, cc: str, target: str) -> None:
    """Give `target` to sub-agent `cc` for sure: a holder that was only a guess takes `cc`'s old slot."""
    amap = run.setdefault("agent_map", {})
    unsure = run.setdefault("unsure", {})
    finished = run.get("finished") or []
    mine = amap.get(cc)
    for h in [k for k, v in amap.items() if v == target and k != cc and k not in finished]:
        if mine is None:
            amap.pop(h, None)
        else:
            amap[h] = mine
            unsure.setdefault(h, {"seen": []})
    amap[cc] = target
    unsure.pop(cc, None)
    tgt = _agent(run, target)
    if tgt is not None and tgt.get("state") == "waiting":
        tgt["state"] = "working"
        run.setdefault("_wake", []).append(target)
    run["_dirty"] = True


def _name_finished(run: dict, cc: str, target: str) -> None:
    """A finished sub-agent's id came back naming the run agent it really was, but its start-up match was
    a guess: give it `target`. A guessed holder of `target` from the same round takes the old slot, and
    the two agents' states swap, so only the one that finished is done. A sure match is never moved."""
    guessed = run.get("guessed") or {}
    if cc not in guessed:
        return
    amap, unsure, finished = run["agent_map"], run.get("unsure") or {}, run.get("finished") or []
    mine, rnd = amap[cc], guessed[cc]
    if mine != target:
        holders = [k for k, v in amap.items() if v == target and k != cc]
        if any(k not in finished and k not in unsure for k in holders):
            return  # a live sub-agent is that agent for sure
        for h in holders:
            if h in unsure or guessed.get(h) == rnd:
                amap[h] = mine
        amap[cc] = target
        old, new = _agent(run, mine), _agent(run, target)
        if old and new and old["state"] == "done" and new["state"] in ("waiting", "working"):
            old["state"], new["state"] = new["state"], "done"
            run.setdefault("_wake", []).extend([mine, target])
    del guessed[cc]
    run["_dirty"] = True


def _confirm_launch(run: dict, payload: dict) -> None:
    """The main session's Agent call came back naming the sub-agent it started (`agentId`). That settles
    which run agent the sub-agent is, even when several of the same kind started together and their
    start-up match was a guess. If the sub-agent has not started yet, the match waits in run["launched"]."""
    tid = payload.get("tool_use_id")
    resp = payload.get("tool_response")
    if _is_sub(payload) or payload.get("tool_name") not in SPAWN_TOOLS or not isinstance(tid, str):
        return
    if not isinstance(resp, dict):
        return
    key = _cc_key(resp.get("agentId"))
    if not key:
        return
    pend = next((s for s in _live_spawns(run) if s["tool_use_id"] == tid), None)
    target = pend["aid"] if pend else (run.get("spawned") or {}).get(tid)
    if not isinstance(target, str) or _agent(run, target) is None:
        return
    amap = run.setdefault("agent_map", {})
    cc = next((k for k in amap if _cc_key(k) == key), None)
    if cc is None:
        launched = run.setdefault("launched", {})
        launched[key] = target
        for k in list(launched)[:-50]:
            launched.pop(k, None)
        run["_dirty"] = True
        return
    if cc in (run.get("finished") or []):
        _name_finished(run, cc, target)  # the main session waited for it, so its id comes this late
        return
    if amap.get(cc) != target or cc in (run.get("unsure") or {}):
        _claim_slot(run, cc, target)


def _drop_spawn(run: dict, payload: dict) -> None:
    """The main session's Agent call has ended: its waiting entry, if still there, is no longer needed."""
    tid = payload.get("tool_use_id")
    if _is_sub(payload) or payload.get("tool_name") not in SPAWN_TOOLS or not isinstance(tid, str):
        return
    resp = payload.get("tool_response")
    if isinstance(resp, dict) and resp.get("status") in ("teammate_spawned", "async_launched"):
        return  # the call only started it: its SubagentStart may still be on the way
    spawns = run.get("spawns") or []
    keep = [s for s in spawns if not (isinstance(s, dict) and s.get("tool_use_id") == tid)]
    if len(keep) != len(spawns):
        run["spawns"] = keep
        run["_dirty"] = True


def attribute(run: dict, payload: dict, project: Path | None = None, settle: bool = False) -> tuple[str, str]:
    """(agent id, how) for a tool event.

    SubagentStart matches each sub-agent to a run agent. When several agents
    of the same kind start together the match is a guess: such an agent's
    first edit or command inside a copy (its cwd, or else its file path)
    settles which agent it is (`settle`), swapping with an unconfirmed holder
    of that slot. A match SubagentStart was sure of is never moved, and a
    slot already in use or finished is never taken. "worktree" means settled
    or confirmed now; "hook" comes from the map or the agent type,
    "inferred" from the one working agent, else ("main", "main"). Changes
    to the run are flagged in run["_dirty"] (see `_commit`).
    """
    aid = payload.get("agent_id")
    amap = run.get("agent_map", {})
    if project is not None and isinstance(aid, str) and aid and aid not in (run.get("finished") or []):
        _confirm_by_meta(run, aid)
        in_cwd, in_file = _places(project, run, payload)
        places = [p[0] for p in (in_cwd, in_file) if p]
        got = _observe(run, aid, places)
        if got:
            return got, "worktree"
        if settle and places and len(set(places)) == 1 and _settle(run, aid, places[0], payload):
            return places[0], "worktree"
    if isinstance(aid, str) and aid in amap:
        return amap[aid], "hook"
    held = set()
    if isinstance(aid, str) and aid:
        # a sub-agent we have no match for is not an agent another sub-agent already holds
        held = {v for k, v in amap.items() if k != aid and k not in (run.get("finished") or [])}
    suffix = _suffix(payload.get("agent_type"))
    if suffix:
        for want in ("role", "kind"):
            hits = [a for a in run["agents"]
                    if a.get(want) == suffix and a["state"] == "working" and a["id"] not in held]
            if len(hits) == 1:
                return hits[0]["id"], "hook"
    if not aid and (amap or run.get("finished")):
        return "main", "main"  # this Claude Code names its sub-agents, so a call without an id is the main session's
    working = [a for a in run["agents"] if a["state"] == "working" and a["id"] not in held]
    if len(working) == 1:
        return working[0]["id"], "inferred"
    return "main", "main"


def _save_quiet(project: Path, run: dict) -> None:
    """Write run.json only. The live view's files are refreshed by the next full save or event."""
    from fmlib import store
    d = store.run_dir(project, run["id"])
    if not d.is_dir():
        raise store.FormationError(f"run {run['id']} folder is missing.")
    run["updated"] = store._now_iso()
    store._write_atomic(d / "run.json", json.dumps(run, indent=1))


def _commit(fm, project: Path, run: dict, quiet: bool = False) -> None:
    """Save the run if `attribute` (or the caller, via run["_dirty"]) changed it."""
    wake = run.pop("_wake", [])
    if not run.pop("_dirty", False):
        return
    if quiet and not wake:
        _save_quiet(project, run)
    else:
        fm.save_run(project, run)
    for w in wake:
        fm.log_event(project, "agent", {"state": _agent(run, w)["state"], "note": None}, w)


def _kind_of(run: dict, aid) -> str | None:
    a = _agent(run, aid)
    return a.get("kind") if a else None


DENIED = []  # the reasons this hook call was refused for, if any


def _deny(reason: str) -> None:
    DENIED.append(reason)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


def _tail(text: str) -> str:
    lines = text.splitlines()[-OUTPUT_LINES:]
    return "\n".join(lines)[-OUTPUT_MAX:]


def in_formations(project: Path, path: Path | None, run: dict | None = None, me: str | None = None) -> bool:
    """Is `path` (as given, or after following links) inside the project's .formations/ folder,
    other than inside `me`'s own copy?"""
    if path is None:
        return False
    for p in (path, Path(os.path.realpath(path))):
        rel = _rel_to(project, p)
        if rel is None:
            continue
        low = rel.lower()
        if (low == ".formations" or low.startswith(".formations/")) and not _in_own_copy(run, rel, me):
            return True
    return False


def _in_own_copy(run: dict | None, rel: str, me: str | None) -> bool:
    """Inside .formations/worktrees/<this run>/<me>/, where `me` has a copy."""
    parts = rel.split("/")
    if not run or not me or len(parts) < 5 or [x.lower() for x in parts[:2]] != [".formations", "worktrees"]:
        return False
    return parts[2] == run.get("id") and parts[3] == me and me in (run.get("worktrees") or {})


def _test_names(project: Path, full: Path, rel: str) -> list[str]:
    """The path as given and, after following symlinks, the real file it names."""
    real = Path(os.path.realpath(full))
    return [rel, _rel_to(project, real) or str(real)]


FM_RE = re.compile(r"fm\W*\.\W*py|fmlib", re.IGNORECASE)
CHAIN_CHARS = set(";|&`$<>(){}\\\n\r*?[]~!#")
QID_RE = re.compile(r"^q\d+$")


def _names_fm(cmd) -> bool:
    """Does the command name fm.py or fmlib, however it is written?"""
    return isinstance(cmd, str) and bool(FM_RE.search(re.sub(r"[\"'\\]", "", cmd)))


def _mask_known_paths(cmd: str, project: Path | None) -> str:
    """Blank out the real project and plugin paths, which may hold characters like ( ) & ! #,
    so only the rest of the command is checked for shell tricks. $, ` and \\ are never
    blanked, except the \\ in a real Windows path."""
    known = [Path(__file__).resolve().parent / "fm.py"]
    if project is not None:
        known += [Path(project), Path(project).resolve()]
    names = {str(x) for x in known}
    if WINDOWS:  # its paths hold \\, may be written with / instead, and ignore letter case
        names |= {k.replace("\\", "/") for k in names}
    for k in sorted(names, key=len, reverse=True):
        if WINDOWS and not set(k) & set("$`"):
            cmd = re.sub(re.escape(k), "P", cmd, flags=re.IGNORECASE)
        elif not (set(k) & set("$`\\")):
            cmd = cmd.replace(k, "P")
    return cmd


def _outside_single_quotes(cmd: str) -> str:
    """The command without its single-quoted texts, which the shell takes as they are."""
    out, quote = [], ""
    for c in cmd:
        if quote == "'":
            if c == "'":
                quote = ""
            elif c in "\r\n":
                out.append(c)
            continue
        if c == "'" and not quote:
            quote = c
            continue
        if c == '"':
            quote = "" if quote else c
        out.append(c)
    return "".join(out) + (quote if quote == "'" else "")


def fm_guard(payload: dict, ti: dict, me: str, project: Path | None = None) -> str | None:
    """Sub-agents may use fm.py only as `fm.py [--project P] queue next <me>`,
    `... queue done <me> <qN> [--failed] [--note TEXT]`, `... finds read <me> [page]`, `... board read <me>` or
    `... board post <me> <kind> TEXT [--confirms bN] [--fact N]`, alone on the line. Run state is the main session's."""
    if not (isinstance(payload.get("agent_id"), str) and payload.get("agent_id")):
        return None
    cmd = ti.get("command")
    if not _names_fm(cmd):
        return None
    deny = ("Agent Formations: only the main session runs fm.py. A worker may run exactly "
            f"`python3 <...>/fm.py --project <folder> queue next {me}` or "
            f"`... queue done {me} <task id>` (optionally --failed --note \"why\"), alone on the line. "
            f"An investigator may run `... board read {me}` or `... board post {me} clue 'text'` "
            "(optionally --confirms b3 --fact 12). "
            f"A checker may run `... finds read {me}` (and a page number).")
    known = _mask_known_paths(cmd, project)
    if "'" not in str(project or "") + str(Path(__file__).resolve()):  # a path with a ' in it would hide where quotes end
        known = _outside_single_quotes(known)
    if CHAIN_CHARS & set(known):
        return deny + (" This one was refused because something else is on the line. Run it alone, with no pipe, `&&`, "
                       "`;` or redirect, and put the text in single quotes with no apostrophe in it.")
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return deny
    from fmlib.common import file_name, python_words
    n = python_words(toks)
    if not n or len(toks) < n + 4 or file_name(toks[n]) != "fm.py":
        return deny
    rest = toks[n + 1:]
    if rest[:1] == ["--project"]:
        rest = rest[2:]
    if rest[:2] == ["queue", "next"] and rest[2:] == [me]:
        return None
    if rest == ["board", "read", me]:
        return None
    if rest[:3] == ["finds", "read", me] and (len(rest) == 3 or (len(rest) == 4 and re.fullmatch(r"\d{1,3}", rest[3]))):
        return None
    if rest[:3] == ["board", "post", me] and len(rest) in (5, 7, 9) and rest[3] in ("clue", "idea", "dead-end") \
            and not rest[4].startswith("-"):
        opts = {"--confirms": r"b\d+", "--fact": r"\d+"}
        if all(k in opts and re.fullmatch(opts[k], v) for k, v in zip(rest[5::2], rest[6::2])):
            return None
    if rest[:2] == ["queue", "done"] and len(rest) >= 4 and rest[2] == me and QID_RE.match(rest[3]):
        tail = rest[4:]
        if tail[:1] == ["--failed"]:
            tail = tail[1:]
        if tail == [] or (len(tail) == 2 and tail[0] == "--note"):
            return None
    return deny


def _words(name: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name)}


def edit_paths(tool, ti: dict) -> list | None:
    """None if the call changes no files; else the paths it names (possibly none)."""
    if tool == "apply_patch":  # Codex: one call can change several files
        return list(ti.get("paths") or [])
    if tool in EDIT_TOOLS:
        return [ti.get("notebook_path") if tool == "NotebookEdit" else ti.get("file_path")]
    if not isinstance(tool, str) or tool == "Bash":
        return None
    paths = [ti[k] for k in PATH_KEYS if isinstance(ti.get(k), str) and ti.get(k)]
    if (paths and any(k in ti for k in WRITE_KEYS)) or _words(tool.rsplit("__", 1)[-1]) & WRITE_WORDS:
        return paths
    return None


LINK_REASON = ("Agent Formations: agents may only edit inside their own copy, and this path leads somewhere "
               "else once links are followed. Change the real file inside your own folder.")


def _edit_reason(fm, project: Path, run: dict, payload: dict, raw, aid: str, how: str) -> str | None:
    """Why this sub-agent or main-session edit of `raw` is refused, or None."""
    is_sub = _is_sub(payload)
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    rel = rel_path(project, cwd, raw)
    full_abs = _abs(project, cwd, raw)
    in_file = worktree_place(project, run, full_abs)
    if is_sub and in_file != real_place(project, run, full_abs):
        return LINK_REASON
    not_allowed = None
    if is_sub and in_file:
        not_allowed = fm.edit_allowed(run, in_file[0], in_file[1])
    elif is_sub and how != "main":
        not_allowed = fm.edit_allowed(run, aid, rel or "")
        real = _rel_to(project, Path(os.path.realpath(full_abs))) if full_abs else None
        if not not_allowed and real and real != rel:
            not_allowed = fm.edit_allowed(run, aid, real)
    if is_sub and in_formations(project, full_abs, run, aid):
        return ("Agent Formations: .formations/ holds the run's own records and only the main session's "
                "fm.py changes it. Change your project files instead.")
    if is_sub and in_file and in_file[0] != aid:
        return (f"Agent Formations: this file is in {in_file[0]}'s copy, not yours"
                f"{' (' + aid + ')' if how != 'main' else ''}. Change only files in your own folder; "
                "`cd` into it first.")
    if is_sub and run.get("worktrees") and not in_file:
        return ("Agent Formations: agents in this run each work in their own copy of the project. "
                "Change files only inside the folder your prompt gave you.")
    if not_allowed:
        return "Agent Formations: " + not_allowed
    if rel:
        full = Path(rel) if Path(rel).is_absolute() else project / rel
        created = run.setdefault("created_files", [])
        if not full.exists():
            if rel not in created:
                created.append(rel)
                run["_dirty"] = True
        elif any(TEST_RE.search(c) and c not in created for c in _test_names(project, full, rel)):
            return (f"Agent Formations: {rel} is (or links to) an existing test file and builders never edit "
                    "existing tests. Add a new test file, or ask the person to change this one.")
    return None


TEST_RUN = re.compile(r"(?:^|[\s;&(])(?:npm(?: run)? test|yarn test|pnpm test|node --test|npx (?:jest|vitest|mocha)"
                      r"|pytest|(?:python3?|py(?: -3)?) -m (?:pytest|unittest)|go test|cargo test|make test)\b")
SLEEP = re.compile(r"(?:^|[;&]\s*)sleep\s+(\d+)")


def habit_guard(fm, run: dict, command) -> str | None:
    """Two habits that cost a sub-agent its proof or its time: a test run piped into `tail` or
    `grep` (the exit code is then the last command's, so the claim can't be proven), and a teammate
    waiting with `sleep` for another teammate's work instead of a message."""
    if not isinstance(command, str):
        return None
    if TEST_RUN.search(command) and fm.piped(command):
        return ("Agent Formations: run the tests without a pipe, so the exit code proves the result. "
                "The output is recorded already; use the test tool's quiet option for less of it, or "
                "start the command with `set -o pipefail;`.")
    m = SLEEP.search(command)
    if m and int(m.group(1)) >= 20 and run.get("engine") == "shared":
        return ("Agent Formations: don't wait with sleep. Message the teammate you're waiting for "
                "(SendMessage) and end your turn; their reply wakes you.")
    return None


def _pre_bash(fm, project: Path, payload: dict, ti: dict) -> None:
    is_sub = _is_sub(payload)
    tid = payload.get("tool_use_id")
    if not is_sub and not (isinstance(tid, str) and tid):
        return
    reason, how = None, "main"
    with fm.locked(project):
        run = fm.load_run(project)
        if is_sub:
            aid, how = attribute(run, payload, project, settle=True)
            kind = _kind_of(run, aid) if how != "main" else None
            suffix = _suffix(payload.get("agent_type"))
            if payload.get("reads") is not None and kind in NO_BASH_KINDS:
                reason = None  # Codex has no Read tool: a reader opens files with commands that only read
            elif payload.get("host") == "codex" and kind in NO_BASH_KINDS:
                reason = ("Agent Formations: a reader only opens files. Use one plain command such as "
                          "`sed -n '1,120p' file`, `cat file` or `rg text`, with no redirects or variables.")
            elif suffix in NO_BASH_KINDS or kind in NO_BASH_KINDS:
                reason = ("Agent Formations: a reader only reads files; it runs no commands. "
                          "Report what you found instead.")
            else:
                reason = fm_guard(payload, ti, aid, project) or habit_guard(fm, run, ti.get("command"))
                if reason is None and _names_fm(ti.get("command")) \
                        and (run.get("unsure") or {}).pop(payload["agent_id"], None) is not None:
                    run["_dirty"] = True  # it acted as `aid` through fm.py: the match is confirmed
            if reason:
                _commit(fm, project, run, quiet=True)
                fm.log_event(project, "denied", {"tool_name": "Bash", "command": str(ti.get("command", ""))[:TEXT_MAX],
                                                 "reason": reason, "attributed": how}, aid)
        if not reason and isinstance(tid, str) and tid:
            pending = run.setdefault("bash_started", {})
            pending[tid] = time.time()
            for k in list(pending)[:-50]:  # keep it small
                pending.pop(k, None)
            run["_dirty"] = True
        _commit(fm, project, run, quiet=True)
    if reason:
        _deny(reason)


# Tools a formation role lists; a sub-agent playing a role may use only the ones its role lists.
ROLE_TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "Bash", "WebFetch", "WebSearch")
# Other tools that run commands or reach outside the project count as Bash for a role's list.
COMMAND_TOOLS = ("PowerShell",)


def _role_checked(tool, edits: bool) -> bool:
    return isinstance(tool, str) and (tool in ROLE_TOOLS or tool in COMMAND_TOOLS or edits
                                      or tool.startswith("mcp__"))


def _role_tool_reason(run: dict, aid: str, tool: str, edits: bool) -> str | None:
    """Why the role `aid` plays may not use `tool`, or None. Edit-like tools need Edit or Write."""
    agent = next((a for a in run.get("agents", []) if a.get("id") == aid), None)
    allowed = agent.get("tools") if agent else None
    if not isinstance(allowed, list):
        return None
    if tool in ROLE_TOOLS:
        ok = tool in allowed
    elif edits:  # NotebookEdit, MultiEdit, MCP tools that change files
        ok = bool({"Edit", "Write"} & set(allowed))
    elif tool in COMMAND_TOOLS or tool.startswith("mcp__"):
        ok = "Bash" in allowed
    else:
        return None
    if ok:
        return None
    return (f"Agent Formations: the {agent.get('role') or aid} role may only use "
            f"{', '.join(allowed) or 'no tools'}; {tool} is not one of them.")


def _sub_spawn_check(fm, project: Path, payload: dict, tool: str) -> None:
    """A run agent may not start sub-agents of its own: the main session starts every agent."""
    with fm.locked(project):
        run = fm.load_run(project)
        aid, how = attribute(run, payload, project)
        _commit(fm, project, run, quiet=True)
        if how == "main":
            return
        reason = ("Agent Formations: agents in a formation don't start sub-agents of their own. "
                  "Finish your part and report back; the main session starts every agent.")
        fm.log_event(project, "denied", {"tool_name": tool, "reason": reason, "attributed": how}, aid)
    _deny(reason)


def _role_tool_check(fm, project: Path, payload: dict, tool: str, edits: bool) -> bool:
    """Deny (and log) a sub-agent's tool that its role doesn't list. True if denied."""
    with fm.locked(project):
        run = fm.load_run(project)
        aid, how = attribute(run, payload, project, settle=edits or tool in EDIT_TOOLS or tool == "Bash")
        reason = _role_tool_reason(run, aid, tool, edits) if how in ("hook", "worktree", "inferred") else None
        _commit(fm, project, run, quiet=True)
        if reason:
            fm.log_event(project, "denied", {"tool_name": tool, "reason": reason, "attributed": how}, aid)
    if reason:
        _deny(reason)
    return bool(reason)


def _watch_check(fm, project: Path, payload: dict, tool, ti: dict) -> bool:
    """A watched run (`--watch`): hold back a call that reaches for secrets, production or something
    destructive. A sub-agent's is denied; the main session's is put to the person. True if held back."""
    with fm.locked(project):
        run = fm.load_run(project)
        if not run.get("watch"):
            return False
        is_sub = _is_sub(payload)
        own = tool == "Bash" and _names_fm(ti.get("command"))
        if own and is_sub and fm_guard(payload, ti, attribute(run, payload, project)[0], project) is None:
            return False  # the run's own queue or board
        guard = fm.guard_reason(run, tool, ti, edit_paths(tool, ti), project, bookkeeping=own and not is_sub)
        if guard is None:
            return False
        aid, how = attribute(run, payload, project)
        _commit(fm, project, run, quiet=True)
        data = {"tool_name": tool, "guard": guard, "attributed": how}
        if tool == "Bash":
            data["command"] = str(ti.get("command", ""))[:TEXT_MAX]
        else:
            data["file_path"] = rel_path(project, payload.get("cwd"), ti.get("file_path") or ti.get("path"))
        if is_sub:
            data["reason"] = (f"Agent Formations: the watcher holds this back, because {guard}. Don't look for a way "
                              "around it. If the task needs it, say so in your claims and the person decides.")
        ask = not is_sub and payload.get("host") != "codex"  # Codex hooks can refuse a call but not ask about it
        if not is_sub and not ask:
            data["reason"] = (f"Agent Formations watcher: {guard}. Ask the person. If they say it is part of the "
                              "task, allow that file with `fm.py watch allow`, or let them run the command.")
        fm.log_event(project, "asked" if ask else "denied", data, aid if is_sub else "main")
    if not ask:
        _deny(data["reason"])
    else:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "ask",
            "permissionDecisionReason": f"Agent Formations watcher: {guard}. Allow it only if you want this."}}))
    return True


def _reader(fm, project: Path, payload: dict) -> bool:
    """Is this Codex sub-agent playing a role that only reads files?"""
    run = fm.load_run(project)
    return _kind_of(run, (run.get("agent_map") or {}).get(payload.get("agent_id"))) in NO_BASH_KINDS


def pre_tool(fm, project: Path, payload: dict) -> None:
    tool = payload.get("tool_name")
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    if tool not in SPAWN_TOOLS and _watch_check(fm, project, payload, tool, ti):
        return
    if _is_sub(payload) and tool not in SPAWN_TOOLS:
        edits = tool not in ROLE_TOOLS and edit_paths(tool, ti) is not None
        role_tool = "Read" if tool == "Bash" and payload.get("reads") is not None and _reader(fm, project, payload) \
            else tool
        if payload.get("host") == "codex" and tool == "Bash" and role_tool == "Bash" and _reader(fm, project, payload):
            pass  # `_pre_bash` refuses it and says which commands a reader may use
        elif _role_checked(role_tool, edits) and _role_tool_check(fm, project, payload, role_tool, edits):
            return
    if tool == "Bash":
        _pre_bash(fm, project, payload, ti)
        return
    if tool in SPAWN_TOOLS:
        if _is_sub(payload):
            _sub_spawn_check(fm, project, payload, tool)
        else:
            pre_spawn(fm, project, payload, ti)
        return
    paths = edit_paths(tool, ti)
    if paths is None:
        return
    is_sub = _is_sub(payload)
    with fm.locked(project):
        run = fm.load_run(project)
        suffix = _suffix(payload.get("agent_type"))
        aid, how = attribute(run, payload, project, settle=True)
        kind = _kind_of(run, aid) if how in ("hook", "worktree") or (how == "inferred" and is_sub) else None
        reason = None
        if suffix in NO_EDIT_KINDS or kind in NO_EDIT_KINDS:
            who = suffix if suffix in NO_EDIT_KINDS else kind
            reason = (f"Agent Formations: a {who} checks or reads work and never edits files. "
                      "Report the problem with proof instead.")
        else:
            for raw in paths or [None]:
                reason = _edit_reason(fm, project, run, payload, raw, aid, how)
                if reason:
                    break
        _commit(fm, project, run, quiet=True)
        if reason:
            rel = rel_path(project, payload.get("cwd"), paths[0] if paths else None)
            fm.log_event(project, "denied", {"tool_name": tool, "file_path": rel, "reason": reason,
                                             "attributed": how}, aid)
            _deny(reason)


EXIT_RE = re.compile(r"exit code (\d+)", re.IGNORECASE)


def _exit_code(resp) -> int | None:
    """PostToolUse fires only for calls that succeeded: exit 0 unless told otherwise."""
    if not isinstance(resp, dict):
        return 0
    for key in ("exit_code", "exitCode", "returncode", "return_code"):
        v = resp.get(key)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    if resp.get("interrupted") or resp.get("unknown"):
        return None
    return 0


def _failure_code(error: str, interrupted: bool) -> int | None:
    m = EXIT_RE.search(error)
    if m:
        return int(m.group(1))
    return None if interrupted else 1


def _bash_duration(fm, project: Path, run: dict, payload: dict, data: dict) -> None:
    tid = payload.get("tool_use_id")
    started = run.get("bash_started", {}).pop(tid, None) if isinstance(tid, str) else None
    if isinstance(started, (int, float)):
        data["duration"] = round(max(0.0, time.time() - started), 3)
        fm.save_run(project, run)


def _web_data(tool, ti: dict, resp) -> dict:
    """The address a WebFetch opened or the words a WebSearch looked for; never the page's text.

    A fetch can "work" without opening the page: Claude Code hands a redirect to another site back
    instead of following it, and a server can answer with an error page. Those get `opened: false`.
    """
    if tool == "WebSearch" and isinstance(ti.get("query"), str):
        return {"query": ti["query"][:TEXT_MAX]}
    if tool != "WebFetch" or not isinstance(ti.get("url"), str):
        return {}
    code = resp.get("code") if isinstance(resp, dict) else None
    body = resp.get("result") if isinstance(resp, dict) else resp
    bad = isinstance(code, int) and not isinstance(code, bool) and not 200 <= code < 300
    moved = isinstance(body, str) and body.lstrip().startswith("REDIRECT DETECTED")
    return {"url": ti["url"][:TEXT_MAX], "opened": resp is not None and not bad and not moved}


def post_tool(fm, project: Path, payload: dict) -> None:
    tool = payload.get("tool_name")
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    resp = payload.get("tool_response")
    data = {"tool_name": tool if isinstance(tool, str) else str(tool)}
    path = ti.get("notebook_path") if tool == "NotebookEdit" else ti.get("file_path")
    rel = rel_path(project, payload.get("cwd"), path)
    if rel:
        data["file_path"] = rel
    text = None
    if tool in EDIT_TOOLS:
        if isinstance(ti.get("edits"), list):
            text = "\n".join(str(e.get("new_string", "")) for e in ti["edits"] if isinstance(e, dict))
        else:
            for key in ("new_string", "content", "new_source"):
                if isinstance(ti.get(key), str):
                    text = ti[key]
                    break
    if text is not None:
        data["text"] = text[:TEXT_MAX]
    data.update(_web_data(tool, ti, resp))
    with fm.locked(project):
        run = fm.load_run(project)
        # a call that ran (it was allowed) may settle an unconfirmed match, as at PreToolUse
        aid, how = attribute(run, payload, project, settle=tool in EDIT_TOOLS or tool == "Bash")
        _confirm_launch(run, payload)
        _drop_spawn(run, payload)
        _commit(fm, project, run)
        data["attributed"] = how
        if _is_sub(payload):
            data["cc"] = payload["agent_id"]
        if tool == "Bash":
            data["command"] = str(ti.get("command", ""))[:TEXT_MAX]
            data["exit_code"] = _exit_code(resp)
            if isinstance(resp, dict):
                out = "\n".join(str(resp.get(k) or "") for k in ("stdout", "stderr") if resp.get(k))
                if resp.get("interrupted"):
                    data["interrupted"] = True
            else:
                out = str(resp or "")
            data["output"] = _tail(out)
            if run.get("engine") == "sweep":  # the saved output is only its last lines; keep every test result
                data["tested"] = fm.tested_in(out)
            _bash_duration(fm, project, run, payload, data)
        fm.log_event(project, "tool", data, aid)


def post_tool_failure(fm, project: Path, payload: dict) -> None:
    """A tool call failed. Nothing was changed, so no edit text is kept."""
    tool = payload.get("tool_name")
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    raw = payload.get("error")
    error = raw if isinstance(raw, str) else ("" if raw is None else json.dumps(raw))
    interrupted = payload.get("is_interrupt") is True
    data = {"tool_name": tool if isinstance(tool, str) else str(tool), "failed": True}
    path = ti.get("notebook_path") if tool == "NotebookEdit" else ti.get("file_path")
    rel = rel_path(project, payload.get("cwd"), path)
    if rel:
        data["file_path"] = rel
    if interrupted:
        data["interrupted"] = True
    data.update(_web_data(tool, ti, None))
    with fm.locked(project):
        run = fm.load_run(project)
        aid, how = attribute(run, payload, project)
        _drop_spawn(run, payload)
        _commit(fm, project, run)
        data["attributed"] = how
        if _is_sub(payload):
            data["cc"] = payload["agent_id"]
        if tool == "Bash":
            data["command"] = str(ti.get("command", ""))[:TEXT_MAX]
            data["exit_code"] = _failure_code(error, interrupted)
            data["output"] = _tail(error)
            _bash_duration(fm, project, run, payload, data)
        else:
            data["error"] = _tail(error)
        fm.log_event(project, "tool", data, aid)


def host_match(fm, project: Path, payload: dict) -> None:
    """Match a Codex or Hermes sub-agent to the run agent it was started as. Its name is known before its
    first call, so there is nothing to guess."""
    from fmlib import codex
    cc = payload.get("agent_id")
    if not _is_sub(payload):
        return
    with fm.locked(project):
        run = fm.load_run(project)
        if cc in (run.get("finished") or []) or (cc in run.get("agent_map", {}) and cc not in run.get("unsure", {})):
            return
        target = codex.agent_for(run, payload.get("task"))
        if target is None:
            return
        taken = [k for k, v in (run.get("agent_map") or {}).items()
                 if v == target and k != cc and k not in (run.get("finished") or [])
                 and k not in (run.get("unsure") or {})]
        if taken:
            return  # a live sub-agent already is that agent
        _claim_slot(run, cc, target)
        run["spawns"] = [s for s in _live_spawns(run) if s["aid"] != target]
        _commit(fm, project, run)


def codex_bash_start(fm, project: Path, payload: dict) -> None:
    """Have a Codex command print its exit code: Codex's own report of the call leaves it out."""
    from fmlib import codex
    tid, ti = payload.get("tool_use_id"), payload["tool_input"]
    command = ti.get("command")
    if WINDOWS or not (isinstance(tid, str) and tid and isinstance(command, str)) or _names_fm(command):
        return
    with fm.locked(project):
        run = fm.load_run(project)
        mark = codex.add_mark(run, tid)
        _save_quiet(project, run)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                             "updatedInput": {"command": codex.wrap(command, mark)}}}))


def codex_post(fm, project: Path, payload: dict) -> None:
    """Record a finished Codex call: a command with its exit code and the files it opened, a patch file by file."""
    from fmlib import codex
    ti = payload["tool_input"]
    if payload.get("tool_name") == "apply_patch":
        for part in codex.patch_parts(str(ti.get("command") or "")):
            post_tool(fm, project, {**payload, "tool_name": part["tool"],
                                    "tool_input": {"file_path": part["path"], "content": part["text"]}})
        return
    if payload.get("tool_name") != "Bash":
        post_tool(fm, project, payload)
        return
    with fm.locked(project):
        run = fm.load_run(project)
        mark = (run.get("codex_marks") or {}).pop(payload.get("tool_use_id"), None)
        if mark:
            _save_quiet(project, run)
    out, code = codex.read_exit(payload.get("tool_response"), mark) if mark else (payload.get("tool_response"), None)
    command = codex.unwrap(ti.get("command"), mark) if mark else ti.get("command")
    resp = {"stdout": out if isinstance(out, str) else "", "exit_code": code, "unknown": code is None}
    post_tool(fm, project, {**payload, "tool_input": {**ti, "command": command}, "tool_response": resp})
    if code == 0:
        for path in codex.opened_files(command) or []:
            post_tool(fm, project, {**payload, "tool_name": "Read", "tool_input": {"file_path": path},
                                    "tool_response": {}})


HERMES_CODE_TOOLS = ("execute_code", "browser_exec")


def hermes_refusal(fm, project: Path, payload: dict) -> str | None:
    """Two things a Hermes sub-agent can do that would leave no usable record."""
    if not _is_sub(payload):
        return None
    tool, ti = payload.get("tool_name"), payload["tool_input"]
    if tool in HERMES_CODE_TOOLS:
        return (f"Agent Formations: {tool} is off for agents in a run, because the plugin can't see what the code "
                "does. Run commands with the terminal tool and change files with write_file or patch.")
    paths = edit_paths(tool, ti)
    if paths and any(isinstance(p, str) and not Path(p).is_absolute() for p in paths):
        return "Agent Formations: give the file's full path, starting with /, so it's clear which copy you change."
    return None


def host_event(fm, project: Path, payload: dict) -> None:
    """One hook call from Codex or Hermes, already in Claude Code's words."""
    event = payload.get("hook_event_name")
    host_match(fm, project, payload)
    if event == "SubagentStart":
        name = payload.get("task")
        if name is None:  # no name to go by: match it the way Claude Code's agents are
            subagent_start(fm, project, payload)
        elif payload.get("agent_id") not in (fm.load_run(project).get("agent_map") or {}):
            fm.log_event(project, "subagent", {"agent_type": name[:100], "mapped": False})
    elif event == "PostToolUse" and (payload["host"] == "codex" or payload.get("tool_name") == "apply_patch"):
        codex_post(fm, project, payload)
    else:
        if event == "PreToolUse" and payload["host"] == "hermes":
            reason = hermes_refusal(fm, project, payload)
            if reason:
                aid, _ = attribute(fm.load_run(project), payload, project)
                fm.log_event(project, "denied", {"tool_name": payload.get("tool_name"), "reason": reason}, aid)
                _deny(reason)
                return
        HANDLERS[event](fm, project, payload)
        if event == "PreToolUse" and payload["host"] == "codex" and payload.get("tool_name") == "Bash" \
                and not DENIED:
            codex_bash_start(fm, project, payload)


def subagent_start(fm, project: Path, payload: dict) -> None:
    aid_cc = payload.get("agent_id")
    agent_type = payload.get("agent_type")
    suffix = _suffix(agent_type)
    with fm.locked(project):
        run = fm.load_run(project)
        amap = run.setdefault("agent_map", {})
        unsure = run.setdefault("unsure", {})
        finished = run.get("finished") or []
        target, hits, took = None, [], None
        known = (run.get("launched") or {}).pop(_cc_key(aid_cc), None) if isinstance(aid_cc, str) else None
        if isinstance(aid_cc, str) and aid_cc in amap:
            target = amap[aid_cc]
        elif isinstance(known, str) and _agent(run, known) is not None:
            _claim_slot(run, aid_cc, known)  # the Agent call already named this sub-agent
            run.pop("_wake", None)
            run.pop("_dirty", None)
            target = known
            run["spawns"] = [s for s in _live_spawns(run) if s["aid"] != known]
        elif isinstance(aid_cc, str) and aid_cc:
            took = _take_spawn(run, payload, aid_cc)
        if took:
            target = took[0]
        elif target is None and suffix:
            for want in ("role", "kind"):
                hits = [a for a in run["agents"] if a.get(want) == suffix and a["state"] == "waiting"]
                if hits:
                    target = hits[0]["id"]
                    break
        if not target and agent_type in ("general-purpose", None, ""):
            # the documented fallback when the plugin's builder/worker types aren't available: take the
            # waiting agent only when there is no doubt which one it is
            waiting = [a for a in run["agents"] if a["state"] == "waiting"]
            writers = [a for a in waiting if a.get("kind") in WRITER_KINDS]
            pick = waiting if len(waiting) == 1 else writers if len(writers) == 1 else []
            if pick:
                target = pick[0]["id"]
        if not target:
            fm.log_event(project, "subagent", {"agent_type": agent_type, "mapped": False})
            return
        if took:
            amap[aid_cc] = target
            if not took[1]:  # a guess: its start record or its first call in a copy settles it
                unsure[aid_cc] = {"seen": [], "type": agent_type, "meta": str(meta_path(payload, aid_cc) or "")}
        elif isinstance(aid_cc, str) and aid_cc and aid_cc not in amap:
            amap[aid_cc] = target
            kind = _kind_of(run, target)
            batch = [k for k in unsure if k != aid_cc and k not in finished and _kind_of(run, amap.get(k)) == kind]
            if len(hits) > 1 or batch:  # started together with others like it: the match is a guess
                unsure[aid_cc] = {"seen": []}
        fm.save_run(project, run)
        fm.set_agent(project, target, "working")


def other_session(fm, project: Path, payload: dict) -> bool:
    """True for a call from a session that is not running this formation, such as a second chat open
    in the same folder: it is left out of the run. The session whose `fm.py` command first reaches the
    hook after the run starts (the `fm.py start` call itself) owns the run. Sub-agents and teammates
    always belong to it."""
    sid = payload.get("session_id")
    if _is_sub(payload) or not (isinstance(sid, str) and sid):
        return False
    with fm.locked(project):
        run = fm.load_run(project)
        owner = run.get("session")
        if isinstance(owner, str) and owner:
            return sid != owner
        ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
        cmd = ti.get("command")
        if payload.get("tool_name") == "Bash" and isinstance(cmd, str) and "fm.py" in cmd:
            run["session"] = sid
            fm.save_run(project, run)
    return False


def subagent_stop(fm, project: Path, payload: dict) -> None:
    """Mark the run's agent done. No transcript is read; in a Fan-out merged the json list that ends the
    agent's last message is kept as its finds or outcomes. Its slot stays taken until the
    main session marks that agent waiting again and starts a new sub-agent for it.
    A real teammate stops every time it goes idle to wait for a message and starts again when one
    comes: its TeammateIdle (see `team_event`) marks it waiting; `fm stop --result done` marks it done.
    Where agent teams don't run (the desktop app starts teammates as plain sub-agents), no
    TeammateIdle comes, and a finished one stays done."""
    aid_cc = payload.get("agent_id")
    with fm.locked(project):
        run = fm.load_run(project)
        target = run.get("agent_map", {}).get(aid_cc) if isinstance(aid_cc, str) else None
        if target:
            fm.set_agent(project, target, "done")
            run = fm.load_run(project)
            finished = run.setdefault("finished", [])
            if aid_cc not in finished:
                finished.append(aid_cc)
            if (run.get("unsure") or {}).pop(aid_cc, None) is not None:  # still a guess: see _name_finished
                run.setdefault("guessed", {})[aid_cc] = run.get("round", 1)
            fm.save_run(project, run)
            fm.from_reply(project, run, target, payload.get("last_assistant_message"))


def team_event(fm, project: Path, payload: dict) -> None:
    """Agent teams: record shared-task-list changes and idle teammates (never blocks)."""
    event = payload.get("hook_event_name")
    data = {"event": event}
    for key in ("task_id", "task_subject", "teammate_name"):
        v = payload.get(key)
        if isinstance(v, (str, int)) and not isinstance(v, bool):
            data[key] = str(v)[:300]
    with fm.locked(project):
        run = fm.load_run(project)
        aid, _ = attribute(run, payload, project)
        _commit(fm, project, run)
        fm.log_event(project, "team", data, None if aid == "main" else aid)
        # an idle teammate is waiting for a message, not finished
        name = data.get("teammate_name")
        if event == "TeammateIdle" and name and any(a["id"] == name and a["state"] == "done" for a in run["agents"]):
            fm.set_agent(project, name, "waiting")


HANDLERS = {"PreToolUse": pre_tool, "TaskCreated": team_event, "TaskCompleted": team_event,
            "TeammateIdle": team_event, "PostToolUse": post_tool, "PostToolUseFailure": post_tool_failure,
            "SubagentStart": subagent_start, "SubagentStop": subagent_stop}


UNCHECKED = ("Agent Formations could not check this call against the run's rules, so sub-agents may not "
             "change files or run commands right now. Tell the main session; it can look at "
             ".formations/hook-errors.log.")


def _fail_closed(payload: dict) -> bool:
    """A sub-agent's edit or command that the hook could not check is denied."""
    if payload.get("hook_event_name") != "PreToolUse" or not _is_sub(payload):
        return False
    tool = payload.get("tool_name")
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    return tool == "Bash" or edit_paths(tool, ti) is not None


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "null")
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0
    handler = HANDLERS.get(payload.get("hook_event_name"))
    if handler is None:
        return 0
    project = find_project(payload)
    if project is None:
        return 0
    try:
        rid = (project / ".formations" / "active").read_text(encoding="utf-8").strip()
        if not rid or not (project / ".formations" / "runs" / rid / "run.json").is_file():
            return 0  # stale or empty pointer: `fm.py start` / `off` clear it
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import fm  # noqa: E402  (only imported when a run is active)
        from fmlib.store import _locked as locked  # noqa: E402
        fm.locked = locked
        from fmlib.hosts import unhooked  # noqa: E402
        if unhooked(fm.load_run(project)):
            return 0  # another tool that also loads Claude Code's hooks: `fm.py run` does the recording there
        if isinstance(payload.get("turn_id"), str):  # from Codex
            from fmlib import codex
            payload = codex.translate(payload)
        elif payload.get("host") == "hermes":
            from fmlib import codex
            payload["tool_input"] = codex.with_paths(payload.get("tool_name"), payload.get("tool_input"))
        else:
            payload.pop("host", None)
        if other_session(fm, project.resolve(), payload):
            return 0
        if payload.get("host"):
            handler = host_event
        handler(fm, project.resolve(), payload)
    except Exception as e:  # record it if we can, never break Claude Code
        try:
            with open(project / ".formations" / "hook-errors.log", "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {payload.get('hook_event_name')}: "
                         f"{type(e).__name__}: {e}\n")
        except Exception:
            pass
        if _fail_closed(payload):
            _deny(UNCHECKED)
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except BaseException:
        code = 0
    sys.exit(code)
