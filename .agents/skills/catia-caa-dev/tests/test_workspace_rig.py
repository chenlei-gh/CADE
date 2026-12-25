"""
Regression suite for workspace_rig.py (CAA-RIG + Imakefile declaration graph).
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = TESTS_DIR.parent
SKILLS_DIR = SKILL_ROOT / "skills"
sys.path.insert(0, str(SKILLS_DIR))

import build_gate
import diagnostics
import token_optimizer
import workspace_rig as wr
from kernel import Kernel, KernelMode

PASSED = 0
FAILED = 0


def check(name: str, cond: bool, detail: str = ""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  [PASS] {name}" + (f" — {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f"  [FAIL] {name}" + (f" — {detail}" if detail else ""))


class _FakeHeaderMap:
    _loaded = True
    header_count = 3

    _HEADERS = {
        "CATPathElement": ("CATViz", "VisualizationBase"),
        "CATISpecObject": ("CATObjectSpecsModeler", "ObjectSpecsLegacy"),
        "CATFooCustom": ("CATFooMod", "FooFramework"),
    }
    _MOD_TO_FW = {
        "CATViz": "VisualizationBase",
        "CATVisualization": "Visualization",
        "CATApplicationFrame": "ApplicationFrame",
        "CATDialogEngine": "DialogEngine",
        "DI0PANV2": "Dialog",
        "JS0GROUP": "System",
        "CATFooMod": "FooFramework",
    }

    def lookup(self, stem: str):
        return self._HEADERS.get(stem)

    def framework_of_module(self, mod: str):
        return self._MOD_TO_FW.get(mod)


def test_imakefile_parser():
    print("\n[1] Imakefile parser & macro evaluator")
    sample = """// COPYRIGHT DASSAULT SYSTEMES 2026
# comment line
BUILT_OBJECT_TYPE=SHARED LIBRARY
EXTRA = CATVisualization
EXTRA += CATViz
LINK_WITH = $(WIZARD_LINK_MODULES) \\
            ${EXTRA} \\
            JS0GROUP
WIZARD_LINK_MODULES = \\
            JS0GROUP \\
            CATApplicationFrame
ifos aix
LINK_WITH += AIX_ONLY_LIB
endif
"""
    m = wr.parse_imakefile(sample)
    check("parses BUILT_OBJECT_TYPE", m.built_object_type == "SHARED LIBRARY", m.built_object_type)
    check("expands nested & braced vars", "CATVisualization" in m.link_with_effective and "CATApplicationFrame" in m.link_with_effective, str(m.link_with_effective))
    check("skips foreign OS block", "AIX_ONLY_LIB" not in m.link_with_effective, str(m.link_with_effective))
    check("detects duplicate JS0GROUP", "JS0GROUP" in m.duplicate_links, str(m.duplicate_links))
    check("no dead link vars when wired", m.dead_link_vars == {}, str(m.dead_link_vars))
    check("style wizard_multiline", m.declaration_style == "wizard_multiline", m.declaration_style)

    unwired = """BUILT_OBJECT_TYPE=SHARED LIBRARY
LINK_WITH=JS0GROUP
# DO NOT EDIT :: 3DS WIZARDS WILL ADD CODE HERE
WIZARD_LINK_MODULES = \\
JS0GROUP \\
CATApplicationFrame \\
CATDialogEngine
# END WIZARD EDITION ZONE
"""
    mu = wr.parse_imakefile(unwired)
    check("detects unwired WIZARD_LINK_MODULES", "WIZARD_LINK_MODULES" in mu.dead_link_vars, str(mu.dead_link_vars))
    check("unwired vars do not pollute referenced_vars", "WIZARD_LINK_MODULES" not in mu.referenced_vars, str(mu.referenced_vars))

    cyclic = """BUILT_OBJECT_TYPE=SHARED LIBRARY
