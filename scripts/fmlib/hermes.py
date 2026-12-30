"""Hermes Agent support: turn its plugin hook calls into the hook JSON hook.py reads.

Hermes reports exit codes and names every sub-agent's session, so nothing has to be added to commands.
A sub-agent's goal begins with the run agent it is for: `entrant-a: ...`.
"""
from __future__ import annotations

import json
import os

TOOLS = {"terminal": "Bash", "write_file": "Write", "read_file": "Read", "search_files": "Grep",
         "web_search": "WebSearch"}


def task_of(goal) -> str | None:
    """The agent a goal names: the text before its first colon, on the first line."""
    line = goal.strip().splitlines()[0] if isinstance(goal, str) and goal.strip() else ""
    name, colon, _ = line.partition(":")
    return name.strip()[:100] or None if colon else None


def _goals(args: dict) -> list:
    tasks = args.get("tasks")
    if isinstance(tasks, list):
        return [t.get("goal") for t in tasks if isinstance(t, dict)]
    return [args["goal"]] if args.get("goal") else []


def _result(result):
    try:
        return json.loads(result) if isinstance(result, str) else result
    except ValueError:
        return result


def calls(tool, args, result=None) -> list[dict]:
    """[{"tool_name", "tool_input", "tool_response", "failed"}] for one Hermes tool call. Usually one;
    a call that starts several agents or opens several pages gives one each."""
    args = args if isinstance(args, dict) else {}
    res = _result(result)
    d = res if isinstance(res, dict) else {}
    bad = d.get("success") is False or bool(d.get("error")) or d.get("not_found") is True

    def one(name, ti, resp=None, failed=False):
        return {"tool_name": name, "tool_input": ti, "tool_response": resp, "failed": failed}

    if tool == "terminal":
        code = d.get("exit_code")
        known = isinstance(code, int) and not isinstance(code, bool) and not args.get("background")
        return [one("Bash", {"command": args.get("command"), "workdir": args.get("workdir")},
                    {"stdout": str(d.get("output") or d.get("error") or ""), "exit_code": code if known else None,
                     "unknown": not known})]
    if tool == "patch" and isinstance(args.get("patch"), str) and args.get("mode") == "patch":
        return [one("apply_patch", {"command": args["patch"]}, None, bad)]
    if tool == "patch":
        return [one("Edit", {"file_path": args.get("path"), "new_string": args.get("new_string")}, None, bad)]
    if tool == "write_file":
        return [one("Write", {"file_path": args.get("path"), "content": args.get("content")}, None, bad)]
    if tool == "read_file":
        return [one("Read", {"file_path": args.get("path")}, None, bad)]
    if tool == "search_files":
        return [one("Grep", {"path": args.get("path"), "pattern": args.get("pattern")}, None, bad)]
    if tool == "web_search":
        return [one("WebSearch", {"query": args.get("query")}, None, bad)]
    if tool == "web_extract":
        urls = args.get("urls") if isinstance(args.get("urls"), list) else [args.get("urls") or args.get("url")]
        pages = [p for p in d.get("results") or [] if isinstance(p, dict)]
        ok = {p.get("url") for p in pages if not p.get("error") and (p.get("content") or p.get("raw_content"))}
        return [one("WebFetch", {"url": u}, {"result": "opened"}, u not in ok) for u in urls if isinstance(u, str)]
    if tool == "delegate_task" and args.get("action") in (None, "", "spawn"):
        return [one("Agent", {"task_name": task_of(g) or "", "prompt": g, "subagent_type": "general-purpose"})
                for g in _goals(args)]
    return [one(tool, args, None, bad)]


def active_near(cwd: str) -> bool:
    """Is there a run in this folder or one above it? Cheap: asked before every tool call."""
    here = os.path.abspath(cwd)
    while True:
        if os.path.isfile(os.path.join(here, ".formations", "active")):
            return True
        up = os.path.dirname(here)
        if up == here:
            return False
        here = up
