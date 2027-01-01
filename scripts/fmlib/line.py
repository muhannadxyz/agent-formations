"""Factory line (engine "line"): proven findings, the risk check, and the person's approve, rework or reject.

Findings. When a critic's hand-off note has a `failed` claim that its facts
support, it becomes an open finding, keyed by its command. It closes only
when a later recorded run of the same command (by any agent, or the main
session) passes, or when the reviewer who opened it re-checks the same
criterion with a passing command of its own and names the finding
(`"closes": "f1"` on a `done` claim). A proof command can go stale after a
fix (say it hard-coded the old values), so the reviewer's own re-check
counts. A finding whose command comes back after it was closed is a repeat:
the line stops and hands it to the person.
"""
from __future__ import annotations

import re
import shlex
from pathlib import Path

from .hosts import set_host
from .common import PLUGIN_ROOT, FormationError, python_words
from .formations import ALWAYS_ASK, add_watcher, load_formation
from .planning import RISKY_RE
from .store import (_git, _git_out, _is_branch, _locked, _now_iso, is_git_repo, load_run, log_event,
                    read_events, run_dir, save_run)

# what each always_ask word means, by changed file path
ASK_RE = {
    "migrations": re.compile(r"(^|/)(migrations?|migrate|alembic|db/migrate)/|\.sql$", re.IGNORECASE),
    "ci": re.compile(r"(^|/)\.github/|(^|/)\.gitlab-ci\.yml$|(^|/)\.circleci/|(^|/)Jenkinsfile$"
                     r"|(^|/)azure-pipelines\.yml$|(^|/)\.buildkite/", re.IGNORECASE),
    "deploy": re.compile(r"(^|/)(Dockerfile|docker-compose[^/]*\.ya?ml|Procfile|vercel\.json|netlify\.toml"
                         r"|fly\.toml|app\.ya?ml)$|(^|/)(deploy|k8s|kubernetes|helm|terraform|infra)/|\.tf$",
                         re.IGNORECASE),
    "new-dependency": re.compile(r"(^|/)(package\.json|package-lock\.json|yarn\.lock|pnpm-lock\.yaml"
                                 r"|requirements[^/]*\.txt|pyproject\.toml|poetry\.lock|uv\.lock|Pipfile(\.lock)?"
                                 r"|go\.mod|go\.sum|Cargo\.toml|Cargo\.lock|Gemfile(\.lock)?|composer\.json"
                                 r"|pom\.xml|build\.gradle(\.kts)?)$", re.IGNORECASE),
}
ASK_WORDS = {"migrations": "a database migration", "ci": "CI configuration", "deploy": "deploy configuration",
             "new-dependency": "dependencies"}
SCREEN_RE = re.compile(r"\.(tsx|jsx|vue|svelte|astro|css|scss|sass|less|html?|erb|hbs|ejs|njk|liquid"
                       r"|swift|xib|storyboard|kt|dart)$|(^|/)(components?|views?|pages|screens|ui|templates)/",
                       re.IGNORECASE)
# Page markup or styles written inside a code file, such as a login form in a .py file.
MARKUP_RE = re.compile(r"</?(html|body|div|form|input|button|label|h[1-6]|p|span|table|ul|nav|main|section|style|img)\b[^<]*>",
                       re.IGNORECASE)
CODE_RE = re.compile(r"\.(py|rb|php|go|rs|java|cs|js|mjs|cjs|ts|ex|exs|pl|lua)$", re.IGNORECASE)
TEST_RE = re.compile(r"(^|/)(tests?|spec|__tests__)/|(^|/)test_|[._-](test|spec)\.")


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------

def _command_of(ev: dict | None) -> str | None:
    cmd = (ev or {}).get("data", {}).get("command")
    return cmd.strip() if isinstance(cmd, str) and cmd.strip() else None


def _passed(ev: dict | None) -> bool:
    return bool(ev) and ev.get("kind") == "tool" and ev.get("data", {}).get("exit_code") == 0


def track_findings(run: dict, aid: str, kind: str | None, claims: list[dict], results: list[str],
                   events: list[dict]) -> list[str]:
    """Update run["findings"] from one hand-off note. Returns what changed, as short lines."""
    findings = run.setdefault("findings", [])
    changed, new = [], []
    if kind == "critic":
        for c, v in zip(claims, results):
            if c["status"] != "failed" or v != "supported":
                continue
            ev = events[c["fact"]]
            cmd = _command_of(ev)
            same = [f for f in findings if f["command"] == cmd]
            here = next((f for f in new if f["command"] == cmd), None)
            if here:  # one command that proves two problems: one finding that names both
                if c["text"] not in here["text"]:
                    here["text"] += f" Also: {c['text']}"
                    changed.append(f"{here['id']} also covers: {c['text']}")
                continue
            if any(f["state"] == "open" for f in same):
                continue  # already open: the same finding from another reviewer or round
            f = {"id": f"f{len(findings) + 1}", "agent": aid, "text": c["text"], "command": cmd,
                 "fact": c["fact"], "round": run.get("round", 1), "state": "open", "closed_by": None,
                 "repeat": bool(same)}
            findings.append(f)
            new.append(f)
            changed.append(f"{f['id']} open{' (REPEAT)' if f['repeat'] else ''}: {f['text']}")
    for c, v in zip(claims, results):  # a passing re-run of a finding's command closes it
        if c["status"] == "done" and v == "supported":
            if c.get("closes"):
                changed += _close_named(findings, events, c["fact"], c["closes"], aid)
            changed += _close_by(findings, events, c["fact"])
    return changed


