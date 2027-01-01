"""Finds (engine "sweep"): several searchers each go through every file, one checker tests what they found.

No find may disappear. Each one a searcher reports gets a number, and the run can't finish as done until every
number has an outcome. Nobody votes: a find one searcher made is tested like a find three searchers made.

Searchers and the checker end their reply with one fenced `json` block. The hook takes that block, and nothing
else, from the reply when the agent stops, so the main session doesn't have to copy a long list; `fm.py finds
add` or `settle` takes it from a file where no hook can.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .common import FormationError
from .evidence import find_read, quote_in_file
from .parallel import norm_area
from .store import _locked, _write_atomic, find_agent, load_run, log_event, read_events, run_dir, save_run
from .tools import redact

OUTCOMES = ("shown", "read", "not-confirmed")
WORDS = {"shown": "Shown by a test", "read": "Read, not run", "not-confirmed": "Not confirmed",
         "not-tested": "Not tested"}
FIND_MAX = 1000
PAGE_MAX = 24_000       # characters; Claude Code cuts a command's output at 30,000
TESTED = re.compile(r"^\s*(f\d+):? (SHOWN|NO)\b", re.M)
_LINE = re.compile(r":(\d+)(?:-\d+)?$")
_BLOCK = re.compile(r"^[ \t]*```json[ \t]*\n(.*?)^[ \t]*```[ \t]*$", re.S | re.M)


def _sweep(run: dict) -> dict:
    if run.get("engine") != "sweep":
        raise FormationError("this run keeps no list of finds. Fix: start one with `fm.py start fan-out-merged`.")
    return run


def _file(project: Path, run: dict) -> Path:
    return run_dir(project, run["id"]) / "finds.json"


def load_finds(project: Path, run: dict) -> dict:
    """{"finds": [...], "entries": [...]}. An entry is one or more finds (repeats of each other) with their outcome."""
    try:
        return json.loads(_file(project, _sweep(run)).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"finds": [], "entries": []}


def _searcher(run: dict, aid: str) -> bool:
    return any(a["id"] == aid and a.get("station") == 1 for a in run["agents"])


def _text(value, what: str) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text:
        raise FormationError(f"{what} must be text. Fix: write it in plain words.")
    return redact(text if len(text) <= FIND_MAX else text[:FIND_MAX] + " ...")


def _place(file, what: str) -> tuple[str, int | None]:
    if not isinstance(file, str) or not file.strip():
        raise FormationError(f"{what} needs its file. Fix: write it like \"src/app.py:12\".")
    m = _LINE.search(file.strip())
    return norm_area(_LINE.sub("", file.strip())), int(m[1]) if m else None


def reply_list(text) -> list | None:
    """The last fenced json list in an agent's reply, or None."""
    for block in reversed(_BLOCK.findall(text if isinstance(text, str) else "")):
        try:
            got = json.loads(block)
        except ValueError:
            return None
        return got if isinstance(got, list) else None
    return None


def _save(project: Path, run: dict, book: dict) -> None:
    done = {i for e in book["entries"] for i in e["ids"]}
    counts = {o: sum(e["outcome"] == o for e in book["entries"]) for o in WORDS}
    run["finds"] = {"all": len(book["finds"]), "open": len(book["finds"]) - len(done), **counts,
                    "by": {a: sum(f["agent"] == a for f in book["finds"]) for a in (run.get("finds") or {}).get("by", {})}}
    _write_atomic(_file(project, run), json.dumps(book, indent=1))
    _write_atomic(run_dir(project, run["id"]) / "finds.md", format_finds(book) + "\n")


