#!/usr/bin/env python3
"""
Phase 3 Delivery & Runtime Evidence Test Suite
==============================================
Pure stdlib, isolated temp workspaces (zero CNEXT/CATIA dependency):
  1. Change-to-build traceability (SHA-256 digests, toolchain flags, unique vs
     ambiguous backup manifest linking, provenance_audit_state isolation)
  2. L3 module verification diagnostics (exact path + duplicate copy warning,
     stale_same_name_dll, not_loaded_possibly_deferred)
  3. pack_runtime versioned manifest packaging (excludes debug/cache, blocks
     missing required sections, dirty workspace, digest mismatch; computes
     previous-zip diff; verifies CRC + SHA-256 readback; readonly ToolsData)
  4. Resumable delivery state (never re-applies completed changes, reuses valid
     built artifacts, invalidates built on source_rev drift or DLL mismatch)
"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SKILL_ROOT = Path(__file__).parent.parent
SKILLS_DIR = SKILL_ROOT / "skills"
if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

import build as build_mod
import maintenance_context as mc
import pack_runtime as pr
import run as run_mod


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestPhase3Traceability(unittest.TestCase):
    def test_extract_toolchain_flags_sanitizes_and_dedups(self):
        sample = """
        cl.exe /O2 /Zi /MD /EHsc /W3 /I C:\\secret\\path foo.cpp
        cl.exe /O2 /MD /W3 bar.cpp
        link.exe /DLL /DEBUG /MACHINE:X64 /OPT:REF /OUT:foo.dll foo.obj
        """
        flags = build_mod._extract_toolchain_flags(sample)
        self.assertEqual(flags["compiler"], ["/EHsc", "/MD", "/O2", "/W3", "/Zi"])
        self.assertEqual(flags["linker"], ["/DEBUG", "/DLL", "/MACHINE:X64", "/OPT:REF"])
        self.assertNotIn("secret", json.dumps(flags))

    def test_collect_toolchain_flags_reads_mkdata_sanitizes_and_falls_back(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            # Empty workspace -> unavailable
            empty = build_mod._collect_toolchain_flags(ws, "step: compilation\nno flags here\n")
            self.assertEqual(empty["source"], "unavailable")
            self.assertEqual(empty["compiler"], [])
            self.assertEqual(empty["linker"], [])

            # Output only -> mkmk_output
            out_only = build_mod._collect_toolchain_flags(ws, "cl.exe /O2 /EHsc foo.cpp\n")
            self.assertEqual(out_only["source"], "mkmk_output")
            self.assertEqual(out_only["compiler"], ["/EHsc", "/O2"])

            # Create real-shaped B28 .mkdata.mk with secret/path keys
            mk_dir = ws / "Fw.edu" / "ModA.m" / "Objects" / "win_b64"
            mk_dir.mkdir(parents=True)
            (mk_dir / ".mkdata.mk").write_text(
                "\n".join([
                    r"MODPATH=D:\secret\workspace\Fw.edu\ModA.m",
                    r"MOD_INCPATH=D:\secret\inc",
                    r"LOCAL_CCFLAGS=/EHsc /W3 /IC:/secret/dir /FOD:\secret\obj",
                    "LOCAL_LDFLAGS=/DEBUG /MACHINE:X64 /OUT:C:/secret/ModA.dll",
                    "USE_PDB_FILE=YES",
                    "BUILT_OBJECT_TYPE=SHARED LIBRARY",
                    "TARGET_DYNLINK=link1st link2nd",
                    "MKMK_DEBUG=",
                    "LINK_WITH=JS0GROUP JS0FM CATApplicationFrame",
                    "REAL_LINK_WITH=JS0GROUP JS0FM CATApplicationFrame CATOmx",
                    r"M_JS0GROUP=mkSharedLibrary \"C:\secret\JS0GROUP.m\"",
                ]),
                encoding="utf-8",
            )
            mk_only = build_mod._collect_toolchain_flags(
                ws, "step: compilation\n# make: Fw.edu\\ModA.m\n", touched_modules=["ModA"]
            )
            self.assertEqual(mk_only["source"], "mkdata.mk")
            self.assertEqual(mk_only["compiler"], ["/EHsc", "/W3"])
            self.assertEqual(mk_only["linker"], ["/DEBUG", "/MACHINE:X64"])
            self.assertEqual(mk_only["settings"]["USE_PDB_FILE"], "YES")
            self.assertEqual(mk_only["settings"]["BUILT_OBJECT_TYPE"], "SHARED LIBRARY")
            self.assertEqual(mk_only["settings"]["TARGET_DYNLINK"], "link1st link2nd")
            self.assertNotIn("MKMK_DEBUG", mk_only["settings"])
            self.assertEqual(mk_only["modules_scanned"], ["ModA.m"])
            self.assertEqual(mk_only["link_with_count"], 3)
            self.assertEqual(mk_only["real_link_with_count"], 4)
            self.assertNotIn("secret", json.dumps(mk_only).lower())

            # Merged source
            merged = build_mod._collect_toolchain_flags(
                ws, "cl.exe /O2 foo.cpp\n", target_module="ModA.m"
            )
            self.assertEqual(merged["source"], "mkmk_output+mkdata.mk")
            self.assertEqual(merged["compiler"], ["/EHsc", "/O2", "/W3"])

            line = build_mod._format_toolchain_flags_log_line(mk_only)
            self.assertIn("source=mkdata.mk", line)
            self.assertIn("USE_PDB_FILE=YES", line)
            self.assertIn("link_with=3", line)
            self.assertNotIn("secret", line.lower())

    def test_resolve_unique_change_link_unique_vs_ambiguous_vs_none(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            # 0 manifests
            r0 = mc.resolve_unique_change_link(ws, "ModA.m")
            self.assertIsNone(r0["rollback_id"])
            self.assertEqual(r0["reason"], "no_matching_change_manifest")

            # 1 matching manifest
            b1 = ws / ".cade" / "backups" / "bk_001"
            b1.mkdir(parents=True)
            (b1 / "manifest.json").write_text(
                json.dumps({"backup_id": "bk_001", "changeset_id": "cs_1", "files": ["Fw.edu/ModA.m/src/A.cpp"]}),
                encoding="utf-8",
            )
            r1 = mc.resolve_unique_change_link(ws, "ModA.m")
            self.assertEqual(r1["rollback_id"], "bk_001")
            self.assertEqual(r1["changeset_id"], "cs_1")
            self.assertEqual(r1["reason"], "unique_manifest_match")

            # 2 matching manifests -> must refuse auto-link
            b2 = ws / ".cade" / "backups" / "bk_002"
            b2.mkdir(parents=True)
            (b2 / "manifest.json").write_text(
                json.dumps({"backup_id": "bk_002", "files": ["Fw.edu/ModA.m/src/B.cpp"]}),
                encoding="utf-8",
            )
            r2 = mc.resolve_unique_change_link(ws, "ModA.m")
            self.assertIsNone(r2["rollback_id"])
            self.assertEqual(r2["reason"], "ambiguous_multiple_change_manifests")
            self.assertEqual(r2["candidate_count"], 2)

            # Explicit ID still honored
            r3 = mc.resolve_unique_change_link(ws, "ModA.m", rollback_id="bk_002")
            self.assertEqual(r3["rollback_id"], "bk_002")
            self.assertEqual(r3["reason"], "declared")

    def test_attach_build_result_preserves_digests_and_does_not_fake_provenance_pass(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            ctx = mc.MaintenanceContext(
                task_id="t1",
                workspace=str(ws),
                target_module="ModA.m",
                original_request="fix",
            )
            mc.save_context(ctx)

            build_res = {
                "status": "success",
                "duration_seconds": 1.2,
                "errors": [],
                "source_rev": "a" * 40,
                "toolchain_flags": {"compiler": ["/O2"], "linker": ["/DLL"]},
                "verification": {
                    "dlls": [{"name": "ModA.dll", "size": 2048, "sha256": "deadbeef" * 8}]
                },
                "provenance_audit": {"audit_state": "NOT_EVALUATED"},
            }
            updated = mc.attach_build_result(ws, build_res, target_module="ModA.m")
            self.assertIsNotNone(updated)
            rec = updated.build_results[-1]
            self.assertEqual(rec["source_rev"], "a" * 40)
            self.assertEqual(rec["dll_digests"]["ModA.dll"], "deadbeef" * 8)
            self.assertEqual(rec["toolchain_flags"], {"compiler": ["/O2"], "linker": ["/DLL"]})
            self.assertEqual(rec["provenance_audit_state"], "NOT_EVALUATED")
            self.assertEqual(rec["change_link_reason"], "no_matching_change_manifest")


class TestPhase3RuntimeL3Diagnostics(unittest.TestCase):
    def test_exact_match_reports_duplicate_same_name_paths(self):
        with tempfile.TemporaryDirectory() as td:
            exp = Path(td) / "ws" / "win_b64" / "code" / "bin" / "ModA.dll"
            other = Path(td) / "old" / "ModA.dll"
            exp.parent.mkdir(parents=True)
            other.parent.mkdir(parents=True)
            exp.write_bytes(b"new")
            other.write_bytes(b"old")
            with patch.object(run_mod, "get_process_loaded_modules", return_value=([str(exp), str(other)], True)):
                status, ev = run_mod.verify_module_loaded(1234, exp)
            self.assertEqual(status, "PASS")
            self.assertEqual(ev["duplicate_same_name_paths"], [str(other)])
            self.assertEqual(ev["expected_dll_sha256"], _sha256(b"new"))

    def test_stale_same_name_dll_distinct_from_deferred_load(self):
        with tempfile.TemporaryDirectory() as td:
            exp = Path(td) / "ws" / "win_b64" / "code" / "bin" / "ModA.dll"
            stale = Path(td) / "stale" / "ModA.dll"
            with patch.object(run_mod, "get_process_loaded_modules", return_value=([str(stale)], True)):
                status, ev = run_mod.verify_module_loaded(1234, exp)
            self.assertEqual(status, "FAIL")
            self.assertEqual(ev["failure_kind"], "stale_same_name_dll")
            self.assertEqual(ev["same_name_loaded_paths"], [str(stale)])

            with patch.object(run_mod, "get_process_loaded_modules", return_value=([str(Path(td) / "kernel32.dll")], True)):
                status2, ev2 = run_mod.verify_module_loaded(1234, exp)
            self.assertEqual(status2, "FAIL")
            self.assertEqual(ev2["failure_kind"], "not_loaded_possibly_deferred")
            self.assertEqual(ev2["same_name_loaded_paths"], [])


class TestPhase3PackRuntimeAndResume(unittest.TestCase):
    def _build_fixture_ws(self, root: Path) -> Path:
        bin_dir = root / "win_b64" / "code" / "bin"
        dict_dir = root / "win_b64" / "code" / "dictionary"
        pic_dir = root / "win_b64" / "code" / "productIC"
        res_dir = root / "win_b64" / "resources" / "msgcatalog"
        td_dir = root / "ToolsData"
        for d in (bin_dir, dict_dir, pic_dir, res_dir, td_dir):
            d.mkdir(parents=True, exist_ok=True)
        (bin_dir / "ModA.dll").write_bytes(b"DLL_V1" * 200)
        (bin_dir / "ModA.pdb").write_bytes(b"PDB_DEBUG")
        (bin_dir / "BomFieldCache.json").write_text("{}", encoding="utf-8")
        (dict_dir / "ModA.dico").write_text("ModA\tIModA\tlibModA\n", encoding="utf-8")
        (pic_dir / "ModA.xml").write_text("<ic/>", encoding="utf-8")
        (res_dir / "ModA.CATNls").write_text("Title = \"ModA\";\n", encoding="utf-8")
        (td_dir / "cfg.json").write_text("{\"k\":1}\n", encoding="utf-8")
        (td_dir / "BOMTemplate.prev.xlsx").write_bytes(b"PREV")
        pycache = td_dir / "helper" / "__pycache__"
        pycache.mkdir(parents=True, exist_ok=True)
        (pycache / "mod.cpython-312.pyc").write_bytes(b"PYC")
        (td_dir / "helper" / "loose.pyc").write_bytes(b"PYC")
        return root

    def _manifest(self, **overrides) -> dict:
        base = {
            "schema_version": 1,
            "package_name": "TestRuntime",
            "arch": "win_b64",
            "required_sections": ["dlls", "dictionary"],
            "tools_data": [
                {"src": "ToolsData", "dest": "ToolsData", "readonly": True, "required": True},
            ],
        }
        base.update(overrides)
        return base

    def test_pack_excludes_debug_cache_embeds_release_and_diffs_previous(self):
        with tempfile.TemporaryDirectory() as td:
            ws = self._build_fixture_ws(Path(td) / "ws")
            out_dir = Path(td) / "out"
            m_path = Path(td) / "pack.json"
            m_path.write_text(json.dumps(self._manifest()), encoding="utf-8")
            manifest = pr.load_pack_manifest(m_path)

            zip1 = out_dir / "v1.zip"
            res1 = pr.execute_pack_runtime(ws, manifest, zip1, task_id="rel_001")
            self.assertEqual(res1["status"], "success")
            self.assertTrue(res1["crc_verified"])
            self.assertTrue(res1["releasable"])
            self.assertEqual(res1["payload_file_count"], 5)  # dll + dico + ic + nls + cfg

            with zipfile.ZipFile(zip1, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("RELEASE.txt", names)
                self.assertIn("RELEASE.json", names)
                self.assertNotIn("win_b64/code/bin/ModA.pdb", names)
                self.assertNotIn("win_b64/code/bin/BomFieldCache.json", names)
                self.assertNotIn("ToolsData/BOMTemplate.prev.xlsx", names)
                self.assertNotIn("ToolsData/helper/__pycache__/mod.cpython-312.pyc", names)
                self.assertNotIn("ToolsData/helper/loose.pyc", names)
                rel_json = json.loads(zf.read("RELEASE.json").decode("utf-8"))
                self.assertTrue(rel_json["releasable"])
                rel_txt = zf.read("RELEASE.txt").decode("utf-8")
                self.assertIn("Releasable: true", rel_txt)
                # Read-only unix mode bit set on ToolsData
                td_info = zf.getinfo("ToolsData/cfg.json")
                self.assertEqual((td_info.external_attr >> 16) & 0o222, 0)

            # Mutate DLL and pack v2 with diff vs v1
            (ws / "win_b64" / "code" / "bin" / "ModA.dll").write_bytes(b"DLL_V2" * 210)
            zip2 = out_dir / "v2.zip"
            res2 = pr.execute_pack_runtime(ws, manifest, zip2, previous_zip=zip1)
            self.assertEqual(res2["status"], "success")
            self.assertTrue(res2["diff"]["compared"])
            self.assertEqual(res2["diff"]["changed"], ["win_b64/code/bin/ModA.dll"])
            self.assertEqual(res2["diff"]["unchanged_count"], 4)

    def test_pack_blocks_digest_mismatch_dirty_repo_and_corrupted_crc(self):
        with tempfile.TemporaryDirectory() as td:
            ws = self._build_fixture_ws(Path(td) / "ws")
            out_dir = Path(td) / "out"
            m_path = Path(td) / "pack.json"
            m_path.write_text(json.dumps(self._manifest()), encoding="utf-8")
            manifest = pr.load_pack_manifest(m_path)

            # Expected DLL digest mismatch
            bad_dig = pr.execute_pack_runtime(
                ws, manifest, out_dir / "bad_dig.zip",
                expected_dll_digests={"ModA.dll": "0" * 64},
            )
            self.assertEqual(bad_dig["status"], "blocked")
            self.assertFalse(bad_dig["releasable"])
            self.assertFalse((out_dir / "bad_dig.zip").exists())

            # Dirty git workspace blocked by default, allowed with allow_dirty=True
            subprocess.run(["git", "init"], cwd=str(ws), capture_output=True, check=True)
            dirty_res = pr.execute_pack_runtime(ws, manifest, out_dir / "dirty.zip")
            self.assertEqual(dirty_res["status"], "blocked")
            self.assertFalse(dirty_res["releasable"])

            dirty_ok = pr.execute_pack_runtime(ws, manifest, out_dir / "dirty_ok.zip", allow_dirty=True)
            self.assertEqual(dirty_ok["status"], "success")
            self.assertFalse(dirty_ok["releasable"])  # still NOT formally releasable!
            with zipfile.ZipFile(out_dir / "dirty_ok.zip", "r") as zf:
                rel_json = json.loads(zf.read("RELEASE.json").decode("utf-8"))
                self.assertFalse(rel_json["releasable"])
                self.assertIn("Releasable: false", zf.read("RELEASE.txt").decode("utf-8"))

            # Preview has zero filesystem side effect
            prev_zip = out_dir / "preview.zip"
            prev_res = pr.execute_pack_runtime(ws, manifest, prev_zip, allow_dirty=True, preview=True)
            self.assertEqual(prev_res["status"], "pending_execution")
            self.assertFalse(prev_res["side_effect_performed"])
            self.assertFalse(prev_zip.exists())

            # CRC failure blocks output replacement
            with patch.object(pr, "_verify_zip_integrity", return_value=(False, ["ZIP CRC failure"])):
                corrupt_zip = out_dir / "corrupt.zip"
                corrupt_res = pr.execute_pack_runtime(ws, manifest, corrupt_zip, allow_dirty=True)
            self.assertEqual(corrupt_res["status"], "failed")
            self.assertFalse(corrupt_zip.exists())

    def test_resume_skips_change_and_invalidates_stale_build(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            state = pr.DeliveryTaskState(
                task_id="task_resume_1",
                workspace=str(ws),
                source_rev="1" * 40,
                steps={
                    "change_applied": {"completed": True},
                    "built": {
                        "completed": True,
                        "source_rev": "1" * 40,
                        "dll_digests": {"ModA.dll": "a" * 64},
                    },
                },
            )
            pr.save_delivery_state(ws, state)

            # Matching rev & digest -> skip change_applied and built, only run packed
            p_ok = pr.plan_resume_steps(
                ws, "task_resume_1",
                current_source_rev="1" * 40,
                current_dll_digests={"ModA.dll": "a" * 64},
            )
            self.assertEqual(p_ok["skip_steps"], ["change_applied", "built"])
            self.assertEqual(p_ok["run_steps"], ["packed"])
            self.assertEqual(p_ok["invalidated_reasons"], [])

            # Drifted source_rev -> still skip change_applied, rebuild + repack
            p_drift = pr.plan_resume_steps(
                ws, "task_resume_1",
                current_source_rev="2" * 40,
                current_dll_digests={"ModA.dll": "a" * 64},
            )
            self.assertEqual(p_drift["skip_steps"], ["change_applied"])
            self.assertEqual(p_drift["run_steps"], ["built", "packed"])
            self.assertTrue(any("source_rev drifted" in r for r in p_drift["invalidated_reasons"]))

            # Changed DLL digest -> still skip change_applied, rebuild + repack
            p_dll = pr.plan_resume_steps(
                ws, "task_resume_1",
                current_source_rev="1" * 40,
                current_dll_digests={"ModA.dll": "b" * 64},
            )
            self.assertEqual(p_dll["skip_steps"], ["change_applied"])
            self.assertEqual(p_dll["run_steps"], ["built", "packed"])
            self.assertTrue(any("DLL digest mismatch" in r for r in p_dll["invalidated_reasons"]))


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    res = runner.run(suite)
    passed = res.testsRun - len(res.failures) - len(res.errors)
    print(f"Phase 3 Delivery: {passed}/{res.testsRun} passed")
    sys.exit(0 if res.wasSuccessful() else 1)
