"""
CAA Repair Loop
================
Automated fix-retry loop for CAA workspace issues.

Design principle:
  Try to fix automatically, but know when to stop.
  Escalate to human after max retries.

Two-phase diagnosis:
  1. Static  — naming, includes, macros (fast, no tools)
  2. Build   — mkmk compilation (slow but catches real errors)

Repair loop:
  diagnose → preview → confirm → apply → verify → repeat

Rollback: every fix is applied through its own ChangeSet, and ChangeSet.apply()
persists a BackupManager backup under <workspace>/.caa_backups before writing.
The ids land in RepairResult.backup_ids (newest last); undoing a whole run means
calling backup.rollback_operation() on them in reverse order.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from changeset import ChangeSet, Patch
from repair_convergence import (
    ConvergenceTracker,
    classify_flip_tier_shift,
    cluster_root_causes,
    compact_clusters,
    diagnostic_identity,
    diagnostic_tier,
)
from utils import read_text_strict


# ─── RepairState ──────────────────────────────────────────────────


class RepairState(Enum):
    IN_PROGRESS = "in_progress"
    FIXED = "fixed"
    NO_ISSUES = "no_issues"
    ESCALATED = "escalated"
    FAILED = "failed"
    PREVIEW = "preview"  # New: dry-run mode


# ─── RepairResult ─────────────────────────────────────────────────


@dataclass
class RepairResult:
    """Result of a repair loop execution"""
    state: RepairState
    attempts: int = 0
    fixes_applied: int = 0
    message: str = ""
    details: List[Dict[str, Any]] = field(default_factory=list)
    preview: List[Dict[str, Any]] = field(default_factory=list)  # New
    # Rollback points for the fixes this run applied, in apply order. One id
    # per fix: each fix_plan is applied through its own ChangeSet, so a run
    # that fixes N issues mints N independent BackupManager backups. Undoing
    # the whole run therefore means rolling these back in reverse order.
    # Empty when nothing was applied — do not advertise a restore path then.
    backup_ids: List[str] = field(default_factory=list)
    diagnostics: List[Dict[str, Any]] = field(default_factory=list)  # raw findings
    root_cause_clusters: List[Dict[str, Any]] = field(default_factory=list)
    stop_reason: Optional[str] = None
    budget_report: Dict[str, Any] = field(default_factory=dict)

    def is_success(self) -> bool:
        return self.state in (RepairState.FIXED, RepairState.NO_ISSUES)

    def to_dict(self) -> dict:
        d = {
            "state": self.state.value,
            "attempts": self.attempts,
            "fixes_applied": self.fixes_applied,
            "message": self.message,
            "success": self.is_success(),
        }
        if self.preview:
            d["preview"] = self.preview
        if self.backup_ids:
            d["backup_ids"] = self.backup_ids
        if self.details:
            d["details"] = self.details
        if self.diagnostics:
            d["diagnostics"] = self.diagnostics
        if self.root_cause_clusters:
            d["root_cause_clusters"] = self.root_cause_clusters
        if self.stop_reason:
            d["stop_reason"] = self.stop_reason
        if self.budget_report:
            d["budget_report"] = self.budget_report
        return d


# ─── RepairLoop ───────────────────────────────────────────────────


class RepairLoop:
    """
    Automated repair loop with retry.

    Flow:
      1. Static diagnosis (fast) — naming, includes, macros
      2. Build diagnosis (slow) — mkmk compilation errors
      3. If no issues → NO_ISSUES
      4. If auto-fixable issues → show preview → backup → apply → verify
      5. If unfixable after max retries → ESCALATED

    MAX_RETRIES = 3
    """

    MAX_RETRIES = 3

    def __init__(
        self,
        workspace_root: Path,
        preview: bool = False,
        with_build: bool = False,
        entrypoint: str = "repair_cli",
        orchestrated_by_kernel: bool = False,
        time_budget_s: Optional[float] = 600.0,
        max_build_calls: Optional[int] = None,
        max_stagnation: int = 2,
    ):
        self.workspace_root = Path(workspace_root)
        self._preview_mode = preview
        self._with_build = with_build  # New: run mkmk for real errors
        self._entrypoint = entrypoint
        self._orchestrated_by_kernel = orchestrated_by_kernel
        self._time_budget_s = time_budget_s
        self._max_build_calls = max_build_calls
        self._max_stagnation = max_stagnation
        self._state = RepairState.IN_PROGRESS
        self._attempts = 0
        self._fixes_applied = 0
        self._details: List[Dict[str, Any]] = []
        # Rollback ids minted by apply() for the fixes that succeeded, in
        # order. Populated on the fly — only real ids from successful applies
        # are recorded, so an unattempted or rejected fix contributes none.
        self._backup_ids: List[str] = []
        # Trajectory dedup (failed-patch signatures already tried in this run)
        # so the retry loop never repeats an identical ineffective mutation.
        self._tried_signatures: set = set()

    def run(self) -> RepairResult:
        """
        Execute the repair loop.

        If preview=True, analyzes but does not modify files.
        If with_build=True, runs mkmk to find real compilation errors.

        Returns:
            RepairResult with final state and stats
        """
        if not self.workspace_root.exists():
            return RepairResult(
                state=RepairState.FAILED,
                attempts=0,
                message=f"Workspace does not exist: {self.workspace_root}",
            )

        # ── Collect issues from both sources ──
        tracker = ConvergenceTracker(
            time_budget_s=self._time_budget_s,
            max_build_calls=self._max_build_calls,
            max_stagnation=self._max_stagnation,
        )
        all_diagnostics = []
        all_preview_items = []

        # Static diagnosis (always run, fast)
        static = self._diagnose_static()
        all_diagnostics.extend(static.get("diagnostics", []))

        # Build diagnosis (optional, slow but real)
        if self._with_build:
            pre_stop = tracker.check_pre_build()
            if pre_stop is not None:
                self._state = RepairState.ESCALATED
                return RepairResult(
                    state=RepairState.ESCALATED,
                    attempts=0,
                    message=(
                        f"Stopped before initial build diagnosis: {pre_stop}. "
                        f"Elapsed {tracker.elapsed_s():.1f}s."
                    ),
                    stop_reason=pre_stop,
                    budget_report=tracker.report(),
                )
            tracker.record_build_call()
            build = self._diagnose_build()
            all_diagnostics.extend(build.get("diagnostics", []))

        # ECRCL: group diagnostics into prioritized root-cause clusters
        cluster_report = cluster_root_causes(all_diagnostics)
        clusters_compact = compact_clusters(cluster_report)
        tracker.seed_initial(all_diagnostics, cluster_report["cluster_count"])

        # Order auto-fixable candidates by root-cause tier (Tier 0/1 first)
        # so fixes target foundational blockers before downstream symptoms.
        auto_fixable = sorted(
            (d for d in all_diagnostics if d.get("auto_fixable")),
            key=diagnostic_tier,
        )
        manual_only = [d for d in all_diagnostics if not d.get("auto_fixable")]
        total_issues = len(all_diagnostics)

        if total_issues == 0:
            self._state = RepairState.NO_ISSUES
            note = ""
            if not self._with_build:
                note = (
                    " (static analysis only — run with --with-build to check "
                    "real mkmk compilation)"
                )
            return RepairResult(
                state=RepairState.NO_ISSUES,
                attempts=1,
                message=f"No issues found{note}",
                budget_report=tracker.report(),
            )

        # ── Build preview ──
        for d in auto_fixable:
            fix_plan = d.get("fix_plan", {})
            item = {
                "problem": d.get("message", ""),
                "file": d.get("file", ""),
                "severity": d.get("severity", "error"),
                "action": fix_plan.get("action", ""),
                "will_change": fix_plan.get("file", ""),
            }
            all_preview_items.append(item)

        # ── Preview mode: return without modifying ──
        if self._preview_mode:
            self._state = RepairState.PREVIEW
            return RepairResult(
                state=RepairState.PREVIEW,
                attempts=1,
                message=(
                    f"Found {total_issues} issue(s) in {cluster_report['cluster_count']} "
                    f"root-cause cluster(s): {len(auto_fixable)} auto-fixable, "
                    f"{len(manual_only)} require manual intervention. "
                    f"Preview only — no files modified."
                ),
                preview=all_preview_items,
                diagnostics=all_diagnostics,
                root_cause_clusters=clusters_compact,
                budget_report=tracker.report(),
            )

        # ── No auto-fixable issues ──
        if len(auto_fixable) == 0:
            self._state = RepairState.ESCALATED
            return RepairResult(
                state=RepairState.ESCALATED,
                attempts=1,
                message=(
                    f"Found {total_issues} issue(s) in {cluster_report['cluster_count']} "
                    f"root-cause cluster(s), none are auto-fixable. "
                    f"Manual intervention needed."
                ),
                preview=all_preview_items,
                diagnostics=all_diagnostics,
                root_cause_clusters=clusters_compact,
                stop_reason="no_auto_fixable",
                budget_report=tracker.report(),
            )

        # No workspace-wide snapshot is taken here: every cs.apply() below
        # creates its own BackupManager backup under <workspace>/.caa_backups
        # and returns the id, which is what rollback_operation() consumes.

        # ── Retry loop ──
        previous_diagnostics = list(all_diagnostics)
        stop_reason = None
        for attempt in range(1, self.MAX_RETRIES + 1):
            self._attempts = attempt

            # Apply auto-fixes via ChangeSet (P0-006 fix), skipping any
            # exact fix signature already attempted in a previous iteration.
            fixed_count = 0
            skipped_repeat = 0
            for d in auto_fixable:
                plan = d.get("fix_plan")
                if not plan:
                    continue
                sig = self._fix_plan_signature(plan)
                if sig in self._tried_signatures:
                    skipped_repeat += 1
                    continue
                self._tried_signatures.add(sig)
                try:
                    cs = self._build_fix_changeset(plan)
                    if not cs.is_empty:
                        apply_result = cs.apply(workspace_root=self.workspace_root)
                        if apply_result.get("status") == "applied":
                            fixed_count += 1
                            rollback_id = apply_result.get("rollback_id")
                            if rollback_id:
                                self._backup_ids.append(rollback_id)
                        else:
                            self._details.append({
                                "attempt": attempt,
                                "fix_plan_failed": plan,
                                "apply_result": apply_result,
                            })
                except Exception as e:
                    self._details.append({
                        "attempt": attempt,
                        "fix_plan_error": str(e),
                    })

            self._fixes_applied += fixed_count
            attempt_detail = {
                "attempt": attempt,
                "issues_found": total_issues,
                "root_clusters": cluster_report["cluster_count"],
                "auto_fixable": len(auto_fixable),
                "fixed": fixed_count,
            }
            if skipped_repeat:
                attempt_detail["skipped_repeated_fixes"] = skipped_repeat
            self._details.append(attempt_detail)

            # Verify: re-run build if requested
            if self._with_build:
                pre_stop = tracker.check_pre_build()
                if pre_stop is not None:
                    stop_reason = pre_stop
                    break
                tracker.record_build_call()
                verify = self._diagnose_build()
                remaining = verify.get("diagnostics", [])
                cluster_report = cluster_root_causes(remaining)
                clusters_compact = compact_clusters(cluster_report)
                flip = self._compute_flip_set(previous_diagnostics, remaining)
                tier_shift = classify_flip_tier_shift(flip["fixed"], flip["introduced"])
                attempt_detail["flip_set"] = {
                    "fixed_count": len(flip["fixed"]),
                    "introduced_count": len(flip["introduced"]),
                    "unchanged_count": len(flip["unchanged"]),
                    "regressed": flip["regressed"],
                    "unmasked_downstream": tier_shift["unmasked_downstream"],
                }
                attempt_detail["remaining_clusters"] = cluster_report["cluster_count"]
                if len(remaining) == 0:
                    tracker.record_round(attempt, remaining, 0, fixed_count)
                    self._state = RepairState.FIXED
                    return RepairResult(
                        state=RepairState.FIXED,
                        attempts=attempt,
                        fixes_applied=self._fixes_applied,
                        message=f"Fixed all {fixed_count} issue(s) in {attempt} attempt(s). Build clean.",
                        details=self._details,
                        backup_ids=list(self._backup_ids),
                        budget_report=tracker.report(),
                    )
                if flip["regressed"]:
                    # CAG-Nest Flip-Set gate: stop loops that introduce new
                    # errors instead of shrinking the frontier (note: unmasking
                    # a downstream C++ error behind a fixed header error can
                    # also surface here, so report exact new error details and
                    # tier-shift annotation).
                    self._state = RepairState.ESCALATED
                    tracker.stop_reason = "regression"
                    restore_hint = (
                        "Rollback points (undo in reverse order): "
                        + ", ".join(self._backup_ids)
                        if self._backup_ids
                        else "No changes were applied; nothing to roll back."
                    )
                    new_preview = "; ".join(
                        f"{d.get('code', '')} {d.get('file', '')}: {d.get('message', '')}".strip()
                        for d in flip["introduced"][:3]
                    )
                    unmask_note = (
                        " (note: newly surfaced error is at a deeper compiler tier — likely unmasked after fixing a blocker)"
                        if tier_shift["unmasked_downstream"]
                        else ""
                    )
                    return RepairResult(
                        state=RepairState.ESCALATED,
                        attempts=attempt,
                        fixes_applied=self._fixes_applied,
                        message=(
                            f"Repair introduced {len(flip['introduced'])} new error(s) "
                            f"(fixed {len(flip['fixed'])}); stopping to prevent regression{unmask_note}. "
                            f"New: {new_preview}. {restore_hint}"
                        ),
                        details=self._details,
                        diagnostics=remaining,
                        root_cause_clusters=clusters_compact,
                        stop_reason="regression",
                        backup_ids=list(self._backup_ids),
                        budget_report=tracker.report(),
                    )
                round_stop = tracker.record_round(
                    attempt,
                    remaining,
                    cluster_report["cluster_count"],
                    fixed_count,
                )
                previous_diagnostics = remaining
                if round_stop is not None:
                    stop_reason = round_stop
                    break
                # Refresh auto-fixable candidates from the latest build output
                # ordered by root-cause tier instead of re-running mkmk against
                # stale already-tried plans.
                next_auto_fixable = sorted(
                    (
                        d for d in remaining
                        if d.get("auto_fixable")
                        and d.get("fix_plan")
                        and self._fix_plan_signature(d["fix_plan"]) not in self._tried_signatures
                    ),
                    key=diagnostic_tier,
                )
                if not next_auto_fixable:
                    stop_reason = "no_new_plans"
                    tracker.stop_reason = stop_reason
                    break
                auto_fixable = next_auto_fixable
            elif fixed_count == len(auto_fixable):
                self._state = RepairState.FIXED
                return RepairResult(
                    state=RepairState.FIXED,
                    attempts=attempt,
                    fixes_applied=self._fixes_applied,
                    message=(
                        f"Applied {fixed_count} fix(es) in {attempt} attempt(s). "
                        "Static verification only; build verification was not run."
                    ),
                    details=self._details,
                    backup_ids=list(self._backup_ids),
                    budget_report=tracker.report(),
                )
            elif fixed_count == 0 and skipped_repeat == len(auto_fixable):
                stop_reason = "repeated_plans"
                tracker.stop_reason = stop_reason
                break

        # Stopped early (cost/stagnation/oscillation/no untried plans) or max retries exceeded
        self._state = RepairState.ESCALATED
        if stop_reason is None:
            stop_reason = "max_retries_exceeded"
        tracker.stop_reason = stop_reason
        # Only advertise a restore path when there is actually something to
        # restore: pointing at an id that was never minted sends the user to a
        # backup that does not exist.
        if self._backup_ids:
            restore_hint = (
                "Rollback points (undo in reverse order): "
                + ", ".join(self._backup_ids)
            )
        else:
            restore_hint = "No changes were applied; nothing to roll back."
        stop_prefixes = {
            "no_new_plans": (
                f"Stopped after {self._attempts} attempt(s): "
                "no untried auto-fixable plans remain."
            ),
            "repeated_plans": (
                f"Stopped after {self._attempts} attempt(s): "
                "no untried auto-fixable plans remain."
            ),
            "time_budget_exceeded": (
                f"Stopped after {self._attempts} attempt(s): "
                f"time budget ({self._time_budget_s}s) exceeded."
            ),
            "build_budget_exceeded": (
                f"Stopped after {self._attempts} attempt(s): "
                f"build budget ({self._max_build_calls}) exceeded."
            ),
            "oscillation": (
                f"Stopped after {self._attempts} attempt(s): "
                "diagnostic frontier oscillated back to a prior state."
            ),
            "stagnation": (
                f"Stopped after {self._attempts} attempt(s): "
                f"no root-cause progress for {self._max_stagnation} consecutive round(s)."
            ),
        }
        prefix = stop_prefixes.get(
            stop_reason,
            f"Max retries ({self.MAX_RETRIES}) exceeded.",
        )
        return RepairResult(
            state=RepairState.ESCALATED,
            attempts=self._attempts,
            fixes_applied=self._fixes_applied,
            message=(
                f"{prefix} "
                f"{self._fixes_applied} fix(es) applied. "
                f"Manual review needed. {restore_hint}"
            ),
            details=self._details,
            diagnostics=previous_diagnostics if stop_reason != "max_retries_exceeded" else [],
            root_cause_clusters=clusters_compact,
            stop_reason=stop_reason,
            backup_ids=list(self._backup_ids),
            budget_report=tracker.report(),
        )

    # ─── Diagnosis ────────────────────────────────────────────────

    def _diagnose_static(self) -> dict:
        """Run static workspace diagnostics (fast, no tools)"""
        try:
            from analyzer import WorkspaceAnalyzer
            from diagnostics import DiagnosticsEngine

            # WorkspaceSnapshot(root=...) alone is an EMPTY model — it does
            # not scan the disk. Diagnostics on it silently reported zero
            # issues forever. WorkspaceAnalyzer.analyze() actually discovers
            # frameworks/modules/entities, which is what the checks need.
            snapshot = WorkspaceAnalyzer(Path(self.workspace_root)).analyze()
            engine = DiagnosticsEngine(snapshot)
            engine.run_all()
            return engine.summary()
        except ImportError:
            return {"total": 0, "auto_fixable": 0, "diagnostics": []}
        except Exception:
            return {"total": 0, "auto_fixable": 0, "diagnostics": []}

    def _diagnose_build(self) -> dict:
        """
        Run mkmk build and parse compilation errors.
        Returns diagnostics in the same format as _diagnose_static().
        """
        if self._preview_mode:
            # P4: Preview mode strictly forbids external process execution.
            return {
                "total": 0,
                "auto_fixable": 0,
                "diagnostics": [],
                "note": "Build diagnosis skipped in preview mode to prevent unauthorized subprocess spawn.",
            }
        try:
            from build import build_workspace
            from parser import parse_mkmk_output

            # Run incremental build to find errors. "-a" is required for mkmk
            # to correctly discover workspace frameworks (mkmk -u alone can
            # fail with "must be executed in a workspace containing at least
            # one framework" even when .edu directories exist).
            # skip_gate: the repair loop needs RAW mkmk output to feed
            # parse_mkmk_output/FixPlan; a gate BLOCK would starve it.
            ep = "kernel" if self._orchestrated_by_kernel else self._entrypoint
            result = build_workspace(self.workspace_root, options="-u -a",
                                     timeout=300, skip_gate=True,
                                     entrypoint=ep,
                                     orchestrated_by_kernel=self._orchestrated_by_kernel)

            # Diagnose exactly this invocation. Reading build.json here can
            # accidentally report errors from an older build.
            output = result.get("output", "")
            parsed = parse_mkmk_output(output)

            # Convert to diagnostic format. Skip cascade entries: they are
            # downstream artifacts of a root-cause error (missing .obj/.dll)
            # and pointing the fixer at them would chase the wrong file.
            diagnostics = []
            for err in parsed.get("errors", []):
                if err.get("cascade"):
                    continue
                d = {
                    "severity": err.get("severity", "error"),
                    "category": "compilation",
                    "file": err.get("file", ""),
                    "line": err.get("line", 0),
                    "code": err.get("code", ""),
                    "message": err.get("message", ""),
                    "auto_fixable": self._is_auto_fixable(
                        err.get("code", ""), err.get("message", "")
                    ),
                    "fix_plan": self._suggest_fix(
                        err.get("code", ""), err.get("message", ""), err.get("file", "")
                    ),
                }
                diagnostics.append(d)

            if not diagnostics and result.get("status") not in ("success", "ok"):
                diagnostics.append({
                    "severity": "error",
                    "category": "build",
                    "file": "",
                    "line": 0,
                    "code": "",
                    "message": result.get("message", "Build failed without parseable output"),
                    "auto_fixable": False,
                    "fix_plan": None,
                })

            return {
                "total": len(diagnostics),
                "auto_fixable": len([d for d in diagnostics if d.get("auto_fixable")]),
                "diagnostics": diagnostics,
            }
        except ImportError:
            return {"total": 0, "auto_fixable": 0, "diagnostics": []}
        except Exception as e:
            return {
                "total": 0, "auto_fixable": 0,
                "diagnostics": [{
                    "severity": "error",
                    "category": "build",
                    "message": f"Build diagnosis failed: {e}",
                    "auto_fixable": False,
                }],
            }

    def _is_auto_fixable(self, code: str, message: str) -> bool:
        """Determine if a compilation error is auto-fixable"""
        # C2653: not a class/namespace — fixable by adding MacDeclareHeader
        if "C2653" in code:
            return True
        # C1083: missing header file — fixable if we know the missing header
        if "C1083" in code:
            return True
        # C2039: not a member — possibly fixable (e.g. Undo→ExecuteUndo)
        if "C2039" in code:
            return True
        # Missing include directives
        if "undeclared" in message.lower() or "未定义" in message:
            return True
        return False

    def _suggest_fix(self, code: str, message: str, file: str) -> Optional[dict]:
        """Generate a FixPlan from a compilation error"""
        if "C2653" in code:
            return {
                "action": "append_line",
                "file": file,
                "description": f"Add MacDeclareHeader before the first use of the header class",
                "line": '#include "CATCommandHeader.h"\nMacDeclareHeader(QuickCmdHdr);',
                "after_line": '#include "CATCreateWorkshop.h"',
            }
        if "C1083" in code and "ConfigDlg.h" in message:
            return {
                "action": "create_file",
                "file": file.replace("src/", "LocalInterfaces/").replace(
                    Path(file).name, "ConfigDlg.h"
                ),
                "description": "Create missing ConfigDlg.h header",
                "line": '// See CADE knowledge/ui/dialog.md for template',
            }
        return None

    # ─── Fix Execution ─────────────────────────────────────────────

    def _build_fix_changeset(self, fix_plan: dict) -> ChangeSet:
        """Build a ChangeSet from a FixPlan (P0-006 fix).

        No direct file writes — all changes are collected into a ChangeSet
        and applied safely with path validation, backup, and rollback support.
        """
        action_name = fix_plan.get("action", "")
        file = fix_plan.get("file", "")
        line = fix_plan.get("line", "")
        after_line = fix_plan.get("after_line", "")

        file_path = Path(file)
        if not file_path.is_absolute():
            file_path = self.workspace_root / file_path

        cs = ChangeSet(
            action=f"repair:{action_name}",
            description=fix_plan.get("description", f"Auto-fix: {action_name} on {file}"),
        )

        try:
            is_inside = file_path.resolve().is_relative_to(self.workspace_root.resolve())
        except (OSError, ValueError):
            is_inside = False
        if not is_inside:
            return cs

        if action_name == "create_file":
            if not file_path.exists():
                cs.add_create(file_path, line or "")

        elif action_name == "append_line":
            if file_path.is_file() and line:
                content = read_text_strict(file_path)
                if line not in content:
                    cs.add_patch(Patch(
                        file=file_path,
                        operation="append",
                        target="",
                        content=line,
                    ))

        elif action_name == "insert_line":
            if file_path.is_file() and after_line and line:
                content = read_text_strict(file_path)
                if after_line in content and line not in content:
                    cs.add_patch(Patch(
                        file=file_path,
                        operation="insert_after",
                        target=after_line,
                        content=line,
                    ))

        elif action_name == "delete_line":
            if file_path.is_file():
                delete_target = fix_plan.get("delete_target", "")
                if delete_target:
                    content = read_text_strict(file_path)
                    lines = content.split("\n")
                    for i, ln in enumerate(lines, start=1):
                        if delete_target in ln:
                            cs.add_patch(Patch(
                                file=file_path,
                                operation="delete_lines",
                                target=delete_target,
                                content="",
                                line_start=i,
                                line_end=i,
                            ))
                            break

        elif action_name == "delete_file":
            # Orphaned-file removal (diagnostics._check_orphaned emits
            # FixAction.DELETE_FILE with auto_fixable=True). Without this
            # branch the ChangeSet stayed empty, so the run burned its retries
            # and escalated while the orphan survived. Deleting is the one
            # operation with no in-memory fallback: _deleted_backups lives on
            # this ChangeSet, which is discarded right after apply(). The only
            # way back is the BackupManager entry apply() persists, which is
            # why run() records its rollback_id.
            if file_path.is_file():
                cs.add_delete(file_path)

        return cs

    # ─── Flip-Set Gating & Trajectory Dedup ───────────────────────

    @staticmethod
    def _diagnostic_signature(diag: dict) -> tuple:
        """Stable identity key for comparing diagnostics across repair rounds."""
        return diagnostic_identity(diag)

    @staticmethod
    def _fix_plan_signature(plan: dict) -> tuple:
        """Stable identity key for deduplicating repeated fix mutations."""
        return (
            str(plan.get("action", "")),
            str(plan.get("file", "")).replace("\\", "/").lower(),
            str(plan.get("after_line", "")),
            str(plan.get("delete_target", "")),
            str(plan.get("line", "")),
        )

    @classmethod
    def _compute_flip_set(cls, before: List[dict], after: List[dict]) -> dict:
        """Compute exact diagnostic flip set between two rounds (CAG-Nest).

        Returns ``fixed``, ``introduced``, ``unchanged``, and ``regressed``
        (True when new diagnostics appear that were not present before).
        """
        before_map = {cls._diagnostic_signature(d): d for d in before if isinstance(d, dict)}
        after_map = {cls._diagnostic_signature(d): d for d in after if isinstance(d, dict)}
        before_keys = set(before_map)
        after_keys = set(after_map)
        fixed = [before_map[k] for k in sorted(before_keys - after_keys)]
        introduced = [after_map[k] for k in sorted(after_keys - before_keys)]
        unchanged = [after_map[k] for k in sorted(before_keys & after_keys)]
        return {
            "fixed": fixed,
            "introduced": introduced,
            "unchanged": unchanged,
            "regressed": bool(introduced),
        }
