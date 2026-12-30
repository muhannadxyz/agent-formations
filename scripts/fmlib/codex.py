"""Codex support (OpenAI's coding agent): turn its hook calls into the shape hook.py already reads.

Codex sends almost the same hook JSON as Claude Code. What differs, and is handled here:

- A shell call's result is its output text only, with no exit code. While a run is active, PreToolUse
  rewrites the command so its last output line carries the exit code and a one-time mark, and PostToolUse
  takes that line off again. No mark (the command was cut short) means the exit code is unknown.
- Files are changed with `apply_patch`, which can name several files in one call.
- There is no Read tool: files are opened with commands such as `sed -n '1,80p' app.py`.
- Every sub-agent has the type `default`. Its `task_name` says which run agent it is.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shlex

HOST_ENV = "CODEX_THREAD_ID"      # Codex sets it for every command it runs
PATCH_FILE = re.compile(r"^\s*\*\*\* (?:(Add|Update|Delete) File|Move to):[ \t]*(.+?)[ \t]*$", re.MULTILINE)
ROUND_TAG = re.compile(r"-r\d+$")
FIRST_LINE_MAX = 1_000_000
MARKS_KEEP = 50


def in_codex() -> bool:
    """This command was started by Codex."""
    return bool(os.environ.get(HOST_ENV))


def is_codex(payload: dict) -> bool:
    """Codex names the turn in every hook call; Claude Code never does."""
    return isinstance(payload.get("turn_id"), str)


# --- who is calling ------------------------------------------------------------------------------------

def _norm(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def agent_for(run: dict, name) -> str | None:
    """The run agent a Codex task name means: `entrant_a` is entrant-a, `builder_r2` is builder again."""
    if not isinstance(name, str) or not name.strip():
        return None
    want = _norm(name)
    for w in (want, ROUND_TAG.sub("", want)):
        hits = [a["id"] for a in run.get("agents") or []
                if w in {_norm(x) for x in (a.get("id"), a.get("name")) if isinstance(x, str) and x}]
        if len(hits) == 1:
            return hits[0]
    return None


def task_name(payload: dict) -> str | None:
    """The task name in the first line of the sub-agent's own session file, if the main session started it.
    The file's format is not documented: anything unexpected gives None."""
    path = payload.get("transcript_path")
    if not isinstance(path, str) or not path:
        return None
    try:
        with open(path, "rb") as fh:
            meta = json.loads(fh.readline(FIRST_LINE_MAX))["payload"]
        if meta["id"] != payload.get("agent_id"):
            return None
        parts = meta["agent_path"].split("/")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return parts[2] if len(parts) == 3 and parts[:2] == ["", "root"] else None


# --- the exit code -------------------------------------------------------------------------------------

def wrap(command: str, mark: str) -> str:
    """`command`, followed by a line with its exit code. It runs in its own subshell, so `exit` inside it
    still reaches the last line."""
    return (f"(\n{command}\n); formations_exit=$?; "
            f"printf '\\n[formations {mark} exit %s]\\n' \"$formations_exit\"; exit \"$formations_exit\"")


def unwrap(command, mark: str):
    head, tail = wrap("\0", mark).split("\0")
    if isinstance(command, str) and command.startswith(head) and command.endswith(tail):
        return command[len(head):-len(tail)]
    return command


def read_exit(output, mark: str) -> tuple[str, int | None]:
    """(the command's own output, its exit code or None if the marked line is not there)."""
    text = output if isinstance(output, str) else ""
    m = re.search(r"\n?\[formations " + re.escape(mark) + r" exit (\d+)\]\s*$", text)
    return (text[:m.start()], int(m.group(1))) if m else (text, None)


def add_mark(run: dict, tid: str) -> str:
    marks = run.setdefault("codex_marks", {})
    marks[tid] = secrets.token_hex(8)
    for k in list(marks)[:-MARKS_KEEP]:
        marks.pop(k, None)
    return marks[tid]


# --- files a command opens -----------------------------------------------------------------------------

_LINES = re.compile(r"^(\d+|\$)(,(\d+|\$))?p$")
_GIT_READ = ("diff", "log", "show", "status", "ls-files", "blame", "grep")
_SHOW = ("cat", "nl", "head", "tail", "sed")  # after a pipe, these still show the file
_SPLIT = {"|", "&&", "||", ";", "\n"}


