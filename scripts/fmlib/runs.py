"""Starting, round caps, hand-off notes, stopping, switching, records, deadlines."""
from __future__ import annotations

import json
import os
import re
import statistics
import time
from datetime import datetime
from pathlib import Path

from .common import FormationError
from .hosts import UNHOOKED, host, set_host, unhooked
from .formations import (FINDING_ENGINES, NO_BRANCH_ENGINES, QUOTE_ENGINES, WATCHABLE, add_watcher, is_custom, limits_of,
                         load_formation, validate)
from .planning import (_apply_efforts, _apply_models, assign_names, is_risky, parse_max_rounds, pick_efforts,
                       pick_models, round_cap)
from .store import (_git_out, _is_branch, _is_commit, _locked, _now_iso, _prepare_branch, _update_index,
                    _write_atomic, active_id, clear_active, clear_stale_active, fdir, find_agent, formations_tracked, full_id,
                    get_mode, is_git_repo, is_run_id, is_under, load_run, log_event, read_events, run_dir, save_run,
                    tool_ids, tracked_error)
from .line import app_check_missing, open_findings, piped, track_findings
from .board import answer_missing
from .council import decision_missing
from .crews import review_missing
from .finds import finds_missing
from .evidence import claim_file, claim_quote, coverage, coverage_missing, find_read, is_read, quote_in_file
from .watch import clear_missing
from .testfiles import locked_tests_changed
from .sources import claim_source, find_source, is_opened, same_page
from .tools import redact

# ---------------------------------------------------------------------------
# Starting runs
# ---------------------------------------------------------------------------

TEAMS_ENV = "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"


def agent_teams_on() -> bool:
    """Claude Code's agent teams are switched on (they are off by default)."""
    return os.environ.get(TEAMS_ENV, "").strip() == "1"


def _new_run_id(project: Path, name: str) -> str:
    base = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{name}"
    rid, k = base, 2
    while run_dir(project, rid).exists():
        rid, k = f"{base}-{k}", k + 1
    return rid


