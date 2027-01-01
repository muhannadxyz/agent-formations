"""Claims about the project's own files (Fan-out, Council): the quote must be in a file that agent opened.

Also Fan-out's coverage: which of a reader's files nobody has opened yet.
"""
from __future__ import annotations

import re
from pathlib import Path

from .common import FormationError
from .parallel import covers, norm_area
from .store import _git_out, _locked, is_git_repo, is_under, load_run, log_event, read_events, save_run

QUOTE_MAX = 500
QUOTE_MIN = 6            # letters and digits, so a lone bracket proves nothing
FILE_MAX = 5_000_000
_LINES = re.compile(r":\d+(?:-\d+)?$")


def claim_file(k: int, file) -> str:
    """The checked `file` of claim number `k`: a project path, without its line numbers."""
    if not isinstance(file, str) or file.strip().endswith("/"):
        raise FormationError(f"claim {k} file must be one project file. Fix: write it like \"src/app.py:12\".")
    return norm_area(_LINES.sub("", file.strip()))


def claim_quote(k: int, quote) -> str:
    if not isinstance(quote, str) or len(quote) > QUOTE_MAX or len(re.findall(r"\w", quote)) < QUOTE_MIN:
        raise FormationError(f"claim {k} quote must be a short piece of the file, copied exactly. "
                             f"Fix: copy the whole line that backs the claim, with the lines around it if it is "
                             f"short (at most {QUOTE_MAX} characters, more than a word).")
    return quote


def is_read(ev: dict | None) -> bool:
    d = (ev or {}).get("data") or {}
    return (ev or {}).get("kind") == "tool" and d.get("tool_name") == "Read" and bool(d.get("file_path")) \
        and not d.get("failed")


def find_read(events: list[dict], agent: str, file: str) -> int | None:
    """The number of the last event where `agent` opened `file`, or None."""
    for i in range(len(events) - 1, -1, -1):
        if events[i].get("agent") == agent and is_read(events[i]) and events[i]["data"]["file_path"] == file:
            return i
    return None


def _flat(text: str) -> str:
    return " ".join(text.split())


def quote_in_file(project: Path, file: str, quote: str) -> bool:
    """The quote is in the file, whatever its line breaks and indentation."""
    path = Path(project) / file
    try:
        if not is_under(path, Path(project)) or path.stat().st_size > FILE_MAX:
            return False
        return _flat(quote) in _flat(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Coverage (Fan-out)
# ---------------------------------------------------------------------------

def _project_files(project: Path) -> list[str]:
    if is_git_repo(project):
        out = _git_out(project, "-c", "core.quotepath=false", "ls-files", "--cached", "--others", "--exclude-standard") or ""
        files = [f for f in out.splitlines() if (Path(project) / f).is_file()]
    else:
        files = [p.relative_to(project).as_posix() for p in Path(project).rglob("*") if p.is_file()]
    return sorted({f for f in files if not f.startswith((".formations/", ".git/")) and "__pycache__/" not in f})


def coverage(project: Path, run: dict | None = None, events: list[dict] | None = None) -> dict[str, dict]:
    """{reader: {"files": n, "unopened": [...]}} for every reader with a share of the files.

    A file counts as opened by its own reader or by the combiner; one left out with a reason is not listed.
    """
    run = run or load_run(project)
    events = events if events is not None else read_events(project, run["id"])
    everything = _project_files(project)
    parts, skipped = run.get("parts") or {}, run.get("skipped") or {}
    opened: dict[str, set] = {}
    for e in events:
        if is_read(e):
            opened.setdefault(e.get("agent"), set()).add(e["data"]["file_path"])
    others = set().union(*(v for k, v in opened.items() if k not in parts)) if opened else set()
    if run.get("engine") == "sweep":  # each searcher goes through everything itself
        others = set()
        everything = [f for f in everything if (Path(project) / f).stat().st_size]  # nothing to read in an empty file
    out = {}
    for aid, part in parts.items():
        mine = {f for f in everything if any(covers(a, f) for a in part["files"])}
        mine |= {a for a in part["files"] if not a.endswith("/")}  # a named file that is missing is a gap too
        left = [f for f in sorted(mine) if f not in opened.get(aid, set()) | others
                and not any(covers(s, f) for s in skipped)]
        out[aid] = {"files": len(mine), "unopened": left}
    return out


def skip_files(project: Path, path: str, why: str) -> str:
    """Leave a file or folder out of a Fan-out on purpose, with the reason the person will be told."""
    if not str(why or "").strip():
        raise FormationError("say why it is left out. Fix: `fm.py coverage skip <path> --note 'generated code'`.")
    area = norm_area(path)
    with _locked(project):
        run = load_run(project)
        run.setdefault("skipped", {})[area] = why.strip()
        save_run(project, run)
        log_event(project, "skipped", {"path": area, "note": why.strip()})
    return area


def coverage_missing(project: Path, run: dict, events: list[dict]) -> str | None:
    """Why a Fan-out can't finish as done yet, or None."""
    if run.get("engine") not in ("fan", "sweep"):
        return None
    if not run.get("parts"):
        return ("no reader was given a share of the files, so nobody can tell what was read. "
                "Fix: `fm.py assign <file>` before the readers start.")
    cov = coverage(project, run, events)
    left = [f for c in cov.values() for f in c["unopened"]]
    if left and run.get("engine") == "sweep":
        who = [f"{a} ({len(c['unopened'])})" for a, c in cov.items() if c["unopened"]]
        return (f"not every searcher opened every file: {', '.join(who)}. Fix: `fm.py coverage` lists them; send that "
                "searcher to them, or `fm.py coverage skip <path> --note 'why'`.")
    if left:
        more = f" and {len(left) - 5} more" if len(left) > 5 else ""
        return (f"nobody opened {', '.join(left[:5])}{more}, so the run can't finish as done. Fix: send a reader to "
                "them (`fm.py coverage` lists them), or `fm.py coverage skip <path> --note 'why'`.")
    last = max((a.get("station", 0) for a in run["agents"]), default=0)
    if run.get("engine") == "fan" and last > 1 and not any(e.get("kind") == "handoff" and any(
            a["id"] == e.get("agent") and a.get("station") == last for a in run["agents"]) for e in events):
        return "nobody has combined the readers' work yet. Fix: run the combiner (running.md, Fan-out)."
    return None


__all__ = ["claim_file", "claim_quote", "coverage", "coverage_missing", "find_read", "is_read", "quote_in_file",
           "skip_files"]
