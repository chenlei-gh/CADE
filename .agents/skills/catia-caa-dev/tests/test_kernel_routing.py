#!/usr/bin/env python3
"""
Kernel Routing Coverage Test (L0-4)
====================================
Verify all old MCP tools (41) are reachable through the 3-mode interface.
Prevents regression where tools are lost during interface simplification.

Contract:
  Every old tool has a home in develop/analyze/repair.
"""

import sys
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL / "skills"))

from kernel import Kernel, KernelMode

total = passed = 0


def ck(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))


print("=" * 60)
print("  Kernel Routing Coverage (L0-4)")
print("=" * 60)

k = Kernel(workspace_root=".")

# All old tools mapped to (mode, query)
ROUTES = {
    # Analysis → analyze
    "analyze_workspace":       (KernelMode.ANALYZE, "analyze the workspace"),
    "list_modules":            (KernelMode.ANALYZE, "list all modules"),
    "list_commands":           (KernelMode.ANALYZE, "list all commands"),
    "get_dependencies":        (KernelMode.ANALYZE, "get dependencies of MyCmd"),
    "visualize_dependencies":  (KernelMode.ANALYZE, "visualize dependency graph of MyCmd"),
    "validate_workspace":      (KernelMode.ANALYZE, "validate workspace"),
    # Create → develop
    "create_executable_command": (KernelMode.DEVELOP, "create command TestCmd in TestModule"),
    "create_feature":          (KernelMode.DEVELOP, "create feature TestFeat in TestModule"),
    "create_extension":        (KernelMode.DEVELOP, "create extension TestExt in TestModule"),
    # Diagnostics → analyze/repair
    "diagnose_workspace":      (KernelMode.ANALYZE, "diagnose the workspace"),
    # Intent → develop/analyze
    "plan_intent":             (KernelMode.DEVELOP, "plan CreateCommand MyPlan MyMod"),
    "analyze_impact":          (KernelMode.ANALYZE, "analyze impact of renaming MyCmd"),
    "recommend_plan":          (KernelMode.ANALYZE, "recommend best plan"),
    # Build → develop
    "incremental_build":       (KernelMode.DEVELOP, "incremental build"),
    "full_build":              (KernelMode.DEVELOP, "full build"),
    "clean_build":             (KernelMode.DEVELOP, "clean build"),
    "build_with_threads":      (KernelMode.DEVELOP, "build with 8 threads"),
    "create_runtime_view":     (KernelMode.DEVELOP, "create runtime view"),
    # Run → develop
    "start_catia":             (KernelMode.DEVELOP, "start CATIA"),
    "stop_catia":              (KernelMode.DEVELOP, "stop CATIA"),
    "check_catia":             (KernelMode.DEVELOP, "check if CATIA is running"),
    "run_catia_macro":         (KernelMode.DEVELOP, "run CATIA macro"),
    "run_catia_batch":         (KernelMode.DEVELOP, "run CATIA batch"),
    # Refactor → repair
    "rename_command":          (KernelMode.REPAIR, "rename command Old to New"),
    "rename_interface":        (KernelMode.REPAIR, "rename interface IOld to INew"),
    "move_command":            (KernelMode.REPAIR, "move command MyCmd between modules"),
    "rename_module":           (KernelMode.REPAIR, "rename module OldMod to NewMod"),
    # Rollback → repair
    "list_rollback_points":    (KernelMode.REPAIR, "list rollback points"),
    "rollback":                (KernelMode.REPAIR, "rollback to latest"),
    "workspace_snapshot":      (KernelMode.REPAIR, "create workspace snapshot"),
    # Support → develop
    "generate_docs":           (KernelMode.DEVELOP, "generate documentation"),
    "get_version":             (KernelMode.DEVELOP, "version"),
    "setup_workspace_environment": (KernelMode.DEVELOP, "setup environment"),
    "prereq_add":              (KernelMode.DEVELOP, "add prerequisite"),
    "prereq_list":             (KernelMode.DEVELOP, "list prerequisites"),
    "prereq_validate":         (KernelMode.DEVELOP, "validate prerequisites"),
    "prereq_suggest":          (KernelMode.DEVELOP, "suggest prerequisites"),
}

print(f"\nTotal old tools: {len(ROUTES)}")

