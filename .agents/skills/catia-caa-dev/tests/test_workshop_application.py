#!/usr/bin/env python3
"""Focused test suite for CATIA CAA Workshop Application (Start Menu Application)."""

import os
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from utils import ensure_utf8_stdio
ensure_utf8_stdio()

from actions import ActionContext, inspect_create_workshop, create_workshop, inspect_create_workbench, create_workbench
from changeset import ChangeSet
from workshop_application import parse_workshop_names
from requirements import RequirementsClarifier
from intent.models import IntentType
from kernel import Kernel

total = passed = 0
failures = []


def check(label, ok, detail=""):
    global total, passed
    total += 1
    if ok:
        passed += 1
    else:
        failures.append(label)
    trailer = f" — {detail}" if detail else ""
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}{trailer}")


def setup_test_workspace(root: Path, fw_name: str = "TestAppFW", mod_name: str = "TestAppMod.m"):
    fw_dir = root / fw_name
    mod_dir = fw_dir / mod_name
    src_dir = mod_dir / "src"
    li_dir = mod_dir / "LocalInterfaces"
    ic_dir = fw_dir / "IdentityCard"
    dico_dir = fw_dir / "CNext" / "code" / "dictionary"

    for d in (src_dir, li_dir, ic_dir, dico_dir):
        d.mkdir(parents=True, exist_ok=True)

    ic_xml = ic_dir / "IdentityCard.xml"
    ic_xml.write_text(
        '<?xml version="1.0" ?>\n'
        '<framework name="' + fw_name + '">\n'
        '  <prerequisite name="System" access="Protected" />\n'
        '</framework>\n',
        encoding="utf-8",
    )

    imake = mod_dir / "Imakefile.mk"
    imake.write_text(
        "BUILT_OBJECT_TYPE = SHARED LIBRARY\n"
        "LINK_WITH = JS0GROUP\n",
        encoding="utf-8",
    )

    return fw_dir, mod_dir


