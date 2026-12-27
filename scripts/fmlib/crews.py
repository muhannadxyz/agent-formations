"""Chain of command (engine "tree") and Red vs blue (engine "duel"): who must check the work before it is done."""
from __future__ import annotations


def _handoffs(events: list[dict], ids) -> list[int]:
    return [i for i, e in enumerate(events) if e.get("kind") == "handoff" and e.get("agent") in ids]


def _stood_down(a: dict) -> bool:
    return a.get("state") == "stopped" and bool(str(a.get("note") or "").strip())


def crew_of(run: dict, lead: str) -> list[str]:
    return [aid for aid, p in (run.get("parts") or {}).items() if p.get("lead") == lead]


def review_missing(run: dict, events: list[dict]) -> str | None:
    """Why a Chain of command or Red vs blue run can't finish as done yet, or None."""
    if run.get("engine") == "tree":
        leads = [a for a in run["agents"] if a.get("kind") == "critic" and crew_of(run, a["id"])]
        if not leads:
            return "no worker was given orders. Fix: `fm.py assign <file>` with each worker's lead (running.md)."
        for a in leads:
            crew = crew_of(run, a["id"])
            built = _handoffs(events, crew)
            if not built:
                return f"{a['id']}'s workers have not reported yet. Fix: run them and write their hand-off notes."
            if not any(i > built[-1] for i in _handoffs(events, [a["id"]])):
                return (f"{a['id']} has not reviewed its workers' final work. Fix: run its review on the merged code "
                        "and write its hand-off note.")
    if run.get("engine") == "duel":
        fixed = _handoffs(events, [a["id"] for a in run["agents"] if a.get("kind") == "builder"])
        for a in run["agents"]:
            if a.get("kind") != "critic" or _stood_down(a):
                continue
            tries = [i for i in _handoffs(events, [a["id"]]) if not fixed or i > fixed[-1]]
            if not tries:
                return (f"{a['id']} has not attacked the final code. Fix: run one more round of attacks "
                        "(running.md, Red vs blue).")
            if "supported" not in (events[tries[-1]]["data"].get("verification") or []):
                return (f"{a['id']}'s last round has no attack the plugin saw it run. Fix: have it attack again, "
                        "with one command per attack.")
    return None


__all__ = ["crew_of", "review_missing"]
