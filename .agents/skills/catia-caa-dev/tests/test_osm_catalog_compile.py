#!/usr/bin/env python3
"""
OSM Feature Catalog Compile & Verification Suite (MFF-2.3 / MFF-2.5)
====================================================================
Validates `build.py::compile_osm_catalogs` and its `build_workspace` hook:

  1. Fresh compilation of a coexisting A-class (`MechanicalFormFeature`) +
     B-class (`MechanicalSet` / `MechanicalElement`) `.osm` and Runtime View sync.
  2. Idempotent skip when only comments / whitespace / check_revision / backticks change.
  3. Incremental update (new attribute + new StartUp) preserves existing `#uuid`,
     bumps `#mlc::version`, and passes Stage 3 `-describe-as-osm` verification.
  4. Deletion of an existing attribute or StartUp:
     - `force=False`: rejected cleanly (B28 `-update-catalog` is additive-only),
       original `.CATfct` preserved byte-for-byte.
     - `force=True`: clean rebuild succeeds with removed item gone.
  5. Invalid `.osm` (newly added `catalog_manager`, syntax errors, name mismatch)
     fails cleanly without overwriting an existing `.CATfct`.
  6. `client_id` extraction from local C++ variables (`CATOsmSUHandler`) and
     `.CATfct` binary payloads (including unpadded base64 like `SAMPLES`).
  7. `build_workspace` integration: catalog failure flips status to
     `failed_verification` and skips `sync_runtime_view` so stale `.CATfct` is
     never published.

Run: python test_osm_catalog_compile.py
"""

import hashlib
import struct
import sys
import tempfile
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))
sys.path.insert(0, str(Path(__file__).parent))

import build as build_mod  # noqa: E402
from build import (  # noqa: E402
    _extract_client_id_from_catfct,
    _extract_client_id_from_sources,
    _parse_osm_document,
    _run_catfct_editor,
    _resolve_p3_runtime_settings,
    build_workspace,
    compile_osm_catalogs,
    sync_runtime_view,
)
from env import CAAEnvironment  # noqa: E402

# The subject here is .osm catalog compilation, not CATIA lifecycle. A host
# CATIA session must not turn these into stage="catia_lock" failures.
from catia_isolation import assume_catia_not_running  # noqa: E402

assume_catia_not_running()

total = passed = 0


