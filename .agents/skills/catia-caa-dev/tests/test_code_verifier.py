#!/usr/bin/env python3
"""
CodeVerifier Contract Tests (L0-5)
===================================
Verify static code checking on CADE-generated output.
"""

import sys, tempfile, json
from pathlib import Path

SKILL = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL / "skills"))

from verifier import CodeVerifier, CodeVerifyResult

total = passed = 0

def ck(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))


print("=" * 60)
print("  CodeVerifier Contract Tests (L0-5)")
print("=" * 60)

# ═══════════════════════════════════════════════════════════════
# [1] Empty module — no errors
# ═══════════════════════════════════════════════════════════════
print("\n[1] Empty module")
ws = Path(tempfile.mkdtemp(prefix="cade_verify_"))
mod = ws / "EmptyMod.m"
mod.mkdir()
v = CodeVerifier()
r = v.verify_module(mod)
ck("returns CodeVerifyResult", isinstance(r, CodeVerifyResult))
ck("success (no files = no errors)", r.success)
ck("files_checked is 0", r.files_checked == 0)

# ═══════════════════════════════════════════════════════════════
# [2] verify_file — .cpp missing CATImplementClass
# ═══════════════════════════════════════════════════════════════
print("\n[2] verify_file — missing macro")
issues = v.verify_file("src/BadCmd.cpp",
    '#include "BadCmd.h"\n\nBadCmd::BadCmd() {}\n')
ck("detects missing CATImplementClass",
   any("CATImplementClass" in i.message for i in issues),
   f"found {len(issues)} issues")

# ═══════════════════════════════════════════════════════════════
# [3] verify_file — valid .cpp
# ═══════════════════════════════════════════════════════════════
print("\n[3] verify_file — valid cpp")
issues = v.verify_file("src/GoodCmd.cpp",
    '#include "GoodCmd.h"\n\n'
    'CATImplementClass(GoodCmd, DataExtension, CATBaseUnknown, GoodCmdStartUp);\n'
    'GoodCmd::GoodCmd() {}\n')
ck("no errors for valid file",
   not any(i.severity == "error" for i in issues),
   f"errors={sum(1 for i in issues if i.severity=='error')}")

# ═══════════════════════════════════════════════════════════════
# [3b] verify_file — CATCreateClassArg variant must satisfy the
#      registration-macro check. Regression: real-world false BLOCK
#      on CAABOMToolCmd.cpp (2026-08), which registers a short-lived
#      toggle command taking a void* constructor arg — see
#      knowledge/failure_patterns/fp_statecommand_check_header.md.
# ═══════════════════════════════════════════════════════════════
print("\n[3b] verify_file — CATCreateClassArg variant accepted")
issues = v.verify_file("src/ArgCmd.cpp",
    '#include "ArgCmd.h"\n\n'
    'ArgCmd::ArgCmd(void *arg) {}\n'
    'CATCreateClassArg(ArgCmd, void *);\n')
ck("no missing-macro error for CATCreateClassArg",
   not any("registration macro" in i.message for i in issues),
   f"errors={sum(1 for i in issues if i.severity=='error')}")

# ═══════════════════════════════════════════════════════════════
# [4] verify_file — .h missing CATDeclareClass
# ═══════════════════════════════════════════════════════════════
print("\n[4] verify_file — .h missing macro")
issues = v.verify_file("LocalInterfaces/BadCmd.h",
    'class BadCmd { public: BadCmd(); };\n')
ck("detects missing CATDeclareClass (command class)",
   any("CATDeclareClass" in i.message for i in issues))
# Dialog/helper classes do NOT need CATDeclareClass — must not be flagged
issues2 = v.verify_file("LocalInterfaces/BadDlg.h",
    'class BadDlg { public: BadDlg(); };\n')
ck("dialog class NOT flagged for missing CATDeclareClass",
   not any("CATDeclareClass" in i.message for i in issues2))

# ═══════════════════════════════════════════════════════════════
# [5] verify_file — valid .h
# ═══════════════════════════════════════════════════════════════
print("\n[5] verify_file — valid .h")
issues = v.verify_file("LocalInterfaces/GoodDlg.h",
    'class GoodDlg { CATDeclareClass; public: GoodDlg(); };\n')
ck("no errors for valid header",
   not any(i.severity == "error" for i in issues))

