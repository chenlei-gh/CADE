#!/usr/bin/env python3
"""
Kernel Routing & Behavioral Tests for MFF / Dual-Mode Mounting
==============================================================
Tests end-to-end integration across Kernel(DEVELOP / ANALYZE / REPAIR),
RequirementsClarifier, Intent Planner, FormFeatureDeveloper, ToolObjectDeveloper,
MountSelector, and FormFeatureVerifier.
"""

from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from utils import ensure_utf8_stdio  # noqa: E402
ensure_utf8_stdio()

from kernel import Kernel, KernelMode  # noqa: E402
from form_feature_verifier import (  # noqa: E402
    FRAMEWORK_E5_CHECKS,
    evaluate_coexistence,
    evaluate_framework_e5,
)


total = passed = 0


def test(name, fn):
    global total, passed
    total += 1
    try:
        fn()
        passed += 1
        print(f"  PASS: {name}")
    except Exception as e:
        print(f"  FAIL: {name} - {e}")
        import traceback
        traceback.print_exc()


def test_develop_form_feature_and_no_build_hijack():
    with tempfile.TemporaryDirectory() as tmpdir:
        k = Kernel(workspace_root=tmpdir)
        # Contains CATIBuild, BuildShape, CATBoolRemoval — must NOT be hijacked by _handle_build_run
        res = k.execute(
            KernelMode.DEVELOP,
            "develop form feature CAABoolDemo in CAABoolMod framework CAABoolFw with CATIBuild BuildShape CATBoolRemoval",
            preview=True,
        )
        assert res["status"] == "preview", f"Unexpected status: {res}"
        cs = res["changeset"]
        assert cs["action"] == "DevelopFormFeature"
        assert res["mount_mode"] == "partbody"
        created = cs["created"]
        created_paths = list(created.keys())
        assert any("CAABoolDemoBuild.cpp" in p for p in created_paths)
        assert any("CAABoolDemoBuildShape.cpp" in p for p in created_paths)
        build_cpp = next(content for p, content in created.items() if "CAABoolDemoBuild.cpp" in p)
        assert "CATBoolRemoval" in build_cpp
        # Must not write anything to disk in preview mode
        assert list(Path(tmpdir).iterdir()) == []


def test_develop_tool_object_and_negative_isolation():
    with tempfile.TemporaryDirectory() as tmpdir:
        k = Kernel(workspace_root=tmpdir)
        res = k.execute(
            KernelMode.DEVELOP,
            "develop tool object CADEConfigTool in CADEConfigMod framework CADEConfigFw MechanicalElement",
            preview=True,
        )
        assert res["status"] == "preview", f"Unexpected status: {res}"
        cs = res["changeset"]
        assert cs["action"] == "DevelopToolObject"
        assert res["mount_mode"] == "part"
        assert res["super_type"] == "MechanicalElement@MechMod.feat"
        created = cs["created"]
        created_paths = list(created.keys())
        assert any("CADEConfigToolNavigate.cpp" in p for p in created_paths)
        assert not any("Build.cpp" in p for p in created_paths)
        imake = next(content for p, content in created.items() if p.endswith("Imakefile.mk"))
        assert "TopologicalOperators" not in imake
        assert "GeometricObjects" not in imake