def check(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    s = "PASS" if ok else "FAIL"
    print(f"  [{s}] {label}" + (f" — {detail}" if detail else ""))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_fw(root: Path, fw_name: str, osm_name: str, osm_text: str, cpp_text: str = "") -> Path:
    fw = root / f"{fw_name}.edu"
    graphic = fw / "CNext" / "resources" / "graphic"
    graphic.mkdir(parents=True, exist_ok=True)
    (graphic / osm_name).write_text(osm_text, encoding="utf-8")
    if cpp_text:
        src = fw / f"{fw_name}Cmd.m" / "src"
        src.mkdir(parents=True, exist_ok=True)
        (src / f"{fw_name}CreateCmd.cpp").write_text(cpp_text, encoding="utf-8")
    return fw


def _describe_catalog(fct_path: Path, cid: str) -> dict:
    caa_env = CAAEnvironment()
    caa_env.load_config()
    base_env = caa_env.initialize(workspace_path=None)
    rt_settings = _resolve_p3_runtime_settings(caa_env)
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        res = _run_catfct_editor(
            caa_env,
            base_env,
            rt_settings,
            [
                "-describe-as-osm",
                "-catalog-name", fct_path.name,
                "-with-client-id", cid,
                "-as", "dump.osm",
                "-into-directory", str(td_path),
            ],
            graphic_paths=[fct_path.parent],
        )
        dump_file = td_path / "dump.osm"
        text = dump_file.read_text(encoding="utf-8") if dump_file.exists() else ""
        return {"returncode": res["returncode"], "text": text, "output": res["output"]}


# ── Check B28 CATfctEditorAssistant availability ────────────────────
_env_probe = CAAEnvironment()
_has_b28_editor = False
if _env_probe.load_config():
    _arch = _env_probe.get_architecture() or "win_b64"
    _catia = Path(_env_probe.config.get("CATIA_INSTALL", ""))
    _has_b28_editor = (_catia / _arch / "code" / "bin" / "CATfctEditorAssistant.exe").exists()

if not _has_b28_editor:
    print("FATAL: CATfctEditorAssistant.exe not available; cannot run real B28 catalog tests.")
    sys.exit(1)


print("=" * 64)
print("  1. A+B Coexisting Fresh Compile + Runtime Sync (MFF-2.5)")
print("=" * 64)

AB_OSM_V1 = """/**
* Coexisting A+B test catalog
*/
document `ABProtoCatalog.CATfct` {
\thistory("cade","","2026-12-03 10:00",0., 0u11111111-0000-0001-0000000000000001)
\tcheck_revision(0u11111111-0000-0001-0000000000000001)
\tcontainer `RootCont` #root #uuid(0u11111111-0000-0001-0000000000000002) {
\t\tfeature ProtoSolidFeature MechanicalFormFeature#65@`MechMod.feat` #startup #backup_startup(`FeatureBackUpGeoElem3D`#110@`MechMod.feat`) {
\t\t\tspecobject Profile #in
\t\t\tint Mode #in
\t\t}
\t\tfeature ProtoToolSet MechanicalSet@`MechMod.feat` #startup {
\t\t\tstring ToolLabel #in
\t\t}
\t\tfeature ProtoToolElem MechanicalElement@`MechMod.feat` #startup {
\t\t\tdouble Tolerance #in
\t\t}
\t}
}
"""

CPP_LOCAL_VAR = """
#include "CATOsmSUHandler.h"
void CreateProto() {
    CATUnicodeString storageName = "ABProtoCatalog.CATfct";
    CATUnicodeString clientId    = "CADEDS";
    CATUnicodeString startupType = "ProtoSolidFeature";
    CATOsmSUHandler suHandler(startupType, clientId, storageName);
}
"""

with tempfile.TemporaryDirectory() as td:
    ws = Path(td)
    fw = _make_fw(ws, "ABProto", "ABProtoCatalog.osm", AB_OSM_V1, CPP_LOCAL_VAR)
    fct_path = fw / "CNext" / "resources" / "graphic" / "ABProtoCatalog.CATfct"

    res1 = compile_osm_catalogs(ws)
    check("fresh A+B compile ok", res1["ok"] is True, str(res1.get("errors")))
    check("fresh A+B status compiled", res1["status"] == "compiled", res1["status"])
    check("ABProtoCatalog.CATfct created", fct_path.exists() and fct_path.stat().st_size > 0)
    check(
        "client_id resolved from C++ local var",
        res1["details"][0].get("client_id_source") == "source",
        str(res1["details"]),
    )

    sync1 = sync_runtime_view(ws)
    rv_fct = ws / "win_b64" / "resources" / "graphic" / "ABProtoCatalog.CATfct"
    check("runtime view sync ok", sync1["ok"] is True)
    check("runtime view contains compiled .CATfct", rv_fct.exists() and rv_fct.read_bytes() == fct_path.read_bytes())

    d1 = _describe_catalog(fct_path, "CADEDS")
    check("described A+B catalog RC=0", d1["returncode"] == 0, d1["output"])
    p1 = _parse_osm_document(d1["text"])
    f1_map = {f["name"]: f for f in p1["containers"][0]["features"]}
    check("contains A-class and both B-class startups",
          set(f1_map) == {"ProtoSolidFeature", "ProtoToolSet", "ProtoToolElem"},
          str(sorted(f1_map)))
    uuid_solid_v1 = f1_map["ProtoSolidFeature"]["uuid"]
    mlc_solid_v1 = f1_map["ProtoSolidFeature"]["mlc_version"]
    check("initial #uuid assigned", bool(uuid_solid_v1))
    check("initial #mlc::version=1.", "1." in mlc_solid_v1, mlc_solid_v1)

    print()
    print("=" * 64)
    print("  2. Idempotent Skip on Non-Semantic Edits")
    print("=" * 64)

    hash_before_skip = _sha256(fct_path)
    mtime_before_skip = fct_path.stat().st_mtime_ns
    AB_OSM_NOOP = """// updated comment only
document ABProtoCatalog.CATfct {
\thistory("other","","2026-12-03 12:00",9., 0u99999999-0000-0001-0000000000000009)
\tcheck_revision(0u99999999-0000-0001-0000000000000009)
\tcontainer RootCont #root {
\t\tfeature `ProtoSolidFeature` MechanicalFormFeature#65@MechMod.feat #startup #backup_startup(FeatureBackUpGeoElem3D#110@MechMod.feat) {
\t\t\tspecobject Profile #in
\t\t\tint Mode #in
\t\t}
\t\tfeature ProtoToolSet MechanicalSet#129@MechMod.feat #startup {
\t\t\tstring `ToolLabel` #in
\t\t}
\t\tfeature ProtoToolElem MechanicalElement#127@MechMod.feat #startup {
\t\t\tdouble Tolerance #in
\t\t}
\t}
}
"""
    osm_path = fw / "CNext" / "resources" / "graphic" / "ABProtoCatalog.osm"
    osm_path.write_text(AB_OSM_NOOP, encoding="utf-8")

    res_skip = compile_osm_catalogs(ws)
    check("idempotent skip ok", res_skip["ok"] is True, str(res_skip.get("errors")))
    check("idempotent skip status", res_skip["status"] == "skipped", res_skip["status"])
    check("catalog bytes unchanged", _sha256(fct_path) == hash_before_skip)
    check("catalog mtime unchanged", fct_path.stat().st_mtime_ns == mtime_before_skip)

    print()
    print("=" * 64)
    print("  3. Incremental Update (Add Attr + Add StartUp)")
    print("=" * 64)

    AB_OSM_INC = """document `ABProtoCatalog.CATfct` {
\tcontainer `RootCont` #root {
\t\tfeature ProtoSolidFeature MechanicalFormFeature#65@`MechMod.feat` #startup #backup_startup(`FeatureBackUpGeoElem3D`#110@`MechMod.feat`) {
\t\t\tspecobject Profile #in
\t\t\tint Mode #in
\t\t\tdouble ExtraDepth #in
\t\t}
\t\tfeature ProtoToolSet MechanicalSet@`MechMod.feat` #startup {
\t\t\tstring ToolLabel #in
\t\t}
\t\tfeature ProtoToolElem MechanicalElement@`MechMod.feat` #startup {
\t\t\tdouble Tolerance #in
\t\t}
\t\tfeature ProtoExtraElem MechanicalElement@`MechMod.feat` #startup {
\t\t\tint Priority #in
\t\t}
\t}
}
"""
    osm_path.write_text(AB_OSM_INC, encoding="utf-8")
    res_inc = compile_osm_catalogs(ws)
    check("incremental update ok", res_inc["ok"] is True, str(res_inc.get("errors")))
    check("incremental mode recorded",
          res_inc["details"][0].get("mode") == "incremental",
          str(res_inc["details"]))

    d2 = _describe_catalog(fct_path, "CADEDS")
    p2 = _parse_osm_document(d2["text"])
    f2_map = {f["name"]: f for f in p2["containers"][0]["features"]}
    check("existing #uuid preserved on incremental update",
          f2_map["ProtoSolidFeature"]["uuid"] == uuid_solid_v1,
          f"{f2_map['ProtoSolidFeature']['uuid']} vs {uuid_solid_v1}")
    check("#mlc::version incremented to 2.",
          "2." in f2_map["ProtoSolidFeature"]["mlc_version"],
          f2_map["ProtoSolidFeature"]["mlc_version"])
    check("new attribute ExtraDepth present",
          any("ExtraDepth" in s for s in f2_map["ProtoSolidFeature"]["statements"]))
    check("new startup ProtoExtraElem present", "ProtoExtraElem" in f2_map)

    print()
    print("=" * 64)
    print("  4. Deletion Guard (force=False rejects, force=True rebuilds)")
    print("=" * 64)

    hash_before_del = _sha256(fct_path)
    AB_OSM_DEL = """document `ABProtoCatalog.CATfct` {
\tcontainer `RootCont` #root {
\t\tfeature ProtoSolidFeature MechanicalFormFeature#65@`MechMod.feat` #startup #backup_startup(`FeatureBackUpGeoElem3D`#110@`MechMod.feat`) {
\t\t\tspecobject Profile #in
\t\t}
\t\tfeature ProtoToolSet MechanicalSet@`MechMod.feat` #startup {
\t\t\tstring ToolLabel #in
\t\t}
\t}
}
"""
    osm_path.write_text(AB_OSM_DEL, encoding="utf-8")
    res_del_block = compile_osm_catalogs(ws, force=False)
    check("deletion with force=False fails", res_del_block["ok"] is False)
    check("error explains additive-only constraint",
          any("additive-only" in e and "--force" in e for e in res_del_block["errors"]),
          str(res_del_block["errors"]))
    check("original .CATfct preserved untouched", _sha256(fct_path) == hash_before_del)

    res_del_force = compile_osm_catalogs(ws, force=True)
    check("deletion with force=True succeeds", res_del_force["ok"] is True, str(res_del_force.get("errors")))
    check("force mode recorded as rebuild",
          res_del_force["details"][0].get("mode") == "rebuild",
          str(res_del_force["details"]))
    d3 = _describe_catalog(fct_path, "CADEDS")
    p3 = _parse_osm_document(d3["text"])
    f3_map = {f["name"]: f for f in p3["containers"][0]["features"]}
    check("deleted startups removed after force rebuild",
          set(f3_map) == {"ProtoSolidFeature", "ProtoToolSet"},
          str(sorted(f3_map)))
    check("deleted attribute Mode removed after force rebuild",
          not any("Mode" in s for s in f3_map["ProtoSolidFeature"]["statements"]))

    print()
    print("=" * 64)
    print("  5. Invalid OSM Rejection Without Overwriting Existing Catalog")
    print("=" * 64)

    hash_stable = _sha256(fct_path)
    BAD_CM_OSM = """document `ABProtoCatalog.CATfct` {
\tcontainer `RootCont` #root {
\t\tcatalog_manager `MechMod.feat`
\t\tfeature ProtoSolidFeature MechanicalFormFeature#65@`MechMod.feat` #startup {
\t\t\tspecobject Profile #in
\t\t}
\t}
}
"""
    osm_path.write_text(BAD_CM_OSM, encoding="utf-8")
    res_cm = compile_osm_catalogs(ws)
    check("new catalog_manager rejected by CATfctEditorAssistant", res_cm["ok"] is False)
    check("existing .CATfct untouched after catalog_manager error", _sha256(fct_path) == hash_stable)

    osm_path.write_text("document `WrongName.CATfct` {\n\tcontainer `RootCont` #root {}\n}\n", encoding="utf-8")
    res_name = compile_osm_catalogs(ws)
    check("mismatched document name rejected", res_name["ok"] is False)
    check("existing .CATfct untouched after name mismatch", _sha256(fct_path) == hash_stable)

    osm_path.write_text("not valid osm {{{", encoding="utf-8")
    res_syn = compile_osm_catalogs(ws)
    check("broken OSM syntax rejected", res_syn["ok"] is False)
    check("existing .CATfct untouched after syntax error", _sha256(fct_path) == hash_stable)


print()
print("=" * 64)
print("  6. client_id Binary (Unpadded Base64) & Source Fallback")
print("=" * 64)

with tempfile.TemporaryDirectory() as td:
    td_path = Path(td)
    # Synthetic binary containing unpadded base64 "U0FNUExFUw" ("SAMPLES") + "#\x00"
    marker = b"ZnVsbF9hY2Nlc3NfcGFzc3dvcmQ\x0e\x00\x00\x00"
    payload = b"U0FNUExFUw"
    blob = b"\x00\x01HEADER" + marker + struct.pack("<I", len(payload)) + payload + b"#\x00TAIL"
    syn_fct = td_path / "SynSamples.CATfct"
    syn_fct.write_bytes(blob)
    check("extracts unpadded base64 SAMPLES from synthetic .CATfct",
          _extract_client_id_from_catfct(syn_fct) == "SAMPLES")

    # Also test real B28 CAAPriFormFeature.CATfct if present
    official_fct = Path(r"C:\Program Files\Dassault Systemes\B28\CAADoc\CAAPartInterfaces.edu\CNext\resources\graphic\CAAPriFormFeature.CATfct")
    if official_fct.exists():
        check("extracts SAMPLES from real B28 CAAPriFormFeature.CATfct",
              _extract_client_id_from_catfct(official_fct) == "SAMPLES")

    # Source extraction: 2-arg and local-var 3-arg
    fw_src = td_path / "SrcProbe.edu"
    mod_src = fw_src / "SrcMod.m" / "src"
    mod_src.mkdir(parents=True)
    (mod_src / "TwoArg.cpp").write_text(
        'CATOsmSUHandler h("MyFeat@TwoArgCat.CATfct", "MYID2");\n',
        encoding="utf-8",
    )
    check("extracts client_id from 2-arg CATOsmSUHandler",
          _extract_client_id_from_sources(fw_src, "TwoArgCat.CATfct") == "MYID2")


print()
print("=" * 64)
print("  7. build_workspace Integration (Failure Skips sync_runtime_view)")
print("=" * 64)

with tempfile.TemporaryDirectory() as td:
    ws = Path(td)
    fw = ws / "MockBuild.edu"
    (fw / "IdentityCard").mkdir(parents=True)
    (fw / "IdentityCard" / "IdentityCard.xml").write_text("<codeFramework/>", encoding="utf-8")
    (fw / "IdentityCard" / "IdentityCard.h").write_text("// ic", encoding="utf-8")
    (fw / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=NONE\n", encoding="utf-8")
    mod = fw / "MockMod.m"
    mod.mkdir()
    (mod / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY\n", encoding="utf-8")
    bin_dir = ws / "win_b64" / "code" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "MockMod.dll").write_bytes(b"MZ" + b"\x00" * 2048)

    fake_bat = ws / "fake_build.bat"
    fake_bat.write_text("@echo off\n", encoding="ascii")
    dll_path = bin_dir / "MockMod.dll"

    def _fake_mkmk(*_args, **_kwargs):
        # Touch DLL during simulated mkmk execution so verify_build sees a fresh artifact.
        dll_path.write_bytes(b"MZ" + b"\x00" * 2048)
        return mock.Mock(returncode=0, stdout=b"EXIT_CODE=0\n", stderr=b"")

    with mock.patch.object(build_mod.CAAEnvironment, "load_config", return_value=True), \
         mock.patch.object(build_mod.CAAEnvironment, "get_architecture", return_value="win_b64"), \
         mock.patch.object(build_mod.CAAEnvironment, "build_time_command", return_value=(["cmd", "/c", str(fake_bat)], "mkmk -a")), \
         mock.patch("build.setup_prerequisite_path", return_value={"status": "success"}), \
         mock.patch("build._ensure_identity_cards_for_build", return_value={"status": "ok"}), \
         mock.patch("build.subprocess.run", side_effect=_fake_mkmk), \
         mock.patch("build.compile_osm_catalogs", return_value={
             "ok": False,
             "status": "failed",
             "compiled": [],
             "skipped": [],
             "failed": ["Mock.CATfct"],
             "errors": ["Mock.CATfct: synthetic error"],
             "details": [],
         }), \
         mock.patch("build.sync_runtime_view") as mock_sync:
        res_fail = build_workspace(ws, skip_gate=True)
        check("build_workspace returns failed_verification on catalog error",
              res_fail["status"] == "failed_verification", res_fail["status"])
        check("catalog error surfaced in message",
              "OSM catalog verification failed" in res_fail["message"], res_fail["message"])
        check("verification envelope failed",
              res_fail["verification"]["envelope_status"] == "failed")
        check("sync_runtime_view NOT called when catalog fails",
              mock_sync.call_count == 0, f"call_count={mock_sync.call_count}")

    # Also verify no_osm path still syncs normally
    fake_bat.write_text("@echo off\n", encoding="ascii")
    with mock.patch.object(build_mod.CAAEnvironment, "load_config", return_value=True), \
         mock.patch.object(build_mod.CAAEnvironment, "get_architecture", return_value="win_b64"), \
         mock.patch.object(build_mod.CAAEnvironment, "build_time_command", return_value=(["cmd", "/c", str(fake_bat)], "mkmk -a")), \
         mock.patch("build.setup_prerequisite_path", return_value={"status": "success"}), \
         mock.patch("build._ensure_identity_cards_for_build", return_value={"status": "ok"}), \
         mock.patch("build.subprocess.run", side_effect=_fake_mkmk), \
         mock.patch("build.compile_osm_catalogs", return_value={
             "ok": True,
             "status": "no_osm",
             "compiled": [],
             "skipped": [],
             "failed": [],
             "errors": [],
             "details": [],
         }), \
         mock.patch("build.sync_runtime_view", return_value={"synced": [], "errors": [], "ok": True}) as mock_sync_ok:
        res_ok = build_workspace(ws, skip_gate=True)
        check("build_workspace returns success when no_osm",
              res_ok["status"] == "success", res_ok["status"])
        check("sync_runtime_view called on success", mock_sync_ok.call_count == 1)


print()
print("=" * 64)
print(f"  RESULT: {passed}/{total} checks passed")
print("=" * 64)
if passed != total:
    print("  >>> FAILURES PRESENT <<<")
    sys.exit(1)
print("  >>> ALL OSM CATALOG COMPILE TESTS PASSED <<<")
