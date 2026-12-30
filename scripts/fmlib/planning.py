"""Names, models, risk, round caps and the plan (no files written)."""
from __future__ import annotations

import re

from .common import FormationError
from .hosts import host
from .formations import (BIG_RUN, EFFORTS, ONLY_IF, formation_notices, is_custom, limits_of, parallel_of, role_copies,
                         stations_of, validate)

# ---------------------------------------------------------------------------
# Names, models, risk, round caps, plan
# ---------------------------------------------------------------------------

FRIENDLY = ["Ash", "Bo", "Cy", "Dee", "Eli", "Fen", "Gil", "Hal", "Ivy", "Jo"]
AGENT_STATES = ("waiting", "working", "done", "failed", "stopped")
MODEL_ORDER = ["fable", "opus", "sonnet", "haiku"]
DEFAULT_MODEL = {"builder": "inherit", "worker": "inherit", "critic": "opus",
                 "judge": "sonnet", "reader": "sonnet"}
CHECKER_KINDS = ("critic", "judge")
# risky-work names (a secret name like "token" marks the code as risky)
RISKY_RE = re.compile(r"auth|login|session|password|token|payment|billing|checkout|personal|pii|secret",
                      re.IGNORECASE)
USAGE_NOTE = "For actual usage, see Claude Code's /usage and /cost."


