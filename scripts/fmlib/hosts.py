"""Which AI coding tool this command runs in: Claude Code (None), "codex" or "hermes"."""
from __future__ import annotations

import os

HERMES_ENV = "AGENT_FORMATIONS_HOST"   # set by .hermes-plugin when Hermes loads it
CODEX_ENV = "CODEX_THREAD_ID"          # Codex sets it for every command it runs


def host() -> str | None:
    if os.environ.get(CODEX_ENV):
        return "codex"
    return "hermes" if os.environ.get(HERMES_ENV) == "hermes" else None
