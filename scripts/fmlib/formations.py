"""Formation files: loading, listing and validation."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

from .common import PLUGIN_ROOT, FormationError, _pos_int

BUILTIN_DIR = PLUGIN_ROOT / "formations"

# ---------------------------------------------------------------------------
# Formation files
# ---------------------------------------------------------------------------

ENGINES = ("one", "split", "steps", "loop", "copies-judge", "shared", "line", "gather", "fan", "debate", "tree", "board",
           "duel", "sweep")
KINDS = ("builder", "critic", "judge", "reader", "worker")
WEB_TOOLS = {"WebFetch", "WebSearch"}
WRITE_TOOLS = {"Edit", "Write", "Bash"}
KIND_TOOLS = {
    "builder": {"Read", "Grep", "Glob", "Edit", "Write", "Bash"},
    "worker": {"Read", "Grep", "Glob", "Edit", "Write", "Bash"},
    "critic": {"Read", "Grep", "Glob", "Bash"},
    "judge": {"Read", "Grep", "Glob", "Bash"},
    "reader": {"Read", "Grep", "Glob", "WebFetch", "WebSearch"},
}
KNOWN_TOOLS = set().union(*KIND_TOOLS.values())
SHRINK_ACTIONS = ("fewer-rounds", "drop-entry", "fewer-workers", "solo")
COPY_NAMES = ("numbers", "letters")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*\Z")
CUSTOM_KEY = "_custom"  # set by load_formation; not part of the file format
LIMIT_KEYS = ("agents", "rounds")
OPTIONAL_LIMIT_KEYS = ("parallel",)  # agents working at the same time; defaults to parallel_of()
# agents = in total over a run; parallel = at the same time. Claude Code runs at least 20
# sub-agents at once by default, so 16 leaves room for the person's own work.
LIMIT_MAX = {"agents": 50, "rounds": 10, "parallel": 16}
DEFAULT_PARALLEL = 8   # the old single cap, so formations without `parallel` run as before
BIG_RUN = 8            # a plan with more agents than this asks the person before starting
TASKS_PER_WORKER_MAX = 50
NEEDS = ("agent-teams",)
# in these engines roles run station by station; roles at the same station run at once
STATION_ENGINES = ("line", "gather", "fan", "debate", "tree", "board", "duel", "sweep")
NO_BRANCH_ENGINES = ("gather", "fan", "debate", "board", "sweep")  # they change no files, so a run makes no branch
WATCHABLE = ("board", "sweep")               # of those, the ones whose agents run commands, so a guard makes sense
QUOTE_ENGINES = ("fan", "debate")            # readers of the project: a claim needs a quote from a file they opened
FINDING_ENGINES = ("line", "tree", "duel")   # proven findings stay open until their command passes
# the kinds an engine is made of: (kinds it needs, kinds it may have)
ENGINE_KINDS = {"fan": (("reader",), ("reader",)), "debate": (("reader",), ("reader",)),
                "board": (("critic",), ("critic",)), "sweep": (("critic",), ("critic",)), "tree": (("critic", "worker"), ("critic", "worker")),
                "duel": (("critic", "builder"), ("critic", "builder"))}
WATCHER = "watcher"                          # the guard's role name; it has no station and stands beside the others
STATION_MAX = 10
ONLY_IF = {"screen-files": "if screen files changed", "runnable-app": "if the app can be started"}  # a role that runs only when that is true
ALWAYS_ASK = ("migrations", "ci", "deploy", "new-dependency")     # changes the approver always hands over
OLD_LIMIT_KEYS = ("tokens",)  # older files may still have it; ignored with a notice


def custom_dir(project: Path) -> Path:
    return Path(project) / ".formations" / "formations"


def _custom_allowed(project: Path) -> bool:
    """Custom formations are read only when git tracks nothing under .formations/."""
    from .store import formations_tracked  # store imports this module
    return not formations_tracked(project)


def replaces_builtin(name: str, project: Path) -> bool:
    """A custom formation file in the project has the same name as a built-in one (and is used instead)."""
    return (isinstance(name, str) and NAME_RE.match(name) is not None and _custom_allowed(project)
            and (custom_dir(project) / f"{name}.toml").is_file() and (BUILTIN_DIR / f"{name}.toml").is_file())


def formation_warnings(name: str, project: Path) -> list[str]:
    if replaces_builtin(name, project):
        return [f"the project file .formations/formations/{name}.toml replaces the built-in {name} formation"]
    return []


def read_formation_file(path: Path) -> dict:
    """Parse one formation TOML file; FormationError on unreadable/bad TOML."""
    path = Path(path)
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        raise FormationError(f"formation file not found: {path}. Fix: check the path, or use a name from `fm.py list`.") from None
    except tomllib.TOMLDecodeError as e:
        raise FormationError(
            f"{path} is not valid TOML ({e}). Fix: correct the syntax on that line."
        ) from None
    except OSError as e:
        raise FormationError(f"cannot read {path}: {e.strerror}. Fix: check the file exists and is readable.") from None


def load_formation(name: str, project: Path) -> dict:
    """Load a formation by name; a custom file overrides the built-in one."""
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise FormationError(
            f"'{name}' is not a formation name. Fix: use lower case letters, digits and dashes."
        )
    custom = custom_dir(project) / f"{name}.toml"
    if _custom_allowed(project) and custom.is_file():
        f = read_formation_file(custom)
        f[CUSTOM_KEY] = True
        return f
    builtin = BUILTIN_DIR / f"{name}.toml"
    if builtin.is_file():
        f = read_formation_file(builtin)
        f[CUSTOM_KEY] = False
        return f
    known = ", ".join(x["name"] for x in list_formations(project)) or "none"
    raise FormationError(f"no formation named '{name}'. Fix: use one of {known}, or make one with `new`.")


def is_custom(f: dict) -> bool:
    return bool(f.get(CUSTOM_KEY))


def list_formations(project: Path) -> list[dict]:
    """All formations by name (custom ones replace built-ins of the same name)."""
    found: dict[str, dict] = {}
    dirs = [("built-in", BUILTIN_DIR)] + ([("custom", custom_dir(project))] if _custom_allowed(project) else [])
    for source, d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.toml")):
            try:
                f = read_formation_file(p)
                summary, needs = str(f.get("summary", "")), f.get("needs")
            except FormationError:
                summary, needs = "(file has errors; run validate)", None
            found[p.stem] = {"name": p.stem, "source": source, "summary": summary, "path": str(p),
                             "needs": needs}
    return [found[k] for k in sorted(found)]


def role_copies(role: dict) -> int:
    c = role.get("copies", 1)
    return c if _pos_int(c) else 1


def validate(f: dict) -> list[str]:
    """Check a formation. Empty list = ok; each item is 'problem. Fix: suggestion'."""
    problems: list[str] = []
    if not isinstance(f, dict):
        return ["formation is not a table. Fix: write it as TOML key = value pairs."]
    name = f.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        problems.append(
            f"name {name!r} is not allowed. Fix: use lower case letters, digits and single dashes, "
            "for example name = \"my-formation\" (no ':')."
        )
    if f.get("engine") not in ENGINES:
        problems.append(
            f"engine {f.get('engine')!r} is unknown. Fix: set engine to one of {', '.join(ENGINES)}."
        )
    limits = f.get("limits")
    if not isinstance(limits, dict):
        problems.append(
            "the [limits] table is missing. Fix: add a [limits] table with agents and rounds, "
            "for example agents = 2, rounds = 3."
        )
        limits = {}
    else:
        for key in LIMIT_KEYS:
            if not _pos_int(limits.get(key)):
                problems.append(
                    f"limits.{key} must be a positive whole number. Fix: add a [limits] table entry "
                    f"{key} = <number> greater than 0."
                )
            elif limits[key] > LIMIT_MAX[key]:
                problems.append(
                    f"limits.{key} is {limits[key]}, more than the most allowed ({LIMIT_MAX[key]}). "
                    f"Fix: set {key} = {LIMIT_MAX[key]} or lower."
                )
        if "parallel" in limits:
            par = limits["parallel"]
            if not _pos_int(par):
                problems.append("limits.parallel must be a positive whole number. "
                                "Fix: set parallel = <number> greater than 0, or leave it out.")
            elif par > LIMIT_MAX["parallel"]:
                problems.append(f"limits.parallel is {par}, more than the most allowed ({LIMIT_MAX['parallel']}). "
                                f"Fix: set parallel = {LIMIT_MAX['parallel']} or lower.")
            elif _pos_int(limits.get("agents")) and par > limits["agents"]:
                problems.append(f"limits.parallel is {par} but limits.agents is {limits['agents']}, "
                                "and no more agents can work at once than the run has. "
                                f"Fix: set parallel = {limits['agents']} or lower.")
    roles = f.get("roles")
    if not isinstance(roles, list) or not roles:
        problems.append("there are no roles. Fix: add at least one [[roles]] table with name, kind and tools.")
        roles = []
    names: set[str] = set()
    for i, role in enumerate(roles, 1):
        problems += _validate_role(i, role, names)
    total = sum(role_copies(r) for r in roles if isinstance(r, dict))
    if _pos_int(limits.get("agents")) and total > limits["agents"]:
        fix = (f"raise limits.agents to {total} or use fewer roles or copies" if total <= LIMIT_MAX["agents"]
               else f"use fewer roles or copies (at most {LIMIT_MAX['agents']} agents)")
        problems.append(f"the roles add up to {total} agents but limits.agents is {limits['agents']}. Fix: {fix}.")
    shrink = f.get("shrink", [])
    if not isinstance(shrink, list):
        problems.append(f"shrink must be a list of shrink steps, not {shrink!r}. "
                        f"Fix: write shrink = [\"solo\"] using {', '.join(SHRINK_ACTIONS)}, or shrink = [].")
    else:
        bad = [s for s in shrink if s not in SHRINK_ACTIONS]
        if bad:
            problems.append(f"shrink has unknown steps {', '.join(repr(s) for s in bad)}. "
                            f"Fix: use only {', '.join(SHRINK_ACTIONS)}.")
    cost = f.get("cost_x_solo", [])
    if not isinstance(cost, list) or not all(isinstance(c, (int, float)) and not isinstance(c, bool)
                                             for c in cost) or len(cost) not in (0, 2):
        problems.append(f"cost_x_solo must be two numbers, not {cost!r}. Fix: write cost_x_solo = [1.5, 3.0].")
    needs = f.get("needs")
    if needs is not None and needs not in NEEDS:
        problems.append(f"needs {needs!r} is unknown. Fix: remove it, or write needs = \"agent-teams\".")
    if "tasks_per_worker" in f:
        tpw = f["tasks_per_worker"]
        if not _pos_int(tpw) or tpw > TASKS_PER_WORKER_MAX:
            problems.append(f"tasks_per_worker must be a whole number from 1 to {TASKS_PER_WORKER_MAX}, not {tpw!r}. "
                            "Fix: write tasks_per_worker = 5, or leave it out.")
        elif not f.get("queue"):
            problems.append("tasks_per_worker needs queue = true. Fix: add queue = true or remove tasks_per_worker.")
    if "queue" in f:
        if not isinstance(f["queue"], bool):
            problems.append(f"queue must be true or false, not {f['queue']!r}. Fix: write queue = true.")
        elif f["queue"] and f.get("engine") != "split":
            problems.append("queue = true needs engine = \"split\". Fix: set engine = \"split\" or remove queue.")
    problems += _validate_watch(f, roles)
    problems += _validate_line(f, [r for r in roles if not (f.get("watch") and is_watcher(r))], limits)
    for key in ("summary", "done", "avoid_when"):
        if key in f and not isinstance(f[key], str):
            problems.append(f"{key} must be text. Fix: write {key} = \"...\".")
    wiring = f.get("wiring", [])
    if not isinstance(wiring, list):
        problems.append("wiring must be a list of [[wiring]] tables. "
                        "Fix: write each link as a [[wiring]] table with from, to and carries.")
        wiring = []
    for w in wiring:
        if not isinstance(w, dict):
            problems.append("a [[wiring]] entry is not a table. Fix: give it from, to and carries.")
            continue
        for end in ("from", "to"):
            if w.get(end) not in names:
                problems.append(
                    f"wiring {end} = {w.get(end)!r} is not a role name. "
                    f"Fix: use one of {', '.join(sorted(names)) or 'the role names'}."
                )
    return problems


def _validate_line(f: dict, roles: list, limits: dict) -> list[str]:
    """Stations and the kinds of the station engines; focus, only_if and always_ask (engine \"line\")."""
    out: list[str] = []
    line, gather = f.get("engine") == "line", f.get("engine") == "gather"
    stationed = f.get("engine") in STATION_ENGINES
    roles = [r for r in roles if isinstance(r, dict)]
    for r in roles:
        label = f"role {r.get('name')!r}"
        if "station" in r and not stationed:
            out.append(f"{label} has a station, which only engine \"line\" uses (or {', '.join(STATION_ENGINES[1:])}). "
                       "Fix: set engine = \"line\" or remove station.")
        elif stationed and (not _pos_int(r.get("station")) or r["station"] > STATION_MAX):
            out.append(f"{label} needs a station from 1 to {STATION_MAX}. "
                       "Fix: add station = 1 for the first station, 2 for the next, and so on.")
        if "focus" in r and (not isinstance(r["focus"], str) or not r["focus"].strip()):
            out.append(f"{label} focus must be text. Fix: write focus = \"security\", or leave it out.")
        if "only_if" in r:
            if not line:
                out.append(f"{label} has only_if, which only engine \"line\" uses. Fix: remove it.")
            elif r["only_if"] not in ONLY_IF:
                out.append(f"{label} only_if {r['only_if']!r} is unknown. Fix: use {', '.join(ONLY_IF)}.")
    if "always_ask" in f:
        ask = f["always_ask"]
        if not line:
            out.append("always_ask only works with engine \"line\". Fix: remove it or set engine = \"line\".")
        elif not isinstance(ask, list) or any(a not in ALWAYS_ASK for a in ask):
            out.append(f"always_ask must be a list from {', '.join(ALWAYS_ASK)}, not {ask!r}. "
                       "Fix: write always_ask = [\"migrations\", \"ci\"].")
    if not stationed:
        return out
    stations = sorted({r["station"] for r in roles if _pos_int(r.get("station"))})
    if stations and stations != list(range(1, len(stations) + 1)):
        out.append(f"stations must run 1, 2, 3 ... with no gap, not {stations}. Fix: number them in order from 1.")
    if gather:
        for r in roles:
            if r.get("kind") != "reader":
                out.append(f"role {r.get('name')!r} is a {r.get('kind')}, but engine \"gather\" only reads. "
                           "Fix: set kind = \"reader\", or use another engine.")
            elif "WebFetch" not in (r.get("tools") if isinstance(r.get("tools"), list) else []):
                out.append(f"role {r.get('name')!r} can't open web pages, and a gather claim needs an opened page. "
                           "Fix: add \"WebFetch\" to its tools.")
    elif f["engine"] in ENGINE_KINDS:
        need, may = ENGINE_KINDS[f["engine"]]
        for r in roles:
            if r.get("kind") not in may:
                out.append(f"role {r.get('name')!r} is a {r.get('kind')}, but engine \"{f['engine']}\" uses only "
                           f"{' and '.join(may)}. Fix: change its kind, or use another engine.")
            elif f["engine"] in QUOTE_ENGINES:
                tools = r.get("tools") if isinstance(r.get("tools"), list) else []
                if WEB_TOOLS & set(tools):
                    out.append(f"role {r.get('name')!r} reads the project and the web, so it could leak one to the "
                               "other. Fix: remove WebFetch and WebSearch, or use engine = \"gather\".")
                elif "Read" not in tools:
                    out.append(f"role {r.get('name')!r} can't open files, and its claims need a quote from one. "
                               "Fix: add \"Read\" to its tools.")
        for k in need:
            if not any(r.get("kind") == k for r in roles):
                out.append(f"engine \"{f['engine']}\" needs a role with kind = \"{k}\". Fix: add one.")
    elif not any(r.get("kind") in ("builder", "worker") for r in roles):
        out.append("a line needs a role that builds. Fix: add a role with kind = \"builder\".")
    if f["engine"] == "sweep" and len(stations) < 2:
        out.append("engine \"sweep\" needs a checker after its searchers. Fix: add a critic role with station = 2.")
    most = parallel_of(limits)
    for st in stations:
        n = sum(role_copies(r) for r in roles if r.get("station") == st)
        if n > most:
            out.append(f"station {st} has {n} agents, but only {most} may work at once. "
                       f"Fix: raise limits.parallel to {n} or move a role to another station.")
    return out


def is_watcher(role: dict) -> bool:
    return isinstance(role, dict) and role.get("name") == WATCHER


def _validate_watch(f: dict, roles: list) -> list[str]:
    if "watch" not in f:
        return []
    if not isinstance(f["watch"], bool):
        return [f"watch must be true or false, not {f['watch']!r}. Fix: write watch = true, or leave it out."]
    if not f["watch"]:
        return []
    if f.get("engine") in NO_BRANCH_ENGINES and f.get("engine") not in WATCHABLE:
        return [f"watch = true guards files and commands, and engine \"{f['engine']}\" changes no files and runs no "
                "commands. Fix: remove watch."]
    if not any(is_watcher(r) and r.get("kind") == "reader" and role_copies(r) == 1 for r in roles):
        return ["watch = true needs one role called \"watcher\" with kind = \"reader\". "
                "Fix: add it (see formations/watcher.toml), or remove watch."]
    return []


def add_watcher(f: dict) -> dict:
    """The same formation with the guard on and the watcher role added (`--watch`)."""
    if f.get("watch"):
        return f
    if f.get("engine") in NO_BRANCH_ENGINES and f.get("engine") not in WATCHABLE:
        raise FormationError(f"{f.get('name')} changes no files and runs no commands, so there is nothing to watch. "
                             "Fix: start it without --watch.")
    if any(is_watcher(r) for r in f.get("roles", [])):
        raise FormationError(f"{f.get('name')} already has a role called watcher. Fix: add watch = true to its file.")
    role = next(r for r in read_formation_file(BUILTIN_DIR / "watcher.toml")["roles"] if is_watcher(r))
    out = dict(f, watch=True, roles=[*f["roles"], role])
    out["limits"] = dict(f["limits"], agents=f["limits"]["agents"] + 1)
    out["done"] = "; ".join(x for x in (f.get("done"), "the watcher cleared the final work") if x)
    if len(f.get("cost_x_solo", [])) == 2:
        out["cost_x_solo"] = [f["cost_x_solo"][0] + 0.5, f["cost_x_solo"][1] + 1.0]
    return out


def stations_of(f: dict) -> list[list[dict]]:
    """Station engines: the roles at each station, in order."""
    roles = [r for r in f.get("roles", []) if isinstance(r, dict) and _pos_int(r.get("station"))]
    return [[r for r in roles if r["station"] == st] for st in sorted({r["station"] for r in roles})]


def formation_notices(f: dict) -> list[str]:
    """One-line notices about keys that are ignored (not errors)."""
    limits = f.get("limits") if isinstance(f, dict) else None
    if not isinstance(limits, dict):
        return []
    return [f"limits.{k} is ignored; limits are agents, rounds and parallel only. "
            "For actual usage, see Claude Code's /usage and /cost."
            for k in OLD_LIMIT_KEYS if k in limits]


def limits_of(f: dict) -> dict:
    """The formation's limits without ignored keys."""
    return {k: f["limits"][k] for k in LIMIT_KEYS + OPTIONAL_LIMIT_KEYS if k in f.get("limits", {})}


def parallel_of(limits: dict) -> int:
    """How many agents may wait or work at the same time: limits.parallel, else the
    smaller of limits.agents and DEFAULT_PARALLEL."""
    limits = limits if isinstance(limits, dict) else {}
    if _pos_int(limits.get("parallel")):
        return limits["parallel"]
    agents = limits.get("agents")
    return min(agents, DEFAULT_PARALLEL) if _pos_int(agents) else DEFAULT_PARALLEL


def _validate_role(i: int, role, names: set[str]) -> list[str]:
    if not isinstance(role, dict):
        return [f"role {i} is not a table. Fix: write it as a [[roles]] table."]
    out = []
    rname = role.get("name")
    label = f"role {rname!r}" if isinstance(rname, str) else f"role {i}"
    if not isinstance(rname, str) or not rname or ":" in rname or not NAME_RE.match(rname):
        out.append(
            f"{label} has a name that is not allowed. Fix: use lower case letters, digits and dashes; "
            "names can't contain ':'."
        )
    elif rname in names:
        out.append(f"{label} appears twice. Fix: give each role its own name.")
    else:
        names.add(rname)
    kind = role.get("kind")
    if kind not in KINDS:
        out.append(f"{label} has kind {kind!r}. Fix: set kind to one of {', '.join(KINDS)}.")
    if "copies" in role and not _pos_int(role["copies"]):
        out.append(f"{label} copies must be a positive whole number. Fix: set copies = 1 or more.")
    copy_names = role.get("copy_names", "numbers")
    if copy_names not in COPY_NAMES:
        out.append(f"{label} has copy_names {copy_names!r}. Fix: set copy_names to numbers or letters.")
    elif copy_names == "letters" and _pos_int(role.get("copies")) and role["copies"] > 26:
        out.append(f"{label} has {role['copies']} copies but copy_names = \"letters\" only covers 26. "
                   "Fix: use 26 copies or fewer, or copy_names = \"numbers\".")
    if "model" in role and (not isinstance(role["model"], str) or not role["model"].strip()):
        out.append(f"{label} has model {role['model']!r}. "
                   "Fix: write the model as text, for example model = \"inherit\" or \"sonnet\".")
    if "effort" in role and role["effort"] not in EFFORTS:
        out.append(f"{label} has effort {role['effort']!r}. "
                   f"Fix: set effort to one of {', '.join(EFFORTS)}, or leave it out.")
    tools = role.get("tools")
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        out.append(f"{label} needs a tools list. Fix: add tools = [\"Read\", \"Grep\", \"Glob\"].")
        return out
    unknown = [t for t in tools if t not in KNOWN_TOOLS]
    if unknown:
        out.append(
            f"{label} lists unknown tools {', '.join(unknown)}. "
            f"Fix: use only {', '.join(sorted(KNOWN_TOOLS))}."
        )
    if kind in KIND_TOOLS:
        extra = [t for t in tools if t in KNOWN_TOOLS and t not in KIND_TOOLS[kind]]
        if extra:
            out.append(
                f"{label} is a {kind} but has {', '.join(extra)}. "
                f"Fix: a {kind} may only use {', '.join(sorted(KIND_TOOLS[kind]))}."
            )
    web = sorted(WEB_TOOLS & set(tools))
    writes = sorted(WRITE_TOOLS & set(tools))
    if web and writes:
        out.append(
            f"{label} has {', '.join(web)} together with {', '.join(writes)}. "
            "Fix: a role that reads the web may not edit files or run commands; split it into two roles."
        )
    return out