def opened_files(command) -> list[str] | None:
    """The files a command that only reads prints, or None if it does (or might do) anything else.

    Only plain commands are understood: no redirects, substitutions, variables or background jobs.
    A search (`rg`) lists no file: seeing matching lines is not opening the file.
    """
    if not isinstance(command, str) or re.search(r"[<>`]|\$[({A-Za-z_]|\\\n", command):
        return None
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";|&()\n")
        lex.whitespace = " \t\r"
        lex.whitespace_split = True
        lex.commenters = ""
        words = list(lex)
    except ValueError:
        return None
    steps: list[tuple[str, list[str]]] = [("", [])]  # (what joins it to the step before, its words)
    for w in words:
        if w in _SPLIT or w.strip("\n") == "":
            steps.append((w, []))
        elif set(w) <= set(";|&()\n"):
            return None
        else:
            steps[-1][1].append(w)
    files: list[str] = []
    steps = [s for s in steps if s[1]]
    folder, last = "", 0
    for join, step in steps:
        got = _reads(step)
        if got is None:
            return None
        if join == "|":
            if step[0] not in _SHOW:
                del files[len(files) - last:]  # counted or searched, never shown
                last = 0
            continue
        if step[0] == "cd":
            if len(step) != 2 or step[1].startswith("-"):
                return None
            folder = os.path.join(folder, step[1])
        files += [os.path.join(folder, f) for f in got]
        last = len(got)
    return files if steps else None


def _reads(words: list[str]) -> list[str] | None:
    cmd, rest = words[0], words[1:]
    flags = [w for w in rest if w.startswith("-") and w != "-"]
    names = [w for w in rest if w not in flags and w != "-"]
    if cmd in ("cat", "nl"):
        return names
    if cmd in ("head", "tail"):
        if any(f.startswith(("-f", "-F", "--f", "--retry")) for f in flags):
            return None
        takes = ("-n", "-c", "--lines", "--bytes")
        return [w for i, w in enumerate(rest) if w in names and not (i and rest[i - 1] in takes)]
    if cmd == "sed":
        if flags != ["-n"] or not names or not all(_LINES.match(p) for p in names[0].split(";")):
            return None
        return names[1:]
    if cmd in ("pwd", "ls", "wc", "echo", "true", "cd", "grep", "cut", "stat"):
        return []
    if cmd == "rg":
        return None if any(f.startswith(("--pre", "--hostname-bin")) for f in flags) else []
    if cmd == "find":
        bad = ("-exec", "-ok", "-delete", "-fprint", "-fls")
        return None if any(f.startswith(bad) for f in flags) else []
    if cmd == "git":
        if not rest or rest[0] not in _GIT_READ:
            return None
        bad = ("--output", "--ext-diff", "--textconv", "-O", "--open-files-in-pager")
        return None if any(f.startswith(bad) for f in flags) else []
    return None


# --- the call itself -----------------------------------------------------------------------------------

def patch_files(patch) -> list[str]:
    """Every file an apply_patch call names, new names of moved files included."""
    return [m.group(2) for m in PATCH_FILE.finditer(patch)] if isinstance(patch, str) else []


def patch_parts(patch: str) -> list[dict]:
    """One {"tool", "path", "text"} per file: the lines the patch adds there."""
    parts: list[dict] = []
    for line in patch.splitlines():
        m = PATCH_FILE.match(line)
        if m and m.group(1):
            parts.append({"tool": "Write" if m.group(1) == "Add" else "Edit", "path": m.group(2), "lines": []})
        elif m and parts:
            parts[-1]["path"] = m.group(2)
        elif line.startswith("+") and parts:
            parts[-1]["lines"].append(line[1:])
    return [{"tool": p["tool"], "path": p["path"], "text": "\n".join(p["lines"])} for p in parts]


def _is_spawn(tool) -> bool:
    return isinstance(tool, str) and tool.endswith("spawn_agent") and not tool.startswith("mcp__")


def translate(payload: dict) -> dict:
    """The same call in Claude Code's words. The original is left as it is."""
    p = dict(payload, codex=True)
    ti = dict(p["tool_input"]) if isinstance(p.get("tool_input"), dict) else {}
    tool = p.get("tool_name")
    if p.get("agent_type") == "default":
        p["agent_type"] = "general-purpose"
    if tool == "Bash":
        p["reads"] = opened_files(ti.get("command"))
    elif tool == "apply_patch":
        ti["paths"] = patch_files(ti.get("command"))
        if ti["paths"]:
            ti["file_path"] = ti["paths"][0]
    elif _is_spawn(tool):
        p["tool_name"] = "Agent"
        name = ti.get("task_name")
        ti = {"task_name": name, "prompt": ti.get("message"), "subagent_type": "general-purpose"}
        resp = p.get("tool_response")
        try:
            resp = json.loads(resp) if isinstance(resp, str) else resp
        except ValueError:
            resp = None
        # the call only starts the agent; older Codex versions also name it here
        p["tool_response"] = {"status": "async_launched",
                              "agentId": resp.get("agent_id") if isinstance(resp, dict) else None}
    p["tool_input"] = ti
    return p


