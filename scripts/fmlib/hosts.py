"""Which AI coding tool this command runs in: Claude Code (None), "codex", "hermes" or another one."""
from __future__ import annotations

import os

HOST_ENV = "AGENT_FORMATIONS_HOST"   # set by .hermes-plugin when Hermes loads it, and by `--tool`
CODEX_ENV = "CODEX_THREAD_ID"        # Codex sets it for every command it runs

# Tools whose hooks don't tell a plugin enough. There, agents run their commands through `fm.py run`,
# which records them; `fm.py start --tool <name>` says which tool it is.
UNHOOKED = {"antigravity": "Antigravity", "copilot": "GitHub Copilot CLI", "cursor": "Cursor", "devin": "Devin CLI",
            "droid": "Factory Droid", "gemini": "Gemini CLI", "grok": "Grok Build", "kimi": "Kimi Code",
            "muse": "Muse", "opencode": "OpenCode", "pi": "Pi", "qwen": "Qwen Code", "other": "this tool"}

# What some of them set for the commands they run, for when `--tool` was forgotten.
SIGNS = {"QWEN_CODE": "qwen", "GEMINI_CLI": "gemini", "COPILOT_CLI": "copilot", "KIMI_CODE_SESSION_ID": "kimi",
         "OPENCODE": "opencode", "GROK_AGENT": "grok", "FACTORY_SESSION_ID": "droid"}


def host() -> str | None:
    name = os.environ.get(HOST_ENV)
    if name in UNHOOKED:
        return name
    if os.environ.get(CODEX_ENV):
        return "codex"
    if name == "hermes":
        return name
    if os.environ.get("CLAUDECODE"):  # Claude Code, perhaps started from another tool's terminal
        return None
    return next((tool for sign, tool in SIGNS.items() if os.environ.get(sign)), None)


def set_host(name: str | None) -> None:
    """Act as in `name`, a key of UNHOOKED, for the rest of this command."""
    if name in UNHOOKED:
        os.environ[HOST_ENV] = name


def unhooked(run: dict | None) -> bool:
    """Was this run started in a tool whose hooks can't record it?"""
    return isinstance(run, dict) and run.get("tool") in UNHOOKED
