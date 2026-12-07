#!/usr/bin/env python3
"""Tests for C2 evidence evaluation and the two-phase driver.

Intentionally not registered in ``test_master.SUITES``. These tests use a
fake runner, so nothing here starts CATIA, and passing them is not runtime
evidence for ``C2_document_restore`` or ``C2_process_restart``.
"""

from pathlib import Path
import json
import sys
import tempfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from package_c2_driver import run_c2  # noqa: E402
from package_c2_evidence import (  # noqa: E402
    DOCUMENT_RESTORE,
    PROCESS_RESTART,
    evaluate_c2,
    parse_trace,
    read_observation_process_id,
)

GOOD_OBSERVED = {
    "partbody_feature_count": 1,
    "part_root_tool_count": 1,
    "feature_in_named_partbody": True,
    "tool_under_part_root": True,
    "tool_inside_partbody": False,
    "feature_at_part_root": False,
}

PART_PATH = r"D:\ws\C2CoexistBase.CATPart"

TRACE_DOCUMENT = "\n".join([
    "STAGE=PROCESS_START phase=document_restore",
    "STAGE=PART_CREATED",
    "STAGE=CREATE_CMD_STARTED",
    f"STAGE=SAVE_AS_OK {PART_PATH}",
    "STAGE=DOC_CLOSED",
    f"STAGE=DOC_REOPENED {PART_PATH}",
    "STAGE=OBSERVE_CMD_STARTED",
])

TRACE_RESTART = "\n".join([
    "STAGE=PROCESS_START phase=process_restart",
    f"STAGE=DOC_OPENED {PART_PATH}",
    "STAGE=OBSERVE_CMD_STARTED",
])


