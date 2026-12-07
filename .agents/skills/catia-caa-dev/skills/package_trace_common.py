# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""Trace parsing shared by the C2 and C3 evidence modules.

Both evaluators read the same macro trace format -- one ``STAGE=<NAME> [arg]``
line per step -- and both need the same three lookups: the ordered event list,
the event names, and the first argument recorded for a named event. Keeping one
implementation means a change to the trace grammar cannot make C2 and C3
disagree about what a run did.

Path comparison is included because both modules compare a path written by the
macro against a path recorded by a command. Windows paths reach the trace with
either separator and in either case, so the two sides are normalised before
they are compared.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

_TRACE_LINE = re.compile(r"^STAGE=([A-Z0-9_]+)(?:\s+(.*))?$")


def parse_trace(text: str) -> List[Dict[str, str]]:
    """Return ordered ``{"event": ..., "arg": ...}`` entries from a trace."""
    events: List[Dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _TRACE_LINE.match(line)
        if match is None:
            continue
        events.append({"event": match.group(1), "arg": (match.group(2) or "").strip()})
    return events


def event_names(events: Iterable[Dict[str, str]]) -> List[str]:
    return [entry["event"] for entry in events]


def first_arg(events: Iterable[Dict[str, str]], name: str) -> Optional[str]:
    for entry in events:
        if entry["event"] == name:
            return entry.get("arg") or None
    return None


def normalise_path(value: Optional[str]) -> str:
    if not value:
        return ""
    return value.strip().strip('"').replace("/", "\\").lower()
