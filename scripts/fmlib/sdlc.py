"""AI SDLC: one idea taken through idea, plan, build, security and ship, with the person's OK at each stop.

A formation run ends when its work is merged; a feature can take days and several runs. So each job has
its own file, `.formations/sdlc/<name>.json` (git ignores it), and `.formations/sdlc/current` names the
one being worked on. This module keeps the state and the rules for moving on. The agents run as usual,
in the formations the route names; the steps are in skills/run/sdlc.md.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .common import FormationError
from .formations import NAME_RE
from .line import ASK_RE, piped
from .planning import RISKY_RE
from .record import _shell
from .store import (_git, _git_out, _is_branch, _locked, _no_links, _now_iso, _write_atomic, active_id, fdir,
                    formations_tracked, is_git_repo, is_run_id, tracked_error, valid_run)
from .tools import redact

STEPS = ("idea", "plan", "build", "security", "ship")
ROUTES = {"small": "critic-pair", "normal": "factory-line", "risky": "factory-line"}  # what builds each piece
ROUTE_WEIGHT = {"small": 0, "normal": 1, "risky": 2}
# the engines that may build a piece on each route; security always runs as a duel (Red vs blue)
ROUTE_ENGINES = {"small": ("loop", "steps", "copies-judge", "line"), "normal": ("line",), "risky": ("line",)}
BIG_PIECE = 400  # changed lines; past this a review gets hard to do well
LOCK_RE = re.compile(r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|[^/]+\.lock|go\.sum)$")
PIECES_MAX = 12
TEXT_MAX = 600
NAME_MAX = 40
TOOL_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,100}\Z")  # the ID an AI tool gives a sub-agent
JOB_BRANCH_RE = re.compile(r"sdlc/[a-z0-9]+(-[a-z0-9]+)*\Z")


def _dir(project: Path) -> Path:
    return fdir(project) / "sdlc"


def _job_path(project: Path, name: str) -> Path:
    if not isinstance(name, str) or not NAME_RE.match(name) or len(name) > NAME_MAX:
        raise FormationError(f"{str(name)[:60]!r} can't be a job name. Fix: use lower case letters, digits and "
                             f"dashes, at most {NAME_MAX}, such as orders-search.")
    return _dir(project) / f"{name}.json"


def load_job(project: Path, name: str | None = None) -> dict:
    """The named job, or the current one; a clear error when there is none."""
    if formations_tracked(project):
        raise tracked_error("use AI SDLC")
    if name is None:
        try:
            name = (_dir(project) / "current").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            raise FormationError("no AI SDLC job yet. Fix: start one with "
                                 "`fm.py sdlc start <name> --file <idea file>`.") from None
    try:
        job = json.loads(_job_path(project, name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FormationError(f"there is no AI SDLC job called {name}. Fix: see `fm.py sdlc list`.") from None
    except (OSError, ValueError):
        job = None
    if not _job_ok(job, name):
        raise FormationError(f"the file .formations/sdlc/{name}.json is damaged. Fix: delete it, then start the job again.")
    return job


def _job_ok(job, name: str) -> bool:
    return (isinstance(job, dict) and job.get("name") == name and job.get("step") in STEPS
            and job.get("state") in ("active", "paused", "shipped") and isinstance(job.get("idea"), str)
            and isinstance(job.get("pieces"), list)
            and all(isinstance(p, dict) and isinstance(p.get("title"), str) for p in job["pieces"])
            and all(p.get("run") is None or is_run_id(p["run"]) for p in [*job["pieces"], job.get("security") or {}])
            and isinstance(job.get("decisions"), list)
            and isinstance(job.get("planners", []), list)
            and all(isinstance(p, dict) and isinstance(p.get("id"), str) for p in job.get("planners", []))
            and job.get("route") in (None, *ROUTES)
            and (job.get("branch") is None
                 or (isinstance(job["branch"], str) and JOB_BRANCH_RE.match(job["branch"]) is not None)))


def save_job(project: Path, job: dict) -> None:
    job["updated"] = _now_iso()
    _write_atomic(_job_path(project, job["name"]), json.dumps(job, indent=1))


def _set_current(project: Path, name: str) -> None:
    _write_atomic(_dir(project) / "current", name + "\n")


def _active_job(project: Path, *steps: str) -> dict:
    """The current job, which must be active and at one of `steps` (any step if none are given)."""
    job = load_job(project)
    if job["state"] != "active":
        raise FormationError(f"{job['name']} is {job['state']}. Fix: " + (
            f"`fm.py sdlc resume {job['name']}`." if job["state"] == "paused" else "start a new job."))
    if steps and job["step"] not in steps:
        raise FormationError(f"{job['name']} is at the {job['step']} step, and this belongs to {' or '.join(steps)}. "
                             "Fix: see `fm.py sdlc` for what comes next, or go back with `fm.py sdlc back`.")
    return job


def _text(v, what: str, most: int = TEXT_MAX) -> str:
    """One line of plain text with secrets removed; an error if it is missing or too long."""
    if not isinstance(v, str) or not v.strip():
        raise FormationError(f"{what} is missing. Fix: write it as a short text.")
    one = " ".join(v.split())
    if len(one) > most:
        raise FormationError(f"{what} is {len(one)} characters long, and at most {most} fit. Fix: shorten it.")
    return str(redact(one))


def _texts(v, what: str, least: int = 1, most: int = 12) -> list[str]:
    v = [] if v is None else v
    if not isinstance(v, list) or not least <= len(v) <= most:
        raise FormationError(f"{what} must be a list of {least} to {most} short texts. Fix: correct it in the file.")
    return [_text(x, f"an entry of {what}") for x in v]


def start_job(project: Path, name: str, idea: str) -> dict:
    project = Path(project)
    if formations_tracked(project):
        raise tracked_error("use AI SDLC")
    path = _job_path(project, name)
    idea = _text(idea, "the idea", 2000)
    if not is_git_repo(project) or not _git_out(project, "rev-parse", "HEAD"):
        raise FormationError("AI SDLC needs a git project with at least one commit, so each piece can be reviewed "
                             "and undone. Fix: run `git init`, then commit what is there.")
    with _locked(project, create=True):
        _no_links(_dir(project))
        _dir(project).mkdir(mode=0o700, exist_ok=True)
        cur = next((j for j in list_jobs(project) if j["state"] == "active"), None)
        if cur:
            raise FormationError(f"{cur['name']} is still at the {cur['step']} step. Fix: finish it, or put it aside "
                                 "with `fm.py sdlc pause`.")
        if path.exists():
            raise FormationError(f"there is already a job called {name}. Fix: pick another name, or "
                                 f"`fm.py sdlc resume {name}`.")
        job = {"name": name, "idea": idea, "state": "active", "step": "idea", "started": _now_iso(),
               "brief": None, "route": None, "route_why": "", "risks": [], "undo": "", "light": None, "pieces": [],
               "security": None, "checked": {}, "planners": [],
               "base": None, "branch": None, "decisions": []}
        save_job(project, job)
        _set_current(project, name)
    return job


def list_jobs(project: Path) -> list[dict]:
    out = []
    for p in sorted(_dir(project).glob("*.json")):
        try:
            out.append(load_job(project, p.stem))
        except FormationError:
            continue
    return out


def set_brief(project: Path, data) -> dict:
    """The half-page brief: who it is for, what it does and won't do, how we know it works, the checks."""
    if not isinstance(data, dict):
        raise FormationError("the brief must be a JSON object. Fix: see skills/run/sdlc.md for its shape.")
    with _locked(project):
        job = _active_job(project, "idea")
        checks = _texts(data.get("checks"), "checks")
        for c in checks:
            if piped(c):
                raise FormationError(f"the check `{c}` pipes one command into another, which hides a failure. "
                                     "Fix: use the command without the pipe.")
        job["brief"] = {"for": _text(data.get("for"), "who it is for"),
                        "problem": _text(data.get("problem"), "the problem it solves"),
                        "does": _texts(data.get("does"), "does"),
                        "wont": _texts(data.get("wont"), "wont"),
                        "done_when": _texts(data.get("done_when"), "done_when"),
                        "checks": checks,
                        "sources": _texts(data.get("sources"), "sources", 0)}
        save_job(project, job)
        return job


