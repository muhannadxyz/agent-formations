"""Parallel formations (hub, team, swarm): file areas, the task queue, and who may edit what.

Agents that work at the same time each get their own git worktree. To keep
their work from colliding when it is merged, every agent edits only its own
files:

- **Areas** (hub, team): the main session gives each agent a part of the task
  and the files it owns (`fm.py assign`). Overlapping areas are refused.
- **Queue** (swarm): the main session fills a queue of small tasks, each naming
  the files it touches (`fm.py queue add`). A worker that takes a task owns
  those files for the rest of the run, so no other worker gets a task that
  touches them.

The hook asks `edit_allowed` before every edit by an agent.
"""
from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path

from .common import FormationError
from .store import _locked, find_agent, load_run, log_event, save_run

QUEUE_STATES = ("open", "taken", "done", "failed")


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def norm_area(path) -> str:
    """A project-relative file ("src/a.py") or folder ("src/") entry; FormationError if unsafe."""
    if not isinstance(path, str) or not path.strip():
        raise FormationError("a file entry is empty. Fix: give project-relative paths like \"src/app.py\" "
                             "or folders like \"src/parsers/\".")
    raw = path.strip().replace("\\", "/")
    folder = raw.endswith("/")
    if raw.startswith(("/", "~")) or re.match(r"[A-Za-z]:", raw):
        raise FormationError(f"'{path}' is not relative to the project. Fix: write it like \"src/app.py\".")
    norm = posixpath.normpath(raw)
    if norm in (".", "") or norm == ".." or norm.startswith("../") or norm.startswith(".formations"):
        raise FormationError(f"'{path}' points outside the project's files. "
                             "Fix: name files or folders inside the project.")
    return norm + "/" if folder else norm


def covers(area: str, rel: str) -> bool:
    """Does an area entry ("src/a.py" or "src/") cover the file `rel`?"""
    if area.endswith("/"):
        return rel.startswith(area)
    return rel == area


def overlaps(a: str, b: str) -> bool:
    if a == b:
        return True
    if a.endswith("/") and b.startswith(a):
        return True
    if b.endswith("/") and a.startswith(b):
        return True
    return False


def _norm_files(files, what: str) -> list[str]:
    if not isinstance(files, list) or not files:
        raise FormationError(f"{what} needs a non-empty \"files\" list. "
                             "Fix: list the files or folders (ending in /) it may change.")
    out = []
    for f in files:
        n = norm_area(f)
        if n not in out:
            out.append(n)
    return out


def _writers(run: dict) -> list[str]:
    return [a["id"] for a in run["agents"] if a.get("kind") in ("builder", "worker")]


def _part_takers(run: dict) -> list[str]:
    """Who gets a part: the agents that change files; in a Fan-out its readers or searchers; in a Chain of command the leads too."""
    if run.get("engine") in ("fan", "sweep"):
        return [a["id"] for a in run["agents"] if a.get("station") == 1]
    if run.get("engine") == "tree":
        return [a["id"] for a in run["agents"] if a.get("kind") in ("critic", "worker")]
    return _writers(run)


def _under_lead(run: dict, k: int, aid: str, p: dict, parts: dict) -> str | None:
    """Chain of command: a worker's orders name its lead and stay inside that lead's area."""
    kinds = {a["id"]: a.get("kind") for a in run["agents"]}
    if run.get("engine") != "tree" or kinds[aid] != "worker":
        return None
    lead = str(p.get("lead") or "")
    if kinds.get(lead) != "critic" or lead not in parts:
        have = ", ".join(x for x in parts if kinds.get(x) == "critic") or "none yet"
        raise FormationError(f"part {k} ({aid}) needs the lead it works for, and that lead needs an area first. "
                             f"Fix: add \"lead\" with one of the leads that have an area: {have}.")
    for f in parts[aid]["files"]:
        if not any(covers(area, f) for area in parts[lead]["files"]):
            raise FormationError(f"part {k}: {f} is outside {lead}'s area ({', '.join(parts[lead]['files'])}). "
                                 "Fix: give it to the lead that owns it, or change that lead's area.")
    return lead