def _close_named(findings: list[dict], events: list[dict], fact: int | None, fid: str, aid: str) -> list[str]:
    """The reviewer who opened finding `fid` re-checked it with a passing command of its own."""
    ev = events[fact] if isinstance(fact, int) and 0 <= fact < len(events) else None
    f = next((x for x in findings if x["id"] == fid), None)
    if f is None or f["state"] != "open" or not _passed(ev) or not _command_of(ev):
        return []
    if f["agent"] != aid or ev.get("agent") != aid or fact <= f["fact"]:
        return []  # only the reviewer that opened it, with its own run recorded after the finding
    f["state"], f["closed_by"], f["closed_with"] = "closed", fact, _command_of(ev)
    return [f"{fid} closed by #{fact} ({aid}'s re-check)"]


def _close_by(findings: list[dict], events: list[dict], fact: int | None) -> list[str]:
    ev = events[fact] if isinstance(fact, int) and 0 <= fact < len(events) else None
    cmd = _command_of(ev)
    if not cmd or not _passed(ev):
        return []
    out = []
    for f in findings:
        if f["state"] == "open" and f["command"] == cmd and fact > f["fact"]:
            f["state"], f["closed_by"] = "closed", fact
            out.append(f"{f['id']} closed by #{fact}")
    return out


def open_findings(run: dict) -> list[dict]:
    return [f for f in run.get("findings") or [] if f.get("state") == "open"]


def close_finding(project: Path, fid: str, fact: int) -> dict:
    """Close a finding with a recorded passing run of its own command (by the main session or any agent)."""
    with _locked(project):
        run = load_run(project)
        f = next((x for x in run.get("findings") or [] if x["id"] == fid), None)
        if f is None:
            raise FormationError(f"there is no finding {fid}. Fix: use an id from `fm.py findings`.")
        if f["state"] != "open":
            return f
        events = read_events(project, run["id"])
        ev = events[fact] if 0 <= fact < len(events) else None
        if _command_of(ev) != f["command"] or not _passed(ev) or fact <= f["fact"]:
            raise FormationError(
                f"event #{fact} is not a passing run of `{f['command']}` recorded after the finding (#{f['fact']}). "
                "Fix: run exactly that command again after the fix, then pass its event number from "
                "`fm.py events --last 5`.")
        f["state"], f["closed_by"] = "closed", fact
        save_run(project, run)
        log_event(project, "finding", {"id": fid, "state": "closed", "fact": fact})
        return f


_QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")
_PIPE = re.compile(r"(?<![|>])\|(?![|&])")


def piped(command) -> bool:
    """Does this shell command pipe one command into another without `pipefail`? Then its exit code
    is only the last command's: `npm test | tail` exits 0 even when the tests fail."""
    if not isinstance(command, str) or "|" not in command:
        return False
    bare = _QUOTED.sub("", command)
    return bool(_PIPE.search(bare)) and "pipefail" not in bare


# ---------------------------------------------------------------------------
# The app check
# ---------------------------------------------------------------------------

_CD = re.compile(r"^\s*cd\s+(?:'[^']*'|\"[^\"]*\"|[^\s;&|]+)\s*&&\s*")
_REDIRECT = re.compile(r"\d?>&\d")


def is_app_run(ev: dict | None) -> bool:
    """A recorded run of the plugin's own apprun.py whose exit code is the check's: a leading `cd` is fine,
    but anything chained or piped after it could hide a failure."""
    cmd = _command_of(ev)
    if not cmd:
        return False
    cmd = _CD.sub("", cmd.replace("\\\n", " "), count=1)
    if re.search(r"[;&|\n]", _REDIRECT.sub("", _QUOTED.sub("", cmd))):
        return False
    try:
        words = shlex.split(cmd)
    except ValueError:
        return False
    while words and re.match(r"[A-Za-z_]\w*=", words[0]):  # settings such as PORT=3001 before the command
        words.pop(0)
    n = python_words(words)
    return (n > 0 and len(words) > n
            and Path(words[n]).resolve() == (PLUGIN_ROOT / "scripts" / "apprun.py").resolve())