def start_run(project: Path, name: str, task: str, picked_by: str, reason: str, max_rounds, names: str | None,
              models: str | None, *, session_model: str = "", unavailable=(), risky: bool = False,
              from_run: str | None = None, keep_branch: str | None = None, effort: str | None = None,
              base_branch: str | None = None, watch: bool = False) -> str:
    """Start a run: write its files, mark it active, make its branch. Returns the run id.

    `max_rounds` (None, or a whole number) lowers the formation's own round limit.
    """
    project = Path(project)
    if formations_tracked(project):
        raise tracked_error("start a run")
    if picked_by not in ("person", "ai"):
        raise FormationError(f"picked_by '{picked_by}' is unknown. Fix: use person or ai.")
    f = load_formation(name, project)
    problems = validate(f)
    if problems:
        raise FormationError(f"formation '{name}' has problems: " + " ".join(problems)
                             + f" (run `fm.py validate {name}`)")
    if host() == "codex":
        if f["engine"] == "gather":
            raise FormationError(f"{name} doesn't work in Codex yet: Codex doesn't tell plugins which web pages its "
                                 "agents open, so nothing could be checked. Fix: run it in Claude Code, or ask "
                                 "Codex the question directly.")
        if os.name == "nt":
            raise FormationError("formations don't work in Codex on Windows yet. Fix: use Codex inside WSL, or "
                                 "Claude Code.")
    tool = host() if host() in UNHOOKED else None
    if tool and (f["engine"] == "gather" or watch or f.get("watch")):
        what = "Scout-style research" if f["engine"] == "gather" else "the Watcher"
        raise FormationError(f"{what} doesn't work in {UNHOOKED[tool]}: the plugin can't see "
                             + ("which web pages its agents open. " if f["engine"] == "gather"
                                else "a call before it runs there, so it couldn't stop one. ")
                             + "Fix: pick another formation, or use Claude Code.")
    fallback, requested = None, name
    if f.get("needs") == "agent-teams" and not agent_teams_on():
        fallback = (f"{name} needs Claude Code's agent teams, which are off "
                    f"({TEAMS_ENV} is not 1), so it runs as hub")
        name, f = "hub", load_formation("hub", project)
    if watch:
        f = add_watcher(f)
    max_rounds = parse_max_rounds(max_rounds)
    limits = limits_of(f)
    agents = assign_names(f, names, False)
    picked, notes = pick_models(f, session_model, risky, models, set(unavailable or ()))
    _apply_models(agents, picked)
    efforts = pick_efforts(f, effort)
    _apply_efforts(agents, efforts)
    with _locked(project, create=True):
        clear_stale_active(project)
        cur = active_id(project)
        if cur:
            raise FormationError(f"run {cur} is already active. Fix: use `fm.py switch {name}` "
                                 "or stop it first with `fm.py off`.")
        rid = _new_run_id(project, name)
        if base_branch is None and is_git_repo(project):
            base_branch = _git_out(project, "branch", "--show-current") or None  # where `approve` merges to
        if f["engine"] in NO_BRANCH_ENGINES and not keep_branch:  # it only reads, so it needs no branch
            branch, start_commit, warnings = None, _git_out(project, "rev-parse", "HEAD"), []
        else:
            branch, start_commit, warnings = _prepare_branch(project, rid, keep_branch)
        if fallback:
            warnings.insert(0, fallback)
        run_dir(project, rid).mkdir(mode=0o700, parents=True)
        run = {
            "id": rid, "formation": name, "requested": requested, "custom": is_custom(f), "engine": f["engine"],
            "task": task, "picked_by": picked_by, "reason": reason or "", "mode": get_mode(project),
            "state": "active", "started": _now_iso(), "started_ts": round(time.time(), 3),
            "max_rounds": max_rounds, "round_cap": round_cap(limits, max_rounds), "budget_steps": [],
            "round": 1, "limits": limits, "shrink": list(f.get("shrink", [])),
            "done_rule": f.get("done", ""), "risky": bool(risky), "session_model": session_model,
            "models": picked, "efforts": efforts, "fallback_notes": notes, "agents": agents,
            "branch": branch, "base_branch": base_branch, "start_commit": start_commit, "from_run": from_run,
            "switches": [], "warnings": warnings, "needs": f.get("needs"),
            "wiring": [{k: str(w.get(k, "")) for k in ("from", "to", "carries")}
                       for w in f.get("wiring", []) if isinstance(w, dict)],
        }
        if tool:
            run["tool"] = tool
        if f["engine"] in FINDING_ENGINES:
            run["findings"] = []
        if f.get("watch"):
            run["watch"] = True
        if f.get("queue"):
            run["queue"], run["owners"] = [], {}
            if f.get("tasks_per_worker"):
                run["tasks_per_worker"] = f["tasks_per_worker"]
        _write_atomic(fdir(project) / "active", rid + "\n")
        save_run(project, run)
        log_event(project, "start", {"formation": name, "task": task, "picked_by": picked_by,
                                     "reason": reason or "", "branch": branch, "from_run": from_run,
                                     "warnings": warnings, "model_notes": notes})
    return rid


# ---------------------------------------------------------------------------
# Round caps
# ---------------------------------------------------------------------------

def touched_paths(project: Path, rid: str | None = None) -> list[str]:
    paths = []
    for ev in read_events(project, rid):
        d = ev.get("data", {})
        p = d.get("file_path") if ev.get("kind") == "tool" and not d.get("failed") and not is_read(ev) else None
        if p and p not in paths:
            paths.append(p)
    return paths


def run_is_risky(project: Path, run: dict) -> bool:
    return bool(run.get("risky")) or is_risky(touched_paths(project, run["id"]))


def _cap_of(run: dict) -> int:
    return run.get("round_cap") or round_cap(run["limits"], run.get("max_rounds"))