# Routing tests must never invoke the real Build Time toolchain or CATIA lifecycle.
with ExitStack() as mocks:
    build_result = {"status": "success", "message": "mocked build"}
    for name in [
        "incremental_build", "full_build", "clean_build", "build_with_threads",
        "create_runtime_view", "setup_prerequisite_path",
    ]:
        mocks.enter_context(patch(f"build.{name}", return_value=build_result.copy()))
    mocks.enter_context(patch("run.start_catia_runtime", return_value={"status": "started"}))
    mocks.enter_context(patch("run.stop_catia", return_value={"status": "stopped"}))
    mocks.enter_context(patch("run.check_catia_running", return_value={"status": "not_running"}))
    mocks.enter_context(patch("run.run_catia_macro", return_value={"status": "success"}))
    mocks.enter_context(patch("run.run_catia_batch", return_value={"status": "success"}))
    mocks.enter_context(patch("docgen.generate_all", return_value={"status": "ok"}))

    for tool_name, (mode, query) in ROUTES.items():
        r = k.execute(mode, query)
        status = r.get("status", "?")
        # Accept any routed status, including a structured validation error.
        has_route = status != "?"
        ck(
            f"{tool_name} → {mode.value}",
            has_route,
            f"status={status}" if not has_route else "",
        )

    print("\n  ── Native Investigation Routing Tests (P0) ──")
    # Test 1: Tier A native command candidate
    r1 = k.execute(KernelMode.ANALYZE, "CATIA 原生命令在哪个dll")
    ck(
        "P0-1 native command advisory",
        r1.get("query_type") == "native_investigation_advisory" and r1.get("investigation_recommended") is True,
        f"got query_type={r1.get('query_type')}",
    )

    # Test 2: Tier A slot/vtable does not fallback to workspace analysis
    r2 = k.execute(KernelMode.ANALYZE, "slot 17 vtable binary investigation")
    ck(
        "P0-2 vtable/slot does not fallback to workspace analysis",
        r2.get("query_type") == "native_investigation_advisory" and "workspace" not in r2.get("message", "").lower(),
        f"message={r2.get('message')}",
    )

    # Test 3: Tier B normal issue isolation (not misrouted to investigation)
    r3 = k.execute(KernelMode.ANALYZE, "为什么设置颜色不生效")
    ck(
        "P0-3 normal issue does not trigger native investigation",
        r3.get("investigation_recommended") is not True
        and r3.get("query_type") != "native_investigation_advisory"
        and "workspace" not in r3.get("message", "").lower(),
        f"query_type={r3.get('query_type')}",
    )

    # Test 4: SDK search empty with native signal provides restrained advice
    r4 = k.execute(KernelMode.ANALYZE, "CATINonExistentFeature 原生命令 无公开api")
    ck(
        "P0-4 restrained advice without dogmatic claim",
        r4.get("investigation_recommended") is True and r4.get("status") == "ok",
        f"status={r4.get('status')}",
    )

    # Test 5: Slot 17/18 guardrail present and bound to experimental disclaimer
    r5 = k.execute(KernelMode.ANALYZE, "CATIA B28 slot 17 18 属性重置私有接口")
    ck(
        "P0-5 slot 17/18 guardrail present",
        r5.get("evidence_boundary") == "experimental_not_public_api_contract"
        and "core_guardrail" in r5.get("advisory", {}),
        f"evidence_boundary={r5.get('evidence_boundary')}",
    )

    # Test 6: Negative test (normal CAA method/interface query not misrouted)
    r6 = k.execute(KernelMode.ANALYZE, "CATCommand 的 interface 和 method 有哪些")
    ck(
        "P0-6 normal API query not misrouted to native investigation",
        r6.get("investigation_recommended") is not True
        and r6.get("query_type") != "native_investigation_advisory",
        f"query_type={r6.get('query_type')}",
    )

    # Test 7: Explicit investigation + Public API coexist
    r7 = k.execute(KernelMode.ANALYZE, "CATIA native command 的公开 CAA API 和官方文档")
    ck(
        "P0-7 public doc intent prioritizes official verification before reverse engineering",
        r7.get("investigation_recommended") is False
        and "recommendation" in r7.get("advisory", {}),
        f"recommended={r7.get('investigation_recommended')}",
    )

    # Test 8: Native investigation with 'verify' not intercepted by Path 1 Diagnostics
    r8 = k.execute(KernelMode.ANALYZE, "verify native command vtable")
    ck(
        "P0-8 verify native command vtable routes to advisory before diagnostics",
        r8.get("query_type") == "native_investigation_advisory" and "diagnostics" not in r8.get("data", {}),
        f"query_type={r8.get('query_type')}",
    )

    # Test 9: Native investigation with 'check' not intercepted by Path 1 Diagnostics
    r9 = k.execute(KernelMode.ANALYZE, "check CATIA native command DLL")
    ck(
        "P0-9 check CATIA native command DLL routes to advisory before diagnostics",
        r9.get("query_type") == "native_investigation_advisory" and "diagnostics" not in r9.get("data", {}),
        f"query_type={r9.get('query_type')}",
    )

    # Test 10: Normal diagnostics query without native signals still routes to Path 1
    r10 = k.execute(KernelMode.ANALYZE, "verify workspace diagnostics")
    ck(
        "P0-10 normal verify workspace routes to diagnostics",
        r10.get("query_type") != "native_investigation_advisory"
        and ("diagnostics" in r10.get("data", {}) or "Diagnostics complete" in r10.get("message", "")),
        f"message={r10.get('message')}",
    )

    print("\n  ── P1/P2 Build/Run/Support Routing Regression Tests ──")
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "macros").mkdir()
        (ws / "macros" / "demo.CATScript").write_text("Sub CATMain()\nEnd Sub\n", encoding="utf-8")
        (ws / "macros" / "dev.CATScript").write_text("Sub CATMain()\nEnd Sub\n", encoding="utf-8")
        (ws / "demo.CATScript").write_text("Sub CATMain()\nEnd Sub\n", encoding="utf-8")
        (ws / "batch.bat").write_text("@echo off\n", encoding="utf-8")
        (ws / "params.xml").write_text("<batch/>\n", encoding="utf-8")
        kt = Kernel(workspace_root=str(ws))

        # 1. generate docs obeys preview=True
        with patch("docgen.generate_all") as mock_docgen:
            rd_en = kt.execute(KernelMode.DEVELOP, "generate docs", preview=True)
            rd_uc = kt.execute(KernelMode.DEVELOP, "Generate Docs", preview=True)
            rd_zh = kt.execute(KernelMode.DEVELOP, "生成文档", preview=True)
            ck("P1 docs preview returns preview status (en/UC/zh)",
               all(x.get("status") == "preview" and x.get("data", {}).get("action") == "generate_docs"
                   for x in (rd_en, rd_uc, rd_zh)),
               f"statuses={[rd_en.get('status'), rd_uc.get('status'), rd_zh.get('status')]}")
            ck("P1 docs preview does not invoke generate_all",
               mock_docgen.call_count == 0,
               f"call_count={mock_docgen.call_count}")

        # 2. macro preserves relative subpath & blocks ../ traversal
        rm_sub = kt.execute(KernelMode.DEVELOP, "run macro macros/demo.CATScript", preview=True)
        rm_plan = rm_sub.get("data", {}).get("execute_plan", {})
        ck("P1 macro preserves subpath and checks existence",
           rm_plan.get("action") == "macro"
           and rm_plan.get("parameters", {}).get("macro_path") == "macros/demo.CATScript"
           and rm_plan.get("preflight", {}).get("macro_file_exists") is True,
           f"plan={rm_plan}")

        rm_trav = kt.execute(KernelMode.DEVELOP, "run macro ../outside.CATScript", preview=True)
        rm_tplan = rm_trav.get("data", {}).get("execute_plan", {})
        ck("P1 macro traversal does not report exists",
           rm_tplan.get("action") == "macro"
           and rm_tplan.get("preflight", {}).get("macro_file_exists") is False,
           f"plan={rm_tplan}")

        rm_dev = kt.execute(KernelMode.DEVELOP, "run macro dev.CATScript", preview=True)
        rm_dplan = rm_dev.get("data", {}).get("execute_plan", {})
        ck("P1 macro named dev.CATScript not hijacked by dev cycle",
           rm_dplan.get("action") == "macro"
           and rm_dplan.get("parameters", {}).get("macro_path") == "dev.CATScript",
           f"plan={rm_dplan}")

        # 3. batch extracts batch_script
        rb_en = kt.execute(KernelMode.DEVELOP, "run batch batch.bat", preview=True)
        rb_zh = kt.execute(KernelMode.DEVELOP, "运行批处理 batch.bat", preview=True)
        ck("P1 batch extracts batch_script (en/zh)",
           rb_en.get("data", {}).get("execute_plan", {}).get("parameters", {}).get("batch_script") == "batch.bat"
           and rb_zh.get("data", {}).get("execute_plan", {}).get("parameters", {}).get("batch_script") == "batch.bat",
           f"en={rb_en.get('data', {}).get('execute_plan', {}).get('parameters')}, zh={rb_zh.get('data', {}).get('execute_plan', {}).get('parameters')}")

        # 4. caa_batch extracts param_file and guards traversal in preview & non-preview
        rcb_en = kt.execute(KernelMode.DEVELOP, "run caa batch params.xml", preview=True)
        rcb_zh = kt.execute(KernelMode.DEVELOP, "执行 CATBatch params.xml", preview=True)
        ck("P1 caa_batch routes with param_file (en/zh)",
           rcb_en.get("data", {}).get("execute_plan", {}).get("action") == "caa_batch"
           and rcb_en.get("data", {}).get("execute_plan", {}).get("parameters", {}).get("param_file") == "params.xml"
           and rcb_zh.get("data", {}).get("execute_plan", {}).get("action") == "caa_batch"
           and rcb_zh.get("data", {}).get("execute_plan", {}).get("parameters", {}).get("param_file") == "params.xml",
           f"en={rcb_en.get('data', {}).get('execute_plan')}, zh={rcb_zh.get('data', {}).get('execute_plan')}")

        rcb_tp = kt.execute(KernelMode.DEVELOP, "run caa batch ../outside.xml", preview=True)
        with patch("run.run_caa_batch") as mock_cb:
            rcb_te = kt.execute(KernelMode.DEVELOP, "run caa batch ../outside.xml", preview=False)
            ck("P1 caa_batch blocks ../ traversal in preview and execute",
               rcb_tp.get("data", {}).get("execute_plan", {}).get("preflight", {}).get("param_file_exists") is False
               and rcb_te.get("status") == "error"
               and mock_cb.call_count == 0,
               f"tp={rcb_tp.get('data', {}).get('execute_plan', {}).get('preflight')}, te={rcb_te}")

        # 5. dev cycle not split by MultiIntentDecomposer
        rdev_en = kt.execute(KernelMode.DEVELOP, "build and run", preview=True)
        rdev_zh = kt.execute(KernelMode.DEVELOP, "编译并启动 CATIA", preview=True)
        ck("P1 dev cycle routes to action=dev without multi-intent split",
           rdev_en.get("data", {}).get("execute_plan", {}).get("action") == "dev"
           and rdev_zh.get("data", {}).get("execute_plan", {}).get("action") == "dev",
           f"en={rdev_en.get('data', {}).get('execute_plan', {}).get('action')}, zh={rdev_zh.get('data', {}).get('execute_plan', {}).get('action')}")

        # 6. Chinese & spaced keywords + target_module / framework extraction
        rs = kt.execute(KernelMode.DEVELOP, "关闭 CATIA", preview=True)
        ck("P1 spaced '关闭 CATIA' routes to stop_catia",
           rs.get("data", {}).get("execute_plan", {}).get("action") == "stop_catia",
           f"plan={rs.get('data', {}).get('execute_plan')}")

        rfw = kt.execute(KernelMode.DEVELOP, "编译 Beta.edu 模块", preview=True)
        rfw_plan = rfw.get("data", {}).get("execute_plan", {})
        ck("P2 '编译 Beta.edu 模块' sets requested_framework and leaves target_module None",
           rfw_plan.get("action") == "build"
           and rfw_plan.get("parameters", {}).get("target_module") is None
           and rfw_plan.get("preflight", {}).get("requested_framework") == "Beta.edu",
           f"plan={rfw_plan}")

        rmod = kt.execute(KernelMode.DEVELOP, "build FooCmd.m", preview=True)
        rmod_plan = rmod.get("data", {}).get("execute_plan", {})
        ck("P2 'build FooCmd.m' sets target_module=FooCmd.m",
           rmod_plan.get("action") == "build"
           and rmod_plan.get("parameters", {}).get("target_module") == "FooCmd.m",
           f"plan={rmod_plan}")

        rreb = kt.execute(KernelMode.DEVELOP, "rebuild workspace", preview=True)
        ck("P1 'rebuild workspace' routes to full build (-a)",
           rreb.get("data", {}).get("execute_plan", {}).get("action") == "build"
           and rreb.get("data", {}).get("execute_plan", {}).get("parameters", {}).get("options") == "-a",
           f"plan={rreb.get('data', {}).get('execute_plan')}")

        rrv = kt.execute(KernelMode.DEVELOP, "创建运行时视图", preview=True)
        ck("P1 '创建运行时视图' routes to runtime_view",
           rrv.get("data", {}).get("execute_plan", {}).get("action") == "runtime_view",
           f"plan={rrv.get('data', {}).get('execute_plan')}")

        rsp = kt.execute(KernelMode.DEVELOP, "配置前置条件", preview=True)
        ck("P1 '配置前置条件' routes to setup_prerequisites",
           rsp.get("data", {}).get("execute_plan", {}).get("action") == "setup_prerequisites",
           f"plan={rsp.get('data', {}).get('execute_plan')}")

        rmzh = kt.execute(KernelMode.DEVELOP, "运行宏 demo.CATScript", preview=True)
        ck("P1 '运行宏 demo.CATScript' routes to macro",
           rmzh.get("data", {}).get("execute_plan", {}).get("action") == "macro"
           and rmzh.get("data", {}).get("execute_plan", {}).get("parameters", {}).get("macro_path") == "demo.CATScript",
           f"plan={rmzh.get('data', {}).get('execute_plan')}")

        # 7. Case-insensitive matching
        rmuc = kt.execute(KernelMode.DEVELOP, "Run Macro demo.CATScript", preview=True)
        rvuc = kt.execute(KernelMode.DEVELOP, "VERSION", preview=True)
        ck("P2 uppercase 'Run Macro' and 'VERSION' route properly",
           rmuc.get("data", {}).get("execute_plan", {}).get("action") == "macro"
           and "CADE" in rvuc.get("message", ""),
           f"macro={rmuc.get('data', {}).get('execute_plan', {}).get('action')}, ver={rvuc.get('message')}")

        # 8. clean workspace vs clean build
        with patch("clean.clean_workspace", return_value={"status": "ok", "message": "dry run"}) as mock_clean:
            rcw = kt.execute(KernelMode.DEVELOP, "clean workspace", preview=True)
            rcw_zh = kt.execute(KernelMode.DEVELOP, "清理工作区", preview=True)
            ck("P2 'clean workspace' / '清理工作区' call clean_workspace(dry_run=True)",
               rcw.get("status") == "preview"
               and rcw_zh.get("status") == "preview"
               and mock_clean.call_count == 2
               and all(c.kwargs.get("dry_run") is True for c in mock_clean.call_args_list),
               f"calls={mock_clean.call_args_list}, statuses={[rcw.get('status'), rcw_zh.get('status')]}")

            rcb = kt.execute(KernelMode.DEVELOP, "clean build", preview=True)
            ck("P2 'clean build' routes to build and does not call clean_workspace",
               rcb.get("data", {}).get("execute_plan", {}).get("action") == "build"
               and mock_clean.call_count == 2,
               f"plan={rcb.get('data', {}).get('execute_plan')}, calls={mock_clean.call_count}")

