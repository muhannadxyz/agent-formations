"""Blame, export, clearing records, the status line and the live view page."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import stat
from datetime import datetime
from pathlib import Path

from .common import PLUGIN_ROOT, FormationError, path_pattern
from .store import (_ensure_fdir, _locked, _update_index, _write_atomic, active_id, fdir, is_guess, is_run_id, js_dump,
                    read_events, run_dir, valid_run)

EDIT_TOOL_NAMES = ("Edit", "Write", "NotebookEdit", "MultiEdit")
STATE_ICONS = {"waiting": "○", "working": "●", "done": "✓", "failed": "✗", "stopped": "■"}
_WORKTREE_RE = re.compile(r"^\.formations/worktrees/[^/]+/[^/]+/")


def _run_ids(project: Path) -> list[str]:
    d = fdir(project) / "runs"
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_dir() and is_run_id(p.name))


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _norm_path(project: Path, path: str) -> str:
    """Project-relative posix path; entrant worktree prefixes are dropped."""
    p = Path(path)
    if p.is_absolute():
        try:
            p = Path(os.path.normpath(p)).relative_to(Path(project).resolve())
        except ValueError:
            return os.path.normpath(str(p))
    rel = Path(os.path.normpath(p)).as_posix()
    return _WORKTREE_RE.sub("", rel)


# ---------------------------------------------------------------------------
# Blame
# ---------------------------------------------------------------------------

def _who(run: dict, agent: str | None) -> str:
    for a in run.get("agents", []):
        if a.get("id") == agent:
            return f"{a.get('name', agent)} ({a.get('role', agent)})"
    return "main (main session)" if agent in (None, "main") else f"{agent} ({agent})"


def blame(project: Path, file: str) -> list[tuple[int, str, str]]:
    """(line number, text, "name (role) · formation · round N" or "—") for each line of `file`."""
    project = Path(project)
    target = Path(file)
    full = target if target.is_absolute() else project / target
    try:
        lines = full.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        raise FormationError(f"cannot read {file}. Fix: pass a file inside the project.") from None
    want = _norm_path(project, str(full.resolve()))
    latest: dict[str, str] = {}  # stripped line -> attribution of the latest edit containing it
    for rid in _run_ids(project):
        run = _read_json(run_dir(project, rid) / "run.json")
        if not isinstance(run, dict):
            continue
        for ev in read_events(project, rid):
            d = ev.get("data") or {}
            if ev.get("kind") != "tool" or d.get("tool_name") not in EDIT_TOOL_NAMES:
                continue
            if not isinstance(d.get("file_path"), str) or not isinstance(d.get("text"), str):
                continue
            if _norm_path(project, d["file_path"]) != want:
                continue
            who = f"{_who(run, ev.get('agent'))} · {run.get('formation')} · round {ev.get('round', 1)}"
            for line in d["text"].splitlines():
                s = line.strip()
                if s:
                    latest[s] = who
    return [(n, text, latest.get(text.strip(), "—") if text.strip() else "—")
            for n, text in enumerate(lines, 1)]


def format_blame(rows: list[tuple[int, str, str]]) -> str:
    width = max([len(r[2]) for r in rows] + [1])
    return "\n".join(f"{n:>5}  {who:<{width}}  {text}" for n, text, who in rows)


# ---------------------------------------------------------------------------
# Export with redaction
# ---------------------------------------------------------------------------

_VALUE = r"""(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|[^\s"',;]+)"""

SECRET_PATTERNS = [
    # PEM and PGP private keys, whole block (to the end of the text if the END line was cut off)
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z0-9 ]*-----|\Z)"),
     "[redacted]"),
    # user info in URLs: scheme://user@host, scheme://user:pass@host (up to the last @ before the host)
    (re.compile(r"\b([A-Za-z][A-Za-z0-9+.-]*://)[^\s/?#@]*(?:@[^\s/?#@]*)*@"), r"\1[redacted]@"),
    (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 [redacted]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]+"), "[redacted]"),
    (re.compile(r"\bgh[opusr]_[A-Za-z0-9]+"), "[redacted]"),
    (re.compile(r"\bxox[abeprs]-[A-Za-z0-9-]+"), "[redacted]"),
    (re.compile(r"\bxapp-[A-Za-z0-9-]+"), "[redacted]"),
    (re.compile(r"\b(hooks\.slack\.com/(?:services|workflows|triggers)/)[A-Za-z0-9/_-]+"), r"\1[redacted]"),
    (re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]+"), "[redacted]"),
    (re.compile(r"\bwhsec_[A-Za-z0-9]+"), "[redacted]"),
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[redacted]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[redacted]"),
    (re.compile(r"\bya29\.[0-9A-Za-z_-]+"), "[redacted]"),
    (re.compile(r"\bSG\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "[redacted]"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"), "[redacted]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{35}"), "[redacted]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+"), "[redacted]"),
    (re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"), "[redacted]"),
    (re.compile(r"\bhf_[A-Za-z0-9]{20,}"), "[redacted]"),
    (re.compile(r"(?i)\b(AccountKey\s*=\s*)[^;\s\"']+"), r"\1[redacted]"),
    (re.compile(r"(?i)(Authorization\s*[:=]\s*[\"']?Basic)\s+[A-Za-z0-9+/=]{6,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)(Authorization\s*[:=]\s*[\"']?(?:token|Digest|Bot))\s+[^\s\"']+"), r"\1 [redacted]"),
    (re.compile(r"(?i)\b((?:Set-)?Cookie\s*:\s*)[^\r\n\"']+"), r"\1[redacted]"),
    (re.compile(r"\b(mysql(?:dump|admin)?\b[^\n]*?\s-p)(?=\S)\S+"), r"\1[redacted]"),
    (re.compile(r"(?i)\b(login\b[^\n]*?\s-p\s+)\S+"), r"\1[redacted]"),
    (re.compile(r"(--user[=\s]+)([^\s:]+):\S+"), r"\1\2:[redacted]"),
    (re.compile(r"\b(PGPASSWORD\s+)\S+"), r"\1[redacted]"),
    # command-line secrets: --password X, -p X after sshpass, curl -u user:pass (or -uuser:pass)
    (re.compile(r"(?i)(--?(?:password|passwd|pass|token|secret|api-?key)(?:\s+|=))(?:\"[^\"]*\"|'[^']*'|\S+)"),
     r"\1[redacted]"),
    (re.compile(r"\b(sshpass\s+-p\s*)\S+"), r"\1[redacted]"),
    (re.compile(r"(\s-u\s*)([^\s:]+):\S+"), r"\1\2:[redacted]"),
    # aws configure set aws_secret_access_key VALUE (the = and : forms are caught below)
    (re.compile(r"(?i)\b(aws_secret_access_key|aws_session_token)(\s+)(?![=:\s])" + _VALUE), r"\1\2[redacted]"),
    # the plan's key = value rule, widened so AWS_SECRET_ACCESS_KEY=... and "token": "..." match too;
    # a quoted value is redacted whole, quotes included
    (re.compile(r"(?i)\b([\w-]*(?:secret|token|password|passwd|api[_-]?key|private[_-]?key|credential)[\w-]*)"
                r"([\"']?\s*[=:]\s*)" + _VALUE),
     r"\1\2[redacted]"),
    # upper-case environment names with an underscore, such as DB_PASS=..., MYSQL_PWD=..., SESSION_ID=...
    (re.compile(r"\b(?=[A-Z0-9_]*_)([A-Z0-9_]*(?:PASS|PWD|SECRET|TOKEN|AUTH|CREDENTIAL|PRIVATE_KEY|API_KEY|COOKIE"
                r"|SESSION)[A-Z0-9_]*)([\"']?\s*[=:]\s*)(?!\[redacted\])" + _VALUE),
     r"\1\2[redacted]"),
]