def _parse_pairs(flag: str | None, what: str) -> tuple[dict[str, str], set[str]]:
    """'a=X,b=Y,word' -> ({'a': 'X', 'b': 'Y'}, {'word'})."""
    pairs: dict[str, str] = {}
    words: set[str] = set()
    for part in (flag or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            words.add(part)
            continue
        k, v = (x.strip() for x in part.split("=", 1))
        if not k or not v:
            raise FormationError(f"--{what} entry '{part}' is incomplete. Fix: write {what} as key=value,key=value.")
        pairs[k] = v
    return pairs, words


def expand_agents(f: dict) -> list[tuple[str, dict]]:
    """(agent id, role) for every agent; copies get letters or numbers."""
    out = []
    for role in f.get("roles", []):
        n = role_copies(role)
        if n == 1:
            out.append((role["name"], role))
            continue
        letters = role.get("copy_names", "numbers") == "letters"
        for k in range(n):
            suffix = "abcdefghijklmnopqrstuvwxyz"[k] if letters else str(k + 1)
            out.append((f"{role['name']}-{suffix}", role))
    return out


def assign_names(f: dict, names_flag: str | None, friendly: bool) -> list[dict]:
    """Agents with names and labels. Role names by default; --names wins."""
    custom, words = _parse_pairs(names_flag, "names")
    friendly = friendly or "friendly" in words
    agents = expand_agents(f)
    ids = {aid for aid, _ in agents}
    for key, value in custom.items():
        if key not in ids:
            raise FormationError(f"--names: no agent called '{key}'. Fix: use one of {', '.join(sorted(ids))}.")
        if ":" in value:
            raise FormationError(f"--names: '{value}' contains ':'. Fix: pick a name without ':'.")
        if value in ids and value != key:
            raise FormationError(f"--names: '{value}' is another agent's id. Fix: pick a different name.")
    if len(set(custom.values())) < len(custom):
        raise FormationError("--names: two agents got the same name. Fix: give each agent its own name.")
    out, pack = [], iter(FRIENDLY)
    for aid, role in agents:
        if aid in custom:
            name = custom[aid]
        elif friendly:
            name = next(pack, aid)
        else:
            name = aid
        out.append({
            "id": aid, "role": role["name"], "kind": role.get("kind"), "name": name,
            "label": aid if name == aid else f"{name} ({aid})",
            "model": role.get("model", DEFAULT_MODEL.get(role.get("kind"), "inherit")),
            "effort": role.get("effort"),
            "tools": list(role.get("tools", [])), "state": "waiting",
        })
        if role.get("station"):
            out[-1]["station"] = role["station"]  # engine "line": the panel draws the agents by station
        if role.get("only_if"):
            out[-1]["only_if"] = role["only_if"]
    return out


def _alias(model: str | None) -> str:
    m = (model or "").lower()
    for a in MODEL_ORDER:
        if a in m:
            return a
    return m


def _next_model(after: str, avoid: str | None, unavailable: set[str]) -> str | None:
    start = MODEL_ORDER.index(after) + 1 if after in MODEL_ORDER else 0
    for k in range(len(MODEL_ORDER)):
        cand = MODEL_ORDER[(start + k) % len(MODEL_ORDER)]
        if cand != after and cand != avoid and cand not in unavailable:
            return cand
    return None


def pick_models(f: dict, session_model: str, risky: bool, models_flag: str | None,
                unavailable: set[str]) -> tuple[dict[str, str], list[str]]:
    """Model alias per role name, plus fallback notes for the run record.

    Checkers (critic, judge) always differ from the builder's model; the
    critic moves from opus to fable on risky work or when the builder is on
    opus. An unavailable model falls to the next one that still differs.
    """
    unavailable = {_alias(m) for m in (unavailable or set())}
    overrides, words = _parse_pairs(models_flag, "models")
    if words:
        raise FormationError(f"--models: '{sorted(words)[0]}' has no '='. Fix: write role=model, "
                             "for example critic=opus.")
    roles = f.get("roles", [])
    role_names = {r["name"] for r in roles}
    for k in overrides:
        if k not in role_names:
            raise FormationError(f"--models: no role called '{k}'. Fix: use one of {', '.join(sorted(role_names))}.")
    if host():  # the formations name Claude models; in Codex and Hermes agents run on the session's own model
        models = {r["name"]: overrides.get(r["name"]) or "inherit" for r in roles}
        same = [r["name"] for r in roles if r.get("kind") in CHECKER_KINDS and models[r["name"]] == "inherit"]
        note = [f"{', '.join(same)}: same model as this session"
                + (f". To check with another one, use --models {same[0]}=<a Codex model>"
                   if host() == "codex" else "")] if same else []
        return models, note
    builder = None
    for r in roles:
        if r.get("kind") in ("builder", "worker"):
            m = overrides.get(r["name"], r.get("model", "inherit"))
            builder = _alias(session_model) if m == "inherit" else _alias(m)
            break
    models: dict[str, str] = {}
    notes: list[str] = []
    for r in roles:
        kind, rname = r.get("kind"), r["name"]
        m = overrides.get(rname) or r.get("model") or DEFAULT_MODEL.get(kind, "inherit")
        checker = kind in CHECKER_KINDS
        if rname not in overrides:
            if kind == "critic" and m == "opus" and (risky or builder == "opus"):
                m = "fable"
            if checker and builder and _alias(m) == builder:
                m = _next_model(_alias(m), builder, unavailable) or m
        if m != "inherit" and _alias(m) in unavailable:
            new = _next_model(_alias(m), builder if checker else None, unavailable)
            if new:
                notes.append(f"{rname}: {m} unavailable, using {new}")
                m = new
            else:
                notes.append(f"{rname}: {m} unavailable and no other model left; kept {m}")
        if m != "inherit" and _alias(m) in MODEL_ORDER:
            m = _alias(m)  # the Agent tool takes a model alias, not a full model id
        models[rname] = m
    return models, notes


def is_risky(paths: list[str]) -> bool:
    return any(RISKY_RE.search(str(p)) for p in paths or [])


def parse_max_rounds(value) -> int | None:
    """'2' or 2 -> 2; None or '' -> None; anything else is an error."""
    if value is None or value == "":
        return None
    fix = "Fix: pass a whole number of rounds, for example --max-rounds 2."
    if isinstance(value, bool):
        raise FormationError(f"--max-rounds {value!r} is not a number. {fix}")
    try:
        n = int(str(value).strip())
    except ValueError:
        raise FormationError(f"--max-rounds '{value}' is not a whole number. {fix}") from None
    if n <= 0:
        raise FormationError(f"--max-rounds must be 1 or more. {fix}")
    return n


def round_cap(limits: dict, max_rounds: int | None) -> int:
    """The most rounds a run may use: the formation's limit, lowered by --max-rounds."""
    return min(limits["rounds"], max_rounds) if max_rounds else limits["rounds"]


def _apply_models(agents: list[dict], models: dict[str, str]) -> None:
    for a in agents:
        a["model"] = models.get(a["role"], a["model"])


def pick_efforts(f: dict, effort_flag: str | None) -> dict[str, str]:
    """Effort level per role name, for roles that set one (the rest use Claude Code's default)."""
    overrides, words = _parse_pairs(effort_flag, "effort")
    if words:
        raise FormationError(f"--effort: '{sorted(words)[0]}' has no '='. Fix: write role=level, "
                             "for example critic=high.")
    roles = f.get("roles", [])
    role_names = {r["name"] for r in roles}
    for k, v in overrides.items():
        if k not in role_names:
            raise FormationError(f"--effort: no role called '{k}'. Fix: use one of {', '.join(sorted(role_names))}.")
        if v not in EFFORTS:
            raise FormationError(f"--effort: '{v}' is not an effort level. Fix: use one of {', '.join(EFFORTS)}.")
    efforts = {r["name"]: r["effort"] for r in roles if r.get("effort")}
    efforts.update(overrides)
    return efforts


def _apply_efforts(agents: list[dict], efforts: dict[str, str]) -> None:
    for a in agents:
        a["effort"] = efforts.get(a["role"])


def make_plan(f: dict, max_rounds=None, names: str | None = None, models: str | None = None,
              session_model: str = "", risky: bool = False, unavailable=(), effort: str | None = None) -> dict:
    """What a run would do. Runs nothing and writes nothing."""
    problems = validate(f)
    if problems:
        raise FormationError(f"formation '{f.get('name')}' has problems: " + " ".join(problems))
    max_rounds = parse_max_rounds(max_rounds)
    agents = assign_names(f, names, False)
    picked, notes = pick_models(f, session_model, risky, models, set(unavailable or ()))
    _apply_models(agents, picked)
    _apply_efforts(agents, pick_efforts(f, effort))
    limits = limits_of(f)
    cap = round_cap(limits, max_rounds)
    shrink = list(f.get("shrink", []))
    stop = f"when the done rule is met, or after {cap} round(s) at most"
    if shrink:
        stop += f"; a round past the cap shrinks it instead: {' -> '.join(shrink)}"
    return {
        "formation": f["name"], "custom": is_custom(f), "engine": f["engine"],
        "summary": f.get("summary", ""), "avoid_when": f.get("avoid_when", ""),
        "agents": [{k: a[k] for k in ("id", "role", "kind", "name", "label", "model", "effort", "tools")} for a in agents],
        "cost_x_solo": list(f.get("cost_x_solo", [])), "limits": limits, "max_rounds": max_rounds,
        "parallel": parallel_of(limits), "big": limits["agents"] > BIG_RUN,
        "tasks_per_worker": f.get("tasks_per_worker"), "watch": bool(f.get("watch")),
        "stations": [[r["name"] + (f" x{role_copies(r)}" if role_copies(r) > 1 else "") + (f" ({ONLY_IF[r['only_if']]})" if r.get("only_if") else "")
                      for r in st] for st in stations_of(f)],
        "round_cap": cap, "shrink": shrink, "done": f.get("done", ""), "stop": stop, "model_notes": notes,
        "notices": formation_notices(f), "usage_note": USAGE_NOTE,
    }


def _plan_groups(agents: list[dict]) -> list[list[dict]]:
    """Runs of agents in a row with the same role, model, effort and tools."""
    groups: list[list[dict]] = []
    for a in agents:
        key = (a["role"], a["model"], a.get("effort"), tuple(a["tools"]))
        if groups and (groups[-1][0]["role"], groups[-1][0]["model"], groups[-1][0].get("effort"),
                       tuple(groups[-1][0]["tools"])) == key:
            groups[-1].append(a)
        else:
            groups.append([a])
    return groups


def format_plan(plan: dict) -> str:
    lines = [f"Formation: {plan['formation']}{' (custom)' if plan['custom'] else ''} - {plan['summary']}",
             "Agents:"]
    for group in _plan_groups(plan["agents"]):
        # many copies of one role: one line, not one each
        rows = [(group[0], f"{group[0]['label']} to {group[-1]['label']} ({len(group)})")] if len(group) > 3 \
            else [(a, a["label"]) for a in group]
        for a, label in rows:
            effort = f"effort {a['effort']:<7}" if a.get("effort") else ""
            lines.append(f"  {label:<22} model {a['model']:<8} {effort}tools {', '.join(a['tools'])}")
    if plan.get("stations"):
        lines.append("Stations: " + " -> ".join(f"{k} {', '.join(st)}"
                                                for k, st in enumerate(plan["stations"], 1)))
    if plan.get("watch"):
        lines.append("Guard: agents are kept from secrets, production and destructive commands; you are asked first "
                     "when the main session reaches for one")
    lim = plan["limits"]
    rounds = f"Rounds: at most {plan['round_cap']}"
    if plan["max_rounds"]:
        rounds += f" (--max-rounds {plan['max_rounds']}; formation limit {lim['rounds']})"
    lines.append(rounds)
    at_once = f", at most {plan['parallel']} at once" if plan["parallel"] < lim["agents"] else ""
    lines.append(f"Agents limit: {lim['agents']} in total{at_once}")
    if plan.get("tasks_per_worker"):
        lines.append(f"Each worker takes at most {plan['tasks_per_worker']} tasks, then a fresh worker takes over")
    lo, hi = (plan["cost_x_solo"] + [None, None])[:2]
    if lo is not None:
        lines.append(f"Relative cost: about {lo}x to {hi}x a Solo run (a rough guide)")
    lines.append(f"Done when: {plan['done']}")
    lines.append(f"Stops: {plan['stop']}")
    for n in plan["model_notes"]:
        lines.append(f"Model note: {n}")
    if plan.get("big"):
        lines.append(f"Large run: up to {lim['agents']} agents in total. Usage grows with every agent; "
                     "ask the person before starting, even in decide mode.")
    lines.append(plan["usage_note"])
    lines.append("Nothing has been run.")
    return "\n".join(lines)
