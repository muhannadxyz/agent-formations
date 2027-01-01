#!/usr/bin/env python3
"""Agent Formations command-line tool (stdlib only).

Everything deterministic about formations lives here: loading and checking
formation files, planning, starting and stopping runs, names, models,
round caps, hand-off notes and run records. The `run` skill and the hooks
call it; other scripts can `import fm` with `scripts/` on sys.path. The
functions live in `scripts/fmlib/` and are all re-exported here, so
`fm.start_run`, `fm.log_event` and so on work; this file holds the CLI.

State lives only under `<project>/.formations/`:

    .formations/.gitignore          "*"
    .formations/active              id of the active run (absent = no run)
    .formations/settings.json       {"mode": "suggest"}
    .formations/sdlc/<name>.json    an AI SDLC job: its step, plan and the person's OKs
    .formations/formations/*.toml   custom formations
    .formations/runs/index.js       window.FORMATION_RUNS = [...]
    .formations/runs/<id>/run.json  current state of the run
    .formations/runs/<id>/events.jsonl   one event per line (source of truth)
    .formations/runs/<id>/events.js      window.FORMATION_EVENTS = [...]
    .formations/runs/<id>/live.js        window.FORMATION_LIVE = {...}
    .formations/runs/<id>/record.json    run record, written on stop
    .formations/runs/<id>/handoff-<agent>.md
    .formations/view.html           the live view page (`fm.py view`)
    .formations/export-<date>.json  redacted export (`fm.py export`)
    .formations/hook-errors.log     internal hook problems (hooks never fail Claude Code)
    .formations/.lock               lock file (hooks and fm.py may run at the same time)
    .formations/worktrees/<id>/<agent>/   one git worktree per agent working at the same time

Event shape: {"i": n, "t": iso-time, "ts": epoch, "kind": str,
"agent": agent id or None, "round": n, "data": {...}}. A `tool` event's data
uses the keys tool_name, file_path, text, command, exit_code, output
(last 20 lines) and, when known, duration (seconds).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    print(f"error: Agent Formations needs Python 3.11 or newer; this is {sys.version.split()[0]}. "
          "Fix: install a newer Python (for example from python.org or Homebrew) so that `python3` "
          "(or `py -3` on Windows) is 3.11 or newer, then try again.", file=sys.stderr)
    sys.exit(1)
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fmlib.common import *  # noqa: E402,F401,F403  (re-exported: `import fm` gives every name)
from fmlib.formations import *  # noqa: E402,F401,F403
from fmlib.planning import *  # noqa: E402,F401,F403
from fmlib.store import *  # noqa: E402,F401,F403
from fmlib.hosts import UNHOOKED, set_host  # noqa: E402
from fmlib.record import run_recorded  # noqa: E402
from fmlib.runs import *  # noqa: E402,F401,F403
from fmlib.tools import *  # noqa: E402,F401,F403
from fmlib.worktrees import *  # noqa: E402,F401,F403
from fmlib.parallel import *  # noqa: E402,F401,F403
from fmlib.line import *  # noqa: E402,F401,F403
from fmlib.lessons import *  # noqa: E402,F401,F403
from fmlib.sources import *  # noqa: E402,F401,F403
from fmlib.evidence import *  # noqa: E402,F401,F403
from fmlib.finds import *  # noqa: E402,F401,F403
from fmlib.council import *  # noqa: E402,F401,F403
from fmlib.board import *  # noqa: E402,F401,F403
from fmlib.crews import *  # noqa: E402,F401,F403
from fmlib.watch import *  # noqa: E402,F401,F403
from fmlib.sdlc import *  # noqa: E402,F401,F403
from fmlib.common import FormationError  # noqa: E402

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _print_notices(f: dict) -> None:
    for n in formation_notices(f):
        print(f"notice: {n}", file=sys.stderr)


def _cmd_validate(args) -> int:
    target = args.target
    p = Path(target)
    if target.endswith(".toml") or p.is_file():
        f = read_formation_file(p)
    else:
        f = load_formation(target, args.project)
    _print_notices(f)
    problems = validate(f)
    if not problems:
        print("ok")
        return 0
    for prob in problems:
        print(f"- {prob}")
    return 1


def _cmd_list(args) -> int:
    for x in list_formations(args.project):
        off = " (agent teams are off, so it runs as hub)" if x.get("needs") == "agent-teams" and not agent_teams_on() else ""
        print(f"{x['name']:<16} {x['source']:<9} {x['summary']}{off}")
    return 0


def _print_warnings(name: str, project: Path) -> None:
    for w in formation_warnings(name, project):
        print(f"warning: {w}", file=sys.stderr)


def _text_arg(args, key: str) -> str:
    """--<key> text, or the UTF-8 text of --<key>-file (one trailing newline dropped)."""
    path = getattr(args, f"{key}_file", None)
    if path is None:
        return getattr(args, key) or ""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FormationError(f"--{key}-file {path} does not exist. Fix: write the {key} to that file first, "
                             f"or pass --{key} \"...\".") from None
    except (OSError, UnicodeDecodeError) as e:
        raise FormationError(f"--{key}-file {path} cannot be read as UTF-8 text ({e}). "
                             "Fix: save the file as plain UTF-8 text.") from None
    return text[:-1] if text.endswith("\n") else text


def _unavailable(args) -> set[str]:
    return {x.strip() for x in (args.unavailable or "").split(",") if x.strip()}


def _cmd_plan(args) -> int:
    f = load_formation(args.name, args.project)
    _print_warnings(args.name, args.project)
    if f.get("needs") == "agent-teams" and not agent_teams_on():
        print(f"notice: {args.name} needs Claude Code's agent teams, which are off ({TEAMS_ENV} is not 1); "
              "it would run as hub. This is hub's plan.", file=sys.stderr)
        f = load_formation("hub", args.project)
    _print_notices(f)
    if args.watch:
        f = add_watcher(f)
    plan = make_plan(f, args.max_rounds, args.names, args.models, args.session_model, args.risky,
                     _unavailable(args), args.effort)
    if args.json:
        print(json.dumps(plan, indent=1))
    else:
        print(format_plan(plan))
    return 0


def _clear_stale(args) -> str | None:
    rid = clear_stale_active(args.project)
    if rid:
        print(stale_notice(rid), file=sys.stderr)
    return rid


def _cmd_start(args) -> int:
    task, reason = _text_arg(args, "task"), _text_arg(args, "reason")
    if formations_tracked(args.project):
        raise tracked_error("start a run")
    _clear_stale(args)
    _print_notices(load_formation(args.name, args.project))
    _print_warnings(args.name, args.project)
    rid = start_run(args.project, args.name, task, args.picked_by, reason, args.max_rounds,
                    args.names, args.models, session_model=args.session_model,
                    unavailable=_unavailable(args), risky=args.risky, effort=args.effort, watch=args.watch)
    _print_run(load_run(args.project, rid))
    return 0


def _print_run(run: dict) -> None:
    """What the main session needs after start or switch: agents, start commit, warnings."""
    print(run["id"])
    for a in run["agents"]:
        print(f"  {a['label']} - model {a['model']}" + (f", effort {a['effort']}" if a.get("effort") else ""))
    if run.get("start_commit"):
        print(f"start commit: {run['start_commit']}")
    for w in run.get("warnings", []):
        print(f"warning: {w}", file=sys.stderr)
    for n in run.get("fallback_notes", []):
        print(f"model note: {n}", file=sys.stderr)


def _cmd_run(args) -> int:
    return run_recorded(find_project_up(args.project), args.agent, args.command)


def _cmd_agent(args) -> int:
    a = set_agent(args.project, args.agent, args.state, args.note)
    print(f"{a['label']}: {a['state']}")
    return 0


def _cmd_round(args) -> int:
    """Start round n, unless it would go past the round cap: then print the shrink step due."""
    action = next_shrink_step(args.project, args.n)
    if action:
        cap = load_run(args.project).get("round_cap")
        print(f"shrink: {action} (round cap reached: {cap} round{'' if cap == 1 else 's'})")
        return 0
    set_round(args.project, args.n)
    print(f"round {args.n}")
    return 0


def _cmd_mode(args) -> int:
    if args.mode:
        set_mode(args.project, args.mode)
    print(get_mode(args.project))
    return 0


def _cmd_handoff(args) -> int:
    claims = load_json_file(args.claims, "claims")
    print(write_handoff(args.project, args.agent, claims))
    return 0


def _cmd_switch(args) -> int:
    reason = _text_arg(args, "reason")
    if formations_tracked(args.project):
        raise tracked_error("switch runs")
    if _clear_stale(args):
        raise FormationError(f"there is no run to switch from. Fix: start one with "
                             f"`fm.py start {args.name} --task \"...\"`.")
    new_id = switch_run(args.project, args.name, reason, args.picked_by)
    _print_run(load_run(args.project, new_id))
    return 0


def _cmd_stop(args) -> int:
    result = getattr(args, "result", "stopped")
    stale = _clear_stale(args)
    if stale:
        if result == "stopped":  # `off`: nothing left to stop
            return 0
        raise FormationError(f"run {stale} could not be recorded as {result}: its folder is missing. "
                             "Fix: start a new run if the work goes on.")
    if result == "stopped" and not active_id(args.project):
        print("no formation is running")
        return 0
    path = stop_run(args.project, result)
    print(path)
    _warn_locked_tests(path)
    return 0


def _warn_locked_tests(record: Path) -> None:
    try:
        changed = json.loads(Path(record).read_text(encoding="utf-8")).get("locked_tests_changed") or []
    except (OSError, ValueError, AttributeError):
        return
    if changed:
        print("warning: locked test files were changed during the run: " + ", ".join(map(str, changed))
              + ". Ask the person before accepting this work.", file=sys.stderr)


def _cmd_blame(args) -> int:
    print(format_blame(blame(args.project, args.file)))
    return 0


def _cmd_export(args) -> int:
    print(export(args.project))
    return 0


def _cmd_records(args) -> int:
    if args.action == "clear":
        n = records_clear(args.project, args.yes)
        print(f"deleted {n} run folder(s)")
        return 0
    rows = list_records(args.project)
    if not rows:
        print("no runs recorded")
    for r in rows:
        print(f"{r['id']:<36} {str(r['formation']):<14} {str(r['result']):<8} {r['task']}")
    return 0


def _cmd_ids(args) -> int:
    print("\n".join(id_table(load_run(args.project))))
    return 0


def _cmd_statusline(args) -> int:
    line = statusline(find_project_up(args.project))
    if line:
        print(line)
    return 0


def _cmd_statusline_install(args) -> int:
    msg, _ = statusline_install(args.apply)
    print(msg)
    return 0


def _cmd_view(args) -> int:
    print(view(args.project, open_page=not args.no_open, serve=not (args.no_open or args.file)))
    return 0


def _cmd_serve(args) -> int:
    from fmlib.viewserver import serve
    serve(args.project, args.port)
    return 0


def _cmd_worktrees(args) -> int:
    if args.remove:
        removed = remove_worktrees(args.project, args.run)
        print(f"removed {len(removed)} worktree(s); their branches are kept")
        return 0
    if args.n is None:
        raise FormationError("say how many worktrees to make. Fix: `fm.py worktrees <run> 3`.")
    warnings: list[str] = []
    for w in make_worktrees(args.project, args.run, args.n, warnings):
        print(f"{w['id']} {w['path']} {w['branch']}")
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    return 0


def _cmd_copy(args) -> int:
    if args.action == "update":
        for who in args.agents:
            print(f"{who}: now at {update_copy(args.project, who)}")
        return 0
    for who in args.agents:
        r = save_copy(args.project, who, args.note)
        print(f"{r['id']}: " + (f"saved {len(r['files'])} file(s) as {r['commit']}" if r["commit"] else "nothing new to save"))
        if r["left_out"]:
            print(f"warning: not saved, because {r['id']} was not given these files: {', '.join(r['left_out'][:20])}",
                  file=sys.stderr)
    return 0


def _cmd_events(args) -> int:
    run = load_run(args.project, args.run)
    who = find_agent(run, args.agent)["id"] if args.agent else None
    events = [e for e in read_events(args.project, run["id"]) if who is None or e.get("agent") == who]
    for e in events[-args.last:] if args.last else events:
        d = e.get("data") or {}
        what = d.get("command") or d.get("file_path") or d.get("url") or d.get("query") or d.get("tool_name") or ""
        code = f" -> exit {d['exit_code']}" if isinstance(d.get("exit_code"), int) else ""
        print(f"#{e.get('i')} {e.get('kind')} {e.get('agent') or 'main'} {what}{code}".rstrip())
    return 0


def _cmd_assign(args) -> int:
    parts = assign_parts(args.project, load_json_file(args.parts, "parts"))
    for aid, p in parts.items():
        print(f"{aid}: {', '.join(p['files'])} - {p['task']}")
    return 0


def _cmd_coverage(args) -> int:
    if args.action == "skip":
        if not args.path:
            raise FormationError("say which file or folder. Fix: `fm.py coverage skip <path> --note 'why'`.")
        print(f"left out: {skip_files(args.project, args.path, args.note)}")
        return 0
    run = load_run(args.project)
    if run.get("engine") not in ("fan", "sweep"):
        raise FormationError("only Fan-out tracks which files were opened. Fix: start one with `fm.py start fan-out`.")
    cov = coverage(args.project, run)
    if not cov:
        print("no reader has files yet; use `fm.py assign <file>`")
    for aid, c in cov.items():
        print(f"{aid}: opened {c['files'] - len(c['unopened'])} of {c['files']}")
        for f in c["unopened"]:
            print(f"  not opened: {f}")
    for path, why in (run.get("skipped") or {}).items():
        print(f"left out: {path} ({why})")
    return 0


def _cmd_options(args) -> int:
    for aid, option in set_options(args.project, load_json_file(args.file, "options")).items():
        print(f"{aid}: {option}")
    return 0


def _cmd_decide(args) -> int:
    print(decide(args.project, load_json_file(args.file, "decision")))
    return 0


def _cmd_finds(args) -> int:
    if args.action in ("add", "settle", "read") and not args.agent:
        raise FormationError(f"say which agent. Fix: `fm.py finds {args.action} <agent> ...`.")
    if args.action in ("add", "settle"):
        if not args.arg:
            raise FormationError(f"say which file holds the list. Fix: `fm.py finds {args.action} {args.agent} <file>`.")
        items = load_json_file(args.arg, "finds")
        if args.action == "add":
            print(f"{len(finds_add(args.project, args.agent, items))} find(s) added")
            return 0
        new, problems = finds_settle(args.project, args.agent, items)
        print("\n".join([f"{len(new)} outcome(s) taken", *[f"refused: {p}" for p in problems]]))
        return 1 if problems else 0
    if args.action == "leave":
        print(f"{finds_leave(args.project, args.note)} find(s) listed as not tested")
        return 0
    run = load_run(args.project)
    if args.action == "read":
        if args.arg and not args.arg.isdigit():
            raise FormationError("the page is a number. Fix: `fm.py finds read checker 2`.")
        print(read_page(args.project, run, args.agent, int(args.arg or 1)))
    elif args.action == "list":
        book = load_finds(args.project, run)
        print(json.dumps(book["entries"], indent=1) if args.json else format_finds(book))
    else:
        print(finds_status(run))
    return 0


def _cmd_board(args) -> int:
    if args.action == "read":
        run = load_run(args.project)
        print(format_board(run))
        steps = recent_steps(args.project, run, args.agent) if args.agent else ""
        if steps:
            print(f"\nYour last steps, for --fact:\n{steps}")
        return 0
    if args.action == "answer":
        clues = [c.strip() for c in (args.clues or "").split(",") if c.strip()]
        if not args.text_file:
            raise FormationError("say which file holds the answer. Fix: `--text-file <file>`.")
        print(board_answer(args.project, clues, _text_arg(args, "text")))
        return 0
    if not (args.agent and args.kind and args.text):
        raise FormationError("a post needs an agent, a kind and a text. "
                             "Fix: `fm.py board post investigator-1 clue 'what you saw'`.")
    p = board_post(args.project, args.agent, args.kind, args.text, args.confirms, args.fact)
    print(f"{p['id']} posted" + (f", proof: #{p['fact']} {p['proof']}" if p["proof"] else ""))
    return 0


def _cmd_watch(args) -> int:
    if args.action == "allow":
        if not args.path:
            raise FormationError("say which file or folder. Fix: `fm.py watch allow <path> --note 'why'`.")
        print(f"agents may use {watch_allow(args.project, args.path, args.note)}")
        return 0
    rep = watch_report(args.project)
    for h in rep["held"]:
        print(f"{'asked the person' if h['asked'] else 'blocked'} #{h['i']} {h['agent']}: {h['what']} ({h['why']})")
    for f in rep["files"]:
        print(f"changed an off-limits file: {f}")
    for f in rep["leaks"]:
        print(f"a new line looks like it holds a secret: {f}")
    for f in rep["allowed"]:
        print(f"allowed by the person: {f}")
    if not (rep["held"] or rep["files"] or rep["leaks"]):
        print("nothing to report")
    return 0


def _cmd_queue(args) -> int:
    if args.action == "add":
        if not args.arg:
            raise FormationError("say which file holds the tasks. Fix: `fm.py queue add tasks.json`.")
        new = queue_add(args.project, load_json_file(args.arg, "tasks"))
        print(f"added {len(new)} task(s)")
        return 0
    if args.action == "status":
        run = load_run(args.project)
        c = queue_counts(run)
        print(" ".join(f"{k} {v}" for k, v in c.items()))
        for item in run.get("queue") or []:
            who = f" ({item['worker']})" if item.get("worker") else ""
            print(f"{item['id']} {item['state']}{who}: {item['task']}")
        return 0
    if args.action == "merged":
        print(f"file owners cleared; {queue_merged(args.project)} open task(s) left")
        return 0
    if not args.arg:
        raise FormationError(f"say which worker. Fix: `fm.py queue {args.action} worker-1`.")
    if args.action == "next":
        item = queue_next(args.project, args.arg)
        if item is None and queue_share_used(args.project, args.arg):
            print("empty: you have done your share of tasks; a fresh worker takes the rest. "
                  "Stop and give your claims.")
        elif item is None:
            print("empty: no task left for you. Stop and give your claims.")
        else:
            print(f"task {item['id']}: {item['task']}")
            print(f"files: {', '.join(item['files'])}")
            print(f"when finished: queue done {args.arg} {item['id']} (add --failed --note 'why' if it failed)")
        return 0
    if args.action == "done":
        if not args.qid:
            raise FormationError(f"say which task. Fix: `fm.py queue done {args.arg} q1`.")
        item = queue_done(args.project, args.arg, args.qid, args.failed, args.note)
        print(f"{item['id']}: {item['state']}")
        run = load_run(args.project)
        who = find_agent(run, args.arg)["id"]
        if item["state"] == "done" and who in (run.get("worktrees") or {}):
            save_copy(args.project, who, f"{item['id']} {item['task']}")
        return 0
    back = queue_release(args.project, args.arg)
    print(f"back in the queue: {', '.join(back) if back else 'nothing'}")
    return 0


def _cmd_findings(args) -> int:
    if args.action == "close":
        if not args.id or args.fact is None:
            raise FormationError("say which finding and which event closes it. "
                                 "Fix: `fm.py findings close f1 --fact 42`.")
        f = close_finding(args.project, args.id, args.fact)
        print(f"{f['id']}: {f['state']}")
        return 0
    run = load_run(args.project, args.run)
    rows = run.get("findings")
    if rows is None:
        print("this run does not track findings (Factory line, Chain of command and Red vs blue do)")
        return 0
    if not rows:
        print("no proven findings")
    for f in rows:
        extra = f" by #{f['closed_by']}" if f.get("closed_by") is not None else ""
        repeat = " REPEAT: it came back after a fix; stop and hand it to the person" if f.get("repeat") else ""
        print(f"{f['id']} {f['state']}{extra} ({f['agent']}, round {f['round']}, fact #{f['fact']}): {f['text']}")
        print(f"   command: {f['command']}{repeat}")
    return 0


def _cmd_lessons(args) -> int:
    if args.action == "add":
        text = " ".join(args.text)
        line, dropped = add_lesson(args.project, text, args.source)
        print(f"lesson kept in .formations/lessons.md (git ignores it): {line}")
        for d in dropped:
            print(f"dropped the oldest: {d}")
        return 0
    lessons = read_lessons(args.project)
    if not lessons:
        print("no lessons yet")
    for k, line in enumerate(lessons, 1):
        print(f"{k}. {line}")
    return 0


def _cmd_risk(args) -> int:
    run = load_run(args.project, args.run)
    rep = risk_report(args.project, run)
    print(f"screen files changed: {'yes' if rep['screens'] else 'no'}")
    if app_check_line(run):
        print(app_check_line(run))
    if not rep["reasons"]:
        print("low risk")
    for r in rep["reasons"]:
        print(f"needs the person: {r}")
    return 0


def _cmd_approve(args) -> int:
    out = approve_run(args.project, args.run)
    print(f"merged {out['branch']} into {out['base']} ({out['commit']}). Nothing was pushed.")
    if out["open"]:
        print(f"warning: {len(out['open'])} proven finding(s) were still open: "
              + ", ".join(f["id"] for f in out["open"]), file=sys.stderr)
    return 0


def _cmd_reject(args) -> int:
    run = reject_run(args.project, args.run, _text_arg(args, "note"))
    print(f"{run['id']}: rejected; branch {run.get('branch') or 'none'} is kept")
    return 0


def _cmd_rework(args) -> int:
    if formations_tracked(args.project):
        raise tracked_error("start a run")
    if active_id(args.project):
        raise FormationError(f"run {active_id(args.project)} is active. Fix: stop it first with `fm.py off`.")
    rid = rework_run(args.project, args.run, _text_arg(args, "note"))
    _print_run(load_run(args.project, rid))
    return 0


def _need_file(args, what: str) -> str:
    if not args.file:
        raise FormationError(f"say which file holds {what}. Fix: add --file <file>.")
    return args.file


def _cmd_sdlc(args) -> int:
    act, project = args.action, args.project
    if act == "list":
        for j in list_jobs(project):
            print(f"{j['name']:<24} {j['state']:<8} {j['step']:<9} {j['idea'][:80]}")
        return 0
    if act in ("start", "resume") and not args.arg:
        raise FormationError(f"say which job. Fix: `fm.py sdlc {act} <name>`.")
    if act != "start":
        load_job(project, args.arg if act == "resume" else None)  # a clear error before anything else
    if act == "start":
        args.idea, args.idea_file = None, _need_file(args, "the idea")
        job = start_job(project, args.arg, _text_arg(args, "idea"))
    elif act == "brief":
        job = set_brief(project, load_json_file(_need_file(args, "the brief"), "brief"))
    elif act == "plan":
        job, light = set_plan(project, load_json_file(_need_file(args, "the plan"), "plan"), args.planner)
        if light:
            print(f"warning: this looks like risky work: {light}. Use the risky route, or ask the person.",
                  file=sys.stderr)
    elif act == "ok":
        job = ok_step(project, _text_arg(args, "note"), args.lighter)
    elif act == "back":
        if not args.arg:
            raise FormationError("say which step. Fix: `fm.py sdlc back plan --note-file <file>`.")
        job = back_to(project, args.arg, _text_arg(args, "note"))
    elif act == "pause":
        job = pause_job(project)
    elif act == "resume":
        job = resume_job(project, args.arg)
    elif act == "attach":
        if not args.arg:
            raise FormationError("say which run. Fix: `fm.py sdlc attach <run>`.")
        job, warnings = attach_run(project, args.arg)
        for w in warnings:
            print(f"warning: {w}", file=sys.stderr)
    elif act == "check":
        if not args.arg:
            raise FormationError("say which check. Fix: `fm.py sdlc check '<command>'`.")
        code = run_check(project, args.arg)
        print(f"{'passed' if code == 0 else 'FAILED'} (exit {code}): {args.arg}")
        return 1 if code else 0
    elif act == "pr":
        print(pull_request(project))
        return 0
    else:
        job = sync_job(project)
    print(format_job(job, running(project, job)))
    return 0


def _cmd_deadlines(args) -> int:
    soft, hard = stop_deadlines(args.project)
    print(f"soft {soft} hard {hard}")
    return 0


def _add_run_flags(p, task: bool) -> None:
    p.add_argument("name")
    if task:
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--task", help="the task, as text")
        g.add_argument("--task-file", metavar="PATH", help="read the task from this UTF-8 text file")
        p.add_argument("--picked-by", choices=("person", "ai"), default="person")
        _add_reason_flags(p)
    p.add_argument("--max-rounds", type=int, metavar="N",
                   help="at most N rounds (lowers the formation's own round limit)")
    p.add_argument("--names", help="friendly, or role=Name,role=Name")
    p.add_argument("--models", help="role=model,role=model")
    p.add_argument("--effort", help="role=level,role=level (low, medium, high, xhigh or max)")
    p.add_argument("--session-model", default=os.environ.get("FORMATIONS_SESSION_MODEL", ""),
                   help="the main session's model, so checkers can differ from it")
    p.add_argument("--tool", choices=sorted(UNHOOKED), help="the AI coding tool you run in, if its instructions say so")
    p.add_argument("--unavailable", help="models that cannot be used, comma separated")
    p.add_argument("--risky", action="store_true", help="treat the work as risky")
    p.add_argument("--watch", action="store_true",
                   help="add the watcher: agents are kept from secrets, production and destructive commands")


def _add_reason_flags(p) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--reason", default="", help="why this formation, as text")
    g.add_argument("--reason-file", metavar="PATH", help="read the reason from this UTF-8 text file")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="fm.py", description="Agent Formations tool")
    ap.add_argument("--project", type=Path, default=Path.cwd(),
                    help="project folder (default: current folder)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("validate", help="check a formation file or name")
    p.add_argument("target")
    p.set_defaults(func=_cmd_validate)

    p = sub.add_parser("list", help="list formations")
    p.set_defaults(func=_cmd_list)

    p = sub.add_parser("plan", help="show what a run would do (runs nothing)")
    _add_run_flags(p, task=False)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_plan)

    p = sub.add_parser("start", help="start a run")
    _add_run_flags(p, task=True)
    p.set_defaults(func=_cmd_start)

    p = sub.add_parser("run", help="run a command for an agent and record its result (only in tools without hooks)")
    p.add_argument("agent", help="the agent's id, or main")
    p.add_argument("command", help="the whole command, in single quotes")
    p.set_defaults(func=_cmd_run)

    p = sub.add_parser("agent", help="set an agent's state")
    p.add_argument("agent")
    p.add_argument("state", choices=AGENT_STATES)
    p.add_argument("--note")
    p.set_defaults(func=_cmd_agent)

    p = sub.add_parser("lessons", help="list the private lessons file, or add a lesson to it")
    p.add_argument("action", nargs="?", choices=["list", "add"], default="list")
    p.add_argument("text", nargs="*", help="add: the lesson, one line")
    p.add_argument("--source", help="add: where it came from, such as a run id")
    p.set_defaults(func=_cmd_lessons)

    p = sub.add_parser("round", help="start round N, or print the shrink step due if N is past the round cap")
    p.add_argument("n", type=int)
    p.set_defaults(func=_cmd_round)

    p = sub.add_parser("mode", help="show or set who picks the formation")
    p.add_argument("mode", nargs="?", choices=MODES)
    p.set_defaults(func=_cmd_mode)

    p = sub.add_parser("handoff", help="write an agent's hand-off note")
    p.add_argument("agent")
    p.add_argument("--claims", required=True, help="JSON file with the agent's claims")
    p.set_defaults(func=_cmd_handoff)

    p = sub.add_parser("switch", help="switch the active run to another formation")
    p.add_argument("name")
    _add_reason_flags(p)
    p.add_argument("--picked-by", choices=("person", "ai"), default="person")
    p.set_defaults(func=_cmd_switch)

    p = sub.add_parser("off", help="stop the active run (result: stopped)")
    p.set_defaults(func=_cmd_stop)

    p = sub.add_parser("stop", help="stop the active run with a result")
    p.add_argument("--result", choices=RESULTS, required=True)
    p.set_defaults(func=_cmd_stop)

    p = sub.add_parser("blame", help="show which agent wrote each line of a file")
    p.add_argument("file")
    p.set_defaults(func=_cmd_blame)

    p = sub.add_parser("export", help="write all records and events, with secrets redacted")
    p.set_defaults(func=_cmd_export)

    p = sub.add_parser("records", help="list run records, or clear them (needs --yes)")
    p.add_argument("action", nargs="?", choices=("list", "clear"), default="list")
    p.add_argument("--yes", action="store_true", help="really delete .formations/runs")
    p.set_defaults(func=_cmd_records)

    p = sub.add_parser("ids", help="each agent's state, its own ID and the ID the AI tool gave it")
    p.set_defaults(func=_cmd_ids)

    p = sub.add_parser("statusline", help="print the one-line status of the active run")
    p.set_defaults(func=_cmd_statusline)

    p = sub.add_parser("statusline-install", help="show (or with --apply write) the status line setting")
    p.add_argument("--apply", action="store_true", help="write ~/.claude/settings.json (keeps a .bak)")
    p.set_defaults(func=_cmd_statusline_install)

    p = sub.add_parser("worktrees", help="make (or --remove) a git worktree per agent working at the same time")
    p.add_argument("run", help="run id")
    p.add_argument("n", nargs="?", type=int, help="how many entrants get a worktree")
    p.add_argument("--remove", action="store_true", help="remove the worktrees, keeping their branches")
    p.set_defaults(func=_cmd_worktrees)

    p = sub.add_parser("copy", help="commit agents' work in their own copies (save), or bring the merged work in (update)")
    p.add_argument("action", choices=("save", "update"))
    p.add_argument("agents", nargs="+", metavar="agent")
    p.add_argument("--note", metavar="TEXT", help="save: what the work is, for the commit message")
    p.set_defaults(func=_cmd_copy)

    p = sub.add_parser("events", help="list a run's events, to find fact numbers for hand-off claims")
    p.add_argument("--agent", help="only this agent's events (id, name or label)")
    p.add_argument("--run", help="run id (default: the active run)")
    p.add_argument("--last", type=int, help="only the last N events")
    p.set_defaults(func=_cmd_events)

    p = sub.add_parser("assign", help="give hub or team agents their part and the files they own")
    p.add_argument("parts", help='JSON file: [{"agent": "helper-1", "task": "...", "files": ["src/a.py"]}]')
    p.set_defaults(func=_cmd_assign)

    p = sub.add_parser("coverage", help="Fan-out: which assigned files nobody opened, or leave one out with a reason")
    p.add_argument("action", nargs="?", choices=("list", "skip"), default="list")
    p.add_argument("path", nargs="?", help="skip: file, or folder ending in /")
    p.add_argument("--note", help="skip: why")
    p.set_defaults(func=_cmd_coverage)

    p = sub.add_parser("finds", help="Fan-out merged: what the searchers found and the outcome of each find")
    p.add_argument("action", nargs="?", choices=("status", "list", "read", "add", "settle", "leave"), default="status")
    p.add_argument("agent", nargs="?", help="the searcher (add) or the checker (read, settle)")
    p.add_argument("arg", nargs="?", help="a JSON file (add, settle) or the page (read)")
    p.add_argument("--json", action="store_true", help="list: the finds with an outcome, as JSON")
    p.add_argument("--note", help="leave: why the rest was not tested")
    p.set_defaults(func=_cmd_finds)

    p = sub.add_parser("options", help="Council: give each advocate the option it argues for")
    p.add_argument("file", help='JSON file: [{"agent": "advocate-a", "option": "..."}]')
    p.set_defaults(func=_cmd_options)

    p = sub.add_parser("decide", help="Council: record the decision, why, and why each other option lost")
    p.add_argument("file", help='JSON file: {"choice", "why", "rejected", "unsure", "revisit_when"}')
    p.set_defaults(func=_cmd_decide)

    p = sub.add_parser("board", help="Board: read it, post to it, or record the answer")
    p.add_argument("action", choices=("read", "post", "answer"))
    p.add_argument("agent", nargs="?", help="the investigator (read, post)")
    p.add_argument("kind", nargs="?", help="post: clue, idea or dead-end")
    p.add_argument("text", nargs="?", help="post: one short text")
    p.add_argument("--confirms", help="post: the clue this one confirms, such as b3")
    p.add_argument("--fact", type=int, metavar="N", help="post: the step that proves it (default: your latest)")
    p.add_argument("--clues", help="answer: the clues it rests on, comma separated")
    p.add_argument("--text-file", metavar="PATH", help="answer: read it from this UTF-8 text file")
    p.set_defaults(func=_cmd_board)

    p = sub.add_parser("watch", help="Watcher: what the guard held back, or allow a path the person approved")
    p.add_argument("action", nargs="?", choices=("report", "allow"), default="report")
    p.add_argument("path", nargs="?", help="allow: file, or folder ending in /")
    p.add_argument("--note", help="allow: why")
    p.set_defaults(func=_cmd_watch)

    p = sub.add_parser("queue", help="swarm task queue: add, next, done, release, merged, status")
    p.add_argument("action", choices=("add", "next", "done", "release", "merged", "status"))
    p.add_argument("arg", nargs="?", help="tasks file (add) or worker id (next, done, release)")
    p.add_argument("qid", nargs="?", help="task id (done)")
    p.add_argument("--failed", action="store_true", help="done: the task could not be finished")
    p.add_argument("--note", help="done: a short note")
    p.set_defaults(func=_cmd_queue)

    p = sub.add_parser("findings", help="Factory line: list proven findings, or close one with a passing re-run")
    p.add_argument("action", nargs="?", choices=("list", "close"), default="list")
    p.add_argument("id", nargs="?", help="finding id (close)")
    p.add_argument("--fact", type=int, help="close: the event number of the passing re-run")
    p.add_argument("--run", help="run id (default: the active run)")
    p.set_defaults(func=_cmd_findings)

    p = sub.add_parser("risk", help="Factory line: why the run needs the person, and whether screens changed")
    p.add_argument("--run", help="run id (default: the active run)")
    p.set_defaults(func=_cmd_risk)

    p = sub.add_parser("approve", help="the person approves a finished run: merge its branch locally, no push")
    p.add_argument("run", help="run id")
    p.set_defaults(func=_cmd_approve)

    p = sub.add_parser("reject", help="the person rejects a finished run; its branch is kept")
    p.add_argument("run", help="run id")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--note", default="", help="why, as text")
    g.add_argument("--note-file", metavar="PATH", help="read the note from this UTF-8 text file")
    p.set_defaults(func=_cmd_reject)

    p = sub.add_parser("rework", help="send a finished run back with the person's note, as a new run on its branch")
    p.add_argument("run", help="run id")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--note", help="what to change, as text")
    g.add_argument("--note-file", metavar="PATH", help="read the note from this UTF-8 text file")
    p.set_defaults(func=_cmd_rework)

    p = sub.add_parser("sdlc", help="AI SDLC: take one idea from brief to shipped, with the person's OK at each step")
    p.add_argument("action", nargs="?", default="status",
                   choices=("status", "start", "brief", "plan", "ok", "back", "pause", "resume", "list",
                            "attach", "check", "pr"))
    p.add_argument("arg", nargs="?", help="start, resume: the job's name; back: idea or plan; attach: a run id; "
                                          "check: one of the agreed check commands")
    p.add_argument("--file", metavar="PATH", help="start: the idea as text; brief, plan: a JSON file")
    p.add_argument("--planner", metavar="ID", help="plan: the ID the AI tool gave the planner")
    p.add_argument("--lighter", action="store_true",
                   help="ok: the person agreed to a lighter route for work that looks risky")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--note", default="", help="ok, back: what the person said, as text")
    g.add_argument("--note-file", metavar="PATH", help="read the note from this UTF-8 text file")
    p.set_defaults(func=_cmd_sdlc)

    p = sub.add_parser("deadlines", help="print the soft and hard stop deadlines in seconds")
    p.set_defaults(func=_cmd_deadlines)

    p = sub.add_parser("view", help="copy the live view page into .formations/ and open it")
    p.add_argument("--no-open", action="store_true", help="only print the page's file:// address")
    p.add_argument("--file", action="store_true", help="open the page from its file:// address, without the local server")
    p.set_defaults(func=_cmd_view)

    p = sub.add_parser("serve", help="(used by view) serve the view page on 127.0.0.1 until an hour without requests")
    p.add_argument("--port", type=int, required=True)
    p.set_defaults(func=_cmd_serve)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows' own encoding can't print every character used here
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    args.project = Path(args.project).resolve()
    if not args.project.is_dir():
        print(f"error: project folder {args.project} does not exist. "
              "Fix: pass an existing folder with --project, or run from inside the project.", file=sys.stderr)
        return 1
    set_host(getattr(args, "tool", None))
    try:
        return args.func(args)
    except FormationError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # never show a traceback to the person
        print(f"error: unexpected problem ({type(e).__name__}: {e}). "
              "Fix: check the files under .formations/ and try again.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