def _home_rx(home: str):
    # the home folder only as a whole path part: /Users/ann/x and /Users/ann, never /Users/annie
    return re.compile(path_pattern(home) + r"(?![\w-]|\.[\w-])")


def redact(value, home: str | None = None):
    home = home if home is not None else str(Path.home())
    if isinstance(value, str):
        s = value
        if home and home.rstrip("/"):
            s = _home_rx(home).sub("~", s)
        for rx, repl in SECRET_PATTERNS:
            s = rx.sub(repl, s)
        return s
    if isinstance(value, list):
        return [redact(v, home) for v in value]
    if isinstance(value, dict):
        return {k: redact(v, home) for k, v in value.items()}
    return value


def export(project: Path) -> Path:
    """Write .formations/export-<date>.json: every run's record and events, redacted."""
    project = Path(project)
    if not fdir(project).is_dir():
        raise FormationError("there are no runs to export. Fix: start a run first.")
    runs = []
    for rid in _run_ids(project):
        d = run_dir(project, rid)
        runs.append({"id": rid, "record": _read_json(d / "record.json"), "run": _read_json(d / "run.json"),
                     "events": read_events(project, rid)})
    data = redact({"exported": datetime.now().astimezone().isoformat(timespec="seconds"),
                   "note": "secrets and the home folder path are redacted", "runs": runs})
    path = fdir(project) / f"export-{datetime.now().strftime('%Y-%m-%d')}.json"
    _write_atomic(path, json.dumps(data, indent=1))
    return path


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

