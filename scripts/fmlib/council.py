"""Council (engine "debate"): the options, and a decision that says why, and why not the others."""
from __future__ import annotations

from pathlib import Path

from .common import FormationError
from .store import (_locked, _now_iso, _write_atomic, find_agent, load_run, log_event, read_events, run_dir,
                    save_run)

TEXT_MAX = 1000


def _debate(run: dict) -> dict:
    if run.get("engine") != "debate":
        raise FormationError("this run is not a council. Fix: start one with `fm.py start council`.")
    return run


def _text(value, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > TEXT_MAX:
        raise FormationError(f"{what} must be text (at most {TEXT_MAX} characters). Fix: write it in plain words.")
    return " ".join(value.split())


def _advocates(run: dict) -> list[str]:
    return [a["id"] for a in run["agents"] if a.get("station") == 1]


def set_options(project: Path, items) -> dict[str, str]:
    """Give each advocate its option: [{"agent": "advocate-a", "option": "..."}]. Advocates without one stand down."""
    if not isinstance(items, list) or len(items) < 2:
        raise FormationError("a council needs at least two options. Fix: write "
                             '[{"agent": "advocate-a", "option": "..."}, {"agent": "advocate-b", "option": "..."}].')
    with _locked(project):
        run = _debate(load_run(project))
        ids, out = _advocates(run), {}
        for k, it in enumerate(items, 1):
            if not isinstance(it, dict):
                raise FormationError(f"option {k} needs an agent and an option. "
                                     'Fix: {"agent": "advocate-a", "option": "..."}.')
            aid = find_agent(run, str(it.get("agent", "")))["id"]
            if aid not in ids or aid in out:
                raise FormationError(f"option {k}: {aid} can't argue it. Fix: give each of {', '.join(ids)} "
                                     "at most one option.")
            option = _text(it.get("option"), f"option {k}")
            if option.lower() in (o.lower() for o in out.values()):
                raise FormationError(f"option {k} is there twice. Fix: give each option once.")
            out[aid] = option
        run["options"] = out
        for a in run["agents"]:
            if a["id"] in ids and a["id"] not in out:
                a["state"], a["note"] = "stopped", "not needed, fewer options"
        save_run(project, run)
        log_event(project, "options", {"options": out})
        return out


def _heard(run: dict, events: list[dict]) -> str | None:
    """Why the council can't decide yet, or None: every advocate answers the others before the decider speaks."""
    options = run.get("options") or {}
    if not options:
        return "the options are not set. Fix: `fm.py options <file>`."
    want = min(2, run.get("round_cap") or 1)
    for aid in options:
        rounds = {e.get("round") for e in events if e.get("kind") == "handoff" and e.get("agent") == aid}
        if len(rounds) < want:
            return (f"{aid} has argued in {len(rounds)} of {want} round(s). Fix: let every advocate make its case, "
                    "then answer the others (running.md, Council).")
    deciders = [a["id"] for a in run["agents"] if (a.get("station") or 0) > 1]
    if deciders and not any(e.get("kind") == "handoff" and e.get("agent") in deciders for e in events):
        return f"{deciders[0]} has not reported yet. Fix: run it and write its hand-off note first."
    return None


def decide(project: Path, d) -> Path:
    """Write the decision: `choice` (one of the options, or "none"), `why`, and why each other option lost."""
    if not isinstance(d, dict):
        raise FormationError('the decision must be a JSON object. Fix: write {"choice": "...", "why": ["..."], '
                             '"rejected": [{"option": "...", "why": "..."}], "revisit_when": "..."}.')
    with _locked(project):
        run = _debate(load_run(project))
        early = _heard(run, read_events(project, run["id"]))
        if early:
            raise FormationError(early)
        names = {o.lower(): o for o in run["options"].values()}
        choice = _text(d.get("choice"), "choice")
        if choice.lower() != "none" and choice.lower() not in names:
            raise FormationError(f"choice '{choice}' is not one of the options. "
                                 f"Fix: use one of {', '.join(names.values())}, or \"none\".")
        choice = names.get(choice.lower(), "none")
        why = d.get("why")
        why = [_text(w, "each reason in why") for w in (why if isinstance(why, list) else [why])]
        if not why:
            raise FormationError("the decision gives no reason. Fix: add at least one line to why.")
        lost = {}
        for r in d.get("rejected") if isinstance(d.get("rejected"), list) else []:
            if isinstance(r, dict) and str(r.get("option", "")).strip().lower() in names:
                lost[names[str(r["option"]).strip().lower()]] = _text(r.get("why"), f"why {r['option']} lost")
        lost.pop(choice, None)
        silent = [o for o in names.values() if o != choice and o not in lost]
        if silent:
            raise FormationError(f"the decision doesn't say why {', '.join(silent)} lost. "
                                 "Fix: add each one to rejected, with its reason.")
        unsure = [_text(u, "each line in unsure") for u in d.get("unsure") or []] if isinstance(d.get("unsure"), list) else []
        revisit = _text(d["revisit_when"], "revisit_when") if d.get("revisit_when") else ""
        run["verdict"] = {"choice": choice, "why": why, "rejected": lost, "unsure": unsure, "revisit_when": revisit}
        title = " ".join((run.get("task") or "").strip().splitlines()[:1])
        lines = [f"# Decision: {choice if choice != 'none' else 'none of the options'}", "",
                 f"Question: {title}", f"Decided: {_now_iso()[:10]}, by a council of {len(names)} (run {run['id']})", "",
                 "## Why", "", *[f"- {w}" for w in why], "", "## Why not the others", "",
                 *[f"- **{o}**: {w}" for o, w in lost.items()]]
        if unsure:
            lines += ["", "## Not sure", "", *[f"- {u}" for u in unsure]]
        if revisit:
            lines += ["", "## Look at this again when", "", revisit]
        path = run_dir(project, run["id"]) / "decision.md"
        _write_atomic(path, "\n".join(lines) + "\n")
        save_run(project, run)
        log_event(project, "decided", {"choice": choice, "path": str(path)})
        return path


def decision_missing(run: dict) -> str | None:
    if run.get("engine") == "debate" and not run.get("verdict"):
        return "the council has not decided. Fix: `fm.py decide <file>` with the decider's choice and reasons."
    return None


__all__ = ["decide", "decision_missing", "set_options"]
