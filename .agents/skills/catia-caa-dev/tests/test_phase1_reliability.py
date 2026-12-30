#!/usr/bin/env python3
"""
Phase 1 Reliability & Data Protection Regression Tests (R01-R06)
=================================================================
Fault-injection and contract tests verifying:
  R01: Failure/timeout/non-dict/verification propagation in Kernel & token_optimizer
  R02: Atomic ChangeSet writes, rollback completeness & non-silent rollback errors,
       byte-exact preservation of mixed EOL / BOM / GBK / no-trailing-newline
  R03: Read-only analyze() never launches CATIA; preview=True develop() never launches
  R04: test_master.py fails loudly on unmatched --only and never fake-greens code changes
  R05: cade.py edit-logic register-only & byte-identical modes skip disk writes
  R06: sync_agents.sh quotes globs, supports --dry-run, rejects dirty .agents,
       and fails non-zero when .sync_stamp cannot be written

Usage:
    python .agents/skills/catia-caa-dev/tests/test_phase1_reliability.py
"""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

TESTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = TESTS_DIR.parent
SKILLS_DIR = SKILL_ROOT / "skills"
REPO_ROOT = SKILL_ROOT.parent.parent.parent

for p in (str(SKILLS_DIR), str(TESTS_DIR), str(SKILL_ROOT / "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)

PASSED = 0
FAILED = 0


def ck(name: str, cond: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  [PASS] {name}")
    else:
        FAILED += 1
        print(f"  [FAIL] {name}" + (f" — {detail}" if detail else ""))


def _make_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    subprocess.run(["git", "init"], cwd=repo_dir, check=True, capture_output=True, env=env)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True, capture_output=True, env=env)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo_dir, check=True, capture_output=True, env=env)
    agents_dir = repo_dir / ".agents" / "skills" / "catia-caa-dev" / "cache"
    agents_dir.mkdir(parents=True, exist_ok=True)
    (repo_dir / ".agents" / "marker.txt").write_text("clean\n", encoding="utf-8")
    (agents_dir / "header_map.json").write_text("{}", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True, env=env)


def test_r01_outcome_propagation() -> None:
    print("\n── R01: Execution / Verification Failure Propagation ──")
    from token_optimizer import optimize
    from kernel import Kernel

    # 1. token_optimizer must not mark top-level ok=True when execution/verification failed
    for bad_payload, label in [
        ({"status": "ok", "execution": {"status": "error"}, "message": "boom"}, "exec=error"),
        ({"status": "ok", "execution": {"status": "timeout"}, "message": "slow"}, "exec=timeout"),
        ({"status": "ok", "execution": {"status": "failed"}, "message": "nope"}, "exec=failed"),
        ({"status": "ok", "verification": {"status": "failed"}, "message": "bad verify"}, "verif=failed"),
    ]:
        out = optimize(bad_payload)
        ck(f"R01 token_optimizer propagates {label}", out.get("ok") is False, f"got={out}")

    pt = optimize({
        "status": "error",
        "execution": {"status": "timeout"},
        "verification": {"status": "failed"},
        "rollback_status": "rollback_partial",
        "rollback_errors": [{"path": "a.cpp", "error": "locked"}],
        "message": "failed",
    })
    ck(
        "R01 token_optimizer preserves rollback keys & respects P5.4 envelope isolation",
        pt.get("ok") is False
        and "execution" not in pt
        and "verification" not in pt
        and pt.get("rollback_status") == "rollback_partial"
        and len(pt.get("rollback_errors", [])) == 1,
        f"got={pt}",
    )

    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        (ws / "demo.CATScript").write_text("Sub CATMain()\nEnd Sub\n", encoding="utf-8")
        (ws / "params.xml").write_text("<params/>", encoding="utf-8")
        k = Kernel(ws)

        # 2. _handle_build_run start_catia / stop_catia / build / dev / runtime_view / caa_batch
        with patch("run.start_catia_runtime", return_value={"status": "exited", "message": "crashed"}):
            r = k._handle_build_run("启动CATIA", preview=False)
        ck("R01 start_catia exited => error", r.get("status") == "error" and r.get("state") == "failed", f"got={r}")

        with patch("run.start_catia_runtime", return_value="not-a-dict"):
            r = k._handle_build_run("启动CATIA", preview=False)
        ck("R01 start_catia non-dict => error", r.get("status") == "error" and r.get("state") == "failed", f"got={r}")

        with patch("run.start_catia_runtime", return_value={
            "status": "started",
            "execution": {"status": "completed"},
            "verification": {"status": "failed"},
            "message": "verify failed",
        }):
            r = k._handle_build_run("启动CATIA", preview=False)
        ck(
            "R01 start_catia verification=failed => error + passthrough",
            r.get("status") == "error"
            and r.get("verification", {}).get("status") == "failed",
            f"got={r}",
        )

        with patch("run.stop_catia", return_value={
            "status": "stopped",
            "execution": {"status": "timeout"},
            "message": "stop timeout",
        }):
            r = k._handle_build_run("关闭CATIA", preview=False)
        ck(
            "R01 stop_catia execution=timeout => error + passthrough",
            r.get("status") == "error"
            and r.get("execution", {}).get("status") == "timeout",
            f"got={r}",
        )

        with patch("run.check_catia_running", return_value={"status": "stopped"}), \
             patch("build.build_workspace", return_value={"status": "ok", "execution": {"status": "failed"}}):
            r = k._handle_build_run("编译工作区", preview=False)
        ck("R01 build execution=failed => error", r.get("status") == "error" and r.get("state") == "failed", f"got={r}")

        with patch("run.check_catia_running", return_value={"status": "stopped"}), \
             patch("build.incremental_build", return_value={"status": "error", "message": "compile error"}), \
             patch("run.start_catia_runtime") as mock_st:
            r = k._handle_build_run("dev cycle", preview=False)
        ck(
            "R01 dev build failure does not start CATIA",
            r.get("status") == "error" and mock_st.call_count == 0,
            f"got={r}, calls={mock_st.call_count}",
        )

        with patch("run.check_catia_running", return_value={"status": "stopped"}), \
             patch("build.create_runtime_view", return_value={"status": "ok", "verification": {"status": "failed"}}):
            r = k._handle_build_run("创建运行时视图", preview=False)
        ck("R01 runtime_view verification=failed => error", r.get("status") == "error", f"got={r}")

        with patch("run.run_caa_batch", return_value={"status": "success", "execution": {"status": "timeout"}}):
            r = k._handle_build_run("caa_batch params.xml", preview=False)
        ck("R01 caa_batch execution=timeout => error", r.get("status") == "error", f"got={r}")

        # 3. _execute_plan_dict macro / batch / caa_batch reuse _normalize_action_outcome
        from kernel import compute_plan_digest

        def make_plan(action: str, params: dict) -> dict:
            p = {
                "type": "execution_plan",
                "version": 1,
                "action": action,
                "workspace_root": str(ws),
                "parameters": params,
                "file_preconditions": {},
            }
            p["plan_digest"] = compute_plan_digest(p)
            return p

        with patch("run.run_catia_macro", return_value="weird"):
            r = k._execute_plan_dict(make_plan("macro", {"macro_path": "demo.CATScript"}))
        ck("R01 execute_plan macro non-dict => error", r.get("status") == "error", f"got={r}")

        with patch("run.run_catia_batch", return_value={
            "status": "success",
            "execution": {"status": "timeout"},
            "verification": {"status": "failed"},
        }):
            r = k._execute_plan_dict(make_plan("batch", {"batch_script": None}))
        ck(
            "R01 execute_plan batch propagates execution/verification",
            r.get("status") == "error"
            and r.get("execution", {}).get("status") == "timeout"
            and r.get("verification", {}).get("status") == "failed",
            f"got={r}",
        )

        with patch("run.run_caa_batch", return_value={
            "status": "success",
            "execution": {"status": "error"},
        }):
            r = k._execute_plan_dict(make_plan("caa_batch", {"param_file": "params.xml", "dry_run": False, "timeout": 900}))
        ck(
            "R01 execute_plan caa_batch propagates execution=error",
            r.get("status") == "error" and r.get("execution", {}).get("status") == "error",
            f"got={r}",
        )


def test_r02_atomic_changeset_and_preservation() -> None:
    print("\n── R02: Atomic ChangeSet, Rollback & Byte Preservation ──")
    import changeset as cs_mod
    from changeset import ChangeSet

    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        f1 = ws / "a.cpp"
        f2 = ws / "b.cpp"
        orig1 = b"int a = 1;\nint b = 2;\n"
        orig2 = b"int c = 3;\r\nint d = 4;\r\n"
        f1.write_bytes(orig1)
        f2.write_bytes(orig2)

        # 1. Single-file os.replace failure leaves original untouched & no .tmp leftover
        cs = ChangeSet(action="test", description="fail replace")
        cs.add_modify(f1, "int a = 99;\n")
        with patch("changeset.os.replace", side_effect=OSError("disk locked")):
            res = cs.apply(workspace_root=ws)
        tmps = [p.name for p in ws.iterdir() if p.name.endswith(".tmp")]
        ck(
            "R02 atomic write failure preserves original & cleans .tmp",
            res["status"] == "failed" and f1.read_bytes() == orig1 and not tmps,
            f"res={res}, bytes={f1.read_bytes()!r}, tmps={tmps}",
        )

        # 2. Multi-file partial failure rolls back first file cleanly
        cs2 = ChangeSet(action="test", description="partial fail")
        cs2.add_modify(f1, "int a = 42;\nint b = 2;\n")
        cs2.add_modify(f2, "int c = 99;\nint d = 4;\n")
        real_replace = os.replace
        call_count = {"n": 0}

        def fail_second(src, dst):
            call_count["n"] += 1
            if Path(dst).resolve() == f2.resolve():
                raise OSError("simulated second-file failure")
            return real_replace(src, dst)

        with patch("changeset.os.replace", side_effect=fail_second):
            res2 = cs2.apply(workspace_root=ws)
        ck(
            "R02 partial failure rolls back first file cleanly",
            res2["status"] == "failed"
            and res2.get("rollback_status") == "rolled_back"
            and res2.get("rollback_errors") == []
            and f1.read_bytes() == orig1
            and f2.read_bytes() == orig2,
            f"res={res2}",
        )

        # 3. Rollback failure is NOT swallowed — reports rollback_partial + rollback_errors
        cs3 = ChangeSet(action="test", description="partial rollback fail")
        cs3.add_modify(f1, "int a = 7;\n")
        cs3.add_modify(f2, "int c = 8;\n")
        real_atomic = cs_mod._atomic_write_bytes
        write_calls = {"n": 0}

        def fail_second_and_rollback(path, data):
            write_calls["n"] += 1
            if write_calls["n"] == 2:
                raise OSError("write b failed")
            if write_calls["n"] >= 3:
                raise OSError("rollback a failed")
            return real_atomic(path, data)

        with patch("changeset._atomic_write_bytes", side_effect=fail_second_and_rollback):
            res3 = cs3.apply(workspace_root=ws)
        ck(
            "R02 rollback failure reports rollback_partial & errors",
            res3["status"] == "failed"
            and res3.get("rollback_status") == "rollback_partial"
            and len(res3.get("rollback_errors", [])) >= 1
            and any("rollback incomplete" in e.lower() for e in res3.get("errors", [])),
            f"res={res3}",
        )

        # 4. Byte-exact preservation (mixed EOL, UTF-8 BOM, no trailing newline) & skip write
        mixed = ws / "mixed.cpp"
        mixed_bytes = b"\xef\xbb\xbfline1\r\nline2\nline3"
        mixed.write_bytes(mixed_bytes)
        cs4 = ChangeSet(action="test", description="noop mixed")
        cs4.add_modify(mixed, "\ufeffline1\nline2\nline3")
        with patch("changeset._atomic_write_bytes") as mock_aw:
            res4 = cs4.apply(workspace_root=ws)
        ck(
            "R02 mixed EOL + BOM + no-EOF-newline skips write & stays exact",
            res4["status"] == "applied"
            and mock_aw.call_count == 0
            and mixed.read_bytes() == mixed_bytes,
            f"res={res4}, calls={mock_aw.call_count}",
        )


def test_r03_readonly_analyze_and_preview_develop() -> None:
    print("\n── R03: Read-only analyze() & preview=True develop() ──")
    from kernel import Kernel

    with tempfile.TemporaryDirectory() as td:
        k = Kernel(Path(td))
        for q in ("打开CATIA", "启动CATIA", "查看CATIA"):
            with patch("run.check_catia_running", return_value={"status": "stopped"}), \
                 patch("run.start_catia_runtime") as mock_st:
                r = k.execute("analyze", q)
            ck(
                f"R03 analyze({q!r}) is read-only and never starts CATIA",
                mock_st.call_count == 0
                and r.get("read_only") is True
                and r.get("side_effect_performed") is False
                and r.get("action_required") == "develop",
                f"got={r}, calls={mock_st.call_count}",
            )

        for q in ("打开CATIA", "查看CATIA"):
            with patch("run.start_catia_runtime") as mock_st:
                r = k.execute("develop", q, preview=True)
            ck(
                f"R03 develop({q!r}, preview=True) returns pending_execution without launch",
                mock_st.call_count == 0 and r.get("status") == "pending_execution",
                f"got={r}, calls={mock_st.call_count}",
            )


def test_r04_test_master_no_fake_green() -> None:
    print("\n── R04: test_master.py Selection & Exit Codes ──")
    tm_path = TESTS_DIR / "test_master.py"

    # 1. Subprocess check: --only nonexistent must exit non-zero
    r = subprocess.run(
        [sys.executable, str(tm_path), "--only", "nonexistent_suite_xyz_999"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    ck(
        "R04 --only nonexistent exits non-zero with ERROR",
        r.returncode != 0 and "[ERROR]" in r.stdout,
        f"rc={r.returncode}, out={r.stdout[-200:]}",
    )

    # 2. Function-level checks for --changed edge cases
    import importlib.util
    spec = importlib.util.spec_from_file_location("cade_test_master_r04", str(tm_path))
    tm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tm)

    ck("R04 _has_code_changes rejects pure docs", tm._has_code_changes(["README.md", "docs/a.rst"]) is False)
    ck("R04 _has_code_changes detects .py/.sh/.yaml", tm._has_code_changes(["README.md", "sync_agents.sh"]) is True)

    buf = io.StringIO()
    with patch.object(tm, "_select_changed_scripts", return_value=(set(), "no changed files detected", [])), \
         redirect_stdout(buf):
        ok_empty = tm.run(changed=True)
    ck("R04 --changed with no files prints SKIP & returns True", ok_empty is True and "[SKIP]" in buf.getvalue())

    buf = io.StringIO()
    with patch.object(tm, "_select_changed_scripts", return_value=(set(), "1 changed file(s) -> 0 impacted test(s)", ["README.md"])), \
         redirect_stdout(buf):
        ok_docs = tm.run(changed=True)
    ck("R04 --changed docs-only prints SKIP & returns True", ok_docs is True and "[SKIP]" in buf.getvalue())

    buf = io.StringIO()
    with patch.object(tm, "_select_changed_scripts", return_value=(set(), "1 changed file(s) -> 0 impacted test(s)", ["sync_agents.sh"])), \
         patch.object(tm, "_filter_suites", side_effect=[([], []), ([("Dummy", "dummy.py")], [])]), \
         patch.object(tm, "_run_one_suite", return_value={"label": "Dummy", "script": "dummy.py", "status": "PASS", "ok": True, "elapsed": 0.1, "detail": ""}), \
         redirect_stdout(buf):
        ok_fb = tm.run(changed=True)
    out_fb = buf.getvalue()
    ck(
        "R04 --changed unmatched code change falls back & warns",
        ok_fb is True and "[WARN]" in out_fb and "1/1 executed" in out_fb and "0 skipped" in out_fb,
        f"ok={ok_fb}, out={out_fb}",
    )


def test_r05_edit_logic_no_unnecessary_write() -> None:
    print("\n── R05: cade.py edit-logic Register-Only & Unchanged ──")
    from cade import cmd_edit_logic

    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        src = ws / "Fw.edu" / "Mod.m" / "src" / "Pure.cpp"
        src.parent.mkdir(parents=True, exist_ok=True)
        mixed_bytes = b"\xef\xbb\xbfint x = 1;\r\nint y = 2;\nint z = 3;"
        src.write_bytes(mixed_bytes)
        mtime_before = src.stat().st_mtime_ns

        # 1. Register-only (no --content-file) preserves exact bytes & creates backup + intent
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cmd_edit_logic([
                "--file", "Fw.edu/Mod.m/src/Pure.cpp",
                "--reason", "r05 register only",
                "--workspace", str(ws),
            ])
        payload = json.loads(buf.getvalue())
        ck(
            "R05 register-only skips write & preserves mixed EOL/BOM/EOF",
            rc == 0
            and payload.get("status") == "registered"
            and payload.get("written") is False
            and bool(payload.get("rollback_id"))
            and src.read_bytes() == mixed_bytes
            and src.stat().st_mtime_ns == mtime_before,
            f"rc={rc}, payload={payload}",
        )

        # 2. Byte-identical --content-file returns unchanged & skips write
        content_file = Path(td) / "same.cpp"
        content_file.write_bytes(mixed_bytes)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc2 = cmd_edit_logic([
                "--file", "Fw.edu/Mod.m/src/Pure.cpp",
                "--reason", "r05 unchanged",
                "--content-file", str(content_file),
                "--workspace", str(ws),
            ])
        payload2 = json.loads(buf.getvalue())
        ck(
            "R05 byte-identical --content-file returns unchanged & skips write",
            rc2 == 0
            and payload2.get("status") == "unchanged"
            and payload2.get("written") is False
            and src.read_bytes() == mixed_bytes
            and src.stat().st_mtime_ns == mtime_before,
            f"rc={rc2}, payload={payload2}",
        )


def test_r06_sync_agents_safety() -> None:
    print("\n── R06: sync_agents.sh Safety (Isolated Mock robocopy) ──")
    script = REPO_ROOT / "sync_agents.sh"
    sh_bin = shutil.which("sh")
    if not sh_bin or not script.is_file():
        ck("R06 sh and sync_agents.sh available", False, f"sh={sh_bin}, script={script}")
        return

    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        repo = base / "repo"
        _make_git_repo(repo)
        dst = base / "dst_agents"
        dst.mkdir(parents=True, exist_ok=True)
        bin_dir = base / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        log_file = base / "robocopy_args.log"
        decoy_dir = base / "cwd_with_globs"
        decoy_dir.mkdir(parents=True, exist_ok=True)
        (decoy_dir / "decoy.pyc").write_text("x", encoding="utf-8")
        (decoy_dir / "decoy.json").write_text("{}", encoding="utf-8")
        (decoy_dir / "decoy.pickle").write_text("p", encoding="utf-8")

        mock_rc = bin_dir / "robocopy"
        mock_rc.write_text(
            "#!/usr/bin/env sh\n"
            f'printf "CALL:" >> "{log_file.as_posix()}"\n'
            'for a in "$@"; do\n'
            f'    printf " [%s]" "$a" >> "{log_file.as_posix()}"\n'
            'done\n'
            f'printf "\\n" >> "{log_file.as_posix()}"\n'
            "exit 1\n",
            encoding="utf-8",
        )
        mock_rc.chmod(mock_rc.stat().st_mode | stat.S_IXUSR)

        def run_sync(args: list[str]):
            if log_file.exists():
                log_file.unlink()
            env = dict(os.environ)
            env["PATH"] = f"{bin_dir.as_posix()}:{env.get('PATH', '')}"
            env["CADE_SYNC_SRC"] = str(repo / ".agents")
            env["CADE_SYNC_DST"] = str(dst)
            env["CADE_SYNC_REPO"] = repo.as_posix()
            return subprocess.run(
                [sh_bin, script.as_posix()] + args,
                cwd=decoy_dir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )

        # 1. --dry-run passes /L, preserves quoted globs, does not write .sync_stamp
        r_dry = run_sync(["--dry-run"])
        args_log = log_file.read_text(encoding="utf-8") if log_file.exists() else ""
        ck(
            "R06 --dry-run passes /L, quotes globs, skips .sync_stamp",
            r_dry.returncode == 0
            and "[/L]" in args_log
            and "[*.pyc]" in args_log
            and "[*.json]" in args_log
            and "[*.pickle]" in args_log
            and "decoy.pyc" not in args_log
            and not (dst / ".sync_stamp").exists(),
            f"rc={r_dry.returncode}, out={r_dry.stdout}, err={r_dry.stderr}, args={args_log}",
        )

        # 2. Dirty .agents refused by default
        (repo / ".agents" / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
        r_dirty = run_sync([])
        ck(
            "R06 dirty .agents refused without --allow-dirty",
            r_dirty.returncode != 0 and "REFUSED" in (r_dirty.stderr + r_dirty.stdout),
            f"rc={r_dirty.returncode}, err={r_dirty.stderr}",
        )

        # 3. --allow-dirty succeeds and marks dirty=true in .sync_stamp
        r_allow = run_sync(["--allow-dirty"])
        stamp_txt = (dst / ".sync_stamp").read_text(encoding="utf-8") if (dst / ".sync_stamp").is_file() else ""
        ck(
            "R06 --allow-dirty writes dirty=true stamp",
            r_allow.returncode == 0 and "dirty=true" in stamp_txt,
            f"rc={r_allow.returncode}, stamp={stamp_txt!r}, err={r_allow.stderr}",
        )

        # 4. .sync_stamp write failure must exit non-zero and NOT print OK
        stamp_path = dst / ".sync_stamp"
        stamp_path.unlink()
        stamp_path.mkdir()  # redirecting stdout to a directory fails
        r_fail = run_sync(["--allow-dirty"])
        ck(
            "R06 .sync_stamp write failure exits non-zero without OK",
            r_fail.returncode != 0 and "sync_agents: OK" not in r_fail.stdout,
            f"rc={r_fail.returncode}, out={r_fail.stdout}, err={r_fail.stderr}",
        )


def main() -> int:
    print("=" * 60)
    print("  Phase 1 Reliability & Data Protection Tests (R01-R06)")
    print("=" * 60)
    test_r01_outcome_propagation()
    test_r02_atomic_changeset_and_preservation()
    test_r03_readonly_analyze_and_preview_develop()
    test_r04_test_master_no_fake_green()
    test_r05_edit_logic_no_unnecessary_write()
    test_r06_sync_agents_safety()
    print("\n" + "=" * 60)
    print(f"  Phase 1 Reliability: {PASSED}/{PASSED + FAILED} passed")
    print("=" * 60)
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