def risk_words(job: dict, pieces: list[dict]) -> list[str]:
    """Words in the idea, the brief or the pieces that point to risky work, such as login or payment.
    What the brief says the work will not do is left out."""
    b = job.get("brief") or {}
    words = [job["idea"], b.get("problem", ""), *b.get("does", []), *b.get("done_when", [])]
    for p in pieces:
        words += [p["title"], p["does"], *p["done_when"], *p["files"]]
    found = {w.lower() for text in words for w in re.findall(r"[A-Za-z0-9]+", text) if RISKY_RE.search(w)}
    return sorted(w for w in found if not re.fullmatch(r"(co)?author(s|ed|ing|ship)?", w))  # a writer, not a login


def _add_planner(job: dict) -> None:
    """Give the next planner its own ID. It works before any run exists, so its ID starts with the job, not a run."""
    planners = job.setdefault("planners", [])
    n = len(planners) + 1
    planners.append({"id": f"sdlc/{job['name']}/planner{'' if n == 1 else f'-{n}'}", "tool_id": None})


def set_plan(project: Path, data, tool_id: str | None = None) -> tuple[dict, str | None]:
    """The plan: route, risks, how to undo it, and the pieces. Returns the job and why the route looks too light.
    `tool_id` is the ID the AI tool gave the planner."""
    if tool_id is not None and not TOOL_ID_RE.match(tool_id):
        raise FormationError(f"{tool_id[:60]!r} can't be an agent's ID. Fix: copy the ID the AI tool showed when the "
                             "planner finished, or leave --planner out.")
    if not isinstance(data, dict):
        raise FormationError("the plan must be a JSON object. Fix: see skills/run/sdlc.md for its shape.")
    if data.get("route") not in ROUTES:
        raise FormationError(f"route {data.get('route')!r} is unknown. Fix: use one of {', '.join(ROUTES)}.")
    with _locked(project):
        job = _active_job(project, "plan")
        kept = [p for p in job["pieces"] if p.get("state") == "merged"]  # a new plan never undoes merged work
        raw = data.get("pieces")
        if not isinstance(raw, list) or not 1 <= len(raw) <= PIECES_MAX - len(kept):
            raise FormationError(f"the plan needs 1 to {PIECES_MAX - len(kept)} pieces. Fix: merge tiny pieces, or "
                                 "split the idea into two jobs.")
        pieces = []
        for n, p in enumerate(raw, 1):
            if not isinstance(p, dict):
                raise FormationError(f"piece {n} must be a JSON object. Fix: see skills/run/sdlc.md for its shape.")
            pieces.append({"title": _text(p.get("title"), f"piece {n}'s title", 100),
                           "does": _text(p.get("does"), f"what piece {n} does"),
                           "done_when": _texts(p.get("done_when"), f"piece {n}'s done_when", 1, 7),
                           "files": _texts(p.get("files"), f"piece {n}'s files", 0, 30),
                           "state": "open", "run": None})
        job["route"], job["route_why"] = data["route"], _text(data.get("why"), "why this route")
        job["risks"] = _texts(data.get("risks"), "risks")
        job["undo"] = _text(data.get("undo"), "undo (how to take the change back)")
        job["pieces"] = kept + pieces
        if not job.get("planners"):
            _add_planner(job)  # a job started before planners had IDs
        if tool_id:
            job["planners"][-1]["tool_id"] = tool_id
        words = risk_words(job, pieces)
        job["light"] = (f"it mentions {', '.join(words[:5])}, but the route is {job['route']}"
                        if words and job["route"] != "risky" else None)
        save_job(project, job)
        return job, job["light"]


