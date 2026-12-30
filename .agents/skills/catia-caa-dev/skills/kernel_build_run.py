"""
CADE Kernel Build / Run / Support Routing
=========================================
Extracted from ``kernel.py`` (Phase 2, P2-1):
  - ``handle_build_run(kernel, request, preview=False)``

Keeps the exact routing semantics, R01 outcome normalization, and R03
preview/read-only guarantees intact while shrinking ``kernel.py``.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Optional

from kernel_policy import (
    KernelResult,
    KernelState,
    _action_kernel_dict,
    _normalize_action_outcome,
    compute_plan_digest,
)


def handle_build_run(kernel, request: str, preview: bool = False) -> Optional[dict]:
    """Route build, run, setup, version, doc, and prerequisite operations.

    Returns None when the request does not match any build/run/support intent.
    """
    kernel._state = KernelState.GENERATING
    request_lower = request.lower()
    request_compact = re.sub(r'\s+', '', request_lower)

    # Build
    try:
        from build import (
            incremental_build,
            full_build,
            clean_build,
            build_with_threads,
            create_runtime_view,
            setup_prerequisite_path,
        )
        ws = kernel.workspace_root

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
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {},
                    "command_preview": "setup_prerequisite_path",
                    "preflight": {"workspace_valid": bool(kernel.workspace_root.exists())},
                    "planned_steps": ["setup_prerequisites"],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'setup_prerequisites'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()
            r = setup_prerequisite_path(ws)
            kernel._state = KernelState.COMPLETED
            return KernelResult(
                status=r.get("status", "ok"), mode="develop", state=kernel._state.value,
                message="Workspace prerequisites configured.", data=r if isinstance(r, dict) else {},
            ).to_dict()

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
                    "workspace_valid": bool(kernel.workspace_root.exists()),
                    "catia_not_running": True,
                }
                if req_fw:
                    preflight["requested_framework"] = req_fw
                cmd_preview = f"mkmk {options}" + (f" ({target_module})" if target_module else "")
                plan = {
                    "type": "execution_plan",
                    "version": 1,
                    "action": "build",
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {
                        "options": options,
                        "target_module": target_module,
                        "skip_gate": False,
                    },
                    "command_preview": cmd_preview,
                    "preflight": preflight,
                    "planned_steps": [
                        "verify_env", "check_catia_lock", "ensure_identity_cards",
                        "setup_prerequisites", "mkmk", "verify_build", "sync_runtime_view",
                    ],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'build'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()

            build_kwargs = {"entrypoint": "kernel", "orchestrated_by_kernel": True}
            if target_module:
                build_kwargs["target_module"] = target_module
            r = (full_build(ws, **build_kwargs) if is_full else
                 clean_build(ws, **build_kwargs) if is_clean else
                 build_with_threads(ws, n, **build_kwargs) if "thread" in request_lower else
                 incremental_build(ws, **build_kwargs))
            is_ok, exec_obj, verif_obj, msg = _normalize_action_outcome(
                r, allowed_statuses=("success", "ok", "dry_run"), default_ok_msg="Build complete."
            )
            kernel._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
            return _action_kernel_dict(is_ok, kernel._state.value, msg, r, exec_obj, verif_obj)

        if any(kw in request_lower for kw in ("runtime view", "runtimeview", "运行时视图", "运行视图")):
            if preview:
                plan = {
                    "type": "execution_plan",
                    "version": 1,
                    "action": "runtime_view",
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {},
                    "command_preview": "create_runtime_view",
                    "preflight": {"workspace_valid": bool(kernel.workspace_root.exists())},
                    "planned_steps": ["sync_runtime_view"],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'runtime_view'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()
            r = create_runtime_view(ws)
            is_ok, exec_obj, verif_obj, msg = _normalize_action_outcome(
                r, allowed_statuses=("success", "ok"), default_ok_msg="Runtime view created."
            )
            kernel._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
            return _action_kernel_dict(is_ok, kernel._state.value, msg, r, exec_obj, verif_obj)
    except ImportError:
        pass

    # Clean build artifacts (Objects dirs)
    if (
        not any(kw in request_lower for kw in ("build", "rebuild", "compile", "编译", "构建"))
        and (
            (re.search(r'\bclean\b', request_lower) and any(kw in request_lower for kw in ("workspace", "objects", "artifacts", "obj")))
            or any(kw in request_lower for kw in ("清理工作区", "清除构建", "清理编译", "清空objects", "清理objects", "清理构建产物"))
            or request_lower.strip() in ("clean", "清理")
        )
    ):
        try:
            from clean import clean_workspace
            r = clean_workspace(kernel.workspace_root, dry_run=preview)
            kernel._state = KernelState.COMPLETED
            if preview:
                preview_data = (
                    {k: v for k, v in r.items() if k not in ("status", "message")}
                    if isinstance(r, dict) else {}
                )
                preview_data["preview"] = True
                return KernelResult(
                    status="preview", mode="develop", state=kernel._state.value,
                    message="Preview: clean_workspace(dry_run=True) executed (no files deleted).",
                    data=preview_data,
                ).to_dict()
            return KernelResult(
                status=r.get("status", "ok") if isinstance(r, dict) else "ok",
                mode="develop", state=kernel._state.value,
                message=r.get("message", "Workspace cleaned.") if isinstance(r, dict) else "Workspace cleaned.",
                data=r if isinstance(r, dict) else {},
            ).to_dict()
        except ImportError:
            pass

    # Icon Generation / Deployment
    icon_parsed = kernel._parse_icon_request(request, allow_noun_only=False)
    if icon_parsed is not None:
        return kernel._build_icon_result(icon_parsed, preview=preview)

    # Run
    try:
        from run import (
            start_catia_runtime,
            stop_catia,
            check_catia_running,
            run_catia_macro,
            run_catia_batch,
        )

        # Status check (read-only probe: executes directly even in preview mode)
        status_kws = (
            "catia running", "check catia", "check if catia", "is catia running",
            "catia是否运行", "catia是否在运行", "catia在运行吗", "catia运行状态",
            "查catia状态", "查看catia状态", "检查catia状态", "catia进程",
        )
        if any(kw in request_lower for kw in status_kws):
            r = check_catia_running()
            kernel._state = KernelState.COMPLETED
            return KernelResult(
                status="ok", mode="develop", state=kernel._state.value,
                message=r.get("status", "checked") if isinstance(r, dict) else str(r),
                data=r if isinstance(r, dict) else {},
            ).to_dict()

        stop_kws = ("stopcatia", "killcatia", "停止catia", "关闭catia", "杀掉catia", "结束catia")
        if any(kw in request_compact for kw in stop_kws):
            force_val = True if ("force" in request_lower or "kill" in request_lower or "强制" in request_lower) else False
            if preview:
                plan = {
                    "type": "execution_plan",
                    "version": 1,
                    "action": "stop_catia",
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {"force": force_val},
                    "command_preview": f"stop_catia(force={force_val})",
                    "preflight": {},
                    "planned_steps": ["check_catia_running", "terminate_cnext"],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'stop_catia'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()
            r = stop_catia(force=force_val, entrypoint="kernel", orchestrated_by_kernel=True)
            is_ok, exec_obj, verif_obj, msg = _normalize_action_outcome(
                r, allowed_statuses=("stopped", "not_running", "ok", "success"), default_ok_msg="CATIA stopped."
            )
            kernel._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
            return _action_kernel_dict(is_ok, kernel._state.value, msg, r, exec_obj, verif_obj)

        # Dev: build + run in one step (word-boundary match prevents hijacking "develop"/"DeviceCmd")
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
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {},
                    "command_preview": "mkmk -u -a && start_catia_runtime",
                    "preflight": {
                        "workspace_valid": bool(kernel.workspace_root.exists()),
                        "catia_not_running": True,
                    },
                    "planned_steps": ["verify_env", "check_catia_lock", "mkmk", "sync_runtime_view", "launch_cnext"],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'dev'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()
            from build import incremental_build
            r_build = incremental_build(kernel.workspace_root, entrypoint="kernel", orchestrated_by_kernel=True)
            build_ok, build_exec, build_verif, build_msg = _normalize_action_outcome(
                r_build, allowed_statuses=("success", "ok"), default_ok_msg="Build complete."
            )
            if not build_ok:
                data = {"build": r_build, "run": None}
                if build_exec is not None:
                    data["execution"] = build_exec
                if build_verif is not None:
                    data["verification"] = build_verif
                kernel._state = KernelState.FAILED
                return KernelResult(
                    status="error",
                    mode="develop",
                    state=kernel._state.value,
                    message=f"Build failed: {build_msg}",
                    data=data,
                ).to_dict()

            r_run = start_catia_runtime(workspace_path=str(kernel.workspace_root), entrypoint="kernel", orchestrated_by_kernel=True)
            run_ok, run_exec, run_verif, run_msg = _normalize_action_outcome(
                r_run, allowed_statuses=("started", "launching", "already_running", "ok", "success"), default_ok_msg="CATIA started."
            )
            data = {"build": r_build, "run": r_run}
            if run_exec is not None:
                data["execution"] = run_exec
            if run_verif is not None:
                data["verification"] = run_verif
            kernel._state = KernelState.COMPLETED if run_ok else KernelState.FAILED
            return KernelResult(
                status="ok" if run_ok else "error",
                mode="develop",
                state=kernel._state.value,
                message=f"Build: {build_msg}; Run: {run_msg}",
                data=data,
            ).to_dict()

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
            # R03: preview=True must never launch CNEXT.exe, even for view/open phrasing.
            if preview:
                plan = {
                    "type": "execution_plan",
                    "version": 1,
                    "action": "start_catia",
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {"env_name": None, "wait_for_exit": False},
                    "command_preview": "start_catia_runtime",
                    "preflight": {"catia_not_running": True},
                    "planned_steps": ["verify_env", "check_catia_running", "launch_cnext"],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'start_catia'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()
            r = start_catia_runtime(workspace_path=str(kernel.workspace_root), entrypoint="kernel", orchestrated_by_kernel=True)
            is_ok, exec_obj, verif_obj, msg = _normalize_action_outcome(
                r, allowed_statuses=("started", "launching", "already_running", "ok", "success"), default_ok_msg="CATIA started."
            )
            kernel._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
            return _action_kernel_dict(is_ok, kernel._state.value, msg, r, exec_obj, verif_obj)

        if any(kw in request_lower for kw in ("macro", "运行宏", "执行宏")):
            m = re.search(r'((?:[\w.-]+[\\/])*[\w.-]+\.CATScript)', request, flags=re.IGNORECASE)
            macro_name = m.group(1).replace("\\", "/") if m else "macro.CATScript"
            if preview:
                ws_resolved = kernel.workspace_root.resolve()
                macro_exists = False
                macro_sha = None
                if ".." not in Path(macro_name).parts and not Path(macro_name).is_absolute():
                    macro_path_obj = (ws_resolved / macro_name).resolve()
                    try:
                        macro_path_obj.relative_to(ws_resolved)
                        if macro_path_obj.is_file():
                            macro_exists = True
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
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {"macro_path": macro_name},
                    "command_preview": f"run_catia_macro({macro_name})",
                    "preflight": {"macro_file_exists": macro_exists},
                    "planned_steps": ["verify_macro_file", "check_file_baseline", "execute_macro"],
                    "file_preconditions": file_preconds,
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'macro'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()

            target_macro_file = kernel._resolve_confined_path(macro_name)
            if target_macro_file is None:
                kernel._state = KernelState.FAILED
                return KernelResult(
                    status="error", mode="develop", state=kernel._state.value,
                    message=f"macro_path traversal is forbidden or escapes workspace: {macro_name}",
                ).to_dict()
            r = run_catia_macro(
                str(target_macro_file), workspace_path=str(kernel.workspace_root)
            )
            is_ok, exec_obj, verif_obj, msg = _normalize_action_outcome(
                r, default_ok_msg="Macro executed."
            )
            kernel._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
            return _action_kernel_dict(is_ok, kernel._state.value, msg, r, exec_obj, verif_obj)

        # CAA CATBatch (descriptor-driven *.xml) — must precede generic script batch
        xml_m = re.search(r'((?:[\w.-]+[\\/])*[\w.-]+\.xml)', request, flags=re.IGNORECASE)
        if (
            any(kw in request_lower for kw in ("catbatch", "caa batch"))
            or (any(kw in request_lower for kw in ("batch", "批处理")) and xml_m)
        ):
            param_file = xml_m.group(1).replace("\\", "/") if xml_m else None
            if preview:
                ws_resolved = kernel.workspace_root.resolve()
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
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {"param_file": param_file or "", "dry_run": False, "timeout": 900},
                    "command_preview": f"run_caa_batch({param_file or '<param.xml>'})",
                    "preflight": {"param_file_exists": param_exists},
                    "planned_steps": ["verify_param_file", "execute_catbatch"],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'caa_batch'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()
            if not param_file:
                kernel._state = KernelState.FAILED
                return KernelResult(
                    status="error", mode="develop", state=kernel._state.value,
                    message="caa_batch requires a parameter XML file (e.g. params.xml).",
                ).to_dict()
            ws_resolved = kernel.workspace_root.resolve()
            param_path_obj = (ws_resolved / param_file).resolve()
            try:
                if ".." in Path(param_file).parts or Path(param_file).is_absolute():
                    raise ValueError("path escapes workspace")
                param_path_obj.relative_to(ws_resolved)
            except ValueError:
                kernel._state = KernelState.FAILED
                return KernelResult(
                    status="error", mode="develop", state=kernel._state.value,
                    message=f"caa_batch param_file escapes workspace: {param_file}",
                ).to_dict()
            from run import run_caa_batch
            r = run_caa_batch(
                param_file=str(param_path_obj),
                workspace_path=str(kernel.workspace_root),
            )
            is_ok, exec_obj, verif_obj, msg = _normalize_action_outcome(
                r, allowed_statuses=("success", "dry_run", "ok"), default_ok_msg="CAA batch executed."
            )
            kernel._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
            return _action_kernel_dict(is_ok, kernel._state.value, msg, r, exec_obj, verif_obj)

        if any(kw in request_lower for kw in ("batch", "批处理")):
            script_m = re.search(r'((?:[\w.-]+[\\/])*[\w.-]+\.(?:bat|cmd|CATScript))', request, flags=re.IGNORECASE)
            batch_script = script_m.group(1).replace("\\", "/") if script_m else None
            if preview:
                preflight = {}
                if batch_script:
                    ws_resolved = kernel.workspace_root.resolve()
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
                    "workspace_root": str(kernel.workspace_root),
                    "parameters": {"batch_script": batch_script},
                    "command_preview": f"run_catia_batch({batch_script})" if batch_script else "run_catia_batch",
                    "preflight": preflight,
                    "planned_steps": ["verify_batch_file", "execute_batch"],
                    "file_preconditions": {},
                }
                plan["plan_digest"] = compute_plan_digest(plan)
                kernel._state = KernelState.COMPLETED
                return KernelResult(
                    status="pending_execution", mode="develop", state=kernel._state.value,
                    message="Execution plan generated for action 'batch'. Explicit authorization required via develop(execute_plan=...).",
                    data={"execute_plan": plan, "preview": True},
                ).to_dict()

            target_batch_file = None
            if batch_script:
                target_batch_file = kernel._resolve_confined_path(batch_script)
                if target_batch_file is None:
                    kernel._state = KernelState.FAILED
                    return KernelResult(
                        status="error", mode="develop", state=kernel._state.value,
                        message=f"batch_script traversal is forbidden or escapes workspace: {batch_script}",
                    ).to_dict()
            r = run_catia_batch(
                batch_script=str(target_batch_file) if target_batch_file is not None else None,
                workspace_path=str(kernel.workspace_root),
            )
            is_ok, exec_obj, verif_obj, msg = _normalize_action_outcome(
                r, default_ok_msg="Batch executed."
            )
            kernel._state = KernelState.COMPLETED if is_ok else KernelState.FAILED
            return _action_kernel_dict(is_ok, kernel._state.value, msg, r, exec_obj, verif_obj)
    except ImportError:
        pass

    # Setup / Version / Docs / Prereq
    if any(kw in request_lower for kw in ("setup", "configure", "environment", "detect catia")):
        try:
            from env import CAAEnvironment
            env = CAAEnvironment(); env.load_config()
            info = env.get_info()
            kernel._state = KernelState.COMPLETED
            return KernelResult(
                status="ok", mode="develop", state=kernel._state.value,
                message=f"CATIA: {info.get('catia_version', 'unknown')}", data=info,
            ).to_dict()
        except ImportError:
            pass
    if "version" in request_lower:
        kernel._state = KernelState.COMPLETED
        return KernelResult(
            status="ok", mode="develop", state=kernel._state.value,
            message="CADE v3.2.1", data={"version": "3.2.1"},
        ).to_dict()
    if any(kw in request_lower for kw in ("docs", "documentation", "generate doc", "生成文档", "导出文档")):
        if preview:
            kernel._state = KernelState.COMPLETED
            return KernelResult(
                status="preview", mode="develop", state=kernel._state.value,
                message="Preview: documentation would be generated (not executed).",
                data={"preview": True, "action": "generate_docs", "workspace_root": str(kernel.workspace_root)},
            ).to_dict()
        try:
            from docgen import generate_all
            generate_all(str(kernel.workspace_root))
        except ImportError:
            pass
        kernel._state = KernelState.COMPLETED
        return KernelResult(
            status="ok", mode="develop", state=kernel._state.value,
            message="Documentation generated.",
        ).to_dict()
    if "prereq" in request_lower or "prerequisite" in request_lower or "前置条件" in request_lower:
        kernel._state = KernelState.COMPLETED
        return KernelResult(
            status="ok", mode="develop", state=kernel._state.value,
            message="Prerequisites: use 'cade prereq' CLI for full management.",
        ).to_dict()

    return None
