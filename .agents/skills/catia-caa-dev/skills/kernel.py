"""
CADE Development Kernel
========================
Unified execution entry point + state machine.

Design principle:
  AI knows 3 modes. Kernel handles everything else.
  Never expose internal pipeline details to AI.

Modes:
  DEVELOP  — create/generate (Command — may modify files)
  ANALYZE  — query/diagnose (Query   — read-only)
  REPAIR   — fix/refactor  (Command — may modify with recovery)

State machine:
  IDLE → CLARIFYING → PLANNING → GENERATING → VERIFYING → COMPLETED
                                                ↓
                                           REPAIRING → COMPLETED
                                                ↓
                                              FAILED

Usage:
  from kernel import Kernel, KernelMode

  kernel = Kernel(workspace_root="D:/workspace")
  result = kernel.execute(KernelMode.DEVELOP, "create command MyCmd in MyModule")
"""

from __future__ import annotations

import json
import logging
import re
import time

logger = logging.getLogger("cade.kernel")
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional

from utils import read_text_strict

# Kernel execution telemetry — append-only JSONL, same shape as build_gate's
# log so monthly stats can answer "where does the agent fail/rework most?"
_KERNEL_LOG = Path(__file__).resolve().parent.parent / "cache" / "kernel_log.jsonl"
# Rotate the log once it exceeds this size: keep one prior generation
# (kernel_log.jsonl.1) so the file cannot grow unbounded (it reached 2MB+
# with no consumer-based pruning in sight).
_KERNEL_LOG_MAX_BYTES = 5 * 1024 * 1024


def _log_kernel(record: dict) -> None:
    """Append one telemetry record. Fail-silent: telemetry never breaks execution."""
    try:
        _KERNEL_LOG.parent.mkdir(parents=True, exist_ok=True)
        record.setdefault("time", datetime.now().isoformat(timespec="seconds"))
        if _KERNEL_LOG.exists() and _KERNEL_LOG.stat().st_size > _KERNEL_LOG_MAX_BYTES:
            rotated = Path(str(_KERNEL_LOG) + ".1")
            try:
                if rotated.exists():
                    rotated.unlink()
                _KERNEL_LOG.rename(rotated)
            except OSError:
                pass  # rotation is best-effort; keep appending either way
        with open(_KERNEL_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ─── Enums ────────────────────────────────────────────────────────


class KernelMode(Enum):
    """Public API mode — determines execution policy"""
    DEVELOP = "develop"    # Creates/modifies files, auto-applies (backup+rollback safety)
    ANALYZE = "analyze"    # Read-only, never writes
    REPAIR = "repair"      # May modify with rollback safety


class KernelState(Enum):
    """Internal state machine states"""
    IDLE = "idle"
    CLARIFYING = "clarifying"
    PLANNING = "planning"
    GENERATING = "generating"
    VERIFYING = "verifying"
    REPAIRING = "repairing"
    COMPLETED = "completed"
    FAILED = "failed"


# ─── Policy ───────────────────────────────────────────────────────


class ModePolicy:
    """Execution policy for each mode"""

    READ_ONLY: bool
    NEEDS_PREVIEW: bool
    NEEDS_CONFIRM: bool
    NEEDS_ROLLBACK: bool
    AUTO_APPLY: bool

    def __init__(self, read_only: bool, needs_preview: bool,
                 needs_confirm: bool, needs_rollback: bool, auto_apply: bool):
        self.READ_ONLY = read_only
        self.NEEDS_PREVIEW = needs_preview
        self.NEEDS_CONFIRM = needs_confirm
        self.NEEDS_ROLLBACK = needs_rollback
        self.AUTO_APPLY = auto_apply


POLICIES = {
    KernelMode.DEVELOP: ModePolicy(
        # Auto-applies with backup/rollback safety (same model as REPAIR).
        # A ChangeSet is still generated first (needs_preview stays True so
        # callers can inspect result["apply_result"]["preview"] after the
        # fact), but nothing is left sitting in "pending" state — see
        # _execute_develop_plan()/_apply_changeset_dict().
        read_only=False, needs_preview=True, needs_confirm=False,
        needs_rollback=True, auto_apply=True,
    ),
    KernelMode.ANALYZE: ModePolicy(
        read_only=True, needs_preview=False, needs_confirm=False,
        needs_rollback=False, auto_apply=True,
    ),
    KernelMode.REPAIR: ModePolicy(
        read_only=False, needs_preview=True, needs_confirm=False,
        needs_rollback=True, auto_apply=True,
    ),
}


# ─── Data ─────────────────────────────────────────────────────────


@dataclass
class KernelResult:
    """Standard result from any kernel execution"""
    status: str  # "ok" | "needs_clarification" | "pending" | "error" | "fixed" | "no_issues" | "not_applicable"
    mode: str = ""
    state: str = ""
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {"status": self.status, "mode": self.mode, "message": self.message}
        if self.state:
            d["state"] = self.state
        d["data"] = self.data
        d.update(self.data)
        return {k: v for k, v in d.items() if v is False or v}  # strip empty but keep boolean False


def compute_plan_digest(plan: dict) -> str:
    """Compute the canonical consistency digest of an ExecutionPlan.

    Covers version, action, workspace_root, parameters, and file_preconditions.
    command_preview and preflight are strictly excluded from the digest.
    """
    import hashlib
    import json
    from pathlib import Path

    ws_norm = Path(plan.get("workspace_root", "")).resolve().as_posix().lower()
    canonical = {
        "version": plan.get("version", 1),
        "action": plan.get("action", ""),
        "workspace_root": ws_norm,
        "parameters": plan.get("parameters", {}),
        "file_preconditions": plan.get("file_preconditions", {}),
    }
    dumped = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(dumped).hexdigest()}"


# NOTE: '-n' is rejected by B28 mkmk as an illegal option, and '-c' is
# undocumented/unverified. Use '-a -nobuild' for dry-run and '-a -u' to reset
# persistent compile options.
ALLOWED_BUILD_OPTIONS = {
    "-u -a",
    "-a",
    "-a -u",
    "-a -g",
    "-a -nobuild",
    "-u",
    "-g",
}


# ─── Kernel ───────────────────────────────────────────────────────