def next_shrink_step(project: Path, n: int | None = None) -> str | None:
    """The shrink step due before round `n` (default: the next round), or None.

    A round past the cap (the formation's round limit, lowered by
    --max-rounds) fires the next step of the formation's shrink list, in
    order, logged as a `budget-step` event; with no steps left it is `stop`.
    Asking again for the same round gives the same step without logging it
    twice. On risky work a step that would drop the critic is `ask:solo`, so
    the person decides.
    """
    if not active_id(project):
        return None
    with _locked(project):
        run = load_run(project)
        n = run.get("round", 1) + 1 if n is None else int(n)
        cap = _cap_of(run)
        if n <= cap:
            return None
        rounds = f"{cap} round{'' if cap == 1 else 's'}"
        fired = [s for s in run.get("budget_steps", []) if isinstance(s, dict)]
        run["budget_steps"] = fired
        for step in fired:
            if step.get("round") == n:
                return step["action"]
        shrink = run.get("shrink", [])
        taken = [s for s in fired if isinstance(s.get("step"), int)]
        idx = len(taken)
        if idx < len(shrink):
            action, why = shrink[idx], f"round cap reached: {rounds}"
        else:
            action, why = "stop", f"round cap reached: {rounds}, no shrink steps left"
            idx = None
        if action == "solo" and any(a.get("kind") == "critic" for a in run["agents"]) \
                and run_is_risky(project, run):
            action = "ask:solo"
        fired.append({"step": idx, "round": n, "action": action})
        save_run(project, run)
        log_event(project, "budget-step", {"action": action, "reason": why, "round": n, "cap": cap})
        return action


# ---------------------------------------------------------------------------
# Hand-off notes
# ---------------------------------------------------------------------------

CLAIM_STATUSES = ("done", "half-done", "failed", "next")


def _check_claims(claims) -> list[dict]:
    if isinstance(claims, dict):
        claims = claims.get("claims")
    if not isinstance(claims, list):
        raise FormationError("claims must be a JSON list. Fix: write "
                             '[{"status": "done", "text": "...", "fact": 3}].')
    out = []
    for k, c in enumerate(claims, 1):
        if not isinstance(c, dict) or c.get("status") not in CLAIM_STATUSES or not isinstance(c.get("text"), str):
            raise FormationError(f"claim {k} is not valid. Fix: give it a status ({', '.join(CLAIM_STATUSES)}), "
                                 "a text and a fact (event number or null).")
        fact = c.get("fact")
        if fact is not None and (not isinstance(fact, int) or isinstance(fact, bool)):
            raise FormationError(f"claim {k} fact must be an event number or null. Fix: use e.g. \"fact\": 3.")
        expect = c.get("expect", "pass")
        if expect not in ("pass", "fail", "blocked"):
            raise FormationError(f"claim {k} expect must be \"pass\", \"fail\" or \"blocked\". "
                                 "Fix: use \"fail\" only for a command that is meant to fail, such as a new test "
                                 "run on the old code, and \"blocked\" only to say the plugin held a call back.")
        if expect == "blocked" and c["status"] != "done":
            raise FormationError(f"claim {k} says a call was blocked, so its status must be \"done\". "
                                 "Fix: use \"done\" for \"X was blocked\", and a separate claim for the work left undone.")
        closes = c.get("closes")
        if closes is not None and (not isinstance(closes, str) or not re.fullmatch(r"f[0-9]{1,4}", closes)):
            raise FormationError(f"claim {k} closes must be a finding id such as \"f1\". "
                                 "Fix: use an id from `fm.py findings`, or leave closes out.")
        item = {"status": c["status"], "text": c["text"], "fact": fact}
        if closes is not None and c["status"] == "done":
            item["closes"] = closes
        if c.get("source") is not None:
            item["source"] = claim_source(k, c["source"])
        elif c.get("file") is not None:
            item["file"] = claim_file(k, c["file"])
            if c.get("quote") is not None:
                item["quote"] = claim_quote(k, c["quote"])
        if expect in ("fail", "blocked") or (c["status"] == "failed" and c.get("expect") == "pass"):
            item["expect"] = expect
        out.append(item)
    return out