# ═══════════════════════════════════════════════════════════════
# [6] verify_file — interface naming
# ═══════════════════════════════════════════════════════════════
print("\n[6] verify_file — interface naming")
issues = v.verify_file("PublicInterfaces/MyInterface.h",
    'class MyInterface { public: MyInterface(); };\n')
ck("detects non-I-prefixed interface",
   any("start with 'I'" in i.message for i in issues))

# ═══════════════════════════════════════════════════════════════
# [7] verify_file — valid interface
# ═══════════════════════════════════════════════════════════════
print("\n[7] verify_file — valid interface")
issues = v.verify_file("PublicInterfaces/IMyInterface.h",
    'class IMyInterface { CATDeclareClass; public: virtual ~IMyInterface(){} };\n')
ck("no naming error for I-prefixed",
   not any("start with 'I'" in i.message for i in issues))

# ═══════════════════════════════════════════════════════════════
# [8] verify_file — Imakefile
# ═══════════════════════════════════════════════════════════════
print("\n[8] verify_file — Imakefile")
issues = v.verify_file("Imakefile.mk",
    'SOURCES = src/MyCmd.cpp src/MyCmdHeader.cpp\n'
    'LINK_WITH = CATDialogEngine\n'
    'BUILT_OBJECT_TYPE = SHARED_LIBRARY\n')
ck("no errors for complete Imakefile",
   not any(i.severity == "error" for i in issues))

# Missing LINK_WITH
issues = v.verify_file("Imakefile.mk", 'SOURCES = src/MyCmd.cpp\n')
ck("warns on missing LINK_WITH",
   any("LINK_WITH" in i.message for i in issues))

# ═══════════════════════════════════════════════════════════════
# [9] verify_file — NLS
# ═══════════════════════════════════════════════════════════════
print("\n[9] verify_file — NLS")
issues = v.verify_file("msgcatalog/Test.CATNls",
    'MyCmd.Title = "My Command";\nMyCmd.Tip = "Does something";\n')
ck("no warnings for complete NLS",
   not any(i.severity == "warning" and "Title" in i.message for i in issues))

issues = v.verify_file("msgcatalog/Bare.CATNls", '')
ck("warns on missing Title in NLS",
   any("Title" in i.message for i in issues))

# ═══════════════════════════════════════════════════════════════
# [10] verify_file — Dictionary
# ═══════════════════════════════════════════════════════════════
print("\n[10] verify_file — Dictionary")
issues = v.verify_file("dictionary/MyFW.edu.dico",
    'MyModule.MyCmd libMyModule CATCommand\n')
ck("no errors for valid dictionary entry",
   not any(i.severity == "error" for i in issues))

issues = v.verify_file("dictionary/MyFW.edu.dico", 'bad\n')
ck("detects malformed dictionary entry",
   any("Malformed" in i.message for i in issues))

# ═══════════════════════════════════════════════════════════════
# [11] header_map CLI — fabricated/real header lookup
# ═══════════════════════════════════════════════════════════════
print("\n[11] header_map CLI")
import subprocess
_hm_cli = [sys.executable, str(SKILL / "skills" / "header_map.py")]
try:
    out = subprocess.run(_hm_cli + ["CATDlgEditor", "CATIProduct"],
                         capture_output=True, text=True, timeout=60)
    ck("real header resolves with fw + path",
       out.returncode == 0
       and "fw=Dialog" in out.stdout
       and "path=" in out.stdout,
       out.stdout.strip().splitlines()[0] if out.stdout else "no output")

    out2 = subprocess.run(_hm_cli + ["CATListValCATBaseUnknown"],
                          capture_output=True, text=True, timeout=60)
    ck("fabricated header NOT-FOUND with suggestion",
       out2.returncode == 1
       and "NOT-FOUND" in out2.stdout
       and "CATLISTV_CATBaseUnknown" in out2.stdout,
       out2.stdout.strip() if out2.stdout else "no output")

    # Multiple headers in one call — all-found must exit 0
    out3 = subprocess.run(_hm_cli + ["CATDlgEditor", "CATDlgFile", "CATPathElement"],
                          capture_output=True, text=True, timeout=60)
    ck("multi-query all-found exits 0",
       out3.returncode == 0 and out3.stdout.count("fw=") == 3)
except FileNotFoundError:
    ck("header_map CLI runnable", False, "skills/header_map.py not found")

