#!/usr/bin/env python3
"""
CADE Test Suite — Master Runner
================================
Organized by L1-L7 pyramid. Run with: python test_master.py
"""

import subprocess
import sys
import time
import os
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from utils import ensure_utf8_stdio  # noqa: E402

# Force UTF-8 stdio before any print: on a GBK Windows console, printing a
# failing suite's details (em-dash, decoded subprocess \ufffd) would raise
# UnicodeEncodeError and kill the runner, masking the real failure.
ensure_utf8_stdio()

SUITES = {
    # ── L1: Unit Tests ──
    "L1-1 Unit (49)": "test_full_integration.py",
    "L1-2 Icons (14)": "test_icons.py",
    "L1-3 Feature Catalog Sync": "test_feature_catalog_sync.py",
    "L1-4 Token Audit": "test_token_audit.py",
    "L1-5 OSM Catalog Compile": "test_osm_catalog_compile.py",
    "L1-6 Form Feature Developer (Mode A)": "test_form_feature_developer.py",
    "L1-7 Tool Object Developer (Mode B)": "test_tool_object_developer.py",
    "L1-8 Mount Selector Facade": "test_mount_selector.py",
    "L1-9 Form Feature Verifier": "test_form_feature_verifier.py",
    "L1-10 MFF Kernel Routing": "test_mff_kernel_routing.py",
    # ── L2: Integration — Feature modules ──
    "L2-1 Dependency Graph": "test_phase1_enhancements.py",
    "L2-2 Intent Layer": "test_phase2_intents.py",
    "L2-3 Rollback": "test_phase3_rollback.py",
    "L2-3b Byte Rollback": "test_byte_identical_rollback.py",
    "L2-4 Enhanced Intents": "test_phase4_enhanced.py",
    "L2-5 Diagnostics": "test_diagnostics.py",
    "L2-6 FixPlan Executor": "test_fixplan_executor.py",
    "L2-7 Refactor": "test_refactor.py",
    "L2-8 Production Regressions": "test_production_regressions.py",
    # ── L3: End-to-End ──
    "L3-1 E2E Integration": "test_e2e_integration.py",
    # ── L4: Architecture ──
    "L4-1 Architecture (39)": "test_l4_architecture.py",
    # ── L5: Semantic ──
    "L5-1 Semantic (40)": "test_l5_semantic.py",
    # ── L6: Fault Injection ──
    "L6-1 Fault Inject (36)": "test_l6_fault_injection.py",
    # ── L7: Knowledge System ──
    "L7-1 Knowledge (16)": "test_knowledge_system.py",
    # ── L0: Kernel Contract Tests (v3.0) ──
    "L0-1 Kernel API": "test_kernel_public_api.py",
    "L0-2 Requirements": "test_requirements.py",
    "L0-3 Repair Loop": "test_repair_loop.py",
    "L0-4 Routing Coverage": "test_kernel_routing.py",
    "L0-5 Code Verifier": "test_code_verifier.py",
    "L0-6 Token Status": "test_token_status.py",
    "L0-7 SKILL YAML": "test_skill_yaml.py",
    "L1-2 Decomposer": "test_decomposer.py",
    # ── Integration & Coordination ──
    "Int-1 Build & Run": "test_build_and_run.py",
    "Sys-1 CATIA Detection": "test_catia_detection.py",
    "Int-2 Skill-AI": "test_skill_ai_coordination.py",
    # ── Full System ──
    "Full System": "test_full_regression.py",
    # ── Audit ──
    "Cross-Ref Audit": "test_cross_reference.py",
    "Token Optimizer (merged)": "test_token_optimizer.py",
    "CAA Structure": "test_caa_structure.py",
    "Intent Planner": "test_intent_planner.py",
    "AI Integration": "test_ai_integration.py",
    "Deep Audit": "test_deep_audit.py",
    "System Health": "test_system_health.py",
    "Multi-Intent": "test_multi_intent.py",
    "Kernel Edges": "test_kernel_edge_cases.py",
    "UI Scenario": "test_ui_scenario.py",
    # ── Capability Contract (phantom / stale-doc audit) ──
    "Capability Contract": "test_capability_contract.py",
    # ── Retrieval layer (cache / health tripwire) ──
    "Retrieval Benchmark": "test_retrieval_benchmark.py",
    # ── UseCase presence index (official example evidence) ──
    "UseCase Index": "test_usecase_index.py",
    # ── Knowledge retrieval visibility (zero-hit verdict + .dic truth) ──
    "Knowledge Visibility": "test_knowledge_visibility.py",
    # ── Sample Data Index (built-in .CATPart/.CATProduct ground truth) ──
    "Sample Data Index": "test_sample_data.py",
    "UI Clarifier": "test_ui_generator_clarifier.py",
    # ── MCP stdio contract (spawns the real server on a GBK code page) ──
    "MCP Stdio Encoding": "test_mcp_stdio_encoding.py",
    # ── Official call chain explorer (evidence-grounded CAA workflow recovery) ──
    "Call Chain Explorer": "test_chain_explorer.py",
    # ── CATBatch descriptor path (distinct from CNEXT -batch -macro) ──
    "CAA Batch": "test_caa_batch.py",
    # ── Intent gate (pre-commit/commit-msg declaration checkpoint) ──
    "Intent Gate": "test_intent_gate.py",
    # ── P0 intent routing and runtime evidence (formal master entry) ──
    "P0 Intent Routing": "test_kernel_domain_routing.py",
    "P0 Runtime Evidence": "test_runtime_layered_verification.py",
    "P0-2 OM Activation": "test_om_activation_driver.py",
    "Runtime View Architecture & Rollback": "test_runtime_view_architecture_and_rollback.py",
    # ── Previously off the master chain. Each exits non-zero on failure,
    #    so an empty verify string plus that exit code is the gate.
    "Brownfield Analysis": "test_brownfield_analysis.py",
    "Build Error Association": "test_build_error_association.py",
    "Build Provenance Integration": "test_build_provenance_integration.py",
    "Changeset Postconditions": "test_changeset_postconditions.py",
    "Changeset Preconditions": "test_changeset_preconditions.py",
    "Header Window": "test_header_window.py",
    "Invocation Telemetry": "test_invocation_telemetry.py",
    "Maintenance Context": "test_maintenance_context.py",
    "MCP Apply Changeset": "test_mcp_apply_changeset.py",
    "MCP Execute Plan": "test_mcp_execute_plan.py",
    "P3a Extras Changeset": "test_p3a_extras_changeset.py",
    "P54 Boundary Exposure": "test_p54_boundary_exposure.py",
    "Provenance Guard": "test_provenance_guard.py",
    "Runtime Feedback": "test_runtime_feedback.py",
    "Runtime Verification": "test_runtime_verification.py",
    "Usecase Snippet": "test_usecase_snippet.py",
    # ── A/B package: mount rules, orchestration, and the C2/C3/E5 evidence
    #    chain. These were deliberately unregistered while the package route
    #    was still being built; the route is now registered, so the guards
    #    that protect it belong on the master chain.
    "Package Mount Rules": "test_package_mount_rules.py",
    "Package Orchestrator": "test_package_orchestrator.py",
    "Package C2 Evidence": "test_package_c2_evidence.py",
    "Package C3 Evidence": "test_package_c3_evidence.py",
    "Package E5 Driver": "test_package_e5_driver.py",
    "Workshop Application": "test_workshop_application.py",
    # ── Template include completeness (C2027 / C2065 regression guards) ──
    "Template Include Guards": "test_template_include_guards.py",
    # ── Write-epoch snapshot invalidation (ActionContext TTL regression guard) ──
    "Snapshot Invalidation": "test_snapshot_invalidation.py",
    # ── Strict GBK/UTF-8 text encoding (no silent U+FFFD replacement) ──
    "Text Encoding": "test_text_encoding.py",
    # ── CAA-RIG deterministic topology & Imakefile declaration graph ──
    "Workspace RIG": "test_workspace_rig.py",
    # ── Phase 2: ECRCL + cost-aware stopping + offline rule distillation ──
    "Phase 2 Convergence": "test_phase2_convergence.py",
    }

