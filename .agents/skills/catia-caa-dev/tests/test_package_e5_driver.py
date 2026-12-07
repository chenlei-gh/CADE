#!/usr/bin/env python3
"""Tests for the Framework E5 driver.

Intentionally not registered in ``test_master.SUITES``. These tests use a
fake runner that fabricates phase files, so nothing here starts CATIA, and a
PASS below is not Framework E5 for any package. What the tests pin down:

- the two generation flags come from a generation record, not from the caller;
- a dry run, another package, or a direct writer record cannot be promoted;
- all eleven records are written, and the manifest carries no verdict;
- the re-evaluation path agrees with the phase drivers on the same files.
"""

from pathlib import Path
import json
import sys
import tempfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from package_c2_driver import (  # noqa: E402
    PHASE_A_DIRNAME,
    PHASE_B_DIRNAME,
    SAVED_PART_NAME as C2_PART,
)
from package_c3_driver import (  # noqa: E402
    COPY_A_NAME,
    COPY_B_NAME,
    SAVED_PART_NAME as C3_PART,
)
from package_e5_driver import (  # noqa: E402
    MANIFEST_FILE,
    SCORE_FILE,
    collect_c2_checks,
    collect_c3_checks,
    evidence_root,
    generation_flags,
    reevaluate_framework_e5,
    run_framework_e5,
)
from package_c2_driver import run_c2  # noqa: E402
from package_c3_driver import run_c3  # noqa: E402
from form_feature_verifier import FRAMEWORK_E5_CHECKS  # noqa: E402

GOOD_OBSERVED = {
    "partbody_feature_count": 1,
    "part_root_tool_count": 1,
    "feature_in_named_partbody": True,
    "tool_under_part_root": True,
    "tool_inside_partbody": False,
    "feature_at_part_root": False,
}