# ═══════════════════════════════════════════════════════════════
# [12] method_index CLI — type::method existence
# ═══════════════════════════════════════════════════════════════
print("\n[12] method_index CLI")
_mi_cli = [sys.executable, str(SKILL / "skills" / "method_index.py")]
try:
    out = subprocess.run(_mi_cli + ["CATIProduct", "GetChildren", "GetAllChildren"],
                         capture_output=True, text=True, timeout=60)
    ck("real methods on correct type → OK + exit 0",
       out.returncode == 0 and out.stdout.count("OK") == 2,
       out.stdout.strip().replace("\n", " | "))

    out2 = subprocess.run(_mi_cli + ["CATIContainer", "GetAllChildren"],
                          capture_output=True, text=True, timeout=60)
    ck("wrong receiver → NOT-FOUND with owners list",
       out2.returncode == 1
       and "NOT-FOUND" in out2.stdout
       and "CATIProduct" in out2.stdout,
       out2.stdout.strip())

    out3 = subprocess.run(_mi_cli + ["CATIContainer", "ListMembersHere"],
                          capture_output=True, text=True, timeout=60)
    ck("real container method → OK",
       out3.returncode == 0 and "OK" in out3.stdout,
       out3.stdout.strip())
except FileNotFoundError:
    ck("method_index CLI runnable", False, "skills/method_index.py not found")

# ═══════════════════════════════════════════════════════════════
# [13] verifier — fabricated base class + wrong-receiver method
# ═══════════════════════════════════════════════════════════════
print("\n[13] verifier fabricated base class / method call")
issues = v.verify_file("src/BadDlgCmd.cpp",
    '#include "BadDlgCmd.h"\n'
    '#include "CATDlgStandaloneCommand.h"\n'
    'CATCreateClass(BadDlgCmd);\n'
    'class BadDlgCmd : public CATDlgStandaloneCommand {};\n')
ck("fabricated base class flagged as error",
   any(i.severity == "error" and "CATDlgStandaloneCommand" in i.message
       and "base class" in i.message for i in issues),
   f"{len(issues)} issues")

issues2 = v.verify_file("src/FindSetCmd.cpp",
    '#include "FindSetCmd.h"\n'
    '#include "CATIContainer.h"\n'
    'CATCreateClass(FindSetCmd);\n'
    'void Find(CATIContainer_var spCont, CATIProduct_var spProd) {\n'
    '    CATListValCATBaseUnknown_var* p = spCont->GetAllChildren();\n'
    '    CATListValCATBaseUnknown_var* c = spProd->GetAllChildren();\n'
    '}\n')
wrong = [i for i in issues2 if "has no method" in i.message]
ck("wrong-receiver method flagged (CATIContainer::GetAllChildren)",
   len(wrong) == 1 and "receiver: spCont" in wrong[0].message,
   f"{len(wrong)} flagged")
ck("correct receiver NOT flagged (CATIProduct::GetAllChildren)",
   not any("receiver: spProd" in i.message for i in wrong))

# ═══════════════════════════════════════════════════════════════
# [14] build_gate — fabricated module → BLOCK + JSONL telemetry
# ═══════════════════════════════════════════════════════════════
print("\n[14] build_gate BLOCK on fabricated API")
import build_gate
ws2 = Path(tempfile.mkdtemp(prefix="cade_gate_")).resolve()
mod2 = ws2 / "BadFw.edu" / "BadMod.m"
(mod2 / "src").mkdir(parents=True)
(mod2 / "src" / "BadCmd.cpp").write_text(
    '#include "CATDlgStandaloneCommand.h"\n'
    'CATCreateClass(BadCmd);\n'
    'class BadCmd : public CATDlgStandaloneCommand {};\n')
r = build_gate.run_gate(ws2)
ck("decision BLOCK on fabricated header + base class",
   r["decision"] == "BLOCK" and r["errors"] >= 1,
   f"decision={r['decision']} errors={r['errors']}")
log_recs = []
for l in build_gate.LOG_FILE.read_text(encoding="utf-8").splitlines():
    try:
        rec = json.loads(l)
        if rec.get("workspace") == str(ws2):
            log_recs.append(rec)
    except Exception:
        pass
ck("JSONL has finding + run records (facts, incl. evidence/symbol)",
   any(r.get("kind") == "finding" and r.get("evidence") == "header_map"
       and r.get("symbol") for r in log_recs)
   and any(r.get("kind") == "run" and r.get("decision") == "BLOCK" for r in log_recs))

