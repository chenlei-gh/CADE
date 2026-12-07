# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""C3 evidence evaluation: identify, path, modify, and isolated delete.

Eight checks, each decided from its own evidence file plus the macro trace:

====================  =================================================
C3_identify_a         A's late type was read and differs from B's
C3_identify_b         B's late type was read and differs from A's
C3_path_a             a CATPathElement ends on the same A that was found
C3_path_b             a CATPathElement ends on the same B that was found
C3_modify_a           A's attribute round-trips to a new value
C3_modify_b           B's attribute round-trips to a new value
C3_delete_b           after removing B, A is still 1 and B is 0
C3_delete_a           after removing A, A is 0 and B is still 1
====================  =================================================

The commands record what they saw and never write a verdict, for the same
reason as the C2 observer: a command cannot know which document the macro
opened or whether the run was supposed to touch A or B. This module reads
the command's record together with the macro trace and produces the verdict.

Rules (``docs/architecture/ab_coexistence_evidence_schema.md`` section 7):

- A missing trace event or a missing record means the step did not run, so
  the result is ``NOT_EVALUATED``.
- The step ran but the recorded values do not meet the check, so ``FAIL``.
- The two deletions must each name their own document copy. A deletion whose
  document path matches the other deletion's copy is ``FAIL``: the checks
  contaminated each other.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

TRACE_FILE = "c3_macro_trace.txt"
INSPECT_FILE = "C3_inspect.json"
MODIFY_FILE = "C3_modify.json"
DELETE_FILE = "C3_delete.json"

IDENTIFY_A = "C3_identify_a"
IDENTIFY_B = "C3_identify_b"
PATH_A = "C3_path_a"
PATH_B = "C3_path_b"
MODIFY_A = "C3_modify_a"
MODIFY_B = "C3_modify_b"
DELETE_B = "C3_delete_b"
DELETE_A = "C3_delete_a"

# Which record and which trace events each check needs.
_CHECK_SPEC: Dict[str, Dict[str, Any]] = {
    IDENTIFY_A: {"file": INSPECT_FILE, "events": ("DOC_OPENED", "INSPECT_CMD_STARTED")},
    IDENTIFY_B: {"file": INSPECT_FILE, "events": ("DOC_OPENED", "INSPECT_CMD_STARTED")},
    PATH_A: {"file": INSPECT_FILE, "events": ("DOC_OPENED", "INSPECT_CMD_STARTED")},
    PATH_B: {"file": INSPECT_FILE, "events": ("DOC_OPENED", "INSPECT_CMD_STARTED")},
    MODIFY_A: {"file": MODIFY_FILE, "events": ("DOC_OPENED", "MODIFY_CMD_STARTED"), "target": "A"},
    MODIFY_B: {"file": MODIFY_FILE, "events": ("DOC_OPENED", "MODIFY_CMD_STARTED"), "target": "B"},
    DELETE_B: {"file": DELETE_FILE, "events": ("DOC_OPENED", "DELETE_CMD_STARTED"), "target": "B"},
    DELETE_A: {"file": DELETE_FILE, "events": ("DOC_OPENED", "DELETE_CMD_STARTED"), "target": "A"},
}

# After deleting one object the other must still be there.
_DELETE_EXPECTED = {
    DELETE_B: {"after_a": 1, "after_b": 0},
    DELETE_A: {"after_a": 0, "after_b": 1},
}

_TRACE_LINE = re.compile(r"^STAGE=([A-Z0-9_]+)(?:\s+(.*))?$")

# Floats are written with six digits; this tolerance only absorbs that.
_FLOAT_TOLERANCE = 1e-4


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
    return value.strip().strip('"').replace("/", "\\").lower()


def _blank(check_id: str) -> Dict[str, Any]:
    return {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_check",
        "check_id": check_id,
        "status": "NOT_EVALUATED",
        "required_for_framework_e5": True,
        "document_copy": None,
        "observed": {},
        "evidence_files": [],
        "reasons": [],
    }