class Kernel:
    """
    CADE Development Kernel — unified execution entry point.

    AI-facing: 3 modes (DEVELOP, ANALYZE, REPAIR)
    Internal: state machine + module dispatch
    """

    def __init__(self, workspace_root: str = None):
        self.workspace_root = Path(workspace_root).resolve() if workspace_root else Path.cwd()
        self._state = KernelState.IDLE
        self._action_context = None

    @property
    def action_context(self):
        """ActionContext instance cached on this Kernel instance.

        Reuses ActionContext across sub-steps within the same execute/develop lifecycle,
        leveraging ActionContext's signature-based caching and TTL rather than
        re-scanning the entire workspace multiple times.
        """
        if getattr(self, "_action_context", None) is None:
            from actions import ActionContext
            self._action_context = ActionContext(str(self.workspace_root))
        return self._action_context

    @property
    def retrieval(self):
        """Unified retrieval facade — loaded once per process."""
        if not getattr(self, '_retrieval_attempted', False):
            self._retrieval_attempted = True
            try:
                from retrieval import get_retrieval
                self._retrieval_facade = get_retrieval(Path(__file__).parent.parent)
            except Exception:
                self._retrieval_facade = None
        return getattr(self, '_retrieval_facade', None)

    @property
    def catalog(self):
        """Shared CatalogIndex from the retrieval facade — loaded once per
        process, then reused by _is_knowledge_query / _lookup_knowledge /
        _consult_knowledge. Goes through get_retrieval() rather than
        CatalogIndex.load() so the facade owns the index lifecycle
        (see docs/architecture/retrieval.md, Mandatory Entry Point)."""
        r = self.retrieval
        if r is not None:
            try:
                return r.catalog
            except Exception:
                return None
        return None

    @property
    def dic_index(self):
        """Shipped .dic ground truth from the retrieval facade.

        Answers "does this CAA name ship at all?" — the question the curated
        catalog and HeaderMap cannot answer for automation/IDL interfaces that
        live only under PublicGenerated.
        """
        r = self.retrieval
        if r is not None:
            try:
                return r.dic_index
            except Exception:
                return None
        return None

    @property
    def sample_data_index(self):
        """Shipped sample models (.CATPart, .CATProduct, .CATDrawing) from retrieval.

        Answers "what built-in CAD files can I open/test against?" without guessing.
        """
        r = self.retrieval
        if r is not None:
            try:
                return r.sample_data_index
            except Exception:
                return None
        return None

    # ─── Public API ────────────────────────────────────────────

    def execute(self, mode: KernelMode, request: str, preview: bool = False,
                detail: bool = False) -> dict:
        """
        Unified execution entry point.

        Args:
            mode: DEVELOP | ANALYZE | REPAIR
            request: Natural language request from AI/user
            preview: If True (DEVELOP mode only), generate the ChangeSet but
                     do NOT apply it to the workspace. The caller can inspect
                     the returned 'changeset' and 'preview' fields, then
                     decide whether to apply via a follow-up non-preview call
                     (or roll back). Enables the review-then-apply workflow
                     that makes rollback actually usable.

        Returns:
            dict with keys: status, mode, message, + mode-specific data
        """
        if isinstance(mode, str):
            try:
                mode = KernelMode(mode.lower())
            except ValueError:
                pass

        if not request or not request.strip():
            return KernelResult(
                status="error", mode=mode.value if hasattr(mode, "value") else str(mode),
                message="Empty request — please provide a description of what you want to do.",
            ).to_dict()

        policy = POLICIES[mode]
        t0 = time.perf_counter()
        result: dict

        try:
            if mode == KernelMode.DEVELOP:
                result = self._handle_develop(request, policy, preview=preview)
            elif mode == KernelMode.ANALYZE:
                result = self._handle_analyze(request, policy, detail=detail)
            elif mode == KernelMode.REPAIR:
                result = self._handle_repair(request, policy)
            else:
                result = KernelResult(
                    status="error", mode=mode.value,
                    message=f"Unknown mode: {mode}",
                ).to_dict()
        except Exception as e:
            self._state = KernelState.FAILED
            result = KernelResult(
                status="error", mode=mode.value, state=self._state.value,
                message=str(e),
            ).to_dict()

        _log_kernel({
            "kind": "run",
            "mode": mode.value,
            "status": result.get("status", "?"),
            "end_state": self._state.value,
            "multi_intent": bool(result.get("multi_intent")),
            "duration_ms": round((time.perf_counter() - t0) * 1000),
        })
        return result

    # ─── Mode Handlers ─────────────────────────────────────────

    def _handle_develop(self, request: str, policy: ModePolicy, preview: bool = False) -> dict:
        """DEVELOP mode: Requirement → Intent → Plan → Generate → Verify"""
        self._state = KernelState.CLARIFYING
        request_lower = request.lower()

        # Phase 0.5: Brownfield Maintenance Routing (v3.2.2 P1)
        try:
            ctx = self.action_context
            m_info = self._parse_maintenance_request(request, ctx)
            if m_info:
                target_mod = m_info["module"]
                analysis_res = self._analyze_target_module(target_mod, ctx, request, maintenance_info=m_info)
                self._state = KernelState.COMPLETED
                analysis_data = analysis_res.get("data", {}) or analysis_res
                problem_desc = m_info.get("problem_description", "")

                guidance = [
                    f"1. Target module confirmed: {target_mod.name} (framework: {target_mod.framework.name if target_mod.framework else 'unknown'}).",
                ]
                active_build_errs = analysis_data.get("active_build_errors", [])
                if active_build_errs:
                    guidance.append(f"2. [CRITICAL] {len(active_build_errs)} active compiler/linker error(s) from previous build. Address these L0 direct evidence issues first.")
                elif problem_desc:
                    guidance.append(f"2. Focus area: '{problem_desc}'. See relevant_locations ({len(analysis_data.get('relevant_locations', []))} found) and failure_patterns.")
                else:
                    guidance.append("2. Inspect files, symbols, and diagnostic/verification findings in the module.")

                v_summary = analysis_data.get("verification", {}).get("summary", {})
                code_errs = v_summary.get("code_errors", 0)
                ui_errs = v_summary.get("ui_findings", 0)
                if code_errs or ui_errs:
                    guidance.append(f"3. Address {code_errs} code issue(s) and {ui_errs} UI failure pattern(s) identified.")
                else:
                    guidance.append("3. Make necessary edits in source/header files (zero destructive changes applied by CADE).")

                rt_feedbacks = analysis_data.get("runtime_feedback", [])
                if rt_feedbacks:
                    guidance.append(f"4. Consider {len(rt_feedbacks)} recorded developer observation(s) from CATIA runtime testing.")

                guidance.append("5. Trigger Kernel build via develop('build') or 'cade build'.")
                guidance.append("6. Verify runtime behavior with CATIA runtime view.")

                return KernelResult(
                    status="ok",
                    mode="develop",
                    state=self._state.value,
                    message=f"Identified brownfield maintenance for module {target_mod.name}. Provided source, build, diagnostic, verification, and knowledge analysis.",
                    data={
                        "task_type": "maintain_existing_module",
                        "target_module": target_mod.name,
                        "problem_description": problem_desc,
                        "analysis": analysis_data,
                        "relevant_locations": analysis_data.get("relevant_locations", []),
                        "active_build_errors": analysis_data.get("active_build_errors", []),
                        "runtime_feedback": rt_feedbacks,
                        "task_id": analysis_data.get("task_id", ""),
                        "maintenance_context_status": analysis_data.get("maintenance_context_status", ""),
                        "maintenance_context_reason": analysis_data.get("maintenance_context_reason", ""),
                        "context_path": analysis_data.get("context_path", ""),
                        "verification": analysis_data.get("verification", {}),
                        "failure_patterns": analysis_data.get("failure_patterns", []),
                        "guidance": guidance,
                    }
                ).to_dict()
        except Exception:
            pass

        # Phase 0: Route pure dev-cycle requests ("build and run", "编译并启动 CATIA")
        # before MultiIntentDecomposer so they are not split into two separate ChangeSets.
        _req_low = request.lower()
        _dev_construct_terms = (
            "command", "dialog", "panel", "workbench", "feature", "interface",
            "extension", "module", "framework", "macro", "batch", "catbatch",
            "命令", "对话框", "面板", "工作台", "特征", "接口", "扩展", "模块", "框架",
            "宏", "批处理", "create ", "new ", "创建", "新建",
        )
        if not any(t in _req_low for t in _dev_construct_terms) and (
            re.search(r"(?<![.\w])dev(?![.\w])", _req_low)
            or (
                any(k in _req_low for k in ("build", "compile", "编译", "构建"))
                and any(k in _req_low for k in ("run", "start", "launch", "运行", "启动"))
            )
        ):
            dev_res = self._handle_build_run(request, preview=preview)
            if dev_res:
                return dev_res

        # Phase 0.1: Multi-Intent Decomposition (v3.1) — BEFORE clarification
        # Split compound requests first so clarification doesn't short-circuit.
        try:
            from requirements import MultiIntentDecomposer
            decomposer_multi = MultiIntentDecomposer()
            sub_intents = decomposer_multi.decompose(request)
            if len(sub_intents) > 1:
                return self._handle_multi_develop(request, sub_intents, policy, preview=preview)
        except ImportError:
            pass

        # Phase 0.5: Build / Run / Setup operations (external processes / probes)
        build_run_result = self._handle_build_run(request, preview=preview)
        if build_run_result:
            return build_run_result

        # Phase 1: Requirement Analysis
        clarification = None
        try:
            from requirements import RequirementsClarifier
            clarifier = RequirementsClarifier()
            clarification = clarifier.analyze(request)

            if hasattr(clarification, 'status') and clarification.status == "needs_clarification":
                self._state = KernelState.CLARIFYING
                return KernelResult(
                    status="needs_clarification", mode="develop",
                    state=self._state.value,
                    message="Some decisions need to be made before proceeding.",
                    data=clarification.to_dict(),
                ).to_dict()
        except ImportError:
            pass  # requirements module not loaded yet — fall through

        # Phase 1.3: Requirements Decomposer — extract cross-domain extras
        extras = {}
        if clarification:
            try:
                from requirements import RequirementsDecomposer
                decomposer = RequirementsDecomposer()
                extras = decomposer.enhance(clarification)
            except ImportError:
                pass


        # Phase 1.5: Dedicated GenerateIcon handler (when _handle_build_run didn't catch noun-only phrases)
        typed_req_pre = getattr(clarification, 'typed_requirement', None) if clarification else None
        if typed_req_pre and getattr(typed_req_pre, 'recommended_intent_type', None) == "GenerateIcon":
            icon_parsed = self._parse_icon_request(request, allow_noun_only=True)
            if icon_parsed is not None:
                return self._build_icon_result(icon_parsed, preview=preview)

        # Phase 2: Intent → Plan → Generate
        self._state = KernelState.PLANNING
        plan = self._build_develop_plan(request, clarification=clarification)

        if plan is None:
            # Fall back to needs_clarification if intent is ambiguous or unknown (R-01)
            typed_req = getattr(clarification, 'typed_requirement', None) if clarification else None
            if typed_req and typed_req.ambiguity_state in ("UNKNOWN", "AMBIGUOUS"):
                self._state = KernelState.CLARIFYING
                candidates = ["CreateCommand", "CreateExtension", "CreateDialog", "CreateFeature"]
                return KernelResult(
                    status="needs_clarification", mode="develop", state=self._state.value,
                    message=f"Ambiguous or unknown intent for: '{request}'. Please clarify target construct type.",
                    data={
                        "clarification": clarification.to_dict() if clarification else {},
                        "candidate_constructs": candidates,
                        "ambiguity_state": typed_req.ambiguity_state,
                        "notes": typed_req.notes,
                    },
                ).to_dict()

            self._state = KernelState.FAILED
            return KernelResult(
                status="error", mode="develop", state=self._state.value,
                message=f"Cannot build development plan for: {request}",
            ).to_dict()

        self._state = KernelState.GENERATING

        # A late type is a real component name, not a requirement category.
        # When it is not established, stop before generation and ask for the
        # target instead of emitting CATImplementClass for 'feature'.
        late_type_gate = self._extension_late_type_gate(plan, clarification)
        if late_type_gate is not None:
            self._state = KernelState.CLARIFYING
            return late_type_gate

        result = self._execute_develop_plan(plan, preview=preview, extras=extras)

        if isinstance(result, dict) and result.get("status") in ("error", "blocked"):
            self._state = KernelState.FAILED
            return KernelResult(
                status="error", mode="develop",
                state=self._state.value,
                message=result.get("message", "Development failed."),
                data=result,
            ).to_dict()

        # Phase 2.2: Knowledge grounding — only when evidence demand is TARGETED.
        # Pure scaffolds (framework, module, component, interface, bare command)
        # have self-contained templates and skip grounding, eliminating
        # gratuitous Catalog searches and irrelevant doc injection (T1~T3).
        evidence_demand = self._determine_evidence_demand(plan, request)
        if evidence_demand != "none":
            knowledge_refs, matched_entries = self._consult_knowledge(request)
            if knowledge_refs:
                result["knowledge_refs"] = knowledge_refs

            # Phase 2.3: Auto-inject knowledge CONTENT so every caller generates
            # against verified API patterns. Skipped in preview (nothing generated yet).
            # Reuses matched_entries from Phase 2.2 to eliminate duplicate Catalog searches.
            if not preview and matched_entries:
                try:
                    ref_ids = {r["id"] for r in knowledge_refs if r.get("id")}
                    ranked = [e for e in matched_entries if e.id in ref_ids]
                    if ranked:
                        result["knowledge_content"] = self._read_knowledge_files(
                            ranked, max_files=2, max_chars_per_file=8000,
                            max_total_chars=12000)
                except Exception:
                    pass  # grounding is best-effort, never blocks develop

        # Phase 2.5: Cross-domain extras are now incorporated in-memory into the ChangeSet
        # during _execute_develop_plan before apply/preview (P3a).

        # Phase 3: Static verification of generated code (skip in preview mode
        # since no files exist yet)
        if not preview:
            verify_result = self._verify_generated_code(plan)
            if verify_result and verify_result.get("files_checked", 0) > 0:
                result["verification"] = verify_result
                # Surface violations as a top-level, impossible-to-miss field.
                # Agents that skip the 'verification' blob still trip over this.
                if verify_result.get("error_count", 0) > 0:
                    result["verification_failed"] = True
                    result["verification_errors"] = [
                        i for i in verify_result.get("issues", [])
                        if i.get("severity") == "error"
                    ][:5]

        # Phase 3.5 IdentityCard auto-creation removed: now part of build pipeline (P3b/P4)

        self._state = KernelState.COMPLETED
        if preview:
            # In preview mode, surface a clear message and keep the raw
            # changeset in the payload so the caller can inspect/diff it.
            result["preview_mode"] = True
            # Remove status/message from data to avoid overwriting the
            # "preview" status/message when to_dict() merges data.
            result_for_data = {k: v for k, v in result.items() if k not in ("status", "message")}
            return KernelResult(
                status="preview", mode="develop",
                state=self._state.value,
                message=(
                    "Preview: ChangeSet generated but NOT applied. "
                    "Review data.changeset / data.preview, then either "
                    "re-run without --preview to apply, or discard."
                ),
                data=result_for_data,
            ).to_dict()
        return KernelResult(
            status=result.get("status", "ok"), mode="develop",
            state=self._state.value,
            message=result.get("message", "Development completed."),
            data=result,
        ).to_dict()

    def _handle_analyze(self, request: str, policy: ModePolicy, detail: bool = False) -> dict:
        """ANALYZE mode: Knowledge search / diagnostics / workspace (read-only)"""
        self._state = KernelState.PLANNING
        request_lower = request.lower()

        # ── Path 0: Native Investigation Advisory (Tier A Explicit Candidate) ──
        # Evaluated before Diagnostics/Dependency so that queries like
        # "verify native command vtable" or "check CATIA native command DLL"
        # are not hijacked by workspace diagnostics or dependency analyzers.
        investigation_result = self._try_native_investigation_advisory(request)
        if investigation_result:
            self._state = KernelState.COMPLETED
            return investigation_result

        request_compact = re.sub(r"\s+", "", request_lower)

        # ── Path 0.1: CATIA Runtime Status Probe (Read-only) ──
        status_kws = (
            "catia running", "check catia", "check if catia", "is catia running",
            "catia是否运行", "catia是否在运行", "catia在运行吗", "catia运行状态",
            "查catia状态", "查看catia状态", "检查catia状态", "catia进程",
        )
        if any(kw in request_lower or kw in request_compact for kw in status_kws):
            try:
                from run import check_catia_running
                r = check_catia_running()
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="analyze", state=self._state.value,
                    message=r.get("status", "checked") if isinstance(r, dict) else str(r),
                    data=r if isinstance(r, dict) else {}).to_dict()
            except ImportError:
                pass

        # ── Path 0.2: CATIA Launch for Viewing (Read-only observation) ──
        start_kws = (
            "start catia", "launch catia", "run catia", "open catia",
            "start cnext", "launch cnext", "open cnext",
            "启动catia", "打开catia", "开catia", "启动软件", "打开软件",
            "查看catia", "开启catia", "运行catia",
        )
        if any(kw in request_lower or kw in request_compact for kw in start_kws) or (
            "catia" in request_lower and any(act in request_lower for act in ("启动", "打开", "运行", "开启", "查看", "start", "launch", "open"))
        ):
            if not any(k in request_lower for k in ("stop", "kill", "停止", "关闭", "dev", "build", "编译", "构建", "macro", "batch", "catbatch", "宏", "批处理")):
                try:
                    from run import start_catia_runtime
                    r = start_catia_runtime(workspace_path=str(self.workspace_root), entrypoint="kernel", orchestrated_by_kernel=True)
                    self._state = KernelState.COMPLETED
                    return KernelResult(status="ok", mode="analyze", state=self._state.value,
                        message="CATIA started for viewing.", data=r if isinstance(r, dict) else {}).to_dict()
                except ImportError:
                    pass

        # ── Path 0.3: Form Feature / Tool Object Runtime Verification (MFF Phase 4) ──
        verify_mff_kws = (
            "verify form feature", "form feature verify", "runtime form verify",
            "verify tool object", "verify custom tool", "verify_form_feature",
            "实体特征验证", "工具对象验证",
            "t1-t9", "t1~t9", "b1-b2", "b1~b2", "c1-c3", "c1~c3",
        )
        if any(kw in request_lower for kw in verify_mff_kws):
            try:
                from form_feature_verifier import verify_form_feature

                mm_match = re.search(r'\bmount_mode\s*[:=]\s*(partbody|part|both)\b', request_lower)
                if mm_match:
                    mount_mode = mm_match.group(1)
                elif any(k in request_lower for k in ("both", "c1-c3", "c1~c3", "共存")):
                    mount_mode = "both"
                elif any(k in request_lower for k in ("partbody", "mode a", "模式a", "模式 a", "t1-t9", "t1~t9")):
                    mount_mode = "partbody"
                elif any(k in request_lower for k in ("verify tool object", "工具对象验证", "mode b", "模式b", "模式 b", "b1-b2", "b1~b2")):
                    mount_mode = "part"
                else:
                    mount_mode = "both"

                mod_name = None
                mod_match = re.search(r'\b([A-Za-z][A-Za-z0-9_]*\.m)\b', request)
                if mod_match:
                    mod_name = mod_match.group(1)
                else:
                    mod_kw = re.search(r'(?:module|in)\s+([A-Za-z][A-Za-z0-9_]*)', request, re.IGNORECASE)
                    if mod_kw and mod_kw.group(1).lower() not in ("partbody", "part", "both", "mode"):
                        mod_name = mod_kw.group(1)

                pf_match = re.search(r'probe_file\s*[:=]\s*"?([^"\s]+)"?', request)
                probe_file = pf_match.group(1) if pf_match else None
                build_passed = bool(re.search(r'build_passed\s*[:=]\s*(?:true|1|yes)', request_lower))

                verdict = verify_form_feature(
                    workspace_path=str(self.workspace_root),
                    module_name=mod_name,
                    probe_file=probe_file,
                    build_passed=build_passed,
                    mount_mode=mount_mode,
                )
                self._state = KernelState.COMPLETED
                return KernelResult(
                    status="ok",
                    mode="analyze",
                    state=self._state.value,
                    message=f"Form feature verification complete (mount_mode={mount_mode}, ok={verdict.get('ok')}).",
                    data=verdict,
                ).to_dict()
            except ImportError:
                pass

        # ── Path 0.5: Module-scoped Deep Analysis (Brownfield Targeted View) ──
        try:
            ctx = self.action_context
            m_info = self._parse_maintenance_request(request, ctx)
            target_mod = m_info["module"] if m_info else self._find_target_module(request, ctx, _skip_parse=True)
            if target_mod:
                mod_analysis = self._analyze_target_module(target_mod, ctx, request, maintenance_info=m_info)
                self._state = KernelState.COMPLETED
                return mod_analysis
        except Exception:
            pass

        # ── Path 1: Diagnostics ──
        if any(kw in request_lower for kw in ("diagnos", "check", "inspect", "validate", "verify", "诊断", "检查工作区", "验证工作区", "校验")):
            try:
                from diagnostics import diagnose_workspace
                ctx = self.action_context
                diag_result = diagnose_workspace(ctx)
                self._state = KernelState.COMPLETED
                return KernelResult(
                    status="ok", mode="analyze", state=self._state.value,
                    message=f"Diagnostics complete. {diag_result.get('total', 0)} issues found.",
                    data={"diagnostics": diag_result},
                ).to_dict()
            except ImportError:
                pass

        # ── Path 1.5: Deterministic CAA-RIG (Build & Runtime Topology Map) ──
        if (
            re.search(r"\b(?:rig|build\s+graph|workspace\s+rig|topology\s+map)\b", request_lower)
            or any(kw in request_lower for kw in ("构建图", "构建拓扑", "拓扑图"))
        ):
            try:
                from workspace_rig import build_workspace_rig
                rig_result = build_workspace_rig(self.workspace_root)
                self._state = KernelState.COMPLETED
                sm = rig_result.get("summary", {})
                return KernelResult(
                    status=rig_result.get("status", "ok"),
                    mode="analyze",
                    state=self._state.value,
                    message=(
                        f"CAA-RIG complete: {sm.get('frameworks', 0)} fw, "
                        f"{sm.get('modules', 0)} mods, {sm.get('edges', 0)} edges, "
                        f"{sm.get('issues', 0)} issues, {sm.get('unknowns', 0)} unknowns."
                    ),
                    data={"rig": rig_result},
                ).to_dict()
            except ImportError:
                pass

        # ── Path 2: Dependency / entity query (before knowledge — more specific) ──
        if any(kw in request_lower for kw in ("depend", "impact", "graph", "visualiz")):
            try:
                from actions import get_dependencies, visualize_dependencies
                ctx = self.action_context
                entity_match = re.search(r'(?:of|for)\s+(\w+)', request)
                entity = entity_match.group(1) if entity_match else None
                if entity and "graph" in request_lower:
                    dep_result = visualize_dependencies(ctx, entity)
                else:
                    dep_result = get_dependencies(ctx, entity or "", "command")
                self._state = KernelState.COMPLETED
                return KernelResult(
                    status="ok", mode="analyze", state=self._state.value,
                    message=f"Dependency analysis for {entity or 'workspace'}.",
                    data=dep_result if isinstance(dep_result, dict) else {"result": str(dep_result)},
                ).to_dict()
            except ImportError:
                pass

        # ── Path 3a: Header / Framework structural query (HeaderMap authoritative index) ──
        header_result = self._try_header_lookup(request)
        if header_result:
            self._state = KernelState.COMPLETED
            return header_result

        # ── Path 3b: Interface / Method structural query (MethodIndex authoritative index) ──
        method_result = self._try_method_lookup(request)
        if method_result:
            self._state = KernelState.COMPLETED
            return method_result

        # ── Path 3c: General Knowledge / API query (Catalog semantic search) ──
        if self._is_knowledge_query(request_lower):
            result = self._lookup_knowledge(
                request_lower, include_content=detail, defer_to_dic=True)

            # 1. Curated knowledge (Catalog) takes strict precedence if matched
            if result and result.get("found"):
                self._state = KernelState.COMPLETED
                return KernelResult(
                    status="ok", mode="analyze", state=self._state.value,
                    message=f"Knowledge lookup: {result.get('summary', '')}",
                    data=result,
                ).to_dict()

            # 2. Curated knowledge did not match: try official source call-chain exploration
            # for concrete workflow/conversion/action intents
            chain_result = self._try_chain_exploration(request)
            if chain_result:
                self._state = KernelState.COMPLETED
                return chain_result

            # 3. If no chain recovered, shipped .dic answers existence for named identifier
            dic_verdict = self._try_dic_verdict(request)
            if dic_verdict:
                self._state = KernelState.COMPLETED
                return dic_verdict

            # 4. Fall back to prose next_steps
            if not result or not result.get("next_steps"):
                result = self._lookup_knowledge(request_lower, include_content=detail)
            self._state = KernelState.COMPLETED
            return KernelResult(
                status="not_found" if result else "ok",
                mode="analyze", state=self._state.value,
                message=f"Knowledge lookup: {(result or {}).get('summary', 'no match')}",
                data=result or {},
            ).to_dict()

        # ── Path 3d: Shipped .dic verdict without a knowledge classification ──
        # Guards the phrasing that never matched the keyword tables (e.g. a
        # bare "CATIAScene" or "CATIAScene 是什么" with Jev disabled).
        dic_result = self._try_dic_verdict(request)
        if dic_result:
            self._state = KernelState.COMPLETED
            return dic_result

        # ── Path 4: Default — workspace analysis ──
        try:
            from actions import analyze_workspace
            ctx = self.action_context
            analysis = analyze_workspace(ctx)
            self._state = KernelState.COMPLETED
            return KernelResult(
                status=analysis.get("status", "ok"), mode="analyze",
                state=self._state.value,
                message="Workspace analysis complete.",
                data=analysis,
            ).to_dict()
        except ImportError:
            pass

        # Fallback
        self._state = KernelState.COMPLETED
        return KernelResult(
            status="ok", mode="analyze", state=self._state.value,
            message="Analysis completed (basic).",
        ).to_dict()

    def _handle_repair(self, request: str, policy: ModePolicy) -> dict:
        """REPAIR mode: Refactor / Diagnose / Fix / Rollback"""
        self._state = KernelState.REPAIRING
        request_lower = request.lower()

        # ── Refactor operations ──
        if any(kw in request_lower for kw in ("rename", "move", "refactor")):
            try:
                ctx = self.action_context
                ctx.refresh()
                snapshot = ctx.snapshot
                # Extract params
                rename_iface_match = re.search(r'rename\s+interface\s+(\w+)\s+to\s+(\w+)(?:\s+(?:in\s+)?(\w+(?:\.\w+)?))?', request, re.IGNORECASE)
                rename_mod_match = re.search(r'rename\s+module\s+(\w+(?:\.\w+)?)\s+to\s+(\w+(?:\.\w+)?)(?:\s+(?:in\s+)?(\w+(?:\.\w+)?))?', request, re.IGNORECASE)
                rename_match = re.search(r'rename\s+(?:command\s+)?(\w+)\s+to\s+(\w+)(?:\s+(?:in\s+)?(\w+(?:\.\w+)?))?', request, re.IGNORECASE)
                move_match = re.search(r'move\s+(?:command\s+)?(\w+)\s+(?:from\s+)?(\w+(?:\.\w+)?)\s+(?:to\s+)?(\w+(?:\.\w+)?)', request, re.IGNORECASE)
                if rename_iface_match:
                    from refactor import rename_interface
                    old, new, mod = rename_iface_match.groups()
                    result = rename_interface(snapshot, mod or "", old, new)
                    self._state = KernelState.COMPLETED
                    return KernelResult(status="error" if result.get("status") == "error" else "ok", mode="repair", state=self._state.value,
                        message=result.get("message", f"Renamed interface {old} -> {new}"), data=result).to_dict()
                if rename_mod_match:
                    from refactor import rename_module
                    old, new, fw = rename_mod_match.groups()
                    result = rename_module(snapshot, fw or "", old, new)
                    self._state = KernelState.COMPLETED
                    return KernelResult(status="error" if result.get("status") == "error" else "ok", mode="repair", state=self._state.value,
                        message=result.get("message", f"Renamed module {old} -> {new}"), data=result).to_dict()
                if rename_match:
                    from refactor import rename_command
                    old, new, mod = rename_match.groups()
                    result = rename_command(snapshot, mod or "", old, new)
                    self._state = KernelState.COMPLETED
                    return KernelResult(status="error" if result.get("status") == "error" else "ok", mode="repair", state=self._state.value,
                        message=result.get("message", f"Renamed {old} -> {new}"), data=result).to_dict()
                if move_match:
                    from refactor import move_command
                    cmd, src, tgt = move_match.groups()
                    result = move_command(snapshot, src, tgt, cmd)
                    self._state = KernelState.COMPLETED
                    return KernelResult(status="error" if result.get("status") == "error" else "ok", mode="repair", state=self._state.value,
                        message=result.get("message", f"Moved {cmd}"), data=result).to_dict()
            except ImportError:
                pass

        # ── Rollback operations ──
        if any(kw in request_lower for kw in ("rollback", "list rollback", "backup")):
            try:
                from actions import list_rollback_points, rollback_operation
                ctx = self.action_context
                id_match = re.search(r'(?:to|id)\s+([A-Za-z0-9._-]+)', request, re.IGNORECASE)
                if id_match:
                    result = rollback_operation(ctx, id_match.group(1))
                else:
                    result = list_rollback_points(ctx)
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="repair", state=self._state.value,
                    message=str(result.get("message", "")), data=result).to_dict()
            except ImportError:
                pass

        # ── Default: Diagnose + Fix loop ──
        # Check if user wants preview mode
        preview_mode = any(kw in request_lower for kw in ("preview", "dry-run", "dry_run", "--preview"))
        # Check if user wants build diagnosis
        with_build = any(kw in request_lower for kw in ("build", "compile", "mkmk", "--build"))

        try:
            from repair import RepairLoop
            loop = RepairLoop(
                workspace_root=self.workspace_root,
                preview=preview_mode,
                with_build=with_build,
                entrypoint="kernel",
                orchestrated_by_kernel=True,
            )
            repair_result = loop.run()
            self._state = KernelState.COMPLETED
            return KernelResult(
                status=repair_result.state.value if hasattr(repair_result.state, 'value') else str(repair_result.state),
                mode="repair", state=self._state.value,
                message=repair_result.message,
                data=repair_result.to_dict(),
            ).to_dict()
        except ImportError:
            pass

        # Fallback: basic diagnose + fix
        try:
            from diagnostics import diagnose_workspace
            ctx = self.action_context
            diag_result = diagnose_workspace(ctx)
            auto_fixable = diag_result.get("auto_fixable", 0)
            if auto_fixable == 0:
                self._state = KernelState.COMPLETED
                return KernelResult(
                    status="no_issues", mode="repair", state=self._state.value,
                    message="No auto-fixable issues found.",
                    data=diag_result,
                ).to_dict()
            self._state = KernelState.COMPLETED
            return KernelResult(
                status="fixed", mode="repair", state=self._state.value,
                message=f"Found {auto_fixable} auto-fixable issues.",
                data=diag_result,
            ).to_dict()
        except ImportError:
            pass

        self._state = KernelState.COMPLETED
        return KernelResult(
            status="not_applicable", mode="repair", state=self._state.value,
            message="Repair subsystem not available.",
        ).to_dict()

    # ─── Multi-Intent Handler (v3.1) ───────────────────────────

    def _handle_multi_develop(self, request: str, sub_intents: list,
                               policy: ModePolicy, preview: bool = False) -> dict:
        """
        Handle compound requests with multiple sub-intents.
        Each sub-intent goes through the full develop pipeline independently.
        """
        self._state = KernelState.PLANNING
        all_results = []

        for i, si in enumerate(sub_intents):
            sub_request = si.description or si.goal
            try:
                plan = self._build_develop_plan(sub_request)
                if plan is None:
                    all_results.append({
                        "sub_intent": si.to_dict(),
                        "status": "skipped",
                        "message": f"Cannot build plan for: {sub_request}",
                    })
                    continue

                # Phase 1.3: extract cross-domain extras for this sub-intent
                sub_extras = {}
                try:
                    from requirements import RequirementsClarifier, RequirementsDecomposer
                    clarifier = RequirementsClarifier()
                    sub_clarification = clarifier.analyze(sub_request)
                    decomposer = RequirementsDecomposer()
                    sub_extras = decomposer.enhance(sub_clarification)
                except ImportError:
                    pass

                self._state = KernelState.GENERATING
                result = self._execute_develop_plan(plan, preview=preview, extras=sub_extras)

                # Verify generated code (skip in preview mode)
                if not preview:
                    verify_result = self._verify_generated_code(plan)
                    if verify_result and verify_result.get("files_checked", 0) > 0:
                        result["verification"] = verify_result

                all_results.append({
                    "sub_intent": si.to_dict(),
                    "status": result.get("status", "ok"),
                    "message": result.get("message", ""),
                    "data": result,
                })
            except Exception as e:
                all_results.append({
                    "sub_intent": si.to_dict(),
                    "status": "error",
                    "message": str(e),
                })

        self._state = KernelState.COMPLETED
        ok_count = sum(1 for r in all_results if r.get("status") == "ok")

        if preview:
            return KernelResult(
                status="preview",
                mode="develop", state=self._state.value,
                message=(
                    f"Preview: {len(all_results)} ChangeSets generated but NOT applied. "
                    "Review data.results, then re-run without --preview to apply."
                ),
                data={
                    "multi_intent": True,
                    "preview_mode": True,
                    "total": len(all_results),
                    "completed": ok_count,
                    "results": all_results,
                },
            ).to_dict()

        return KernelResult(
            status="ok" if ok_count == len(all_results) else "partial",
            mode="develop", state=self._state.value,
            message=f"Multi-intent: {ok_count}/{len(all_results)} sub-intents completed.",
            data={
                "multi_intent": True,
                "total": len(all_results),
                "completed": ok_count,
                "results": all_results,
            },
        ).to_dict()

    # ─── Develop Plan Helpers ──────────────────────────────────

    def _build_develop_plan(self, request: str, clarification: Optional[Any] = None) -> Optional[dict]:
        """Build a development plan from natural language request, grounded in TypedRequirement."""
        try:
            from intent.models import Intent, IntentType
            from intent.planner import Planner
        except ImportError:
            return None

        # Extract typed_requirement from clarification if available
        typed_req = getattr(clarification, 'typed_requirement', None) if clarification else None

        # Detect intent type from request + typed requirement (no blind fallback)
        request_lower = request.lower()
        intent_type = self._detect_intent_type(request_lower, typed_req=typed_req)

        if not intent_type:
            return None

        # Extract name and module
        name, module, framework = self._extract_entities(request)

        if not name:
            # Fallback default names based on resolved intent_type
            if intent_type == "CreateExtension":
                name = "MyVisuExtension" if any(k in request_lower for k in ("visu", "着色", "高亮")) else "MyExtension"
            elif intent_type == "CreateCommand":
                name = "MyCommand"
            elif intent_type == "CreateDialog":
                name = "MyDialog"
            elif intent_type == "CreateFeature":
                name = "MyFeature"
            elif intent_type == "CreateWorkbench":
                name = "MyWorkbench"
            elif intent_type == "CreateWorkshop":
                name = "MyWorkshop"
            elif intent_type == "DevelopFormFeature":
                name = "MyFormFeature"
            elif intent_type == "DevelopToolObject":
                name = "MyToolObject"
            elif intent_type == "DevelopCustomTool":
                name = "MyCustomTool"
            else:
                return None

        # Convert string to IntentType enum
        try:
            itype = IntentType(intent_type)
        except (ValueError, TypeError):
            return None

        # Auto-detect framework if not specified (prefer .edu with modules)
        if not framework:
            try:
                from analyzer import WorkspaceAnalyzer
                snap = WorkspaceAnalyzer(self.workspace_root).analyze()
                # Prefer frameworks that have modules
                for fw in snap.frameworks:
                    if fw.modules:
                        framework = fw.name
                        break
                if not framework:
                    for fw in snap.frameworks:
                        framework = fw.name
                        break
            except Exception:
                pass

        intent_params = {}
        if typed_req:
            # target_entity is a requirement category (feature/document/...).
            # It must NOT double as the CATIA late type: CATImplementClass and
            # the .dico line need a component that exists. Keep both fields
            # separate and let the generator refuse a missing late type.
            intent_params.update({
                "target_entity": getattr(typed_req, "target_entity", "unknown"),
                "target_late_type": getattr(typed_req, "target_late_type", None),
                "target_late_type_state": getattr(typed_req, "target_late_type_state", "UNKNOWN"),
                "target_late_type_candidates": getattr(typed_req, "target_late_type_candidates", []),
                "target_late_type_reason": getattr(typed_req, "target_late_type_reason", ""),
                "behavior_aspect": getattr(typed_req, "behavior_aspect", "unknown"),
                "behavior_aspects": getattr(typed_req, "behavior_aspects", []),
                "extension_point": getattr(typed_req, "extension_point", "unknown"),
                "candidate_interfaces": getattr(typed_req, "candidate_interfaces", []),
                "matched_domains": getattr(typed_req, "matched_domains", []),
                "is_multi_domain": getattr(typed_req, "is_multi_domain", False),
            })

        if intent_type in ("DevelopFormFeature", "DevelopToolObject", "DevelopCustomTool"):
            if any(k in request_lower for k in ("catboolremoval", "removal", "cut", "pocket", "布尔减", "减料")):
                boolean_type = "CATBoolRemoval"
            elif any(k in request_lower for k in ("catboolintersection", "intersection", "intersect", "布尔交", "交集")):
                boolean_type = "CATBoolIntersection"
            else:
                boolean_type = "CATBoolUnion"

            if any(k in request_lower for k in ("mechanicalelement", "mechanical element", "tool_type=element", "tool_type: element")):
                tool_type = "element"
            else:
                tool_type = "set"

            if intent_type == "DevelopFormFeature":
                mount_mode = "partbody"
            elif intent_type == "DevelopToolObject":
                mount_mode = "part"
            else:
                mount_mode = ""
                if clarification and isinstance(getattr(clarification, "resolved", None), dict):
                    mount_mode = clarification.resolved.get("mount_mode", "") or ""
                if not mount_mode:
                    try:
                        from requirements import RequirementsClarifier
                        mount_mode = RequirementsClarifier()._extract_mount_mode(request_lower) or ""
                    except Exception:
                        mount_mode = ""

            include_probe = any(k in request_lower for k in ("include_probe=true", "include_probe: true", "include_probe", "with probe", "探针"))
            intent_params.update({
                "boolean_type": boolean_type,
                "tool_type": tool_type,
                "mount_mode": mount_mode,
                "include_probe": include_probe,
            })

        intent = Intent(
            type=itype,
            name=name,
            module=(module or "MyModule") + ("" if (module or "").endswith(".m") else ".m"),
            framework=framework or "MyFramework",
            params=intent_params,
            requirements=typed_req.to_dict() if (typed_req and hasattr(typed_req, "to_dict")) else None,
        )

        # Plan
        try:
            planner = Planner()
            plan = planner.plan(intent)
            return {
                "intent": intent.to_dict(),
                "plan": plan.to_dict() if plan else {},
                "steps": len(plan.steps) if plan and hasattr(plan, 'steps') else 0,
                "typed_requirement": typed_req.to_dict() if (typed_req and hasattr(typed_req, "to_dict")) else None,
            }
        except Exception:
            return {
                "intent": intent.to_dict(),
                "plan": {},
                "steps": 0,
                "typed_requirement": typed_req.to_dict() if (typed_req and hasattr(typed_req, "to_dict")) else None,
            }

    def _extension_late_type_gate(self, plan: dict, clarification) -> Optional[dict]:
        """Block extension generation until the target is a real component.

        Returns a needs_clarification result, or None when generation may
        proceed (including every non-extension intent, which has no late type).
        """
        intent_data = plan.get("intent", {}) if isinstance(plan, dict) else {}
        intent_type = str(intent_data.get("type", ""))
        if "Extension" not in intent_type:
            return None

        generation = self._construction_generation_args(plan)
        if generation.get("target_object"):
            return None

        candidates = list(generation.get("late_type_candidates") or [])
        state = generation.get("late_type_state") or "UNKNOWN"
        entity = generation.get("target_entity") or "unknown"
        return KernelResult(
            status="needs_clarification", mode="develop", state=self._state.value,
            message=(
                f"Extension target '{entity}' is a requirement category, not a CATIA late type. "
                "Name the real component the extension must register against."
            ),
            data={
                "clarification": clarification.to_dict() if clarification else {},
                "target_entity": entity,
                "target_late_type": None,
                "target_late_type_state": state,
                "target_late_type_candidates": candidates,
                "reason": "target_entity_is_not_a_late_type",
                "notes": (
                    "CATImplementClass and the .dico line need a component from the shipped "
                    "dictionary or the CAADoc samples. Regenerating with a category name "
                    "would register an unknown type."
                ),
            },
        ).to_dict()

    def _determine_evidence_demand(self, plan: dict, request: str) -> str:
        """Determine knowledge evidence demand for DEVELOP pipeline.

        Returns:
            "none": Scaffold/boilerplate generation with self-contained templates.
                    No external API knowledge grounding needed (eliminates redundant
                    Catalog queries and context pollution).
            "targeted": Request involves specific CAA domain concepts (selection,
                        color, BRep, geometry, etc.) that benefit from verified
                        API pattern injection.
        """
        intent_data = plan.get("intent", {}) if plan else {}
        intent_type = intent_data.get("type", "")

        # 1. Deterministic structural scaffolds: always "none"
        if intent_type in ("CreateFramework", "CreateModule", "CreateComponent", "CreateInterface"):
            return "none"

        # 2. Command / Dialog: check if specific domain API evidence is requested
        domain_triggers = (
            "select", "pick", "filter", "color", "vis", "render",
            "brep", "topo", "geom", "curve", "surface", "mesh",
            "feature", "part", "product", "asm", "assembly", "constraint",
            "update", "recompute", "persist", "stream", "container",
            "drafting", "drawing", "view", "sheet", "ref",
            "选择", "过滤", "颜色", "渲染", "拓扑", "几何", "曲面", "网格",
            "特征", "装配", "约束", "更新", "持久化", "工程图", "参考",
        )
        req_lower = request.lower()
        if any(trigger in req_lower for trigger in domain_triggers):
            return "targeted"

        # Pure command/dialog scaffolds without domain features are self-contained
        if intent_type in ("CreateCommand", "CreateCommandWithDialog", "CreateDialog"):
            return "none"

        return "none"

    def _try_header_lookup(self, request: str) -> Optional[dict]:
        """Check if request is an authoritative header/framework lookup (HeaderMap)."""
        import re
        request_lower = request.lower()

        # Pattern 1: explicit .h file mentioned, e.g. "CATIVisProperties.h 在哪个 Framework"
        h_match = re.search(r'\b([A-Za-z0-9_]+)\.h\b', request, re.IGNORECASE)
        stem = None
        if h_match:
            stem = h_match.group(1)
        elif any(kw in request_lower for kw in ("header", "头文件")) and any(
            kw in request_lower for kw in ("framework", "框架", "module", "模块", "which", "where", "哪", "属于", "位于")
        ):
            # Pattern 2: "CATIVisProperties 头文件在哪个框架"
            id_match = re.search(r'\b(CAT[A-Z0-9][A-Za-z0-9_]*)\b', request)
            if id_match:
                stem = id_match.group(1)

        if not stem:
            return None

        # Check if query intent relates to header location / framework attribution
        header_intent = (
            h_match is not None
            or any(kw in request_lower for kw in ("framework", "框架", "module", "模块", "which", "where", "哪", "属于", "位于", "header", "头文件"))
        )
        if not header_intent:
            return None

        r = self.retrieval
        if not r:
            return None

        try:
            hm = r.header_map
            hit = hm.lookup(stem) if hm else None
        except Exception:
            hit = None

        if hit:
            mod, fw = hit
            return KernelResult(
                status="ok", mode="analyze", state=self._state.value,
                message=f"{stem}.h belongs to Framework '{fw}' (Module '{mod}').",
                data={
                    "query_type": "header_lookup",
                    "header": f"{stem}.h",
                    "framework": fw,
                    "module": mod,
                },
            ).to_dict()

        # If explicit .h was queried with location intent, early stop with not found instead of falling through
        if h_match and any(kw in request_lower for kw in ("framework", "框架", "module", "模块", "which", "where", "哪", "属于", "位于")):
            return KernelResult(
                status="ok", mode="analyze", state=self._state.value,
                message=f"Header '{stem}.h' was not found in HeaderMap index.",
                data={
                    "query_type": "header_lookup",
                    "header": f"{stem}.h",
                    "matched": "not_found",
                },
            ).to_dict()

        return None

    def _try_method_lookup(self, request: str) -> Optional[dict]:
        """Check if request is an authoritative interface/method query (MethodIndex)."""
        import re
        request_lower = request.lower()

        # Check intent: querying methods of a type
        method_keywords = (
            "method", "methods", "方法", "函数", "有哪些方法", "包含哪些方法",
            "包含什么方法", "提供的方法", "接口方法", "api", "apis"
        )
        if not any(kw in request_lower for kw in method_keywords):
            return None

        # Extract candidate CAA type name: typically CAT[A-Z0-9]\w+ or PascalCase
        type_candidates = re.findall(r'\b(CAT[A-Z0-9][A-Za-z0-9_]*)\b', request)
        if not type_candidates:
            m = re.search(r'(?:methods?\s+of|method\s+in)\s+([A-Za-z0-9_]+)', request, re.IGNORECASE)
            if m:
                type_candidates = [m.group(1)]

        if not type_candidates:
            return None

        r = self.retrieval
        if not r:
            return None

        try:
            mi = r.method_index
            if not mi:
                return None
        except Exception:
            return None

        for cand in type_candidates:
            if mi.has_type(cand):
                methods = mi.methods_of(cand)
                return KernelResult(
                    status="ok", mode="analyze", state=self._state.value,
                    message=f"Found {len(methods)} methods for {cand}.",
                    data={
                        "query_type": "method_lookup",
                        "type": cand,
                        "methods": methods,
                        "count": len(methods),
                    },
                ).to_dict()

        return None

    @staticmethod
    def _chain_contract_ok(cand: dict) -> tuple:
        """Promote a candidate only when explorer labels and dataflow agree with the evidence contract.

        Kernel independently verifies:
        1. Connectivity status is 'connected' and evidence_tier is 'grounded_candidate_chain'.
        2. Parse status is exactly 'ok' and source SHA256 is present.
        3. Index consistency is exactly 'consistent'. Root-path match without
           metadata verification is not consistency evidence.
        4. All steps are in a single, non-global function scope.
        5. No error branch steps and no unresolved method owner ambiguity.
        6. Def-Use dataflow integrity: every caller_def belongs to the step's
           function scope, is a start definition or a prior result_def, and the
           target type is produced by a step that carries a matching result_def.
        """
        if not isinstance(cand, dict):
            return False, "candidate is not a dict"
        if cand.get("connectivity_status") != "connected":
            return False, "connectivity_status is not connected"
        if cand.get("evidence_tier") != "grounded_candidate_chain":
            return False, "evidence_tier is not grounded_candidate_chain"
        if cand.get("parse_status") != "ok":
            return False, f"parse_status={cand.get('parse_status')!r}"
        if not cand.get("source_sha256"):
            return False, "missing source_sha256"
        consistency = cand.get("index_consistency")
        # Stage gate: only a completed metadata-vs-source check may promote.
        # ChainExplorer does not emit "consistent" today, so live queries stay
        # fragments. Root-path match, unknown, stale, and any other label are
        # not consistency evidence. Do not stamp "consistent" to reopen this.
        if consistency != "consistent":
            return False, f"index_consistency={consistency!r}"

        steps = cand.get("steps") or []
        if not steps:
            return False, "no steps"

        if any(s.get("ownership_status") == "ambiguous" for s in steps if isinstance(s, dict)):
            return False, "unresolved method-owner ambiguity"
        if any(s.get("in_error_branch") for s in steps if isinstance(s, dict)):
            return False, "error-branch step present in claimed chain"

        scopes = {
            s.get("function_scope") for s in steps if isinstance(s, dict) and s.get("function_scope")
        }
        if len(scopes) != 1 or "global" in scopes:
            return False, f"invalid or inconsistent function scopes: {scopes}"

        start_type = (cand.get("start_type") or "").strip()
        target_type = (cand.get("target_type") or "").strip()
        if not start_type or not target_type:
            return False, "missing start_type or target_type"

        live_defs = set()
        target_produced = False

        for idx, s in enumerate(steps):
            if not isinstance(s, dict):
                return False, "step is not a dict"
            scope = s.get("function_scope")
            if not scope:
                return False, f"step {idx} missing function_scope"
            c_def = tuple(s.get("caller_def") or ())
            r_def = tuple(s.get("result_def") or ())
            if not c_def:
                return False, f"step {idx} missing caller_def"
            if len(c_def) != 4:
                return False, f"step {idx} caller_def is not a definition key"
            if c_def[0] != scope:
                return False, f"step {idx} caller_def function does not match function_scope"

            caller_type = (s.get("caller_type") or "").strip()
            if idx == 0:
                if caller_type != start_type:
                    return False, "first step caller_type is not start_type"
                live_defs.add(c_def)
            elif c_def not in live_defs:
                return False, f"step {idx} caller_def not produced by previous steps"

            if r_def:
                if len(r_def) != 4:
                    return False, f"step {idx} result_def is not a definition key"
                if r_def[0] != scope:
                    return False, f"step {idx} result_def function does not match function_scope"
                live_defs.add(r_def)

            res_t = (s.get("result_type") or "").strip()
            if s.get("kind") == "query_interface":
                res_t = res_t or (s.get("target") or "").strip()
            # A type label without a result definition is a claim, not production.
            if res_t == target_type and r_def:
                target_produced = True

        if not target_produced:
            return False, f"target_type {target_type} not produced by any step in chain"

        return True, ""

    def _try_chain_exploration(self, request: str) -> Optional[dict]:
        """Tries to recover an official source-grounded calling chain for an uncovered request."""
        r = self.retrieval
        if r is None or not hasattr(r, "explore_chain"):
            return None

        import re
        ids = re.findall(r'CAT[A-Za-z0-9_]+', request)
        if not ids:
            return None

        # If it's a simple definition query ("...是什么", "...what is..."), let dic_verdict handle it
        is_definition_query = any(k in request for k in ("是什么", "what is", "define", "定义"))
        if len(ids) == 1 and is_definition_query:
            return None

        is_action_query = any(k in request for k in (
            "如何", "怎样", "获取", "创建", "转换", "调用", "实现", "步骤",
            "到", "to", "how", "create", "get", "retrieve", "convert", "chain", "step", "workflow"
        ))

        if len(ids) < 2 and not is_action_query:
            return None

        # Robust direction extraction from query semantics
        m_from_to = re.search(
            r'(?:从|from)\s*(CAT[A-Za-z0-9_]+)\s*(?:到|至|to|获取|提取|转为|转换到)\s*(CAT[A-Za-z0-9_]+)',
            request,
            re.IGNORECASE,
        )
        m_get_from = re.search(
            r'(?:获取|得到|创建|查询|get|retrieve|create)\s*(CAT[A-Za-z0-9_]+)\s*(?:从|通过|via|from)\s*(CAT[A-Za-z0-9_]+)',
            request,
            re.IGNORECASE,
        )
        if m_from_to:
            start, target = m_from_to.group(1), m_from_to.group(2)
        elif m_get_from:
            target, start = m_get_from.group(1), m_get_from.group(2)
        else:
            sub_pat = re.search(
                r'\b(CAT[A-Za-z0-9_]+)\s*(?:到|->|to)\s*(CAT[A-Za-z0-9_]+)\b',
                request,
                re.IGNORECASE,
            )
            if not sub_pat:
                # Identifier order is not a direction. Refuse to guess.
                return None
            start, target = sub_pat.group(1), sub_pat.group(2)

        try:
            exp_result = r.explore_chain(start=start, target=target, query=request, max_candidates=3)
            if exp_result and exp_result.get("status") == "ok" and exp_result.get("candidates"):
                cands = exp_result.get("candidates") or []
                chosen_cand = None
                chosen_promoted = False
                chosen_reject_reason = ""

                # Priority 1: Pick the first candidate that strictly satisfies the full contract
                for cand in cands:
                    promoted, reason = self._chain_contract_ok(cand)
                    if promoted:
                        chosen_cand = cand
                        chosen_promoted = True
                        chosen_reject_reason = ""
                        break

                # Priority 2: If none promoted, pick the best reference fragment
                if chosen_cand is None and cands:
                    chosen_cand = cands[0]
                    chosen_promoted = False
                    _, chosen_reject_reason = self._chain_contract_ok(chosen_cand)

                cand = chosen_cand
                promoted = chosen_promoted
                reject_reason = chosen_reject_reason
                tier = "grounded_candidate_chain" if promoted else "candidate_fragment"

                if promoted:
                    evidence_level = "official_usecase_chain"
                    msg = (
                        f"Grounded candidate call chain from use case '{cand.get('usecase')}': "
                        f"{cand.get('step_count')} static-checked steps (not compiler-verified)."
                    )
                else:
                    evidence_level = "official_usecase_fragment"
                    msg = (
                        f"Official use-case code fragment from '{cand.get('usecase')}': "
                        f"{reject_reason or 'disconnected dataflow'}, "
                        f"{cand.get('step_count')} steps (unverified fragment)."
                    )

                data_payload = {
                    "found": True,
                    "evidence_level": evidence_level,
                    "evidence_tier": tier,
                    "connectivity_status": "connected" if promoted else cand.get("connectivity_status", "disconnected"),
                    "connected": promoted,
                    "fragment_only": not promoted,
                    "contract_reject_reason": reject_reason,
                    "source_grounded": True,
                    "compiler_verified": False,
                    "runtime_verified": False,
                    "uncovered_domain": True,
                    "exploration": exp_result,
                    "candidate": cand,
                    "headers_required": cand.get("headers_required", []),
                    "frameworks_required": cand.get("frameworks_required", []),
                    "modules_from_header_map": cand.get("modules_from_header_map", []),
                    "link_libraries": cand.get("link_libraries", []),
                    "link_libraries_authority": cand.get(
                        "link_libraries_authority", "header_map_module_not_link_with"
                    ),
                    "link_libraries_note": (
                        "link_libraries aliases modules_from_header_map and is not a "
                        "verified Imakefile.mk LINK_WITH list."
                    ),
                    "key_interfaces": cand.get("key_interfaces", []),
                    "steps": cand.get("steps", []),
                    "jev_verdict": cand.get("jev_verdict"),
                    "isolated_candidate_note": (
                        "Candidate call sequence recovered from official CAADoc samples. "
                        "Static-checked against MethodIndex/HeaderMap; requires compilation "
                        "and runtime verification before formal playbook crystallization."
                    ),
                }
                if not promoted:
                    data_payload["disconnected_warning"] = (
                        "Dataflow between start and target is not fully proven connected; "
                        "treat recovered steps as an isolated reference fragment rather than an executable chain."
                    )

                return KernelResult(
                    status="ok", mode="analyze", state=self._state.value,
                    message=msg,
                    data=data_payload,
                ).to_dict()
        except Exception:
            pass
        return None

    def _try_dic_verdict(self, request: str) -> Optional[dict]:
        """Answer existence/attribution from the shipped .dic dictionary.

        This is a verdict, not a search: a NOT-FOUND here means the name is
        absent from every .dic that ships with CATIA, which is a usable
        answer. It deliberately says nothing about callability — a .dic hit
        proves the name ships, not that a public C++ header exists (that
        remains HeaderMap's job).

        Returns None when the request names no identifier-shaped token, so
        ordinary prose still falls through to the workspace default.
        """
        # A workspace operation that happens to contain a CAT-named module is
        # still a workspace operation. Without this guard, "list modules in
        # CATTest" was answered with a dictionary verdict about a module name.
        req_lower = (request or "").lower()
        if any(sig in req_lower for sig in self._WORKSPACE_OP_SIGNALS):
            return None

        candidates = self._extract_caa_candidates(request)
        if not candidates:
            return None
        di = self.dic_index
        if di is None or not getattr(di, "pair_count", 0):
            return None

        resolved = []
        for name in candidates:
            try:
                info = di.resolve_name(name)
            except Exception:
                continue
            if info.get("known"):
                resolved.append(info)

        if not resolved:
            # Nothing known: still a verdict. Name the absence explicitly so
            # the caller does not read it as "the search failed".
            return KernelResult(
                status="not_found", mode="analyze", state=self._state.value,
                message=(
                    f"{', '.join(candidates)} is not present in any shipped "
                    f".dic file (checked against {di.pair_count} "
                    f"component/interface pairs, version {di.source_version or '?'})."
                ),
                data={
                    "query_type": "dic_lookup",
                    "found": False,
                    "checked_names": candidates,
                    "dic": {
                        "pairs": di.pair_count,
                        "interfaces": di.interface_count,
                        "components": di.component_count,
                        "version": di.source_version,
                    },
                    "next_steps": self._dic_absent_next_steps(candidates),
                },
            ).to_dict()

        facts = []
        for info in resolved:
            if info.get("as_interface"):
                impls = info["as_interface"]["implemented_by"]
                lib = info["as_interface"].get("library") or "?"
                facts.append(
                    f"{info['name']} is an INTERFACE implemented by "
                    f"{len(impls)} component(s) ({', '.join(impls[:5])}"
                    f"{' ...' if len(impls) > 5 else ''}), shipped in {lib}"
                )
            if info.get("as_component"):
                ifaces = info["as_component"]["implements"]
                facts.append(
                    f"{info['name']} is a COMPONENT implementing "
                    f"{len(ifaces)} interface(s)"
                )

        header_note = self._header_presence_note(resolved)
        return KernelResult(
            status="ok", mode="analyze", state=self._state.value,
            message="Shipped .dic confirms: " + "; ".join(facts),
            data={
                "query_type": "dic_lookup",
                "found": True,
                "resolved": resolved,
                "facts": facts,
                "header_presence": header_note,
                "caveat": (
                    "A .dic hit proves the name ships with CATIA. It does NOT "
                    "prove a public C++ header or callable API exists — check "
                    "header_presence before writing code against it."
                ),
                "next_steps": self._dic_hit_next_steps(resolved, header_note),
            },
        ).to_dict()

    def _header_presence_note(self, resolved: list) -> dict:
        """Cross-check .dic hits against HeaderMap (callability, not existence)."""
        note = {}
        r = self.retrieval
        hm = None
        if r is not None:
            try:
                hm = r.header_map
            except Exception:
                hm = None
        if hm is None:
            return {"checked": False, "reason": "header_map_unavailable"}

        for info in resolved:
            names = [info["name"]]
            if info.get("as_interface"):
                names += info["as_interface"]["implemented_by"][:5]
            elif info.get("as_component"):
                names += info["as_component"]["implements"][:5]
            for name in names:
                try:
                    hit = hm.lookup(name)
                except Exception:
                    hit = None
                if hit:
                    note[info["name"]] = {
                        "public_header": True,
                        "header": f"{name}.h",
                        "framework": hit[1],
                        "module": hit[0],
                    }
                    break
            else:
                note[info["name"]] = {"public_header": False}
        return note

    def _dic_absent_next_steps(self, candidates: list) -> list:
        """Next steps for a name that no shipped .dic knows.

        The useful distinction here is whether the token even looks like a CAA
        type name: a near-miss identifier deserves a spelling/variant hunt,
        while a product word that merely looks identifier-shaped (CATIAExplode)
        should be reframed as a capability question. Jev supplies that read; the
        absence itself stays a .dic fact either way.
        """
        names = " ".join(candidates[:3]) if candidates else "<Name>"
        first_search = candidates[0] if candidates else "<Name>"

        plausibility = None
        try:
            import jev_judge
            plausibility = jev_judge.identifier_plausibility(candidates)
        except Exception:
            plausibility = None
        probs = (plausibility or {}).get("probabilities") or {}
        likely_type = [n for n in candidates if probs.get(n, 0.0) >= 0.5]
        likely_prose = [n for n in candidates if n in probs and probs[n] < 0.35]

        steps = []
        if likely_prose:
            steps.append(
                "\"" + "\", \"".join(likely_prose) + "\" does not read like a CAA "
                "type name — most likely a product/feature term rather than a "
                "misspelled interface. Ask which CATIA command produces it "
                "instead of guessing interface names."
            )
        if likely_type or not probs:
            steps.append(
                f"Check the spelling and naming variant first (CATI*/CAT*/plural "
                f"forms): python skills/header_map.py {names}"
            )
        steps.append(
            "If the header also misses, broaden to substring search: "
            f"python tools/build_caadoc_index.py --search \"{first_search}\""
        )
        steps.append(
            "If both miss, state that no shipped CAA API carries this name and "
            "ask the user for the product term or a screenshot — do not invent "
            "an interface name to fill the gap"
        )
        return steps

    def _dic_hit_next_steps(self, resolved: list, header_note: dict) -> list:
        callable_names = [n for n, v in header_note.items()
                          if isinstance(v, dict) and v.get("public_header")]
        bare = [i["name"] for i in resolved if i["name"] not in callable_names]
        steps = []
        if callable_names:
            steps.append(
                "These have public headers — print the declaration before coding "
                "(do not read_file the install path): "
                + " ".join(
                    f"python skills/header_map.py --show {n}" for n in callable_names
                )
            )
        if bare:
            steps.append(
                ", ".join(bare) + " ships but has NO public C++ header. Do not "
                "write #include against it; treat it as automation/IDL or a "
                "capability that must be reached through another API."
            )
        steps.append(
            "If the task needs a callable path, ask how the implementing "
            "component is obtained (QueryInterface on an existing instance) "
            "instead of guessing a factory name"
        )
        return steps

    # ─── Native Investigation (Tier A Advisory) ─────────────────

    _NATIVE_INVESTIGATION_SIGNALS = (
        "native command", "native commands", "private interface", "private interfaces",
        "vtable", "virtual table", "reverse engineering", "undocumented api", "no public api",
        "原生命令", "私有接口", "非公开接口", "虚表", "虚函数表", "槽位", "逆向",
        "无公开api", "官方文档查不到",
    )
    _PUBLIC_DOC_SIGNALS = (
        "公开", "官方", "文档", "public", "official", "caadoc", "documentation", "doc",
    )

    def _has_native_investigation_signal(self, request: str) -> bool:
        """Check if request contains explicit Tier A native investigation signals."""
        import re
        req_lower = request.lower()
        for sig in self._NATIVE_INVESTIGATION_SIGNALS:
            if sig in req_lower:
                return True
        if re.search(r'\bslots?\b', req_lower):
            return True
        return False

    def _try_native_investigation_advisory(self, request: str) -> Optional[dict]:
        """Check if request warrants a native investigation advisory (Tier A candidate)."""
        if not self._has_native_investigation_signal(request):
            return None

        req_lower = request.lower()
        has_negative_public = any(neg in req_lower for neg in ("无公开", "非公开", "没有公开", "no public", "without public", "查不到"))
        has_public_intent = not has_negative_public and any(sig in req_lower for sig in self._PUBLIC_DOC_SIGNALS)

        ref_line = "| pb.native_command_investigation | playbooks/pb_native_command_investigation.md | 原生命令逆向调查方法论 | - |"
        references = [ref_line]

        if has_public_intent:
            public_refs = []
            try:
                if self.catalog:
                    entries = self.catalog.search(request, max_results=5)
                    public_refs = [
                        e.raw_line for e in entries
                        if e.raw_line and "pb.native_command_investigation" not in e.raw_line
                    ]
            except Exception:
                pass

            return KernelResult(
                status="ok",
                mode="analyze",
                state=self._state.value,
                message="Native investigation advisory: verify official CAA API and documentation first.",
                data={
                    "query_type": "native_investigation_advisory",
                    "intent_confidence": "candidate",
                    "investigation_recommended": False,
                    "evidence_boundary": "experimental_not_public_api_contract",
                    "playbook": "pb.native_command_investigation",
                    "file": "playbooks/pb_native_command_investigation.md",
                    "advisory": {
                        "trigger_reason": "Query mentions native command alongside public API/documentation intent.",
                        "recommendation": "Verify official CAA documentation first before escalating to reverse engineering.",
                        "investigation_ladder": [
                            "P0 官方 API 检索与 CAADoc 查阅",
                            "P1 官方用例与头文件确认",
                            "P2 已知 Knowledge / Playbook 方案",
                            "P3 原生命令标识与所属 DLL 定位",
                            "P4 二进制/虚表/符号深入排查",
                        ],
                        "core_guardrail": "核心原则：逆向工程证据（如虚表槽位/Slot）是经验性事实证据，不是 Dassault Systèmes 官方 API 合同，不保证跨版本兼容。",
                    },
                    "references": public_refs + references,
                },
            ).to_dict()

        return KernelResult(
            status="ok",
            mode="analyze",
            state=self._state.value,
            message="Native investigation advisory: pb.native_command_investigation",
            data={
                "query_type": "native_investigation_advisory",
                "intent_confidence": "explicit",
                "investigation_recommended": True,
                "evidence_boundary": "experimental_not_public_api_contract",
                "playbook": "pb.native_command_investigation",
                "file": "playbooks/pb_native_command_investigation.md",
                "advisory": {
                    "trigger_reason": "Query indicates native behavior or private interface investigation.",
                    "entry_criteria": [
                        "1. 确认官方 CAA 确无公开方案（已查 CAADoc、头文件、.dico）",
                        "2. 原生 UI 行为明确存在且可稳定复现",
                        "3. 收益明确且了解私有二进制维护风险",
                    ],
                    "investigation_ladder": [
                        "P0 官方 API 检索",
                        "P1 官方用例/文档确认",
                        "P2 已知 Knowledge / Playbook",
                        "P3 原生命令标识与所属 DLL 定位",
                        "P4 二进制/虚表/符号深入排查",
                    ],
                    "core_guardrail": "核心原则：逆向工程证据（如虚表槽位/Slot）是经验性事实证据，不是 Dassault Systèmes 官方 API 合同，不保证跨版本兼容。",
                },
                "references": references,
            },
        ).to_dict()

    # ─── Targeted Module / Brownfield Analysis ─────────────────

    def _parse_maintenance_request(self, request: str, ctx) -> Optional[dict]:
        """Structure natural language request for brownfield maintenance:
        1. Identify whether targeting an existing workspace module (or entity in it)
        2. Detect maintenance / troubleshooting / verification / review intent
        3. Extract the clean problem description
        4. Guard against destructive generator invocation
        """
        import re
        request_lower = request.lower()

        # 1. Intent check: MUST have explicit maintenance/troubleshooting/inspection/verification keywords
        maint_keywords = (
            "maintain", "fix", "troubleshoot", "debug", "issue", "bug", "crash",
            "error", "leak", "problem", "inspect", "analyze", "audit", "review",
            "verify", "lint", "check", "exception", "fault",
            "维护", "排查", "修复", "调试", "解决", "问题", "缺陷", "崩溃",
            "报错", "异常", "泄露", "卡死", "不显示", "闪退", "分析", "检查",
            "校验", "规范", "审查"
        )
        has_maint_intent = any(kw in request_lower for kw in maint_keywords)
        if not has_maint_intent:
            return None

        # Check for explicit greenfield creation markers that indicate the user wants to
        # generate a brand-new component (e.g. "create command FooCmd", "新建命令 FooCmd")
        # unless combined with explicit maintenance verbs like "fix", "maintain", "排查".
        greenfield_pattern = r'\b(?:create|make|generate|add|build|export|新建|创建|生成|新增|添加)\b'
        has_explicit_create = bool(re.search(greenfield_pattern, request, re.IGNORECASE))
        has_fix_override = any(kw in request_lower for kw in ("fix", "maintain", "修复", "维护", "排查", "调试", "verify", "检查", "lint"))
        if has_explicit_create and not has_fix_override:
            return None

        try:
            snap = ctx.snapshot
            if not snap or not snap.frameworks:
                return None
        except Exception:
            return None

        # 2. Module candidate matching
        target_mod = None
        matched_token = ""
        matched_by = ""

        # 1a. Explicit *.m token (e.g. CAABOMToolCmd.m)
        m_matches = re.findall(r'([A-Za-z0-9_]+\.m)\b', request, re.IGNORECASE)
        for m_name in m_matches:
            mod = snap.get_module(m_name)
            if not mod:
                for fw in snap.frameworks:
                    for m in fw.modules:
                        if m.name.lower() == m_name.lower():
                            mod = m
                            break
                    if mod:
                        break
            if mod:
                target_mod = mod
                matched_token = m_name
                matched_by = "dot_m"
                break

        # 1b. Look for preceding keyword: module <name>, maintain <name>, 模块 <name>, 维护 <name>, 修复 <name>, 排查 <name>
        if not target_mod:
            kw_match = re.search(
                r'(?:module|maintain|fix|troubleshoot|verify|inspect|check|模块|维护|修复|排查|检查|分析|调试)\s*[:：\s]?\s*([A-Za-z0-9_]+(?:\.m)?)',
                request,
                re.IGNORECASE
            )
            if kw_match:
                candidate = kw_match.group(1)
                cand_name = candidate if candidate.endswith(".m") else candidate + ".m"
                mod = snap.get_module(cand_name)
                if not mod:
                    for fw in snap.frameworks:
                        for m in fw.modules:
                            if m.name.lower() == cand_name.lower() or m.bare_name.lower() == candidate.lower():
                                mod = m
                                break
                        if mod:
                            break
                if mod:
                    target_mod = mod
                    matched_token = candidate
                    matched_by = "keyword_prefix"

        # 1c. Test alphanumeric tokens in request against all module bare_names/names
        if not target_mod:
            words = re.findall(r'[A-Za-z0-9_]+', request)
            for w in words:
                if len(w) < 3:
                    continue
                for fw in snap.frameworks:
                    for m in fw.modules:
                        if m.bare_name.lower() == w.lower() or m.name.lower() == w.lower():
                            target_mod = m
                            matched_token = w
                            matched_by = "word_module_match"
                            break
                    if target_mod:
                        break
                if target_mod:
                    break

        # 1d. Entity-to-module mapping: check if request mentions a Dialog, Command, Interface, or file in an existing module
        if not target_mod:
            words = re.findall(r'[A-Za-z0-9_]+', request)
            for w in words:
                if len(w) < 4:
                    continue
                w_lower = w.lower()
                for fw in snap.frameworks:
                    for m in fw.modules:
                        # Check commands
                        for c in m.commands:
                            if c.name.lower() == w_lower:
                                target_mod = m
                                matched_token = w
                                matched_by = "entity_command"
                                break
                        if target_mod:
                            break
                        # Check dialogs
                        for d in m.dialogs:
                            if d.name.lower() == w_lower:
                                target_mod = m
                                matched_token = w
                                matched_by = "entity_dialog"
                                break
                        if target_mod:
                            break
                        # Check interfaces
                        for iface in m.interfaces:
                            if iface.name.lower() == w_lower:
                                target_mod = m
                                matched_token = w
                                matched_by = "entity_interface"
                                break
                        if target_mod:
                            break
                        # Check source or header files
                        if m.src_dir_path().exists():
                            for sf in m.src_dir_path().glob("*.*"):
                                if sf.stem.lower() == w_lower:
                                    target_mod = m
                                    matched_token = w
                                    matched_by = "source_file"
                                    break
                        if target_mod:
                            break
                        if m.local_interfaces_dir().exists():
                            for hf in m.local_interfaces_dir().glob("*.*"):
                                if hf.stem.lower() == w_lower:
                                    target_mod = m
                                    matched_token = w
                                    matched_by = "header_file"
                                    break
                        if target_mod:
                            break
                    if target_mod:
                        break
                if target_mod:
                    break

        if not target_mod:
            return None

        # 3. Check verification intent specifically
        verify_keywords = ("verify", "lint", "check", "校验", "规范", "语法", "代码检查")
        is_verify_only = any(kw in request_lower for kw in verify_keywords) and not any(
            kw in request_lower for kw in ("fix", "maintain", "修复", "维护", "重构", "修改", "崩溃", "crash")
        )

        # 4. Extract clean problem description
        problem_desc = request
        if matched_token:
            problem_desc = re.sub(re.escape(matched_token), ' ', problem_desc, flags=re.IGNORECASE)
        problem_desc = re.sub(r'\b(?:module|in|for|the|of|issue|bug|problem|with)\b', ' ', problem_desc, flags=re.IGNORECASE)
        problem_desc = re.sub(r'[，。、：:；;？！?!（）()\[\]{}"\'`]', ' ', problem_desc)
        action_prefixes = (
            "maintain", "fix", "troubleshoot", "debug", "inspect", "analyze", "verify", "lint", "check",
            "维护", "排查", "修复", "调试", "分析", "检查", "校验", "模块"
        )
        for act in action_prefixes:
            problem_desc = re.sub(rf'^\s*{re.escape(act)}\s*', ' ', problem_desc, flags=re.IGNORECASE)
        problem_desc = " ".join(problem_desc.split()).strip()

        return {
            "module": target_mod,
            "target_module": target_mod.name,
            "problem_description": problem_desc,
            "is_verify_only": is_verify_only,
            "action": "verify" if is_verify_only else "maintain",
            "matched_by": matched_by,
            "confidence": "high",
        }

    def _find_target_module(self, request: str, ctx, _skip_parse: bool = False) -> Optional[Any]:
        """Find a Module in workspace matching the request, or None."""
        if not _skip_parse:
            m_info = self._parse_maintenance_request(request, ctx)
            if m_info:
                return m_info["module"]

        import re
        request_lower = request.lower()
        m_matches = re.findall(r'([A-Za-z0-9_]+\.m)\b', request, re.IGNORECASE)
        kw_match = re.search(r'\b(?:module|maintain)\s+([A-Za-z0-9_]+(?:\.m)?)\b', request, re.IGNORECASE)
        has_scan_kw = any(kw in request_lower for kw in ("analyze", "inspect", "check", "maintain", "debug", "audit", "review"))
        if not m_matches and not kw_match and not has_scan_kw:
            return None

        try:
            snap = ctx.snapshot
            if not snap or not snap.frameworks:
                return None
        except Exception:
            return None

        for m_name in m_matches:
            mod = snap.get_module(m_name)
            if mod:
                return mod
            for fw in snap.frameworks:
                for m in fw.modules:
                    if m.name.lower() == m_name.lower():
                        return m

        if kw_match:
            candidate = kw_match.group(1)
            for m_name in (candidate, candidate + ".m" if not candidate.endswith(".m") else candidate):
                mod = snap.get_module(m_name)
                if mod:
                    return mod
                for fw in snap.frameworks:
                    for m in fw.modules:
                        if m.name.lower() == m_name.lower() or m.bare_name.lower() == candidate.lower():
                            return m

        if any(kw in request.lower() for kw in ("analyze", "inspect", "check", "maintain", "debug", "audit", "review")):
            words = re.findall(r'\b[A-Za-z0-9_]+\b', request)
            for w in words:
                if len(w) < 3:
                    continue
                for fw in snap.frameworks:
                    for m in fw.modules:
                        if m.bare_name.lower() == w.lower() or m.name.lower() == w.lower():
                            return m

        return None

    def _rel_or_str(self, p: Path) -> str:
        try:
            return str(p.relative_to(self.workspace_root))
        except Exception:
            return str(p)

    def _locate_relevant_code(self, mod, problem_desc: str, request: str) -> list:
        """
        Locate relevant files, symbols, callbacks and line numbers for the
        problem description. If no problem description is provided, surface
        key entry-point declarations and lifecycle methods.
        """
        locations = []
        try:
            search_files = []
            if mod.src_dir_path().exists():
                search_files.extend(sorted([f for f in mod.src_dir_path().glob("*") if f.is_file() and f.suffix.lower() in (".cpp", ".c", ".cxx")]))
            if mod.local_interfaces_dir().exists():
                search_files.extend(sorted([f for f in mod.local_interfaces_dir().glob("*") if f.is_file() and f.suffix.lower() in (".h", ".hpp")]))
            if mod.public_interfaces_dir().exists():
                search_files.extend(sorted([f for f in mod.public_interfaces_dir().glob("*") if f.is_file() and f.suffix.lower() in (".h", ".hpp")]))

            if not search_files:
                return []

            import re
            combined_text = f"{problem_desc} {request}"
            ascii_words = [w for w in re.findall(r'[A-Za-z0-9_]+', combined_text) if len(w) >= 3 and w.lower() not in ("module", "the", "and", "for", "with", "this", "from")]
            concept_patterns = []
            combined_lower = combined_text.lower()
            if any(k in combined_lower for k in ("dialog", "dlg", "panel", "对话框", "窗口", "面板")):
                concept_patterns.extend(["CATDlgDialog", "CATDlgFrame", "BuildWindow", "Dlg"])
            if any(k in combined_lower for k in ("close", "cancel", "关闭", "退出", "取消")):
                concept_patterns.extend(["GetWindCloseNotification", "Cancel", "Desactivate", "Close", "Destroy"])
            if any(k in combined_lower for k in ("ok", "apply", "确定", "应用")):
                concept_patterns.extend(["GetDiaOKNotification", "GetDiaAPPLYNotification", "OkNotification"])
            if any(k in combined_lower for k in ("crash", "leak", "dump", "崩溃", "闪退", "内存", "泄露", "卡死")):
                concept_patterns.extend(["SetAccessChild", "SetHideStatus", "NULL", "Release", "delete", "Desactivate", "Cancel"])
            if any(k in combined_lower for k in ("table", "list", "column", "表格", "列表", "列宽", "自适应")):
                concept_patterns.extend(["CATDlgList", "CATDlgMultiList", "Column", "Item", "Editor", "Model"])
            if any(k in combined_lower for k in ("button", "btn", "按钮")):
                concept_patterns.extend(["CATDlgPushButton", "GetPushBActivateNotification", "PushButton"])
            if any(k in combined_lower for k in ("export", "excel", "zip", "导出")):
                concept_patterns.extend(["Export", "Excel", "Zip", "Save"])
            if any(k in combined_lower for k in ("command", "cmd", "命令")):
                concept_patterns.extend(["CATStateCommand", "CATCommand", "BuildGraph", "Activate", "Desactivate"])

            all_search_terms = set(ascii_words + concept_patterns)

            scored_hits = []

            for f in search_files:
                f_name = f.name
                f_rel = self._rel_or_str(f)
                try:
                    lines = read_text_strict(f).splitlines()
                except (OSError, UnicodeDecodeError):
                    continue

                file_hit_score = 0
                for term in all_search_terms:
                    if term.lower() in f_name.lower():
                        file_hit_score += 5

                current_class = ""
                current_method = ""

                for idx, line in enumerate(lines, start=1):
                    line_stripped = line.strip()
                    if not line_stripped or line_stripped.startswith("//") or line_stripped.startswith("/*"):
                        continue

                    m_cls = re.match(r'class\s+([A-Za-z0-9_]+)\s*(?::\s*public\s+([A-Za-z0-9_]+))?', line_stripped)
                    if m_cls:
                        current_class = m_cls.group(1)

                    m_mth = re.match(r'(?:[A-Za-z0-9_:]+\s+)?([A-Za-z0-9_]+::[A-Za-z0-9_]+)\s*\(', line_stripped)
                    if m_mth:
                        current_method = m_mth.group(1)

                    enclosing_symbol = current_method or current_class or f_name

                    matched_terms = []
                    for term in all_search_terms:
                        if term.lower() in line_stripped.lower():
                            matched_terms.append(term)

                    is_callback = "AddCallback" in line_stripped or "GetWindCloseNotification" in line_stripped or "Notification" in line_stripped
                    is_lifecycle = any(k in line_stripped for k in ("BuildWindow", "BuildGraph", "Activate", "Cancel", "Desactivate", "Destructor"))
                    is_class_decl = bool(m_cls)

                    line_score = len(matched_terms) * 10
                    if is_callback:
                        line_score += 8
                    if is_lifecycle:
                        line_score += 6
                    if is_class_decl:
                        line_score += 4
                    line_score += file_hit_score

                    if matched_terms or ((is_callback or is_lifecycle or is_class_decl) and not problem_desc):
                        reasons = []
                        if matched_terms:
                            reasons.append(f"matches {', '.join(matched_terms[:3])}")
                        if is_callback:
                            reasons.append("event callback")
                        if is_lifecycle:
                            reasons.append("lifecycle method")
                        if is_class_decl:
                            reasons.append("class declaration")

                        snippet = line_stripped[:120]
                        scored_hits.append((
                            line_score,
                            {
                                "file": f_rel,
                                "line": idx,
                                "symbol": enclosing_symbol,
                                "snippet": snippet,
                                "reason": "; ".join(reasons) if reasons else "relevant structure",
                            }
                        ))

            scored_hits.sort(key=lambda x: x[0], reverse=True)

            seen = set()
            for _, hit in scored_hits:
                key = (hit["file"], hit["line"])
                if key not in seen:
                    seen.add(key)
                    locations.append(hit)
                    if len(locations) >= 12:
                        break

        except Exception:
            pass

        return locations

    @staticmethod
    def _parse_imakefile(imakefile_path: Path) -> dict:
        """Extract basic build config from Imakefile.mk"""
        if not imakefile_path or not imakefile_path.exists():
            return {}
        try:
            content = read_text_strict(imakefile_path)
        except Exception:
            return {}

        lines = content.splitlines()
        unfolded = []
        buf = ""
        for line in lines:
            line_str = line.strip()
            if line_str.startswith("#"):
                continue
            if line_str.endswith("\\"):
                buf += line_str[:-1] + " "
            else:
                buf += line_str
                if buf:
                    unfolded.append(buf.strip())
                buf = ""
        if buf:
            unfolded.append(buf.strip())

        built_type = None
        link_with = []
        sys_libs = []

        import re
        for entry in unfolded:
            m_type = re.match(r'BUILT_OBJECT_TYPE\s*=\s*(.+)', entry, re.IGNORECASE)
            if m_type:
                built_type = m_type.group(1).strip()
            m_link = re.match(r'LINK_WITH\s*=\s*(.+)', entry, re.IGNORECASE)
            if m_link:
                link_with = [item for item in m_link.group(1).split() if item]
            m_sys = re.match(r'SYS_LIBS\s*=\s*(.+)', entry, re.IGNORECASE)
            if m_sys:
                sys_libs = [item for item in m_sys.group(1).split() if item]

        return {
            "built_object_type": built_type,
            "link_with": link_with,
            "sys_libs": sys_libs,
        }

    def _analyze_target_module(self, mod, ctx, request: str, maintenance_info: Optional[dict] = None) -> dict:
        """Produce deep, read-only analysis of a specific existing module."""
        # 1. Source files and headers
        src_files = []
        if mod.src_dir_path().exists():
            src_files = sorted([f for f in mod.src_dir_path().glob("*") if f.is_file() and f.suffix.lower() in (".cpp", ".c", ".cxx")])

        local_headers = []
        if mod.local_interfaces_dir().exists():
            local_headers = sorted([f for f in mod.local_interfaces_dir().glob("*") if f.is_file() and f.suffix.lower() in (".h", ".hpp")])

        pub_headers = []
        if mod.public_interfaces_dir().exists():
            pub_headers = sorted([f for f in mod.public_interfaces_dir().glob("*") if f.is_file() and f.suffix.lower() in (".h", ".hpp")])

        imakefile_p = mod.imakefile_path()

        files_info = {
            "src": [self._rel_or_str(f) for f in src_files],
            "local_interfaces": [self._rel_or_str(f) for f in local_headers],
            "public_interfaces": [self._rel_or_str(f) for f in pub_headers],
            "imakefile": self._rel_or_str(imakefile_p) if imakefile_p.exists() else None,
        }

        # 2. Build configuration from Imakefile.mk
        build_config = self._parse_imakefile(imakefile_p)

        # 3. Entities
        entities_info = {
            "commands": [c.name for c in mod.commands],
            "dialogs": [d.name for d in mod.dialogs],
            "interfaces": [i.name for i in mod.interfaces],
            "components": [c.name for c in mod.components],
        }

        # 4. Filter diagnostics
        module_diags = []
        workspace_diags = []
        try:
            from diagnostics import diagnose_workspace
            diag_summary = diagnose_workspace(ctx)
            all_diags = diag_summary.get("diagnostics", [])

            mod_names = {mod.name.lower(), mod.bare_name.lower()}
            for c in mod.commands:
                mod_names.add(c.name.lower())
            for d in mod.dialogs:
                mod_names.add(d.name.lower())
            for i in mod.interfaces:
                mod_names.add(i.name.lower())
            for c in mod.components:
                mod_names.add(c.name.lower())

            for d in all_diags:
                ent = (d.get("entity") or "").lower()
                fix_file = ""
                if d.get("fix_plan"):
                    fix_file = str(d["fix_plan"].get("file") or "").lower()

                if (ent and ent in mod_names) or (mod.name.lower() in fix_file):
                    module_diags.append(d)
                else:
                    workspace_diags.append(d)
        except Exception:
            pass

        # 5. Problem description, maintenance context, and critical code locations
        problem_desc = maintenance_info.get("problem_description", "") if maintenance_info else ""
        
        maint_ctx = None
        active_build_errors = []
        context_status = "NOT_CREATED"
        context_reason = ""
        context_path_str = ""

        try:
            from maintenance_context import (
                load_context,
                save_context,
                MaintenanceContext,
                generate_task_id,
                get_context_path,
            )
            ctx_p = get_context_path(ctx.workspace_root, mod.name)
            context_path_str = str(ctx_p) if ctx_p else ""

            if maintenance_info is not None:
                # Genuine maintenance request: load or create/update context
                if ctx_p and ctx_p.exists():
                    maint_ctx = load_context(ctx.workspace_root, mod.name)
                    if not maint_ctx:
                        context_status = "ERROR"
                        context_reason = f"corrupted_context_file: {ctx_p.name}"
                        logger.warning(f"Maintenance context file at {ctx_p} is corrupted. Aborting overwrite.")
                else:
                    maint_ctx = None

                if context_status != "ERROR":
                    if not maint_ctx:
                        task_id = generate_task_id(str(ctx.workspace_root), mod.name, request)
                        maint_ctx = MaintenanceContext(
                            task_id=task_id,
                            workspace=str(ctx.workspace_root),
                            target_module=mod.name,
                            original_request=request,
                            problem_description=problem_desc,
                            status="active",
                        )
                        context_status = "CREATED"
                    else:
                        # Existing context loaded
                        if maint_ctx.status == "active":
                            orig_desc = (maint_ctx.problem_description or "").strip()
                            new_desc = problem_desc.strip()
                            if orig_desc and new_desc and orig_desc != new_desc:
                                # Scheme A: Do NOT silently overwrite original problem_description!
                                # Preserve original description and record new request as follow_up
                                from datetime import datetime
                                if not hasattr(maint_ctx, "follow_up_requests") or maint_ctx.follow_up_requests is None:
                                    maint_ctx.follow_up_requests = []
                                maint_ctx.follow_up_requests.append({
                                    "request": request,
                                    "problem_description": new_desc,
                                    "timestamp": datetime.now().isoformat(),
                                })
                                context_status = "REUSED_ACTIVE"
                                context_reason = f"active_task_reused: preserved original description '{orig_desc}'"
                            elif not orig_desc and new_desc:
                                maint_ctx.problem_description = new_desc
                                context_status = "UPDATED"
                            else:
                                context_status = "REUSED_ACTIVE"
                                context_reason = "identical_active_task"
                        else:
                            # Task was completed/inactive: do NOT silently reactivate or overwrite history!
                            # Maintain immutable completed lifecycle contract
                            context_status = "INACTIVE_TASK_EXISTS"
                            context_reason = (
                                f"module_task_{maint_ctx.status}: previous task '{maint_ctx.task_id}' is {maint_ctx.status}. "
                                f"Please archive or remove it to start a new maintenance task."
                            )

                        active_build_errors = maint_ctx.unresolved_build_errors
            else:
                # Pure informational query: read-only, NEVER create on disk
                context_status = "NOT_CREATED"
                context_reason = "informational_analysis"
                if ctx_p and ctx_p.exists():
                    existing = load_context(ctx.workspace_root, mod.name)
                    if existing:
                        maint_ctx = existing
                        active_build_errors = maint_ctx.unresolved_build_errors
                    else:
                        context_status = "ERROR"
                        context_reason = f"corrupted_context_file: {ctx_p.name}"
        except Exception as e:
            logger.warning(f"Error resolving maintenance context for {mod.name}: {e}")
            maint_ctx = None
            active_build_errors = []
            context_status = "ERROR"
            context_reason = f"context_load_error: {e}"

        relevant_locations = self._locate_relevant_code(mod, problem_desc, request)

        # Prepend L0 direct build errors if present
        if active_build_errors:
            l0_locations = []
            for b_err in active_build_errors:
                l0_locations.append({
                    "file": b_err.get("file") or f"{mod.name} (linker)",
                    "line": b_err.get("line") or 0,
                    "symbol": f"[{b_err.get('code') or 'BUILD_ERR'}]",
                    "context": b_err.get("message") or b_err.get("raw", ""),
                    "reason": f"L0 Direct Build Evidence ({b_err.get('kind', 'compiler_error')})",
                    "level": "L0",
                })
            relevant_locations = l0_locations + relevant_locations

        # 6. Problem-Aware Knowledge & Failure Patterns
        knowledge_refs = {}
        failure_patterns = []
        try:
            q_terms = [mod.bare_name]
            if problem_desc:
                q_terms.append(problem_desc)
            if mod.dialogs or any("dlg" in f.lower() for f in files_info.get("src", [])):
                q_terms.append("dialog")
            elif mod.commands:
                q_terms.append("command")

            lookup_query = " ".join(q_terms)
            knowledge_refs = self._lookup_knowledge(lookup_query)

            refs = knowledge_refs.get("references", [])
            for r in refs:
                if "failure_patterns" in r or "fp_" in r:
                    failure_patterns.append(r)

            if problem_desc and not failure_patterns and self.catalog:
                fp_query = f"failure pattern {problem_desc}"
                fp_entries = self.catalog.search(fp_query, max_results=5)
                for e in fp_entries:
                    if getattr(e, "category", "") == "failure_pattern" or "failure_patterns" in getattr(e, "file", ""):
                        if e.raw_line not in failure_patterns:
                            failure_patterns.append(e.raw_line)
        except Exception:
            pass

        # 7. Targeted Single-Module Verification (Static Code + UI Lint)
        verification_data = {}
        total_code_errors = 0
        total_code_warnings = 0
        total_ui_findings = 0
        files_verified = 0
        try:
            from verifier import CodeVerifier
            from ui_lint import UILinter

            skill_root = Path(__file__).parent.parent
            verifier = CodeVerifier(skill_root=skill_root)
            code_res = verifier.verify_module(mod.path)

            linter = UILinter()
            ui_findings = linter.lint_module(Path(mod.path))

            code_dict = code_res.to_dict()
            ui_dict = [f.to_dict() for f in ui_findings]

            total_code_errors = code_res.error_count
            total_code_warnings = code_res.warning_count
            total_ui_findings = len(ui_findings)
            files_verified = code_res.files_checked

            ui_errors = sum(1 for f in ui_findings if f.severity == "error")
            ui_warnings = sum(1 for f in ui_findings if f.severity == "warning")

            verification_data = {
                "status": "clean" if (total_code_errors + ui_errors == 0 and total_code_warnings + ui_warnings == 0) else "has_issues",
                "summary": {
                    "files_checked": files_verified,
                    "code_errors": total_code_errors,
                    "code_warnings": total_code_warnings,
                    "ui_findings": total_ui_findings,
                    "ui_errors": ui_errors,
                    "ui_warnings": ui_warnings,
                    "total_issues": total_code_errors + total_code_warnings + total_ui_findings,
                },
                "code_issues": code_dict.get("issues", []),
                "ui_findings": ui_dict,
            }
        except Exception as e:
            verification_data = {"status": "error", "message": str(e)}

        self._state = KernelState.COMPLETED

        # Persist updated context snapshot ONLY for genuine maintenance requests (never on ERROR or INACTIVE_TASK_EXISTS)
        if maint_ctx and maintenance_info is not None and context_status not in ("ERROR", "INACTIVE_TASK_EXISTS"):
            try:
                maint_ctx.candidate_locations = relevant_locations[:15]
                maint_ctx.verification_findings = verification_data.get("code_issues", [])
                save_context(maint_ctx)
            except Exception as e:
                logger.warning(f"Failed to save maintenance context snapshot: {e}")

        if maintenance_info and maintenance_info.get("is_verify_only"):
            msg = f"Targeted verification for module {mod.name}: {files_verified} files checked, {total_code_errors} error(s), {total_code_warnings} warning(s), {total_ui_findings} UI finding(s)."
        elif problem_desc:
            msg = f"Targeted maintenance analysis for module {mod.name} on '{problem_desc}': {len(src_files)} sources, {len(relevant_locations)} key location(s), {len(failure_patterns)} failure pattern(s)."
        else:
            msg = f"Targeted analysis for module {mod.name}: {len(src_files)} sources, {len(module_diags)} diagnostics, {total_code_errors + total_ui_findings} verification issue(s)."

        return KernelResult(
            status="ok",
            mode="analyze",
            state=self._state.value,
            message=msg,
            data={
                "target_module": mod.name,
                "framework": mod.framework.name if mod.framework else None,
                "path": str(mod.path),
                "problem_description": problem_desc,
                "maintenance_context_status": context_status,
                "maintenance_context_reason": context_reason,
                "context_path": context_path_str,
                "task_id": maint_ctx.task_id if maint_ctx else "",
                # Named maintenance_status, not status: KernelResult.to_dict()
                # flattens data over the top-level fields, so a "status" key here
                # would replace the result status ("ok") with the context status
                # ("active") and every caller would see a failed analysis.
                "maintenance_status": maint_ctx.status if maint_ctx else "",
                "files": files_info,
                "build_config": build_config,
                "entities": entities_info,
                "relevant_locations": relevant_locations,
                "active_build_errors": active_build_errors,
                "runtime_feedback": maint_ctx.runtime_feedback if maint_ctx else [],
                "verification": verification_data,
                "diagnostics": {
                    "module_specific": module_diags,
                    "workspace_scope": workspace_diags,
                },
                "knowledge": knowledge_refs,
                "failure_patterns": failure_patterns,
            }
        ).to_dict()

    def _construction_generation_args(self, plan: dict) -> dict:
        """Read semantic fields from the construction step, not only Intent.params.

        Planner may already have copied candidate_interfaces into the
        create_extension step. Execution must use that step. Falling back to
        Intent.params covers plans built before the template placeholders.
        """
        intent_data = plan.get("intent", {}) if isinstance(plan, dict) else {}
        params = intent_data.get("params") or {}
        steps = ((plan.get("plan") or {}).get("steps") or []) if isinstance(plan, dict) else []
        step = next((item for item in steps if item.get("action") == "create_extension"), None)
        step_params = (step or {}).get("params") or {}

        interfaces = step_params.get("interfaces")
        if interfaces is None:
            interfaces = step_params.get("candidate_interfaces")
        if interfaces is None:
            interfaces = params.get("candidate_interfaces") or []
        if isinstance(interfaces, str):
            interfaces = [interfaces] if interfaces else []

        aspects = step_params.get("behavior_aspects")
        if aspects is None:
            aspects = params.get("behavior_aspects") or []
        if isinstance(aspects, str):
            aspects = [aspects] if aspects else []

        target = (
            step_params.get("target_object")
            or step_params.get("target_late_type")
            or params.get("target_late_type")
            or ""
        )
        return {
            "interfaces": list(interfaces),
            "behavior_aspects": list(aspects),
            "target_object": target,
            "target_entity": step_params.get("target_entity") or params.get("target_entity"),
            "late_type_state": (
                step_params.get("target_late_type_state")
                or params.get("target_late_type_state")
                or "UNKNOWN"
            ),
            "late_type_candidates": (
                step_params.get("target_late_type_candidates")
                or params.get("target_late_type_candidates")
                or []
            ),
            "extension_point": step_params.get("extension_point") or params.get("extension_point"),
        }

    # Explicit canonical IntentType -> develop handler dispatch table.
    # Avoids substring checks (e.g. "Command" in "RenameCommand").
    _MFF_INTENT_TYPES = frozenset({
        "DevelopFormFeature",
        "DevelopToolObject",
        "DevelopCustomTool",
    })

    _DEV_INTENT_DISPATCH = {
        "CreateCommand": "command",
        "CreateCommandWithDialog": "command_with_dialog",
        "DevelopFormFeature": "mff_form_feature",
        "DevelopToolObject": "mff_tool_object",
        "DevelopCustomTool": "mff_custom_tool",
        "CreateFeature": "feature",
        "CreateFeatureWithFactory": "feature",
        "CreateExtension": "extension",
        "CreateFramework": "framework",
        "CreateModule": "module",
        "CreateWorkbench": "workbench",
        "CreateWorkshop": "workshop",
        "CreateInterface": "interface",
        "CreateDialog": "dialog",
        "CreateComponent": "component",
    }

    @staticmethod
    def _merge_intent_params(plan: dict, intent_data: dict) -> dict:
        """Merge canonical intent params with plan step[0] overrides."""
        merged = dict(intent_data.get("params") or {})
        steps = (plan.get("plan") or {}).get("steps") or []
        step_params = steps[0].get("params") if steps and isinstance(steps[0], dict) else None
        if isinstance(step_params, dict):
            for k, v in step_params.items():
                if v is not None and v != "":
                    merged[k] = v
                elif k not in merged:
                    merged[k] = v
        return merged

    def _execute_develop_plan(
        self, plan: dict, preview: bool = False, extras: Optional[dict] = None
    ) -> dict:
        """Execute a development plan via existing actions"""
        intent_data = plan.get("intent", {})
        intent_type = intent_data.get("type", "")
        handler_key = self._DEV_INTENT_DISPATCH.get(intent_type)
        name = intent_data.get("name", "")
        module = intent_data.get("module", "MyModule.m")
        framework = intent_data.get("framework", "MyFramework")
        generation = self._construction_generation_args(plan)

        try:
            from actions import (
                ActionContext,  # noqa: F401
                create_dialog,
                create_framework,
                create_interface,
                create_module,
                create_workbench,
                create_workshop,
                create_component,
            )
            from intents import create_executable_command, create_feature, create_extension

            ctx = self.action_context

            if handler_key in ("command", "command_with_dialog"):
                # CreateCommandWithDialog must actually generate the dialog
                # (files + BuildGraph wiring); otherwise the button opens nothing.
                merged_params = self._merge_intent_params(plan, intent_data)
                raw_dialog_name = merged_params.get("dialog_name")
                dialog_name = (
                    raw_dialog_name.strip()
                    if handler_key == "command_with_dialog" and isinstance(raw_dialog_name, str) and raw_dialog_name.strip()
                    else None
                )
                result = create_executable_command(
                    ctx, name=name, module=module, framework=framework,
                    with_dialog=(handler_key == "command_with_dialog"),
                    dialog_name=dialog_name,
                )
            elif handler_key in ("mff_form_feature", "mff_tool_object", "mff_custom_tool"):
                import tempfile
                from changeset import ChangeSet
                from actions import finalize_authorization_object

                merged_params = self._merge_intent_params(plan, intent_data)
                boolean_type = merged_params.get("boolean_type") or "CATBoolUnion"
                tool_type = merged_params.get("tool_type") or "set"
                mount_mode = merged_params.get("mount_mode") or ""
                include_probe = bool(merged_params.get("include_probe", False))

                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp_root = Path(tmpdir)
                    if handler_key == "mff_form_feature":
                        from form_feature_developer import generate_form_feature
                        gen_res = generate_form_feature(
                            workspace_dir=tmp_root,
                            feature_name=name,
                            framework_name=framework,
                            module_name=module,
                            boolean_type=boolean_type,
                            dry_run=False,
                            include_probe=include_probe,
                        )
                    elif handler_key == "mff_tool_object":
                        from tool_object_developer import generate_tool_object
                        gen_res = generate_tool_object(
                            workspace_dir=tmp_root,
                            tool_name=name,
                            framework_name=framework,
                            module_name=module,
                            tool_type=tool_type,
                            dry_run=False,
                        )
                    else:
                        from mount_selector import generate_custom_tool
                        try:
                            gen_res = generate_custom_tool(
                                workspace_dir=tmp_root,
                                name=name,
                                mount_mode=mount_mode,
                                framework_name=framework,
                                module_name=module,
                                tool_type=tool_type,
                                boolean_type=boolean_type,
                                dry_run=False,
                                include_probe=include_probe,
                            )
                        except ValueError as ve:
                            return {"status": "error", "message": str(ve)}

                    cs = ChangeSet(
                        action=intent_type,
                        description=f"{intent_type}: {name} ({gen_res.get('mount_mode', '')})",
                    )
                    for abs_str in gen_res.get("files_generated", []):
                        abs_p = Path(abs_str)
                        rel_p = abs_p.relative_to(tmp_root)
                        target_path = self.workspace_root / rel_p
                        content = abs_p.read_text(encoding="utf-8")
                        if target_path.exists():
                            cs.add_modify(target_path, content)
                        else:
                            cs.add_create(target_path, content)

                result = finalize_authorization_object(cs, self.workspace_root)
                if result.get("status") == "error":
                    return result
                result["mount_mode"] = gen_res.get("mount_mode")
                result["super_type"] = gen_res.get("super_type")
                result["interfaces"] = gen_res.get("interfaces", [])
                result["files_count"] = gen_res.get("files_count", len(gen_res.get("files_generated", [])))
                result["framework_name"] = gen_res.get("framework_name")
                result["module_name"] = gen_res.get("module_name")
                result["catalog_name"] = gen_res.get("catalog_name")
                # Package certification flags travel with the generator result.
                # Absence means the older A/B routes, which do not emit them.
                for flag in (
                    "generated_by_cade",
                    "mount_mode_registered",
                    "framework_e5",
                    "proves_runtime",
                ):
                    if flag in gen_res:
                        result[flag] = gen_res[flag]
            elif handler_key == "feature":
                result = create_feature(ctx, name=name, module=module, framework=framework)
            elif handler_key == "extension":
                result = create_extension(
                    ctx,
                    name=name,
                    target_object=generation.get("target_object") or "",
                    module=module,
                    framework=framework,
                    implements=generation.get("interfaces") or None,
                    behavior_aspects=generation.get("behavior_aspects") or None,
                    target_late_type_state=generation.get("late_type_state"),
                    target_late_type_candidates=generation.get("late_type_candidates"),
                )
            elif handler_key == "framework":
                result = create_framework(ctx, name=name)
            elif handler_key == "module":
                result = create_module(ctx, framework_name=framework, module_name=name)
            elif handler_key == "workbench":
                result = create_workbench(ctx, name=name, framework=framework)
            elif handler_key == "workshop":
                result = create_workshop(ctx, name=name, framework=framework, module=module)
            elif handler_key == "interface":
                result = create_interface(ctx, name=name, module=module, framework=framework)
            elif handler_key == "dialog":
                result = create_dialog(ctx, name=name, module=module, framework=framework)
            elif handler_key == "component":
                result = create_component(ctx, name=name, module=module, framework=framework)
            else:
                return {"status": "error", "message": f"Unsupported or unavailable intent: {intent_type}"}

            # If action returned error or blocked, preserve status directly (do not mask as pending)
            if isinstance(result, dict) and result.get("status") in ("error", "blocked"):
                return result
            if not isinstance(result, dict):
                return {"status": "ok", "message": str(result)}

            # P3a: Enrich ChangeSet with cross-domain extras (pure in-memory, before apply/preview)
            if (
                intent_type not in self._MFF_INTENT_TYPES
                and result.get("status") == "pending"
                and result.get("changeset")
                and extras
                and any(extras.values())
            ):
                from changeset import ChangeSet
                from actions import finalize_authorization_object
                cs = ChangeSet.from_dict(result["changeset"])
                applied = self._apply_extras(plan, extras, cs=cs)
                if applied and any(applied.values()):
                    # Re-finalize authorization object so preconditions cover all enriched files
                    finalized = finalize_authorization_object(cs, self.workspace_root)
                    if finalized.get("status") == "error":
                        return finalized
                    result["changeset"] = finalized["changeset"]
                    result["extras_applied"] = applied

            # DEVELOP mode auto-applies by default (same safety model as REPAIR:
            # backup-then-apply, see backup.BackupManager). Actions return
            # status="pending" with a serialized ChangeSet — that is a preview
            # format, not a final state. Applying here is what actually turns
            # generated code into files on disk; without this step every
            # develop request via CLI/MCP would silently stop at "pending"
            # and downstream phases (extras, verification, IdentityCard) would
            # no-op because the files never existed.
            # When preview=True, skip the apply step entirely and surface the
            # serialized ChangeSet for the caller to review (the whole point
            # of preview mode: allow inspect-then-decide, which is what makes
            # rollback usable in practice).
            if result.get("status") == "pending" and result.get("changeset") and not preview:
                apply_result = self._apply_changeset_dict(result["changeset"])
                result["apply_result"] = apply_result
                if apply_result.get("status") == "applied":
                    result["status"] = "ok"
                    result["message"] = result.get("message", "") + " (applied)"
                    # Surface rollback_id so the user/agent can undo this batch.
                    # Without this, the backup exists but nobody knows its ID.
                    rb = apply_result.get("rollback_id")
                    if rb:
                        result["rollback_id"] = rb
                        result["message"] += f" [rollback_id: {rb}]"
                else:
                    result["status"] = "error"
                    result["message"] = (
                        "Generated but failed to apply: "
                        + "; ".join(apply_result.get("errors", []) or [apply_result.get("status", "unknown")])
                    )

            return result
        except ImportError as e:
            return {"status": "error", "message": f"Required module not available: {e}"}

    def _apply_changeset_dict(self, changeset_dict: dict) -> dict:
        """Reconstruct a serialized ChangeSet and apply it to the workspace.

        This is the step that turns a 'pending' preview (as returned by
        actions.py/intents/*) into real files on disk, with the same
        backup-before-apply / rollback-on-failure safety as REPAIR mode
        (see backup.BackupManager, changeset.ChangeSet.apply).
        """
        try:
            from changeset import ChangeSet
            cs = ChangeSet.from_dict(changeset_dict)
            res = cs.apply(workspace_root=self.workspace_root)
            if getattr(self, "_action_context", None) is not None:
                self._action_context.refresh(force=True)
            return res
        except Exception as e:
            return {"status": "error", "errors": [str(e)]}

    def _execute_plan_dict(self, plan: dict) -> dict:
        """Execute an authorized ExecutionPlan without re-entering Kernel.execute.

        Revalidates:
          1. Schema, type, version, and action whitelist
          2. Workspace root boundary
          3. plan_digest match (tampering detection)
          4. Parameter validation (OWASP command/argument injection defense)
          5. Dynamic environment check (e.g. CATIA DLL lock)
          6. File preconditions (e.g. macro script drift)
        Dispatches to internal handlers directly, completely ignoring command_preview.
        """
        from pathlib import Path

        if not isinstance(plan, dict):
            return {"status": "error", "message": "ExecutionPlan must be a dictionary"}

        if plan.get("type") != "execution_plan" or plan.get("version") != 1:
            return {"status": "error", "message": "Invalid or unsupported ExecutionPlan type/version"}

        action = plan.get("action")
        allowed_actions = (
            "build",
            "start_catia",
            "stop_catia",
            "macro",
            "batch",
            "caa_batch",
            "runtime_view",
            "setup_prerequisites",
            "generate_icon",
            "dev",
        )
        if action not in allowed_actions:
            return {"status": "error", "message": f"Action '{action}' is not in allowed actions: {allowed_actions}"}

        # 2. Workspace boundary check
        plan_ws_raw = plan.get("workspace_root", "")
        if not plan_ws_raw:
            return {"status": "error", "message": "workspace_root missing in ExecutionPlan"}
        plan_ws = Path(plan_ws_raw).resolve()
        curr_ws = Path(self.workspace_root).resolve()
        if plan_ws != curr_ws:
            return {
                "status": "error",
                "message": f"Workspace mismatch: plan workspace '{plan_ws}' != current workspace '{curr_ws}'"
            }

        # 3. plan_digest verification
        expected_digest = compute_plan_digest(plan)
        given_digest = plan.get("plan_digest", "")
        if given_digest != expected_digest:
            return {
                "status": "error",
                "message": f"plan_digest mismatch (expected {expected_digest}, got {given_digest}): authorization intent altered"
            }

        # 4. Parameter validation & OWASP defenses
        params = plan.get("parameters") or {}
        if not isinstance(params, dict):
            return {"status": "error", "message": "parameters must be a dictionary"}

        allowed_params = {
            "build": {"options", "target_module", "skip_gate"},
            "start_catia": {"env_name", "wait_for_exit"},
            "stop_catia": {"force"},
            "macro": {"macro_path"},
            "batch": {"batch_script"},
            "caa_batch": {"param_file", "dry_run", "timeout"},
            "runtime_view": set(),
            "setup_prerequisites": set(),
            "generate_icon": {"tool_name", "framework", "input_image", "stem", "metaphor", "badge"},
            "dev": set(),
        }
        unknown_keys = set(params.keys()) - allowed_params.get(action, set())
        if unknown_keys:
            return {
                "status": "error",
                "message": f"Action '{action}' expects no extra parameters, got unexpected: {sorted(unknown_keys)}",
            }

        if action == "build":
            skip_gate = params.get("skip_gate", False)
            if not isinstance(skip_gate, bool):
                return {"status": "error", "message": "skip_gate must be a boolean"}
            if skip_gate is True:
                return {"status": "error", "message": "skip_gate=True is forbidden in authorized execution"}

            target_module = params.get("target_module")
            if target_module is not None and not isinstance(target_module, str):
                return {"status": "error", "message": "target_module must be a string or null"}

            options = params.get("options", "-u -a")
            if not isinstance(options, str):
                return {"status": "error", "message": "options must be a string"}
            if options not in ALLOWED_BUILD_OPTIONS:
                return {
                    "status": "error",
                    "message": f"options '{options}' is not in allowed build options: {sorted(ALLOWED_BUILD_OPTIONS)}"
                }

            # 5. Dynamic lock check (CATIA running)
            try:
                from run import check_catia_running
                catia_status = check_catia_running()
                if catia_status.get("status") == "running" or catia_status.get("running"):
                    return {
                        "status": "error",
                        "message": "CATIA is running (DLL lock prevention). Stop CATIA before building."
                    }
            except Exception as e:
                return {
                    "status": "error",
                    "message": f"Unable to verify CATIA runtime state: {e}"
                }

            from build import build_workspace
            res = build_workspace(
                self.workspace_root,
                options=options,
                target_module=target_module,
                orchestrated_by_kernel=True,
                entrypoint="kernel"
            )
            is_ok = res.get("status") in ("ok", "success")
            return {
                "status": "ok" if is_ok else "error",
                "data": res if isinstance(res, dict) else {},
                "message": res.get("message", "Build complete") if isinstance(res, dict) else str(res),
            }

        elif action == "start_catia":
            env_name = params.get("env_name")
            if env_name is not None and not isinstance(env_name, str):
                return {"status": "error", "message": "env_name must be a string or null"}
            wait_for_exit = params.get("wait_for_exit", False)
            if not isinstance(wait_for_exit, bool):
                return {"status": "error", "message": "wait_for_exit must be a boolean"}

            try:
                from run import check_catia_running
                catia_status = check_catia_running()
                if catia_status.get("status") == "running" or catia_status.get("running"):
                    return {"status": "error", "message": "CATIA is already running."}
            except Exception as e:
                return {
                    "status": "error",
                    "message": f"Unable to verify CATIA runtime state: {e}"
                }

            from run import start_catia_runtime
            res = start_catia_runtime(
                workspace_path=str(self.workspace_root),
                env_name=env_name,
                wait_for_exit=wait_for_exit,
                orchestrated_by_kernel=True,
                entrypoint="kernel"
            )
            exec_status = res.get("execution", {}).get("status") if isinstance(res, dict) and isinstance(res.get("execution"), dict) else None
            if exec_status is not None:
                # P5.3 execution.status domain: completed | error | timeout.
                # Only "completed" maps to Kernel ok; timeout/error must not be
                # reported as a successful launch.
                is_ok = (exec_status == "completed")
            else:
                is_ok = res.get("status") not in ("error", "timeout") if isinstance(res, dict) else True
            ret = {
                "status": "ok" if is_ok else "error",
                "data": res if isinstance(res, dict) else {},
                "message": res.get("message", "CATIA started") if isinstance(res, dict) else "CATIA started",
            }
            if isinstance(res, dict) and "execution" in res:
                ret["execution"] = res["execution"]
            if isinstance(res, dict) and "verification" in res:
                ret["verification"] = res["verification"]
            return ret

        elif action == "stop_catia":
            force = params.get("force", False)
            if not isinstance(force, bool):
                return {"status": "error", "message": "force must be a boolean"}
            from run import stop_catia
            res = stop_catia(force=force, orchestrated_by_kernel=True, entrypoint="kernel")
            exec_status = res.get("execution", {}).get("status") if isinstance(res, dict) and isinstance(res.get("execution"), dict) else None
            if exec_status is not None:
                # See start_catia above: only "completed" is a successful call.
                is_ok = (exec_status == "completed")
            else:
                is_ok = res.get("status") not in ("error", "timeout") if isinstance(res, dict) else True
            ret = {
                "status": "ok" if is_ok else "error",
                "data": res if isinstance(res, dict) else {},
                "message": res.get("message", "CATIA stopped") if isinstance(res, dict) else "CATIA stopped",
            }
            if isinstance(res, dict) and "execution" in res:
                ret["execution"] = res["execution"]
            if isinstance(res, dict) and "verification" in res:
                ret["verification"] = res["verification"]
            return ret

        elif action == "macro":
            macro_path = params.get("macro_path")
            if not macro_path or not isinstance(macro_path, str):
                return {"status": "error", "message": "macro_path parameter is required for macro action"}
            if not macro_path.endswith(".CATScript"):
                return {"status": "error", "message": "macro_path must end with .CATScript"}
            target_macro_file = self._resolve_confined_path(macro_path, base_dir=curr_ws)
            if target_macro_file is None:
                return {"status": "error", "message": "macro_path traversal is forbidden or escapes workspace"}
            if not target_macro_file.is_file():
                return {"status": "error", "message": f"Macro file does not exist: {macro_path}"}

            # Drift detection against file_preconditions
            file_preconds = plan.get("file_preconditions", {})
            if macro_path in file_preconds:
                recorded_sha = file_preconds[macro_path].get("sha256")
                import hashlib
                h = hashlib.sha256()
                with open(target_macro_file, "rb") as f:
                    while chunk := f.read(65536):
                        h.update(chunk)
                curr_sha = h.hexdigest()
                if recorded_sha and curr_sha != recorded_sha:
                    return {
                        "status": "error",
                        "message": f"File precondition failed: macro file '{macro_path}' has drifted since preview"
                    }

            from run import run_catia_macro
            res = run_catia_macro(
                str(target_macro_file), workspace_path=str(self.workspace_root)
            )
            return {
                "status": "ok" if res.get("status") not in ("error", "timeout", "failed") else "error",
                "message": res.get("message", "Macro executed"),
                "data": res,
            }

        elif action == "batch":
            batch_script = params.get("batch_script")
            if batch_script is not None and not isinstance(batch_script, str):
                return {"status": "error", "message": "batch_script must be a string or null"}
            target_script = None
            if batch_script:
                target_script = self._resolve_confined_path(batch_script, base_dir=curr_ws)
                if target_script is None:
                    return {"status": "error", "message": "batch_script traversal is forbidden or escapes workspace"}
                if not target_script.is_file():
                    return {"status": "error", "message": f"Batch script does not exist: {batch_script}"}

            from run import run_catia_batch
            res = run_catia_batch(
                batch_script=str(target_script) if target_script is not None else None,
                workspace_path=str(self.workspace_root),
            )
            is_ok = res.get("status") not in ("error", "timeout", "failed") if isinstance(res, dict) else False
            return {
                "status": "ok" if is_ok else "error",
                "message": res.get("message", "Batch executed") if isinstance(res, dict) else "Batch executed",
                "data": res if isinstance(res, dict) else {},
            }

        elif action == "caa_batch":
            # Descriptor-driven CATBatch run. Paths are confined to the
            # workspace by the same rules as macro/batch, so an authorized
            # plan cannot point CATBatch at an arbitrary file.
            param_file = params.get("param_file")
            if not isinstance(param_file, str) or not param_file:
                return {"status": "error", "message": "param_file is required"}
            target_param = self._resolve_confined_path(param_file, base_dir=curr_ws)
            if target_param is None:
                return {"status": "error", "message": "param_file traversal is forbidden or escapes workspace"}
            if not target_param.is_file():
                return {"status": "error", "message": f"Parameter file does not exist: {param_file}"}

            dry_run = params.get("dry_run", False)
            if not isinstance(dry_run, bool):
                return {"status": "error", "message": "dry_run must be a boolean"}
            timeout = params.get("timeout", 900)
            if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
                return {"status": "error", "message": "timeout must be a positive integer"}

            from run import run_caa_batch
            res = run_caa_batch(
                param_file=str(target_param),
                workspace_path=str(self.workspace_root),
                timeout=timeout,
                dry_run=dry_run,
            )
            is_ok = res.get("status") in ("success", "dry_run")
            return {
                "status": "ok" if is_ok else "error",
                "message": res.get("message", "CAA batch completed"),
                "data": res,
            }

        elif action == "runtime_view":
            # Kernel's runtime_view action is a BUILD action (create/mkCreateRuntimeView),
            # not the P5.3 check_runtime_view() verification probe. create_runtime_view()
            # emits no execution/verification envelope, so no envelope is hoisted here.
            from build import create_runtime_view
            res = create_runtime_view(self.workspace_root)
            is_ok = res.get("status") in ("ok", "success") if isinstance(res, dict) else bool(res)
            return {
                "status": "ok" if is_ok else "error",
                "data": res if isinstance(res, dict) else {},
                "message": res.get("message", "Runtime view created.") if isinstance(res, dict) else "Runtime view created.",
            }

        elif action == "setup_prerequisites":
            from build import setup_prerequisite_path
            res = setup_prerequisite_path(self.workspace_root)
            is_ok = res.get("status") in ("ok", "success") if isinstance(res, dict) else bool(res)
            return {
                "status": "ok" if is_ok else "error",
                "data": res if isinstance(res, dict) else {},
                "message": res.get("message", "Workspace prerequisites configured.") if isinstance(res, dict) else "Workspace prerequisites configured.",
            }

        elif action == "generate_icon":
            return self._execute_icon_request(params, curr_ws=curr_ws)

        elif action == "dev":
            if params:
                return {
                    "status": "error",
                    "message": f"dev action expects no extra parameters, got: {list(params.keys())}"
                }

            # Dynamic lock check before build
            try:
                from run import check_catia_running
                catia_status = check_catia_running()
                if catia_status.get("status") == "running" or catia_status.get("running"):
                    return {
                        "status": "error",
                        "message": "CATIA is running (DLL lock prevention). Stop CATIA before building."
                    }
            except Exception as e:
                return {
                    "status": "error",
                    "message": f"Unable to verify CATIA runtime state: {e}"
                }

            from build import incremental_build
            from run import start_catia_runtime

            r_build = incremental_build(
                self.workspace_root,
                entrypoint="kernel",
                orchestrated_by_kernel=True
            )
            is_build_ok = r_build.get("status") in ("ok", "success")
            if not is_build_ok:
                return {
                    "status": "error",
                    "data": {"build": r_build},
                    "message": f"Dev build failed: {r_build.get('message', 'Build failed')}"
                }

            r_run = start_catia_runtime(
                workspace_path=str(self.workspace_root),
                entrypoint="kernel",
                orchestrated_by_kernel=True
            )
            run_exec_status = r_run.get("execution", {}).get("status") if isinstance(r_run, dict) and isinstance(r_run.get("execution"), dict) else None
            if run_exec_status is not None:
                run_ok = (run_exec_status == "completed")
            else:
                run_ok = r_run.get("status") not in ("error", "timeout", "failed") if isinstance(r_run, dict) else True
            ret = {
                "status": "ok" if run_ok else "error",
                "data": {"build": r_build, "run": r_run},
                "message": (
                    f"Dev complete. Build: {r_build.get('message', '')}; Run: {r_run.get('message', '') if isinstance(r_run, dict) else 'CATIA started'}"
                    if run_ok
                    else f"Dev build succeeded, but CATIA launch failed: {r_run.get('message', 'CATIA launch failed') if isinstance(r_run, dict) else 'CATIA launch failed'}"
                ),
            }
            if isinstance(r_run, dict) and "execution" in r_run:
                ret["execution"] = r_run["execution"]
            if isinstance(r_run, dict) and "verification" in r_run:
                ret["verification"] = r_run["verification"]
            return ret

        return {"status": "error", "message": f"Unhandled action: {action}"}

    def _resolve_confined_path(self, rel_path: str, base_dir: Optional[Path] = None) -> Optional[Path]:
        """Resolve rel_path strictly inside base_dir (default workspace_root)."""
        if not isinstance(rel_path, str) or not rel_path:
            return None
        if rel_path.startswith(("/", "\\")):
            return None
        p = Path(rel_path)
        if p.is_absolute() or ".." in p.parts:
            return None
        base_resolved = (base_dir if base_dir is not None else self.workspace_root).resolve()
        target = (base_resolved / rel_path).resolve()
        try:
            target.relative_to(base_resolved)
        except ValueError:
            return None
        return target

    # ─── Intent Detection ──────────────────────────────────────

    def _detect_intent_type(self, request: str, typed_req: Optional[Any] = None) -> Optional[str]:
        """Detect IntentType from natural language request and optional TypedRequirement.

        Delegates intent classification to RequirementsClarifier as the single authority,
        serving as a thin adapter/resolver for Kernel execution.
        """
        # Modifiers that specify dialog variant on a command
        is_cmd_with_dialog = ("with dialog" in request or "with a dialog" in request or "带对话框" in request) and (
            "command" in request or "命令" in request
        )
        if is_cmd_with_dialog:
            return "CreateCommandWithDialog"

        # If typed_req was not provided, delegate to authoritative RequirementsClarifier
        if typed_req is None:
            try:
                from requirements import RequirementsClarifier
                clarification = RequirementsClarifier().analyze(request)
                typed_req = getattr(clarification, "typed_requirement", None)
            except Exception:
                typed_req = None

        if typed_req:
            user_explicit = getattr(typed_req, 'user_explicit_type', None)
            if user_explicit:
                if user_explicit == "CreateCommand" and is_cmd_with_dialog:
                    return "CreateCommandWithDialog"
                return user_explicit
            rec = getattr(typed_req, 'recommended_intent_type', None)
            ambiguity = getattr(typed_req, 'ambiguity_state', "CLEAR")
            if rec and ambiguity != "AMBIGUOUS":
                if rec == "CreateCommand" and is_cmd_with_dialog:
                    return "CreateCommandWithDialog"
                return rec
            if ambiguity in ("AMBIGUOUS", "UNKNOWN"):
                return None

        return None

    def _extract_entities(self, request: str) -> tuple:
        """Extract (name, module, framework) from natural language request (EN + CN)"""
        import re

        # ASCII-only identifier: [A-Za-z][A-Za-z0-9_]* (NOT \w — includes CJK in Python 3)
        ID = r'[A-Za-z][A-Za-z0-9_]*'
        QID = ID + r'(?:\.' + ID + r')?'  # qualified: Module.m or Framework.edu

        name = None
        module = None
        framework = None

        # Extract intent-relevant portion (before module/framework specification)
        intent_part = request
        # Try spaced separators first
        for sep in (' 在', ' 到', ' in ', ' into ', ' 放在', ' 放到', ' 于'):
            idx = request.find(sep)
            if idx > 0:
                intent_part = request[:idx]
                break
        # CN without spaces: remove "在<Module>模块" / "到<Module>" tail
        if intent_part == request:
            # Pattern: <location_word><ModuleName>模块
            m = re.search(r'(?:在|到|放在|放到)\s*(' + QID + r')\s*(?:模块|中|里)?', request)
            if m:
                intent_part = request[:m.start()]

        # ── Name patterns (scoped to intent_part) ──
        _STOP_WORDS = {
            "with", "for", "and", "or", "the", "a", "an", "from", "to", "using",
            "in", "into", "on", "of", "mount_mode", "boolean_type", "tool_type",
            "include_probe", "parameters",
        }
        EN_CONSTRUCTS = (
            r'(?:mechanical\s+form\s+feature|form\s+feature|tool\s+object|custom\s+tool|'
            r'mechanical\s+set|mechanical\s+element)'
        )
        CN_TYPES = (
            r'(?:原生实体特征|实体特征|工具对象|独立工具|自定义工具|'
            r'开始菜单应用|开始菜单|Workshop|workshop|命令|对话框|特征|工作台|模块|框架)'
        )
        # EN multi-word constructs first (e.g. "create form feature CAATestPad")
        m = re.search(
            r'(?:create|make|generate|develop|add)\s+(?:a\s+|an\s+)?' + EN_CONSTRUCTS + r'\s+(' + ID + ')',
            intent_part,
            re.IGNORECASE,
        )
        if m and m.group(1).lower() not in _STOP_WORDS:
            name = m.group(1)
        # EN: "create command <Name>" / "make a <Name>" / "develop dialog <Name>"
        if not name:
            m = re.search(
                r'(?:create|make|generate|develop)\s+(?:a\s+|an\s+)?' + ID + r'\s+(' + ID + ')',
                intent_part,
                re.IGNORECASE,
            )
            if m and m.group(1).lower() not in _STOP_WORDS:
                name = m.group(1)
        # CN: "<CamelCase>命令" / "叫<CamelCase>的命令"
        if not name:
            m = re.search(r'(?:叫|名为)?\s*(' + ID + r')\s*(?:的)?\s*' + CN_TYPES, intent_part)
            if m:
                # Exclude names that look like module specs
                if not m.group(1).lower().endswith('module') and m.group(1).lower() not in _STOP_WORDS:
                    name = m.group(1)
        # CN: "命令<CamelCase>" (type before name)
        if not name:
            m = re.search(CN_TYPES + r'\s*(' + ID + ')', intent_part)
            if m and m.group(1).lower() not in _STOP_WORDS:
                name = m.group(1)
        # CN: "创建<Name>命令" (verb + name + optional type)
        if not name:
            m = re.search(r'(?:创建|开发|新建|生成|添加|增加)\s*(?:一个|新的)?\s*' + CN_TYPES + r'?\s*(' + ID + ')', intent_part)
            if m and m.group(1).lower() not in _STOP_WORDS:
                name = m.group(1)

        # ── Module patterns ──
        # EN: "in <Module>" / "module <Module>"
        for m in re.finditer(r'(?:in|into|module)\s+(' + QID + ')', request, re.IGNORECASE):
            cand = m.group(1)
            if cand.lower() in ("partbody", "part_root"):
                continue
            if cand.lower() == "part" and not m.group(0).lower().startswith("module "):
                continue
            module = cand
            break
        # CN: "在<Module>模块" / "<Module>模块中" / "放在<Module>模块"
        if not module:
            m = re.search(r'(?:在|放到|放在|到)\s*(' + QID + r')\s*模块', request)
            if m:
                module = m.group(1)
        if not module:
            m = re.search(r'(' + QID + r')\s*模块', request)
            if m:
                module = m.group(1)
        # CN: "到<Module>" (without 模块, e.g., "添加对话框X到Module")
        if not module:
            m = re.search(r'(?:在|放到|放在|到)\s*(' + QID + r')(?:\s|$)', request)
            if m and m.group(1) not in ('一个', '新的'):
                module = m.group(1)

        # ── Framework patterns ──
        # EN: "framework <Framework>" / "fw <Framework>"
        m = re.search(r'(?:framework|fw)\s+(' + QID + ')', request, re.IGNORECASE)
        if m:
            framework = m.group(1)
        # CN: "框架<Framework>" / "<Framework>框架"
        if not framework:
            m = re.search(r'框架\s*(?:叫|是|为)?\s*(' + QID + ')', request)
            if m:
                framework = m.group(1)
        if not framework:
            m = re.search(r'(' + QID + r')\s*框架', request)
            if m:
                framework = m.group(1)

        return name, module, framework

    def _apply_extras(self, plan: dict, extras: dict, cs: Any) -> dict:
        """
        Apply cross-domain extras to a ChangeSet in memory: update dependencies and code refs.

        Strictly pure in-memory: mutates cs.created or cs.modified. Never writes to disk.
        Requires a valid ChangeSet instance.
        """
        from changeset import ChangeSet
        if not isinstance(cs, ChangeSet):
            raise TypeError(
                f"_apply_extras requires a ChangeSet instance, got {type(cs).__name__}"
            )

        applied = {"components": [], "deps_added": [], "refs_added": []}
        intent_data = plan.get("intent", {})
        name = intent_data.get("name", "")
        module = intent_data.get("module", "MyModule.m")
        framework = intent_data.get("framework", "MyFramework")

        if not name or not module:
            return applied

        # --- Helper for finding or preparing file content in cs ---
        def _get_target_entry(filename: str, subfolder: str = ""):
            # 1. Look in cs.created
            for k, val in cs.created.items():
                p = Path(k)
                if p.name == filename and (not subfolder or subfolder in p.parts):
                    if module in p.parts or not module:
                        return "created", k, val
            # 2. Look in cs.modified
            for k, val in cs.modified.items():
                p = Path(k)
                if p.name == filename and (not subfolder or subfolder in p.parts):
                    if module in p.parts or not module:
                        return "modified", k, val
            # 3. Not in cs, check workspace disk
            candidates = [
                self.workspace_root / framework / module / subfolder / filename if subfolder else self.workspace_root / framework / module / filename,
                self.workspace_root / f"{framework}.edu" / module / subfolder / filename if subfolder else self.workspace_root / f"{framework}.edu" / module / filename,
                self.workspace_root / module / subfolder / filename if subfolder else self.workspace_root / module / filename,
            ]
            for cand in candidates:
                if cand.is_file():
                    content = read_text_strict(cand)
                    return "disk", cand, content
            # Fallback search by module name on disk (excluding backups)
            pattern = f"**/{module}/{subfolder}/{filename}" if subfolder else f"**/{module}/{filename}"
            for found in self.workspace_root.glob(pattern):
                if found.is_file() and ".caa_backups" not in found.parts:
                    content = read_text_strict(found)
                    return "disk", found, content
            return None, None, None

        # 1. Apply imakefile dependencies
        if extras.get("imakefile_deps"):
            target_type, target_ref, content = _get_target_entry("Imakefile.mk")
            if content is not None:
                new_content = content
                for dep in extras["imakefile_deps"]:
                    if dep not in new_content:
                        if "LINK_WITH" in new_content:
                            new_content = new_content.replace(
                                "LINK_WITH =", f"LINK_WITH = {dep}"
                            ) if "LINK_WITH =" in new_content and "LINK_WITH = " not in new_content.split("LINK_WITH =")[-1].split("\n")[0].strip() else new_content
                            if dep not in new_content:
                                lines = new_content.split("\n")
                                for i, line in enumerate(lines):
                                    if line.strip().startswith("LINK_WITH"):
                                        lines[i] = line.rstrip() + " " + dep
                                        break
                                new_content = "\n".join(lines)
                            applied["deps_added"].append(dep)
                if new_content != content:
                    if target_type == "created":
                        cs.created[target_ref] = new_content
                    elif target_type == "modified":
                        cs.modified[target_ref] = new_content
                    elif target_type == "disk":
                        cs.add_modify(target_ref, new_content)

        # 2. Inject playbook/capability references as comments in the main .cpp
        refs = []
        if extras.get("playbooks"):
            refs.append(f"// CADE Playbooks: {', '.join(extras['playbooks'])}")
        if extras.get("capabilities"):
            refs.append(f"// CADE Capabilities: {', '.join(extras['capabilities'])}")
        if extras.get("knowledge_refs"):
            refs.append(f"// CADE Knowledge: {', '.join(extras['knowledge_refs'])}")
        if extras.get("pattern_refs"):
            refs.append(f"// CADE Patterns: {', '.join(extras['pattern_refs'])}")
        if extras.get("extra_components"):
            refs.append(f"// CADE Extra Components: {', '.join(extras['extra_components'])}")

        if refs and name:
            target_type, target_ref, content = _get_target_entry(f"{name}.cpp", subfolder="src")
            if content is not None and "CADE Playbooks" not in content:
                lines = content.split("\n")
                last_include = -1
                for i, line in enumerate(lines):
                    if line.strip().startswith("#include"):
                        last_include = i
                for r in refs:
                    if r not in content:
                        if last_include >= 0:
                            lines.insert(last_include + 1, r)
                            last_include += 1
                        else:
                            lines.insert(0, r)
                        applied["refs_added"].append(r)
                new_content = "\n".join(lines)
                if new_content != content:
                    if target_type == "created":
                        cs.created[target_ref] = new_content
                    elif target_type == "modified":
                        cs.modified[target_ref] = new_content
                    elif target_type == "disk":
                        cs.add_modify(target_ref, new_content)

        return applied

    def _verify_generated_code(self, plan: dict) -> dict:
        """Run static code verification on generated files if module exists."""
        try:
            from verifier import CodeVerifier
            intent_data = plan.get("intent", {})
            module_name = intent_data.get("module", "")
            if not module_name:
                return {}
            module_path = self.workspace_root / module_name
            if not module_path.exists():
                return {}
            verifier = CodeVerifier()
            result = verifier.verify_module(module_path)
            return result.to_dict()
        except ImportError:
            return {}
        except Exception:
            return {}

    def _ensure_identity_card(self, plan: dict) -> dict:
        """Ensure IdentityCard is created so mkmk build won't fail.
        Auto-runs mkCreateIC if Build Time env is available."""
        intent_data = plan.get("intent", {})
        framework = intent_data.get("framework", "")
        if not framework:
            return {}
        fw_name = framework if framework.endswith(".edu") else framework + ".edu"
        fw_dir = self.workspace_root / fw_name
        if not fw_dir.exists():
            return {}
        ic = fw_dir / "IdentityCard" / "IdentityCard.xml"
        if not ic.exists():
            ic = fw_dir / "IdentityCard" / "IdentityCard.h"
        if not ic.exists():
            return {}
        # Check if mkCreateIC already run
        ic_dir = fw_dir / "IdentityCard"
        has_binary = ic_dir.exists() and any(
            f.suffix in (".obj", "") and "IdentityCard" in f.name
            for f in ic_dir.iterdir()
        )
        if has_binary:
            return {"status": "ok", "message": "IdentityCard already up to date."}
        try:
            from build import create_identity_card
            base = framework.replace(".edu", "")
            result = create_identity_card(self.workspace_root, base)
            ok = result.get("status") == "success"
            return {
                "status": "created" if ok else "pending",
                "message": "IdentityCard auto-created." if ok else
                    f"Run manually: mkCreateIC {base}",
            }
        except ImportError:
            return {"status": "pending", "message": f"Run: mkCreateIC {framework.replace('.edu', '')}"}
        except Exception as e:
            return {"status": "pending", "message": f"IdentityCard: {e}"}

    # ─── Knowledge Lookup ──────────────────────────────────────

    # Keywords that suggest knowledge/API query (not workspace operation)
    _KNOWLEDGE_KW = (
        "fillet", "hole", "chamfer", "pad", "pocket",
        "product", "assembly", "constraint", "bom",
        "dialog", "ui", "layout", "toolbar", "menu", "workbench",
        "context menu", "右键", "undo", "redo", "update mechanism",
        "selection", "viewer", "gsd", "surface", "drawing", "fta",
        "annotation", "tolerance", "命名", "规范", "生命周期",
        "api", "interface", "class", "method", "function",
        "pattern", "example", "tutorial", "documentation", "reference",
        "implement", "explain", "describe",
        "s_ok", "failure", "crash", "bug", "失败", "报错", "未改变", "不生效", "不显示",
    )
    _KNOWLEDGE_QUESTION_WORDS = (
        "how do", "how to", "how does", "what is", "what are", "what does",
        "where is", "which ", "when ", "why ", "why does", "why is",
        "为什么", "为何", "怎么", "如何", "何为", "怎样",
    )

    # Markers that make a request worth a semantic routing check even when no
    # hardcoded keyword matched. Kept deliberately broad — these only decide
    # whether to ASK Jev, never the answer itself. Without this, phrasings like
    # "爆炸图场景如何在 CAA 中生成" fell through to workspace analysis and came
    # back as a successful, empty result.
    _QUESTION_MARKERS = (
        "如何", "怎么", "怎样", "为什么", "为何", "什么", "哪个", "哪些",
        "是否", "能否", "可以吗", "?", "？",
        "how ", "what ", "why ", "where ", "which ", "can i", "is there",
    )
    # Obvious workspace operations: never spend a network call on them.
    _WORKSPACE_OP_SIGNALS = (
        "analyze workspace", "analyze the workspace", "list modules",
        "list all modules", "list commands", "build the project", "build workspace",
        "compile", "rename ", "rollback", "run tests", "start catia",
        "stop catia", "dependencies of", "impact of",
        "analyze module", "inspect module", "verify module",
        "show dependencies", "visualize",
    )
    # Deterministic fallback when Jev cannot answer: a question marker that was
    # not already covered by _KNOWLEDGE_KW. Deliberately conservative — it only
    # applies to question-shaped requests, so "analyze workspace" is untouched.
    _FALLBACK_QUESTION_MARKERS = (
        "如何", "怎么", "怎样", "为什么", "为何", "是什么", "有哪些",
        "how ", "what ", "why ", "where ", "which ",
    )

    def _is_knowledge_query(self, request: str) -> bool:
        """Detect if this is a knowledge/API question, not a workspace operation"""
        import re
        if self._has_native_investigation_signal(request):
            return True
        # Check built-in keywords (short ones use word-boundary)
        for kw in self._KNOWLEDGE_KW:
            if len(kw) <= 2:
                if re.search(r'\b' + re.escape(kw) + r'\b', request):
                    return True
            elif kw in request:
                return True
        # Check alias keys via CatalogIndex (Chinese synonyms not in _KNOWLEDGE_KW)
        try:
            if self.catalog and self.catalog.has_alias_match(request):
                return True
        except Exception:
            pass
        # Check question patterns
        if any(request.startswith(q) for q in self._KNOWLEDGE_QUESTION_WORDS):
            return True
        # Last resort: semantic routing. The keyword tables above are a finite
        # list of phrasings, and every phrasing they miss used to end up in the
        # workspace-analysis default — a successful-looking non-answer.
        return self._jev_says_knowledge(request)

    def _jev_says_knowledge(self, request: str) -> bool:
        """Ask Jev whether this is a knowledge question, with a cheap pre-gate.

        Falls back to a deterministic marker check when Jev is unavailable, so
        the zero-hit verdict never depends on an API key or a network path.
        """
        req = (request or "").strip()
        if len(req) < 4:
            return False
        if any(sig in req for sig in self._WORKSPACE_OP_SIGNALS):
            return False
        has_marker = any(m in req for m in self._QUESTION_MARKERS)
        if not has_marker and not self._extract_caa_candidates(req):
            return False
        # Fast deterministic path: avoid remote HTTPS latency when explicit
        # question wording already identifies a knowledge query (jev_judge
        # contract: never add latency to non-degraded deterministic paths).
        if any(m in req for m in self._FALLBACK_QUESTION_MARKERS):
            return True
        try:
            import jev_judge
            verdict = jev_judge.is_knowledge_question(req)
        except Exception:
            verdict = None
        if verdict and verdict.get("probability") is not None:
            return bool(verdict["probability"] >= 0.5)
        return False

    def _lookup_knowledge(self, request: str, include_content: bool = False,
                          defer_to_dic: bool = False) -> dict:
        """
        Search knowledge base via CatalogIndex (unified model).
        Alias expansion and keyword matching handled internally.

        include_content: also inline the full text of the top-ranked knowledge
        files (with a size budget) so the caller gets answers in ONE round
        trip instead of search -> read -> maybe-grep -> read-again.

        defer_to_dic: the caller will try the .dic verdict next when this
        returns no hits. Skip building next_steps in that case — they would be
        discarded, and building them costs a Jev round trip.

        `found` is the load-bearing field: a zero-hit search reports
        found=False plus next_steps, because "searched and there is nothing"
        and "the answer is not here" used to be indistinguishable from
        success, which drove callers to walk the SDK by hand.
        """
        results = []
        domain_hint = ""
        search_error = ""

        # Step 1: Detect domain
        try:
            from requirements import RequirementsClarifier
            clarifier = RequirementsClarifier()
            domain_hint = clarifier._detect_domain(request)
        except Exception:
            pass

        # Step 2: Search via CatalogIndex (handles alias expansion internally)
        entries = []
        try:
            if self.catalog:
                entries = self.catalog.search(request, max_results=10)
                # Auto-scanned framework entries carry no raw catalog line; a
                # blank reference reads as a broken result, so render the same
                # table shape the hand-listed entries use.
                results = [
                    e.raw_line or f"| {e.id} | {e.file} | {e.title} |"
                    for e in entries
                ]
            else:
                search_error = "catalog_unavailable"
        except Exception as e:
            # A raised search is NOT the same verdict as an empty one: say so
            # instead of reporting a clean zero-hit.
            search_error = f"catalog_error: {type(e).__name__}"

        candidates = self._extract_caa_candidates(request)
        found = bool(results)

        # Step 3: Build response
        summary_parts = []
        if domain_hint and domain_hint != "general":
            summary_parts.append(f"Domain: {domain_hint}")
        if found:
            summary_parts.append(f"Found {len(results)} references")
        elif search_error:
            summary_parts.append(f"Knowledge search FAILED ({search_error})")
        else:
            summary_parts.append("No knowledge entry matched")

        guide = ""
        if entries:
            try:
                if self.catalog:
                    guide = self.catalog.reading_guide(entries, request)
            except Exception:
                pass

        out = {
            "summary": "; ".join(summary_parts),
            "found": found,
            "domain": domain_hint,
            "references": results,
            "reading_guide": guide,
            "hint": "Read files in reading_guide order. For official docs, see CAADoc via knowledge/frameworks/.",
        }
        if include_content and entries:
            out["content"] = self._read_knowledge_files(entries)
        if not found:
            # When a .dic verdict is about to run, it will supply better-targeted
            # steps (or a fact) — do not pay for Jev twice.
            di = self.dic_index if defer_to_dic else None
            will_use_dic = bool(candidates) and di is not None and \
                bool(getattr(di, "pair_count", 0))
            if not will_use_dic:
                out["next_steps"] = self._degraded_next_steps(
                    request, candidates, search_error=search_error)
                out["hint"] = (
                    "No curated knowledge file matched. Do NOT conclude the API is "
                    "missing — follow next_steps in order; each one turns a guess "
                    "into a verdict."
                )
        return out

    # CAA identifiers worth asking the dictionary about. Deliberately
    # conservative: a wrong-looking token costs one dict lookup, not a wrong
    # answer, and Jev demotes implausible ones before they reach the caller.
    _CAA_NAME_RE = (
        r"\bCAT[A-Z0-9][A-Za-z0-9_]{2,}"
        r"|\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+){2,}"
    )

    def _extract_caa_candidates(self, request: str) -> list:
        """Extract identifier-shaped tokens that deserve a .dic lookup."""
        import re
        seen, out = set(), []
        for m in re.finditer(self._CAA_NAME_RE, request or ""):
            tok = m.group(0)
            if tok not in seen:
                seen.add(tok)
                out.append(tok)
        return out[:6]

    _PROBE_PROFILES = {
        "shipped_dic":    (0.85, 0.1),   # (expected_info_gain, cost_seconds)
        "public_header":  (0.90, 0.5),
        "caadoc":         (0.70, 5.0),
        "not_public_api": (0.40, 30.0),
    }

    @classmethod
    def _rank_diagnostic_probes(cls, probes: list, dic_known: bool = False) -> list:
        """Rank diagnostic probes by descending expected_info_gain / cost.

        When ``dic_known`` is True (all candidate identifiers were already
        confirmed present in shipped .dic files), ``shipped_dic`` has minimal
        remaining information gain and drops below ``public_header`` so the AI
        checks callable C++ headers instead of repeating the dictionary lookup.
        """
        def _score(name: str) -> float:
            gain, cost = cls._PROBE_PROFILES.get(name, (0.5, 10.0))
            if dic_known and name == "shipped_dic":
                gain = 0.05
            return gain / max(cost, 1e-6)
        return sorted(probes, key=_score, reverse=True)

    def _degraded_next_steps(self, request: str, candidates: list,
                             search_error: str = "") -> list:
        """Concrete, ordered actions after a zero-hit knowledge search.

        Ordering facts stay deterministic (index coverage widens monotonically
        from .dic -> headers -> CAADoc). Jev may reorder them, but it is told
        nothing authoritative and its choice is tagged as ordering-only, so a
        caller can never mistake it for evidence.
        """
        dic_hits = self._lookup_dic(candidates)
        known = [h["name"] for h in dic_hits if h["known"]]
        unknown = [h["name"] for h in dic_hits if not h["known"]]

        # A prose query names no identifier, so index lookups have no target.
        # Say that explicitly instead of emitting a command with a <Name>
        # placeholder the caller cannot fill.
        req_lower = (request or "").lower()
        if not candidates:
            steps = []
            if search_error:
                steps.append(
                    "Retrieval itself failed (%s) — a zero-hit here proves "
                    "nothing. Run: python skills/retrieval.py" % search_error
                )
            steps += [
                "The request names no CAA identifier, so name-based indexes "
                "(.dic / header_map / method_index) cannot be queried yet. "
                "Ask the user for the concrete interface, class, or command "
                "name — or the CATIA command they click.",
                "Meanwhile search by product wording: "
                "python tools/build_caadoc_index.py --search \"<term>\" "
                "(try the feature name, e.g. scene / explode / 爆炸图)",
                "If the wording matches no CAA concept at all, say so plainly: "
                "this may not be exposed as public CAA API, rather than "
                "reporting a successful empty search.",
            ]
            if any(term in req_lower for term in ("part", "product", "drawing", "零件", "装配", "模型", "样件", "样例", "测试文件", "test data", "sample")):
                steps.append(
                    "If looking for test documents (.CATPart, .CATProduct, .CATDrawing): "
                    "python skills/sample_data_index.py [query] [--kind part|product|drawing]"
                )
            return steps

        actions = {
            "shipped_dic": (
                "Verify the identifier against the shipped dictionary: "
                "python skills/dic_index.py "
                + (" ".join(candidates) if candidates else "<Name>")
            ),
            "public_header": (
                "Check whether a callable C++ header exists: "
                "python skills/header_map.py "
                + (" ".join(candidates) if candidates else "<Name>")
            ),
            "caadoc": (
                "Browse design intent: knowledge/frameworks/ for the owning "
                "framework, then <CATIA_INSTALL>/CAADoc/"
            ),
            "not_public_api": (
                "If neither the dictionary nor the headers know it, stop "
                "guessing interface names and switch to native/private "
                "investigation (playbooks/pb_native_command_investigation.md)"
            ),
        }

        # Empirical cost-normalized expected information gain (CORTEX-style).
        # Values reflect local lookup cost (seconds) and decisive power:
        #   dic_index (~0.1s) > header_map (~0.5s) > caadoc (~5s) > native (~30s).
        # When .dic already settled existence (known and not unknown), promote
        # public_header ahead of shipped_dic instead of repeating the lookup.
        order = self._rank_diagnostic_probes(
            ["shipped_dic", "public_header", "caadoc", "not_public_api"],
            dic_known=bool(known and not unknown),
        )
        choice = None
        jev_budget = 1
        try:
            import jev_judge
            calls_before = jev_judge.STATS.get("calls", 0)
            choice = jev_judge.first_action(
                request, candidates, order,
                catalog_healthy=not search_error,
            )
            if jev_judge.STATS.get("calls", 0) > calls_before:
                jev_budget = max(0, jev_budget - 1)
        except Exception:
            choice = None
        if choice and choice.get("choice") in order:
            order.remove(choice["choice"])
            order.insert(0, choice["choice"])

        steps = []
        if search_error:
            steps.append(
                "Retrieval itself failed (%s) — a zero-hit here proves nothing. "
                "Run: python skills/retrieval.py" % search_error
            )
        for key in order:
            steps.append(actions[key])

        # Ground truth already in hand: state it instead of making the caller
        # re-run the lookup.
        if known:
            steps.insert(0, (
                "Already confirmed present in the shipped .dic: "
                + ", ".join(known)
                + " (existence only — a .dic hit does NOT imply a public C++ header)"
            ))
        if unknown:
            weak = []
            ambiguous = list(unknown)
            try:
                import jev_judge
                hints = jev_judge.local_identifier_hints(unknown)
                weak = [n for n in unknown if hints.get(n) is False]
                ambiguous = [n for n in unknown if hints.get(n) is not False]
                if ambiguous and jev_budget > 0:
                    unverified = jev_judge.identifier_plausibility(
                        ambiguous, request)
                    probs = (unverified or {}).get("probabilities") or {}
                    weak.extend(
                        n for n in ambiguous
                        if probs.get(n, 1.0) < 0.35 and n not in weak
                    )
            except Exception:
                pass
            if weak:
                steps.append(
                    "\"" + "\", \"".join(weak) + "\" does not read like a CAA "
                    "type name; treat it as a product/prose word, not a missing API"
                )

        steps.append(
            "Only after those: state plainly that no shipped API answers this, "
            "rather than reporting a successful empty search"
        )
        return steps

    def _lookup_dic(self, candidates: list) -> list:
        """Resolve candidate names against the shipped .dic index.

        Returns [{"name", "known", "as_interface", "as_component"}]. An
        unavailable index yields known=False for every name but is reported
        as such by the caller (never silently equated with absence).
        """
        di = self.dic_index
        out = []
        for name in candidates or []:
            if di is None:
                out.append({"name": name, "known": False, "as_interface": None,
                            "as_component": None, "index_unavailable": True})
                continue
            try:
                out.append(di.resolve_name(name))
            except Exception:
                out.append({"name": name, "known": False, "as_interface": None,
                            "as_component": None, "index_unavailable": True})
        return out

    def _read_knowledge_files(self, entries, max_files: int = 3,
                              max_chars_per_file: int = 12000,
                              max_total_chars: int = 24000) -> list:
        """Inline the top-ranked knowledge files, bounded by a size budget.

        Returns [{file, id, title, content, truncated}] in ranked order.
        Reading is best-effort: a missing/unreadable file is skipped, never
        fatal. Budgets keep the MCP/CLI payload from blowing up on large docs.
        """
        skill_root = Path(__file__).parent.parent
        content = []
        total = 0
        for e in entries[:max_files]:
            if not e.file or e.file.endswith("/"):
                continue
            path = skill_root / e.file
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            truncated = False
            if len(text) > max_chars_per_file:
                text = text[:max_chars_per_file]
                truncated = True
            if total + len(text) > max_total_chars:
                break
            total += len(text)
            content.append({
                "file": e.file,
                "id": e.id,
                "title": e.title,
                "content": text,
                "truncated": truncated,
            })
        return content

    def _consult_knowledge(self, request: str) -> tuple[list, list]:
        """Lightweight knowledge grounding for the develop pipeline.

        Returns (refs, matched_entries) so callers can inspect refs and
        reuse matched_entries without re-querying the Catalog.
        Kept deliberately small (max 3 refs) — this is traceability, not
        a full knowledge dump. Failures are silent (never block develop).
        """
        try:
            if not self.catalog:
                return [], []
            entries = self.catalog.search(request, max_results=3)
            if not entries:
                return [], []
            # Enrich with verified APIs from the registry where possible
            try:
                from api_registry import get_registry
                registry = get_registry(Path(__file__).parent.parent)
            except Exception:
                registry = None
            refs = []
            for e in entries:
                ref = {"id": e.id, "file": e.file, "title": e.title}
                if registry and e.file:
                    # APIs whose source file matches this entry
                    src_name = Path(e.file).name
                    apis = sorted(a for a, s in registry.api_source.items()
                                  if s.endswith(f":{src_name}"))[:8]
                    if apis:
                        ref["apis"] = apis
                refs.append(ref)
            return refs, entries
        except Exception:
            return [], []

    # ─── Icon Generation / Deployment Helpers ─────────────────

    _ICON_STOPWORDS = frozenset({
        "icon", "icons", "logo", "logos", "hd", "high", "def", "definition",
        "png", "jpg", "jpeg", "bmp", "webp", "svg", "ico", "file", "image", "img",
        "a", "an", "the", "for", "to", "of", "in", "on", "with", "from", "into",
        "using", "by", "my", "this", "that", "new", "old", "custom", "tool",
        "cmd", "command", "framework", "fw", "edu", "workspace", "ws",
        "generate", "create", "make", "deploy", "build", "remaster", "replace",
        "update", "swap", "redraw", "refresh", "upgrade", "optimize", "design",
        "draw", "render", "convert", "change", "set", "regenerate", "redo", "polish",
        "please", "help", "me", "can", "you", "one", "crisp", "sharp", "highres",
        "resolution", "resource", "resources", "catrsc", "caa", "catia", "v5",
        "normal", "large", "badge", "metaphor", "stem", "and", "or", "as", "it",
        "is", "be", "give", "put", "add", "fix",
    })
    _ICON_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp", ".svg", ".ico"})

    def _parse_icon_request(self, request: str, allow_noun_only: bool = False) -> Optional[dict]:
        """Parse an icon/logo generation or deployment request. Returns None if not an icon action."""
        import re

        request_lower = request.lower()
        if not any(kw in request_lower for kw in ("icon", "图标", "logo", "徽标")):
            return None

        # Avoid hijacking composite scaffold/create requests whose primary intent is
        # creating a command, dialog, workbench, feature, interface, extension, etc.
        composite_en = re.search(
            r'\b(?:create|new|add|build|make|implement|scaffold|develop|generate)\s+'
            r'(?:a\s+|an\s+|the\s+)?(?:caa\s+)?'
            r'(?:command|dialog|panel|workbench|feature|interface|extension|module|framework|addin|add-in)\b',
            request_lower,
        )
        composite_cn = re.search(
            r'(?:创建|新建|添加|开发|生成|实现|制作)(?:一个|个)?(?:带|含|有|附带)?(?:高清)?'
            r'(?:图标|logo|徽标)?(?:的)?(?:命令|对话框|面板|界面|工作台|插件|特征|接口|扩展|模块|框架)',
            request_lower,
        )
        if composite_en or composite_cn:
            return None

        en_verbs = (
            "generate", "create", "make", "deploy", "build", "remaster", "replace",
            "update", "swap", "redraw", "refresh", "upgrade", "optimize", "design",
            "draw", "render", "convert", "change", "set", "regenerate", "redo", "polish",
        )
        cn_verbs = (
            "生成", "制作", "创建", "部署", "换", "替换", "更新", "重制", "优化",
            "重绘", "做", "画", "改", "设", "重做", "高清化", "美化", "升级",
        )
        has_verb = (
            any(re.search(rf'\b{v}\b', request_lower) for v in en_verbs)
            or any(kw in request_lower for kw in cn_verbs)
        )
        if not has_verb and not allow_noun_only:
            return None

        cleaned = request

        # 1. Extract and strip external image path (quoted first, then unquoted)
        input_image = None
        img_patterns = (
            r'"([^"]+\.(?:png|jpg|jpeg|bmp|webp|svg|ico))"',
            r"'([^']+\.(?:png|jpg|jpeg|bmp|webp|svg|ico))'",
            r'([A-Za-z]:[\\/][^\s"\']+\.(?:png|jpg|jpeg|bmp|webp|svg|ico))',
            r'((?:\.{1,2}[\\/]|/)?[^\s"\']+\.(?:png|jpg|jpeg|bmp|webp|svg|ico))',
        )
        for pat in img_patterns:
            m = re.search(pat, cleaned, flags=re.IGNORECASE)
            if m:
                input_image = m.group(1)
                cleaned = cleaned[:m.start()] + " " + cleaned[m.end():]
                break

        # 2. Extract and strip explicit *.edu framework; only auto-select when exactly 1 exists
        ws = self.workspace_root
        edu_dirs = []
        if ws and ws.exists():
            edu_dirs = sorted(
                (child for child in ws.iterdir() if child.is_dir() and child.name.endswith(".edu")),
                key=lambda p: p.name.lower(),
            )

        explicit_fw_name = None
        fw_match = None
        edu_m = re.search(r'(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_]*\.edu)(?![A-Za-z0-9_])', cleaned, flags=re.IGNORECASE)
        if edu_m:
            explicit_fw_name = edu_m.group(1)
            cleaned = cleaned[:edu_m.start()] + " " + cleaned[edu_m.end():]
            matched_dir = next((d for d in edu_dirs if d.name.lower() == explicit_fw_name.lower()), None)
            if matched_dir is not None:
                fw_match = matched_dir
            elif ws:
                fw_match = ws / explicit_fw_name
        elif len(edu_dirs) == 1:
            fw_match = edu_dirs[0]

        # 3. Extract tool_name with stopword filtering
        def _is_valid_tool(tok: str) -> bool:
            return bool(tok) and tok.lower() not in self._ICON_STOPWORDS

        tool_name = None
        candidate_patterns = (
            r'\b(?:for|to|of)\s+(?:the\s+|command\s+|tool\s+|module\s+|cmd\s+)?([A-Za-z][A-Za-z0-9_]*)(?![A-Za-z0-9_])',
            r'(?:给|为|把|对|替)\s*(?:命令|工具|模块|特征)?\s*([A-Za-z][A-Za-z0-9_]*)\s*(?:命令|工具|模块|特征)?',
            r'(?:生成|制作|创建|部署|换|替换|更新|重制|重绘|优化|做|画|改)\s*(?:一个|个|张|套)?\s*(?:高清|新|新的)?\s*(?:叫|名为)?\s*([A-Za-z][A-Za-z0-9_]*)\s*(?:的)?\s*(?:高清|新)?\s*(?:图标|icon|logo|徽标)',
            r'(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_]*)\s+(?:hd\s+|new\s+|high[-\s]?res\s+)?(?:icon|logo)(?![A-Za-z0-9_])',
        )
        for pat in candidate_patterns:
            for m in re.finditer(pat, cleaned, flags=re.IGNORECASE):
                cand = m.group(1)
                if _is_valid_tool(cand):
                    tool_name = cand
                    break
            if tool_name:
                break

        if not tool_name:
            tokens = [t for t in re.findall(r'(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_]*)(?![A-Za-z0-9_])', cleaned) if _is_valid_tool(t)]
            preferred = [t for t in tokens if any(c.isupper() for c in t) or "_" in t or len(t) >= 3]
            if preferred:
                tool_name = preferred[0]
            elif tokens:
                tool_name = tokens[0]

        if not tool_name:
            tool_name = "CustomTool"

        return {
            "tool_name": tool_name,
            "framework": str(fw_match) if fw_match else None,
            "input_image": input_image,
            "framework_explicit": bool(explicit_fw_name),
            "edu_count": len(edu_dirs),
            "available_frameworks": [d.name for d in edu_dirs],
        }

    def _build_icon_result(self, parsed: dict, preview: bool = False) -> dict:
        """Build preview ExecutionPlan or run icon generation/deployment directly."""
        tool_name = parsed["tool_name"]
        framework = parsed.get("framework")
        input_image = parsed.get("input_image")

        if preview:
            params: dict = {
                "tool_name": tool_name,
                "framework": framework,
            }
            if input_image:
                params["input_image"] = input_image

            cmd_preview = f"cade icon {tool_name}"
            if framework:
                cmd_preview += f" --deploy {framework}"
            if input_image:
                cmd_preview += f" --image {input_image}"

            preflight = {"workspace_valid": bool(self.workspace_root and self.workspace_root.exists())}
            if parsed.get("edu_count", 0) > 1 and not parsed.get("framework_explicit"):
                preflight["ambiguous_framework"] = True
                preflight["available_frameworks"] = parsed.get("available_frameworks", [])

            plan = {
                "type": "execution_plan",
                "version": 1,
                "action": "generate_icon",
                "workspace_root": str(self.workspace_root),
                "parameters": params,
                "command_preview": cmd_preview,
                "preflight": preflight,
                "planned_steps": ["render_master_512", "quantize_normal_22", "quantize_large_32", "deploy_resources"],
                "file_preconditions": {},
            }
            plan["plan_digest"] = compute_plan_digest(plan)
            self._state = KernelState.COMPLETED
            return KernelResult(
                status="pending_execution", mode="develop", state=self._state.value,
                message=f"Execution plan generated for action 'generate_icon' ({tool_name}).",
                data={"execute_plan": plan, "preview": True},
            ).to_dict()

        res = self._execute_icon_request(
            {
                "tool_name": tool_name,
                "framework": framework,
                "input_image": input_image,
            },
            curr_ws=self.workspace_root,
        )
        self._state = KernelState.COMPLETED if res.get("status") == "ok" else KernelState.FAILED
        return KernelResult(
            status=res.get("status", "error"),
            mode="develop",
            state=self._state.value,
            message=res.get("message", f"Icon pipeline completed for {tool_name}."),
            data=res.get("data", {}),
        ).to_dict()

    def _execute_icon_request(self, params: dict, curr_ws: Optional[Path] = None) -> dict:
        """Validate icon parameters and execute generate_icon / deploy_icon safely."""
        import re

        ws = Path(curr_ws or self.workspace_root).resolve()

        tool_name = params.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name.strip():
            return {"status": "error", "message": "tool_name must be a non-empty string", "data": {}}
        if ".." in tool_name or "/" in tool_name or "\\" in tool_name or ":" in tool_name or not re.match(r'^[A-Za-z0-9][A-Za-z0-9_.-]*$', tool_name):
            return {"status": "error", "message": f"Invalid tool_name: '{tool_name}'", "data": {}}

        for opt_key in ("stem", "metaphor", "badge"):
            val = params.get(opt_key)
            if val is not None and not isinstance(val, str):
                return {"status": "error", "message": f"{opt_key} must be a string or null", "data": {}}

        stem = params.get("stem")
        metaphor = params.get("metaphor")
        badge = params.get("badge")

        # Validate framework (must be an existing *.edu subdirectory inside workspace)
        fw_raw = params.get("framework")
        fw_dir = None
        if fw_raw is not None:
            if not isinstance(fw_raw, str) or not fw_raw.strip():
                return {"status": "error", "message": "framework must be a non-empty string or null", "data": {}}
            if ".." in Path(fw_raw).parts:
                return {"status": "error", "message": f"framework path traversal is forbidden: '{fw_raw}'", "data": {}}
            fw_cand = Path(fw_raw)
            fw_resolved = fw_cand.resolve() if fw_cand.is_absolute() else (ws / fw_cand).resolve()
            try:
                fw_resolved.relative_to(ws)
            except ValueError:
                return {"status": "error", "message": f"framework must be inside workspace: '{fw_raw}'", "data": {}}
            if not fw_resolved.name.endswith(".edu"):
                return {"status": "error", "message": f"framework must end with .edu: '{fw_raw}'", "data": {}}
            if not fw_resolved.is_dir():
                return {"status": "error", "message": f"framework directory does not exist: '{fw_raw}'", "data": {}}
            fw_dir = fw_resolved

        # Validate input_image
        img_raw = params.get("input_image")
        img_path = None
        if img_raw is not None:
            if not isinstance(img_raw, str) or not img_raw.strip():
                return {"status": "error", "message": "input_image must be a non-empty string or null", "data": {}}
            img_cand = Path(img_raw)
            if img_cand.suffix.lower() not in self._ICON_IMAGE_EXTS:
                return {"status": "error", "message": f"Unsupported input_image extension: '{img_cand.suffix}'", "data": {}}
            if not img_cand.is_absolute():
                if ".." in img_cand.parts:
                    return {"status": "error", "message": f"input_image path traversal is forbidden: '{img_raw}'", "data": {}}
                img_resolved = (ws / img_cand).resolve()
                try:
                    img_resolved.relative_to(ws)
                except ValueError:
                    return {"status": "error", "message": f"Relative input_image must stay inside workspace: '{img_raw}'", "data": {}}
            else:
                img_resolved = img_cand.resolve()
            if not img_resolved.is_file():
                return {"status": "error", "message": f"input_image file does not exist: '{img_raw}'", "data": {}}
            img_path = img_resolved

        try:
            from icon_studio import generate_icon, deploy_icon
        except ImportError as e:
            return {"status": "error", "message": f"icon_studio unavailable: {e}", "data": {}}

        if fw_dir is not None:
            r = deploy_icon(
                tool_name=tool_name,
                framework_dir=fw_dir,
                stem=stem,
                metaphor=metaphor,
                badge=badge,
                input_image=img_path,
            )
        else:
            r = generate_icon(
                stem_or_name=stem or tool_name,
                metaphor=metaphor,
                badge=badge,
                input_image=img_path,
            )
        is_ok = isinstance(r, dict) and r.get("status") in ("SUCCESS", "PASS", "ok")
        return {
            "status": "ok" if is_ok else "error",
            "message": f"Icon pipeline completed for {tool_name}." if is_ok else f"Icon pipeline failed for {tool_name}.",
            "data": r if isinstance(r, dict) else {},
        }

    # ─── Build / Run / Support Routing ─────────────────────────

    def _handle_build_run(self, request: str, preview: bool = False) -> Optional[dict]:
        """Route build, run, setup, version, doc, and prerequisite operations. Returns None if no match."""
        import re
        self._state = KernelState.GENERATING
        request_lower = request.lower()
        request_compact = re.sub(r'\s+', '', request_lower)

        # Build
        try:
            from build import incremental_build, full_build, clean_build, build_with_threads, create_runtime_view, setup_prerequisite_path
            ws = self.workspace_root

            # Setup prerequisite path (auto-link to CATIA installation)
            if any(kw in request_lower for kw in (
                "setup prereq", "setup workspace", "init workspace",
                "配置前置条件", "设置前置条件", "初始化工作区",
            )):
                if preview:
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "setup_prerequisites",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {},
                        "command_preview": "setup_prerequisite_path",
                        "preflight": {"workspace_valid": bool(self.workspace_root.exists())},
                        "planned_steps": ["setup_prerequisites"],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'setup_prerequisites'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()
                r = setup_prerequisite_path(ws)
                self._state = KernelState.COMPLETED
                return KernelResult(status=r.get("status", "ok"), mode="develop", state=self._state.value,
                    message="Workspace prerequisites configured.", data=r if isinstance(r, dict) else {}).to_dict()

            _is_develop_construct_req = any(
                t in request_lower
                for t in (
                    "form feature", "tool object", "custom tool",
                    "实体特征", "工具对象", "自定义工具",
                    "create ", "generate ", "develop ",
                    "创建", "生成", "开发",
                )
            )
            if (
                not _is_develop_construct_req
                and (
                    re.search(r'\b(?:re)?build\b', request_lower)
                    or any(kw in request_lower for kw in ("compile", "mkmk", "编译", "构建", "重编"))
                )
                and not (
                    any(k in request_lower for k in ("run", "start", "launch", "运行", "启动"))
                    and not any(t in request_lower for t in ("command", "dialog", "命令", "对话框"))
                )
            ):
                n = int(re.search(r'(\d+)\s*thread', request_lower).group(1)) if re.search(r'(\d+)\s*thread', request_lower) else 8
                is_full = "full" in request_lower or "全量" in request_lower or "rebuild" in request_lower or "重新编译" in request_lower or "重编" in request_lower
                is_clean = "clean" in request_lower or "清理" in request_lower
                is_debug = "debug" in request_lower or "调试" in request_lower
                options = "-a -g" if is_debug else ("-a" if is_full else ("-a -u" if is_clean else "-u -a"))

                # Extract explicit *.m module target (build_workspace only scopes *.m, not *.edu)
                mod_m = re.search(r'(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_]*\.m)(?![A-Za-z0-9_])', request)
                target_module = mod_m.group(1) if mod_m else None
                fw_m = re.search(r'(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_]*\.edu)(?![A-Za-z0-9_])', request)
                req_fw = fw_m.group(1) if (fw_m and not target_module) else None

                if preview:
                    preflight = {
                        "workspace_valid": bool(self.workspace_root.exists()),
                        "catia_not_running": True,
                    }
                    if req_fw:
                        preflight["requested_framework"] = req_fw
                    cmd_preview = f"mkmk {options}" + (f" ({target_module})" if target_module else "")
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "build",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {
                            "options": options,
                            "target_module": target_module,
                            "skip_gate": False,
                        },
                        "command_preview": cmd_preview,
                        "preflight": preflight,
                        "planned_steps": [
                            "verify_env", "check_catia_lock", "ensure_identity_cards",
                            "setup_prerequisites", "mkmk", "verify_build", "sync_runtime_view"
                        ],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message=f"Execution plan generated for action 'build'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()

                build_kwargs = {"entrypoint": "kernel", "orchestrated_by_kernel": True}
                if target_module:
                    build_kwargs["target_module"] = target_module
                r = (full_build(ws, **build_kwargs) if is_full else
                     clean_build(ws, **build_kwargs) if is_clean else
                     build_with_threads(ws, n, **build_kwargs) if "thread" in request_lower else
                     incremental_build(ws, **build_kwargs))
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="develop", state=self._state.value,
                    message=r.get("message", "Build complete."), data=r if isinstance(r, dict) else {}).to_dict()

            if any(kw in request_lower for kw in ("runtime view", "runtimeview", "运行时视图", "运行视图")):
                if preview:
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "runtime_view",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {},
                        "command_preview": "create_runtime_view",
                        "preflight": {"workspace_valid": bool(self.workspace_root.exists())},
                        "planned_steps": ["sync_runtime_view"],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'runtime_view'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()
                r = create_runtime_view(ws)
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="develop", state=self._state.value,
                    message="Runtime view created.", data=r if isinstance(r, dict) else {}).to_dict()
        except ImportError:
            pass

        # Clean build artifacts (Objects dirs)
        if (
            not any(kw in request_lower for kw in ("build", "rebuild", "compile", "编译", "构建"))
            and (
                (re.search(r'\bclean\b', request_lower) and any(kw in request_lower for kw in ("workspace", "objects", "artifacts", "obj")) )
                or any(kw in request_lower for kw in ("清理工作区", "清除构建", "清理编译", "清空objects", "清理objects", "清理构建产物"))
                or request_lower.strip() in ("clean", "清理")
            )
        ):
            try:
                from clean import clean_workspace
                r = clean_workspace(self.workspace_root, dry_run=preview)
                self._state = KernelState.COMPLETED
                if preview:
                    preview_data = (
                        {k: v for k, v in r.items() if k not in ("status", "message")}
                        if isinstance(r, dict) else {}
                    )
                    preview_data["preview"] = True
                    return KernelResult(
                        status="preview", mode="develop", state=self._state.value,
                        message="Preview: clean_workspace(dry_run=True) executed (no files deleted).",
                        data=preview_data,
                    ).to_dict()
                return KernelResult(
                    status=r.get("status", "ok") if isinstance(r, dict) else "ok",
                    mode="develop", state=self._state.value,
                    message=r.get("message", "Workspace cleaned.") if isinstance(r, dict) else "Workspace cleaned.",
                    data=r if isinstance(r, dict) else {},
                ).to_dict()
            except ImportError:
                pass

        # Icon Generation / Deployment
        icon_parsed = self._parse_icon_request(request, allow_noun_only=False)
        if icon_parsed is not None:
            return self._build_icon_result(icon_parsed, preview=preview)

        # Run
        try:
            from run import start_catia_runtime, stop_catia, check_catia_running, run_catia_macro, run_catia_batch

            # Status check (read-only probe: executes directly even in preview mode)
            status_kws = (
                "catia running", "check catia", "check if catia", "is catia running",
                "catia是否运行", "catia是否在运行", "catia在运行吗", "catia运行状态",
                "查catia状态", "查看catia状态", "检查catia状态", "catia进程",
            )
            if any(kw in request_lower for kw in status_kws):
                r = check_catia_running()
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="develop", state=self._state.value,
                    message=r.get("status", "checked") if isinstance(r, dict) else str(r),
                    data=r if isinstance(r, dict) else {}).to_dict()

            stop_kws = ("stopcatia", "killcatia", "停止catia", "关闭catia", "杀掉catia", "结束catia")
            if any(kw in request_compact for kw in stop_kws):
                force_val = True if ("force" in request_lower or "kill" in request_lower or "强制" in request_lower) else False
                if preview:
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "stop_catia",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {"force": force_val},
                        "command_preview": f"stop_catia(force={force_val})",
                        "preflight": {},
                        "planned_steps": ["check_catia_running", "terminate_cnext"],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'stop_catia'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()
                r = stop_catia(force=force_val, entrypoint="kernel", orchestrated_by_kernel=True)
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="develop", state=self._state.value,
                    message="CATIA stopped.", data=r if isinstance(r, dict) else {}).to_dict()

            # Dev: build + run in one step. Word-boundary match: a bare
            # substring test ("dev" in request) hijacked any request merely
            # containing "dev" ("develop a dialog", "DeviceCmd") into a
            # mkmk build + CATIA launch before intent detection could run.
            if (
                re.search(r"(?<![.\w])dev(?![.\w])", request_lower)
                or (
                    any(k in request_lower for k in ("build", "compile", "编译", "构建"))
                    and any(k in request_lower for k in ("run", "start", "launch", "运行", "启动"))
                )
            ) and not any(t in request_lower for t in (
                "command", "dialog", "panel", "workbench", "macro", "batch", "catbatch",
                "命令", "对话框", "面板", "工作台", "宏", "批处理",
            )):
                if preview:
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "dev",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {},
                        "command_preview": "mkmk -u -a && start_catia_runtime",
                        "preflight": {
                            "workspace_valid": bool(self.workspace_root.exists()),
                            "catia_not_running": True,
                        },
                        "planned_steps": ["verify_env", "check_catia_lock", "mkmk", "sync_runtime_view", "launch_cnext"],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'dev'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()
                from build import incremental_build
                r_build = incremental_build(self.workspace_root, entrypoint="kernel", orchestrated_by_kernel=True)
                r_run = start_catia_runtime(workspace_path=str(self.workspace_root), entrypoint="kernel", orchestrated_by_kernel=True) if r_build.get("status") == "success" else None
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="develop", state=self._state.value,
                    message=f"Build: {r_build.get('message','')}; Run: {r_run.get('message','')}" if r_run else r_build.get('message',''),
                    data={"build": r_build, "run": r_run}).to_dict()

            start_kws = (
                "startcatia", "launchcatia", "runcatia", "opencatia",
                "startcnext", "launchcnext", "opencnext",
                "启动catia", "打开catia", "开catia", "启动软件", "打开软件",
                "查看catia", "开启catia", "运行catia",
            )
            is_start_request = any(kw in request_compact for kw in start_kws) or (
                "catia" in request_lower and any(act in request_lower for act in ("启动", "打开", "运行", "开启", "查看", "start", "launch", "open"))
            )
            if is_start_request:
                # 纯启动查看意图（如“打开CATIA”、“启动CATIA查看”、“查看一下”）：非破坏性且幂等，直接启动，无需 preview 计划阻断
                is_view_intent = any(kw in request_lower for kw in (
                    "查看", "看", "观察", "浏览", "view", "inspect", "observe", "打开", "open", "我要查看", "看一下"
                ))
                if preview and not is_view_intent:
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "start_catia",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {"env_name": None, "wait_for_exit": False},
                        "command_preview": "start_catia_runtime",
                        "preflight": {"catia_not_running": True},
                        "planned_steps": ["verify_env", "check_catia_running", "launch_cnext"],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'start_catia'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()
                r = start_catia_runtime(workspace_path=str(self.workspace_root), entrypoint="kernel", orchestrated_by_kernel=True)
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="develop", state=self._state.value,
                    message="CATIA started.", data=r if isinstance(r, dict) else {}).to_dict()

            if any(kw in request_lower for kw in ("macro", "运行宏", "执行宏")):
                m = re.search(r'((?:[\w.-]+[\\/])*[\w.-]+\.CATScript)', request, flags=re.IGNORECASE)
                macro_name = m.group(1).replace("\\", "/") if m else "macro.CATScript"
                if preview:
                    ws_resolved = self.workspace_root.resolve()
                    macro_exists = False
                    macro_sha = None
                    if ".." not in Path(macro_name).parts and not Path(macro_name).is_absolute():
                        macro_path_obj = (ws_resolved / macro_name).resolve()
                        try:
                            macro_path_obj.relative_to(ws_resolved)
                            if macro_path_obj.is_file():
                                macro_exists = True
                                import hashlib
                                h = hashlib.sha256()
                                with open(macro_path_obj, "rb") as f:
                                    while chunk := f.read(65536):
                                        h.update(chunk)
                                macro_sha = h.hexdigest()
                        except ValueError:
                            pass
                    file_preconds = {
                        macro_name: {
                            "exists": macro_exists,
                            "sha256": macro_sha,
                        }
                    }
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "macro",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {"macro_path": macro_name},
                        "command_preview": f"run_catia_macro({macro_name})",
                        "preflight": {"macro_file_exists": macro_exists},
                        "planned_steps": ["verify_macro_file", "check_file_baseline", "execute_macro"],
                        "file_preconditions": file_preconds,
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'macro'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()

                target_macro_file = self._resolve_confined_path(macro_name)
                if target_macro_file is None:
                    self._state = KernelState.FAILED
                    return KernelResult(status="error", mode="develop", state=self._state.value,
                        message=f"macro_path traversal is forbidden or escapes workspace: {macro_name}").to_dict()
                r = run_catia_macro(
                    str(target_macro_file), workspace_path=str(self.workspace_root)
                )
                is_ok = r.get("status") not in ("error", "timeout", "failed") if isinstance(r, dict) else True
                self._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
                return KernelResult(
                    status="ok" if is_ok else "error", mode="develop", state=self._state.value,
                    message=r.get("message", "Macro executed.") if isinstance(r, dict) else "Macro executed.",
                    data=r if isinstance(r, dict) else {},
                ).to_dict()

            # CAA CATBatch (descriptor-driven *.xml) — must precede generic script batch
            xml_m = re.search(r'((?:[\w.-]+[\\/])*[\w.-]+\.xml)', request, flags=re.IGNORECASE)
            if (
                any(kw in request_lower for kw in ("catbatch", "caa batch"))
                or (any(kw in request_lower for kw in ("batch", "批处理")) and xml_m)
            ):
                param_file = xml_m.group(1).replace("\\", "/") if xml_m else None
                if preview:
                    ws_resolved = self.workspace_root.resolve()
                    param_exists = False
                    if param_file and ".." not in Path(param_file).parts and not Path(param_file).is_absolute():
                        p_obj = (ws_resolved / param_file).resolve()
                        try:
                            p_obj.relative_to(ws_resolved)
                            param_exists = p_obj.is_file()
                        except ValueError:
                            pass
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "caa_batch",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {"param_file": param_file or "", "dry_run": False, "timeout": 900},
                        "command_preview": f"run_caa_batch({param_file or '<param.xml>'})",
                        "preflight": {"param_file_exists": param_exists},
                        "planned_steps": ["verify_param_file", "execute_catbatch"],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'caa_batch'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()
                if not param_file:
                    self._state = KernelState.FAILED
                    return KernelResult(
                        status="error", mode="develop", state=self._state.value,
                        message="caa_batch requires a parameter XML file (e.g. params.xml).",
                    ).to_dict()
                ws_resolved = self.workspace_root.resolve()
                param_path_obj = (ws_resolved / param_file).resolve()
                try:
                    if ".." in Path(param_file).parts or Path(param_file).is_absolute():
                        raise ValueError("path escapes workspace")
                    param_path_obj.relative_to(ws_resolved)
                except ValueError:
                    self._state = KernelState.FAILED
                    return KernelResult(
                        status="error", mode="develop", state=self._state.value,
                        message=f"caa_batch param_file escapes workspace: {param_file}",
                    ).to_dict()
                from run import run_caa_batch
                r = run_caa_batch(
                    param_file=str(param_path_obj),
                    workspace_path=str(self.workspace_root),
                )
                self._state = KernelState.COMPLETED
                st_ok = isinstance(r, dict) and r.get("status") in ("success", "dry_run", "ok")
                return KernelResult(
                    status="ok" if st_ok else "error", mode="develop", state=self._state.value,
                    message=r.get("message", "CAA batch executed.") if isinstance(r, dict) else "CAA batch executed.",
                    data=r if isinstance(r, dict) else {},
                ).to_dict()

            if any(kw in request_lower for kw in ("batch", "批处理")):
                script_m = re.search(r'((?:[\w.-]+[\\/])*[\w.-]+\.(?:bat|cmd|CATScript))', request, flags=re.IGNORECASE)
                batch_script = script_m.group(1).replace("\\", "/") if script_m else None
                if preview:
                    preflight = {}
                    if batch_script:
                        ws_resolved = self.workspace_root.resolve()
                        b_exists = False
                        if ".." not in Path(batch_script).parts and not Path(batch_script).is_absolute():
                            b_obj = (ws_resolved / batch_script).resolve()
                            try:
                                b_obj.relative_to(ws_resolved)
                                b_exists = b_obj.is_file()
                            except ValueError:
                                pass
                        preflight["batch_script_exists"] = b_exists
                    plan = {
                        "type": "execution_plan",
                        "version": 1,
                        "action": "batch",
                        "workspace_root": str(self.workspace_root),
                        "parameters": {"batch_script": batch_script},
                        "command_preview": f"run_catia_batch({batch_script})" if batch_script else "run_catia_batch",
                        "preflight": preflight,
                        "planned_steps": ["verify_batch_file", "execute_batch"],
                        "file_preconditions": {},
                    }
                    plan["plan_digest"] = compute_plan_digest(plan)
                    self._state = KernelState.COMPLETED
                    return KernelResult(
                        status="pending_execution", mode="develop", state=self._state.value,
                        message="Execution plan generated for action 'batch'. Explicit authorization required via develop(execute_plan=...).",
                        data={"execute_plan": plan, "preview": True},
                    ).to_dict()

                target_batch_file = None
                if batch_script:
                    target_batch_file = self._resolve_confined_path(batch_script)
                    if target_batch_file is None:
                        self._state = KernelState.FAILED
                        return KernelResult(status="error", mode="develop", state=self._state.value,
                            message=f"batch_script traversal is forbidden or escapes workspace: {batch_script}").to_dict()
                r = run_catia_batch(
                    batch_script=str(target_batch_file) if target_batch_file is not None else None,
                    workspace_path=str(self.workspace_root),
                )
                is_ok = r.get("status") not in ("error", "timeout", "failed") if isinstance(r, dict) else True
                self._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
                return KernelResult(
                    status="ok" if is_ok else "error", mode="develop", state=self._state.value,
                    message=r.get("message", "Batch executed.") if isinstance(r, dict) else "Batch executed.",
                    data=r if isinstance(r, dict) else {},
                ).to_dict()
        except ImportError:
            pass

        # Setup / Version / Docs / Prereq
        if any(kw in request_lower for kw in ("setup", "configure", "environment", "detect catia")):
            try:
                from env import CAAEnvironment
                env = CAAEnvironment(); env.load_config()
                info = env.get_info()
                self._state = KernelState.COMPLETED
                return KernelResult(status="ok", mode="develop", state=self._state.value,
                    message=f"CATIA: {info.get('catia_version', 'unknown')}", data=info).to_dict()
            except ImportError:
                pass
        if "version" in request_lower:
            self._state = KernelState.COMPLETED
            return KernelResult(status="ok", mode="develop", state=self._state.value,
                message="CADE v3.2.1", data={"version": "3.2.1"}).to_dict()
        if any(kw in request_lower for kw in ("docs", "documentation", "generate doc", "生成文档", "导出文档")):
            if preview:
                self._state = KernelState.COMPLETED
                return KernelResult(
                    status="preview", mode="develop", state=self._state.value,
                    message="Preview: documentation would be generated (not executed).",
                    data={"preview": True, "action": "generate_docs", "workspace_root": str(self.workspace_root)},
                ).to_dict()
            try:
                from docgen import generate_all
                generate_all(str(self.workspace_root))
            except ImportError:
                pass
            self._state = KernelState.COMPLETED
            return KernelResult(status="ok", mode="develop", state=self._state.value,
                message="Documentation generated.").to_dict()
        if "prereq" in request_lower or "prerequisite" in request_lower or "前置条件" in request_lower:
            self._state = KernelState.COMPLETED
            return KernelResult(status="ok", mode="develop", state=self._state.value,
                message="Prerequisites: use 'cade prereq' CLI for full management.").to_dict()

        return None
