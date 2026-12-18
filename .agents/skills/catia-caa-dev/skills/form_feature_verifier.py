"""
CATIA CAA Mechanical Form Feature & Tool Object Runtime Verifier
================================================================
Phase 4: Runtime Deep Verification & T1-T9 / B1-B2 / C1-C3 Evidence Matrix

Rules:
1. Zero-Substitute Rule:
   - Tree node display (T1) CANNOT substitute real topology creation (T5).
   - Mode A (Form Feature) CANNOT substitute Mode B (Tool Object), and vice-versa.
   - Non-null GetFather() CANNOT substitute true Part root aggregation (B1).
2. Evidence Hierarchy:
   - E1: B28 local headers direct proof
   - E2: B28 official CAA samples direct proof
   - E3: Clean mkmk compilation
   - E4: In-process CATIA runtime probe passed
   - E5: Full end-to-end business workflow passed
3. Unverified items MUST be reported as NOT_EVALUATED / UNVERIFIED. Never inflate.
4. This module only scores probe JSON. It does not launch CATIA.
   The probe (templates/form_feature/FormFeatureProbe.cpp.tpl) is an
   in-process library: no main / CATMain / batchmain. Host it from a CNEXT
   session started by run.py <workspace> (mkrun -c "CNEXT ..."). Never pass
   a LOAD MODULE exe to mkrun -c, CATSTART -run, or a hand-written setcatenv
   chain — mkrun treats that path as a product name and hangs on AFWIN.
   See knowledge/infrastructure/batch_infrastructure.md.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Ensure skills/ directory is in sys.path for robust standalone invocation
_SKILL_DIR = Path(__file__).resolve().parent
if str(_SKILL_DIR) not in sys.path:
    sys.path.insert(0, str(_SKILL_DIR))

from package_c2_evidence import C1_COEXIST, DOCUMENT_RESTORE, PROCESS_RESTART
from package_c3_evidence import (
    DELETE_A,
    DELETE_B,
    IDENTIFY_A,
    IDENTIFY_B,
    MODIFY_A,
    MODIFY_B,
    PATH_A,
    PATH_B,
)
from utils import Logger

PROBE_TEMPLATE_PATH = _SKILL_DIR.parent / "templates" / "form_feature" / "FormFeatureProbe.cpp.tpl"

# The eleven independent records required for Framework E5. Imported from the
# C2/C3 evidence modules so this file does not keep a second handwritten list.
FRAMEWORK_E5_CHECKS = (
    C1_COEXIST,
    DOCUMENT_RESTORE,
    PROCESS_RESTART,
    IDENTIFY_A,
    IDENTIFY_B,
    PATH_A,
    PATH_B,
    MODIFY_A,
    MODIFY_B,
    DELETE_B,
    DELETE_A,
)


class EvidenceLevel:
    E1_HEADER = "E1"      # R28 Local header declaration
    E2_SAMPLE = "E2"      # R28 Official sample implementation
    E3_BUILD = "E3"       # Clean mkmk compilation
    E4_RUNTIME = "E4"     # In-process CATIA probe verification
    E5_WORKFLOW = "E5"    # End-to-end full scenario verification


def generate_probe_source(feature_name: str) -> str:
    """Generate C++ diagnostic probe source code from template.

    Args:
        feature_name: Name of the feature class (e.g. CAADateStampSolid)

    Returns:
        Generated C++ probe source string
    """
    if not PROBE_TEMPLATE_PATH.exists():
        raise FileNotFoundError(f"Probe template not found at {PROBE_TEMPLATE_PATH}")

    content = PROBE_TEMPLATE_PATH.read_text(encoding="utf-8")
    return content.replace("{{FEATURE_NAME}}", feature_name)


def parse_probe_output(raw_output: str) -> Dict[str, Any]:
    """Parse JSON evidence emitted by the C++ probe or batch log.

    Handles both pure JSON strings and log streams with embedded JSON blocks.
    """
    cleaned = raw_output.strip()
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return json.loads(cleaned)

    # Search for embedded JSON block
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            return json.loads(candidate)
        except Exception:
            pass

    raise ValueError("No valid JSON payload found in probe output")


def evaluate_mode_a_form_feature(
    data: Optional[Dict[str, Any]],
    build_passed: bool = False,
) -> Dict[str, Any]:
    """Evaluate T1-T9 requirements for Mode A Mechanical Form Feature.

    Enforces Zero-Substitute rule:
    If T1 is PASS but T5 is FAIL, overall solid feature is FAIL.
    """
    results: Dict[str, Dict[str, Any]] = {
        "T1_tree_node": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Tree node display"},
        "T2_in_partbody": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "PartBody aggregation"},
        "T3_input_output": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "CATIShapeFeatureBody I/O"},
        "T4_build_dispatch": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Build/BuildShape dispatch"},
        "T5_real_topology": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "CATBody solid topology"},
        "T6_history_chain": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Previous/Next history chain"},
        "T7_param_update": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Parametric update recomputation"},
        "T8_persist_restore": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Save/Close/Reopen restoration"},
        "T9_downstream_consume": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Downstream native feature consumption"},
        # Parameter-panel exposure. Kept out of the T1-T9 gate because a feature
        # can be a fully valid solid while its parameters stay invisible in the
        # panel; that was a real defect that no existing item detected.
        "P1_parm_panel": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "CATIParmPublisher exposure of editable CATICkeParm parameters"},
        "P2_double_click_edit": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "CATIEdit double-click reopens the command in edit mode"},
    }

    if not data:
        # If no runtime data, mark baseline build status if available
        base_ev = EvidenceLevel.E3_BUILD if build_passed else "NONE"
        base_st = "PENDING_RUNTIME" if build_passed else "NOT_EVALUATED"
        for k in results:
            results[k]["evidence"] = base_ev
            results[k]["status"] = base_st
        return {
            "mode": "partbody",
            "overall_status": base_st,
            "max_evidence_level": base_ev,
            "items": results,
            "violations": ["No runtime probe data provided; cannot claim E4/E5."],
        }

    mode_a = data.get("mode_a_form_feature", {})
    violations: List[str] = []

    # Map T1 - T6 from in-process probe
    for key in ("T1_tree_node", "T2_in_partbody", "T3_input_output", "T4_build_dispatch", "T5_real_topology", "T6_history_chain"):
        item_data = mode_a.get(key, {})
        st = item_data.get("status", "FAIL")
        det = item_data.get("details", "")
        ev = EvidenceLevel.E4_RUNTIME if st == "PASS" else EvidenceLevel.E3_BUILD
        results[key] = {
            "status": st,
            "evidence": ev,
            "details": det,
        }

    # Map T7 - T9 (E5 scenario verification)
    for key in ("T7_param_update", "T8_persist_restore", "T9_downstream_consume"):
        item_data = mode_a.get(key, {})
        st = item_data.get("status", "NOT_EVALUATED")
        det = item_data.get("details", "Scenario test")
        ev = EvidenceLevel.E5_WORKFLOW if st == "PASS" else (EvidenceLevel.E4_RUNTIME if st == "FAIL" else "NONE")
        results[key] = {
            "status": st,
            "evidence": ev,
            "details": det,
        }

    # Map P1 / P2 (parameter panel and double-click edit)
    #
    # P1 reads the probe payload directly instead of a status flag: it asserts
    # that CATIParmPublisher is reachable, that it publishes at least one
    # child, and that at least one child answers CATICkeParm. A payload that
    # omits the block stays NOT_EVALUATED; it is never promoted to PASS.
    #
    # Legacy key aliases. Hand-written probes built before the template settled
    # on the P1/P2 names emit "T10_parm_publisher" / "T11_edit_entry" instead
    # (e.g. CAADateStampProbeCmd). The canonical key always wins when both are
    # present, so an alias can never override a newer structured payload.
    #
    # P2 is a pure rename: canonical and alias both carry only status/details,
    # so an alias status is as trustworthy as the canonical one.
    #
    # P1 is NOT a pure rename. The alias carries only status/details, and a
    # status flag alone cannot prove that children exist and answer CATICkeParm
    # - which is exactly the 2026-12-08 empty-panel incident test_09 guards.
    # So an alias P1 is reported for what it is (NOT_EVALUATED, details kept)
    # and never scored; only the canonical structured block can produce PASS
    # or FAIL. Aliasing must not reopen that hole.
    p1 = mode_a.get("P1_parm_panel")
    p1_alias = mode_a.get("T10_parm_publisher") if p1 is None else None
    if p1 is None and isinstance(p1_alias, dict):
        results["P1_parm_panel"] = {
            "status": "NOT_EVALUATED",
            "evidence": "NONE",
            "details": (
                "legacy key T10_parm_publisher carries status/details only; "
                "P1 needs publisher_qi/all_children_count/cke_parm_count. "
                "Alias details: " + str(p1_alias.get("details", ""))
            ),
        }
    if isinstance(p1, dict):
        qi = p1.get("publisher_qi", False)
        n_children = p1.get("all_children_count", 0)
        n_cke = p1.get("cke_parm_count", 0)
        try:
            n_children = int(n_children)
        except (TypeError, ValueError):
            n_children = 0
        try:
            n_cke = int(n_cke)
        except (TypeError, ValueError):
            n_cke = 0
        p1_problems: List[str] = []
        if not qi:
            p1_problems.append("CATIParmPublisher not queryable")
        if n_children <= 0:
            p1_problems.append("GetAllChildren returned no parameter")
        if n_cke <= 0:
            p1_problems.append("no published child answers CATICkeParm")
        results["P1_parm_panel"] = {
            "status": "PASS" if not p1_problems else "FAIL",
            "evidence": EvidenceLevel.E4_RUNTIME,
            "details": p1.get("details", "") or "; ".join(p1_problems),
        }
        if p1_problems:
            violations.append("PARM_PANEL_FAILURE: " + "; ".join(p1_problems))

    p2 = mode_a.get("P2_double_click_edit")
    if p2 is None:
        p2 = mode_a.get("T11_edit_entry")
    if isinstance(p2, dict):
        p2_st = p2.get("status", "NOT_EVALUATED")
        results["P2_double_click_edit"] = {
            "status": p2_st,
            "evidence": EvidenceLevel.E4_RUNTIME if p2_st == "PASS" else "NONE",
            "details": p2.get("details", ""),
        }
        if p2_st == "FAIL":
            violations.append("EDIT_FAILURE: double-click edit did not work.")

    # Zero-Substitute Enforcement:
    # If T1 passed but T5 failed, flag hard violation
    t1_pass = results["T1_tree_node"]["status"] == "PASS"
    t5_pass = results["T5_real_topology"]["status"] == "PASS"
    if t1_pass and not t5_pass:
        violations.append("ZERO_SUBSTITUTE_VIOLATION: Tree node exists (T1) but real topology (T5) is missing/empty!")

    # Check T2 PartBody rule
    if results["T2_in_partbody"]["status"] != "PASS":
        violations.append("HIERARCHY_VIOLATION: Feature does not reside in designated PartBody (T2).")

    all_t1_t6_pass = all(results[k]["status"] == "PASS" for k in ("T1_tree_node", "T2_in_partbody", "T3_input_output", "T4_build_dispatch", "T5_real_topology", "T6_history_chain"))
    all_t7_t9_pass = all(results[k]["status"] == "PASS" for k in ("T7_param_update", "T8_persist_restore", "T9_downstream_consume"))

    if violations:
        overall_status = "FAIL"
        max_ev = EvidenceLevel.E4_RUNTIME
    elif all_t1_t6_pass and all_t7_t9_pass:
        overall_status = "PASS"
        max_ev = EvidenceLevel.E5_WORKFLOW
    elif all_t1_t6_pass:
        overall_status = "PASS"
        max_ev = EvidenceLevel.E4_RUNTIME
    else:
        overall_status = "FAIL"
        max_ev = EvidenceLevel.E4_RUNTIME

    return {
        "mode": "partbody",
        "overall_status": overall_status,
        "max_evidence_level": max_ev,
        "items": results,
        "violations": violations,
    }


def evaluate_mode_b_tool_object(
    data: Optional[Dict[str, Any]],
    build_passed: bool = False,
) -> Dict[str, Any]:
    """Evaluate B1-B2 requirements for Mode B Independent Tool Object.

    Enforces:
    - B1: Must be in Part root (via CATIDescendants), NOT PartBody.
    - Anti-Fake: GetFather() != NULL alone is rejected as proof.
    - Strictly forbidden from implementing CATIBuild / CATIBuildShape.
    """
    results: Dict[str, Dict[str, Any]] = {
        "B1_part_root_mount": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Part root mount & build interface prohibition"},
        "B2_persist_restore": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Save/Close/Reopen restoration"},
    }

    if not data:
        base_ev = EvidenceLevel.E3_BUILD if build_passed else "NONE"
        base_st = "PENDING_RUNTIME" if build_passed else "NOT_EVALUATED"
        for k in results:
            results[k]["evidence"] = base_ev
            results[k]["status"] = base_st
        return {
            "mode": "part",
            "overall_status": base_st,
            "max_evidence_level": base_ev,
            "items": results,
            "violations": ["No runtime probe data provided; cannot claim E4/E5."],
        }

    mode_b = data.get("mode_b_tool_object", {})
    violations: List[str] = []

    b1_data = mode_b.get("B1_part_root_mount", {})
    b1_st = b1_data.get("status", "FAIL")
    b1_det = b1_data.get("details", "")
    results["B1_part_root_mount"] = {
        "status": b1_st,
        "evidence": EvidenceLevel.E4_RUNTIME if b1_st == "PASS" else EvidenceLevel.E3_BUILD,
        "details": b1_det,
    }

    b2_data = mode_b.get("B2_persist_restore", {})
    b2_st = b2_data.get("status", "NOT_EVALUATED")
    b2_det = b2_data.get("details", "")
    results["B2_persist_restore"] = {
        "status": b2_st,
        "evidence": EvidenceLevel.E5_WORKFLOW if b2_st == "PASS" else "NONE",
        "details": b2_det,
    }

    if b1_st != "PASS":
        violations.append(f"B1_MOUNT_VIOLATION: Part root mount or interface isolation failed ({b1_det})")

    overall_status = "PASS" if (b1_st == "PASS" and not violations) else "FAIL"
    max_ev = EvidenceLevel.E5_WORKFLOW if (overall_status == "PASS" and b2_st == "PASS") else EvidenceLevel.E4_RUNTIME

    return {
        "mode": "part",
        "overall_status": overall_status,
        "max_evidence_level": max_ev,
        "items": results,
        "violations": violations,
    }


def evaluate_coexistence(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluate the legacy C1-C3 summary probe payload.

    C1: Mode A and Mode B coexist in same part without interference
    C2: Save/close/reopen dual restoration
    C3: Selection, type identification, modification, deletion

    A summary PASS is at most E4. These three booleans cannot grant
    Framework E5; that decision belongs to ``evaluate_framework_e5``.
    """
    results: Dict[str, Dict[str, Any]] = {
        "C1_coexist": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Dual mode coexistence in one CATPart"},
        "C2_dual_restore": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Dual persistence and recovery"},
        "C3_crud_operations": {"status": "NOT_EVALUATED", "evidence": "NONE", "details": "Selection, identity, edit, delete"},
    }

    if not data or "coexistence" not in data:
        return {
            "overall_status": "NOT_EVALUATED",
            "max_evidence_level": "NONE",
            "framework_e5": "NOT_EVALUATED",
            "items": results,
            "violations": ["Coexistence evidence not present in probe payload."],
        }

    coex = data.get("coexistence", {})
    violations: List[str] = []

    for k in ("C1_coexist", "C2_dual_restore", "C3_crud_operations"):
        item = coex.get(k, {})
        st = item.get("status", "FAIL")
        # Summary rows never reach E5. A passing row is still only a probe
        # boolean, so it stays at the runtime-probe ceiling.
        results[k] = {
            "status": st,
            "evidence": EvidenceLevel.E4_RUNTIME,
            "details": item.get("details", ""),
        }
        if st != "PASS":
            violations.append(f"COEXISTENCE_FAILURE: {k} did not pass ({item.get('details', '')})")

    overall_status = "PASS" if not violations else "FAIL"
    return {
        "overall_status": overall_status,
        "max_evidence_level": EvidenceLevel.E4_RUNTIME,
        "framework_e5": "NOT_EVALUATED",
        "items": results,
        "violations": violations,
    }