def _make_branch(project: Path, job: dict) -> None:
    """The feature branch every piece is merged into; the person's own branch stays as it is."""
    if _git_out(project, "status", "--porcelain"):
        raise FormationError("the project has uncommitted changes, so no feature branch was made. "
                             "Fix: commit or stash them, then try again.")
    base = _git_out(project, "branch", "--show-current")
    if not base:
        raise FormationError("git is not on a branch. Fix: `git switch <your branch>`, then try again.")
    branch = f"sdlc/{job['name']}"
    r = _git(project, "checkout", "-q", "-b", branch)
    if r is None or r.returncode != 0:
        err = (r.stderr.strip().splitlines() or ["unknown error"])[-1] if r is not None else "git not found"
        raise FormationError(f"could not make the branch {branch} ({err}). Fix: resolve that, then try again.")
    job["base"], job["branch"] = base, branch


def _decide(job: dict, step: str, choice: str, note: str = "") -> None:
    job["decisions"].append({"step": step, "choice": choice, "note": str(redact(note.strip()))[:TEXT_MAX],
                             "at": _now_iso()})


def ok_step(project: Path, note: str = "", lighter: bool = False) -> dict:
    """The person said yes at the current stop: move to the next step."""
    sync_job(project)
    with _locked(project):
        job = _active_job(project)
        step = job["step"]
        if step in ("build", "security"):
            raise FormationError("here the person approves a run, not the step. Fix: `fm.py approve <run>` when they "
                                 "type it, then `fm.py sdlc`.")
        if step == "idea":
            if not job["brief"]:
                raise FormationError("there is no brief to approve. Fix: `fm.py sdlc brief --file <file>`, show it to "
                                     "the person, then record their yes.")
            job["step"] = "plan"
            _add_planner(job)
        elif step == "ship":
            missing = _unchecked(project, job)
            if missing:
                raise FormationError(f"not every check has passed on the finished feature: {missing}. "
                                     "Fix: run each with `fm.py sdlc check '<command>'`.")
            job["state"] = "shipped"
        else:
            if not any(p["state"] == "open" for p in job["pieces"]):
                raise FormationError("there is no plan to approve. Fix: `fm.py sdlc plan --file <file>`, show it to "
                                     "the person, then record their yes.")
            if job.get("light") and not lighter:
                raise FormationError(f"this looks like risky work: {job['light']}. Fix: plan it with the risky route, "
                                     "or ask the person; only on their clear yes add --lighter.")
            if not job["branch"]:
                _make_branch(project, job)
            job["step"] = "build"
        _decide(job, step, "ok, lighter route" if job.get("light") and step == "plan" else "ok", note)
        save_job(project, job)
        return job


