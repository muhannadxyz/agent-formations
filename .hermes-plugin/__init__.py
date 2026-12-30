"""Agent Formations in Hermes Agent: hands Hermes' hook calls to scripts/hook.py and registers the skill.

Does nothing while no formation run is active in the folder Hermes works in.
"""
import importlib.util
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "scripts" / "hook.py"
UNCHECKED = "Agent Formations could not check this call against the run's rules, so it was held back."
CHANGES = ("Bash", "Write", "Edit", "apply_patch", "execute_code")

_spec = importlib.util.spec_from_file_location("agent_formations_hermes", ROOT / "scripts" / "fmlib" / "hermes.py")
hermes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hermes)

_children: dict[str, dict] = {}   # a sub-agent's session id -> {"task", "root", "cwd"}
_lock = threading.Lock()


def _cwd(session=None) -> str:
    """The folder this chat works in. One Hermes process serves many chats, so its own folder is only the
    last resort; a sub-agent works in the folder of the chat that started it."""
    with _lock:
        child = _children.get(session)
    if child:
        return child["cwd"]
    try:
        from agent.runtime_cwd import resolve_agent_cwd
        return str(resolve_agent_cwd())
    except Exception:
        return os.environ.get("TERMINAL_CWD") or os.getcwd()


def _send(event: str, session: str, extra: dict) -> dict:
    """Run hook.py for one event; its answer, or {} if it had nothing to say."""
    with _lock:
        child = _children.get(session)
    payload = {"host": "hermes", "hook_event_name": event, "cwd": _cwd(session),
               "session_id": child["root"] if child else session, **extra}
    if child:
        payload.update(agent_id=session, agent_type="general-purpose", task=child["task"])
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload, default=str), text=True,
                          encoding="utf-8", capture_output=True, timeout=10, env=env)
    out = done.stdout.strip()
    return json.loads(out)["hookSpecificOutput"] if out else {}


def _base(call: dict, session, call_id, k: int) -> dict:
    ti = dict(call["tool_input"] or {})
    workdir = ti.pop("workdir", None)
    base = {"tool_name": call["tool_name"], "tool_input": ti,
            "tool_use_id": f"{call_id}:{k}" if k else str(call_id or "")}
    if isinstance(workdir, str) and workdir:
        base["cwd"] = os.path.join(_cwd(session), os.path.expanduser(workdir))
    return base


def pre_tool_call(tool_name=None, args=None, session_id=None, tool_call_id=None, conversation_id=None, **_):
    session_id = session_id if session_id in _children else conversation_id or session_id
    if not hermes.active_near(_cwd(session_id)):
        return None
    sent, ask = [], None
    calls = hermes.calls(tool_name, args)
    for k, call in enumerate(calls):
        try:
            sent.append(_base(call, session_id, tool_call_id, k))
            out = _send("PreToolUse", session_id, sent[-1])
        except Exception:
            if session_id in _children and call["tool_name"] in CHANGES:
                return {"action": "block", "message": UNCHECKED}
            continue
        if out.get("permissionDecision") == "deny":
            for earlier in sent[:-1]:  # one refused agent holds back the whole call: forget the others
                if earlier["tool_name"] == "Agent":
                    _quiet("PostToolUse", session_id, earlier)
            return {"action": "block", "message": out.get("permissionDecisionReason") or UNCHECKED}
        if out.get("permissionDecision") == "ask":
            ask = {"action": "approve", "message": out.get("permissionDecisionReason") or UNCHECKED}
    return ask


def _quiet(event: str, session, extra: dict) -> None:
    try:
        _send(event, session, extra)
    except Exception:
        pass


def post_tool_call(tool_name=None, args=None, result=None, session_id=None, tool_call_id=None, status=None,
                   conversation_id=None, **_):
    session_id = session_id if session_id in _children else conversation_id or session_id
    if status in ("blocked", "cancelled") or not hermes.active_near(_cwd(session_id)):
        return
    for k, call in enumerate(hermes.calls(tool_name, args, result)):
        extra = _base(call, session_id, tool_call_id, k)
        extra["tool_response"] = call["tool_response"]
        if call["tool_name"] == "Agent":
            extra["tool_response"] = {"status": "async_launched"}
        elif call["failed"] or (status in ("error", "timeout") and call["tool_name"] != "Bash"):
            _quiet("PostToolUseFailure", session_id, {**extra, "error": str(result or "")[:4000]})
            continue
        _quiet("PostToolUse", session_id, extra)


def subagent_start(parent_session_id=None, child_session_id=None, child_goal=None, **_):
    if not child_session_id:
        return
    cwd = _cwd(parent_session_id)
    with _lock:
        parent = _children.get(parent_session_id)
        _children[child_session_id] = {"task": None if parent else hermes.task_of(child_goal),
                                       "root": parent["root"] if parent else parent_session_id, "cwd": cwd}
    if hermes.active_near(cwd):
        _quiet("SubagentStart", child_session_id, {})


def subagent_stop(child_session_id=None, **_):
    if child_session_id in _children and hermes.active_near(_cwd(child_session_id)):
        _quiet("SubagentStop", child_session_id, {})


def register(ctx):
    os.environ["AGENT_FORMATIONS_HOST"] = "hermes"  # scripts/fm.py reads it
    ctx.register_skill("run", ROOT / "skills" / "run" / "SKILL.md")
    for hook in (pre_tool_call, post_tool_call, subagent_start, subagent_stop):
        ctx.register_hook(hook.__name__, hook)
