#!/usr/bin/env python3
"""Tests for C3 evidence evaluation and the six-phase driver.

Intentionally not registered in ``test_master.SUITES``. These tests use a
fake runner, so nothing here starts CATIA, and passing them is not runtime
evidence for any of the eight C3 checks.
"""

from pathlib import Path
import json
import sys
import tempfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from package_c3_driver import (  # noqa: E402
    COPY_A_NAME,
    COPY_B_NAME,
    SAVED_PART_NAME,
    run_c3,
)
from package_c3_evidence import (  # noqa: E402
    DELETE_A,
    DELETE_B,
    IDENTIFY_A,
    IDENTIFY_B,
    MODIFY_A,
    MODIFY_B,
    PATH_A,
    PATH_B,
    evaluate_c3,
    parse_trace,
)

PART_PATH = r"D:\ws\C3CoexistBase.CATPart"
COPY_B_PATH = r"D:\ws\C3CopyDeleteB.CATPart"
COPY_A_PATH = r"D:\ws\C3CopyDeleteA.CATPart"

TRACE_INSPECT = "\n".join([
    "STAGE=PROCESS_START phase=inspect",
    f"STAGE=DOC_OPENED {PART_PATH}",
    "STAGE=INSPECT_CMD_STARTED",
])

TRACE_MODIFY = "\n".join([
    "STAGE=PROCESS_START phase=modify_a",
    f"STAGE=DOC_OPENED {PART_PATH}",
    "STAGE=MODIFY_CMD_STARTED",
])

TRACE_DELETE_B = "\n".join([
    "STAGE=PROCESS_START phase=delete_b",
    f"STAGE=DOC_OPENED {COPY_B_PATH}",
    "STAGE=DELETE_CMD_STARTED",
])


