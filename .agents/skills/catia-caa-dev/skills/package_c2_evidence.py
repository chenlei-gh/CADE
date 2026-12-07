# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""C2 evidence evaluation: save -> close -> reopen.

Two checks, one per phase directory:

=========================  ==========================================
C2_document_restore        same process, document closed then reopened
C2_process_restart         a new CATIA process opened the saved file
=========================  ==========================================

The runtime side is split on purpose. The observer command
(``{{PKG}}ObserveCmd``) only counts A and B in the current Part and writes
``C2_observe.json``; it never writes a verdict, because it cannot know what
the macro did before it ran. This module reads the macro trace and the
observation together and produces the verdict.

Rules (see ``docs/architecture/ab_coexistence_evidence_schema.md`` section 6):

- A missing trace event means the step did not run -> ``NOT_EVALUATED``.
- The step ran, but the counts or the reopened path disagree -> ``FAIL``.
- ``C2_process_restart`` additionally requires an OS process id different
  from the process that produced the phase A observation. A same-process
  reopen is ``C2_document_restore`` evidence only and must not be promoted.
  The identity used is ``process_id``, not ``session_id``: a session string
  can only be compared when both sides come from the same code path.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

TRACE_FILE = "c2_macro_trace.txt"
OBSERVE_FILE = "C2_observe.json"
C1_FILE = "C1_coexist.json"

C1_COEXIST = "C1_coexist"
DOCUMENT_RESTORE = "C2_document_restore"
PROCESS_RESTART = "C2_process_restart"

# Trace events each phase must contain. Parsed from "STAGE=<NAME> ..." lines.
_REQUIRED_EVENTS: Dict[str, tuple] = {
    # The document was created, saved to disk, closed, and opened again
    # inside the same process before the observer ran.
    DOCUMENT_RESTORE: (
        "PART_CREATED",
        "SAVE_AS_OK",
        "DOC_CLOSED",
        "DOC_REOPENED",
        "OBSERVE_CMD_STARTED",
    ),
    # The process started fresh against a file written by an earlier process.
    PROCESS_RESTART: (
        "PROCESS_START",
        "DOC_OPENED",
        "OBSERVE_CMD_STARTED",
    ),
}

# Expected tree state after reopen. Same values C1 asserts, because a
# correct save must round-trip both objects to their own parents.
_EXPECTED = {
    "partbody_feature_count": 1,
    "part_root_tool_count": 1,
    "feature_in_named_partbody": True,
    "tool_under_part_root": True,
    "tool_inside_partbody": False,
    "feature_at_part_root": False,
}

# C1 is the pre-save snapshot. It also requires exactly one document.
_C1_EXPECTED = {
    "document_count": 1,
    **_EXPECTED,
}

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


def _event_names(events: Iterable[Dict[str, str]]) -> List[str]:
    return [entry["event"] for entry in events]


def _first_arg(events: Iterable[Dict[str, str]], name: str) -> Optional[str]:
    for entry in events:
        if entry["event"] == name:
            return entry.get("arg") or None
    return None


def _normalise_path(value: Optional[str]) -> str:
    if not value:
        return ""
    text = value.strip().strip('"').replace("/", "\\")
    return text.lower()


def evaluate_c1(evidence_dir: str) -> Dict[str, Any]:
    """Re-judge ``C1_coexist.json`` from its ``observed`` fields.

    The file's own ``status`` is not trusted. A missing file is
    ``NOT_EVALUATED``; a readable file whose observations disagree is
    ``FAIL``. CreateCmd writes this file before the macro saves, so C1 is
    read from the phase A directory and does not need its own CATIA process.
    """
    path = Path(evidence_dir) / C1_FILE
    result: Dict[str, Any] = {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_check",
        "check_id": C1_COEXIST,
        "status": "NOT_EVALUATED",
        "required_for_framework_e5": True,
        "expected": dict(_C1_EXPECTED),
        "observed": {},
        "evidence_files": [],
        "reasons": [],
    }
    if not path.is_file():
        result["reasons"].append(f"no C1 evidence at {path}")
        return result

    result["evidence_files"].append(path.name)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        result["reasons"].append(f"C1 evidence unreadable: {exc}")
        return result

    observed = payload.get("observed")
    if not isinstance(observed, dict):
        result["reasons"].append("C1 evidence has no observed object")
        result["status"] = "FAIL"
        return result

    result["observed"] = {key: observed.get(key) for key in _C1_EXPECTED}
    mismatches = [
        key for key, want in _C1_EXPECTED.items() if observed.get(key) != want
    ]
    if mismatches:
        result["reasons"].append("tree mismatch: " + ", ".join(mismatches))
        result["status"] = "FAIL"
        return result

    result["status"] = "PASS"
    return result