def verify_claim(claim: dict, events: list[dict], agent: str | None = None) -> str:
    """supported | unsupported | contradicted (facts win over claims).

    A fact supports a claim only if it is a `tool` event recorded for the
    claiming agent; the run's start event or another agent's event never does.
    A `failed` claim (a finding) must point to a command that failed because
    of the problem; one that passed supports it only when the claim says
    `"expect": "pass"` (its output is the proof, for a person to read).
    A piped command without `pipefail` that exited 0 proves nothing about the commands before the last
    one, so it supports no claim unless the claim says `"expect": "pass"`.
    A claim with a `source` (a web address) is supported only when the agent
    itself opened that page. That proves the page was read, not that it is right.
    A claim with a `file` is supported only when the agent itself opened that file.
    A claim with `"expect": "blocked"` says the plugin held one of the agent's own calls back;
    only that `denied` event supports it, and it proves nothing else.
    """
    fact = claim["fact"]
    ev = events[fact] if fact is not None and 0 <= fact < len(events) else None
    if claim.get("expect") == "blocked":
        return "supported" if ev and ev.get("kind") == "denied" and ev.get("agent") == agent else "unsupported"
    if ev is None or ev.get("kind") != "tool" or ev.get("agent") != agent:
        return "unsupported"
    if claim.get("source"):
        return "supported" if is_opened(ev) and same_page(ev["data"].get("url"), claim["source"]) else "unsupported"
    if claim.get("file"):
        return "supported" if is_read(ev) and ev["data"]["file_path"] == claim["file"] else "unsupported"
    code = ev.get("data", {}).get("exit_code")
    if code == 0 and piped(ev.get("data", {}).get("command")) and claim.get("expect") != "pass":
        return "unsupported"  # exit 0 from a pipe only says the last command passed
    if ev["data"].get("command") and not isinstance(code, int):
        return "unsupported"  # it was cut short, or nobody saw how it ended
    if claim["status"] == "done" and isinstance(code, int):
        failed = code != 0
        if failed != (claim.get("expect") == "fail"):
            return "contradicted"
    if claim["status"] == "failed":
        if not ev.get("data", {}).get("command"):
            return "unsupported"  # a finding's proof is a command, not a file read
        if code == 0 and claim.get("expect") != "pass":
            return "unsupported"
    return "supported"


def _files_changed(project: Path, run: dict, agent_events: list[dict]) -> list[str]:
    if is_git_repo(project):
        files = set()
        start = run.get("start_commit")
        if start and _is_commit(start):
            files.update((_git_out(project, "diff", "--name-only", "--end-of-options", start) or "").splitlines())
        else:
            files.update((_git_out(project, "ls-files") or "").splitlines())
        files.update((_git_out(project, "ls-files", "--others", "--exclude-standard") or "").splitlines())
        return sorted(f for f in files if f and "__pycache__/" not in f and not f.endswith(".pyc"))
    return sorted({e["data"]["file_path"] for e in agent_events
                   if e.get("kind") == "tool" and e.get("data", {}).get("file_path") and not is_read(e)
                   and not e["data"].get("failed")})


def _code(d: dict) -> str:
    code = d.get("exit_code")
    return str(code) if isinstance(code, int) and not isinstance(code, bool) else "unknown"


def _indent(text: str) -> list[str]:
    return ["    " + line for line in text.splitlines()]


def _keep_earlier(path: Path) -> None:
    """Keep the agent's last note as handoff-<agent>.1.md, .2.md ...: an earlier round is part of the story."""
    if path.is_file():
        n = 1
        while path.with_name(f"{path.stem}.{n}.md").exists():
            n += 1
        _write_atomic(path.with_name(f"{path.stem}.{n}.md"), path.read_text(encoding="utf-8", errors="replace"))


def tool_name(run: dict) -> str:
    return {"codex": "Codex", "hermes": "Hermes"}.get(run.get("tool"), "Claude Code")


def id_table(run: dict) -> list[str]:
    """One line per agent: what it is doing, its own ID and the ID the AI tool gave it."""
    out = []
    for a in run["agents"]:
        if unhooked(run):
            given = "the AI tool reports no ID"
        else:
            ids = tool_ids(run, a["id"])
            given = f"{tool_name(run)}: " + (ids[-1][0] + ("" if ids[-1][1] else " (a guess)") if ids else "none recorded")
        out.append(f"{a['label']}: {a['state']} | {full_id(run, a['id'])} | {given}")
    return out


def _id_lines(run: dict, aid: str) -> list[str]:
    """Who this note is about: the agent's own ID, and the ID the AI tool gave it."""
    lines = [f"- Agent ID: {full_id(run, aid)}"]
    if aid == "main":
        return lines
    tool = tool_name(run)
    if unhooked(run):
        return [*lines, "- ID from the AI tool: none, this tool does not report one"]
    ids = [cc + ("" if sure else " (a guess: several agents started together)") for cc, sure in tool_ids(run, aid)]
    return [*lines, f"- ID from {tool}: {', '.join(ids) if ids else 'none recorded'}"]


