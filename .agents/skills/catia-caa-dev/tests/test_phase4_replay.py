#!/usr/bin/env python3
"""
Phase 4: Declarative Desensitized Fault Replay Suite
====================================================
Each case records:
  - id / title
  - expected_route
  - allowed_side_effects
  - expected_outcome
  - failure_criterion

These replay real defects discovered across Phases 1-3 and the live FSWorkspaces
probe so regressions are caught immediately without touching real CATIA.
"""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from cade import cmd_edit_logic  # noqa: E402
from kernel import Kernel  # noqa: E402
import pack_runtime as pr  # noqa: E402
import run as run_mod  # noqa: E402

REPLAY_CASES = [
    {
        "id": "RPL-01",
        "title": "Read-only CATIA status query must not launch CNEXT",
        "expected_route": "analyze/status_query",
        "allowed_side_effects": [],
        "expected_outcome": "read_only=True, side_effect_performed=False, action_required=develop",
        "failure_criterion": "run.start_catia_runtime is invoked during analyze",
    },
    {
        "id": "RPL-02",
        "title": "start_catia preview must return pending_execution with zero side effects",
        "expected_route": "develop/start_catia (preview=True)",
        "allowed_side_effects": [],
        "expected_outcome": "status=pending_execution, no launch",
        "failure_criterion": "run.start_catia_runtime is invoked when preview=True",
    },
    {
        "id": "RPL-03",
        "title": "edit-logic registration without content-file must preserve raw mixed EOL bytes",
        "expected_route": "cli/edit-logic (register)",
        "allowed_side_effects": ["backup_manifest", "intent_claim"],
        "expected_outcome": "status=registered, written=False, exact bytes and mtime preserved",
        "failure_criterion": "target file bytes or mtime change",
    },
    {
        "id": "RPL-04",
        "title": "pack_runtime blocks dirty repo by default, marks RELEASE.json releasable=false, excludes __pycache__/*.pyc/*.prev.*",
        "expected_route": "cli/pack-runtime",
        "allowed_side_effects": ["zip_write_when_allowed"],
        "expected_outcome": "blocked without allow_dirty; releasable=false in RELEASE.json when allowed; cache/prev excluded",
        "failure_criterion": "dirty repo emits releasable=true or leaks __pycache__/*.pyc/*.prev.*",
    },
    {
        "id": "RPL-05",
        "title": "verify_module_loaded distinguishes stale same-name DLL from deferred/not-loaded",
        "expected_route": "runtime/verify_module_loaded (L3)",
        "allowed_side_effects": [],
        "expected_outcome": "FAIL + stale_same_name_dll or not_loaded_possibly_deferred",
        "failure_criterion": "wrong path or absent DLL returns PASS or conflated reason",
    },
]