def app_check_missing(run: dict, events: list[dict]) -> str | None:
    """Why a run with an app check can't finish as done yet, or None.

    The app must have been started and tried, with a pass, after the last build; or the main session
    must have said why it can't be (the agent marked `stopped` with a note).
    """
    built = max((i for i, e in enumerate(events) if e.get("kind") == "handoff"
                 and any(a["id"] == e.get("agent") and a.get("kind") in ("builder", "worker") for a in run["agents"])),
                default=-1)
    for a in run["agents"]:
        if a.get("only_if") != "runnable-app" or (a.get("state") == "stopped" and str(a.get("note") or "").strip()):
            continue
        tries = [e for i, e in enumerate(events) if i > built and e.get("agent") == a["id"] and is_app_run(e)]
        if tries and _passed(tries[-1]):
            continue
        why = "its last try failed" if tries else "it has not started the app since the last build"
        return (f"{a['id']} has not passed on the final code ({why}), so the run can't finish as done. Fix: run "
                f"{a['id']} (running.md, Factory line), or if this project has no app to start, "
                f"`fm.py agent {a['id']} stopped --note 'why'`.")
    return None


def app_check_line(run: dict) -> str | None:
    """One line for the approver and the person when the app was not tried."""
    for a in run["agents"]:
        if a.get("only_if") == "runnable-app" and a.get("state") == "stopped" and a.get("note"):
            return f"app not tried: {a['note']}"
    return None


# ---------------------------------------------------------------------------
# Risk
# ---------------------------------------------------------------------------

def changed_files(project: Path, run: dict) -> list[str]:
    """Files the run changed: its branch against the start commit, plus new files."""
    if not is_git_repo(project) or not run.get("start_commit"):
        return []
    files = set((_git_out(project, "diff", "--name-only", "--end-of-options", run["start_commit"]) or "")
                .splitlines())
    files |= set((_git_out(project, "ls-files", "--others", "--exclude-standard") or "").splitlines())
    return sorted(f for f in files if f and not f.startswith(".formations/"))


def _changes_markup(project: Path, run: dict, files: list[str]) -> bool:
    """Whether a changed line of a code file (not a test) holds page markup."""
    code = [p for p in files if CODE_RE.search(p) and not TEST_RE.search(p)]
    if not code:
        return False
    diff = _git_out(project, "diff", "-U0", "--relative", "--end-of-options", run["start_commit"], "--",
                    *[f":(literal){p}" for p in code]) or ""
    lines = [x[1:] for x in diff.splitlines() if x[:1] in "+-" and x[:3] not in ("+++", "---")]
    for p in (_git_out(project, "ls-files", "--others", "--exclude-standard") or "").splitlines():
        if p in code:
            try:
                lines += (Path(project) / p).read_text(encoding="utf-8", errors="replace")[:200_000].splitlines()
            except OSError:
                pass
    return any(MARKUP_RE.search(x) for x in lines)


def risk_report(project: Path, run: dict | None = None) -> dict:
    """Why the approver must hand this run to the person (empty = low risk), and whether screens changed."""
    run = run or load_run(project)
    files = changed_files(project, run)
    try:
        ask = load_formation(run["formation"], project).get("always_ask", [])
    except FormationError:
        ask = list(ALWAYS_ASK)
    reasons = []
    if run.get("risky"):
        reasons.append("the work was marked risky when it started")
    risky = [p for p in files if RISKY_RE.search(p)]
    if risky:
        reasons.append("touches login, payments, sessions, secrets or personal data: " + ", ".join(risky[:5]))
    for word in ask:
        hits = [p for p in files if ASK_RE[word].search(p)]
        if hits:
            reasons.append(f"changes {ASK_WORDS[word]}: " + ", ".join(hits[:5]))
    still = open_findings(run)
    if still:
        reasons.append(f"{len(still)} proven finding(s) still open: " + ", ".join(f["id"] for f in still))
    if any(f.get("repeat") for f in run.get("findings") or []):
        reasons.append("a finding came back after it was fixed")
    return {"files": files, "reasons": reasons, 
            "screens": any(SCREEN_RE.search(p) for p in files) or _changes_markup(project, run, files)}


# ---------------------------------------------------------------------------
# The person's decision on a finished run
# ---------------------------------------------------------------------------