def test_develop_custom_tool_clarification_and_explicit_modes():
    with tempfile.TemporaryDirectory() as tmpdir:
        k = Kernel(workspace_root=tmpdir)

        # 1. Missing mount_mode must return needs_clarification (never guess)
        r_missing = k.execute(KernelMode.DEVELOP, "develop custom tool CADENoMode", preview=True)
        assert r_missing["status"] == "needs_clarification", f"Expected needs_clarification, got {r_missing}"
        question_ids = [q.get("id") for q in r_missing.get("questions", [])]
        assert "mount_mode" in question_ids, f"Expected mount_mode in questions: {r_missing}"

        # 2. Explicit mount_mode=partbody
        r_a = k.execute(
            KernelMode.DEVELOP,
            "develop custom tool CADECustomA with mount_mode=partbody in CAAMixMod framework CAAMixFw",
            preview=True,
        )
        assert r_a["status"] == "preview", f"Unexpected status: {r_a}"
        assert r_a["changeset"]["action"] == "DevelopCustomTool"
        assert r_a["mount_mode"] == "partbody"
        assert "CATIBuild" in r_a.get("interfaces", [])

        # 3. Explicit mount_mode=part
        r_b = k.execute(
            KernelMode.DEVELOP,
            "develop custom tool CADECustomB with mount_mode=part in CAAMixBMod framework CAAMixFw",
            preview=True,
        )
        assert r_b["status"] == "preview", f"Unexpected status: {r_b}"
        assert r_b["changeset"]["action"] == "DevelopCustomTool"
        assert r_b["mount_mode"] == "part"
        assert "CATINavigateObject" in r_b.get("interfaces", [])
        assert "CATIBuild" not in r_b.get("interfaces", [])

        # mount_mode=package contains the characters mount_mode=part. The
        # explicit token must win, and the package must not be guessed.
        r_pkg = k.execute(
            KernelMode.DEVELOP,
            "develop custom tool EntryPkg with mount_mode=package",
            preview=True,
        )
        assert r_pkg["status"] == "preview", f"Unexpected status: {r_pkg}"
        assert r_pkg["mount_mode"] == "package"
        assert r_pkg["framework_name"] == "EntryPkgFw.edu"
        assert r_pkg.get("framework_e5") == "NOT_EVALUATED"
        assert r_pkg.get("proves_runtime") is False

        r_probe = k.execute(
            KernelMode.DEVELOP,
            "develop custom tool EntryPkg with mount_mode=package include_probe=true",
            preview=True,
        )
        assert r_probe["status"] == "error", f"package probe must be rejected: {r_probe}"


def test_preview_vs_apply_and_probe_generation():
    with tempfile.TemporaryDirectory() as tmpdir:
        k = Kernel(workspace_root=tmpdir)

        # Preview writes zero files
        r_prev = k.execute(
            KernelMode.DEVELOP,
            "develop form feature ProbeFeat in ProbeMod framework ProbeFw include_probe=true",
            preview=True,
        )
        assert r_prev["status"] == "preview"
        assert list(Path(tmpdir).iterdir()) == []
        assert any("ProbeFeatProbe.cpp" in p for p in r_prev["changeset"]["created"].keys())

        # Non-preview writes real files & returns rollback_id
        r_apply = k.execute(
            KernelMode.DEVELOP,
            "develop form feature ProbeFeat in ProbeMod framework ProbeFw include_probe=true",
            preview=False,
        )
        assert r_apply["status"] == "ok", f"Apply failed: {r_apply}"
        assert r_apply.get("rollback_id"), "Expected rollback_id after apply"
        fw_dir = Path(tmpdir) / "ProbeFw.edu"
        assert (fw_dir / "ProbeMod.m" / "src" / "ProbeFeatProbe.cpp").is_file()
        assert (fw_dir / "CNext" / "resources" / "graphic" / "ProbeFeatCatalog.osm").is_file()
        assert (fw_dir / "CNext" / "code" / "dictionary" / "ProbeFw.edu.dico").is_file()