def _write_json(root: Path, name: str, payload: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _trace(phase: Path, lines) -> None:
    phase.mkdir(parents=True, exist_ok=True)
    (phase / "c2_macro_trace.txt").write_text("\n".join(lines), encoding="utf-8")
    (phase / "c3_macro_trace.txt").write_text("\n".join(lines), encoding="utf-8")


def _good_record(package_name="Pkg"):
    """The shape generate_custom_tool(mount_mode="package") returns."""
    return {
        "ok": True,
        "mount_mode": "package",
        "package_name": package_name,
        "generated_by_cade": True,
        "mount_mode_registered": True,
        "dry_run": False,
    }


def make_fake_runner(*, found_b=True, process_a=1000, process_b=2000):
    """A runner that fabricates every phase's files as the macros would."""

    def fake_runner(*, macro_path, workspace_path, timeout):
        ws = Path(workspace_path)
        phase = Path(macro_path).parent
        text = Path(macro_path).read_text(encoding="ascii")

        if "phase=document_restore" in text:
            part = ws / C2_PART
            part.write_bytes(b"CATPart")
            _trace(phase, [
                "STAGE=PROCESS_START phase=document_restore",
                "STAGE=PART_CREATED",
                "STAGE=CREATE_CMD_STARTED",
                f"STAGE=SAVE_AS_OK {part}",
                "STAGE=DOC_CLOSED",
                f"STAGE=DOC_REOPENED {part}",
                "STAGE=OBSERVE_CMD_STARTED",
            ])
            observed = {"document_count": 1, **GOOD_OBSERVED}
            _write_json(phase, "C1_coexist.json", {
                "status": "OBSERVED", "observed": observed,
            })
            _write_json(phase, "C2_observe.json", {
                "status": "OBSERVED",
                "session_id": "s-a",
                "process_id": process_a,
                "document_path": str(part),
                "observed": GOOD_OBSERVED,
            })
        elif "phase=process_restart" in text:
            part = ws / C2_PART
            _trace(phase, [
                "STAGE=PROCESS_START phase=process_restart",
                f"STAGE=DOC_OPENED {part}",
                "STAGE=OBSERVE_CMD_STARTED",
            ])
            _write_json(phase, "C2_observe.json", {
                "status": "OBSERVED",
                "session_id": "s-b",
                "process_id": process_b,
                "document_path": str(part),
                "observed": GOOD_OBSERVED,
            })
        elif "phase=create" in text:
            part = ws / C3_PART
            part.write_bytes(b"CATPart")
            _trace(phase, [
                "STAGE=PROCESS_START phase=create",
                "STAGE=PART_CREATED",
                "STAGE=CREATE_CMD_STARTED",
                f"STAGE=SAVE_AS_OK {part}",
            ])
        elif "phase=inspect" in text:
            part = ws / C3_PART
            _trace(phase, [
                "STAGE=PROCESS_START phase=inspect",
                f"STAGE=DOC_OPENED {part}",
                "STAGE=INSPECT_CMD_STARTED",
            ])
            _write_json(phase, "C3_inspect.json", {
                "status": "OBSERVED",
                "document_path": str(part),
                "identify": {
                    "found_a": True, "found_b": found_b,
                    "type_a": "PkgA", "type_b": "PkgB" if found_b else "",
                },
                "path": {
                    "path_a_reaches_object": True,
                    "path_b_reaches_object": True,
                    "path_a_depth": 3,
                    "path_b_depth": 2,
                },
            })
        elif "phase=modify_a" in text or "phase=modify_b" in text:
            part = ws / C3_PART
            target = "A" if "phase=modify_a" in text else "B"
            _trace(phase, [
                f"STAGE=PROCESS_START phase=modify_{target.lower()}",
                f"STAGE=DOC_OPENED {part}",
                "STAGE=MODIFY_CMD_STARTED",
            ])
            if target == "A":
                kind, d, i = "double", (10.0, 17.5, 17.5), (0, 0, 0)
            else:
                kind, d, i = "int", (0.0, 0.0, 0.0), (1, 4, 4)
            _write_json(phase, "C3_modify.json", {
                "status": "OBSERVED",
                "target": target,
                "value_kind": kind,
                "document_path": str(part),
                "result": {
                    "target_found": True,
                    "readable_before": True,
                    "write_ok": True,
                    "readable_after": True,
                    "before_double": d[0], "written_double": d[1], "after_double": d[2],
                    "before_int": i[0], "written_int": i[1], "after_int": i[2],
                },
            })
        elif "phase=delete_b" in text or "phase=delete_a" in text:
            target = "B" if "phase=delete_b" in text else "A"
            own = ws / (COPY_B_NAME if target == "B" else COPY_A_NAME)
            _trace(phase, [
                f"STAGE=PROCESS_START phase=delete_{target.lower()}",
                f"STAGE=DOC_OPENED {own}",
                "STAGE=DELETE_CMD_STARTED",
            ])
            _write_json(phase, "C3_delete.json", {
                "status": "OBSERVED",
                "target": target,
                "document_path": str(own),
                "result": {
                    "target_found": True,
                    "remove_called": True,
                    "before_a": 1, "before_b": 1,
                    "after_a": 0 if target == "A" else 1,
                    "after_b": 0 if target == "B" else 1,
                },
            })
        return {"status": "success"}

    return fake_runner


# --- generation flags ------------------------------------------------------

def test_flags_are_false_without_a_record():
    generated, registered, problems = generation_flags(None, "Pkg")
    assert generated is False and registered is False
    assert any("no generation record" in p for p in problems)


def test_flags_read_from_the_record():
    generated, registered, problems = generation_flags(_good_record(), "Pkg")
    assert generated is True and registered is True and problems == []


def test_flags_reject_another_package_and_mode():
    _, _, problems = generation_flags(_good_record("Other"), "Pkg")
    assert any("not 'Pkg'" in p for p in problems)

    record = _good_record()
    record["mount_mode"] = "partbody"
    generated, registered, problems = generation_flags(record, "Pkg")
    assert generated is False and registered is False
    assert any("mount_mode is 'partbody'" in p for p in problems)


def test_flags_reject_a_dry_run():
    """generate_custom_tool(dry_run=True) reports generated_by_cade but writes nothing."""
    record = _good_record()
    record["dry_run"] = True
    generated, registered, problems = generation_flags(record, "Pkg")
    assert generated is False and registered is False
    assert any("dry run" in p for p in problems)


def test_flags_keep_a_direct_writer_record_unregistered():
    """write_package reports generated_by_cade but mount_mode_registered false."""
    record = _good_record()
    record["mount_mode_registered"] = False
    generated, registered, problems = generation_flags(record, "Pkg")
    assert generated is False and registered is False
    assert any("write_package" in p for p in problems)


# --- run mode --------------------------------------------------------------

def test_run_scores_pass_from_a_record_and_eleven_passes():
    with tempfile.TemporaryDirectory() as tmp:
        result = run_framework_e5(
            str(tmp), "Pkg",
            generation_record=_good_record(), runner=make_fake_runner(),
        )
        assert set(result["checks"]) == set(FRAMEWORK_E5_CHECKS)
        assert all(c["status"] == "PASS" for c in result["checks"].values()), {
            k: v["reasons"] for k, v in result["checks"].items()
        }
        assert result["framework_e5"]["framework_e5"] == "PASS"
        assert result["framework_e5"]["proves_runtime"] is False
        assert result["proves_runtime"] is False
        # A fake runner produced these records. The result says so.
        assert result["runner_injected"] is True
        assert result["mode"] == "run"

        root = evidence_root(str(tmp), "Pkg")
        assert (root / MANIFEST_FILE).is_file()
        assert (root / SCORE_FILE).is_file()
        for check_id in FRAMEWORK_E5_CHECKS:
            on_disk = json.loads((root / f"{check_id}.json").read_text(encoding="utf-8"))
            assert on_disk == result["checks"][check_id]


def test_run_stays_not_evaluated_without_a_record():
    """Eleven PASS records with no generation record are worth NOT_EVALUATED."""
    with tempfile.TemporaryDirectory() as tmp:
        result = run_framework_e5(
            str(tmp), "Pkg", runner=make_fake_runner(),
        )
        assert all(c["status"] == "PASS" for c in result["checks"].values())
        assert result["framework_e5"]["framework_e5"] == "NOT_EVALUATED"
        assert result["generation_record_problems"] == [
            "no generation record supplied: the flags cannot be read, and a "
            "caller's word is not accepted in their place"
        ]
        assert result["framework_e5"]["reasons"][-1].startswith(
            "generated_by_cade and mount_mode_registered must both be true"
        )


def test_one_failed_check_fails_the_framework():
    with tempfile.TemporaryDirectory() as tmp:
        result = run_framework_e5(
            str(tmp), "Pkg",
            generation_record=_good_record(),
            runner=make_fake_runner(found_b=False),
        )
        assert result["checks"]["C3_identify_b"]["status"] == "FAIL"
        assert result["framework_e5"]["framework_e5"] == "FAIL"
        # B not found also leaves the path to B unreachable; both are listed.
        failed = result["framework_e5"]["reasons"][0]
        assert failed.startswith("failed: ")
        assert set(failed.removeprefix("failed: ").split(", ")) == {
            "C3_identify_b", "C3_path_b"
        }


def test_same_process_restart_is_not_evaluated_or_pass():
    """A phase B that reuses phase A's process id must not pass the restart check."""
    with tempfile.TemporaryDirectory() as tmp:
        result = run_framework_e5(
            str(tmp), "Pkg",
            generation_record=_good_record(),
            runner=make_fake_runner(process_a=7, process_b=7),
        )
        assert result["checks"]["C2_process_restart"]["status"] == "FAIL"
        assert result["framework_e5"]["framework_e5"] == "FAIL"


def test_nothing_ran_leaves_every_check_not_evaluated():
    def idle_runner(**kwargs):
        return {"status": "success"}

    with tempfile.TemporaryDirectory() as tmp:
        result = run_framework_e5(
            str(tmp), "Pkg",
            generation_record=_good_record(), runner=idle_runner,
        )
        assert len(result["checks"]) == 11
        assert all(c["status"] == "NOT_EVALUATED" for c in result["checks"].values())
        assert result["framework_e5"]["framework_e5"] == "NOT_EVALUATED"


def test_manifest_registers_files_but_no_verdict():
    with tempfile.TemporaryDirectory() as tmp:
        run_framework_e5(
            str(tmp), "Pkg",
            generation_record=_good_record(), runner=make_fake_runner(),
        )
        manifest = json.loads(
            (evidence_root(str(tmp), "Pkg") / MANIFEST_FILE).read_text(encoding="utf-8")
        )
        assert manifest["schema_kind"] == "ab_coexistence_manifest"
        assert manifest["certification_scope"] == "framework_e5"
        assert manifest["generated_by_cade"] is True
        assert len(manifest["checks"]) == 11
        assert {entry["file"] for entry in manifest["checks"]} == {
            f"{check_id}.json" for check_id in FRAMEWORK_E5_CHECKS
        }
        # The two deletions name different copies.
        copies = {
            entry["check_id"]: entry["document_copy"]
            for entry in manifest["checks"]
            if entry["check_id"].startswith("C3_delete_")
        }
        assert copies["C3_delete_b"] != copies["C3_delete_a"]
        # No verdict anywhere in the manifest.
        assert "status" not in manifest
        assert "framework_e5" not in manifest
        for entry in manifest["checks"]:
            assert "status" not in entry


def test_missing_workspace_is_rejected():
    try:
        run_framework_e5("D:/no/such/dir", "Pkg", runner=make_fake_runner())
        raise AssertionError("missing workspace must raise")
    except ValueError:
        pass


# --- reevaluate mode and agreement with the phase drivers ------------------

def test_reevaluate_agrees_with_the_drivers_and_launches_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        result = run_framework_e5(
            str(tmp), "Pkg",
            generation_record=_good_record(), runner=make_fake_runner(),
        )
        assert result["framework_e5"]["framework_e5"] == "PASS"

        # Nothing is launched here; the directories above are only re-read.
        again = reevaluate_framework_e5(str(tmp), "Pkg", generation_record=_good_record())
        assert again["mode"] == "reevaluate"
        assert again["runner_injected"] is True
        assert again["framework_e5"]["framework_e5"] == "PASS"
        # Same files, same verdict as the run that produced them.
        assert again["checks"] == result["checks"]
        assert "runs" not in again


def test_collect_matches_the_phase_drivers_on_the_same_directories():
    """The re-evaluation path must judge exactly as run_c2 / run_c3 do."""
    with tempfile.TemporaryDirectory() as tmp:
        c2 = run_c2(str(tmp), "Pkg", runner=make_fake_runner())
        c3 = run_c3(str(tmp), "Pkg", runner=make_fake_runner())
        assert collect_c2_checks(str(tmp)) == c2["checks"]
        assert collect_c3_checks(str(tmp)) == c3["checks"]


def test_reevaluate_on_an_empty_workspace_is_all_not_evaluated():
    with tempfile.TemporaryDirectory() as tmp:
        result = reevaluate_framework_e5(str(tmp), "Pkg")
        assert len(result["checks"]) == 11
        assert all(c["status"] == "NOT_EVALUATED" for c in result["checks"].values())
        assert result["framework_e5"]["framework_e5"] == "NOT_EVALUATED"


def main():
    tests = [
        test_flags_are_false_without_a_record,
        test_flags_read_from_the_record,
        test_flags_reject_another_package_and_mode,
        test_flags_reject_a_dry_run,
        test_flags_keep_a_direct_writer_record_unregistered,
        test_run_scores_pass_from_a_record_and_eleven_passes,
        test_run_stays_not_evaluated_without_a_record,
        test_one_failed_check_fails_the_framework,
        test_same_process_restart_is_not_evaluated_or_pass,
        test_nothing_ran_leaves_every_check_not_evaluated,
        test_manifest_registers_files_but_no_verdict,
        test_missing_workspace_is_rejected,
        test_reevaluate_agrees_with_the_drivers_and_launches_nothing,
        test_collect_matches_the_phase_drivers_on_the_same_directories,
        test_reevaluate_on_an_empty_workspace_is_all_not_evaluated,
    ]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print(f"E5 driver: {len(tests)}/{len(tests)} tests passed.")
    return True


if __name__ == "__main__":
    if not main():
        sys.exit(1)