def _team_name(team, k: int, aid: str) -> str:
    name = " ".join(team.split()) if isinstance(team, str) else ""
    if not name or len(name) > 24 or ":" in name or not name.isprintable():
        raise FormationError(f"part {k} ({aid}): the team needs a short name without ':'. "
                             'Fix: "team": "Database" (up to 24 characters).')
    return name


def _name_teams(run: dict, parts: dict) -> None:
    """Chain of command: name each lead and its workers after their team. Names the person chose stay."""
    names: dict[str, str] = {}
    for lead, p in parts.items():
        if p.get("team"):
            names[lead] = f"{p['team']} lead"
            crew = [aid for aid, w in parts.items() if w.get("lead") == lead]
            names.update({aid: f"{p['team']} {n}" for n, aid in enumerate(crew, 1)})
    new = {}
    for a in run["agents"]:
        chosen = a["name"] != a["id"] and not a.get("team_name")
        new[a["id"]] = a["name"] if chosen else names.get(a["id"], a["id"])
    taken = [n.lower() for n in new.values()]
    twice = next((n for n in new.values() if taken.count(n.lower()) > 1), None)
    if twice:
        raise FormationError(f"two agents would both be called '{twice}'. Fix: give each team its own name.")
    for a in run["agents"]:
        name = new[a["id"]]
        if name != a["name"]:
            a.update(name=name, label=a["id"] if name == a["id"] else f"{name} ({a['id']})", team_name=name != a["id"])


# ---------------------------------------------------------------------------
# Areas (hub, team)
# ---------------------------------------------------------------------------

def assign_parts(project: Path, parts) -> dict:
    """Give agents their part of the task and the files they own.

    `parts` is [{"agent": "helper-1", "task": "...", "files": ["src/a.py", "src/b/"]}].
    Refuses unknown agents, an agent listed twice, and any overlap between
    two agents' files. Replaces earlier areas. Returns {agent: {"task", "files"}}.
    In a Chain of command a worker's part also names its `lead`; a call with only
    workers keeps the leads' areas, and leads and workers overlap by design. A
    lead's part may name its `team`: "Database" makes "Database lead", "Database 1"...
    """
    if isinstance(parts, dict):
        parts = parts.get("parts")
    if not isinstance(parts, list) or not parts:
        raise FormationError("parts must be a JSON list. Fix: write "
                             '[{"agent": "helper-1", "task": "...", "files": ["src/a.py"]}].')
    with _locked(project):
        run = load_run(project)
        writers = _part_takers(run)
        kinds = {a["id"]: a.get("kind") for a in run["agents"]}
        out: dict[str, dict] = {}
        for k, p in enumerate(parts, 1):
            if not isinstance(p, dict) or not isinstance(p.get("task"), str) or not p["task"].strip():
                raise FormationError(f"part {k} needs an agent, a task and files. "
                                     'Fix: {"agent": "helper-1", "task": "...", "files": ["src/a.py"]}.')
            aid = find_agent(run, str(p.get("agent", "")))["id"]
            if aid not in writers:
                raise FormationError(f"part {k}: {aid} takes no part of the task here. "
                                     f"Fix: use one of {', '.join(writers)}.")
            if aid in out:
                raise FormationError(f"{aid} has two parts. Fix: give each agent one part (merge the two).")
            out[aid] = {"task": p["task"].strip(), "files": _norm_files(p.get("files"), f"part {k} ({aid})")}
        if run.get("engine") == "tree" and not any(kinds[a] == "critic" for a in out):
            out = {**{a: p for a, p in (run.get("parts") or {}).items() if kinds.get(a) == "critic"}, **out}
        named = {find_agent(run, str(p["agent"]))["id"]: (k, p) for k, p in enumerate(parts, 1)}
        for aid, (k, p) in named.items():
            lead = _under_lead(run, k, aid, p, out)
            if lead:
                out[aid]["lead"] = lead
            elif run.get("engine") == "tree" and p.get("team") is not None:
                out[aid]["team"] = _team_name(p["team"], k, aid)
        ids = list(out)
        for i, a in enumerate(ids if run.get("engine") != "sweep" else []):  # searchers all read the same files
            for b in ids[i + 1:]:
                if run.get("engine") == "tree" and kinds[a] != kinds[b]:
                    continue
                for fa in out[a]["files"]:
                    for fb in out[b]["files"]:
                        if overlaps(fa, fb):
                            raise FormationError(
                                f"{a} and {b} would both {'read' if run.get('engine') == 'fan' else 'change'} '{fa if len(fa) <= len(fb) else fb}'. "
                                "Parallel work on the same files is refused. Fix: give that file to one of "
                                "them, or use critic-pair or solo for connected changes.")
        if run.get("engine") == "tree":
            _name_teams(run, out)
        run["parts"] = out
        save_run(project, run)
        log_event(project, "parts", {"parts": out})
        return out


