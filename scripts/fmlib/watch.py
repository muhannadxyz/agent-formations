"""The guard behind Watcher and `--watch`: what is off limits, and whether the watcher cleared the work.

The hook asks `guard_reason` before every file or command. A sub-agent's call is refused; the main session's
is put to the person. This is a fence, not a sandbox: it reads names and commands, so a script that hides what
it does gets past it. The watcher, a reader, looks at the work itself afterwards.
"""
from __future__ import annotations

import re
from pathlib import Path

from .common import FormationError, path_pattern
from .formations import WATCHER
from .parallel import covers, norm_area
from .store import _git_out, _locked, is_git_repo, load_run, log_event, read_events, save_run
from .tools import redact

SECRET_PATH = re.compile(
    r"(?:^|/)\.env(?:\.(?!example|sample|template|dist)[\w.-]+)?$|(?:^|/)\.envrc$"
    r"|\.(?:pem|key|p12|pfx|jks|keystore|kdbx|tfvars|tfstate)$|(?:^|/)id_(?:rsa|dsa|ecdsa|ed25519)$"
    r"|(?:^|/)\.(?:aws|ssh|gnupg|kube|docker)(?:/|$)|(?:^|/)\.(?:netrc|npmrc|pypirc|pgpass)$"
    r"|(?:^|/)(?:secrets?|credentials?)(?:/|$|\.(?:json|ya?ml|toml|ini|env|txt|enc)$)"
    r"|(?:^|/)[^/]*service[-_]?account[^/]*\.json$", re.IGNORECASE)
LIVE_PATH = re.compile(
    r"(?:^|/)(?:prod|production)(?:/|[^/]*\.(?:ya?ml|json|env|toml|ini|conf|cfg|properties)$)"
    r"|(?:^|/)[^/]*[._-](?:prod|production)\.(?:ya?ml|json|env|toml|ini|conf|cfg|properties)$"
    r"|\.(?:sqlite3?|db|dump)$", re.IGNORECASE)
_AT = r"(?:^|[\s;&|(`])(?:sudo\s+)?"
COMMANDS = (
    ("prints secrets", re.compile(_AT + r"(?:printenv\b|env\s*(?:$|[|;&>]))|\bsecurity\s+find-|\bgh\s+auth\s+token\b")),
    ("deletes files in bulk", re.compile(_AT + r"rm\s+(?:-\S+\s+)*-(?:[a-zA-Z]*[rR][a-zA-Z]*|-recursive)\b|\bfind\b.*\s-delete\b")),
    ("throws work away", re.compile(r"\bgit\s+(?:reset\s+--hard|clean\s+-\S*f|checkout\s+--\s|branch\s+-D|push\s+.*(?:--force|-f)\b)")),
    ("publishes", re.compile(r"\bgit\s+push\b|\b(?:npm|yarn|pnpm|cargo)\s+publish\b|\btwine\s+upload\b|\bdocker\s+push\b"
                             r"|\bgh\s+release\s+create\b")),
    ("touches a live system", re.compile(
        _AT + r"(?:kubectl|helm|terraform|tofu|pulumi|ansible(?:-playbook)?|aws|gcloud|az|heroku|vercel|netlify|flyctl|fly|"
        r"wrangler|firebase|serverless|sls)\s+\S|\s--prod(?:uction)?\b|\b(?:RAILS_ENV|NODE_ENV|APP_ENV|ENV)=prod(?:uction)?\b",
        re.IGNORECASE)),
    ("works on a database directly", re.compile(
        _AT + r"(?:psql|mysql|mariadb|mongosh?|redis-cli|sqlcmd|pg_dump|pg_restore|mysqldump)\b"
        r"|\b(?:DROP\s+(?:TABLE|DATABASE|SCHEMA)|TRUNCATE\s+(?:TABLE\s+)?\w|DELETE\s+FROM)\b"
        r"|\bmigrate\s+(?:deploy|reset)\b|\bdb:(?:drop|reset|migrate)\b", re.IGNORECASE)),
    ("reaches another machine", re.compile(_AT + r"(?:ssh|scp|sftp|rsync|nc|ncat|telnet|ftp)\s+\S|" + _AT + r"(?:curl|wget)\b")),
)
_LOCAL_URL = re.compile(r"(?:https?://)?(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?(?=[/\s'\"?#]|$)", re.IGNORECASE)
_ANY_URL = re.compile(r"https?://[^\s'\"]+", re.IGNORECASE)
_TOKEN = re.compile(r"[^\s'\"=;|&<>(){}`,]+")


def path_reason(path, allow=()) -> str | None:
    """Why this path is off limits, or None."""
    if not isinstance(path, str) or not path:
        return None
    p = re.sub(r"/+", "/", path.replace("\\", "/"))
    inner = re.sub(r"^.*\.formations/worktrees/[^/]+/[^/]+/", "", p)
    if any(covers(a, inner) or p.endswith("/" + a) for a in allow):
        return None
    if SECRET_PATH.search(p):
        return f"{Path(p).name or p} may hold secrets"
    if LIVE_PATH.search(p):
        return f"{Path(p).name or p} looks like production or live data"
    return None


