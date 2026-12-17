"""The lessons file: mistakes that came back, kept so the next run's agents don't repeat them.

It lives at .formations/lessons.md in the project, which git ignores (.formations/ has its own
`.gitignore` with `*`), so it stays on this machine and never goes into a commit. One lesson per
line, newest last; past LESSONS_MAX the oldest drop off. Text is redacted before it is written.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from .common import FormationError
from .store import _locked, _write_atomic, fdir, formations_tracked, tracked_error
from .tools import redact

LESSONS_MAX = 40
LESSON_CHARS = 300
HEADER = ("# Lessons\n\nMistakes that came back in earlier runs, newest last. Kept by Agent Formations on "
          "this machine only (git ignores .formations/). Edit or delete lines freely.\n\n")


def lessons_path(project: Path) -> Path:
    return fdir(project) / "lessons.md"


def read_lessons(project: Path) -> list[str]:
    if formations_tracked(project):
        return []
    try:
        text = lessons_path(project).read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return []
    return [line[2:].strip() for line in text.splitlines() if line.startswith("- ") and line[2:].strip()]


def add_lesson(project: Path, text: str, source: str | None = None) -> tuple[str, list[str]]:
    """Add one lesson; returns (the line written, lessons dropped to stay under LESSONS_MAX).
    The same lesson twice is kept once."""
    if formations_tracked(project):
        raise tracked_error("keep a lessons file")
    one = " ".join(str(text or "").split())
    if not one:
        raise FormationError("a lesson needs text. Fix: `fm.py lessons add \"what went wrong and what to do instead\"`.")
    one = str(redact(one))[:LESSON_CHARS]
    with _locked(project, create=True):
        lessons = read_lessons(project)
        bare = [line.rsplit(" (", 1)[0] if line.endswith(")") else line for line in lessons]
        tag = f" ({date.today().isoformat()}{', ' + source if source else ''})"
        line = one + tag
        if one in bare:
            return lessons[bare.index(one)], []
        lessons.append(line)
        dropped = lessons[:-LESSONS_MAX] if len(lessons) > LESSONS_MAX else []
        lessons = lessons[-LESSONS_MAX:]
        _write_atomic(lessons_path(project), HEADER + "".join(f"- {x}\n" for x in lessons))
        return line, dropped