def evaluate_framework_e5(
    checks: Optional[Dict[str, Any]],
    *,
    generated_by_cade: bool = False,
    mount_mode_registered: bool = False,
) -> Dict[str, Any]:
    """Score Framework E5 from eleven independent check records.

    PASS requires every id in ``FRAMEWORK_E5_CHECKS`` to be present, to use
    that same id as its ``check_id``, and to have ``status`` ``PASS``, plus
    both generation flags. A missing record is ``NOT_EVALUATED``. Any record
    that ran and is not PASS is ``FAIL``. Records that all pass but were not
    produced through the registered package entry stay ``NOT_EVALUATED``:
    a direct ``write_package`` result cannot be promoted.

    ``proves_runtime`` is always false. This function only scores records it
    was given; it does not launch CATIA and does not prove this process did.
    """
    items: Dict[str, Dict[str, Any]] = {}
    missing: List[str] = []
    failed: List[str] = []
    supplied = checks if isinstance(checks, dict) else {}

    for check_id in FRAMEWORK_E5_CHECKS:
        record = supplied.get(check_id)
        if not isinstance(record, dict):
            items[check_id] = {"status": "NOT_EVALUATED", "check_id": None}
            missing.append(check_id)
            continue
        status = record.get("status")
        recorded_id = record.get("check_id")
        items[check_id] = {"status": status, "check_id": recorded_id}
        if status == "FAIL":
            failed.append(check_id)
        elif status != "PASS" or recorded_id != check_id:
            # Absent, NOT_EVALUATED, or a record whose check_id does not
            # match the key. None of those is a completed PASS.
            missing.append(check_id)

    flags_ok = bool(generated_by_cade) and bool(mount_mode_registered)
    if failed:
        framework_e5 = "FAIL"
    elif missing or not flags_ok:
        framework_e5 = "NOT_EVALUATED"
    else:
        framework_e5 = "PASS"

    reasons: List[str] = []
    if missing:
        reasons.append("missing or not evaluated: " + ", ".join(missing))
    if failed:
        reasons.append("failed: " + ", ".join(failed))
    if not flags_ok:
        reasons.append(
            "generated_by_cade and mount_mode_registered must both be true; "
            "a direct write_package result cannot grant Framework E5"
        )

    return {
        "framework_e5": framework_e5,
        "proves_runtime": False,
        "generated_by_cade": bool(generated_by_cade),
        "mount_mode_registered": bool(mount_mode_registered),
        "required_checks": list(FRAMEWORK_E5_CHECKS),
        "items": items,
        "reasons": reasons,
    }


