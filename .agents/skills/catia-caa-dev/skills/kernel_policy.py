"""
CADE Kernel Policy & Outcome Normalization
==========================================
Extracted from ``kernel.py`` (Phase 2, P2-1):
  - ``KernelMode``, ``KernelState``
  - ``ModePolicy``, ``POLICIES``
  - ``KernelResult``
  - ``compute_plan_digest``
  - ``ALLOWED_BUILD_OPTIONS``
  - ``_normalize_action_outcome``, ``_action_kernel_dict``

Pure stdlib module with zero internal dependencies so both ``kernel.py``
and future extracted kernel submodules can import it without cycles.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, Optional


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


_FAILED_ACTION_STATUSES = ("error", "failed", "timeout", "blocked")
_OK_EXECUTION_STATUSES = ("completed", "success", "ok")


def _normalize_action_outcome(
    res,
    allowed_statuses=None,
    default_ok_msg: str = "",
):
    """Normalize an underlying build/run dict into (is_ok, execution, verification, message).

    Rules (R01):
    - Non-dict results are failures rather than silent successes.
    - When ``execution.status`` is present, only completed/success/ok pass.
    - When ``verification.status == "failed"``, overall outcome is failure.
    - Top-level ``status`` in error/failed/timeout/blocked always fails.
    - If ``allowed_statuses`` is provided, top-level ``status`` must be in it.
    """
    if not isinstance(res, dict):
        return False, None, None, f"Unexpected non-dict result: {type(res).__name__}"

    exec_obj = res.get("execution") if isinstance(res.get("execution"), dict) else None
    verif_obj = res.get("verification") if isinstance(res.get("verification"), dict) else None
    exec_status = exec_obj.get("status") if exec_obj else None
    verif_status = verif_obj.get("status") if verif_obj else None
    top_status = res.get("status")

    if exec_status is not None and exec_status not in _OK_EXECUTION_STATUSES:
        is_ok = False
    elif verif_status == "failed":
        is_ok = False
    elif top_status in _FAILED_ACTION_STATUSES:
        is_ok = False
    elif allowed_statuses is not None:
        is_ok = top_status in allowed_statuses
    else:
        is_ok = top_status is not None

    if is_ok:
        msg = res.get("message") or default_ok_msg
    else:
        msg = res.get("message") or (
            f"Action failed (status={top_status}, execution={exec_status}, verification={verif_status})"
        )
    return is_ok, exec_obj, verif_obj, msg


def _action_kernel_dict(
    is_ok: bool,
    state: str,
    msg: str,
    raw_data: Any,
    exec_obj: Optional[dict],
    verif_obj: Optional[dict],
    mode: str = "develop",
) -> dict:
    """Build a KernelResult dict whose top-level envelope cannot be overwritten by data keys.

    KernelResult.to_dict() flattens ``data`` onto the top level via ``d.update(data)``,
    which otherwise lets an underlying status like ``"started"``, ``"stopped"``, or
    ``"exited"`` clobber the normalized ``"ok"`` / ``"error"`` verdict.
    """
    data = dict(raw_data) if isinstance(raw_data, dict) else {"raw": raw_data}
    if exec_obj is not None:
        data["execution"] = exec_obj
    if verif_obj is not None:
        data["verification"] = verif_obj
    out = KernelResult(
        status="ok" if is_ok else "error",
        mode=mode,
        state=state,
        message=msg,
        data=data,
    ).to_dict()
    out["status"] = "ok" if is_ok else "error"
    out["mode"] = mode
    out["state"] = state
    out["message"] = msg
    return out
