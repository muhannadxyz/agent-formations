"""Web sources: did this agent really open the page its claim names?"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .common import FormationError

SOURCE_MAX = 2000


def claim_source(k: int, source) -> str:
    """The checked `source` of claim number `k`."""
    if (not isinstance(source, str) or len(source) > SOURCE_MAX or re.search(r"\s", source)
            or _page(source) is None):
        raise FormationError(f"claim {k} source must be one web address. "
                             "Fix: use the full address of the page, starting with https://, or leave source out.")
    return source


def _page(url) -> tuple | None:
    """An address in the form used to compare two of them: http and https are the same page (Claude Code
    opens http addresses as https), and so are a missing and a closing slash. The #part is dropped."""
    if not isinstance(url, str):
        return None
    try:
        u = urlsplit(url.strip())
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        return None
    if u.scheme.lower() not in ("http", "https") or not host:
        return None
    return host, None if port in (80, 443) else port, u.path.rstrip("/"), u.query


def same_page(a, b) -> bool:
    return _page(a) is not None and _page(a) == _page(b)


def is_opened(ev: dict | None) -> bool:
    """The event is a page that was really opened: not a search, a failed fetch or an unfollowed redirect."""
    d = (ev or {}).get("data") or {}
    return (ev or {}).get("kind") == "tool" and d.get("tool_name") == "WebFetch" and d.get("opened") is True \
        and not d.get("failed")


def find_source(events: list[dict], agent: str, source: str) -> int | None:
    """The number of the last event where `agent` opened `source`, or None."""
    for i in range(len(events) - 1, -1, -1):
        ev = events[i]
        if ev.get("agent") == agent and is_opened(ev) and same_page(ev["data"].get("url"), source):
            return i
    return None