def render_markdown_matrix(
    mode_a_report: Optional[Dict[str, Any]],
    mode_b_report: Optional[Dict[str, Any]],
    coex_report: Optional[Dict[str, Any]],
) -> str:
    """Render standardized 《T1~T9 + B1~B2 + C1~C3 验收与 E1~E5 证据矩阵报告》.
    """
    lines: List[str] = [
        "# 《CATIA CAA 实体特征与工具对象运行时证据矩阵报告》",
        "",
        "## 1. 证据等级与总体裁决",
        "",
        "| 检验维度 | 目标模式 | 判定状态 | 最高证据等级 | 违规/拦截项数 |",
        "|---|---|---|---|---|",
    ]

    if mode_a_report:
        st_a = mode_a_report.get("overall_status", "NOT_EVALUATED")
        ev_a = mode_a_report.get("max_evidence_level", "NONE")
        v_a = len(mode_a_report.get("violations", []))
        lines.append(f"| **Mode A: 原生实体特征** | `PartBody 内部` | `{st_a}` | `{ev_a}` | {v_a} |")

    if mode_b_report:
        st_b = mode_b_report.get("overall_status", "NOT_EVALUATED")
        ev_b = mode_b_report.get("max_evidence_level", "NONE")
        v_b = len(mode_b_report.get("violations", []))
        lines.append(f"| **Mode B: 独立工具对象** | `Part 根节点` | `{st_b}` | `{ev_b}` | {v_b} |")

    if coex_report:
        st_c = coex_report.get("overall_status", "NOT_EVALUATED")
        ev_c = coex_report.get("max_evidence_level", "NONE")
        v_c = len(coex_report.get("violations", []))
        lines.append(f"| **Mode C: 双模式共存** | `同一 CATPart` | `{st_c}` | `{ev_c}` | {v_c} |")

    lines.extend([
        "",
        "## 2. Mode A（T1~T9）逐项检验详情（零替代原则校验）",
        "",
        "| 验收项 | 规范要求 | 判定 | 证据等级 | 诊断详情 |",
        "|---|---|---|---|---|",
    ])

    if mode_a_report:
        for k, v in mode_a_report.get("items", {}).items():
            lines.append(f"| `{k}` | {v.get('details', '')} | `{v.get('status')}` | `{v.get('evidence')}` | - |")

    lines.extend([
        "",
        "## 3. Mode B（B1~B2）逐项检验详情（挂载与接口隔离）",
        "",
        "| 验收项 | 规范要求 | 判定 | 证据等级 | 诊断详情 |",
        "|---|---|---|---|---|",
    ])

    if mode_b_report:
        for k, v in mode_b_report.get("items", {}).items():
            lines.append(f"| `{k}` | {v.get('details', '')} | `{v.get('status')}` | `{v.get('evidence')}` | - |")

    lines.extend([
        "",
        "## 4. 双模式共存（C1~C3）检验详情",
        "",
        "| 验收项 | 规范要求 | 判定 | 证据等级 | 诊断详情 |",
        "|---|---|---|---|---|",
    ])

    if coex_report:
        for k, v in coex_report.get("items", {}).items():
            lines.append(f"| `{k}` | {v.get('details', '')} | `{v.get('status')}` | `{v.get('evidence')}` | - |")

    lines.append("")
    return "\n".join(lines)