def write_handoff(project: Path, agent: str, claims: list[dict]) -> Path:
    """Write handoff-<agent>.md: FACTS from events, the agent's CLAIMS, VERIFICATION."""
    claims = _check_claims(claims)
    with _locked(project):
        run = load_run(project)
        if agent == "main":
            aid, label = "main", "main session"
        else:
            a = find_agent(run, agent)  # an unknown name is an error, never a new file
            aid, label = a["id"], a["label"]
        events = read_events(project, run["id"])
        mine = [e for e in events if e.get("agent") == aid]
        gather = run.get("engine") == "gather"
        quotes = run.get("engine") in QUOTE_ENGINES
        for c in claims:
            if c.get("source"):  # the plugin finds the opened page itself; nobody has to look up its number
                c["fact"] = find_source(events, aid, c["source"])
            elif c.get("file"):
                c["fact"] = find_read(events, aid, c["file"])
        cmds = [e for e in mine if e.get("kind") == "tool" and e.get("data", {}).get("command")]
        errors = [e for e in mine if e.get("kind") == "error" or
                  (isinstance(e.get("data", {}).get("exit_code"), int) and e["data"]["exit_code"] != 0)]
        wt = (run.get("worktrees") or {}).get(aid)
        repo = Path(wt["path"]) if wt and Path(wt["path"]).is_dir() else project
        branch = wt["branch"] if wt else run.get("branch")
        start = (wt or {}).get("base") or run.get("start_commit")
        end_commit = _git_out(repo, "rev-parse", "HEAD") if is_git_repo(repo) else None
        L = [f"# Hand-off note: {label}", "",
             f"Run {run['id']} ({run['formation']}), task: {run['task']}", "",
             "## FACTS", "", "Written from recorded events; the agent did not write this part.", "",
             *_id_lines(run, aid),
             f"- Branch: {branch or ('none (this run makes no branch)' if is_git_repo(project) else 'none (not a git repo)')}"
             + (" (its own copy)" if wt else ""),
             f"- Start commit: {start or 'none'}",
             f"- End commit: {end_commit or 'none'}"]
        # a run without a branch changes nothing itself of its own, so a git diff would only show the person's own edits
        files = [] if run.get("engine") in NO_BRANCH_ENGINES else _files_changed(repo, dict(run, start_commit=start), mine)
        L.append(f"- Files changed: {', '.join(files) if files else 'none recorded'}")
        locked = locked_tests_changed(project, run, None if aid == "main" else aid)
        L.append(f"- Locked test files changed: {', '.join(locked) if locked else 'none'}")
        if aid in (run.get("parts") or {}) and run.get("engine") in ("fan", "sweep"):
            left = coverage(project, run, events)[aid]["unopened"]
            L.append(f"- Its files nobody has opened yet: {', '.join(left[:20]) if left else 'none'}"
                     + (f" and {len(left) - 20} more" if len(left) > 20 else ""))
        L += ["", "### Commands", ""]
        if not cmds:
            L.append("No commands recorded for this agent.")
        for e in cmds:
            d = e["data"]
            L.append(f"- [#{e['i']}] `{redact(str(d['command']))}` -> exit {_code(d)}")
            tail = redact("\n".join(str(d.get("output") or "").splitlines()[-20:]))
            if tail:
                L += _indent(tail)
        pages = [e for e in mine if is_opened(e)]
        if gather or pages:
            L += ["", "### Web pages opened", ""]
            L += [f"- [#{e['i']}] {redact(str(e['data']['url']))}" for e in pages] or ["None recorded for this agent."]
        L += ["", "### Last errors", ""]
        if not errors:
            L.append("None.")
        for e in errors[-5:]:
            d = e.get("data", {})
            last = redact((str(d.get("output") or d.get("text") or "").splitlines() or [""])[-1])
            L.append(f"- [#{e['i']}] {redact(str(d.get('command') or e['kind']))} -> exit {_code(d)}: {last}")
        L += ["", "## CLAIMS", "", "Written by the agent.", ""]
        if not claims:
            L.append("No claims.")
        for c in claims:
            fact = f"fact #{c['fact']}" if c["fact"] is not None else "no fact"
            src = f" Source: {redact(c['source'])}" if c.get("source") else f" File: {c['file']}" if c.get("file") else ""
            if c.get("quote"):
                src += f" Quote: \"{redact(' '.join(c['quote'].split()))}\""
            L.append(f"- [{c['status']}] {c['text']} ({fact}){src}")
        L += ["", "## VERIFICATION", ""]
        results = []
        for c in claims:
            v = verify_claim(c, events, aid)
            if gather and aid != "main" and not c.get("source") and c["status"] in ("done", "failed"):
                v = "unsupported"  # research without a page is only an opinion
            soft = run.get("engine") == "duel" and c["status"] == "failed" and v == "supported" and c.get("expect") == "pass"
            if soft:
                v = "unsupported"  # an attack that passes with the hole open could never show that it was closed
            misquoted = bool(c.get("file") and c.get("quote")) and v == "supported" \
                and not quote_in_file(project, c["file"], c["quote"])
            if misquoted:
                v = "contradicted"
            elif quotes and aid != "main" and v == "supported" and c["status"] == "done" and not c.get("quote"):
                v = "unsupported"
            elif quotes and aid != "main" and not c.get("file") and c["status"] in ("done", "failed"):
                v = "unsupported"
            results.append(v)
            extra = ""
            fe = events[c["fact"]] if c["fact"] is not None and 0 <= c["fact"] < len(events) else {}
            fd = fe.get("data") if isinstance(fe.get("data"), dict) else {}
            if soft:
                extra = (" (this command passes while the hole is open, so it can't show when it is closed: "
                         "have the attacker run one that fails, with an `assert`)")
            elif v == "unsupported" and c.get("source"):
                extra = " (this agent has no record of opening that page, so leave the claim out)"
            elif v == "unsupported" and gather and c["status"] in ("done", "failed"):
                extra = " (no source page given, so leave the claim out)"
            elif misquoted:
                extra = f" (those words are not in {c['file']}; facts win, so leave the claim out)"
            elif v == "unsupported" and c.get("file") and c["fact"] is None:
                extra = " (this agent has no record of opening that file, so leave the claim out)"
            elif v == "unsupported" and quotes and c["status"] in ("done", "failed"):
                extra = " (no quote from a file, so treat it as an opinion)"
            elif v == "unsupported" and fe.get("agent") == aid and fd.get("exit_code") == 0 and piped(fd.get("command")):
                extra = (" (its command was piped, so exit 0 covers only the last command: run it again "
                         "without the pipe, or start it with `set -o pipefail;`)")
            elif v == "unsupported" and c.get("expect") == "blocked":
                extra = " (the plugin has no record of blocking that call; give the number of the `denied` event)"
            elif v == "supported" and c.get("expect") == "blocked":
                extra = " (the plugin blocked that call; this proves nothing else)"
            elif v == "supported" and c.get("quote"):
                extra = " (the quote is real; check that it backs the whole claim)"
            elif v == "unsupported" and c["status"] == "done":
                extra = " (shown as half-done)"
            elif v == "unsupported" and c["status"] == "failed":
                extra = (" (a finding needs a command of this agent's that fails because of the problem; "
                         "not proven, so it does not block)")
            elif v == "supported" and c["status"] == "failed" and c.get("expect") == "pass":
                extra = " (its command passed: the output is the proof, so read it before acting)"
            elif v == "contradicted":
                extra = f" (fact #{c['fact']} exited {events[c['fact']]['data']['exit_code']}; facts win)"
            L.append(f"- {c['text']}: {v}{extra}")
        if not claims:
            L.append("Nothing to verify.")
        if "findings" in run:
            changed = track_findings(run, aid, (find_agent(run, aid) if aid != "main" else {}).get("kind"),
                                     claims, results, events)
            if changed:
                L += ["", "## FINDINGS", "", "Proven findings stay open until their own command passes again.", ""]
                L += [f"- {x}" for x in changed]
                save_run(project, run)
        if locked:
            L.append("- Locked test files were changed: ask the person before accepting this work.")
        path = run_dir(project, run["id"]) / f"handoff-{aid}.md"
        if not is_under(path, fdir(project) / "runs"):
            raise FormationError(f"the hand-off note for {aid} would be written outside .formations/runs. "
                                 "Fix: agent ids must be lower case letters, digits and dashes.")
        _keep_earlier(path)
        _write_atomic(path, "\n".join(L) + "\n")
        # Runs a claim says fail on purpose (new tests run on the old code), where the facts agree.
        expected_fail = sorted({c["fact"] for c, v in zip(claims, results)
                                if c.get("expect") == "fail" and v == "supported" and c["fact"] is not None})
        log_event(project, "handoff", {"path": str(path), "claims": len(claims),
                                       "verification": results, "expected_fail": expected_fail}, aid)
        return path