def _local_branch(project: Path, name) -> bool:
    """`name` is a plain local branch that exists (the branch a run started from)."""
    return (isinstance(name, str) and bool(name) and not name.startswith("-") and ".." not in name
            and bool(_git_out(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}")))


def _finished(project: Path, rid: str) -> dict:
    run = load_run(project, rid)
    if run.get("state") == "active":
        raise FormationError(f"run {rid} is still running. Fix: wait until it finishes, or stop it with `fm.py off`.")
    return run


def _decide(project: Path, run: dict, choice: str, note: str = "") -> None:
    from .runs import _write_record  # runs imports this module
    run["decision"] = {"choice": choice, "by": "person", "note": note, "at": _now_iso()}
    save_run(project, run)
    log_event(project, "decision", {"choice": choice, "note": note}, rid=run["id"])
    _write_record(project, run)


def approve_run(project: Path, rid: str) -> dict:
    """The person's approve: merge the run's branch into the branch it started from. Never pushes."""
    project = Path(project)
    with _locked(project):
        run = _finished(project, rid)
        branch, base = run.get("branch"), run.get("base_branch")
        if not is_git_repo(project) or not branch or not _is_branch(branch):
            raise FormationError(f"run {rid} has no branch to merge. Fix: its changes are already in place.")
        if not _local_branch(project, base) or base == branch:
            raise FormationError(f"run {rid} does not know which branch it started from. "
                                 f"Fix: merge it yourself: `git checkout <your branch>` then `git merge --no-ff {branch}`.")
        if _git_out(project, "status", "--porcelain"):
            raise FormationError("the project has uncommitted changes, so nothing was merged. "
                                 "Fix: commit or stash them, then approve again.")
        if not _git_out(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
            raise FormationError(f"branch {branch} is gone. Fix: nothing to merge.")
        r = _git(project, "checkout", "-q", base)
        if r is None or r.returncode != 0:
            raise FormationError(f"could not switch to {base} ({(r.stderr.strip() if r else 'git not found')}). "
                                 "Fix: resolve that, then approve again.")
        title = (run.get("task") or "").strip().splitlines()[0][:72] if (run.get("task") or "").strip() else rid
        r = _git(project, "merge", "--no-ff", "-m", f"Merge {branch}: {title}", "--end-of-options", branch)
        if r is None or r.returncode != 0:
            conflict = bool(_git_out(project, "diff", "--name-only", "--diff-filter=U"))
            _git(project, "merge", "--abort")
            if conflict:
                raise FormationError(f"{branch} does not merge cleanly into {base}, so nothing was merged. "
                                     "Fix: send it back with rework, or merge it by hand.")
            err = (r.stderr.strip().splitlines() or ["git not found"])[-1] if r is not None else "git not found"
            raise FormationError(f"git could not merge {branch} into {base} ({err}), so nothing was merged. "
                                 "Fix: resolve that, then approve again.")
        merged = _git_out(project, "rev-parse", "HEAD")
        _decide(project, run, "approved")
        return {"base": base, "branch": branch, "commit": merged, "open": open_findings(run)}


def reject_run(project: Path, rid: str, note: str = "") -> dict:
    with _locked(project):
        run = _finished(project, rid)
        _decide(project, run, "rejected", note)
        return run


def rework_run(project: Path, rid: str, note: str) -> str:
    """Send a finished run back: a new run of the same formation on the same branch, with the person's note."""
    from .runs import start_run  # runs imports this module
    if not note.strip():
        raise FormationError("rework needs a note saying what to change. Fix: pass --note-file with the note.")
    project = Path(project)
    run = _finished(project, rid)
    set_host(run.get("tool"))
    branch = run.get("branch")
    if is_git_repo(project) and branch and _is_branch(branch):
        if _git_out(project, "status", "--porcelain"):
            raise FormationError("the project has uncommitted changes. Fix: commit or stash them, then rework again.")
        r = _git(project, "checkout", "-q", branch)
        if r is None or r.returncode != 0:
            raise FormationError(f"could not switch to {branch}. Fix: check that the branch still exists.")
    task = f"{run.get('task', '')}\n\nRework requested by the person:\n{note.strip()}"
    f = load_formation(run["formation"], project)
    roles = {r["name"] for r in (add_watcher(f) if run.get("watch") else f)["roles"]}  # the file may have changed since

    def same(picks):  # what the person chose for the first run holds for this one too
        return ",".join(f"{k}={v}" for k, v in (picks or {}).items() if k in roles) or None

    with _locked(project):
        _decide(project, load_run(project, rid), "rework", note.strip())
    return start_run(project, run["formation"], task, "person", "rework of " + rid, run.get("max_rounds"), None,
                     same(run.get("models")), effort=same(run.get("efforts")), session_model=run.get("session_model", ""), risky=bool(run.get("risky")),
                     from_run=rid, keep_branch=branch if branch and _is_branch(branch) else None,
                     base_branch=run.get("base_branch"), watch=bool(run.get("watch")))


__all__ = ["app_check_line", "app_check_missing", "approve_run", "changed_files", "close_finding", "is_app_run", "open_findings", "piped", "reject_run", "rework_run",
           "risk_report", "track_findings"]