def _write_json(root: Path, name: str, payload: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _write_inspect(root: Path, *, trace: str = TRACE_INSPECT,
                   found_a: bool = True, found_b: bool = True,
                   type_a: str = "AuditPkgA", type_b: str = "AuditPkgB",
                   path_a: bool = True, path_b: bool = True,
                   depth_a: int = 3, depth_b: int = 2,
                   status: str = "OBSERVED", document_path: str = PART_PATH):
    root.mkdir(parents=True, exist_ok=True)
    (root / "c3_macro_trace.txt").write_text(trace, encoding="utf-8")
    _write_json(root, "C3_inspect.json", {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_inspect",
        "status": status,
        "document_path": document_path,
        "identify": {
            "found_a": found_a,
            "found_b": found_b,
            "type_a": type_a,
            "type_b": type_b,
        },
        "path": {
            "path_a_reaches_object": path_a,
            "path_b_reaches_object": path_b,
            "path_a_depth": depth_a,
            "path_b_depth": depth_b,
        },
    })


def _write_modify(root: Path, *, target: str = "A", kind: str = "double",
                  before=10.0, written=17.5, after=17.5,
                  trace: str = TRACE_MODIFY, status: str = "OBSERVED",
                  document_path: str = PART_PATH,
                  target_found: bool = True, readable_before: bool = True,
                  write_ok: bool = True, readable_after: bool = True):
    root.mkdir(parents=True, exist_ok=True)
    (root / "c3_macro_trace.txt").write_text(trace, encoding="utf-8")
    result = {
        "target_found": target_found,
        "readable_before": readable_before,
        "write_ok": write_ok,
        "readable_after": readable_after,
        "before_double": before if kind == "double" else 0.0,
        "written_double": written if kind == "double" else 0.0,
        "after_double": after if kind == "double" else 0.0,
        "before_int": before if kind == "int" else 0,
        "written_int": written if kind == "int" else 0,
        "after_int": after if kind == "int" else 0,
    }
    _write_json(root, "C3_modify.json", {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_modify",
        "status": status,
        "target": target,
        "value_kind": kind,
        "document_path": document_path,
        "result": result,
    })


def _write_delete(root: Path, *, target: str = "B",
                  document_path: str = COPY_B_PATH,
                  trace: str = TRACE_DELETE_B,
                  before_a: int = 1, before_b: int = 1,
                  after_a: int = 1, after_b: int = 0,
                  target_found: bool = True, status: str = "OBSERVED"):
    root.mkdir(parents=True, exist_ok=True)
    (root / "c3_macro_trace.txt").write_text(trace, encoding="utf-8")
    _write_json(root, "C3_delete.json", {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_delete",
        "status": status,
        "target": target,
        "document_path": document_path,
        "result": {
            "target_found": target_found,
            "remove_called": True,
            "before_a": before_a,
            "before_b": before_b,
            "after_a": after_a,
            "after_b": after_b,
        },
    })


def test_parse_trace_keeps_opened_path():
    events = parse_trace(TRACE_INSPECT)
    assert events[0]["event"] == "PROCESS_START"
    opened = [e for e in events if e["event"] == "DOC_OPENED"]
    assert opened and opened[0]["arg"] == PART_PATH


def test_identify_passes_when_types_differ():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "inspect"
        _write_inspect(phase)
        a = evaluate_c3(str(phase), check_id=IDENTIFY_A, expected_path=PART_PATH)
        b = evaluate_c3(str(phase), check_id=IDENTIFY_B, expected_path=PART_PATH)
        assert a["status"] == "PASS", a["reasons"]
        assert b["status"] == "PASS", b["reasons"]
        assert a["required_for_framework_e5"] is True


def test_identify_fails_when_types_are_the_same():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "inspect"
        _write_inspect(phase, type_b="AuditPkgA")
        a = evaluate_c3(str(phase), check_id=IDENTIFY_A, expected_path=PART_PATH)
        b = evaluate_c3(str(phase), check_id=IDENTIFY_B, expected_path=PART_PATH)
        assert a["status"] == "FAIL"
        assert b["status"] == "FAIL"
        assert any("same late type" in r for r in a["reasons"])
        assert any("same late type" in r for r in b["reasons"])


def test_identify_fails_when_one_object_is_missing():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "inspect"
        _write_inspect(phase, found_b=False, type_b="")
        a = evaluate_c3(str(phase), check_id=IDENTIFY_A, expected_path=PART_PATH)
        b = evaluate_c3(str(phase), check_id=IDENTIFY_B, expected_path=PART_PATH)
        assert a["status"] == "PASS", a["reasons"]
        assert b["status"] == "FAIL"
        assert any("B was not found" in r for r in b["reasons"])


def test_path_fails_when_endpoint_does_not_match():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "inspect"
        _write_inspect(phase, path_a=False)
        record = evaluate_c3(str(phase), check_id=PATH_A, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("does not end on the identified object" in r for r in record["reasons"])


def test_path_fails_without_depth():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "inspect"
        _write_inspect(phase, depth_b=0)
        record = evaluate_c3(str(phase), check_id=PATH_B, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("no depth" in r for r in record["reasons"])


def test_path_is_not_evaluated_without_the_command():
    partial = "\n".join([
        "STAGE=PROCESS_START phase=inspect",
        f"STAGE=DOC_OPENED {PART_PATH}",
    ])
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "inspect"
        _write_inspect(phase, trace=partial)
        record = evaluate_c3(str(phase), check_id=PATH_A, expected_path=PART_PATH)
        assert record["status"] == "NOT_EVALUATED"
        assert any("INSPECT_CMD_STARTED" in r for r in record["reasons"])


def test_modify_a_requires_three_distinct_round_trip_values():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "modify_a"
        _write_modify(phase)
        record = evaluate_c3(str(phase), check_id=MODIFY_A, expected_path=PART_PATH)
        assert record["status"] == "PASS", record["reasons"]
        assert record["observed"]["before"] == 10.0
        assert record["observed"]["written"] == 17.5
        assert record["observed"]["after"] == 17.5


def test_modify_fails_when_readback_differs_from_written():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "modify_a"
        _write_modify(phase, after=10.0)
        record = evaluate_c3(str(phase), check_id=MODIFY_A, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("does not equal written" in r for r in record["reasons"])


def test_modify_fails_when_written_equals_original():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "modify_b"
        trace = TRACE_MODIFY.replace("modify_a", "modify_b")
        _write_modify(phase, target="B", kind="int", before=1, written=1, after=1,
                      trace=trace)
        record = evaluate_c3(str(phase), check_id=MODIFY_B, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("equals the value read before" in r for r in record["reasons"])


def test_modify_b_passes_on_integer_round_trip():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "modify_b"
        trace = TRACE_MODIFY.replace("modify_a", "modify_b")
        _write_modify(phase, target="B", kind="int", before=1, written=4, after=4,
                      trace=trace)
        record = evaluate_c3(str(phase), check_id=MODIFY_B, expected_path=PART_PATH)
        assert record["status"] == "PASS", record["reasons"]


def test_modify_rejects_the_other_targets_record():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "modify_a"
        _write_modify(phase, target="B", kind="int", before=1, written=4, after=4)
        record = evaluate_c3(str(phase), check_id=MODIFY_A, expected_path=PART_PATH)
        assert record["status"] == "FAIL"
        assert any("record targets" in r for r in record["reasons"])


def test_delete_b_passes_only_on_its_own_copy():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "delete_b"
        _write_delete(phase)
        record = evaluate_c3(
            str(phase), check_id=DELETE_B, expected_path=COPY_B_PATH,
            other_copy_path=COPY_A_PATH,
        )
        assert record["status"] == "PASS", record["reasons"]
        assert record["observed"]["after_a"] == 1
        assert record["observed"]["after_b"] == 0


def test_delete_a_passes_only_on_its_own_copy():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "delete_a"
        trace = TRACE_DELETE_B.replace(COPY_B_PATH, COPY_A_PATH).replace(
            "delete_b", "delete_a"
        )
        _write_delete(
            phase, target="A", document_path=COPY_A_PATH, trace=trace,
            after_a=0, after_b=1,
        )
        record = evaluate_c3(
            str(phase), check_id=DELETE_A, expected_path=COPY_A_PATH,
            other_copy_path=COPY_B_PATH,
        )
        assert record["status"] == "PASS", record["reasons"]


def test_delete_fails_when_the_copies_are_contaminated():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "delete_b"
        _write_delete(phase, document_path=COPY_A_PATH)
        record = evaluate_c3(
            str(phase), check_id=DELETE_B, expected_path=COPY_B_PATH,
            other_copy_path=COPY_A_PATH,
        )
        assert record["status"] == "FAIL"
        assert any("other deletion's document copy" in r for r in record["reasons"])


def test_delete_fails_when_the_survivor_is_also_gone():
    with tempfile.TemporaryDirectory() as tmp:
        phase = Path(tmp) / "delete_b"
        _write_delete(phase, after_a=0, after_b=0)
        record = evaluate_c3(
            str(phase), check_id=DELETE_B, expected_path=COPY_B_PATH,
            other_copy_path=COPY_A_PATH,
        )
        assert record["status"] == "FAIL"
        assert any("after_a is 0, expected 1" in r for r in record["reasons"])


def test_unknown_check_is_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        try:
            evaluate_c3(tmp, check_id="C3_ui_select_a")
            raise AssertionError("unknown check must raise")
        except ValueError:
            pass


def test_driver_never_promotes_without_a_real_run():
    """A runner that writes nothing must not produce a PASS."""
    calls = []

    def fake_runner(**kwargs):
        calls.append(kwargs)
        return {"status": "success", "runtime_view_present": True}

    with tempfile.TemporaryDirectory() as tmp:
        result = run_c3(str(Path(tmp)), "Pkg", runner=fake_runner)
        assert result["proves_framework_e5"] is False
        assert len(calls) == 1
        assert set(result["checks"]) == {
            IDENTIFY_A, IDENTIFY_B, PATH_A, PATH_B,
            MODIFY_A, MODIFY_B, DELETE_B, DELETE_A,
        }
        assert all(c["status"] == "NOT_EVALUATED" for c in result["checks"].values())
        assert all(
            c["reasons"] == ["creation phase did not save a CATPart"]
            for c in result["checks"].values()
        )


def test_driver_keeps_deletions_on_independent_copies():
    """Each phase writes its own trace, and the two deletions never share a file."""
    calls = []

    def fake_runner(*, macro_path, workspace_path, timeout):
        calls.append(macro_path)
        phase = Path(macro_path).parent
        text = Path(macro_path).read_text(encoding="ascii")
        trace = phase / "c3_macro_trace.txt"
        if "phase=create" in text:
            part = Path(workspace_path) / SAVED_PART_NAME
            part.write_bytes(b"CATPart")
            trace.write_text(
                "\n".join([
                    "STAGE=PROCESS_START phase=create",
                    "STAGE=PART_CREATED",
                    "STAGE=CREATE_CMD_STARTED",
                    f"STAGE=SAVE_AS_OK {part}",
                ]),
                encoding="utf-8",
            )
        elif "phase=inspect" in text:
            part = Path(workspace_path) / SAVED_PART_NAME
            trace.write_text(
                "\n".join([
                    "STAGE=PROCESS_START phase=inspect",
                    f"STAGE=DOC_OPENED {part}",
                    "STAGE=INSPECT_CMD_STARTED",
                ]),
                encoding="utf-8",
            )
            _write_json(phase, "C3_inspect.json", {
                "status": "OBSERVED",
                "document_path": str(part),
                "identify": {
                    "found_a": True, "found_b": True,
                    "type_a": "PkgA", "type_b": "PkgB",
                },
                "path": {
                    "path_a_reaches_object": True,
                    "path_b_reaches_object": True,
                    "path_a_depth": 3,
                    "path_b_depth": 2,
                },
            })
        elif "phase=modify_a" in text or "phase=modify_b" in text:
            part = Path(workspace_path) / SAVED_PART_NAME
            target = "A" if "phase=modify_a" in text else "B"
            trace.write_text(
                "\n".join([
                    f"STAGE=PROCESS_START phase=modify_{target.lower()}",
                    f"STAGE=DOC_OPENED {part}",
                    "STAGE=MODIFY_CMD_STARTED",
                ]),
                encoding="utf-8",
            )
            if target == "A":
                values = ("double", 10.0, 17.5, 17.5, 0, 0, 0)
            else:
                values = ("int", 0.0, 0.0, 0.0, 1, 4, 4)
            _write_json(phase, "C3_modify.json", {
                "status": "OBSERVED",
                "target": target,
                "value_kind": values[0],
                "document_path": str(part),
                "result": {
                    "target_found": True,
                    "readable_before": True,
                    "write_ok": True,
                    "readable_after": True,
                    "before_double": values[1],
                    "written_double": values[2],
                    "after_double": values[3],
                    "before_int": values[4],
                    "written_int": values[5],
                    "after_int": values[6],
                },
            })
        elif "phase=delete_b" in text or "phase=delete_a" in text:
            target = "B" if "phase=delete_b" in text else "A"
            own = Path(workspace_path) / (COPY_B_NAME if target == "B" else COPY_A_NAME)
            trace.write_text(
                "\n".join([
                    f"STAGE=PROCESS_START phase=delete_{target.lower()}",
                    f"STAGE=DOC_OPENED {own}",
                    "STAGE=DELETE_CMD_STARTED",
                ]),
                encoding="utf-8",
            )
            _write_json(phase, "C3_delete.json", {
                "status": "OBSERVED",
                "target": target,
                "document_path": str(own),
                "result": {
                    "target_found": True,
                    "remove_called": True,
                    "before_a": 1,
                    "before_b": 1,
                    "after_a": 0 if target == "A" else 1,
                    "after_b": 0 if target == "B" else 1,
                },
            })
        return {"status": "success"}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        result = run_c3(str(root), "Pkg", runner=fake_runner)
        assert len(calls) == 6
        assert all(c["status"] == "PASS" for c in result["checks"].values()), {
            name: c["reasons"] for name, c in result["checks"].items()
        }
        assert result["proves_framework_e5"] is False
        assert (root / COPY_B_NAME).is_file()
        assert (root / COPY_A_NAME).is_file()
        assert (root / COPY_B_NAME).read_bytes() == (root / SAVED_PART_NAME).read_bytes()
        # The two deletion phases named different files.
        assert result["checks"][DELETE_B]["document_copy"] != result["checks"][DELETE_A]["document_copy"]


def test_driver_discards_a_stale_inspect_record():
    """A previous inspect record must not survive into the next inspect phase."""
    def fake_runner(*, macro_path, workspace_path, timeout):
        text = Path(macro_path).read_text(encoding="ascii")
        if "phase=create" in text:
            (Path(workspace_path) / SAVED_PART_NAME).write_bytes(b"CATPart")
        # Inspect and later phases write nothing. The fresh directory must
        # therefore contain no record the evaluator could promote.
        return {"status": "success"}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stale = root / "C3_phase_inspect"
        _write_inspect(stale, document_path=str(root / SAVED_PART_NAME))
        result = run_c3(str(root), "Pkg", runner=fake_runner)
        assert result["checks"][IDENTIFY_A]["status"] == "NOT_EVALUATED"
        assert not (stale / "C3_inspect.json").exists()


def main():
    tests = [
        test_parse_trace_keeps_opened_path,
        test_identify_passes_when_types_differ,
        test_identify_fails_when_types_are_the_same,
        test_identify_fails_when_one_object_is_missing,
        test_path_fails_when_endpoint_does_not_match,
        test_path_fails_without_depth,
        test_path_is_not_evaluated_without_the_command,
        test_modify_a_requires_three_distinct_round_trip_values,
        test_modify_fails_when_readback_differs_from_written,
        test_modify_fails_when_written_equals_original,
        test_modify_b_passes_on_integer_round_trip,
        test_modify_rejects_the_other_targets_record,
        test_delete_b_passes_only_on_its_own_copy,
        test_delete_a_passes_only_on_its_own_copy,
        test_delete_fails_when_the_copies_are_contaminated,
        test_delete_fails_when_the_survivor_is_also_gone,
        test_unknown_check_is_rejected,
        test_driver_never_promotes_without_a_real_run,
        test_driver_keeps_deletions_on_independent_copies,
        test_driver_discards_a_stale_inspect_record,
    ]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print(f"C3 evidence: {len(tests)}/{len(tests)} tests passed.")
    return True


if __name__ == "__main__":
    if not main():
        sys.exit(1)