def verify_form_feature(
    workspace_path: Optional[str] = None,
    module_name: Optional[str] = None,
    probe_output: Optional[str] = None,
    probe_file: Optional[str] = None,
    build_passed: bool = False,
    mount_mode: str = "both",
) -> Dict[str, Any]:
    """Execute complete Phase 4 deep verification on CATIA custom tools.

    Args:
        workspace_path: Path to CAA workspace (optional)
        module_name: Target module name (optional)
        probe_output: Raw string output containing JSON evidence from probe
        probe_file: Path to probe JSON output file (optional)
        build_passed: True if mkmk compilation passed cleanly (E3 baseline)
        mount_mode: 'partbody' (Mode A), 'part' (Mode B), or 'both'

    Returns:
        Structured dictionary containing verdict, evidence levels, and markdown matrix
    """
    parsed_probe = None
    if probe_file and Path(probe_file).exists():
        try:
            content = Path(probe_file).read_text(encoding="utf-8")
            parsed_probe = parse_probe_output(content)
        except UnicodeDecodeError:
            try:
                content = Path(probe_file).read_text(encoding="gbk", errors="replace")
                parsed_probe = parse_probe_output(content)
            except Exception as e:
                Logger("verify_form_feature.log").write(f"Failed to parse probe_file {probe_file}: {e}")
        except Exception as e:
            Logger("verify_form_feature.log").write(f"Failed to parse probe_file {probe_file}: {e}")

    if not parsed_probe and probe_output:
        try:
            parsed_probe = parse_probe_output(probe_output)
        except Exception as e:
            Logger("verify_form_feature.log").write(f"Failed to parse probe_output: {e}")

    report_a = None
    report_b = None
    report_c = None

    if mount_mode in ("partbody", "both"):
        report_a = evaluate_mode_a_form_feature(parsed_probe, build_passed=build_passed)

    if mount_mode in ("part", "both"):
        report_b = evaluate_mode_b_tool_object(parsed_probe, build_passed=build_passed)

    if mount_mode == "both":
        report_c = evaluate_coexistence(parsed_probe)

    markdown_report = render_markdown_matrix(report_a, report_b, report_c)

    # Determine overall decision
    overall_ok = True
    if report_a and report_a.get("overall_status") != "PASS":
        overall_ok = False
    if report_b and report_b.get("overall_status") != "PASS":
        overall_ok = False
    if report_c and report_c.get("overall_status") != "PASS":
        overall_ok = False

    return {
        "ok": overall_ok,
        "mount_mode": mount_mode,
        "workspace": workspace_path,
        "module": module_name,
        "mode_a": report_a,
        "mode_b": report_b,
        "coexistence": report_c,
        "markdown_report": markdown_report,
    }