# ═══════════════════════════════════════════════════════════════
# [15] build_gate — clean module has no errors; SKIP is logged
# ═══════════════════════════════════════════════════════════════
print("\n[15] build_gate clean / SKIP")
ws3 = Path(tempfile.mkdtemp(prefix="cade_gate_clean_")).resolve()
mod3 = ws3 / "GoodFw.edu" / "GoodMod.m"
(mod3 / "src").mkdir(parents=True)
(mod3 / "src" / "GoodCmd.cpp").write_text(
    '#include "GoodCmd.h"\n\n'
    'CATImplementClass(GoodCmd, DataExtension, CATBaseUnknown, GoodCmdStartUp);\n'
    'GoodCmd::GoodCmd() {}\n')
r3 = build_gate.run_gate(ws3)
ck("clean module: no errors, decision PASS or WARN (never BLOCK)",
   r3["errors"] == 0 and r3["decision"] in ("PASS", "WARN"),
   f"decision={r3['decision']}")
r4 = build_gate.run_gate(ws3, skip=True)
ck("skip=True → decision SKIP, zero work",
   r4["decision"] == "SKIP" and r4["files_checked"] == 0)
log_recs3 = []
for l in build_gate.LOG_FILE.read_text(encoding="utf-8").splitlines():
    try:
        rec = json.loads(l)
        if rec.get("workspace") == str(ws3):
            log_recs3.append(rec)
    except Exception:
        pass
ck("SKIP recorded in JSONL (bypass visible in monthly stats)",
   any(r.get("kind") == "run" and r.get("decision") == "SKIP" for r in log_recs3))

# ═══════════════════════════════════════════════════════════
# [15b] module-scoped run_gate still BLOCKs (does not rglob from .m and PASS)
# ═══════════════════════════════════════════════════════════
print("\n[15b] build_gate on .m path still BLOCKs")
r_mod = build_gate.run_gate(mod2)
ck("run_gate(.m) BLOCKs fabricated module (not empty PASS)",
   r_mod["decision"] == "BLOCK" and r_mod["errors"] >= 1 and r_mod["modules"] == 1,
   f"decision={r_mod['decision']} errors={r_mod['errors']} modules={r_mod['modules']}")
r_fw = build_gate.run_gate(mod2.parent)
ck("run_gate(.edu) still BLOCKs the module under it",
   r_fw["decision"] == "BLOCK" and r_fw["modules"] == 1,
   f"decision={r_fw['decision']} modules={r_fw['modules']}")