def finds_add(project: Path, who: str, items) -> list[dict]:
    """Number a searcher's finds: [{"file": "src/a.py:12", "text": "...", "input": "..."}]. An empty list is a report
    too. All or nothing: one bad item refuses the list, so none is lost in silence."""
    with _locked(project):
        run = _sweep(load_run(project))
        aid = find_agent(run, who)["id"]
        if not _searcher(run, aid):
            raise FormationError(f"{aid} doesn't search. Fix: its outcomes go in with `fm.py finds settle {aid} <file>`.")
        if not isinstance(items, list):
            raise FormationError('finds must be a JSON list. Fix: [{"file": "src/a.py:12", "text": "...", "input": "..."}].')
        book = load_finds(project, run)
        seen = {(f["file"], f["line"], f["text"]) for f in book["finds"] if f["agent"] == aid}
        new = []
        for k, it in enumerate(items, 1):
            if not isinstance(it, dict):
                raise FormationError(f'find {k} is not an object. Fix: {{"file": "src/a.py:12", "text": "..."}}.')
            file, line = _place(it.get("file"), f"find {k}")
            f = {"id": f"f{len(book['finds']) + len(new) + 1}", "agent": aid, "file": file, "line": line,
                 "text": _text(it.get("text"), f"find {k} text"),
                 "input": _text(it["input"], f"find {k} input") if it.get("input") else ""}
            if (file, line, f["text"]) not in seen:  # the same reply sent twice
                seen.add((file, line, f["text"]))
                new.append(f)
        book["finds"] += new
        run.setdefault("finds", {}).setdefault("by", {})[aid] = 0
        (run.get("finds_problem") or {}).pop(aid, None)
        _save(project, run, book)
        save_run(project, run)
        log_event(project, "finds", {"count": len(new)}, aid)
        return new


def tested_in(output: str) -> dict[str, str]:
    """{"f12": "SHOWN" or "NO"} from the lines a test printed."""
    out: dict[str, str] = {}
    for fid, word in TESTED.findall(output or ""):
        if out.get(fid) != "SHOWN":  # tested several ways: one that shows it is enough
            out[fid] = word
    return out


def _tests(events: list[dict], aid: str) -> dict[str, dict[str, list]]:
    """{find: {"SHOWN": [events], "NO": [events]}} for the commands this agent ran to the end."""
    out: dict[str, dict[str, list]] = {}
    for e in events:
        d = e.get("data") or {}
        if e.get("agent") != aid or e.get("kind") != "tool" or not d.get("command") or d.get("failed") \
                or d.get("exit_code") != 0:
            continue
        for fid, word in (d.get("tested") or tested_in(d.get("output"))).items():
            out.setdefault(fid, {"SHOWN": [], "NO": []})[word].append(e)
    return out


def _proof(project: Path, events: list[dict], aid: str, tests: dict, ids: list[str], it: dict, book: dict) -> dict:
    """What backs this outcome, or a FormationError that says what is missing."""
    got = it["outcome"]
    quote, qfile = it.get("quote"), it.get("quote_file") or it.get("file")
    shown = [e["i"] for i in ids for e in tests.get(i, {}).get("SHOWN", [])]
    if got == "shown":
        if not shown:
            raise FormationError("no recorded test of the checker printed "
                                 f"`{ids[0]} SHOWN`. Fix: run one that does, or choose another outcome.")
        other = [i for i in ids if "NO" in tests.get(i, {}) and tests[i]["NO"] and not tests[i]["SHOWN"]]
        if other:
            raise FormationError(f"the test of {', '.join(other)} printed NO, so it is not the same problem. "
                                 "Fix: give it an outcome of its own.")
        return {"fact": shown[-1]}
    if quote:
        file = _place(qfile or next(f for f in book["finds"] if f["id"] == ids[0])["file"], "the quote")[0]
        fact = find_read(events, aid, file)
        if fact is None or not isinstance(quote, str) or not quote.strip() or not quote_in_file(project, file, quote):
            raise FormationError(f"the quote isn't in {file}, or the checker never opened that file with Read. "
                                 "Fix: open it and copy the lines exactly.")
        return {"fact": fact, "quote": redact(quote), "quote_file": file}
    if got == "read":
        raise FormationError("a find that is only read needs a quote from the file. Fix: add \"quote\".")
    no = {e["data"]["command"]: e["i"] for i in ids for e in tests.get(i, {}).get("NO", [])}
    if shown:
        raise FormationError("a test did show this problem. Fix: choose \"shown\", or quote the documentation that "
                             "says it is meant to work that way.")
    if len(no) < 2:
        raise FormationError(f"it takes two different tests that print `{ids[0]} NO`, or a quote that says it is "
                             f"meant to work that way; there {'is' if len(no) == 1 else 'are'} {len(no)}. "
                             "Fix: test it another way.")
    return {"fact": max(no.values())}


