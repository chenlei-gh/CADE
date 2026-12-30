#!/usr/bin/env python3
"""
Kernel Edge Case & Boundary Tests (L8)
========================================
Tests Kernel resilience: null inputs, malformed requests, error paths,
concurrency, state transitions, and policy enforcement.

Run: python test_kernel_edge_cases.py
"""

import shutil
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from kernel import Kernel, KernelMode, KernelResult, KernelState, POLICIES

total = passed = 0


def check(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    s = "PASS" if ok else "FAIL"
    print(f"  [{s}] {label}" + (f" — {detail}" if detail else ""))


def make_ws():
    ws = Path(tempfile.mkdtemp(prefix="cade_edge_"))
    fw = ws / "TestFW.edu"
    fw.mkdir(parents=True)
    (fw / "IdentityCard.h").write_text("// IC\n", encoding="utf-8")
    mod = fw / "TestModule.m"
    mod.mkdir()
    (mod / "src").mkdir()
    (mod / "LocalInterfaces").mkdir()
    (mod / "PublicInterfaces").mkdir()
    (mod / "Imakefile.mk").write_text(
        "SOURCES =\nLINK_WITH =\nBUILT_OBJECT_TYPE = SHARED_LIBRARY\n",
        encoding="utf-8",
    )
    return ws


# ═══════════════════════════════════════════════════════════════
# 1. Null / Empty Inputs
# ═══════════════════════════════════════════════════════════════
print("=" * 70)
print("  1. Null / Empty / Whitespace Inputs")
print("=" * 70)

k = Kernel()

for mode in [KernelMode.DEVELOP, KernelMode.ANALYZE, KernelMode.REPAIR]:
    r = k.execute(mode, "")
    check(f"{mode.value}: empty → error", r["status"] == "error", r.get("message", ""))

    r = k.execute(mode, "   ")
    check(f"{mode.value}: whitespace → error", r["status"] == "error")

    r = k.execute(mode, None)
    check(f"{mode.value}: None → error", r["status"] == "error")

# ═══════════════════════════════════════════════════════════════
# 2. Special Characters & Edge Strings
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  2. Special Characters & Edge Strings")
print("=" * 70)

special_requests = [
    "!@#$%^&*()",
    "../../../etc/passwd",
    "cmd && rm -rf /",
    "a" * 500,  # Very long
    "create command \x00\x01\x02",  # Control chars
    "中文混合English混合123",
    "\n\t\r",
]

for req in special_requests:
    r = k.execute(KernelMode.DEVELOP, req)
    # Must not crash — any status is acceptable except unhandled exception
    check(f"special: {req[:30]}... → no crash", "status" in r, r.get("status", "CRASH"))

# ═══════════════════════════════════════════════════════════════
# 3. Non-Existent Workspace
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  3. Non-Existent Workspace")
print("=" * 70)

k_bad = Kernel(workspace_root="Z:/nonexistent/path/12345")

for mode in [KernelMode.DEVELOP, KernelMode.ANALYZE, KernelMode.REPAIR]:
    r = k_bad.execute(mode, "some request")
    check(f"{mode.value}: bad workspace → no crash", "status" in r)
    check(f"{mode.value}: returns dict", isinstance(r, dict))

# ═══════════════════════════════════════════════════════════════
# 4. State Machine Transitions
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  4. State Machine Transitions")
print("=" * 70)

ws = make_ws()
k = Kernel(workspace_root=str(ws))

# Initial state
check("initial: IDLE", k._state == KernelState.IDLE)

# Develop → CLARIFYING → PLANNING → GENERATING → COMPLETED
r = k.execute(KernelMode.DEVELOP, "create command TestCmd in TestModule.m TestFW.edu")
check("develop: ends COMPLETED or FAILED", k._state in (KernelState.COMPLETED, KernelState.FAILED),
      k._state.value)

# Analyze → PLANNING → COMPLETED
k2 = Kernel(workspace_root=str(ws))
r = k2.execute(KernelMode.ANALYZE, "list modules")
check("analyze: ends COMPLETED", k2._state in (KernelState.COMPLETED, KernelState.FAILED),
      k2._state.value)

# Repair → REPAIRING → COMPLETED
k3 = Kernel(workspace_root=str(ws))
r = k3.execute(KernelMode.REPAIR, "fix dictionary issues")
check("repair: ends COMPLETED or FAILED", k3._state in (KernelState.COMPLETED, KernelState.FAILED),
      k3._state.value)

shutil.rmtree(ws, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# 5. ModePolicy Enforcement
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  5. ModePolicy Enforcement")
print("=" * 70)

# DEVELOP policy
dp = POLICIES[KernelMode.DEVELOP]
check("DEVELOP: read_only=False", dp.READ_ONLY is False)
check("DEVELOP: needs_preview=True", dp.NEEDS_PREVIEW is True)
check("DEVELOP: needs_confirm=False", dp.NEEDS_CONFIRM is False)
check("DEVELOP: needs_rollback=True", dp.NEEDS_ROLLBACK is True)
check("DEVELOP: auto_apply=True", dp.AUTO_APPLY is True)

# ANALYZE policy
ap = POLICIES[KernelMode.ANALYZE]
check("ANALYZE: read_only=True", ap.READ_ONLY is True)
check("ANALYZE: needs_preview=False", ap.NEEDS_PREVIEW is False)
check("ANALYZE: auto_apply=True", ap.AUTO_APPLY is True)

# REPAIR policy
rp = POLICIES[KernelMode.REPAIR]
check("REPAIR: read_only=False", rp.READ_ONLY is False)
check("REPAIR: needs_rollback=True", rp.NEEDS_ROLLBACK is True)
check("REPAIR: auto_apply=True", rp.AUTO_APPLY is True)

# ═══════════════════════════════════════════════════════════════
# 6. KernelResult Edge Cases
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  6. KernelResult Edge Cases")
print("=" * 70)

# Standard result
kr = KernelResult(status="ok", mode="develop", message="Done")
d = kr.to_dict()
check("to_dict: has status", "status" in d)
check("to_dict: has mode", "mode" in d)
check("to_dict: has message", "message" in d)
check("to_dict: no empty state", "state" not in d)  # state="" → stripped

# Result with state
kr2 = KernelResult(status="ok", mode="develop", state="completed", message="Done")
d2 = kr2.to_dict()
check("to_dict: with state", "state" in d2)

# Result with data
kr3 = KernelResult(status="ok", mode="develop", message="Done",
                   data={"count": 5, "items": ["a", "b"]})
d3 = kr3.to_dict()
check("to_dict: data count", d3.get("count") == 5)
check("to_dict: data items", "items" in d3)

# Empty data stripped
kr4 = KernelResult(status="ok", mode="develop", message="Done",
                   data={"empty_key": "", "none_key": None})
d4 = kr4.to_dict()
check("to_dict: empty values stripped", "empty_key" not in d4)
check("to_dict: None values stripped", "none_key" not in d4)

# ═══════════════════════════════════════════════════════════════
# 7. Rapid Sequential Execution (No Leaks)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  7. Rapid Sequential Execution")
print("=" * 70)

ws2 = make_ws()
k_seq = Kernel(workspace_root=str(ws2))

for i in range(20):
    r = k_seq.execute(KernelMode.ANALYZE, "what is CATIProduct")
    check(f"seq[{i}]: no crash", "status" in r)

shutil.rmtree(ws2, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# 8. INTENT_TYPE Coverage
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  8. Intent Type Detection Coverage")
print("=" * 70)

intent_tests = [
    ("create command ExportBOM", "CreateCommand"),
    ("create a dialog", "CreateDialog"),
    ("create dialog MyDlg in MyModule.m", "CreateDialog"),
    ("create command MyCmd with dialog", "CreateCommandWithDialog"),
    ("create command MyCmd with a dialog", "CreateCommandWithDialog"),
    ("create feature MyFeat", "CreateFeature"),
    ("make extension MyExt", "CreateExtension"),
    ("create interface IMyIntf", "CreateInterface"),
    ("generate workbench MyWb", "CreateWorkbench"),
    ("create module MyMod", "CreateModule"),
    ("create framework MyFw", "CreateFramework"),
    ("create component MyComp", "CreateComponent"),
    ("创建对话框 MyDlg", "CreateDialog"),
    ("创建命令 MyCmd 带对话框", "CreateCommandWithDialog"),
    ("创建组件 MyComp", "CreateComponent"),
]

for req, expected in intent_tests:
    detected = k._detect_intent_type(req.lower())
    check(f"intent: {req[:30]}", detected == expected, f"got {detected}")

# ═══════════════════════════════════════════════════════════════
# 9. Entity Extraction
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  9. Entity Extraction")
print("=" * 70)

extract_tests = [
    ("create command MyCmd in MyModule.m", ("MyCmd", "MyModule.m", None)),
    ("create dialog MyDlg in MyModule.m", ("MyDlg", "MyModule.m", None)),
    ("make feature TestFeat in TestMod.m framework TestFW.edu",
     ("TestFeat", "TestMod.m", "TestFW.edu")),
    ("generate workbench CalcWb", ("CalcWb", None, None)),
]

for req, (exp_name, exp_mod, exp_fw) in extract_tests:
    name, mod, fw = k._extract_entities(req)
    check(f"extract name: {req[:30]}", name == exp_name, f"got {name}")
    check(f"extract mod: {req[:30]}", mod == exp_mod, f"got {mod}")
    check(f"extract fw: {req[:30]}", fw == exp_fw, f"got {fw}")

# ═══════════════════════════════════════════════════════════════
# 10. Knowledge Query Detection
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  10. Knowledge Query Detection")
print("=" * 70)

kq_true = [
    "how to create a fillet",
    "what is CATIProduct",
    "how does undo work",
    "explain the update mechanism",
    "describe CATISpecObject",
    "implement a dialog with list",
]
kq_false = [
    "create command MyCmd",
    "list modules",
    "diagnose workspace",
    "build the project",
]

for req in kq_true:
    check(f"is_knowledge: {req[:35]}", k._is_knowledge_query(req))

for req in kq_false:
    check(f"not_knowledge: {req[:30]}", not k._is_knowledge_query(req))

# ═══════════════════════════════════════════════════════════════
# 11. Build/Run Routing
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  11. Build/Run Routing")
print("=" * 70)

ws3 = make_ws()
k_br = Kernel(workspace_root=str(ws3))

# These should be detected as build/run operations (not crash)
br_requests = [
    "build the workspace",
    "full build",
    "clean build",
    "start catia",
    "stop catia",
    "runtime view",
]

from unittest.mock import patch as _mock_patch

_mock_ok = {"status": "ok", "message": "mocked"}
with (
    _mock_patch("build.incremental_build", return_value=_mock_ok) as _m_inc,
    _mock_patch("build.full_build", return_value=_mock_ok) as _m_full,
    _mock_patch("build.clean_build", return_value=_mock_ok) as _m_clean,
    _mock_patch("build.build_with_threads", return_value=_mock_ok),
    _mock_patch("build.create_runtime_view", return_value=_mock_ok) as _m_rv,
    _mock_patch("build.setup_prerequisite_path", return_value=_mock_ok),
    _mock_patch("run.start_catia_runtime", return_value=_mock_ok) as _m_start,
    _mock_patch("run.stop_catia", return_value=_mock_ok) as _m_stop,
    _mock_patch("run.check_catia_running", return_value=_mock_ok),
    _mock_patch("run.run_catia_macro", return_value=_mock_ok),
    _mock_patch("run.run_catia_batch", return_value=_mock_ok),
):
    for req in br_requests:
        result = k_br._handle_build_run(req)
        if result is not None:
            check(f"build_run: {req[:20]} → routed", "status" in result, result.get("status", "?"))
        else:
            check(f"build_run: {req[:20]} → None (fine)", True)
    check("build_run mock: incremental_build called", _m_inc.call_count == 1, _m_inc.call_count)
    check("build_run mock: full_build called", _m_full.call_count == 1, _m_full.call_count)
    check("build_run mock: clean_build called", _m_clean.call_count == 1, _m_clean.call_count)
    check("build_run mock: create_runtime_view called", _m_rv.call_count == 1, _m_rv.call_count)
    check("build_run mock: start_catia_runtime called", _m_start.call_count == 1, _m_start.call_count)
    check("build_run mock: stop_catia called", _m_stop.call_count == 1, _m_stop.call_count)

shutil.rmtree(ws3, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# 11b. CreateFramework / CreateModule dispatch (not Plan-would-execute)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  11b. CreateFramework / CreateModule Dispatch")
print("=" * 70)

ws_fw = Path(tempfile.mkdtemp(prefix="cade_fw_"))
k_fw = Kernel(workspace_root=str(ws_fw))
r_fw = k_fw.execute(KernelMode.DEVELOP, "create framework DispatchFw")
msg_fw = r_fw.get("message", "")
edu = ws_fw / "DispatchFw.edu"
check("CreateFramework: not Plan-would-execute", "Plan would execute" not in msg_fw, msg_fw)
check("CreateFramework: status ok", r_fw.get("status") == "ok", r_fw.get("status", "?"))
check("CreateFramework: .edu exists", edu.is_dir(), str(edu))
check("CreateFramework: IdentityCard", (edu / "IdentityCard" / "IdentityCard.xml").is_file())
check("CreateFramework: .dico", (edu / "CNext" / "code" / "dictionary" / "DispatchFw.dico").is_file())
check("CreateFramework: Imakefile.mk", (edu / "Imakefile.mk").is_file())

r_fw2 = k_fw.execute(KernelMode.DEVELOP, "create framework DispatchFw2")
msg_fw2 = r_fw2.get("message", "") + str(r_fw2.get("errors", ""))
check(
    "CreateFramework second: not already-exists",
    "already exists" not in msg_fw2.lower(),
    msg_fw2,
)
check(
    "CreateFramework second: status ok",
    r_fw2.get("status") == "ok",
    r_fw2.get("status", "?"),
)
check(
    "CreateFramework second: .edu exists",
    (ws_fw / "DispatchFw2.edu" / "Imakefile.mk").is_file(),
)
check(
    "CreateFramework second: first .edu kept",
    (edu / "Imakefile.mk").is_file(),
)

r_mod = k_fw.execute(KernelMode.DEVELOP, "create module DispatchMod framework DispatchFw.edu")
msg_mod = r_mod.get("message", "")
mod_dir = edu / "DispatchMod.m"
check("CreateModule: not Plan-would-execute", "Plan would execute" not in msg_mod, msg_mod)
check("CreateModule: status ok", r_mod.get("status") == "ok", r_mod.get("status", "?"))
check("CreateModule: .m exists", mod_dir.is_dir(), str(mod_dir))
check("CreateModule: Imakefile.mk", (mod_dir / "Imakefile.mk").is_file())

r_dlg = k_fw.execute(
    KernelMode.DEVELOP, "create dialog DispatchDlg in DispatchMod.m"
)
msg_dlg = r_dlg.get("message", "")
check("CreateDialog: not Plan-would-execute", "Plan would execute" not in msg_dlg, msg_dlg)
check("CreateDialog: status ok", r_dlg.get("status") == "ok", r_dlg.get("status", "?"))
check("CreateDialog: header", (mod_dir / "LocalInterfaces" / "DispatchDlg.h").is_file())
check("CreateDialog: cpp", (mod_dir / "src" / "DispatchDlg.cpp").is_file())
check(
    "CreateDialog: not a command",
    not (mod_dir / "src" / "DispatchDlgCmd.cpp").exists()
    and not (mod_dir / "src" / "DispatchDlg.cpp").read_text(
        encoding="utf-8", errors="replace"
    ).startswith("// Command"),
)
check(
    "CreateDialog: dialog class",
    "CATDlgDialog" in (mod_dir / "LocalInterfaces" / "DispatchDlg.h").read_text(
        encoding="utf-8", errors="replace"
    ),
)

r_cmd_dlg = k_fw.execute(
    KernelMode.DEVELOP,
    "create command DispatchCmd with dialog in DispatchMod.m",
)
check(
    "CreateCommandWithDialog: status ok",
    r_cmd_dlg.get("status") == "ok",
    r_cmd_dlg.get("status", "?"),
)
check(
    "CreateCommandWithDialog: command cpp",
    (mod_dir / "src" / "DispatchCmd.cpp").is_file(),
)

r_comp = k_fw.execute(
    KernelMode.DEVELOP, "create component DispatchComp in DispatchMod.m"
)
msg_comp = r_comp.get("message", "")
check("CreateComponent: not Plan-would-execute", "Plan would execute" not in msg_comp, msg_comp)
check("CreateComponent: status ok", r_comp.get("status") == "ok", r_comp.get("status", "?"))
check("CreateComponent: header", (mod_dir / "LocalInterfaces" / "DispatchComp.h").is_file())
check("CreateComponent: cpp", (mod_dir / "src" / "DispatchComp.cpp").is_file())

# Unhandled intent rejection (no "Plan would execute" false success)
plan_unhandled = {
    "intent": {
        "type": "UnimplementedIntent",
        "name": "FakeTarget",
        "module": "DispatchMod.m",
        "framework": "DispatchFw.edu",
    }
}
r_unhandled = k_fw._execute_develop_plan(plan_unhandled)
check(
    "Unhandled intent: status error",
    r_unhandled.get("status") == "error",
    r_unhandled.get("status", "?"),
)
check(
    "Unhandled intent: rejected message",
    "Unsupported or unavailable intent: UnimplementedIntent"
    in r_unhandled.get("message", ""),
    r_unhandled.get("message", ""),
)

# 1. Feature request execution: must be error (not pending), mentions unavailable / CATMecModUseItf
r_feat = k_fw.execute(KernelMode.DEVELOP, "create feature MyFeat in DispatchMod.m")
check(
    "CreateFeature: status error (not pending)",
    r_feat.get("status") == "error",
    r_feat.get("status", "?"),
)
check(
    "CreateFeature: state failed",
    r_feat.get("state") == "failed",
    r_feat.get("state", "?"),
)
check(
    "CreateFeature: message explains unavailable/B28",
    "暂不支持" in r_feat.get("message", "") or "CATMecModUseItf" in r_feat.get("message", ""),
    r_feat.get("message", ""),
)
check(
    "CreateFeature: action do_not_fix preserved",
    r_feat.get("action") == "do_not_fix",
    r_feat.get("action", "?"),
)

# 2. Action error: must remain error (not masked as pending)
r_err_action = k_fw.execute(KernelMode.DEVELOP, "create component BadComp in NonexistentMod.m")
check(
    "Action error: status error (not pending)",
    r_err_action.get("status") == "error",
    r_err_action.get("status", "?"),
)
check(
    "Action error: state failed",
    r_err_action.get("state") == "failed",
    r_err_action.get("state", "?"),
)
check(
    "Action error: message preserved",
    "Module not found" in r_err_action.get("message", ""),
    r_err_action.get("message", ""),
)

# 3. ImportError: must be error (not pending Plan ready)
from unittest.mock import patch
with patch.dict(sys.modules, {"actions": None}):
    r_import_err = k_fw._execute_develop_plan({
        "intent": {"type": "CreateComponent", "name": "C", "module": "M"}
    })
check(
    "ImportError: status error",
    r_import_err.get("status") == "error",
    r_import_err.get("status", "?"),
)
check(
    "ImportError: not pending Plan ready",
    "Plan ready" not in r_import_err.get("message", "")
    and "Required module not available" in r_import_err.get("message", ""),
    r_import_err.get("message", ""),
)

shutil.rmtree(ws_fw, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# 12. Alias Loading
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  12. Alias Loading")
print("=" * 70)

from catalog import CatalogIndex
catalog = CatalogIndex.load(SKILL_ROOT)
check("aliases loaded", len(catalog.aliases) > 10, f"got {len(catalog.aliases)}")
check("倒角 → chamfer", "倒角" in catalog.aliases)
check("至少20个别名", len(catalog.aliases) >= 20, f"got {len(catalog.aliases)}")

# ═══════════════════════════════════════════════════════════════
# 13. Keyword Fallback + Example/Tutorial Coverage
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  13. Keyword Fallback + Example/Tutorial Coverage")
print("=" * 70)

by_id = {e.id: e for e in catalog.entries}

# Case 1: index.yaml keywords win — entry with curated keywords must NOT
# be overwritten/merged by frontmatter fallback.
with_kw = [e for e in catalog.entries if e.category == "playbook" and e.keywords]
check("index keywords present on playbooks", len(with_kw) > 0,
      f"got {len(with_kw)}")

# Case 2: fallback — pb.auto_color has no index.yaml keywords but its .md
# frontmatter does; fallback must backfill.
ac = by_id.get("pb.auto_color")
check("pb.auto_color exists", ac is not None)
if ac:
    check("pb.auto_color fallback keywords", len(ac.keywords) > 0,
          f"got {ac.keywords}")

# Case 3: neither side declares keywords -> [] (never None, never crash).
framework_entries = [e for e in catalog.entries if e.category == "framework"]
no_kw = [e for e in framework_entries if not e.keywords]
check("framework entries without keywords are [] not None",
      all(isinstance(e.keywords, list) for e in no_kw),
      f"{len(no_kw)} entries")

# Example/tutorial categories parsed.
check("geo.fillet_checker parsed as example",
      by_id.get("geo.fillet_checker") is not None
      and by_id["geo.fillet_checker"].category == "example",
      by_id.get("geo.fillet_checker").category if by_id.get("geo.fillet_checker") else "missing")
tut = by_id.get("tutorial.command")
check("tutorial.command parsed as tutorial",
      tut is not None and tut.category == "tutorial",
      tut.category if tut else "missing")
if tut:
    check("tutorial.command has index keywords", len(tut.keywords) > 0,
          f"got {tut.keywords}")

# Retrieval recall: teaching queries must hit the tutorial entries.
hits = catalog.search("教程")
tut_hits = [e.id for e in hits if e.id.startswith("tutorial.")]
check("query '教程' hits tutorial entries", len(tut_hits) > 0,
      f"got {[e.id for e in hits[:5]]}")

# ═══════════════════════════════════════════════════════════════
# 14. Evidence Demand & Authoritative Routing (L8)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 70)
print("  14. Evidence Demand & Authoritative Routing")
print("=" * 70)

k_route = Kernel()

# 14.1 MethodIndex methods_of
r_facade = k_route.retrieval
if r_facade and r_facade.method_index:
    mi = r_facade.method_index
    prod_methods = mi.methods_of("CATIProduct")
    check("MethodIndex methods_of: CATIProduct count >= 30", len(prod_methods) >= 30, f"got {len(prod_methods)}")
    check("MethodIndex methods_of: includes AddProduct", "AddProduct" in prod_methods)
    check("MethodIndex methods_of: includes GetPartNumber", "GetPartNumber" in prod_methods)
    check("MethodIndex methods_of: unknown type empty", mi.methods_of("NonExistentType_XYZ") == [])

# 14.2 ANALYZE Method routing (T4)
r_t4 = k_route.execute(KernelMode.ANALYZE, "CATIProduct 有哪些方法？")
check("ANALYZE method routing: status ok", r_t4.get("status") == "ok", r_t4.get("status", "?"))
check("ANALYZE method routing: query_type method_lookup", r_t4.get("query_type") == "method_lookup", r_t4.get("query_type", "?"))
check("ANALYZE method routing: count >= 30", r_t4.get("count", 0) >= 30, f"got {r_t4.get('count')}")
check("ANALYZE method routing: has methods", "GetPartNumber" in r_t4.get("methods", []))

# 14.3 ANALYZE Header routing (T5)
r_t5 = k_route.execute(KernelMode.ANALYZE, "CATIVisProperties.h 在哪个 Framework？")
check("ANALYZE header routing: status ok", r_t5.get("status") == "ok", r_t5.get("status", "?"))
check("ANALYZE header routing: query_type header_lookup", r_t5.get("query_type") == "header_lookup", r_t5.get("query_type", "?"))
check("ANALYZE header routing: framework Visualization", r_t5.get("framework") == "Visualization", r_t5.get("framework", "?"))
check("ANALYZE header routing: module CATVis3DGrid", r_t5.get("module") == "CATVis3DGrid", r_t5.get("module", "?"))

# 14.4 ANALYZE Unknown header early stop (no fallthrough to workspace)
r_t5_miss = k_route.execute(KernelMode.ANALYZE, "NonExistentHeader123.h 在哪个 Framework？")
check("ANALYZE unknown header: status ok", r_t5_miss.get("status") == "ok", r_t5_miss.get("status", "?"))
check("ANALYZE unknown header: matched not_found", r_t5_miss.get("matched") == "not_found", f"got {r_t5_miss.get('matched')}")

# 14.5 DEVELOP Evidence demand: pure scaffold has no knowledge_refs / knowledge_content
r_dev_comp = k_route.execute(KernelMode.DEVELOP, "create component PureComp in Mod.m", preview=True)
check("DEVELOP pure component: no knowledge_refs", "knowledge_refs" not in r_dev_comp)
check("DEVELOP pure component: no knowledge_content", "knowledge_content" not in r_dev_comp)

r_dev_fw = k_route.execute(KernelMode.DEVELOP, "create framework PureFw", preview=True)
check("DEVELOP pure framework: no knowledge_refs", "knowledge_refs" not in r_dev_fw)
check("DEVELOP pure framework: no knowledge_content", "knowledge_content" not in r_dev_fw)

r_dev_cmd = k_route.execute(KernelMode.DEVELOP, "create command PureCmd in Mod.m", preview=True)
check("DEVELOP pure command: no knowledge_refs", "knowledge_refs" not in r_dev_cmd)
check("DEVELOP pure command: no knowledge_content", "knowledge_content" not in r_dev_cmd)

# 14.6 DEVELOP Evidence demand: domain concept triggers targeted evidence
demand_color = k_route._determine_evidence_demand(
    {"intent": {"type": "CreateCommand"}}, "create command ColorCmd with color and selection in Mod.m"
)
check("DEVELOP domain command: evidence_demand targeted", demand_color == "targeted", demand_color)

# Summary
print("\n" + "=" * 70)
print(f"  KERNEL EDGE CASES: {passed}/{total}")
if total:
    print(f"  Pass rate: {passed / total * 100:.1f}%")
print("=" * 70)

if passed == total:
    print("\n  >>> All kernel edge case tests passed <<<")
    sys.exit(0)
else:
    print(f"\n  >>> {total - passed} failure(s) <<<")
    sys.exit(1)
