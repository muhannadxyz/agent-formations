"""Shared bits: the error type and the plugin root."""
from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent.parent


class FormationError(Exception):
    """A problem the person can fix; the CLI prints it without a traceback."""


def file_name(word: str) -> str:
    """The last part of a path in a command, written with / or (on Windows) \\."""
    return re.split(r"[\\/]", word)[-1]


def path_pattern(path: str) -> str:
    """A regular expression for a folder, however it is written: a Windows path may use \\, \\\\ or /, or
    Git Bash's /c/ form, in any letter case."""
    drive = re.match(r"([A-Za-z]):[\\/]+(?=[^\\/])", path)
    if not drive:
        return re.escape(path.rstrip("/"))
    parts = [re.escape(x) for x in re.split(r"[\\/]+", path[drive.end():]) if x]
    return rf"(?i:(?:{drive[1]}:|/{drive[1]})[\\/]+" + r"[\\/]+".join(parts) + ")"


def python_words(words: list[str]) -> int:
    """How many words at the start of a command name Python: 1 for `python3`, 2 for `py -3`, 0 if none do."""
    if not words:
        return 0
    name = re.sub(r"\.exe$", "", file_name(words[0]).lower())
    if re.fullmatch(r"python3?(\.\d+)?", name):
        return 1
    if name != "py":  # Windows' Python launcher
        return 0
    return 2 if len(words) > 1 and re.fullmatch(r"-3(\.\d+)?", words[1]) else 1


def _pos_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0