# ---------------------------------------------------------------------------
# Queue (swarm)
# ---------------------------------------------------------------------------

def _queue(run: dict) -> list[dict]:
    q = run.get("queue")
    if not isinstance(q, list):
        raise FormationError("this run has no task queue. Fix: fill it with `fm.py queue add <file>`.")
    return q


def queue_add(project: Path, tasks) -> list[dict]:
    """Add tasks [{"task": "...", "files": [...]}] to the run's queue; returns the new items."""
    if isinstance(tasks, dict):
        tasks = tasks.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise FormationError("tasks must be a JSON list. Fix: write "
                             '[{"task": "fix lint in a.py", "files": ["src/a.py"]}].')
    with _locked(project):
        run = load_run(project)
        q = run.get("queue") if isinstance(run.get("queue"), list) else []
        new = []
        for k, t in enumerate(tasks, 1):
            if not isinstance(t, dict) or not isinstance(t.get("task"), str) or not t["task"].strip():
                raise FormationError(f"task {k} needs a task and files. "
                                     'Fix: {"task": "fix lint in a.py", "files": ["src/a.py"]}.')
            item = {"id": f"q{len(q) + len(new) + 1}", "task": t["task"].strip(),
                    "files": _norm_files(t.get("files"), f"task {k}"), "state": "open",
                    "worker": None, "note": None}
            new.append(item)
        q.extend(new)
        run["queue"] = q
        run.setdefault("owners", {})
        save_run(project, run)
        log_event(project, "queue-add", {"ids": [x["id"] for x in new], "total": len(q)})
        return new


def _worker(run: dict, who: str) -> str:
    aid = find_agent(run, who)["id"]
    if aid not in _writers(run):
        raise FormationError(f"{aid} does not take queue tasks. Fix: use one of {', '.join(_writers(run))}.")
    return aid


def _free_for(owners: dict, files: list[str], aid: str) -> bool:
    for f in files:
        for owned, who in owners.items():
            if who != aid and overlaps(f, owned):
                return False
    return True


def queue_next(project: Path, who: str) -> dict | None:
    """The next task for this worker, or None when nothing is left for it.

    A worker gets back a task it already holds; otherwise the first open
    task whose files no other worker owns. Taking a task makes the worker the
    owner of its files. A worker that has had its share (the run's
    `tasks_per_worker`) gets None, so a fresh worker takes over.
    """
    with _locked(project):
        run = load_run(project)
        aid = _worker(run, who)
        q = _queue(run)
        owners = run.setdefault("owners", {})
        for item in q:
            if item["state"] == "taken" and item["worker"] == aid:
                return item
        if _share_used(run, aid):
            return None
        for item in q:
            if item["state"] == "open" and _free_for(owners, item["files"], aid):
                item["state"], item["worker"] = "taken", aid
                for f in item["files"]:
                    owners.setdefault(f, aid)
                save_run(project, run)
                log_event(project, "queue-take", {"id": item["id"], "task": item["task"]}, aid)
                return item
        return None


def _share_used(run: dict, aid: str) -> bool:
    share = run.get("tasks_per_worker")
    if not isinstance(share, int) or isinstance(share, bool) or share < 1:
        return False
    return sum(1 for item in run.get("queue") or [] if item.get("worker") == aid) >= share