# ---------------------------------------------------------------------------
# Stopping, switching, run records, deadlines
# ---------------------------------------------------------------------------

RESULTS = ("done", "failed", "stopped")


_OWN_TOOL = re.compile(r"\bfm\.py\b")


def _checks(events: list[dict]) -> dict:
    """Commands that passed and failed, without the plugin's own bookkeeping."""
    passed = failed = 0
    for e in events:
        d = e.get("data", {})
        if e.get("kind") == "tool" and d.get("tool_name") == "Bash" and isinstance(d.get("exit_code"), int) \
                and not _OWN_TOOL.search(str(d.get("command") or "")):
            if d["exit_code"] == 0:
                passed += 1
            else:
                failed += 1
    return {"passed": passed, "failed": failed}


def _durations(events: list[dict]) -> list[float]:
    out = []
    for e in events:
        d = e.get("data", {})
        dur = d.get("duration")
        if e.get("kind") == "tool" and d.get("tool_name") == "Bash" and isinstance(dur, (int, float)) \
                and not isinstance(dur, bool) and dur >= 0:
            out.append(float(dur))
    return out


def build_record(project: Path, run: dict) -> dict:
    events = read_events(project, run["id"])
    ended = time.time()
    return {
        "id": run["id"], "task": run["task"], "risky": run_is_risky(project, run),
        "requested": run.get("requested", run["formation"]), "warnings": run.get("warnings", []),
        "formation": run["formation"], "custom": run.get("custom", False), "engine": run.get("engine"),
        "picked_by": run["picked_by"], "reason": run.get("reason", ""), "mode": run.get("mode"),
        "result": run.get("state"), "from_run": run.get("from_run"), "switches": run.get("switches", []),
        "roles": [{k: a.get(k) for k in ("id", "role", "kind", "name", "label", "model", "effort", "state")}
                  for a in run["agents"]],
        "session_model": run.get("session_model", ""), "rounds": run.get("round", 1),
        "max_rounds": run.get("max_rounds"), "round_cap": _cap_of(run),
        "budget_steps": [s["action"] for s in run.get("budget_steps", []) if isinstance(s, dict)],
        "time": {"started": run.get("started"), "ended": run.get("ended") or _now_iso(),
                 "seconds": round(ended - run.get("started_ts", ended), 1)},
        "checks": _checks(events), "check_durations": _durations(events),
        "fallback_notes": run.get("fallback_notes", []), "branch": run.get("branch"),
        "start_commit": run.get("start_commit"),
        "end_commit": (_git_out(project, "rev-parse", "--verify", "--quiet", f"refs/heads/{run['branch']}")
                       if _is_branch(run.get("branch")) else None)
                      or (_git_out(project, "rev-parse", "HEAD") if is_git_repo(project) else None),
        "base_branch": run.get("base_branch"), "findings": run.get("findings"), "decision": run.get("decision"),
        "watch": bool(run.get("watch")), "verdict": run.get("verdict"), "answer": run.get("answer"),
        "skipped": run.get("skipped"),
        # paths inside the project only: a temp file for the plugin's own notes is not part of the work
        "files_touched": [p for p in touched_paths(project, run["id"]) if not (p.startswith("/") or Path(p).is_absolute())],
        "locked_tests_changed": _locked_tests_of_run(project, run),
    }