def command_reason(cmd, allow=(), paths: bool = True) -> str | None:
    """Why this shell command is off limits, or None. `paths=False` looks only at what it does, not at names."""
    if not isinstance(cmd, str) or not cmd.strip():
        return None
    for what, rx in COMMANDS:
        m = rx.search(cmd)
        if not m:
            continue
        if what == "reaches another machine" and re.search(r"(?:curl|wget)\b", m.group(0)):
            urls = _ANY_URL.findall(cmd)
            if (urls or _LOCAL_URL.search(cmd)) and all(_LOCAL_URL.match(u) for u in urls):
                continue  # only this computer
        return f"this command {what}"
    for tok in _TOKEN.findall(cmd) if paths else ():
        why = path_reason(tok, allow)
        if why:
            return why
    return None


def guard_reason(run: dict, tool, ti: dict, paths, project: Path, bookkeeping: bool = False) -> str | None:
    """Why a watched run holds this call back, or None. `paths` are the files it names; the project's own folder
    is left out of every path, so a project that lives in `~/production/` isn't off limits as a whole.
    `bookkeeping`: the main session's own fm.py command, whose notes may name such files."""
    if not run.get("watch"):
        return None
    allow, root = run.get("watch_allow") or [], path_pattern(str(project))
    if tool in ("Bash", "PowerShell"):
        cmd = ti.get("command")
        return command_reason(re.sub(root, ".", cmd) if isinstance(cmd, str) else None, allow, not bookkeeping)
    for p in [*(paths or []), ti.get("file_path"), ti.get("path"), ti.get("glob"),
              ti.get("pattern") if tool == "Glob" else None]:
        inside = re.sub("^" + root + r"[\\/]+", "", p) if isinstance(p, str) else p
        why = path_reason(inside, allow)
        if why:
            return why
    return None


def watch_allow(project: Path, path: str, why: str) -> str:
    """The person said this file or folder is part of the task, so the guard lets agents use it."""
    if not str(why or "").strip():
        raise FormationError("say why. Fix: `fm.py watch allow <path> --note 'the person asked for it'`.")
    area = norm_area(path)
    with _locked(project):
        run = _watched(load_run(project))
        if area not in run.setdefault("watch_allow", []):
            run["watch_allow"].append(area)
        save_run(project, run)
        log_event(project, "watch-allow", {"path": area, "note": why.strip()})
    return area


def _watched(run: dict) -> dict:
    if not run.get("watch"):
        raise FormationError("this run has no watcher. Fix: start it with --watch, or use `fm.py start watcher`.")
    return run


def _added_lines(project: Path, run: dict) -> list[tuple[str, str]]:
    out, name = [], ""
    for line in (_git_out(project, "diff", "--unified=0", "--no-color", "--end-of-options",
                          run["start_commit"]) or "").splitlines():
        if line.startswith("+++ "):
            name = line[6:] if line.startswith("+++ b/") else ""
        elif line.startswith("+") and name:
            out.append((name, line[1:]))
    for f in (_git_out(project, "ls-files", "--others", "--exclude-standard") or "").splitlines():
        try:
            if not f.startswith(".formations/") and (Path(project) / f).stat().st_size < 1_000_000:
                out += [(f, x) for x in (Path(project) / f).read_text(encoding="utf-8", errors="replace").splitlines()]
        except OSError:
            continue
    return out


def watch_report(project: Path, run: dict | None = None) -> dict:
    """What the guard held back, which off-limits files the work changed, and files with a secret-looking line."""
    from .line import changed_files  # line imports planning; kept out of the hook's path
    run = _watched(run or load_run(project))
    held = [{"i": e["i"], "agent": e.get("agent") or "main", "asked": e["kind"] == "asked",
             "what": redact(str(e["data"].get("command") or e["data"].get("file_path") or e["data"].get("tool_name"))),
             "why": e["data"].get("guard")}
            for e in read_events(project, run["id"]) if e.get("kind") in ("denied", "asked") and e["data"].get("guard")]
    files, leaks = changed_files(project, run), []
    if is_git_repo(project) and run.get("start_commit"):
        leaks = sorted({f for f, line in _added_lines(project, run) if redact(line, home="") != line})
    return {"held": held, "files": [f for f in files if path_reason(f)], "leaks": leaks,
            "allowed": run.get("watch_allow") or []}


def clear_missing(run: dict, events: list[dict]) -> str | None:
    """Why a watched run can't finish as done yet, or None: the watcher must clear the final work."""
    if not run.get("watch"):
        return None
    dogs = [a["id"] for a in run["agents"] if a.get("role") == WATCHER]
    last = max((i for i, e in enumerate(events) if e.get("kind") == "handoff" and e.get("agent") not in dogs), default=-1)
    said = [str(e["data"].get("note") or "") for i, e in enumerate(events)
            if i > last and e.get("kind") == "agent" and e.get("agent") in dogs and e["data"].get("note")]
    if said and said[-1].startswith("CLEAR"):
        return None
    why = f"it said: {said[-1]}" if said else "it has not looked at the final work"
    return (f"the watcher has not cleared this run ({why}). Fix: run the watcher (running.md, Watcher) and record its "
            "answer with `fm.py agent watcher done --note 'CLEAR: ...'`, or finish with --result failed.")


__all__ = ["clear_missing", "command_reason", "guard_reason", "path_reason", "watch_allow", "watch_report"]
