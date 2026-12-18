#!/usr/bin/env python3
"""
Unit tests for Form Feature & Tool Object Runtime Verifier (Phase 4)
====================================================================
Tests:
- Probe source generation
- T1-T9 Mode A evaluation and evidence levels
- Zero-Substitute rule enforcement (T1 cannot replace T5)
- Mode B isolation and anti-fake rules (B1, no CATIBuild)
- Zero cross-mode substitution rule
- Strict no-inflation rule for evidence levels (E3 cannot be claimed as E4/E5)
- C1-C3 dual-mode coexistence verification
- CLI driver execution
"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

# Add skills and tools to sys.path
TESTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = TESTS_DIR.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))
sys.path.insert(0, str(SKILL_ROOT / "tools"))

from form_feature_verifier import (
    EvidenceLevel,
    evaluate_coexistence,
    evaluate_mode_a_form_feature,
    evaluate_mode_b_tool_object,
    generate_probe_source,
    parse_probe_output,
    render_markdown_matrix,
    verify_form_feature,
)


class TestFormFeatureVerifier(unittest.TestCase):

    def test_01_probe_source_generation(self):
        """Verify C++ probe template generation and placeholder replacement."""
        src = generate_probe_source("CAATestSolidPad")
        self.assertIn("CAATestSolidPad", src)
        self.assertIn("InspectModeAFormFeature", src)
        self.assertIn("InspectModeBToolObject", src)
        self.assertIn("CATIShapeFeatureBody", src)
        self.assertIn("CATIGeometricalElement", src)
        self.assertIn("CATIDescendants", src)
        # Verify zero-substitute comments & rules inside template
        self.assertIn("Zero-Substitute", src)

    def test_02_mode_a_full_pass(self):
        """Verify Mode A when all T1-T9 pass in runtime probe."""
        probe_data = {
            "mode_a_form_feature": {
                "T1_tree_node": {"status": "PASS", "details": "Procedural view valid"},
                "T2_in_partbody": {"status": "PASS", "details": "In PartBody"},
                "T3_input_output": {"status": "PASS", "has_result_out": True, "details": "I/O valid"},
                "T4_build_dispatch": {"status": "PASS", "details": "BuildShape and Build dispatched"},
                "T5_real_topology": {"status": "PASS", "domains": 1, "faces": 6, "edges": 12, "details": "Real solid body"},
                "T6_history_chain": {"status": "PASS", "has_prev": False, "has_next": False, "details": "First feature"},
                "T7_param_update": {"status": "PASS", "details": "Param update passed"},
                "T8_persist_restore": {"status": "PASS", "details": "Persist restore passed"},
                "T9_downstream_consume": {"status": "PASS", "details": "Downstream fillet passed"},
            }
        }
        res = evaluate_mode_a_form_feature(probe_data, build_passed=True)
        self.assertEqual(res["overall_status"], "PASS")
        self.assertEqual(res["max_evidence_level"], EvidenceLevel.E5_WORKFLOW)
        self.assertEqual(len(res["violations"]), 0)
        self.assertEqual(res["items"]["T5_real_topology"]["status"], "PASS")

    def test_03_zero_substitute_anti_fake_rule(self):
        """CRITICAL: T1 PASS + T5 FAIL must trigger ZERO_SUBSTITUTE_VIOLATION and result in FAIL."""
        fake_probe_data = {
            "mode_a_form_feature": {
                "T1_tree_node": {"status": "PASS", "details": "Spec tree node visible"},
                "T2_in_partbody": {"status": "PASS", "details": "In PartBody"},
                "T3_input_output": {"status": "PASS", "has_result_out": True},
                "T4_build_dispatch": {"status": "PASS"},
                "T5_real_topology": {"status": "FAIL", "domains": 0, "faces": 0, "details": "NULL CATBody pointer"},
                "T6_history_chain": {"status": "PASS"},
            }
        }
        res = evaluate_mode_a_form_feature(fake_probe_data, build_passed=True)
        self.assertEqual(res["overall_status"], "FAIL")
        self.assertTrue(any("ZERO_SUBSTITUTE_VIOLATION" in v for v in res["violations"]))

    def test_04_mode_b_isolation_and_prohibition(self):
        """Verify Mode B passes when mounted at Part root and rejects build interfaces."""
        valid_b_data = {
            "mode_b_tool_object": {
                "B1_part_root_mount": {"status": "PASS", "details": "Mounted in Part root, no build interfaces"},
                "B2_persist_restore": {"status": "PASS", "details": "Restored"},
            }
        }
        res_ok = evaluate_mode_b_tool_object(valid_b_data, build_passed=True)
        self.assertEqual(res_ok["overall_status"], "PASS")
        self.assertEqual(res_ok["max_evidence_level"], EvidenceLevel.E5_WORKFLOW)

        # Illegal B implementation implementing CATIBuild
        invalid_b_data = {
            "mode_b_tool_object": {
                "B1_part_root_mount": {"status": "FAIL", "details": "Error: Implemented CATIBuild"},
                "B2_persist_restore": {"status": "PASS"},
            }
        }
        res_bad = evaluate_mode_b_tool_object(invalid_b_data, build_passed=True)
        self.assertEqual(res_bad["overall_status"], "FAIL")
        self.assertTrue(any("B1_MOUNT_VIOLATION" in v for v in res_bad["violations"]))

    def test_05_no_evidence_inflation(self):
        """Verify build_passed=True without runtime data reports PENDING_RUNTIME, max E3, never E4/E5."""
        res_a = evaluate_mode_a_form_feature(None, build_passed=True)
        self.assertEqual(res_a["overall_status"], "PENDING_RUNTIME")
        self.assertEqual(res_a["max_evidence_level"], EvidenceLevel.E3_BUILD)
        for item in res_a["items"].values():
            self.assertEqual(item["evidence"], EvidenceLevel.E3_BUILD)

        res_b = evaluate_mode_b_tool_object(None, build_passed=False)
        self.assertEqual(res_b["overall_status"], "NOT_EVALUATED")
        self.assertEqual(res_b["max_evidence_level"], "NONE")

    def test_06_coexistence_and_markdown_matrix(self):
        """Verify C1-C3 coexistence and markdown matrix report rendering."""
        probe_payload = {
            "mode_a_form_feature": {
                "T1_tree_node": {"status": "PASS"},
                "T2_in_partbody": {"status": "PASS"},
                "T3_input_output": {"status": "PASS"},
                "T4_build_dispatch": {"status": "PASS"},
                "T5_real_topology": {"status": "PASS"},
                "T6_history_chain": {"status": "PASS"},
                "T7_param_update": {"status": "PASS"},
                "T8_persist_restore": {"status": "PASS"},
                "T9_downstream_consume": {"status": "PASS"},
            },
            "mode_b_tool_object": {
                "B1_part_root_mount": {"status": "PASS"},
                "B2_persist_restore": {"status": "PASS"},
            },
            "coexistence": {
                "C1_coexist": {"status": "PASS", "details": "No interference in Part1"},
                "C2_dual_restore": {"status": "PASS"},
                "C3_crud_operations": {"status": "PASS"},
            }
        }
        raw_json = json.dumps(probe_payload)
        parsed = parse_probe_output(f"[LOG INFO] Probe completed:\n{raw_json}\n[LOG END]")
        self.assertEqual(parsed["coexistence"]["C1_coexist"]["status"], "PASS")

        full_res = verify_form_feature(probe_output=raw_json, build_passed=True, mount_mode="both")
        self.assertTrue(full_res["ok"])
        md = full_res["markdown_report"]
        self.assertIn("《CATIA CAA 实体特征与工具对象运行时证据矩阵报告》", md)
        self.assertIn("Mode A: 原生实体特征", md)
        self.assertIn("Mode B: 独立工具对象", md)
        self.assertIn("Mode C: 双模式共存", md)

    def test_07_cli_driver_execution(self):
        """Verify tools/verify_form_feature.py CLI works."""
        driver_path = SKILL_ROOT / "tools" / "verify_form_feature.py"
        # The probe template contains CJK, so the child writes UTF-8. Without an
        # explicit encoding the parent decodes with the console code page (GBK
        # here), the reader thread raises UnicodeDecodeError, and proc.stdout
        # comes back None - a failure of this harness, not of the driver.
        proc = subprocess.run(
            [sys.executable, str(driver_path), "--generate-probe", "CAADateStampSolid"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        self.assertIn("CAADateStampSolidProbe", proc.stdout)
        self.assertIn("InspectModeAFormFeature", proc.stdout)

    @staticmethod
    def _mode_a_all_pass():
        return {
            "T1_tree_node": {"status": "PASS"},
            "T2_in_partbody": {"status": "PASS"},
            "T3_input_output": {"status": "PASS"},
            "T4_build_dispatch": {"status": "PASS"},
            "T5_real_topology": {"status": "PASS"},
            "T6_history_chain": {"status": "PASS"},
            "T7_param_update": {"status": "PASS"},
            "T8_persist_restore": {"status": "PASS"},
            "T9_downstream_consume": {"status": "PASS"},
        }

    def test_08_parm_panel_pass(self):
        """P1 PASS needs a queryable publisher, children > 0 and a CATICkeParm."""
        mode_a = self._mode_a_all_pass()
        mode_a["P1_parm_panel"] = {
            "publisher_qi": True,
            "all_children_count": 3,
            "cke_parm_count": 3,
            "details": "ok",
        }
        mode_a["P2_double_click_edit"] = {"status": "PASS", "details": "ok"}
        res = evaluate_mode_a_form_feature({"mode_a_form_feature": mode_a})
        self.assertEqual(res["items"]["P1_parm_panel"]["status"], "PASS")
        self.assertEqual(res["items"]["P2_double_click_edit"]["status"], "PASS")
        self.assertEqual(len(res["violations"]), 0)
        self.assertEqual(res["overall_status"], "PASS")

    def test_09_parm_panel_empty_is_failure(self):
        """An empty parameter panel must FAIL, not pass silently.

        This is the regression guard for the 2026-12-08 incident: the feature
        built geometry correctly while the panel showed nothing, and no
        existing item detected it.
        """
        mode_a = self._mode_a_all_pass()
        mode_a["P1_parm_panel"] = {
            "publisher_qi": True,
            "all_children_count": 0,
            "cke_parm_count": 0,
        }
        res = evaluate_mode_a_form_feature({"mode_a_form_feature": mode_a})
        self.assertEqual(res["items"]["P1_parm_panel"]["status"], "FAIL")
        self.assertTrue(any("PARM_PANEL_FAILURE" in v for v in res["violations"]))
        self.assertEqual(res["overall_status"], "FAIL")

    def test_10_parm_panel_missing_publisher_is_failure(self):
        """Without CATIParmPublisher the panel is empty, so P1 must FAIL."""
        mode_a = self._mode_a_all_pass()
        mode_a["P1_parm_panel"] = {
            "publisher_qi": False,
            "all_children_count": 0,
            "cke_parm_count": 0,
        }
        res = evaluate_mode_a_form_feature({"mode_a_form_feature": mode_a})
        self.assertEqual(res["items"]["P1_parm_panel"]["status"], "FAIL")
        self.assertTrue(
            any("CATIParmPublisher not queryable" in v for v in res["violations"])
        )

    def test_11_parm_panel_absent_stays_not_evaluated(self):
        """A payload without the P1/P2 block must never be promoted to PASS."""
        res = evaluate_mode_a_form_feature({"mode_a_form_feature": self._mode_a_all_pass()})
        self.assertEqual(res["items"]["P1_parm_panel"]["status"], "NOT_EVALUATED")
        self.assertEqual(res["items"]["P2_double_click_edit"]["status"], "NOT_EVALUATED")
        # An absent block is not a violation: the older probe simply cannot answer.
        self.assertEqual(len(res["violations"]), 0)

    def test_13_legacy_t11_alias_scores_p2(self):
        """A hand-written probe emitting T11_edit_entry must still score P2.

        T11 and P2 both carry only status/details, so the alias is a pure
        rename and its status is as trustworthy as the canonical one.
        """
        mode_a = self._mode_a_all_pass()
        mode_a["T11_edit_entry"] = {"status": "PASS", "details": "activate ok"}
        res = evaluate_mode_a_form_feature({"mode_a_form_feature": mode_a})
        self.assertEqual(res["items"]["P2_double_click_edit"]["status"], "PASS")
        self.assertEqual(len(res["violations"]), 0)

    def test_14_legacy_t10_alias_never_scores_p1(self):
        """T10_parm_publisher must NOT be promoted to a P1 verdict.

        The alias carries only status/details, so it cannot prove that children
        exist and answer CATICkeParm - the 2026-12-08 empty-panel incident.
        Scoring it would reopen that hole, so it stays NOT_EVALUATED.
        """
        mode_a = self._mode_a_all_pass()
        mode_a["T10_parm_publisher"] = {"status": "PASS", "details": "direct=30"}
        res = evaluate_mode_a_form_feature({"mode_a_form_feature": mode_a})
        self.assertEqual(res["items"]["P1_parm_panel"]["status"], "NOT_EVALUATED")
        self.assertIn("T10_parm_publisher", res["items"]["P1_parm_panel"]["details"])
        # No verdict means no violation: an unscored alias is not a failure.
        self.assertEqual(len(res["violations"]), 0)

    def test_15_canonical_key_wins_over_alias(self):
        """When both keys are present the canonical structured block decides."""
        mode_a = self._mode_a_all_pass()
        mode_a["P1_parm_panel"] = {
            "publisher_qi": True,
            "all_children_count": 0,
            "cke_parm_count": 0,
        }
        mode_a["T10_parm_publisher"] = {"status": "PASS", "details": "stale alias"}
        res = evaluate_mode_a_form_feature({"mode_a_form_feature": mode_a})
        self.assertEqual(res["items"]["P1_parm_panel"]["status"], "FAIL")
        self.assertTrue(any("PARM_PANEL_FAILURE" in v for v in res["violations"]))

    def test_12_probe_emits_parm_panel_block(self):
        """The generated probe source must collect P1/P2, or E is unreachable."""
        src = generate_probe_source("CAAParmProbe")
        self.assertIn("P1_parm_panel", src)
        self.assertIn("P2_double_click_edit", src)
        self.assertIn("GetAllChildren", src)
        self.assertIn("CATIEdit.h", src)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestFormFeatureVerifier)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    if result.wasSuccessful():
        print(f"\nForm Feature Verifier: {result.testsRun}/{result.testsRun} tests passed.")
        return True
    return False


if __name__ == "__main__":
    if not main():
        sys.exit(1)
