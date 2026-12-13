"""Shared bits: the error type and the plugin root."""
from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent.parent


class FormationError(Exception):
    """A problem the person can fix; the CLI prints it without a traceback."""


def _pos_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0