class TestPhase4FaultReplay(unittest.TestCase):
    def test_rpl01_readonly_status_query_no_launch(self):
        with tempfile.TemporaryDirectory() as td:
            k = Kernel(Path(td))
            with patch("run.check_catia_running", return_value={"status": "stopped"}) as mock_chk, \
                 patch("run.start_catia_runtime") as mock_st:
                res = k.execute("analyze", "查看CATIA")
            self.assertGreaterEqual(mock_chk.call_count, 1)
            self.assertEqual(mock_st.call_count, 0)
            self.assertTrue(res.get("read_only"))
            self.assertFalse(res.get("side_effect_performed"))
            self.assertEqual(res.get("action_required"), "develop")

    def test_rpl02_start_catia_preview_zero_side_effect(self):
        with tempfile.TemporaryDirectory() as td:
            k = Kernel(Path(td))
            with patch("run.start_catia_runtime") as mock_st:
                res = k.execute("develop", "打开CATIA", preview=True)
            self.assertEqual(mock_st.call_count, 0)
            self.assertEqual(res.get("status"), "pending_execution")

    def test_rpl03_edit_logic_register_preserves_mixed_eol(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "ws"
            mod_src = ws / "DemoFw.edu" / "DemoMod.m" / "src"
            mod_src.mkdir(parents=True)
            target = mod_src / "Demo.cpp"
            raw = b"\xef\xbb\xbf// line1\r\nint x = 1;\n// no trailing newline"
            target.write_bytes(raw)
            mtime_before = target.stat().st_mtime_ns
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cmd_edit_logic([
                    "--file", "DemoFw.edu/DemoMod.m/src/Demo.cpp",
                    "--reason", "replay registration check",
                    "--workspace", str(ws),
                ])
            payload = json.loads(buf.getvalue())
            self.assertEqual(rc, 0)
            self.assertEqual(payload.get("status"), "registered")
            self.assertFalse(payload.get("written"))
            self.assertTrue(payload.get("rollback_id"))
            self.assertEqual(target.read_bytes(), raw)
            self.assertEqual(target.stat().st_mtime_ns, mtime_before)

    def test_rpl04_pack_runtime_dirty_and_hygiene(self):
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "ws"
            out = Path(td) / "out"
            bin_dir = ws / "win_b64" / "code" / "bin"
            dict_dir = ws / "win_b64" / "code" / "dictionary"
            td_dir = ws / "ToolsData"
            cache_dir = td_dir / "sidecar" / "__pycache__"
            for d in (bin_dir, dict_dir, cache_dir):
                d.mkdir(parents=True, exist_ok=True)
            (bin_dir / "Demo.dll").write_bytes(b"DEMO")
            (dict_dir / "Demo.dico").write_text("Demo\tIDemo\tlibDemo\n", encoding="utf-8")
            (td_dir / "cfg.json").write_text("{}", encoding="utf-8")
            (td_dir / "BOMTemplate.prev.xlsx").write_bytes(b"PREV")
            (cache_dir / "x.cpython-312.pyc").write_bytes(b"PYC")
            (td_dir / "sidecar" / "y.pyc").write_bytes(b"PYC")

            subprocess.run(["git", "init"], cwd=str(ws), capture_output=True, check=True)
            manifest = pr.load_pack_manifest(_write_manifest(Path(td) / "m.json"))

            blocked = pr.execute_pack_runtime(ws, manifest, out / "blocked.zip")
            self.assertEqual(blocked["status"], "blocked")
            self.assertFalse((out / "blocked.zip").exists())

            allowed = pr.execute_pack_runtime(ws, manifest, out / "dirty.zip", allow_dirty=True)
            self.assertEqual(allowed["status"], "success")
            self.assertFalse(allowed["releasable"])
            with zipfile.ZipFile(out / "dirty.zip", "r") as zf:
                names = set(zf.namelist())
                self.assertNotIn("ToolsData/BOMTemplate.prev.xlsx", names)
                self.assertNotIn("ToolsData/sidecar/__pycache__/x.cpython-312.pyc", names)
                self.assertNotIn("ToolsData/sidecar/y.pyc", names)
                meta = json.loads(zf.read("RELEASE.json").decode("utf-8"))
                self.assertFalse(meta["releasable"])

    def test_rpl05_l3_stale_vs_deferred(self):
        with tempfile.TemporaryDirectory() as td:
            exp = Path(td) / "ws" / "win_b64" / "code" / "bin" / "Demo.dll"
            stale = Path(td) / "other" / "Demo.dll"
            with patch.object(run_mod, "get_process_loaded_modules", return_value=([str(stale)], True)):
                st1, ev1 = run_mod.verify_module_loaded(999, exp)
            self.assertEqual(st1, "FAIL")
            self.assertEqual(ev1["failure_kind"], "stale_same_name_dll")

            with patch.object(run_mod, "get_process_loaded_modules", return_value=([str(Path(td) / "kernel32.dll")], True)):
                st2, ev2 = run_mod.verify_module_loaded(999, exp)
            self.assertEqual(st2, "FAIL")
            self.assertEqual(ev2["failure_kind"], "not_loaded_possibly_deferred")


def _write_manifest(path: Path) -> Path:
    path.write_text(
        json.dumps({
            "schema_version": 1,
            "package_name": "ReplayRuntime",
            "arch": "win_b64",
            "required_sections": ["dlls", "dictionary"],
            "tools_data": [{"src": "ToolsData", "dest": "ToolsData", "readonly": True, "required": True}],
        }),
        encoding="utf-8",
    )
    return path


def main() -> int:
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestPhase4FaultReplay)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    passed = result.testsRun - len(result.failures) - len(result.errors)
    print(f"Phase 4 Fault Replay: {passed}/{result.testsRun} passed ({len(REPLAY_CASES)} cases)")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