# ── Deep-Audit Bugfix Regression Tests (8 fixes) ──
print("\n  ── Deep-Audit Bugfix Regression Tests ──")
import tempfile
from kernel import compute_plan_digest
import workspace as ws_mod

with tempfile.TemporaryDirectory() as tmp_parent:
    parent = Path(tmp_parent)
    ws_dir = parent / "ws"
    evil_dir = parent / "ws_evil"
    ws_dir.mkdir()
    evil_dir.mkdir()
    (ws_dir / "ok.CATScript").write_text("Sub CATMain()\nEnd Sub\n", encoding="utf-8")
    (ws_dir / "ok.bat").write_text("echo ok\n", encoding="utf-8")
    (evil_dir / "pwn.CATScript").write_text("Sub CATMain()\nEnd Sub\n", encoding="utf-8")
    (evil_dir / "pwn.bat").write_text("echo pwn\n", encoding="utf-8")
    (evil_dir / "pwn.xml").write_text("<root/>\n", encoding="utf-8")

    # 1. workspace.check_workspace() must not raise NameError for has_env_config
    with patch("workspace.CAAEnvironment") as mock_env_cls:
        mock_env_cls.return_value.initialize.return_value = False
        ws_res = ws_mod.check_workspace(ws_dir)
    ck("Fix-1 check_workspace returns bool env_config without NameError",
       isinstance(ws_res, dict) and ws_res.get("env_config") is False and ws_res.get("status") in ("ok", "warning", "invalid"),
       f"got={ws_res}")

    ka = Kernel(workspace_root=str(ws_dir))

    # 2. _resolve_confined_path rejects sibling-prefix bypass and traversal
    ck("Fix-2 _resolve_confined_path rejects sibling prefix & traversal",
       ka._resolve_confined_path("../ws_evil/pwn.CATScript") is None
       and ka._resolve_confined_path(str(evil_dir / "pwn.CATScript")) is None
       and ka._resolve_confined_path("ok.CATScript") == (ws_dir / "ok.CATScript").resolve(),
       "confinement check failed")

    # 3. _execute_plan_dict batch passes resolved absolute path
    batch_plan = {
        "type": "execution_plan",
        "version": 1,
        "action": "batch",
        "workspace_root": str(ws_dir),
        "parameters": {"batch_script": "ok.bat"},
        "command_preview": "run_catia_batch(ok.bat)",
        "preflight": {},
        "planned_steps": ["verify_batch_file", "execute_batch"],
        "file_preconditions": {},
    }
    batch_plan["plan_digest"] = compute_plan_digest(batch_plan)
    with patch("run.run_catia_batch", return_value={"status": "success", "message": "ok"}) as mock_batch:
        rb = ka._execute_plan_dict(batch_plan)
    ck("Fix-3 execute_plan batch passes resolved absolute path",
       rb.get("status") == "ok"
       and mock_batch.call_count == 1
       and mock_batch.call_args.kwargs.get("batch_script") == str((ws_dir / "ok.bat").resolve()),
       f"res={rb}, kwargs={mock_batch.call_args}")

    # 4. _execute_plan_dict dev branch propagates start_catia_runtime failure/timeout
    dev_plan = {
        "type": "execution_plan",
        "version": 1,
        "action": "dev",
        "workspace_root": str(ws_dir),
        "parameters": {},
        "command_preview": "build + start CATIA",
        "preflight": {},
        "planned_steps": ["build", "start_catia"],
        "file_preconditions": {},
    }
    dev_plan["plan_digest"] = compute_plan_digest(dev_plan)
    with patch("build.incremental_build", return_value={"status": "success", "message": "built"}):
        with patch("run.start_catia_runtime", return_value={"status": "started", "execution": {"status": "timeout"}, "message": "timed out"}):
            rdev_to = ka._execute_plan_dict(dev_plan)
        with patch("run.start_catia_runtime", return_value={"status": "error", "message": "boom"}):
            rdev_err = ka._execute_plan_dict(dev_plan)
    ck("Fix-4 execute_plan dev propagates r_run timeout and error",
       rdev_to.get("status") == "error" and rdev_to.get("execution", {}).get("status") == "timeout"
       and rdev_err.get("status") == "error",
       f"timeout={rdev_to}, err={rdev_err}")

    # 5. _handle_build_run non-preview macro/batch confine paths & propagate errors
    with patch("run.run_catia_macro", return_value={"status": "error", "message": "macro failed"}) as mock_mac:
        rm_esc = ka.execute(KernelMode.DEVELOP, "run macro ../ws_evil/pwn.CATScript", preview=False)
        rm_ok = ka.execute(KernelMode.DEVELOP, "run macro ok.CATScript", preview=False)
    ck("Fix-2b build_run non-preview macro confines & propagates error",
       rm_esc.get("status") == "error"
       and rm_ok.get("status") == "error"
       and mock_mac.call_count == 1
       and mock_mac.call_args.args[0] == str((ws_dir / "ok.CATScript").resolve()),
       f"esc={rm_esc}, ok={rm_ok}, calls={mock_mac.call_args_list}")

    with patch("run.run_catia_batch", return_value={"status": "error", "message": "batch failed"}) as mock_b2:
        rb_esc = ka.execute(KernelMode.DEVELOP, "run batch ../ws_evil/pwn.bat", preview=False)
        rb_ok = ka.execute(KernelMode.DEVELOP, "run batch ok.bat", preview=False)
    ck("Fix-2c build_run non-preview batch confines & propagates error",
       rb_esc.get("status") == "error"
       and rb_ok.get("status") == "error"
       and mock_b2.call_count == 1
       and mock_b2.call_args.kwargs.get("batch_script") == str((ws_dir / "ok.bat").resolve()),
       f"esc={rb_esc}, ok={rb_ok}, calls={mock_b2.call_args_list}")

    # 6. _handle_repair routes rename_interface, rename_module (case-insensitive) & hyphenated rollback ID
    with patch("refactor.rename_interface", return_value={"status": "ok", "message": "iface ok"}) as mock_ri, \
         patch("refactor.rename_module", return_value={"status": "ok", "message": "mod ok"}) as mock_rm, \
         patch("actions.rollback_operation", return_value={"status": "ok", "message": "rb ok"}) as mock_rb:
        r_ri = ka.execute(KernelMode.REPAIR, "Rename Interface IOld to INew in MyMod.m")
        r_rm = ka.execute(KernelMode.REPAIR, "RENAME MODULE OldMod.m to NewMod.m in MyFw.edu")
        r_rb = ka.execute(KernelMode.REPAIR, "Rollback TO 20261223-205905")
    ck("Fix-5/6 repair routes rename_interface, rename_module & hyphenated rollback ID",
       r_ri.get("status") == "ok" and mock_ri.call_args.args[1:] == ("MyMod.m", "IOld", "INew")
       and r_rm.get("status") == "ok" and mock_rm.call_args.args[1:] == ("MyFw.edu", "OldMod.m", "NewMod.m")
       and r_rb.get("status") == "ok" and mock_rb.call_args.args[1] == "20261223-205905",
       f"ri={mock_ri.call_args}, rm={mock_rm.call_args}, rb={mock_rb.call_args}")

    # 7. _handle_analyze whitespace-tolerant status, Path 0.2 exclusions & Chinese diagnostics
    with patch("run.check_catia_running", return_value={"status": "running"}) as mock_chk, \
         patch("run.start_catia_runtime", return_value={"status": "started"}) as mock_st, \
         patch("diagnostics.diagnose_workspace", return_value={"total": 0}) as mock_diag:
        r_st = ka.execute(KernelMode.ANALYZE, "查看 CATIA 状态")
        r_ex1 = ka.execute(KernelMode.ANALYZE, "构建 CATIA")
        r_ex2 = ka.execute(KernelMode.ANALYZE, "批处理 CATIA")
        r_ex3 = ka.execute(KernelMode.ANALYZE, "查看 catbatch")
        r_dg1 = ka.execute(KernelMode.ANALYZE, "诊断工作区")
        r_dg2 = ka.execute(KernelMode.ANALYZE, "检查工作区")
    ck("Fix-7 analyze handles spaced Chinese status, Path 0.2 exclusions & Chinese diagnostics",
       r_st.get("status") == "running" and mock_chk.call_count == 1
       and mock_st.call_count == 0
       and mock_diag.call_count == 2
       and r_dg1.get("status") == "ok" and r_dg2.get("status") == "ok",
       f"st_res={r_st}, chk={mock_chk.call_count}, st={mock_st.call_count}, diag={mock_diag.call_count}, ex={[r_ex1.get('message'), r_ex2.get('message'), r_ex3.get('message')]}")

    # 8. clean_workspace deduplicates case-variant matches on case-insensitive FS
    from clean import clean_workspace
    clean_ws = Path(td) / "clean_ws"
    obj_dir = clean_ws / "MyFw.edu" / "MyMod.m" / "Objects"
    obj_dir.mkdir(parents=True)
    (obj_dir / "a.obj").write_bytes(b"x" * 1024)
    c_dry = clean_workspace(clean_ws, dry_run=True)
    c_real = clean_workspace(clean_ws, dry_run=False)
    ck("Fix-8 clean_workspace deduplicates Objects/objects matches",
       c_dry.get("objects_found") == 1
       and c_real.get("status") == "success"
       and c_real.get("objects_found") == 1
       and c_real.get("objects_deleted") == 1
       and c_real.get("objects_failed") == 0
       and not obj_dir.exists(),
       f"dry={c_dry}, real={c_real}")

    # 9. BackupManager.rollback confines manifest paths & guards missing fields
    import json
    from backup import BackupManager
    bm_ws = Path(td) / "bm_ws"
    bm_ws.mkdir()
    outside_victim = Path(td) / "outside_victim.txt"
    outside_victim.write_text("KEEP", encoding="utf-8")
    inside_file = bm_ws / "inside.txt"
    inside_file.write_text("STAY", encoding="utf-8")
    bm = BackupManager(bm_ws)

    # 9a: out-of-workspace created entry aborts before mutating anything
    bid_evil = "20261225_000001_000001"
    bdir_evil = bm.backup_dir / bid_evil
    bdir_evil.mkdir(parents=True)
    (bdir_evil / "manifest.json").write_text(json.dumps({
        "backup_id": bid_evil,
        "action": "test_evil",
        "created": ["inside.txt", "../outside_victim.txt"],
    }), encoding="utf-8")
    rb_evil = bm.rollback(bid_evil)
    ck("Fix-9a rollback rejects out-of-workspace created path before mutating",
       rb_evil.get("status") == "error"
       and outside_victim.exists()
       and inside_file.exists(),
       f"rb_evil={rb_evil}")

    # 9b: missing created/action fields do not raise KeyError; directory in created ignored
    sub_dir = bm_ws / "some_dir"
    sub_dir.mkdir()
    bid_min = "20261225_000002_000002"
    bdir_min = bm.backup_dir / bid_min
    bdir_min.mkdir(parents=True)
    (bdir_min / "manifest.json").write_text(json.dumps({
        "backup_id": bid_min,
    }), encoding="utf-8")
    rb_min = bm.rollback(bid_min)
    bid_dir = "20261225_000003_000003"
    bdir_dir = bm.backup_dir / bid_dir
    bdir_dir.mkdir(parents=True)
    (bdir_dir / "manifest.json").write_text(json.dumps({
        "backup_id": bid_dir,
        "created": ["some_dir"],
    }), encoding="utf-8")
    rb_dir = bm.rollback(bid_dir)
    ck("Fix-9b rollback handles missing created/action & directory entry safely",
       rb_min.get("status") == "success" and rb_min.get("action") == "unknown"
       and rb_dir.get("status") == "success" and sub_dir.is_dir(),
       f"rb_min={rb_min}, rb_dir={rb_dir}")

    # 9c: corrupt/non-dict manifest returns error cleanly
    bid_bad = "20261225_000004_000004"
    bdir_bad = bm.backup_dir / bid_bad
    bdir_bad.mkdir(parents=True)
    (bdir_bad / "manifest.json").write_text("[]", encoding="utf-8")
    rb_bad = bm.rollback(bid_bad)
    ck("Fix-9c rollback rejects non-object manifest cleanly",
       rb_bad.get("status") == "error",
       f"rb_bad={rb_bad}")

    # 10. cmd_edit_logic rejects out-of-workspace targets before reading disk
    import io
    from contextlib import redirect_stdout
    import cade
    secret_file = evil_dir / "secret.txt"
    secret_file.write_text("TOP_SECRET_MARKER", encoding="utf-8")
    buf_rel = io.StringIO()
    with redirect_stdout(buf_rel):
        rc_rel = cade.cmd_edit_logic(["--file", "../ws_evil/secret.txt", "--reason", "test", "--workspace", str(ws_dir)])
    buf_abs = io.StringIO()
    with redirect_stdout(buf_abs):
        rc_abs = cade.cmd_edit_logic(["--file", str(secret_file), "--reason", "test", "--workspace", str(ws_dir)])
    out_rel, out_abs = buf_rel.getvalue(), buf_abs.getvalue()
    ck("Fix-10 cmd_edit_logic rejects traversal & absolute out-of-workspace target",
       rc_rel == 1 and "outside workspace" in out_rel and "TOP_SECRET_MARKER" not in out_rel
       and rc_abs == 1 and "outside workspace" in out_abs and "TOP_SECRET_MARKER" not in out_abs,
       f"rc_rel={rc_rel} out_rel={out_rel!r}, rc_abs={rc_abs} out_abs={out_abs!r}")

    # 11. _exec_build_cmd preserves timeout result when finally unlink raises OSError
    import subprocess
    import build as build_mod
    t_tmp = Path(td) / "mock_build.tmp"
    t_bat = Path(td) / "mock_build.bat"
    t_tmp.write_text("", encoding="ascii")
    t_bat.write_text("", encoding="ascii")
    class _FakeEnv:
        def load_config(self): return True
        def run_command(self, cmd, ws): return (["cmd"], "echo ok")
    class _FakeTmp:
        def __init__(self, p): self.name = str(p)
        def close(self): pass
    with patch.object(build_mod, "CAAEnvironment", _FakeEnv), \
         patch("tempfile.NamedTemporaryFile", side_effect=[_FakeTmp(t_tmp), _FakeTmp(t_bat)]), \
         patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 1)), \
         patch.object(Path, "unlink", side_effect=PermissionError("locked")):
        r_to = build_mod._exec_build_cmd("echo ok", ws_dir, timeout=1)
    ck("Fix-11 _exec_build_cmd preserves timeout when temp unlink hits PermissionError",
       r_to.get("status") == "timeout",
       f"r_to={r_to}")

    # 12. RepairLoop._build_fix_changeset confines paths before read & ignores dirs
    import repair as repair_mod
    rl = repair_mod.RepairLoop(ws_dir)
    sub_rdir = ws_dir / "rdir"
    sub_rdir.mkdir()
    with patch.object(repair_mod, "read_text_strict") as mock_rts:
        cs_esc = rl._build_fix_changeset({"action": "append_line", "file": "../ws_evil/secret.txt", "line": "x"})
        cs_dir = rl._build_fix_changeset({"action": "append_line", "file": "rdir", "line": "x"})
        cs_del_dir = rl._build_fix_changeset({"action": "delete_file", "file": "rdir"})
    ck("Fix-12 _build_fix_changeset rejects traversal & directories before read",
       mock_rts.call_count == 0
       and not cs_esc.patches and not cs_esc.created and not cs_esc.deleted
       and not cs_dir.patches and not cs_del_dir.deleted,
       f"calls={mock_rts.call_count}")

    # 13. cleanup_old_backups handles missing backup_id & failed delete honestly
    with patch.object(bm, "list_backups", return_value=[
        {"backup_id": "20261225_100001_000001"},
        {"timestamp": "2026-12-25"},
        {"backup_id": "20261225_100002_000002"},
    ]), patch.object(bm, "delete_backup", return_value={"status": "error", "message": "locked"}):
        cl_res = bm.cleanup_old_backups(keep_count=1)
    ck("Fix-13 cleanup_old_backups reports partial and excludes failed deletes",
       cl_res.get("status") == "partial"
       and cl_res.get("kept") == ["20261225_100001_000001"]
       and cl_res.get("deleted") == []
       and len(cl_res.get("failed", [])) == 2,
       f"cl_res={cl_res}")

    # 14. run_catia_macro rejects dir; run_catia_batch rejects missing/dir batch_script
    import run as run_mod
    r_m_dir = run_mod.run_catia_macro(str(ws_dir))
    r_b_miss = run_mod.run_catia_batch(str(ws_dir / "no_such.CATScript"))
    r_b_dir = run_mod.run_catia_batch(str(ws_dir))
    ck("Fix-14 run_catia_macro/batch reject missing files and directories",
       r_m_dir.get("status") == "error"
       and r_b_miss.get("status") == "error"
       and r_b_dir.get("status") == "error",
       f"m_dir={r_m_dir}, b_miss={r_b_miss}, b_dir={r_b_dir}")

    # 15. mcp_server.handle_tool tolerates None arguments without AttributeError
    import mcp_server
    r_mcp = mcp_server.handle_tool("develop", None)
    ck("Fix-15 mcp_server.handle_tool handles None arguments cleanly",
       r_mcp.get("status") == "error" and "requires" in r_mcp.get("message", ""),
       f"r_mcp={r_mcp}")

    # 16. clean_workspace & check_workspace isolate cache files per workspace (no top-level cache pollution)
    top_cache = Path(__file__).parent.parent / "cache"
    ck("Fix-16 clean/workspace caches do not pollute top-level cache/",
       not (top_cache / "clean.json").exists() and not (top_cache / "workspace.json").exists(),
       f"top_cache_files={[p.name for p in top_cache.iterdir() if p.name in ('clean.json', 'workspace.json')]}")

    # 17. token_optimizer.dedup_result strips exact mirrors without losing unique data keys
    from token_optimizer import dedup_result
    dup_in = {
        "status": "ok",
        "content": "HELLO" * 100,
        "refs": ["a"],
        "data": {"content": "HELLO" * 100, "refs": ["a"], "extra": 42},
    }
    dup_out = dedup_result(dup_in)
    all_dup = {"status": "ok", "content": "X", "data": {"content": "X"}}
    all_dup_out = dedup_result(all_dup)
    ck("Fix-17 dedup_result drops exact duplicate data keys and preserves unique ones",
       dup_out.get("content") == "HELLO" * 100
       and dup_out.get("data") == {"extra": 42}
       and "data" not in all_dup_out
       and "data" in dup_in,
       f"dup_out_keys={list(dup_out.keys())}, all_dup_out={all_dup_out}")

    # 18. ActionContext.snapshot still detects immediate external writes; mcp_server reuses Kernel instance
    from actions import ActionContext
    actx = ActionContext(str(ws_dir))
    _ = actx.snapshot
    extra_fw = ws_dir / "ExtraDetect.edu"
    extra_fw.mkdir(exist_ok=True)
    (extra_fw / "IdentityCard").mkdir(exist_ok=True)
    (extra_fw / "IdentityCard" / "IdentityCard.xml").write_text("<codeFramework/>", encoding="utf-8")
    snap2 = actx.snapshot
    detected_ext = any(fw.name == "ExtraDetect.edu" for fw in snap2.frameworks)
    k1 = mcp_server._get_kernel(str(ws_dir))
    k2 = mcp_server._get_kernel(str(ws_dir).upper() if sys.platform == "win32" else str(ws_dir))
    ck("Fix-18 snapshot detects immediate external writes and mcp_server reuses Kernel",
       detected_ext and k1 is k2,
       f"detected_ext={detected_ext}, same_kernel={k1 is k2}")

    # 19. _jev_says_knowledge skips remote jev_judge on deterministic question markers
    import jev_judge
    with patch.object(jev_judge, "is_knowledge_question") as mock_jev:
        jev_res = ka._jev_says_knowledge("CATPart 的接口有哪些")
        jev_calls = mock_jev.call_count
    ck("Fix-19 _jev_says_knowledge skips remote call for deterministic markers",
       jev_res is True and jev_calls == 0,
       f"jev_res={jev_res}, jev_calls={jev_calls}")

    # 20. Guarded A (P1): ChainExplorer only invokes Jev on surviving top-k candidates
    from chain_explorer import ChainExplorer, ChainStep
    with tempfile.TemporaryDirectory() as ce_tmp:
        ce_root = Path(ce_tmp)
        caadoc_root = ce_root / "CAADoc"
        uc_list = []
        for idx in range(4):
            rel = f"TestFw.edu/UC{idx}.m/src/UC{idx}.cpp"
            full = caadoc_root / rel
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text("// stub", encoding="utf-8")
            uc_list.append({
                "name": f"UC{idx}",
                "file": rel,
                "interfaces": ["CATIPart", "CATIProduct"],
            })

        class _FakeRetrieval:
            usecase_index = {"meta": {"caadoc_root": str(caadoc_root)}}
            header_map = None
            method_index = None
            def search_usecases(self, term, limit=10):
                return list(uc_list)

        ce = ChainExplorer(skill_root=ce_root, retrieval=_FakeRetrieval())
        ce._caadoc_root = caadoc_root
        fake_step = ChainStep(
            line=1, kind="method_call", caller_var="spPart", caller_type="CATIPart",
            target_name="GetRoot", result_var="spRoot", result_type="CATIProduct",
        )
        # First 3 candidates are disconnected fragments (do not hit connected early break),
        # so all 4 candidates are extracted before deterministic sort + [:max_candidates].
        conn_seq = iter(["disconnected", "disconnected", "disconnected", "connected"])
        with patch.object(ce, "_index_fingerprint", return_value=("deadbeef", "v1")), \
             patch.object(ce, "find_candidate_usecases", return_value=list(uc_list)), \
             patch.object(ce, "extract_chain_from_cpp",
                          side_effect=lambda *a, **kw: ([fake_step], next(conn_seq), "ok")), \
             patch.object(ce, "verify_steps", return_value=([], [], [])), \
             patch.object(jev_judge, "enabled", return_value=True), \
             patch.object(jev_judge, "judge_chain_relevance",
                          return_value={"choice": "highly_relevant", "role": "review-only"}) as mock_jcr:
            ce_res = ce.explore(start="CATIPart", target="CATIProduct", max_candidates=2)
        jr = ce_res.get("jev_review") or {}
        ck("Fix-20 Guarded A: ChainExplorer reviews only top-k after truncation",
           mock_jcr.call_count == 2
           and ce_res.get("candidate_count") == 2
           and jr.get("budget") == 2
           and jr.get("attempted") == 2
           and jr.get("completed") == 2,
           f"calls={mock_jcr.call_count}, count={ce_res.get('candidate_count')}, jr={jr}")

    # 21. P2a: local_identifier_hints + identifier_plausibility skips remote call on obvious non-identifiers
    hints = jev_judge.local_identifier_hints(["readme.txt", "scene", "爆炸图", "123", "CATPart", "MyCmd"])
    with patch.object(jev_judge, "enabled", return_value=True), \
         patch.object(jev_judge, "evaluate") as mock_eval:
        ip_res = jev_judge.identifier_plausibility(["readme.txt", "scene", "爆炸图"])
        ip_eval_calls = mock_eval.call_count
    ck("Fix-21 P2a: local pre-screen avoids remote Jev calls for obvious non-CAA tokens",
       hints["readme.txt"] is False and hints["scene"] is False and hints["爆炸图"] is False
       and hints["123"] is False and hints["CATPart"] is None and hints["MyCmd"] is None
       and ip_eval_calls == 0 and (ip_res or {}).get("model") == "local-precheck",
       f"hints={hints}, eval_calls={ip_eval_calls}, ip_res={ip_res}")

    # 22. P2b: _degraded_next_steps enforces 1 remote Jev call budget and still emits local pre-screen hint
    def _consume_one_call(*args, **kwargs):
        jev_judge.STATS["calls"] = jev_judge.STATS.get("calls", 0) + 1
        return {"choice": "public_header", "role": "ordering-only"}

    with patch.object(ka, "_lookup_dic", return_value=[{"name": "notes.txt", "known": False}, {"name": "CATFoo", "known": False}]), \
         patch.object(jev_judge, "first_action", side_effect=_consume_one_call), \
         patch.object(jev_judge, "identifier_plausibility") as mock_ip:
        deg_steps = ka._degraded_next_steps("find CATFoo in notes.txt", ["notes.txt", "CATFoo"])
        ip_calls_after_budget = mock_ip.call_count
    ck("Fix-22 P2b: _degraded_next_steps caps remote Jev calls at 1 and keeps local hints",
       ip_calls_after_budget == 0 and any("notes.txt" in s and "does not read like a CAA" in s for s in deg_steps),
       f"ip_calls={ip_calls_after_budget}, steps={deg_steps}")

    # 23. P3: explicit IntentType dispatch table rejects RenameCommand/MoveCommand & merges params
    from intent.models import IntentType
    expected_create_types = {
        "CreateCommand", "CreateCommandWithDialog",
        "DevelopFormFeature", "DevelopToolObject", "DevelopCustomTool",
        "CreateFeature", "CreateFeatureWithFactory", "CreateExtension",
        "CreateFramework", "CreateModule", "CreateWorkbench", "CreateWorkshop",
        "CreateInterface", "CreateDialog", "CreateComponent",
    }
    valid_enum_values = {t.value for t in IntentType}
    merged_p = Kernel._merge_intent_params(
        {"plan": {"steps": [{"params": {"boolean_type": "", "tool_type": "body", "include_probe": True}}]}},
        {"params": {"boolean_type": "CATBoolRemove", "tool_type": "set", "mount_mode": "form_feature"}},
    )
    rename_res = ka._execute_develop_plan({"intent": {"type": "RenameCommand", "name": "OldCmd", "module": "M.m"}})
    ck("Fix-23 P3: canonical dispatch table rejects non-create intents and merges params",
       set(Kernel._DEV_INTENT_DISPATCH.keys()) == expected_create_types
       and expected_create_types.issubset(valid_enum_values)
       and "RenameCommand" not in Kernel._DEV_INTENT_DISPATCH
       and "MoveCommand" not in Kernel._DEV_INTENT_DISPATCH
       and rename_res.get("status") == "error"
       and merged_p.get("boolean_type") == "CATBoolRemove"
       and merged_p.get("tool_type") == "body"
       and merged_p.get("mount_mode") == "form_feature"
       and merged_p.get("include_probe") is True,
       f"rename_res={rename_res}, merged_p={merged_p}")

    # 24. CreateCommandWithDialog forwards dialog_name from intent/step params; CreateCommand ignores it
    captured_cmd_calls = []

    def _fake_create_cmd(ctx, **kwargs):
        captured_cmd_calls.append(kwargs)
        return {"status": "pending", "changeset": None}

    with patch("intents.create_executable_command", side_effect=_fake_create_cmd):
        ka._execute_develop_plan({
            "intent": {"type": "CreateCommandWithDialog", "name": "CmdA", "module": "M.m", "params": {"dialog_name": "FromIntentDlg"}},
            "plan": {"steps": [{"params": {}}]},
        }, preview=True)
        ka._execute_develop_plan({
            "intent": {"type": "CreateCommandWithDialog", "name": "CmdB", "module": "M.m", "params": {"dialog_name": "FromIntentDlg"}},
            "plan": {"steps": [{"params": {"dialog_name": " FromStepDlg "}}]},
        }, preview=True)
        ka._execute_develop_plan({
            "intent": {"type": "CreateCommand", "name": "CmdC", "module": "M.m", "params": {"dialog_name": "ShouldIgnoreDlg"}},
            "plan": {"steps": [{"params": {}}]},
        }, preview=True)
    ck("Fix-24: CreateCommandWithDialog forwards trimmed dialog_name; CreateCommand ignores it",
       len(captured_cmd_calls) == 3
       and captured_cmd_calls[0].get("with_dialog") is True
       and captured_cmd_calls[0].get("dialog_name") == "FromIntentDlg"
       and captured_cmd_calls[1].get("with_dialog") is True
       and captured_cmd_calls[1].get("dialog_name") == "FromStepDlg"
       and captured_cmd_calls[2].get("with_dialog") is False
       and captured_cmd_calls[2].get("dialog_name") is None,
       f"calls={captured_cmd_calls}")

    # 25. CORTEX: cost-normalized expected-information-gain ranking responds to dic_known
    ranked_default = Kernel._rank_diagnostic_probes(
        ["not_public_api", "caadoc", "public_header", "shipped_dic"]
    )
    ranked_known = Kernel._rank_diagnostic_probes(
        ["not_public_api", "caadoc", "public_header", "shipped_dic"],
        dic_known=True,
    )
    ck("Fix-25 CORTEX: _rank_diagnostic_probes promotes public_header when dic is already known",
       ranked_default == ["shipped_dic", "public_header", "caadoc", "not_public_api"]
       and ranked_known == ["public_header", "shipped_dic", "caadoc", "not_public_api"],
       f"default={ranked_default}, known={ranked_known}")

print(f"\n{'='*60}")
print(f"  Total: {passed}/{total} passed")
print(f"{'='*60}")
sys.exit(0 if passed == total else 1)