def _locked_tests_of_run(project: Path, run: dict) -> list[str]:
    """Locked test files changed on the run branch, and on any agent's own branch.

    Worktrees removed before the stop are found from the run's `worktrees`
    events; for those only the branch (kept on removal) is read.
    """
    out = set(locked_tests_changed(project, run))
    trees = {}
    for ev in read_events(project, run["id"]):
        if ev.get("kind") == "worktrees":
            for w in ev.get("data", {}).get("entrants") or []:
                if isinstance(w, dict) and isinstance(w.get("id"), str):
                    trees[w["id"]] = {"branch": w.get("branch"), "base": w.get("base")}
    trees.update(run.get("worktrees") or {})
    for aid in sorted(trees):
        out.update(locked_tests_changed(project, dict(run, worktrees=trees), aid))
    return sorted(out)


def _write_record(project: Path, run: dict) -> Path:
    path = run_dir(project, run["id"]) / "record.json"
    _write_atomic(path, json.dumps(build_record(project, run), indent=1))
    return path


def stop_run(project: Path, result: str) -> Path:
    """Stop the active run: agents stopped, record.json written, active cleared."""
    if result not in RESULTS:
        raise FormationError(f"result '{result}' is unknown. Fix: use one of {', '.join(RESULTS)}.")
    with _locked(project):
        run = load_run(project)
        still = open_findings(run)
        if result == "done" and still:
            raise FormationError(
                f"{len(still)} proven finding(s) are still open ({', '.join(f['id'] for f in still)}), so the run "
                "can't finish as done. Fix: re-run each finding's command after the fix and close it "
                "(`fm.py findings`), or finish with --result failed and hand the findings to the person.")
        if result == "done":
            events = read_events(project, run["id"])
            missing = (app_check_missing(run, events) or coverage_missing(project, run, events)
                       or finds_missing(run)
                       or decision_missing(run) or answer_missing(run) or review_missing(run, events)
                       or clear_missing(run, events))
            if missing:
                raise FormationError(missing)
        # Team teammates that worked and are now idle, waiting for a message, finished their part.
        idle_done = set(run.get("agent_map", {}).get(k) for k in run.get("finished") or []) \
            if result == "done" and run.get("engine") == "shared" else set()
        for a in run["agents"]:
            if a["state"] == "waiting" and a["id"] in idle_done:
                a["state"] = "done"
            elif a["state"] in ("waiting", "working"):
                a["state"] = "stopped"
        back = []
        for item in run.get("queue") or []:  # unfinished tasks go back to the queue
            if isinstance(item, dict) and item.get("state") == "taken":
                item["state"], item["worker"] = "open", None
                back.append(item.get("id"))
        if back:
            log_event(project, "queue-release", {"ids": back, "why": "run stopped"}, rid=run["id"])
        run["state"] = result
        run["ended"] = _now_iso()
        save_run(project, run)
        log_event(project, "stop", {"result": result}, rid=run["id"])
        path = _write_record(project, run)
        clear_active(project)
        _update_index(project)
        return path