LINK_WITH = $(LINK_WITH) $(MISSING_MAC) CATViz
"""
    mc = wr.parse_imakefile(cyclic)
    check("detects self-reference cycle", any("LINK_WITH -> LINK_WITH" in c for c in mc.cycles), str(mc.cycles))
    check("detects undefined macro", "MISSING_MAC" in mc.undefined_vars, str(mc.undefined_vars))


def test_workspace_rig_and_gates():
    print("\n[2] CAA-RIG, diagnostics, build_gate, and token_optimizer integration")
    ws = Path(tempfile.mkdtemp(prefix="cade_rig_test_"))
    try:
        fw = ws / "DemoFw.edu"
        mod = fw / "DemoMod.m"
        (mod / "src").mkdir(parents=True)
        (mod / "LocalInterfaces").mkdir(parents=True)
        (fw / "IdentityCard").mkdir(parents=True)
        dico_dir = fw / "CNext" / "code" / "dictionary"
        dico_dir.mkdir(parents=True)
        rv_bin = ws / "win_b64" / "code" / "bin"
        rv_bin.mkdir(parents=True)
        (rv_bin / "DemoMod.dll").write_bytes(b"MZ")
        rv_msg = ws / "win_b64" / "resources" / "msgcatalog"
        rv_msg.mkdir(parents=True)
        (rv_msg / "CATSysCtrlWNTN.ctrl").write_text("/DemoFw.edu\n", encoding="ascii")

        # Sibling workspace module to confirm it is NOT flagged as non_prereq_link
        sib = fw / "DemoDataMod.m"
        (sib / "src").mkdir(parents=True)
        (sib / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY\nLINK_WITH=JS0GROUP\n", encoding="ascii")

        # IdentityCard omits FooFramework (non_prereq_link) and ObjectSpecsLegacy (missing_prereq)
        (fw / "IdentityCard" / "IdentityCard.xml").write_text(
            '<?xml version="1.0" encoding="iso-8859-1"?>\n'
            '<eduFramework><prerequisite name="System" access="Protected" /></eduFramework>\n',
            encoding="ascii",
        )
        # Unwired WIZARD_LINK_MODULES + non-prereq CATFooMod + sibling DemoDataMod
        (mod / "Imakefile.mk").write_text(
            "BUILT_OBJECT_TYPE=SHARED LIBRARY\n"
            "LINK_WITH=JS0GROUP CATFooMod DemoDataMod\n"
            "WIZARD_LINK_MODULES=CATApplicationFrame CATDialogEngine\n",
            encoding="ascii",
        )
        (mod / "src" / "Demo.cpp").write_text(
            '// #include "CATPathElement.h"\n'
            '/* #include "CATPathElement.h" */\n'
            '#include "CATISpecObject.h"\n',
            encoding="ascii",
        )
        (dico_dir / "DemoFw.dico").write_text(
            "# comment\nDemoCmd CATICmd libDemoMod\n", encoding="ascii"
        )

        # Missing-IC framework verifies explicit UNKNOWN reporting
        fw2 = ws / "NoIcFw.edu"
        (fw2 / "EmptyMod.m").mkdir(parents=True)

        fake_hm = _FakeHeaderMap()
        rig = wr.build_workspace_rig(ws, header_map=fake_hm)
        check("RIG schema is cade.rig/1", rig["schema"] == "cade.rig/1", rig["schema"])
        kinds = {(i["module"], i["kind"], i["symbol"]) for i in rig["issues"]}
        check("flags unwired WIZARD_LINK_MODULES", ("DemoMod.m", "unwired_link_var", "WIZARD_LINK_MODULES") in kinds, str(kinds))
        check("flags non_prereq_link CATFooMod", ("DemoMod.m", "non_prereq_link", "CATFooMod") in kinds, str(kinds))
        check("does NOT flag sibling DemoDataMod as non_prereq_link", ("DemoMod.m", "non_prereq_link", "DemoDataMod") not in kinds, str(kinds))
        check("flags missing_prereq ObjectSpecsLegacy", ("DemoMod.m", "missing_prereq", "ObjectSpecsLegacy") in kinds, str(kinds))
        check("ignores commented-out CATPathElement.h", ("DemoMod.m", "missing_prereq", "VisualizationBase") not in kinds, str(kinds))
        check("reports UNKNOWN for missing IdentityCard/Imakefile", any("NoIcFw.edu" in u for u in rig["unknowns"]), str(rig["unknowns"]))
        check("parses dico entries", rig["summary"]["dictionary_entries"] == 1, str(rig["summary"]))
        check("detects runtime dll", rig["summary"]["runtime_dlls"] == 1, str(rig["summary"]))

        # Incremental scoping (EChecker-style)
        rig_inc = wr.build_workspace_rig(ws, header_map=fake_hm, changed_files=[sib / "Imakefile.mk"])
        demo_fw = [f for f in rig_inc["frameworks"] if f["name"] == "DemoFw.edu"][0]
        mod_map = {m["name"]: m for m in demo_fw["modules"]}
        check("incremental skips untouched module", mod_map["DemoMod.m"].get("scope") == "skipped_unchanged", str(mod_map["DemoMod.m"].get("scope")))
        check("incremental evaluates touched module", "imakefile" in mod_map["DemoDataMod.m"], str(list(mod_map["DemoDataMod.m"].keys())))

        # build_gate integration (WARN-only for imakefile_wiring) + token_optimizer preservation
        orig_log = build_gate.LOG_FILE
        build_gate.LOG_FILE = ws / "gate.jsonl"
        try:
            gate_res = build_gate.run_gate(ws)
        finally:
            build_gate.LOG_FILE = orig_log
        imk_findings = [f for f in gate_res["findings"] if f.get("rule") == "imakefile_wiring"]
        check("build_gate surfaces unwired_link_var", any(f.get("kind") == "unwired_link_var" for f in imk_findings), str(imk_findings))
        check("build_gate decision is WARN (not PASS)", gate_res["decision"] in ("WARN", "BLOCK"), gate_res["decision"])

        opt = token_optimizer.optimize(
            {
                "status": "ok",
                "error_count": 0,
                "warning_count": len(imk_findings),
                "gate_warnings": imk_findings,
            },
            mode="auto",
        )
        check("token_optimizer preserves imakefile gate_warnings", bool(opt.get("gate_warnings")), str(opt))

        # diagnostics integration (works for unwired_link_var even without HeaderMap)
        from analyzer import WorkspaceAnalyzer
        snap = WorkspaceAnalyzer(ws).analyze()
        eng = diagnostics.DiagnosticsEngine(snap)
        eng._check_link_with_coverage()
        check("diagnostics detects unwired WIZARD_LINK_MODULES", any("Unwired LINK_WITH variable" in d.problem for d in eng.diagnostics), str([d.problem for d in eng.diagnostics]))

        # Kernel Analyze routing: Path 1.5 matches 'workspace rig' without hijacking 'right'
        k = Kernel(ws)
        res_rig = k.execute(KernelMode.ANALYZE, "show workspace rig")
        check("kernel routes 'workspace rig' to CAA-RIG", "rig" in res_rig.get("data", {}), str(list(res_rig.get("data", {}).keys())))
        res_right = k.execute(KernelMode.ANALYZE, "check right alignment of dialog")
        check("kernel does NOT route 'right' to CAA-RIG", "rig" not in res_right.get("data", {}), str(list(res_right.get("data", {}).keys())))

        # CLI smoke test
        import subprocess
        proc = subprocess.run(
            [sys.executable, str(SKILLS_DIR / "workspace_rig.py"), str(ws), "--compact"],
            capture_output=True, text=True, timeout=30,
        )
        parsed = json.loads(proc.stdout) if proc.returncode == 0 and proc.stdout.strip() else {}
        check("CLI --compact outputs valid RIG JSON", proc.returncode == 0 and parsed.get("schema") == "cade.rig/1", f"rc={proc.returncode}")
    finally:
        shutil.rmtree(ws, ignore_errors=True)


def main():
    print("=" * 70)
    print("  TEST: workspace_rig (CAA-RIG + Imakefile Declaration Graph)")
    print("=" * 70)
    test_imakefile_parser()
    test_workspace_rig_and_gates()
    print("\n" + "=" * 70)
    print(f"  WORKSPACE RIG TESTS: {PASSED}/{PASSED + FAILED}")
    print("=" * 70)
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