def finds_settle(project: Path, who: str, items) -> tuple[list[dict], list[str]]:
    """Take the checker's outcomes: [{"ids": ["f1", "f40"], "outcome": "shown", "text": "..."}]. Returns the entries
    that hold and, for the others, why not: those finds stay open."""
    with _locked(project):
        run = _sweep(load_run(project))
        aid = find_agent(run, who)["id"]
        if _searcher(run, aid):
            raise FormationError(f"{aid} is a searcher, so it can't judge finds. Fix: use the checker.")
        if not isinstance(items, list):
            raise FormationError('outcomes must be a JSON list. Fix: [{"ids": ["f1"], "outcome": "shown"}].')
        book, events = load_finds(project, run), read_events(project, run["id"])
        tests = _tests(events, aid)
        finds = {f["id"]: f for f in book["finds"]}
        settled = {i for e in book["entries"] for i in e["ids"]}
        new, problems = [], []
        for k, it in enumerate(items, 1):
            ids = it.get("ids") if isinstance(it, dict) else None
            label = f"outcome {k}"
            try:
                if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i in finds for i in ids):
                    raise FormationError("its ids are not finds of this run. Fix: use numbers `finds read` lists.")
                ids = list(dict.fromkeys(ids))
                label = ", ".join(ids)
                again = [i for i in ids if i in settled]
                if again:
                    raise FormationError(f"{', '.join(again)} already has an outcome. Fix: list each find once.")
                if it.get("outcome") not in OUTCOMES:
                    raise FormationError(f"outcome {it.get('outcome')!r} is unknown. Fix: use {', '.join(OUTCOMES)}.")
                first = finds[ids[0]]
                file, line = _place(it["file"], "it") if it.get("file") else (first["file"], first["line"])
                e = {"ids": ids, "outcome": it["outcome"], "file": file, "line": line,
                     "text": _text(it["text"], "its text") if it.get("text") else first["text"],
                     "why": _text(it["why"], "its why") if it.get("why") else "",
                     **_proof(project, events, aid, tests, ids, it, book)}
                if e["outcome"] == "not-confirmed" and not e["why"]:
                    raise FormationError("it doesn't say why it was not confirmed. Fix: add \"why\".")
            except FormationError as err:
                problems.append(f"{label}: {err}")
                continue
            settled.update(ids)
            new.append(e)
        book["entries"] += new
        run.setdefault("finds_problem", {}).pop(aid, None)
        if problems:
            run["finds_problem"][aid] = problems
        _save(project, run, book)
        save_run(project, run)
        log_event(project, "settled", {"count": len(new), "refused": len(problems), "open": run["finds"]["open"]}, aid)
        return new, problems


def finds_leave(project: Path, why: str) -> int:
    """Finish with finds nobody could test: they are listed as not tested, with the reason."""
    if not str(why or "").strip():
        raise FormationError("say why they were not tested. Fix: `fm.py finds leave --note 'no round left'`.")
    with _locked(project):
        run = _sweep(load_run(project))
        book = load_finds(project, run)
        rest = open_finds(book)
        book["entries"] += [{"ids": [f["id"]], "outcome": "not-tested", "file": f["file"], "line": f["line"],
                             "text": f["text"], "why": _text(why, "the note"), "fact": None} for f in rest]
        _save(project, run, book)
        save_run(project, run)
        log_event(project, "settled", {"count": 0, "left": len(rest), "open": 0})
        return len(rest)