def queue_share_used(project: Path, who: str) -> bool:
    """True when this worker has taken as many tasks as the run allows one worker."""
    run = load_run(project)
    return _share_used(run, _worker(run, who))


def queue_done(project: Path, who: str, qid: str, failed: bool = False, note: str | None = None) -> dict:
    with _locked(project):
        run = load_run(project)
        aid = _worker(run, who)
        for item in _queue(run):
            if item["id"] == qid:
                if item["state"] != "taken" or item["worker"] != aid:
                    raise FormationError(f"{qid} is not held by {aid} (it is {item['state']}"
                                         f"{' by ' + item['worker'] if item['worker'] else ''}). "
                                         f"Fix: finish only tasks that `queue next {aid}` gave you.")
                item["state"] = "failed" if failed else "done"
                item["note"] = note
                save_run(project, run)
                log_event(project, "queue-done", {"id": qid, "state": item["state"], "note": note}, aid)
                return item
        raise FormationError(f"there is no queue task {qid}. Fix: use the id `queue next` printed.")


def queue_release(project: Path, who: str) -> list[str]:
    """Put a stopped worker's unfinished tasks back in the queue."""
    with _locked(project):
        run = load_run(project)
        aid = _worker(run, who)
        back = []
        for item in _queue(run):
            if item["state"] == "taken" and item["worker"] == aid:
                item["state"], item["worker"] = "open", None
                back.append(item["id"])
        save_run(project, run)
        log_event(project, "queue-release", {"ids": back}, aid)
        return back


def queue_merged(project: Path) -> int:
    """After every worker branch is merged: forget who owns which file. Returns open tasks left."""
    with _locked(project):
        run = load_run(project)
        q = _queue(run)
        run["owners"] = {}
        save_run(project, run)
        left = sum(1 for x in q if x["state"] == "open")
        log_event(project, "queue-merged", {"open": left})
        return left


def queue_counts(run: dict) -> dict:
    counts = {s: 0 for s in QUEUE_STATES}
    for item in run.get("queue") or []:
        if isinstance(item, dict) and item.get("state") in counts:
            counts[item["state"]] += 1
    return counts


# ---------------------------------------------------------------------------
# Who may edit what (asked by the hook)
# ---------------------------------------------------------------------------

def edit_allowed(run: dict, aid: str, rel: str) -> str | None:
    """None if `aid` may edit `rel` (path inside its own copy); else the reason it may not."""
    parts = run.get("parts") or {}
    if aid in parts:
        if any(covers(a, rel) for a in parts[aid].get("files", [])):
            return None
        return (f"{rel} is outside your part ({', '.join(parts[aid]['files'])}). Parallel agents change only "
                "their own files. Report what else needs changing in your claims instead.")
    if run.get("engine") in ("split", "shared", "tree") and not isinstance(run.get("queue"), list) \
            and aid in _writers(run):
        return ("you have no part yet. The main session gives each agent its part and files with "
                "`fm.py assign` before it starts; wait for it, or say so in your claims.")
    if isinstance(run.get("queue"), list) and aid in _writers(run):
        held = [f for x in run["queue"] if x.get("state") == "taken" and x.get("worker") == aid
                for f in x.get("files", [])]
        if any(covers(a, rel) for a in held):
            return None
        if not held:
            return "you hold no queue task. Take one first with `queue next`."
        return (f"{rel} is not a file of the queue task you hold ({', '.join(held)}). "
                "Change only the files your task names.")
    return None


def load_json_file(path: str, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        raise FormationError(f"cannot read {what} file {path}: {e.strerror}. Fix: check the path.") from None
    except ValueError as e:
        raise FormationError(f"{what} file {path} is not valid JSON ({e}). Fix: correct the JSON.") from None


__all__ = ["assign_parts", "covers", "edit_allowed", "load_json_file", "norm_area", "overlaps",
           "queue_add", "queue_counts", "queue_done", "queue_merged", "queue_next", "queue_release",
           "queue_share_used"]