def back_to(project: Path, step: str, note: str) -> dict:
    """Return to an earlier step. Merged pieces stay merged."""
    with _locked(project):
        job = _active_job(project)
        if step not in ("idea", "plan") or STEPS.index(step) >= STEPS.index(job["step"]):
            raise FormationError(f"can't go back to {step} from {job['step']}. Fix: go back to idea or plan, and only "
                                 "from a later step.")
        if not note.strip():
            raise FormationError("say why in the note. Fix: pass --note-file with what should change.")
        _decide(job, job["step"], f"back to {step}", note)
        job["step"] = step
        if step == "idea":
            job["brief"] = None
        else:
            _add_planner(job)
        job["security"], job["checked"] = None, {}  # both were about the old plan's code
        job["pieces"] = [p for p in job["pieces"] if p.get("state") == "merged"]
        save_job(project, job)
        return job


def pause_job(project: Path) -> dict:
    with _locked(project):
        job = _active_job(project)
        job["state"] = "paused"
        save_job(project, job)
        return job


def resume_job(project: Path, name: str) -> dict:
    with _locked(project):
        job = load_job(project, name)
        if job["state"] == "shipped":
            raise FormationError(f"{name} is already shipped. Fix: start a new job for the next change.")
        cur = next((j for j in list_jobs(project) if j["state"] == "active" and j["name"] != name), None)
        if cur:
            raise FormationError(f"{cur['name']} is active. Fix: put it aside first with `fm.py sdlc pause`.")
        job["state"] = "active"
        save_job(project, job)
        _set_current(project, name)
        return job


# ---------------------------------------------------------------------------
# Build, security and ship
# ---------------------------------------------------------------------------

def _open_piece(job: dict) -> dict | None:
    return next((p for p in job["pieces"] if p["state"] != "merged"), None)


def _size(project: Path, base: str, branch: str) -> int:
    """Lines added and removed on `branch` since it left `base`, without lock files."""
    total = 0
    for line in (_git_out(project, "diff", "--numstat", f"{base}...{branch}", "--") or "").splitlines():
        added, removed, path = line.split("\t", 2)
        if added.isdigit() and not LOCK_RE.search(path):
            total += int(added) + int(removed)
    return total