# ═══════════════════════════════════════════════════════════
# [16] build_gate CLI + build.py CLI compatibility
# ═══════════════════════════════════════════════════════════
print("\n[16] CLI contracts")
out = subprocess.run(
    [sys.executable, str(SKILL / "skills" / "build_gate.py"), str(ws2), "--json"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    timeout=120)
ck("build_gate CLI: BLOCK → exit 1 + JSON payload",
   out.returncode == 1 and out.stdout.startswith("{")
   and '"decision": "BLOCK"' in out.stdout,
   f"exit={out.returncode} err={(out.stderr or '').strip()[:120]}")
out2 = subprocess.run(
    [sys.executable, str(SKILL / "skills" / "build_gate.py"), str(ws2), "--skip"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    timeout=120)
ck("build_gate CLI: --skip → exit 0 + SKIP",
   out2.returncode == 0 and "SKIP" in out2.stdout)
out3 = subprocess.run(
    [sys.executable, str(SKILL / "skills" / "build.py"), "--help"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    timeout=60)
ck("build.py --help works and lists --skip-gate (argparse intact)",
   out3.returncode == 0 and "--skip-gate" in out3.stdout
   and "--timeout" in out3.stdout)
out4 = subprocess.run(
    [sys.executable, str(SKILL / "skills" / "build_gate.py"), "--stats"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    timeout=60)
ck("build_gate --stats prints monthly summary with SKIP ratio",
   out4.returncode == 0 and "Build Gate stats" in out4.stdout
   and "SKIP" in out4.stdout,
   out4.stdout.strip().splitlines()[0] if out4.stdout else "no output")
import shutil as _shutil
_shutil.rmtree(ws2, ignore_errors=True)
_shutil.rmtree(ws3, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# Cleanup
# ═══════════════════════════════════════════════════════════════
import shutil
shutil.rmtree(ws, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# [16b] CatalogIndex disk cache must actually engage.
#      Regression: _load_disk_cache referenced self._CACHE_VERSION inside
#      a @classmethod (NameError swallowed by except Exception), so the
#      disk cache NEVER hit and every load silently re-parsed index.yaml.
# ═══════════════════════════════════════════════════════════════
print("\n[16b] CatalogIndex disk cache engages")
from catalog import CatalogIndex
CatalogIndex.reset_stats()
CatalogIndex._PROC_CACHE.clear(); CatalogIndex._PROC_CACHE_MTIME.clear()
_ci1 = CatalogIndex.load(SKILL)
CatalogIndex._PROC_CACHE.clear(); CatalogIndex._PROC_CACHE_MTIME.clear()
_ci2 = CatalogIndex.load(SKILL)
ck("entries identical across reloads",
   len(_ci1.entries) == len(_ci2.entries) and len(_ci2.entries) > 0,
   f"{len(_ci2.entries)} entries")
ck("disk cache hit on second load (no silent re-parse)",
   CatalogIndex.CACHE_STATS["disk_hit"] >= 1,
   str(CatalogIndex.CACHE_STATS))
del _ci1, _ci2

# ═══════════════════════════════════════════════════════════════
# [16c] MethodIndex disk cache must engage and match a full rebuild.
#      The source caadoc_index.json is ~38MB; the extracted method map
#      pickles to ~0.5MB. Guard against the pickle silently drifting
#      from the JSON (stale cache = verifier trusts wrong method lists).
# ═══════════════════════════════════════════════════════════════
print("\n[16c] MethodIndex disk cache consistent with full rebuild")
import method_index as _mix
_mi_full = _mix.MethodIndex.load(SKILL)   # may hit pickle
_pickle = SKILL / "cache" / "method_index.pickle"
ck("pickle cache exists after load", _pickle.exists())
if _pickle.exists():
    _mix.CACHE_STATS["disk_hit"] = 0
    _mi_cached = _mix.MethodIndex.load(SKILL)
    ck("second load hits disk cache",
       _mix.CACHE_STATS["disk_hit"] == 1, str(_mix.CACHE_STATS))
    ck("pickled methods identical to loaded methods",
       _mi_cached._methods == _mi_full._methods)
    ck("type count preserved", _mi_cached.type_count == _mi_full.type_count,
       f"{_mi_full.type_count} types")
    # Spot-check a known verdict through the cached path
    ck("cached index still rejects CATIContainer::GetAllChildren",
       _mi_cached.method_exists("CATIContainer", "GetAllChildren") is False)
del _mi_full

# ═══════════════════════════════════════════════════════════════
# [16d] HeaderMap process cache engages and invalidates on mtime.
#      HeaderMap was the last retrieval index without a process-wide
#      cache; all indexes now share the same load lifecycle so callers
#      never guess which load() is cached.
# ═══════════════════════════════════════════════════════════════
print("\n[16d] HeaderMap process cache engages")
import os as _os
from header_map import HeaderMap as _HM
_hm_jsons = sorted((SKILL / "cache").glob("header_map_*.json"))
if _hm_jsons:
    _HM._PROC_CACHE.clear(); _HM._PROC_CACHE_MTIME.clear()
    _h1 = _HM.load(SKILL)
    _h2 = _HM.load(SKILL)
    ck("second load returns the cached instance", _h1 is _h2)
    _jf = _hm_jsons[0]
    _st = _jf.stat()
    _os.utime(_jf, (_st.st_atime, _st.st_mtime + 2))
    _h3 = _HM.load(SKILL)
    ck("mtime change invalidates the process cache", _h3 is not _h1)
    ck("reloaded map has identical data", _h3.header_count == _h1.header_count,
       f"{_h3.header_count} headers")
    del _h1, _h2, _h3
else:
    ck("header_map JSON cache present", False, "no header_map_*.json — run a build first")

# ═══════════════════════════════════════════════════════════════
# [17] Regression set — real fabrication cases caught in templates/
#      and playbooks/ dogfooding (2026-07). Each entry is a real
#      case that was actually generated/reviewed and found fabricated;
#      pinning them here measures verifier recall over time.
#      See knowledge/failure_patterns/fp_template_feature_apis.md.
# ═══════════════════════════════════════════════════════════════
print("\n[17] Regression — historical fabrication cases (recall)")

_hm = None
_mi = None
try:
    from header_map import HeaderMap
    _hm = HeaderMap.load(SKILL)
except Exception:
    pass
try:
    from method_index import MethodIndex
    _mi = MethodIndex.load(SKILL)
    if _mi is not None and _mi.type_count == 0:
        _mi = None
except Exception:
    pass

# (header, should_exist) — fabricated headers from the feature/catalog
# template purge (fp_template_feature_apis.md) plus the CATLISTP.h case
# found in pb_batch_update_save.md.
_FABRICATED_HEADERS = [
    "CATIMmiResultFeature", "CATIMmiUseMechFeat", "CATMmrInterfaces",
    "CATFeatCont", "CATICatalog", "CATAfrCommandHeader",
    "CATFrmIdentityCard", "CATTopBooleanOperator", "CATTopRevolve",
    "CATLISTP",
]
if _hm is not None:
    for h in _FABRICATED_HEADERS:
        ck(f"header_map rejects fabricated '{h}'", _hm.lookup(h) is None)
else:
    ck("header_map available for regression set", False, "could not load")

_REAL_HEADERS = ["CATTopRevol", "CATAfrDialogCommandHeader", "CATICatalogChapter"]
if _hm is not None:
    for h in _REAL_HEADERS:
        ck(f"header_map accepts real '{h}'", _hm.lookup(h) is not None)

# (type, method, expected) — fabricated method attribution caught by
# grepping real B28 headers during the 2026-07 purge.
# expected=False means: type is known to the index AND method is absent
# (method_exists returns False). Some fabricated types are entirely
# unknown to the index (None) — those are covered by the header_map
# block above instead and listed here only when the type is real.
_FABRICATED_METHODS_KNOWN_TYPE = [
    ("CATICatalogChapter", "CreateStartUp"),
    ("CATICatalogChapter", "GetStartUp"),
    ("CATISpecAttrAccess", "AddAttribute"),
    ("CATICatalogDescription", "SetDescription"),
    ("CATIContainer", "GetAllChildren"),  # pre-existing case, kept for recall
]
if _mi is not None:
    for typ, meth in _FABRICATED_METHODS_KNOWN_TYPE:
        ck(f"method_index rejects '{typ}::{meth}' (known type, wrong attribution)",
           _mi.method_exists(typ, meth) is False)
else:
    ck("method_index available for regression set", False, "could not load")

# Types that are themselves fabricated (no header in B28) — the index
# must not claim the method exists on them (None = unknown type is fine,
# False is fine, True would be a regression).
_FABRICATED_TYPES_METHODS = [
    ("CATIMmiMechanicalFeature", "GetBodyResult"),
    ("CATIMmiResultFeature", "SetResult"),
]
if _mi is not None:
    for typ, meth in _FABRICATED_TYPES_METHODS:
        res = _mi.method_exists(typ, meth)
        ck(f"method_index never confirms '{typ}::{meth}' (fabricated type)",
           res is not True)

# The one true replacement fact from the purge: GetBodyResult really
# lives on CATIGeometricalElement.
if _mi is not None:
    ck("method_index confirms real owner CATIGeometricalElement::GetBodyResult",
       _mi.method_exists("CATIGeometricalElement", "GetBodyResult") is True)

# ═══════════════════════════════════════════════════════════════
# [18] Workspace-level .ctrl trust list (CATSysCtrlWNTN.ctrl)
#      A framework whose DLL reaches the Runtime View but is absent from
#      .ctrl is silently refused by CATIA's loader — the toolbar icon just
#      never appears, with no error anywhere. Compilation cannot see it,
#      so the gate does.
#      Contract: only a framework that already SHIPS a DLL can be flagged.
#      No .ctrl, or no built DLL, must stay silent (a first build cannot
#      register a library it has not produced yet).
# ═══════════════════════════════════════════════════════════════
print("\n[18] .ctrl registration gate")


def _ctrl_ws(prefix, frameworks, ctrl_text=None, built=()):
    """Minimal clean workspace: one .edu per name, optional .ctrl + DLLs."""
    root = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    for fw in frameworks:
        mod = root / f"{fw}.edu" / f"{fw}Cmd.m"
        (mod / "src").mkdir(parents=True)
        (mod / "src" / f"{fw}Cmd.cpp").write_text(
            f'#include "{fw}Cmd.h"\n\n'
            f'CATImplementClass({fw}Cmd, DataExtension, CATBaseUnknown, {fw}CmdStartUp);\n'
            f'{fw}Cmd::{fw}Cmd() {{}}\n')
    if ctrl_text is not None:
        d = root / "win_b64" / "code" / "dictionary"
        d.mkdir(parents=True)
        (d / "CATSysCtrlWNTN.ctrl").write_text(ctrl_text, encoding="utf-8")
    if built:
        b = root / "win_b64" / "code" / "bin"
        b.mkdir(parents=True, exist_ok=True)
        for name in built:
            (b / name).write_bytes(b"")
    return root


def _ctrl_findings(res):
    return [f for f in res["findings"] if f.get("evidence") == "runtime_view"]


# 18.1 no .ctrl at all (fresh workspace, test fixture, 0-byte install default)
w_nc = _ctrl_ws("cade_ctrl_none_", ["Alpha"])
r_nc = build_gate.run_gate(w_nc)
ck("no .ctrl file → no .ctrl finding, never BLOCK",
   _ctrl_findings(r_nc) == [] and r_nc["decision"] != "BLOCK",
   f"decision={r_nc['decision']} ctrl_error={r_nc.get('ctrl_error')}")

# 18.2 .ctrl present, framework declared → clean
w_ok = _ctrl_ws("cade_ctrl_ok_", ["Alpha"],
                ctrl_text="/Alpha.edu\r\nAlphaCmd.dll\r\n",
                built=["AlphaCmd.dll"])
r_ok = build_gate.run_gate(w_ok)
ck("declared framework with built DLL → no .ctrl finding",
   _ctrl_findings(r_ok) == [] and r_ok["decision"] != "BLOCK",
   f"decision={r_ok['decision']}")

# 18.3 the real gap: DLL shipped, framework NOT declared → BLOCK
w_gap = _ctrl_ws("cade_ctrl_gap_", ["Alpha", "Beta"],
                 ctrl_text="/Alpha.edu\r\nAlphaCmd.dll\r\n",
                 built=["AlphaCmd.dll", "BetaCmd.dll"])
r_gap = build_gate.run_gate(w_gap)
gap = _ctrl_findings(r_gap)
ck("undeclared framework shipping a DLL → BLOCK",
   r_gap["decision"] == "BLOCK" and len(gap) == 1,
   f"decision={r_gap['decision']} findings={len(gap)}")
ck("finding names the framework and the .ctrl file",
   bool(gap) and gap[0]["module"] == "Beta.edu"
   and gap[0]["symbol"] == "Beta.edu"
   and gap[0]["file"].endswith("CATSysCtrlWNTN.ctrl")
   and "Beta.edu" in gap[0]["message"],
   gap[0]["message"][:90] if gap else "no finding")
ck("suggestion carries the exact lines to append",
   bool(gap) and "'/Beta.edu'" in gap[0]["suggestion"]
   and "'BetaCmd.dll'" in gap[0]["suggestion"],
   gap[0]["suggestion"] if gap else "no finding")
ck("declared framework is not flagged alongside it",
   bool(gap) and all(f["module"] != "Alpha.edu" for f in gap))

# 18.4 not built yet → silent (first build must not block itself)
w_nb = _ctrl_ws("cade_ctrl_notbuilt_", ["Alpha", "Beta"],
                ctrl_text="/Alpha.edu\r\nAlphaCmd.dll\r\n",
                built=["AlphaCmd.dll"])
r_nb = build_gate.run_gate(w_nb)
ck("undeclared framework with no built DLL → silent",
   _ctrl_findings(r_nb) == [] and r_nb["decision"] != "BLOCK",
   f"decision={r_nb['decision']}")

# 18.5 empty .ctrl (the 0-byte installation default shape) + shipped DLL
w_empty = _ctrl_ws("cade_ctrl_empty_", ["Alpha"], ctrl_text="",
                   built=["AlphaCmd.dll"])
r_empty = build_gate.run_gate(w_empty)
ck("empty .ctrl with a shipped DLL → BLOCK (nothing is trusted)",
   r_empty["decision"] == "BLOCK" and len(_ctrl_findings(r_empty)) == 1,
   f"decision={r_empty['decision']}")

# 18.6 module-scoped path must resolve to the root and still see .ctrl
r_ms = build_gate.run_gate(w_gap / "Beta.edu" / "BetaCmd.m")
ck("module-scoped run_gate still resolves the workspace .ctrl",
   len(_ctrl_findings(r_ms)) == 1 and r_ms["modules"] == 1,
   f"findings={len(_ctrl_findings(r_ms))} modules={r_ms['modules']}")

# 18.7 a broken .ctrl must never discard module-level findings (fail-open
#      per check, not per run)
w_bad = _ctrl_ws("cade_ctrl_broken_", ["Alpha"],
                 ctrl_text="/Alpha.edu\r\n", built=["AlphaCmd.dll"])
_bak = build_gate._declared_frameworks
build_gate._declared_frameworks = lambda p: (_ for _ in ()).throw(OSError("boom"))
try:
    r_bad = build_gate.run_gate(w_bad)
finally:
    build_gate._declared_frameworks = _bak
ck("broken .ctrl reader → recorded as ctrl_error, run still completes",
   r_bad.get("ctrl_error") and r_bad["decision"] in ("PASS", "WARN", "BLOCK"),
   f"ctrl_error={r_bad.get('ctrl_error')}")

for _w in (w_nc, w_ok, w_gap, w_nb, w_empty, w_bad):
    _shutil.rmtree(_w, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# [19] Cross-file closure check (Cohomology-style, warning-only)
# ═══════════════════════════════════════════════════════════════
print("\n[19] Cross-file closure warnings")
w_cl = Path(tempfile.mkdtemp(prefix="cade_closure_")).resolve()
m_a = w_cl / "ClFw.edu" / "ModA.m"
m_b = w_cl / "ClFw.edu" / "ModB.m"
(m_a / "LocalInterfaces").mkdir(parents=True)
(m_b / "src").mkdir(parents=True)
(m_a / "LocalInterfaces" / "PrivateHelper.h").write_text("class PrivateHelper {};\n", encoding="utf-8")
(m_b / "src" / "Leak.cpp").write_text('#include "PrivateHelper.h"\n', encoding="utf-8")
icons_d = w_cl / "ClFw.edu" / "CNext" / "resources" / "graphic" / "icons" / "normal"
msg_d = w_cl / "ClFw.edu" / "CNext" / "resources" / "msgcatalog"
icons_d.mkdir(parents=True)
msg_d.mkdir(parents=True)
(icons_d / "I_Existing.bmp").write_bytes(b"BM")
(msg_d / "ClFwHeader.CATRsc").write_text(
    'ClFwHeader.Cmd1.Icon.Normal = "I_Existing";\n'
    'ClFwHeader.Cmd2.Icon.Normal = "I_Missing";\n',
    encoding="utf-8",
)
cl_findings = build_gate._check_cross_file_cycles(w_cl)
ck("detects cross-module private header leak as warning",
   any(f["severity"] == "warning" and f["symbol"] == "PrivateHelper.h" for f in cl_findings),
   f"findings={cl_findings}")
ck("detects missing CATRsc icon while ignoring existing icon",
   any(f["severity"] == "warning" and f["symbol"] == "I_Missing" for f in cl_findings)
   and not any(f["symbol"] == "I_Existing" for f in cl_findings),
   f"findings={cl_findings}")
_shutil.rmtree(w_cl, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════
# [20] Synapse 1-hop change-impact test selection
# ═══════════════════════════════════════════════════════════════
print("\n[20] static_audit.find_impacted_tests")
import importlib.util as _ilu
_sa_path = SKILL.parent.parent.parent / "scripts" / "static_audit.py"
_sa_spec = _ilu.spec_from_file_location("cade_static_audit", str(_sa_path))
_sa_mod = _ilu.module_from_spec(_sa_spec)
_sa_spec.loader.exec_module(_sa_mod)
_imp = _sa_mod.find_impacted_tests([
    ".agents/skills/catia-caa-dev/skills/token_optimizer.py",
    ".agents/skills/catia-caa-dev/templates/command/CommandClassNoDlg.cpp",
])
ck("maps token_optimizer.py -> test_token_optimizer.py",
   "tests/test_token_optimizer.py" in _imp["impacted_tests"],
   f"impacted={_imp['impacted_tests']}")
ck("includes contract audits for skills/templates edits",
   "tests/test_cross_reference.py" in _imp["impacted_tests"]
   and "tests/test_deep_audit.py" in _imp["impacted_tests"],
   f"impacted={_imp['impacted_tests']}")

print(f"\n{'='*60}")
print(f"  Total: {passed}/{total} passed")
print(f"{'='*60}")
sys.exit(0 if total > 0 and passed == total else 1)