def test_analyze_verify_form_feature_routing():
    with tempfile.TemporaryDirectory() as tmpdir:
        probe_path = Path(tmpdir) / "probe.json"
        probe_payload = {
            "mode_a_form_feature": {
                "T1_tree_node": {"status": "PASS", "details": "ok"},
                "T2_in_partbody": {"status": "PASS", "details": "ok"},
                "T3_input_output": {"status": "PASS", "details": "ok"},
                "T4_build_dispatch": {"status": "PASS", "details": "ok"},
                "T5_real_topology": {"status": "PASS", "details": "ok"},
                "T6_history_chain": {"status": "PASS", "details": "ok"},
                "T7_param_update": {"status": "PASS", "details": "ok"},
                "T8_persist_restore": {"status": "PASS", "details": "ok"},
                "T9_downstream_consume": {"status": "PASS", "details": "ok"},
            }
        }
        probe_path.write_text(json.dumps(probe_payload), encoding="utf-8")

        k = Kernel(workspace_root=tmpdir)

        # Without probe -> NOT_EVALUATED (ok=False)
        r_empty = k.execute(KernelMode.ANALYZE, "verify form feature mount_mode=partbody")
        assert r_empty["status"] == "ok"
        assert r_empty["ok"] is False
        assert r_empty["mode_a"]["overall_status"] == "NOT_EVALUATED"

        # With probe file & build_passed=true -> PASS (ok=True)
        r_pass = k.execute(
            KernelMode.ANALYZE,
            f'verify form feature mount_mode=partbody build_passed=true probe_file="{probe_path}"',
        )
        assert r_pass["status"] == "ok"
        assert r_pass["ok"] is True, f"Expected ok=True, got: {r_pass}"
        assert r_pass["mode_a"]["overall_status"] == "PASS"
        assert r_pass["mode_a"]["max_evidence_level"] == "E5"

        # Tool object verification phrasing -> mount_mode=part
        r_b = k.execute(KernelMode.ANALYZE, "verify tool object b1-b2")
        assert r_b["status"] == "ok"
        assert r_b["mount_mode"] == "part"
        assert r_b["mode_b"] is not None
        assert r_b.get("mode_a") is None


def test_regression_protections():
    with tempfile.TemporaryDirectory() as tmpdir:
        k = Kernel(workspace_root=tmpdir)

        # 1. Existing CreateFeature (CN & EN) must remain CreateFeature, NOT DevelopFormFeature
        plan_cn = k._build_develop_plan("创建特征 CustomHoleFeature 包含参数定义")
        assert plan_cn is not None and plan_cn["intent"]["type"] == "CreateFeature"
        r_cn = k.execute(
            KernelMode.DEVELOP,
            "创建特征 CustomHoleFeature 包含参数定义",
            preview=True,
        )
        # "包含参数定义" triggers MultiIntentDecomposer; verify sub-result 0 stays create_feature
        cn_cap = r_cn.get("capability") or (
            r_cn.get("results", [{}])[0].get("data", {}).get("capability")
            if r_cn.get("multi_intent")
            else None
        )
        assert cn_cap == "create_feature", f"Unexpected CN CreateFeature result: {r_cn}"

        plan_en = k._build_develop_plan("create feature TestFeat in TestModule")
        assert plan_en is not None and plan_en["intent"]["type"] == "CreateFeature"
        r_en = k.execute(
            KernelMode.DEVELOP,
            "create feature TestFeat in TestModule",
            preview=True,
        )
        assert r_en.get("capability") == "create_feature", f"Unexpected EN CreateFeature result: {r_en}"

        # 2. Native investigation routing must remain intact
        r_native = k.execute(KernelMode.ANALYZE, "verify native command vtable")
        assert r_native.get("query_type") == "native_investigation_advisory"

        # 3. Workspace diagnostics routing must remain intact
        r_diag = k.execute(KernelMode.ANALYZE, "verify workspace diagnostics")
        assert "diagnostics" in r_diag.get("data", {})

        # 4. Incremental build routing must still trigger _handle_build_run
        r_build_prev = k.execute(KernelMode.DEVELOP, "incremental build", preview=True)
        assert r_build_prev.get("status") == "pending_execution"
        assert r_build_prev.get("data", {}).get("execute_plan", {}).get("action") == "build"

        with ExitStack() as mocks:
            mocks.enter_context(patch("build.incremental_build", return_value={"status": "success", "message": "mocked"}))
            r_build = k.execute(KernelMode.DEVELOP, "incremental build", preview=False)
            assert r_build.get("status") in ("ok", "success"), f"Unexpected build result: {r_build}"
            assert "mocked" in str(r_build) or r_build.get("data", {}).get("status") == "success"