def list_records(project: Path) -> list[dict]:
    out = []
    for rid in _run_ids(project):
        rec = _read_json(run_dir(project, rid) / "record.json")
        run = _read_json(run_dir(project, rid) / "run.json") or {}
        src = rec if isinstance(rec, dict) else run
        out.append({"id": rid, "formation": src.get("formation"), "result": src.get("result") or run.get("state"),
                    "task": src.get("task"), "recorded": isinstance(rec, dict)})
    return out


def records_clear(project: Path, yes: bool) -> int:
    """Delete .formations/runs (all run folders and records). Needs yes=True."""
    project = Path(project)
    runs = fdir(project) / "runs"
    n = len(_run_ids(project))
    if not runs.exists():
        return 0
    with _locked(project):
        act = active_id(project)
        if act and run_dir(project, act).is_dir():
            raise FormationError(f"run {act} is still active. Fix: stop it with `fm.py off` first.")
        if not yes:
            raise FormationError(f"this deletes {n} run folder(s) under .formations/runs and cannot be undone. "
                                 "Fix: run again with --yes once the person has agreed.")
        shutil.rmtree(runs)
        if act:
            (fdir(project) / "active").unlink(missing_ok=True)
    return n


# ---------------------------------------------------------------------------
# Status line
# ---------------------------------------------------------------------------

def statusline(project: Path) -> str:
    """One line, e.g. `◆ critic-pair · round 2/3 · builder ✓ done · critic ● working`; "" if no run."""
    rid = active_id(project)
    if not rid:
        return ""
    run = _read_json(run_dir(project, rid) / "run.json")
    if not isinstance(run, dict) or not isinstance(run.get("agents"), list):
        return ""
    parts = [f"◆ {run.get('formation')}",
             f"round {run.get('round', 1)}/{run.get('round_cap') or (run.get('limits') or {}).get('rounds', '?')}"]
    for a in run["agents"]:
        st = a.get("state", "waiting")
        parts.append(f"{a.get('label', a.get('id'))}{'?' if is_guess(run, a.get('id')) else ''} {STATE_ICONS.get(st, '?')} {st}")
    # run files are data: never let them send terminal control codes to the status line
    return "".join(ch for ch in " · ".join(parts) if ch.isprintable())[:300]


def find_project_up(start: Path) -> Path:
    """The nearest folder at or above `start` with a .formations/ folder (else `start`)."""
    start = Path(start)
    for p in (start, *start.parents):
        if (p / ".formations").is_dir():
            return p
    return start


STATUSLINE_SH = PLUGIN_ROOT / "scripts" / "statusline.sh"


def _settings_file() -> Path:
    return Path.home() / ".claude" / "settings.json"