def switch_run(project: Path, new_name: str, reason: str, picked_by: str) -> str:
    """Stop the active run and start `new_name` on the same task and branch."""
    if formations_tracked(project):
        raise tracked_error("switch runs")
    with _locked(project):
        old = load_run(project)
        set_host(old.get("tool"))
        f = load_formation(new_name, project)
        problems = validate(f)
        if problems:
            raise FormationError(f"formation '{new_name}' has problems: " + " ".join(problems))
        watch = bool(old.get("watch")) and (f["engine"] in WATCHABLE or f["engine"] not in NO_BRANCH_ENGINES)
        log_event(project, "switch", {"to": new_name, "reason": reason or "", "picked_by": picked_by})
        stop_run(project, "stopped")
        new_id = start_run(project, new_name, old["task"], picked_by, reason, old.get("max_rounds"), None, None,
                           session_model=old.get("session_model", ""), risky=run_is_risky(project, old),
                           from_run=old["id"], keep_branch=old.get("branch") if _is_branch(old.get("branch")) else None,
                           base_branch=old.get("base_branch"), watch=watch)
        if old.get("watch_allow") and watch:
            new = load_run(project)
            new["watch_allow"] = old["watch_allow"]
            save_run(project, new)
        old = load_run(project, old["id"])
        old.setdefault("switches", []).append({"to": new_name, "to_run": new_id, "reason": reason or "",
                                               "picked_by": picked_by, "at": _now_iso()})
        save_run(project, old)
        _write_record(project, old)
        return new_id


def stop_deadlines(project: Path) -> tuple[int, int]:
    """Soft and hard stop deadlines in seconds: 90/180, or 2x/4x the median check time."""
    durations: list[float] = []
    runs = fdir(project) / "runs"
    if runs.is_dir():
        for d in sorted(p for p in runs.iterdir() if p.is_dir() and is_run_id(p.name)):
            durations += _durations(read_events(project, d.name))
    if len(durations) < 5:
        return 90, 180
    med = statistics.median(durations)
    return max(90, round(2 * med)), max(180, round(4 * med))