def _load_record(root: Path, events: List[Dict[str, str]], spec: Dict[str, Any],
                 result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return the command's record, or None after recording why it is unusable."""
    missing = [name for name in spec["events"] if name not in _event_names(events)]
    if missing:
        result["reasons"].append("steps did not run: " + ", ".join(missing))
        return None

    record_path = root / spec["file"]
    if not record_path.is_file():
        result["reasons"].append(f"no record at {record_path.name}")
        return None

    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        result["reasons"].append(f"record unreadable: {exc}")
        return None

    result["evidence_files"].append(record_path.name)
    if record.get("status") != "OBSERVED":
        result["reasons"].append(
            f"command did not read a Part (status={record.get('status')!r})"
        )
        return None
    return record


def _check_path(result: Dict[str, Any], record: Dict[str, Any],
                expected_path: Optional[str], events: List[Dict[str, str]]) -> None:
    observed_path = record.get("document_path")
    opened = _first_arg(events, "DOC_OPENED")
    if expected_path:
        result["document_copy"] = expected_path
        if _normalise_path(opened) and _normalise_path(opened) != _normalise_path(expected_path):
            result["reasons"].append(f"macro opened {opened!r}, expected {expected_path!r}")
        if not _normalise_path(observed_path):
            result["reasons"].append("record has no document_path")
        elif _normalise_path(observed_path) != _normalise_path(expected_path):
            result["reasons"].append(
                f"record reports {observed_path!r}, expected {expected_path!r}"
            )


def _evaluate_identify(result: Dict[str, Any], record: Dict[str, Any], which: str) -> None:
    identify = record.get("identify") or {}
    type_a = identify.get("type_a") or ""
    type_b = identify.get("type_b") or ""
    result["observed"] = {
        "found_a": identify.get("found_a"),
        "found_b": identify.get("found_b"),
        "type_a": type_a,
        "type_b": type_b,
    }
    if which == "a":
        if not identify.get("found_a"):
            result["reasons"].append("A was not found")
        elif not type_a:
            result["reasons"].append("A has no late type")
        elif type_a == type_b:
            result["reasons"].append("A and B report the same late type")
    else:
        if not identify.get("found_b"):
            result["reasons"].append("B was not found")
        elif not type_b:
            result["reasons"].append("B has no late type")
        elif type_a == type_b:
            result["reasons"].append("A and B report the same late type")


def _evaluate_path(result: Dict[str, Any], record: Dict[str, Any], which: str) -> None:
    path = record.get("path") or {}
    identify = record.get("identify") or {}
    key = f"path_{which}_reaches_object"
    depth_key = f"path_{which}_depth"
    result["observed"] = {key: path.get(key), depth_key: path.get(depth_key)}

    # A path is meaningless if the object was never identified.
    found_key = f"found_{which}"
    if not identify.get(found_key):
        result["reasons"].append(f"{which.upper()} was not identified, so no path can reach it")
    elif path.get(key) is not True:
        result["reasons"].append(f"path to {which.upper()} does not end on the identified object")
    elif not isinstance(path.get(depth_key), int) or path.get(depth_key) < 1:
        result["reasons"].append(f"path to {which.upper()} has no depth")


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= _FLOAT_TOLERANCE


def _evaluate_modify(result: Dict[str, Any], record: Dict[str, Any], target: str) -> None:
    reported = record.get("target")
    if reported != target:
        result["reasons"].append(f"record targets {reported!r}, expected {target!r}")

    res = record.get("result") or {}
    kind = record.get("value_kind")
    result["observed"] = {
        "target": reported,
        "value_kind": kind,
        "target_found": res.get("target_found"),
        "readable_before": res.get("readable_before"),
        "write_ok": res.get("write_ok"),
        "readable_after": res.get("readable_after"),
    }

    if res.get("target_found") is not True:
        result["reasons"].append(f"{target} was not found")
        return
    if res.get("readable_before") is not True:
        result["reasons"].append("attribute was not readable before the write")
        return
    if res.get("write_ok") is not True:
        result["reasons"].append("attribute write failed")
        return
    if res.get("readable_after") is not True:
        result["reasons"].append("attribute was not readable after the write")
        return

    if kind == "double":
        before = res.get("before_double")
        written = res.get("written_double")
        after = res.get("after_double")
        result["observed"].update(
            {"before": before, "written": written, "after": after}
        )
        if not all(isinstance(v, (int, float)) for v in (before, written, after)):
            result["reasons"].append("double values are missing")
        elif _close(float(before), float(written)):
            result["reasons"].append("written value equals the value read before the write")
        elif not _close(float(after), float(written)):
            result["reasons"].append(
                f"read-back {after} does not equal written {written}"
            )
    elif kind == "int":
        before = res.get("before_int")
        written = res.get("written_int")
        after = res.get("after_int")
        result["observed"].update(
            {"before": before, "written": written, "after": after}
        )
        if not all(isinstance(v, int) for v in (before, written, after)):
            result["reasons"].append("int values are missing")
        elif before == written:
            result["reasons"].append("written value equals the value read before the write")
        elif after != written:
            result["reasons"].append(
                f"read-back {after} does not equal written {written}"
            )
    else:
        result["reasons"].append(f"unknown value_kind {kind!r}")


def _evaluate_delete(result: Dict[str, Any], record: Dict[str, Any], target: str,
                     other_copy: Optional[str]) -> None:
    reported = record.get("target")
    if reported != target:
        result["reasons"].append(f"record targets {reported!r}, expected {target!r}")

    res = record.get("result") or {}
    result["observed"] = {
        "target": reported,
        "target_found": res.get("target_found"),
        "before_a": res.get("before_a"),
        "before_b": res.get("before_b"),
        "after_a": res.get("after_a"),
        "after_b": res.get("after_b"),
    }

    # Contamination: this deletion ran against the other deletion's copy.
    own_path = _normalise_path(record.get("document_path"))
    if other_copy and own_path and own_path == _normalise_path(other_copy):
        result["reasons"].append(
            "deletion ran against the other deletion's document copy"
        )

    if res.get("before_a") != 1 or res.get("before_b") != 1:
        result["reasons"].append(
            f"copy did not start at A=1,B=1 "
            f"(A={res.get('before_a')}, B={res.get('before_b')})"
        )

    if res.get("target_found") is not True:
        result["reasons"].append(f"{target} was not found to delete")

    expected = _DELETE_EXPECTED[{"A": DELETE_A, "B": DELETE_B}[target]]
    for key, want in expected.items():
        if res.get(key) != want:
            result["reasons"].append(f"{key} is {res.get(key)}, expected {want}")


def evaluate_c3(
    evidence_dir: str,
    *,
    check_id: str,
    expected_path: Optional[str] = None,
    other_copy_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluate one C3 check from its evidence directory.

    Args:
        evidence_dir: Directory holding ``c3_macro_trace.txt`` and the
            command's record for this check.
        check_id: One of the eight ``C3_*`` identifiers.
        expected_path: The CATPart the macro opened. When given, the record's
            ``document_path`` must match it.
        other_copy_path: For a deletion, the document copy the other deletion
            used. Matching it is contamination and fails the check.
    """
    spec = _CHECK_SPEC.get(check_id)
    if spec is None:
        raise ValueError(f"Unknown C3 check {check_id!r}")

    root = Path(evidence_dir)
    result = _blank(check_id)

    trace_path = root / TRACE_FILE
    if not trace_path.is_file():
        result["reasons"].append(f"no trace at {trace_path.name}")
        return result

    events = parse_trace(trace_path.read_text(encoding="utf-8", errors="replace"))
    result["evidence_files"].append(trace_path.name)

    record = _load_record(root, events, spec, result)
    if record is None:
        return result

    _check_path(result, record, expected_path, events)

    if check_id in (IDENTIFY_A, IDENTIFY_B):
        _evaluate_identify(result, record, "a" if check_id == IDENTIFY_A else "b")
    elif check_id in (PATH_A, PATH_B):
        _evaluate_path(result, record, "a" if check_id == PATH_A else "b")
    elif check_id in (MODIFY_A, MODIFY_B):
        _evaluate_modify(result, record, spec["target"])
    else:
        _evaluate_delete(result, record, spec["target"], other_copy_path)

    result["status"] = "FAIL" if result["reasons"] else "PASS"
    return result