def evaluate_c2(
    evidence_dir: str,
    *,
    phase: str,
    expected_path: Optional[str] = None,
    creation_process_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Evaluate one C2 phase from its evidence directory.

    Args:
        evidence_dir: Directory holding ``c2_macro_trace.txt`` and
            ``C2_observe.json`` for this phase.
        phase: ``C2_document_restore`` or ``C2_process_restart``.
        expected_path: The CATPart path the macro saved and reopened. When
            given, the observation's ``document_path`` must match it.
        creation_process_id: The OS process id that produced the phase A
            observation. Required for ``C2_process_restart`` so a
            same-process reopen cannot pass.

    Returns:
        A check record with ``status`` in ``PASS`` / ``FAIL`` /
        ``NOT_EVALUATED`` plus the reasons that produced it.
    """
    if phase not in _REQUIRED_EVENTS:
        raise ValueError(f"Unknown C2 phase {phase!r}")

    root = Path(evidence_dir)
    trace_path = root / TRACE_FILE
    observe_path = root / OBSERVE_FILE

    result: Dict[str, Any] = {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_check",
        "check_id": phase,
        "status": "NOT_EVALUATED",
        "required_for_framework_e5": True,
        "session_id": None,
        "process_id": None,
        "document_copy": expected_path or None,
        "expected": dict(_EXPECTED),
        "observed": {},
        "evidence_files": [],
        "reasons": [],
    }

    if not trace_path.is_file():
        result["reasons"].append(f"no trace at {trace_path}")
        return result

    events = parse_trace(trace_path.read_text(encoding="utf-8", errors="replace"))
    names = _event_names(events)
    result["evidence_files"].append(trace_path.name)

    missing = [name for name in _REQUIRED_EVENTS[phase] if name not in names]
    if missing:
        result["reasons"].append("steps did not run: " + ", ".join(missing))
        return result

    if not observe_path.is_file():
        result["reasons"].append(f"no observation at {observe_path}")
        return result

    try:
        observation = json.loads(observe_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        result["reasons"].append(f"observation unreadable: {exc}")
        return result

    result["evidence_files"].append(observe_path.name)

    observed_session = observation.get("session_id")
    observed_process = observation.get("process_id")
    result["session_id"] = observed_session
    result["process_id"] = observed_process

    if observation.get("status") != "OBSERVED":
        result["reasons"].append(
            f"observer did not read a Part (status={observation.get('status')!r})"
        )
        return result

    observed = observation.get("observed") or {}
    result["observed"] = {key: observed.get(key) for key in _EXPECTED}

    mismatches = [
        key for key, want in _EXPECTED.items() if observed.get(key) != want
    ]
    if mismatches:
        result["reasons"].append("tree mismatch: " + ", ".join(mismatches))

    # The path the observation reports must be the file the macro reopened.
    reopened = _first_arg(events, "DOC_REOPENED") or _first_arg(events, "DOC_OPENED")
    observed_path = observation.get("document_path")
    if expected_path:
        if _normalise_path(reopened) and _normalise_path(reopened) != _normalise_path(expected_path):
            result["reasons"].append(
                f"macro reopened {reopened!r}, expected {expected_path!r}"
            )
        if not _normalise_path(observed_path):
            result["reasons"].append("observation has no document_path")
        elif _normalise_path(observed_path) != _normalise_path(expected_path):
            result["reasons"].append(
                f"observation reports {observed_path!r}, expected {expected_path!r}"
            )

    if phase == PROCESS_RESTART:
        if creation_process_id is None:
            result["reasons"].append(
                "creation_process_id is required: a same-process reopen cannot "
                "be promoted to process restart"
            )
        elif not isinstance(observed_process, int) or observed_process <= 0:
            result["reasons"].append("observation has no usable process_id")
        elif observed_process == creation_process_id:
            result["reasons"].append(
                "same process id as the creating run; this is not a process restart"
            )

    result["status"] = "FAIL" if result["reasons"] else "PASS"
    return result


def read_observation_process_id(evidence_dir: str) -> Optional[int]:
    """Return the ``process_id`` recorded by a phase's ``C2_observe.json``.

    Phase A's own observation is the creation identity for
    ``C2_process_restart``. It is read from the same file format that phase B
    writes, so the comparison is same-source by construction.
    """
    path = Path(evidence_dir) / OBSERVE_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get("process_id")
    return value if isinstance(value, int) and value > 0 else None


def _main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Evaluate one C1 or C2 evidence phase")
    parser.add_argument("evidence_dir", help="Directory with the trace and observation")
    parser.add_argument(
        "--phase",
        required=True,
        choices=[C1_COEXIST, DOCUMENT_RESTORE, PROCESS_RESTART],
    )
    parser.add_argument("--expected-path", default=None)
    parser.add_argument("--creation-process-id", type=int, default=None)
    parser.add_argument("--json", action="store_true", help="Print the check record")
    args = parser.parse_args(argv)

    if args.phase == C1_COEXIST:
        record = evaluate_c1(args.evidence_dir)
    else:
        record = evaluate_c2(
            args.evidence_dir,
            phase=args.phase,
            expected_path=args.expected_path,
            creation_process_id=args.creation_process_id,
        )
    if args.json:
        print(json.dumps(record, indent=2, ensure_ascii=False))
    else:
        print(f"{record['check_id']}: {record['status']}")
        for reason in record["reasons"]:
            print(f"  - {reason}")
    return 0 if record["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(_main())
