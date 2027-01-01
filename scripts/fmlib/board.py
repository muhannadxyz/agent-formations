"""Board (engine "board"): one shared list of clues, each tied to the last thing its agent really did.

An investigator posts through `fm.py board post`, the only fm.py command besides `board read` that the hook
lets it run. A clue or a dead end takes a recorded step of its agent (a command it ran or a file it opened) as
its proof: the one it names with `--fact`, or else its latest; an idea needs none. The answer may rest only on clues another investigator confirmed, unless the
formation has just one agent (Check-up): then the clue's own recorded proof has to do.
"""
from __future__ import annotations

import re
from pathlib import Path

from .common import FormationError
from .store import _locked, _write_atomic, find_agent, load_run, log_event, read_events, run_dir, save_run
from .tools import redact

POST_KINDS = ("clue", "idea", "dead-end")
POST_MAX = 500
STEP_MAX = 400
STEPS = ("Bash", "Read", "Grep", "Glob")
_FM = re.compile(r"fm\.py")


def _board(run: dict) -> list[dict]:
    if run.get("engine") != "board":
        raise FormationError("this run has no board. Fix: start one with `fm.py start board`.")
    return run.setdefault("board", [])


def _last_step(events: list[dict], aid: str) -> dict | None:
    """The agent's latest step since its last post, leaving out its own board commands."""
    for e in reversed(events):
        if e.get("agent") != aid:
            continue
        if e.get("kind") == "board":
            return None
        if _is_step(e, aid):
            return e
    return None


def _is_step(e: dict, aid: str) -> bool:
    d = e.get("data") or {}
    return e.get("agent") == aid and e.get("kind") == "tool" and d.get("tool_name") in STEPS \
        and not _FM.search(str(d.get("command") or ""))


def recent_steps(project: Path, run: dict, who: str, n: int = 5) -> str:
    """The agent's own last steps with their numbers, for `--fact`."""
    aid = find_agent(run, who)["id"]
    mine = [e for e in read_events(project, run["id"]) if _is_step(e, aid)][-n:]
    return "\n".join(f"#{e['i']} {_step_words(e)}" for e in mine)


def _step_words(ev: dict) -> str:
    d = ev["data"]
    if d.get("command"):
        code = d.get("exit_code")
        cmd = " ; ".join(x.strip() for x in str(d["command"]).splitlines() if x.strip())
        cmd = cmd if len(cmd) <= STEP_MAX else cmd[:STEP_MAX] + " ..."
        return redact(f"`{cmd}` -> exit {code if isinstance(code, int) else 'unknown'}")
    return redact(f"{d['tool_name']} {d.get('file_path') or 'the code'}")


def board_post(project: Path, who: str, kind: str, text: str, confirms: str | None = None,
               fact: int | None = None) -> dict:
    text = redact(" ".join(str(text or "").split()))
    if kind not in POST_KINDS:
        raise FormationError(f"'{kind}' is not something to post. Fix: use {', '.join(POST_KINDS)}.")
    if not text or len(text) > POST_MAX:
        raise FormationError(f"a post is one short text (at most {POST_MAX} characters). Fix: shorten it.")
    with _locked(project):
        run = load_run(project)
        board = _board(run)
        aid = find_agent(run, who)["id"]
        events = read_events(project, run["id"])
        ev = _last_step(events, aid) if fact is None else events[fact] if 0 <= fact < len(events) else None
        if fact is not None and (ev is None or not _is_step(ev, aid)):
            raise FormationError(f"#{fact} is not a step of yours. Fix: use a number `board read {aid}` lists under your steps.")
        if kind != "idea" and ev is None:
            raise FormationError(f"a {kind} needs proof: you have run or opened nothing since your last post. "
                                 "Fix: run the command that shows it, then post; or post it as an idea.")
        if confirms:
            other = next((p for p in board if p["id"] == confirms), None)
            if other is None or other["kind"] != "clue":
                raise FormationError(f"{confirms} is not a clue on the board. Fix: use an id from `board read`.")
            if other["agent"] == aid:
                raise FormationError(f"{confirms} is your own clue. Fix: another investigator has to confirm it.")
            if kind != "clue":
                raise FormationError("only a clue can confirm another. Fix: post it as a clue, with your own proof.")
            if aid not in other["confirmed_by"]:
                other["confirmed_by"].append(aid)
        post = {"id": f"b{len(board) + 1}", "agent": aid, "kind": kind, "text": text, "round": run.get("round", 1),
                "fact": ev["i"] if ev and kind != "idea" else None,
                "proof": _step_words(ev) if ev and kind != "idea" else None,
                "confirms": confirms, "confirmed_by": []}
        board.append(post)
        save_run(project, run)
        _write_atomic(run_dir(project, run["id"]) / "board.md", format_board(run) + "\n")
        log_event(project, "board", {k: post[k] for k in ("id", "kind", "text", "fact", "confirms")}, aid)
        return post


def format_board(run: dict) -> str:
    board = _board(run)
    if not board:
        return "The board is empty."
    out = []
    for p in board:
        more = f" (confirms {p['confirms']})" if p["confirms"] else ""
        out.append(f"{p['id']} [{p['kind']}] {p['agent']}: {p['text']}{more}")
        if p["proof"]:
            out.append(f"   proof: #{p['fact']} {p['proof']}")
        if p["confirmed_by"]:
            out.append(f"   confirmed by {', '.join(p['confirmed_by'])}")
    return "\n".join(out)


def board_answer(project: Path, clues: list[str], text: str) -> Path:
    """The main session's answer: which clues it rests on. Each must be confirmed by a second investigator,
    when the formation has one."""
    if not str(text or "").strip():
        raise FormationError("the answer is empty. Fix: write it to the text file first.")
    with _locked(project):
        run = load_run(project)
        board = {p["id"]: p for p in _board(run)}
        alone = len([a for a in run["agents"] if a["id"] != "watcher"]) == 1
        if not clues:
            raise FormationError("say which clues the answer rests on. Fix: `--clues b2,b5`.")
        for c in clues:
            p = board.get(c)
            if p is None or p["kind"] != "clue":
                raise FormationError(f"{c} is not a clue on the board. Fix: use ids from `fm.py board read`.")
            if not alone and not p["confirmed_by"] and not p["confirms"]:
                raise FormationError(f"{c} was seen by {p['agent']} only. Fix: ask another investigator to check it "
                                     f"with its own command and post with --confirms {c}, or leave it out.")
        run["answer"] = {"text": str(text).strip(), "clues": clues}
        lines = [f"# Answer (run {run['id']})", "", redact(str(text).strip()), "", "## Clues it rests on", ""]
        for c in clues:
            p = board[c]
            seen = [p["agent"], *p["confirmed_by"]]
            if not p["confirmed_by"] and p["confirms"]:
                seen.append(board[p["confirms"]]["agent"])
            lines.append(f"- {c}: {p['text']} (seen by {', '.join(seen)}; {p['proof']})")
        path = run_dir(project, run["id"]) / "answer.md"
        _write_atomic(path, "\n".join(lines) + "\n")
        save_run(project, run)
        log_event(project, "answered", {"clues": clues, "path": str(path)})
        return path


def answer_missing(run: dict) -> str | None:
    if run.get("engine") == "board" and not run.get("answer"):
        return ("the board has no answer yet. Fix: `fm.py board answer --clues b1,b2 --text-file <file>`, "
                "or finish with --result failed and say what is still unknown.")
    return None


__all__ = ["answer_missing", "board_answer", "board_post", "format_board", "recent_steps"]