def attach_run(project: Path, rid: str) -> tuple[dict, list[str]]:
    """Tie a finished run to the piece it built, or to the security step. Returns the job and any warnings."""
    sync_job(project)
    with _locked(project):
        job = _active_job(project, "build", "security")
        run = valid_run(project, rid)
        if run is None:
            raise FormationError(f"there is no run {str(rid)[:80]}. Fix: see `fm.py records`.")
        if run.get("state") == "active":
            raise FormationError(f"run {rid} is still running. Fix: finish it first.")
        approved = (run.get("decision") or {}).get("choice") == "approved"
        if run.get("state") != "done" and not approved:
            raise FormationError(f"run {rid} finished as {run.get('state')}, not done. Fix: send it back with "
                                 f"`fm.py rework {rid}`, or hand what is open to the person.")
        if run.get("base_branch") != job["branch"] or not run.get("branch") or not _is_branch(run["branch"]):
            raise FormationError(f"run {rid} was not started from {job['branch']}, so approving it would not add it to "
                                 f"this feature. Fix: `git switch {job['branch']}`, then start the run again.")
        if any(x.get("run") == rid for x in [*job["pieces"], job.get("security") or {}]):
            raise FormationError(f"run {rid} is already part of this job. Fix: see `fm.py sdlc`.")
        warnings = []
        if job["step"] == "security":
            if run.get("engine") != "duel":
                raise FormationError("the security step runs as Red vs blue. Fix: `fm.py start red-vs-blue ...` from "
                                     f"{job['branch']}.")
            job["security"] = {"run": rid, "state": "built"}
        else:
            if run.get("engine") not in ROUTE_ENGINES[job["route"]]:
                raise FormationError(f"{run.get('formation')} is too light for the {job['route']} route. Fix: build the "
                                     f"piece with {ROUTES[job['route']]}, or go back to the plan and change the route.")
            p = _open_piece(job)
            p.update(run=rid, state="built", lines=None if approved else _size(project, job["branch"], run["branch"]))
            if (p["lines"] or 0) > BIG_PIECE:
                warnings.append(f"this piece changes {p['lines']} lines, which is hard to review well. Offer to split it, "
                                "or walk the person through it file by file.")
            files = (_git_out(project, "diff", "--name-only", f"{job['branch']}...{run['branch']}", "--") or "").splitlines()
            hits = [f for f in files if RISKY_RE.search(f) or ASK_RE["migrations"].search(f)]
            if hits and job["route"] != "risky":
                warnings.append(f"this touched risky files ({', '.join(hits[:5])}), but the route is {job['route']}. "
                                "Ask the person whether to go back to the plan and take the risky route.")
        save_job(project, job)
    return sync_job(project), warnings


def sync_job(project: Path) -> dict:
    """Bring the job in line with what the person decided on its runs (approve, rework, reject)."""
    job = load_job(project)
    if job["state"] != "active" or job["step"] not in ("build", "security"):
        return job
    with _locked(project):
        before = json.dumps(job)
        for x in [*job["pieces"], *([job["security"]] if job.get("security") else [])]:
            if x.get("state") != "built":
                continue
            run = valid_run(project, x["run"]) or {}
            choice = (run.get("decision") or {}).get("choice")
            if choice == "approved" or (x is job.get("security") and _adds_nothing(project, job, run)):
                x["state"] = "merged"
            elif choice in ("rework", "rejected"):
                x["run"], x["state"] = None, "open"
        if job["step"] == "build" and not _open_piece(job):
            job["step"] = "security" if job["route"] == "risky" else "ship"
        if job["step"] == "security" and (job.get("security") or {}).get("state") == "merged":
            job["step"] = "ship"
        if json.dumps(job) != before:
            save_job(project, job)
    return job


def _adds_nothing(project: Path, job: dict, run: dict) -> bool:
    """The attacks found nothing to fix, so there is nothing to approve."""
    if run.get("state") != "done" or not _is_branch(run.get("branch")) or not run.get("branch"):
        return False
    r = _git(project, "diff", "--quiet", f"{job['branch']}...{run['branch']}", "--")
    return r is not None and r.returncode == 0


def _feature_commit(project: Path, job: dict) -> str:
    """The feature branch's commit, when it is checked out with nothing uncommitted."""
    if _git_out(project, "branch", "--show-current") != job["branch"]:
        raise FormationError(f"the project is not on {job['branch']}. Fix: `git switch {job['branch']}`.")
    if _git_out(project, "status", "--porcelain", "--untracked-files=no"):
        raise FormationError("there are uncommitted changes, so the checks would not test what ships. "
                             "Fix: put them through a piece, or stash them.")
    return _git_out(project, "rev-parse", "HEAD") or ""


def run_check(project: Path, command: str) -> int:
    """Run one of the brief's check commands on the finished feature and remember how it ended."""
    job = sync_job(project)
    job = _active_job(project, "ship")
    if active_id(project):
        raise FormationError("a formation is still running. Fix: finish or stop it first.")
    if command not in job["brief"]["checks"]:
        raise FormationError("that is not one of the checks the person agreed to. Fix: use one of: "
                             + "; ".join(job["brief"]["checks"]))
    commit = _feature_commit(project, job)
    code = subprocess.run([_shell(), "-c", command], cwd=project, stdin=subprocess.DEVNULL).returncode
    with _locked(project):
        job = _active_job(project, "ship")
        job["checked"][command] = {"exit": code, "commit": commit}
        save_job(project, job)
    return code