def test_evaluate_coexistence_evidence_levels():
    # 1. No data -> NONE
    r_none = evaluate_coexistence(None)
    assert r_none["overall_status"] == "NOT_EVALUATED"
    assert r_none["max_evidence_level"] == "NONE"

    # 2. Partial failure -> E4
    r_fail = evaluate_coexistence({
        "coexistence": {
            "C1_coexist": {"status": "PASS", "details": "ok"},
            "C2_dual_restore": {"status": "FAIL", "details": "lost"},
            "C3_crud_operations": {"status": "PASS", "details": "ok"},
        }
    })
    assert r_fail["overall_status"] == "FAIL"
    assert r_fail["max_evidence_level"] == "E4"

    # 3. Summary PASS is capped at E4 and cannot grant Framework E5.
    r_pass = evaluate_coexistence({
        "coexistence": {
            "C1_coexist": {"status": "PASS", "details": "ok"},
            "C2_dual_restore": {"status": "PASS", "details": "ok"},
            "C3_crud_operations": {"status": "PASS", "details": "ok"},
        }
    })
    assert r_pass["overall_status"] == "PASS"
    assert r_pass["max_evidence_level"] == "E4"
    assert r_pass["framework_e5"] == "NOT_EVALUATED"
    assert r_none["framework_e5"] == "NOT_EVALUATED"
    assert r_fail["framework_e5"] == "NOT_EVALUATED"


def _eleven_pass_records():
    return {check_id: {"check_id": check_id, "status": "PASS"} for check_id in FRAMEWORK_E5_CHECKS}


def test_evaluate_framework_e5_requires_eleven_registered_records():
    # All eleven independent records, produced by the registered entry.
    granted = evaluate_framework_e5(
        _eleven_pass_records(),
        generated_by_cade=True,
        mount_mode_registered=True,
    )
    assert granted["framework_e5"] == "PASS"
    assert granted["proves_runtime"] is False
    assert list(granted["required_checks"]) == list(FRAMEWORK_E5_CHECKS)

    # A missing record is not a failure and is not a grant.
    incomplete = _eleven_pass_records()
    del incomplete["C3_delete_a"]
    missing = evaluate_framework_e5(
        incomplete,
        generated_by_cade=True,
        mount_mode_registered=True,
    )
    assert missing["framework_e5"] == "NOT_EVALUATED"
    assert "C3_delete_a" in missing["reasons"][0]

    # One record that ran and failed blocks the grant.
    broken = _eleven_pass_records()
    broken["C3_delete_b"] = {"check_id": "C3_delete_b", "status": "FAIL"}
    failed = evaluate_framework_e5(
        broken,
        generated_by_cade=True,
        mount_mode_registered=True,
    )
    assert failed["framework_e5"] == "FAIL"
    assert "C3_delete_b" in failed["reasons"][0]

    # Eleven PASS records from a direct write are not a registered entry.
    unregistered = evaluate_framework_e5(
        _eleven_pass_records(),
        generated_by_cade=True,
        mount_mode_registered=False,
    )
    assert unregistered["framework_e5"] == "NOT_EVALUATED"
    assert unregistered["proves_runtime"] is False


def main():
    print("Running test_mff_kernel_routing...")
    test("DevelopFormFeature routing & no build hijack", test_develop_form_feature_and_no_build_hijack)
    test("DevelopToolObject routing & negative isolation", test_develop_tool_object_and_negative_isolation)
    test("DevelopCustomTool clarification & explicit modes", test_develop_custom_tool_clarification_and_explicit_modes)
    test("Preview vs apply & include_probe generation", test_preview_vs_apply_and_probe_generation)
    test("Analyze verify form feature & tool object routing", test_analyze_verify_form_feature_routing)
    test("Regression protections (CreateFeature/Native/Diag/Build)", test_regression_protections)
    test("evaluate_coexistence max_evidence_level NONE/E4 cap", test_evaluate_coexistence_evidence_levels)
    test("evaluate_framework_e5 eleven records and entry flags", test_evaluate_framework_e5_requires_eleven_registered_records)

    print(f"\nMFF Kernel Routing: {passed}/{total} tests passed.")
    return passed == total


if __name__ == "__main__":
    if not main():
        sys.exit(1)