def from_reply(project: Path, run: dict, aid: str, text) -> None:
    """The hook's way in: take the json list out of an agent's last message. Never raises: what was wrong is kept
    for `fm.py finds`."""
    if run.get("engine") != "sweep" or run.get("state") != "active":
        return
    items = reply_list(text)
    try:
        if items is None:
            raise FormationError("its reply ended without a readable json list. Fix: if it is still working, wait; "
                                 "else put its list in a file and use `fm.py finds add` (searcher) or `settle` (checker).")
        (finds_add if _searcher(run, aid) else finds_settle)(project, aid, items)
    except FormationError as e:
        with _locked(project):
            run = load_run(project)
            run.setdefault("finds_problem", {})[aid] = [str(e)]
            save_run(project, run)


def open_finds(book: dict) -> list[dict]:
    done = {i for e in book["entries"] for i in e["ids"]}
    return sorted((f for f in book["finds"] if f["id"] not in done), key=lambda f: (f["file"], f["line"] or 0))


def _at(f: dict) -> str:
    return f["file"] + (f":{f['line']}" if f.get("line") else "")


def read_page(project: Path, run: dict, who: str, page: int = 1) -> str:
    """The finds without an outcome, in file order, for the checker."""
    aid = find_agent(_sweep(run), who)["id"]
    if _searcher(run, aid):
        raise FormationError("searchers don't see each other's finds. Fix: search on your own.")
    pages: list[list[str]] = [[]]
    for f in open_finds(load_finds(project, run)):
        line = f"{f['id']} {_at(f)} | {f['text']}" + (f" | input: {f['input']}" if f["input"] else "")
        if pages[-1] and sum(len(x) + 1 for x in pages[-1]) + len(line) > PAGE_MAX:
            pages.append([])
        pages[-1].append(line)
    if not 1 <= page <= len(pages):
        raise FormationError(f"there is no page {page}. Fix: use 1 to {len(pages)}.")
    more = f" Next: page {page + 1}." if page < len(pages) else ""
    return "\n".join([f"Page {page} of {len(pages)}.{more}", *(pages[page - 1] or ["Every find has an outcome."])])


def format_finds(book: dict) -> str:
    out = ["# Finds", ""]
    for o, word in WORDS.items():
        some = sorted((e for e in book["entries"] if e["outcome"] == o), key=lambda e: (e["file"], e["line"] or 0))
        if some:
            out += [f"## {word} ({len(some)})", ""]
            for e in some:
                proof = f"; fact #{e['fact']}" if e.get("fact") is not None else ""
                out.append(f"- {_at(e)}: {e['text']}" + (f" Why: {e['why']}" if e["why"] else "")
                           + f" ({', '.join(e['ids'])}{proof})")
            out.append("")
    rest = open_finds(book)
    if rest:
        out += [f"## No outcome yet ({len(rest)})", "", *[f"- {f['id']} {_at(f)}: {f['text']}" for f in rest], ""]
    return "\n".join(out).rstrip()


def finds_status(run: dict) -> str:
    c = _sweep(run).get("finds") or {}
    out = [f"{a}: {n} find(s)" for a, n in (c.get("by") or {}).items()]
    out.append(f"{c.get('all', 0)} finds in all; {c.get('open', 0)} without an outcome")
    out += [f"{word}: {c[o]}" for o, word in WORDS.items() if c.get(o)]
    for aid, what in (run.get("finds_problem") or {}).items():
        out += [f"problem, {aid}: {w}" for w in what]
    return "\n".join(out)


def finds_missing(run: dict) -> str | None:
    """Why this run can't finish as done yet, or None."""
    if run.get("engine") != "sweep":
        return None
    c = run.get("finds") or {}
    silent = [a for a in run.get("parts") or {} if a not in (c.get("by") or {})]
    if silent:
        return (f"{', '.join(silent)} has not reported its finds. Fix: look at `fm.py finds`; an empty list counts "
                "as a report.")
    if c.get("open"):
        return (f"{c['open']} find(s) have no outcome yet, and none may disappear. Fix: send the checker to them "
                "(`fm.py finds`), or `fm.py finds leave --note 'why'` lists them as not tested.")
    return None


__all__ = ["finds_add", "finds_leave", "finds_missing", "finds_settle", "finds_status", "format_finds", "from_reply",
           "load_finds", "read_page", "reply_list", "tested_in"]