def _unchecked(project: Path, job: dict) -> str:
    """The checks that have not passed on the feature branch's present commit."""
    now = _git_out(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{job['branch']}")
    return "; ".join(c for c in job["brief"]["checks"]
                     if (job["checked"].get(c) or {}).get("exit") != 0 or job["checked"][c].get("commit") != now)


def pull_request(project: Path) -> Path:
    """The pull request text, written from the record rather than from memory."""
    sync_job(project)
    with _locked(project):
        job = _active_job(project, "ship")
        missing = _unchecked(project, job)
        if missing:
            raise FormationError(f"not every check has passed on the finished feature: {missing}. "
                                 "Fix: run each with `fm.py sdlc check '<command>'`.")
        b = job["brief"]
        out = ["## What and why", "", f"{b['problem']} (for {b['for']}).", "", *[f"- {x}" for x in b["does"]], "",
               "Not included:", "", *[f"- {x}" for x in b["wont"]], "", "## Pieces", "",
               *[f"{n}. {p['title']}: {p['does']}" for n, p in enumerate(job["pieces"], 1)], "", "## Checks", "",
               *[f"- `{c}` passed" for c in b["checks"]]]
        if job["security"]:
            out.append("- Red vs blue: every proven hole was closed. This lowers risk; it doesn't prove the code is safe")
        elif job["light"]:
            out.append(f"- No security attack was run: {job['light']}. The person agreed to this route")
        out += ["", "## Risks", "", *[f"- {x}" for x in job["risks"]], "", "## How to undo it", "", job["undo"], ""]
        path = _dir(project) / f"{job['name']}-pull-request.md"
        _write_atomic(path, "\n".join(out))
        return path


def next_line(job: dict) -> str:
    """What happens next, in one line."""
    if job["state"] == "paused":
        return f"paused; `fm.py sdlc resume {job['name']}` carries on"
    if job["state"] == "shipped":
        return "shipped"
    if job["step"] == "idea":
        return "the person reads the brief and says yes or what to change" if job["brief"] else "write the brief"
    if job["step"] == "plan":
        return ("the person reads the plan and says yes or what to change"
                if any(p["state"] == "open" for p in job["pieces"]) else "write the plan")
    if job["step"] == "build":
        p = _open_piece(job)
        n = job["pieces"].index(p) + 1
        if p["state"] == "built":
            return f"the person reviews piece {n} and types `/formations:run approve {p['run']}`, or sends it back"
        return f"build piece {n} ({p['title']}) with {ROUTES[job['route']]}, started from {job['branch']}"
    if job["step"] == "security":
        if (job.get("security") or {}).get("state") == "built":
            return f"the person reviews the fixes and types `/formations:run approve {job['security']['run']}`"
        return f"attack the whole feature with red-vs-blue, started from {job['branch']}"
    return "run every check on the finished feature, then the person tries it and merges"


def running(project: Path, job: dict) -> dict | None:
    """The run working on this job right now, such as a piece the person sent back."""
    run = valid_run(project, active_id(project) or "")
    return run if run and job["branch"] and run.get("base_branch") == job["branch"] else None


def format_job(job: dict, run: dict | None = None) -> str:
    """The job in a few lines. `run` is the run working on it now, if any."""
    at = len(STEPS) if job["state"] == "shipped" else STEPS.index(job["step"])
    out = [f"{job['name']}: {job['idea'][:120]}"]
    for k, step in enumerate(STEPS):
        skip = " (not needed on this route)" if step == "security" and job["route"] in ("small", "normal") else ""
        out.append(f"  {'[x]' if k < at else '[>]' if k == at else '[ ]'} {k + 1}. {step}{skip}")
        if step == "build":
            out += [f"        {'[x]' if p['state'] == 'merged' else '[ ]'} piece {n}: {p['title']}"
                    for n, p in enumerate(job["pieces"], 1)]
    if job.get("planners"):
        p = job["planners"][-1]
        out.append(f"planner: {p['id']} (ID from the AI tool: {p.get('tool_id') or 'none recorded'})")
    if job["route"]:
        out.append(f"route: {job['route']} (each piece runs as {ROUTES[job['route']]})")
    if job["branch"]:
        out.append(f"branch: {job['branch']}, made from {job['base']}")
    out.append(f"next: finish run {run['id']} ({run['formation']}), then attach it" if run else f"next: {next_line(job)}")
    return "\n".join(out)


__all__ = ["ROUTES", "attach_run", "back_to", "format_job", "list_jobs", "load_job", "next_line", "ok_step", "pause_job",
           "pull_request", "resume_job", "risk_words", "run_check", "running", "set_brief", "set_plan", "start_job", "sync_job"]