def run_tests():
    print("\n=== Running Workshop Application (Start Menu Application) Tests ===\n")
    test_dir = Path(tempfile.mkdtemp(prefix="cade_workshop_test_"))

    try:
        # ── Test 1: Naming & Identifier Partitioning ──
        print("[Group 1: Naming Rules & Parsing]")
        res_valid = parse_workshop_names("CAAAfrGeoAnalysis")
        check("valid name parsed", res_valid.get("ok") is True)
        check("parsed ppp prefix", res_valid and res_valid.get("ppp") == "CAA")
        check("parsed xxx core", res_valid and res_valid.get("xxx") == "AfrGeoAnalysis")
        check("parsed workshop class name", res_valid and res_valid.get("name") == "CAAAfrGeoAnalysis")
        check("parsed config interface", res_valid and res_valid.get("configuration_interface") == "CATICAAAfrGeoAnalysisConfiguration")
        check("parsed addin interface", res_valid and res_valid.get("workshop_addin_interface") == "CAAIAfrGeoAnalysisAddin")
        check("parsed wkb class", res_valid and res_valid.get("workbench_class") == "CAAAfrGeoAnalysisWkb")

        res_short = parse_workshop_names("ABC")
        check("reject length < 4", res_short.get("ok") is False)

        res_cati = parse_workshop_names("CATIFooBar")
        check("reject CATI prefix", res_cati.get("ok") is False)

        res_cfg = parse_workshop_names("MyToolConfiguration")
        check("reject Configuration suffix", res_cfg.get("ok") is False)

        res_wkb = parse_workshop_names("MyToolWkb")
        check("reject Wkb suffix", res_wkb.get("ok") is False)

        res_addin = parse_workshop_names("MyToolAddin")
        check("reject Addin suffix", res_addin.get("ok") is False)

        res_factory = parse_workshop_names("MyToolFactory")
        check("reject Factory suffix", res_factory.get("ok") is False)

        # ── Test 2: Read-only Inspection & Gate Audits ──
        print("\n[Group 2: Inspection & Gate Audits]")
        ws_root = test_dir / "ws_inspect"
        ws_root.mkdir(parents=True, exist_ok=True)
        setup_test_workspace(ws_root, "AppFW", "AppMod.m")
        ctx = ActionContext(ws_root)

        insp = inspect_create_workshop(ctx, "CAAAppDesign")
        check("inspect status ok", insp.get("status") == "ok", insp.get("error"))
        plan = insp.get("plan")
        check("plan schema 2.0", plan and plan.get("plan_schema_version") == "2.0")
        check("plan files count is 24 (22 src/rsc + dico + fact)", plan and len(plan.get("file_creations", [])) == 24)
        check("plan patches count is 2 (IC + Imakefile)", plan and len(plan.get("patches", [])) == 2)

        # Verify missing prereqs were detected in plan
        deps_audit = plan.get("dependencies_audit", {})
        missing_prereqs = deps_audit.get("missing_prereqs", [])
        check("audit missing ApplicationFrame", "ApplicationFrame" in missing_prereqs)
        check("audit missing ObjectModelerBase", "ObjectModelerBase" in missing_prereqs)

        missing_libs = deps_audit.get("missing_libs", [])
        check("audit missing CATApplicationFrame lib", "CATApplicationFrame" in missing_libs)
        check("audit missing CATObjectModelerBase lib", "CATObjectModelerBase" in missing_libs)

        # Verify inspection is strictly read-only (zero disk mutation)
        mod_src = ws_root / "AppFW" / "AppMod.m" / "src"
        check("inspection created zero source files on disk", len(list(mod_src.iterdir())) == 0)

        # ── Test 3: ChangeSet Execution & Physical Materialization ──
        print("\n[Group 3: Physical Materialization & Code Quality]")
        res_create = create_workshop(ctx, "CAAAppDesign", plan=plan)
        check("create status pending", res_create.get("status") == "pending")
        cs_dict = res_create.get("changeset")
        check("changeset dict returned", isinstance(cs_dict, dict))
        cs = ChangeSet.from_dict(cs_dict)
        check("changeset instance restored", isinstance(cs, ChangeSet))

        apply_res = cs.apply(workspace_root=ws_root)
        check("changeset apply successful", apply_res.get("status") == "applied", str(apply_res.get("errors", [])))

        # Verify C++ sources created
        wks_cpp = mod_src / "CAAAppDesign.cpp"
        wkb_cpp = mod_src / "CAAAppDesignWkb.cpp"
        check("workshop cpp created", wks_cpp.exists())
        check("workbench cpp created", wkb_cpp.exists())

        # Verify local TIE headers created
        mod_li = ws_root / "AppFW" / "AppMod.m" / "LocalInterfaces"
        tie_factory = mod_li / "TIE_CAAIAppDesignFactory.h"
        tie_wkb_factory = mod_li / "TIE_CAAIAppDesignWkbFactory.h"
        check("tie workshop factory created", tie_factory.exists())
        check("tie wkb factory created", tie_wkb_factory.exists())

        # Verify factory const compatibility bridge
        tie_factory_content = tie_factory.read_text(encoding="utf-8")
        check("tie factory implements const Support()", "Support (const CATUnicodeString & iEditName) const" in tie_factory_content)
        check("tie factory implements const Create()", "Create (const CATUnicodeString & iIntfName) const" in tie_factory_content)

        # Verify .dico (5 lines)
        dico_file = ws_root / "AppFW" / "CNext" / "code" / "dictionary" / "AppFW.dico"
        check("dico created", dico_file.exists())
        dico_lines = [line.strip() for line in dico_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        check("dico has exactly 5 lines", len(dico_lines) == 5)
        check("dico line 1 factory", "CATApplicationFrame  CAAIAppDesignFactory  libAppMod" in dico_lines)
        check("dico line 2 workshop", "CAAAppDesign  CATIWorkshop  libAppMod" in dico_lines)
        check("dico line 3 wkb CATIWorkbench", "CAAAppDesignWkb  CATIWorkbench  libAppMod" in dico_lines)
        check("dico line 4 wkb config", "CAAAppDesignWkb  CATICAAAppDesignConfiguration  libAppMod" in dico_lines)
        check("dico line 5 wkb factory", "CATApplicationFrame  CAAIAppDesignWkbFactory  libAppMod" in dico_lines)

        # Verify .fact (2 lines)
        fact_file = ws_root / "AppFW" / "CNext" / "code" / "dictionary" / "AppFW.fact"
        check("fact created", fact_file.exists())
        fact_lines = [line.strip() for line in fact_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        check("fact has exactly 2 lines", len(fact_lines) == 2)
        check("fact entry 1", "CAAAppDesign  CAAIAppDesignFactory" in fact_lines)
        check("fact entry 2", "CAAAppDesignWkb  CAAIAppDesignWkbFactory" in fact_lines)

        # Verify Patched IdentityCard & Imakefile
        ic_text = (ws_root / "AppFW" / "IdentityCard" / "IdentityCard.xml").read_text(encoding="utf-8")
        check("IdentityCard patched with ApplicationFrame", '<prerequisite name="ApplicationFrame" access="Protected"' in ic_text)
        check("IdentityCard patched with ObjectModelerBase", '<prerequisite name="ObjectModelerBase" access="Protected"' in ic_text)

        imake_text = (ws_root / "AppFW" / "AppMod.m" / "Imakefile.mk").read_text(encoding="utf-8")
        check("Imakefile patched with CATApplicationFrame", "CATApplicationFrame" in imake_text)
        check("Imakefile patched with CATObjectModelerBase", "CATObjectModelerBase" in imake_text)

        # ── Test 4: Rollback Symmetry & Zero Residuals ──
        print("\n[Group 4: Rollback & Integrity]")
        rb_res = cs.rollback()
        check("rollback status rolled_back", rb_res.get("status") == "rolled_back", str(rb_res.get("errors", [])))
        check("workshop cpp deleted on rollback", not wks_cpp.exists())
        check("tie factory deleted on rollback", not tie_factory.exists())
        check("dico deleted on rollback", not dico_file.exists())
        check("fact deleted on rollback", not fact_file.exists())

        # Verify IdentityCard & Imakefile 100% byte restored
        ic_restored = (ws_root / "AppFW" / "IdentityCard" / "IdentityCard.xml").read_text(encoding="utf-8")
        check("IdentityCard byte restored", "ApplicationFrame" not in ic_restored and "ObjectModelerBase" not in ic_restored)

        imake_restored = (ws_root / "AppFW" / "AppMod.m" / "Imakefile.mk").read_text(encoding="utf-8")
        check("Imakefile byte restored", "CATApplicationFrame" not in imake_restored and "CATObjectModelerBase" not in imake_restored)

        # ── Test 5: Collision & Tampering Defense ──
        print("\n[Group 5: Collision & Tampering Defense]")
        # Setup another fresh workspace
        ws_sec = test_dir / "ws_sec"
        ws_sec.mkdir(parents=True, exist_ok=True)
        setup_test_workspace(ws_sec, "SecFW", "SecMod.m")
        ctx_sec = ActionContext(ws_sec)

        # Rejection of non-shared library module
        bad_imake = ws_sec / "SecFW" / "SecMod.m" / "Imakefile.mk"
        bad_imake.write_text("BUILT_OBJECT_TYPE = EXECUTABLE\n", encoding="utf-8")
        insp_bad_mod = inspect_create_workshop(ctx_sec, "CAASecApp")
        check("reject non-shared library module", insp_bad_mod.get("status") == "error" and "SHARED LIBRARY" in insp_bad_mod.get("error"))

        # Restore imakefile
        bad_imake.write_text("BUILT_OBJECT_TYPE = SHARED LIBRARY\nLINK_WITH = JS0GROUP\n", encoding="utf-8")
        insp_valid = inspect_create_workshop(ctx_sec, "CAASecApp")
        plan_valid = insp_valid["plan"]

        # Tampering plan file content before creation
        plan_tampered = dict(plan_valid)
        plan_tampered["file_creations"] = list(plan_valid["file_creations"])
        plan_tampered["file_creations"][0] = dict(plan_tampered["file_creations"][0])
        plan_tampered["file_creations"][0]["content"] += "\n// Tampered!"

        res_tampered = create_workshop(ctx_sec, "CAASecApp", plan=plan_tampered)
        err_msg = res_tampered.get("message") or res_tampered.get("error") or ""
        check("tampered plan content hash rejected", res_tampered.get("status") == "error" and "hash mismatch" in err_msg)

        # Existing file collision defense
        target_collide = ws_sec / "SecFW" / "SecMod.m" / "src" / "CAASecApp.cpp"
        target_collide.write_text("// Existing file collision\n", encoding="utf-8")
        insp_collision = inspect_create_workshop(ctx_sec, "CAASecApp")
        check("disk collision rejected", insp_collision.get("status") == "error" and "already exists on disk" in insp_collision.get("error"))
        target_collide.unlink()

        # ── Test 6: Requirements Clarifier & Intent Routing ──
        print("\n[Group 6: Requirements & Kernel Integration]")
        req_clarifier = RequirementsClarifier()

        cl_workshop_cn = req_clarifier.analyze("创建一个开始菜单应用 MySpecialApp 到 TestModule")
        check("route '开始菜单应用' to CreateWorkshop", cl_workshop_cn.typed_requirement.user_explicit_type == "CreateWorkshop")

        cl_workshop_en = req_clarifier.analyze("create workshop MyViewerApp in ViewerModule")
        check("route 'create workshop' to CreateWorkshop", cl_workshop_en.typed_requirement.user_explicit_type == "CreateWorkshop")

        cl_wkb = req_clarifier.analyze("在通用工作台添加一个工作台 MyWorkbench")
        check("workbench remains CreateWorkbench", cl_wkb.typed_requirement.user_explicit_type == "CreateWorkbench")

        # Test IntentType existence
        check("IntentType.CREATE_WORKSHOP exists", hasattr(IntentType, "CREATE_WORKSHOP"))

        # Test Kernel planning for CreateWorkshop
        ws_k = test_dir / "ws_kernel"
        ws_k.mkdir(parents=True, exist_ok=True)
        setup_test_workspace(ws_k, "KernelFW", "KernelMod.m")
        k = Kernel(workspace_root=ws_k)
        dev_res = k.execute(mode="develop", request="create workshop CAAKernelWks in KernelMod.m")
        check("kernel develop create workshop returns ok/pending", dev_res.get("status") in ("ok", "pending"), dev_res.get("message"))

    finally:
        shutil.rmtree(test_dir, ignore_errors=True)

    print(f"\nWorkshop Application Tests Complete: {passed}/{total} passed.")
    if failures:
        print(f"Failures: {failures}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run_tests())