SKIP_SLOW = {"Int-1 Build & Run"}  # Skips CATIA start/stop in quick mode

# Suites that need a shared CNEXT instance (start once, stop after all)
NEEDS_CNEXT = {"Int-1 Build & Run", "Full System", "Kernel Edges", "UI Scenario"}

VERIFY_STRINGS = {
    "test_full_integration.py": "ALL TESTS PASSED",
    "test_icons.py": "",
    "test_feature_catalog_sync.py": "ALL CATALOG SYNC CHECKS PASSED",
    "test_osm_catalog_compile.py": "ALL OSM CATALOG COMPILE TESTS PASSED",
    "test_form_feature_developer.py": "Form Feature Developer: 11/11 tests passed.",
    "test_tool_object_developer.py": "Tool Object Developer: 7/7 tests passed.",
    "test_mount_selector.py": "Mount Selector Facade: 6/6 tests passed.",
    "test_form_feature_verifier.py": "Form Feature Verifier: 15/15 tests passed.",
    "test_mff_kernel_routing.py": "MFF Kernel Routing: 8/8 tests passed.",
    "test_token_audit.py": "",
    "test_phase1_enhancements.py": "Phase 1 Enhancement Tests Complete",
    "test_phase2_intents.py": "Intent Layer implementation verified",
    "test_phase3_rollback.py": "Rollback system verified",
    "test_byte_identical_rollback.py": "ALL BYTE-IDENTICAL ROLLBACK TESTS PASSED",
    "test_phase4_enhanced.py": "Phase 4 enhancements verified",
    "test_diagnostics.py": "100%",
    "test_fixplan_executor.py": "100%",
    "test_refactor.py": "100%",
    "test_production_regressions.py": "All production regression tests passed",
    "test_e2e_integration.py": "passed",
    "test_l4_architecture.py": "100%",
    "test_l5_semantic.py": "100%",
    "test_l6_fault_injection.py": "100%",
    "test_knowledge_system.py": "ALL CHECKS PASSED",
    "test_kernel_public_api.py": "passed",
    "test_requirements.py": "passed",
    "test_repair_loop.py": "passed",
    "test_kernel_routing.py": "passed",
    "test_code_verifier.py": "passed",
    "test_token_status.py": "passed",
    "test_skill_yaml.py": "passed",
    "test_decomposer.py": "passed",
    "test_build_and_run.py": "All Build Time & Run Time commands working",
    "test_skill_ai_coordination.py": "Perfect —",
    "test_full_regression.py": "ALL TESTS PASSED",
    "test_cross_reference.py": "ALL CROSS-REFERENCES CONSISTENT",
    "test_token_optimizer.py": "All token optimizer tests passed",
    "test_caa_structure.py": "All CAA standard paths verified",
    "test_intent_planner.py": "All Planner tests passed",
    "test_ai_integration.py": "AI can seamlessly use ALL CADE APIs",
    "test_deep_audit.py": "ALL REFERENCES CONSISTENT",
    "test_system_health.py": "",
    "test_multi_intent.py": "All multi-intent tests passed",
    "test_kernel_edge_cases.py": "All kernel edge case tests passed",
    "test_ui_scenario.py": "ALL REAL-WORLD UI TESTS PASSED",
    "test_capability_contract.py": "CAPABILITY CONTRACT OK",
    "test_retrieval_benchmark.py": "passed",
    "test_usecase_index.py": "USECASE INDEX OK",
    "test_knowledge_visibility.py": "KNOWLEDGE VISIBILITY OK",
    "test_sample_data.py": "SAMPLE DATA ACCEPTANCE OK",
    "test_ui_generator_clarifier.py": "passed",
    "test_mcp_stdio_encoding.py": "passed",
    "test_chain_explorer.py": "checks passed",
    "test_intent_gate.py": "INTENT GATE OK",
    "test_kernel_domain_routing.py": "ALL PASS",
    "test_runtime_layered_verification.py": "ALL PASS",
    "test_om_activation_driver.py": "ALL PASS",
    "test_runtime_view_architecture_and_rollback.py": "ALL PASS",
    "test_package_mount_rules.py": "Package Mount Rules: 15/15 tests passed.",
    "test_package_orchestrator.py": "Package orchestrator: 8/8 tests passed.",
    "test_package_c2_evidence.py": "C2 evidence: 15/15 tests passed.",
    "test_package_c3_evidence.py": "C3 evidence: 20/20 tests passed.",
    "test_package_e5_driver.py": "E5 driver: 15/15 tests passed.",
    "test_workshop_application.py": "Workshop Application Tests Complete: 62/62 passed.",
    "test_template_include_guards.py": "ALL TESTS PASSED",
    "test_snapshot_invalidation.py": "ALL SNAPSHOT INVALIDATION TESTS PASSED",
    "test_text_encoding.py": "passed",
    "test_workspace_rig.py": "WORKSPACE RIG TESTS:",
    "test_phase2_convergence.py": "PHASE 2 CONVERGENCE TESTS:",
    }