def _write_phase(root: Path, trace: str, *, session: str, observed=None,
                 status: str = "OBSERVED", document_path: str = PART_PATH,
                 process_id: int = 1000):
    root.mkdir(parents=True, exist_ok=True)
    (root / "c2_macro_trace.txt").write_text(trace, encoding="utf-8")
    payload = {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_observe",
        "check_id": "C2_observe",
        "status": status,
        "session_id": session,
        "process_id": process_id,
        "document_path": document_path,
        "observed": dict(observed if observed is not None else GOOD_OBSERVED),
    }
    (root / "C2_observe.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )


def test_parse_trace_keeps_arguments():
    events = parse_trace(TRACE_DOCUMENT)
    assert events[0] == {"event": "PROCESS_START", "arg": "phase=document_restore"}
    saved = [e for e in events if e["event"] == "SAVE_AS_OK"]
    assert saved and saved[0]["arg"] == PART_PATH


def test_document_restore_passes_with_full_trace():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "a"
        _write_phase(phase, TRACE_DOCUMENT, session="session-1")
        record = evaluate_c2(str(phase), phase=DOCUMENT_RESTORE, expected_path=PART_PATH)
        assert record["status"] == "PASS", record["reasons"]
        assert record["check_id"] == DOCUMENT_RESTORE
        assert set(record["observed"]) == set(GOOD_OBSERVED)


def test_document_restore_requires_close_and_reopen():
    """A save without a close+reopen is NOT_EVALUATED, never a PASS."""
    partial = "\n".join([
        "STAGE=PROCESS_START phase=document_restore",
        "STAGE=PART_CREATED",
        f"STAGE=SAVE_AS_OK {PART_PATH}",
        "STAGE=OBSERVE_CMD_STARTED",
    ])
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "a"
        _write_phase(phase, partial, session="session-1")
        record = evaluate_c2(str(phase), phase=DOCUMENT_RESTORE, expected_path=PART_PATH)
        assert record["status"] == "NOT_EVALUATED"
        assert any("DOC_CLOSED" in r for r in record["reasons"])


def test_document_restore_fails_on_tree_mismatch():
    broken = dict(GOOD_OBSERVED)
    broken["part_root_tool_count"] = 0
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "a"
        _write_phase(phase, TRACE_DOCUMENT, session="session-1", observed=broken)
        record = evaluate_c2(str(phase), phase=DOCUMENT_RESTORE, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("part_root_tool_count" in r for r in record["reasons"])


def test_document_restore_fails_when_observer_saw_no_part():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "a"
        _write_phase(phase, TRACE_DOCUMENT, session="session-1",
                     observed={}, status="NOT_EVALUATED")
        record = evaluate_c2(str(phase), phase=DOCUMENT_RESTORE, expected_path=PART_PATH)
        assert record["status"] == "NOT_EVALUATED"
        assert any("did not read a Part" in r for r in record["reasons"])


def test_document_restore_fails_on_over_escaped_path():
    """A macro that wrote \\\\-escaped paths must not be accepted.

    Regression guard: the first real run escaped every separator twice and
    the observation tree was otherwise correct. Accepting that would hide a
    macro bug behind a passing check.
    """
    escaped = PART_PATH.replace("\\", "\\\\")
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "a"
        _write_phase(phase, TRACE_DOCUMENT, session="session-1",
                     document_path=escaped)
        record = evaluate_c2(str(phase), phase=DOCUMENT_RESTORE, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("observation reports" in r for r in record["reasons"])


def test_document_restore_fails_on_wrong_path():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "a"
        _write_phase(phase, TRACE_DOCUMENT, session="session-1",
                     document_path=r"D:\ws\Other.CATPart")
        record = evaluate_c2(str(phase), phase=DOCUMENT_RESTORE, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("observation reports" in r for r in record["reasons"])


def test_process_restart_needs_a_different_process():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "b"
        _write_phase(phase, TRACE_RESTART, session="session-1", process_id=4242)

        same = evaluate_c2(
            str(phase), phase=PROCESS_RESTART, expected_path=PART_PATH,
            creation_process_id=4242,
        )
        assert same["status"] == "FAIL"
        assert any("same process id" in r for r in same["reasons"])

        fresh = evaluate_c2(
            str(phase), phase=PROCESS_RESTART, expected_path=PART_PATH,
            creation_process_id=1111,
        )
        assert fresh["status"] == "PASS", fresh["reasons"]


def test_process_restart_ignores_session_string():
    """A session string difference alone must not prove a restart."""
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "b"
        _write_phase(phase, TRACE_RESTART, session="session-changed", process_id=777)
        record = evaluate_c2(
            str(phase), phase=PROCESS_RESTART, expected_path=PART_PATH,
            creation_process_id=777,
        )
        assert record["status"] == "FAIL"
        assert any("same process id" in r for r in record["reasons"])


def test_process_restart_requires_creation_process():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "b"
        _write_phase(phase, TRACE_RESTART, session="session-9", process_id=900)
        record = evaluate_c2(str(phase), phase=PROCESS_RESTART, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("creation_process_id is required" in r for r in record["reasons"])


def test_process_restart_rejects_missing_process_id():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "b"
        _write_phase(phase, TRACE_RESTART, session="session-9", process_id=0)
        record = evaluate_c2(
            str(phase), phase=PROCESS_RESTART, expected_path=PART_PATH,
            creation_process_id=1111,
        )
        assert record["status"] == "FAIL"
        assert any("usable process_id" in r for r in record["reasons"])


def test_unknown_phase_is_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        try:
            evaluate_c2(tmp, phase="C2_document")
            raise AssertionError("unknown phase must raise")
        except ValueError:
            pass


def test_read_observation_process_id():
    with tempfile.TemporaryDirectory() as tmp:
        assert read_observation_process_id(tmp) is None
        Path(tmp, "C2_observe.json").write_text(
            json.dumps({"process_id": 4321}), encoding="utf-8"
        )
        assert read_observation_process_id(tmp) == 4321
        Path(tmp, "C2_observe.json").write_text(
            json.dumps({"process_id": None}), encoding="utf-8"
        )
        assert read_observation_process_id(tmp) is None


def test_driver_never_promotes_without_a_real_run():
    """The driver must not invent a PASS when the macro did not do the work."""
    calls = []

    def fake_runner(**kwargs):
        calls.append(kwargs)
        # Simulate a macro that started but did nothing: no trace written.
        return {"status": "success", "runtime_view_present": True}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        result = run_c2(str(root), "Pkg", runner=fake_runner)
        assert result["checks"][DOCUMENT_RESTORE]["status"] == "NOT_EVALUATED"
        assert result["checks"][PROCESS_RESTART]["status"] == "NOT_EVALUATED"
        assert result["proves_framework_e5"] is False
        # Phase A ran; Phase B was skipped because no CATPart was saved.
        assert len(calls) == 1
        assert result["phase_b_run"]["status"] == "skipped"
        assert result["checks"][PROCESS_RESTART]["reasons"] == [
            "phase A did not save a CATPart"
        ]


def test_driver_cleans_stale_phase_directory():
    """A stale observation from an earlier run must not be reused."""
    def fake_runner(**kwargs):
        return {"status": "success"}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stale = root / "C2_phase_document"
        stale.mkdir()
        (stale / "C2_observe.json").write_text(
            json.dumps({"status": "OBSERVED", "session_id": "old",
                        "observed": GOOD_OBSERVED, "document_path": PART_PATH}),
            encoding="utf-8",
        )
        (stale / "c2_macro_trace.txt").write_text(TRACE_DOCUMENT, encoding="utf-8")

        result = run_c2(str(root), "Pkg", runner=fake_runner)
        # The stale files were deleted before the phase ran, so the evaluator
        # sees nothing and cannot report a PASS.
        assert result["checks"][DOCUMENT_RESTORE]["status"] == "NOT_EVALUATED"


def main():
    tests = [
        test_parse_trace_keeps_arguments,
        test_document_restore_passes_with_full_trace,
        test_document_restore_requires_close_and_reopen,
        test_document_restore_fails_on_tree_mismatch,
        test_document_restore_fails_when_observer_saw_no_part,
        test_document_restore_fails_on_wrong_path,
        test_document_restore_fails_on_over_escaped_path,
        test_process_restart_needs_a_different_process,
        test_process_restart_ignores_session_string,
        test_process_restart_requires_creation_process,
        test_process_restart_rejects_missing_process_id,
        test_unknown_phase_is_rejected,
        test_read_observation_process_id,
        test_driver_never_promotes_without_a_real_run,
        test_driver_cleans_stale_phase_directory,
    ]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print(f"C2 evidence: {len(tests)}/{len(tests)} tests passed.")
    return True


if __name__ == "__main__":
    if not main():
        sys.exit(1)
