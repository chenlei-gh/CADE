#!/usr/bin/env python3
"""
CADE Test Suite — Master Runner
================================
Organized by L1-L7 pyramid.

Examples:
    python test_master.py                     # full serial run
    python test_master.py --quick             # skip slow CATIA lifecycle tests
    python test_master.py --quick -j 4        # parallelize safe suites, then serial-only
    python test_master.py --only verifier     # filter by label or script substring
    python test_master.py --changed           # run tests impacted by git changes
    python test_master.py --changed --base origin/main
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time

SKILL_ROOT = Path(__file__).parent.parent
REPO_ROOT = SKILL_ROOT.parent.parent.parent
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
    "L0-8 Decomposer": "test_decomposer.py",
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
    # ── Phase 1 Reliability: R01-R06 fault injection & contract guards ──
    "Phase 1 Reliability": "test_phase1_reliability.py",
    # ── Phase 3 Delivery: traceability, L3 diagnostics, pack_runtime, resume ──
    "Phase 3 Delivery": "test_phase3_delivery.py",
    # ── Phase 4 Fault Replay: declarative desensitized regression replay ──
    "Phase 4 Fault Replay": "test_phase4_replay.py",
}

_TIER_T0_SCRIPTS = {
    "test_capability_contract.py",
    "test_cross_reference.py",
    "test_deep_audit.py",
    "test_skill_yaml.py",
    "test_caa_structure.py",
    "test_template_include_guards.py",
    "test_p54_boundary_exposure.py",
    "test_kernel_public_api.py",
}
_TIER_T2_SCRIPTS = {
    "test_e2e_integration.py",
    "test_phase3_rollback.py",
    "test_byte_identical_rollback.py",
    "test_phase3_delivery.py",
    "test_phase4_replay.py",
    "test_mcp_stdio_encoding.py",
    "test_mcp_apply_changeset.py",
    "test_mcp_execute_plan.py",
    "test_intent_gate.py",
    "test_osm_catalog_compile.py",
    "test_feature_catalog_sync.py",
    "test_build_provenance_integration.py",
    "test_runtime_view_architecture_and_rollback.py",
}
_TIER_T3_SCRIPTS = {
    "test_build_and_run.py",
    "test_full_regression.py",
    "test_ui_scenario.py",
    "test_catia_detection.py",
}


def _suite_tier(script: str) -> str:
    if script in _TIER_T0_SCRIPTS:
        return "T0"
    if script in _TIER_T3_SCRIPTS:
        return "T3"
    if script in _TIER_T2_SCRIPTS:
        return "T2"
    return "T1"

SKIP_SLOW = {"Int-1 Build & Run"}  # Skips CATIA start/stop in quick mode

# Suites that need a shared CNEXT instance (start once, stop after all)
NEEDS_CNEXT = {"Int-1 Build & Run", "Full System", "UI Scenario"}

# Suites kept serial under -j > 1 because they touch CNEXT, global CACHE_DIR
# globs, or shared runtime/cache environment variables.
SERIAL_ONLY_SCRIPTS = {
    "test_build_and_run.py",
    "test_full_integration.py",
    "test_full_regression.py",
    "test_icons.py",
    "test_invocation_telemetry.py",
    "test_kernel_routing.py",
    "test_mcp_execute_plan.py",
    "test_p54_boundary_exposure.py",
    "test_production_regressions.py",
    "test_skill_ai_coordination.py",
    "test_system_health.py",
    "test_ui_scenario.py",
}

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
    "test_phase1_enhancements.py": "Phase 1 Enhancement Tests Complete",
    "test_phase2_intents.py": "Intent Layer implementation verified",
    "test_phase3_rollback.py": "Rollback system verified!",
    "test_byte_identical_rollback.py": "ALL BYTE-IDENTICAL ROLLBACK TESTS PASSED",
    "test_phase4_enhanced.py": "Phase 4 enhancements verified",
    "test_diagnostics.py": "(100%)",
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
    "test_phase1_reliability.py": "Phase 1 Reliability:",
    "test_phase3_delivery.py": "Phase 3 Delivery:",
    "test_phase4_replay.py": "Phase 4 Fault Replay:",
}


def _collect_changed_files(base: str | None = None) -> list[str] | None:
    """Return repository-relative changed paths, or None if git fails."""
    changed: set[str] = set()
    cmds = []
    if base:
        cmds.append(["git", "--no-pager", "diff", "--name-only", f"{base}...HEAD"])
    cmds.extend([
        ["git", "--no-pager", "diff", "--name-only", "HEAD"],
        ["git", "--no-pager", "diff", "--cached", "--name-only"],
        ["git", "--no-pager", "ls-files", "--others", "--exclude-standard"],
    ])
    for cmd in cmds:
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except Exception:
            return None
        if proc.returncode != 0:
            return None
        for line in proc.stdout.splitlines():
            line = line.strip()
            if line:
                changed.add(line)
    return sorted(changed)


_NON_CODE_EXTENSIONS = {".md", ".rst", ".png", ".jpg", ".jpeg", ".svg", ".gif", ".ico"}


def _has_code_changes(changed_files: list[str] | None) -> bool:
    """Return True if any changed file is code/config/template rather than pure docs/media."""
    if not changed_files:
        return False
    for rel in changed_files:
        norm = rel.replace("\\", "/").lower()
        name = Path(norm).name
        if name in {"license", "license.md", ".gitignore", ".gitattributes"}:
            continue
        if Path(norm).suffix in _NON_CODE_EXTENSIONS:
            continue
        return True
    return False


def _select_changed_scripts(base: str | None = None) -> tuple[set[str] | None, str, list[str] | None]:
    """Use scripts/static_audit.py:find_impacted_tests to select suite scripts."""
    changed = _collect_changed_files(base=base)
    if changed is None:
        return None, "git diff unavailable — falling back to full suite", None
    if not changed:
        return set(), "no changed files detected", []

    sa_path = REPO_ROOT / "scripts" / "static_audit.py"
    if not sa_path.is_file():
        return None, "scripts/static_audit.py not found — falling back to full suite", changed

    try:
        spec = importlib.util.spec_from_file_location("cade_static_audit", str(sa_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        impact = mod.find_impacted_tests(changed, tests_dir=SKILL_ROOT / "tests")
    except Exception as exc:
        return None, f"find_impacted_tests failed ({exc}) — falling back to full suite", changed

    selected = {
        Path(rel).name for rel in impact.get("impacted_tests", [])
    }
    return selected, f"{len(changed)} changed file(s) -> {len(selected)} impacted test(s)", changed


def _run_one_suite(label: str, script: str, quick: bool, child_env: dict) -> dict:
    script_path = SKILL_ROOT / "tests" / script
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
        return {
            "label": label,
            "script": script,
            "status": "TIMEOUT",
            "ok": False,
            "elapsed": time.time() - t0,
            "detail": "exceeded 300s timeout",
        }

    elapsed = time.time() - t0
    check_str = VERIFY_STRINGS.get(script, "")
    if r.returncode != 0:
        ok = False
        detail = (r.stderr or r.stdout)[-160:].replace("\n", " ")[:120]
    elif check_str and check_str not in r.stdout:
        ok = False
        detail = f"missing verify marker {check_str!r}"
    else:
        ok = True
        detail = ""

    return {
        "label": label,
        "script": script,
        "status": "PASS" if ok else "FAIL",
        "ok": ok,
        "elapsed": elapsed,
        "detail": detail,
    }


def _filter_suites(
    quick: bool,
    only: list[str] | None,
    changed_scripts: set[str] | None,
    tiers: set[str] | None = None,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    patterns = []
    if only:
        for item in only:
            for part in item.split(","):
                p = part.strip().lower()
                if p:
                    patterns.append(p)

    selected = []
    skipped = []
    for label, script in SUITES.items():
        if quick and label in SKIP_SLOW:
            skipped.append((label, "quick mode"))
            continue
        if tiers is not None and _suite_tier(script) not in tiers:
            skipped.append((label, f"tier {_suite_tier(script)}"))
            continue
        if changed_scripts is not None and script not in changed_scripts:
            continue
        if patterns:
            haystack = f"{label} {script}".lower()
            if not any(p in haystack for p in patterns):
                continue
        selected.append((label, script))
    return selected, skipped


def run(
    quick: bool = False,
    jobs: int = 1,
    only: list[str] | None = None,
    changed: bool = False,
    base: str | None = None,
    tier: list[str] | None = None,
):
    wall_t0 = time.time()
    cnext_started = False

    valid_tiers = {"T0", "T1", "T2", "T3"}
    tiers: set[str] | None = None
    if tier:
        parsed_tiers: set[str] = set()
        for item in tier:
            for part in item.split(","):
                t = part.strip().upper()
                if not t:
                    continue
                if t not in valid_tiers:
                    print(f"  [ERROR] Invalid --tier value: {t!r} (expected one of T0, T1, T2, T3)")
                    return False
                parsed_tiers.add(t)
        if parsed_tiers:
            tiers = parsed_tiers

    # Child test scripts print unicode (CJK, em-dash, status glyphs). On a GBK
    # Windows console they inherit the GBK code page and crash inside their own
    # print() with UnicodeEncodeError. Force UTF-8 mode in every child via env
    # so the suite result reflects the real test outcome, not an encoding crash.
    child_env = dict(os.environ)
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["CADE_MASTER_RUNNER"] = "1"

    changed_scripts: set[str] | None = None
    changed_note = ""
    changed_files: list[str] | None = None
    if changed:
        changed_scripts, changed_note, changed_files = _select_changed_scripts(base=base)

    selected, skipped = _filter_suites(
        quick=quick, only=only, changed_scripts=changed_scripts, tiers=tiers
    )
    fallback_note = ""
    if not selected and changed and not only and not tiers and _has_code_changes(changed_files):
        fallback_note = (
            "code/config changes matched no runnable suite under --changed "
            "— falling back to full suite"
        )
        selected, skipped = _filter_suites(quick=quick, only=None, changed_scripts=None, tiers=None)
    jobs = max(1, int(jobs))

    print("=" * 70)
    print("  CADE Test Suite — Master Runner")
    print(f"  Python {sys.version.split()[0]} | {time.strftime('%Y-%m-%d %H:%M')}")
    mode_parts = ["QUICK (skip slow)" if quick else "FULL"]
    if jobs > 1:
        mode_parts.append(f"jobs={jobs}")
    if tiers:
        mode_parts.append(f"tier={','.join(sorted(tiers))}")
    if changed:
        mode_parts.append("changed")
    if only:
        mode_parts.append(f"only={','.join(only)}")
    print(f"  Mode: {' | '.join(mode_parts)}")
    if changed_note:
        print(f"  Selection: {changed_note}")
    if fallback_note:
        print(f"  [WARN] {fallback_note}")
    print("=" * 70)

    for label, reason in skipped:
        print(f"\n  [SKIP] {label:<30s} ({reason})")

    if not selected:
        if only:
            print(f"\n  [ERROR] --only matched no suites (patterns: {','.join(only)}).")
            print(f"  RESULT: 0/0 executed, {len(skipped)} skipped")
            return False
        if changed and changed_files is not None and not changed_files:
            print("\n  [SKIP] No changed files detected — nothing to run.")
            print(f"  RESULT: 0/0 executed, {len(skipped)} skipped")
            return True
        if changed and changed_files is not None and not _has_code_changes(changed_files):
            print("\n  [SKIP] Only non-code/documentation changes detected — nothing to run.")
            print(f"  RESULT: 0/0 executed, {len(skipped)} skipped")
            return True
        print("\n  [ERROR] No matching suites to run.")
        print(f"  RESULT: 0/0 executed, {len(skipped)} skipped")
        return False

    results: dict[str, dict] = {}
    parallel_batch: list[tuple[str, str]] = []
    serial_batch: list[tuple[str, str]] = []
    if jobs > 1:
        for item in selected:
            label, script = item
            if label in NEEDS_CNEXT or script in SERIAL_ONLY_SCRIPTS:
                serial_batch.append(item)
            else:
                parallel_batch.append(item)
    else:
        serial_batch = list(selected)

    if parallel_batch:
        print(f"\n  [Parallel phase: {len(parallel_batch)} suite(s), workers={jobs}]")
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = {
                pool.submit(_run_one_suite, label, script, quick, child_env): (label, script)
                for label, script in parallel_batch
            }
            for fut in as_completed(futs):
                res = fut.result()
                results[res["label"]] = res
                if res["ok"]:
                    print(f"  [{res['label']}] PASS ({res['elapsed']:.1f}s)", flush=True)
                elif res["status"] == "TIMEOUT":
                    print(f"  [{res['label']}] TIMEOUT", flush=True)
                else:
                    print(f"  [{res['label']}] FAIL ({res['elapsed']:.1f}s) — {res['detail']}", flush=True)

    if serial_batch:
        if parallel_batch:
            print(f"\n  [Serial phase: {len(serial_batch)} suite(s)]")
        for label, script in serial_batch:
            print(f"\n  [{label}]", end="", flush=True)

            # Shared CNEXT: start once before first CNEXT-dependent suite.
            # Only ever start into an empty slot so we never close a user session.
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

            res = _run_one_suite(label, script, quick, child_env)
            results[label] = res
            if res["ok"]:
                print(f" PASS ({res['elapsed']:.1f}s)")
            elif res["status"] == "TIMEOUT":
                print(" TIMEOUT")
            else:
                print(f" FAIL ({res['elapsed']:.1f}s) — {res['detail']}")

    # Stop shared CNEXT if started
    if cnext_started:
        try:
            from run import stop_catia
            stop_catia(force=False)
        except Exception:
            pass

    ordered_results = [results[label] for label, _ in selected if label in results]
    passed = sum(1 for r in ordered_results if r["ok"])
    failed_items = [r for r in ordered_results if not r["ok"]]
    failed = len(failed_items)
    total = passed + failed
    sum_time = sum(r["elapsed"] for r in ordered_results)
    wall_time = time.time() - wall_t0

    # Summary
    print("\n" + "=" * 70)
    print(f"  RESULT: {passed}/{total} executed ({passed / total * 100:.0f}%), {len(skipped)} skipped")
    tier_run = {t: 0 for t in ("T0", "T1", "T2", "T3")}
    tier_skip = {t: 0 for t in ("T0", "T1", "T2", "T3")}
    for _, sc in selected:
        tier_run[_suite_tier(sc)] += 1
    for lbl, _ in skipped:
        sc = SUITES.get(lbl, "")
        if sc:
            tier_skip[_suite_tier(sc)] += 1
    tier_summary = " | ".join(
        f"{t}:{tier_run[t]} run/{tier_skip[t]} skip" for t in ("T0", "T1", "T2", "T3")
    )
    print(f"  Tiers:  {tier_summary}")
    if jobs > 1:
        print(f"  Time:   wall {wall_time:.1f}s (suite sum {sum_time:.1f}s)")
    else:
        print(f"  Time:   {wall_time:.1f}s")

    # Slowest Top-10
    top_n = sorted(ordered_results, key=lambda r: r["elapsed"], reverse=True)[:10]
    if top_n:
        print("  Slowest:")
        for r in top_n:
            print(f"    {r['elapsed']:6.1f}s  {r['label']} ({r['script']})")

    if failed_items:
        print("  Failed:")
        for r in failed_items:
            print(f"    - {r['label']} ({r['script']}): {r['status']} — {r['detail']}")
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
    parser.add_argument(
        "-j", "--jobs", type=int, default=1,
        help="Parallel worker count for safe suites (default: 1)",
    )
    parser.add_argument(
        "--only", action="append", default=None,
        help="Run only suites matching substring (label or script; repeatable/comma-separated)",
    )
    parser.add_argument(
        "--changed", action="store_true",
        help="Select suites impacted by git changes via scripts/static_audit.py",
    )
    parser.add_argument(
        "--base", default=None,
        help="Optional git ref for --changed (diffs <base>...HEAD plus working tree)",
    )
    parser.add_argument(
        "--tier", action="append", default=None,
        help="Run only suites in given tier(s): T0, T1, T2, T3 (repeatable/comma-separated)",
    )
    args = parser.parse_args()

    ok = run(
        quick=args.quick,
        jobs=args.jobs,
        only=args.only,
        changed=args.changed,
        base=args.base,
        tier=args.tier,
    )
    sys.exit(0 if ok else 1)