def run(quick: bool = False):
    passed = 0
    failed = 0
    total_time = 0
    cnext_started = False

    # Child test scripts print unicode (CJK, em-dash, status glyphs). On a GBK
    # Windows console they inherit the GBK code page and crash inside their own
    # print() with UnicodeEncodeError. Force UTF-8 mode in every child via env
    # so the suite result reflects the real test outcome, not an encoding crash.
    child_env = dict(os.environ)
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["CADE_MASTER_RUNNER"] = "1"

    print("=" * 70)
    print("  CADE Test Suite — Master Runner")
    print(f"  Python {sys.version.split()[0]} | {time.strftime('%Y-%m-%d %H:%M')}")
    print(f"  Mode: {'QUICK (skip slow)' if quick else 'FULL'}")
    print("=" * 70)

    for label, script in SUITES.items():
        script_path = SKILL_ROOT / "tests" / script

        if quick and label in SKIP_SLOW:
            print(f"\n  [SKIP] {label:<30s} (quick mode)")
            continue

        print(f"\n  [{label}]", end="", flush=True)

        # Shared CNEXT: start once before first CNEXT-dependent suite.
        # Only ever start into an empty slot. start_catia_runtime() stops any
        # CNEXT it finds, so calling it while the user has a session open would
        # close that session (and its unsaved work) just to run tests. Skip the
        # pre-start instead: the suites in NEEDS_CNEXT tolerate a missing
        # instance, and the one that really drives CATIA (test_build_and_run)
        # manages its own lifecycle and is only reached with
        # --allow-catia-lifecycle.
        if not cnext_started and label in NEEDS_CNEXT and not quick:
            try:
                sys.path.insert(0, str(SKILL_ROOT / "skills"))
                from run import check_process_running, start_catia_runtime
                if check_process_running("CNEXT.exe"):
                    print("\n  [INFO] CATIA already running — not pre-starting a "
                          "shared instance (would close the existing session)")
                else:
                    r = start_catia_runtime()
                    if r.get("status") in ("started", "launching"):
                        cnext_started = True
            except Exception:
                pass

        t0 = time.time()
        command = [sys.executable, str(script_path)]
        if quick and script in {"test_full_regression.py", "test_ai_integration.py"}:
            command.append("--quick")

        try:
            r = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                env=child_env,
            )
        except subprocess.TimeoutExpired:
            print(f" TIMEOUT")
            failed += 1
            continue

        t1 = time.time()
        total_time += t1 - t0

        check_str = VERIFY_STRINGS.get(script, "")
        # P3-003 fix: require both returncode==0 AND expected output
        if r.returncode != 0:
            ok = False
        elif check_str:
            ok = check_str in r.stdout
        else:
            ok = True  # No verify string + exit 0 = pass

        if ok:
            passed += 1
            print(f" PASS ({t1 - t0:.1f}s)")
        else:
            failed += 1
            tail = (r.stderr or r.stdout)[-120:].replace("\n", " ")[:100]
            print(f" FAIL ({t1 - t0:.1f}s) — {tail}")

    # Stop shared CNEXT if started
    if cnext_started:
        try:
            from run import stop_catia
            stop_catia(force=False)
        except Exception:
            pass

    # Summary
    total = passed + failed
    print("\n" + "=" * 70)
    print(f"  RESULT: {passed}/{total} suites ({passed / total * 100:.0f}%)")
    print(f"  Time:   {total_time:.0f}s")
    print("=" * 70)

    if failed == 0:
        print("\n  >>> ALL SUITES PASSED <<<")
    else:
        print(f"\n  >>> {failed} SUITE(S) FAILED <<<")

    return failed == 0


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="CADE Master Test Runner")
    parser.add_argument(
        "--quick", action="store_true", help="Skip slow tests (CATIA start/stop)"
    )
    args = parser.parse_args()

    ok = run(quick=args.quick)
    sys.exit(0 if ok else 1)