def statusline_install(apply: bool) -> tuple[str, Path | None]:
    """Describe (and with apply=True write) the settings.json change. Returns (message, backup path)."""
    path = _settings_file()
    settings = {}
    if path.exists():
        settings = _read_json(path)
        if not isinstance(settings, dict):
            raise FormationError(f"{path} is not valid JSON, so it was left alone. Fix: correct it, then try again.")
    old = settings.get("statusLine") if isinstance(settings.get("statusLine"), dict) else None
    ours = f"sh {shlex.quote(str(STATUSLINE_SH))}"
    old_cmd = (old or {}).get("command")
    if isinstance(old_cmd, str) and "statusline.sh" in old_cmd and str(STATUSLINE_SH.parent) in old_cmd:
        return f"The status line already includes Agent Formations ({path}). Nothing to change.", None
    new = dict(old or {})
    new["type"] = "command"
    new["command"] = f"FORMATIONS_WRAP={shlex.quote(old_cmd)} {ours}" if isinstance(old_cmd, str) and old_cmd \
        else ours
    lines = [f"File: {path}", "Change:",
             f"  before: \"statusLine\": {json.dumps(old) if old else '(none)'}",
             f"  after:  \"statusLine\": {json.dumps(new)}"]
    if old_cmd:
        lines.append("Your current status line still shows, after the formation status.")
    if not apply:
        lines.append("Nothing was written. Run `fm.py statusline-install --apply` to make this change "
                     "(a copy is kept as settings.json.bak).")
        return "\n".join(lines), None
    path.parent.mkdir(parents=True, exist_ok=True)
    bak = None
    if path.exists():
        bak = path.with_name("settings.json.bak")
        shutil.copy2(path, bak)
    settings["statusLine"] = new
    target = path.resolve() if path.is_symlink() else path  # keep a dotfiles symlink pointing where it did
    mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o600
    tmp = target.with_name(target.name + ".tmp")
    if tmp.exists() or tmp.is_symlink():
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)  # never readable by others, even briefly
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(settings, indent=2) + "\n")
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()
    lines.append(f"Written. Backup: {bak}" if bak else "Written (there was no settings file before).")
    return "\n".join(lines), bak


# ---------------------------------------------------------------------------
# Live view
# ---------------------------------------------------------------------------

VIEW_PAGE = PLUGIN_ROOT / "view" / "view.html"


def refresh_view_data(project: Path) -> list[str]:
    """Write live.js and events.js again for every run from run.json and events.jsonl, then index.js.

    The page loads these files as scripts, so they are always made here, never taken as found.
    Runs whose run.json does not follow the rules are left out of the index. Returns the runs shown.
    """
    shown = []
    with _locked(project, create=True):
        for rid in _run_ids(project):
            d = run_dir(project, rid)
            run = valid_run(project, rid)
            if run is None or d.is_symlink():
                continue
            _write_atomic(d / "live.js", js_dump("FORMATION_LIVE", run))
            _write_atomic(d / "events.js", js_dump("FORMATION_EVENTS", read_events(project, rid)))
            shown.append(rid)
        _update_index(project)
    return shown


def view(project: Path, open_page: bool = True, serve: bool = False) -> str:
    """Copy the live view page to .formations/view.html; return its address (and open it).

    With `serve`, the page is served on 127.0.0.1 (see viewserver.py), because some browsers and app
    panes won't let a file:// page load the run files beside it; if the server can't start, the
    file:// address is used."""
    import subprocess
    import sys
    d = _ensure_fdir(project)
    refresh_view_data(project)
    dest = d / "view.html"
    _write_atomic(dest, VIEW_PAGE.read_text(encoding="utf-8"))
    url = dest.resolve().as_uri()
    if serve:
        from .viewserver import start_server
        url = start_server(project, PLUGIN_ROOT / "scripts" / "fm.py") or url
    if open_page:
        try:
            if sys.platform == "win32":
                os.startfile(url if url.startswith("http") else str(dest))  # opens it in the default browser
            else:
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, AttributeError):
            pass  # the URL is printed; the person can open it by hand
    return url
