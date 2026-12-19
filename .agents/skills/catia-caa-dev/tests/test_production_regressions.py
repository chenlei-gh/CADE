#!/usr/bin/env python3
"""Focused regression tests for production safety contracts."""

import os
import shutil
import subprocess
import sys
import tempfile
import copy
import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))
sys.path.insert(0, str(Path(__file__).parent))

from utils import ensure_utf8_stdio
ensure_utf8_stdio()

from actions import ActionContext, create_framework, add_command_to_workbench
from analyzer import WorkspaceAnalyzer
import backup as backup_module
import build as build_module
import cade as cade_module
from backup import BackupManager
from build import verify_build
from changeset import ChangeSet, Patch, merge_changesets
from diagnostics import DiagnosticsEngine
from generator import TemplateGenerator
from intents.commands import create_executable_command
from parser import parse_mkmk_output
from repair import RepairLoop, RepairState
import runtime_view as runtime_view_module
from utils import Cache, gc_stale_buckets

# The subject here is production safety contracts, not CATIA lifecycle. A host
# CATIA session must not turn these into stage="catia_lock" failures.
from catia_isolation import assume_catia_not_running

assume_catia_not_running()

workspace = Path(tempfile.mkdtemp(prefix="cade_production_regressions_"))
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


try:
    # Rejection must be side-effect free.
    rejected_parent = workspace / "must_not_exist"
    cs = ChangeSet(action="reject", description="reject before writes")
    cs.add_create(rejected_parent / "new.txt", "new")
    cs.add_modify(workspace / "missing.txt", "bad")
    result = cs.apply(workspace_root=workspace)
    check("invalid changeset is rejected", result["status"] == "rejected", str(result.get("errors", [])))
    check("rejected changeset creates no parent", not rejected_parent.exists())

    # insert_after must terminate even when inserted content contains the target.
    target_file = workspace / "patch.txt"
    target_file.write_text("TARGET\n", encoding="utf-8")
    patch_cs = ChangeSet(action="patch", description="safe insert")
    patch_cs.add_patch(Patch(target_file, "insert_after", "TARGET", "TARGET child"))
    patch_result = patch_cs.apply(workspace_root=workspace)
    check("insert_after with recursive-looking content applies", patch_result["status"] == "applied", str(patch_result.get("errors", [])))
    check("insert_after inserts exactly once", target_file.read_text(encoding="utf-8").count("TARGET child") == 1)

    # A ChangeSet may create a file and patch that newly-created content atomically.
    created_file = workspace / "created_then_patched.txt"
    create_patch = ChangeSet(action="create_patch", description="create and patch")
    create_patch.add_create(created_file, "base\n")
    create_patch.add_patch(Patch(created_file, "append", "", "extra"))
    create_patch_result = create_patch.apply(workspace_root=workspace)
    check("create+patch same file applies", create_patch_result["status"] == "applied", str(create_patch_result.get("errors", [])))
    check("create+patch content retained", created_file.exists() and "extra" in created_file.read_text(encoding="utf-8"))

    # Framework + modules is advertised as one operation and must be applicable.
    ctx = ActionContext(workspace)
    framework_result = create_framework(ctx, "CombinedFramework", modules=["CoreModule"])
    check("framework with modules returns pending", framework_result.get("status") == "pending", framework_result.get("message", ""))
    framework_cs = ChangeSet.from_dict(framework_result.get("changeset", {}))
    framework_apply = framework_cs.apply(workspace_root=workspace)
    check("framework with modules applies", framework_apply["status"] == "applied", str(framework_apply.get("errors", [])))
    check("framework module exists", (workspace / "CombinedFramework.edu" / "CoreModule.m" / "Imakefile.mk").exists())

    # CATIAV5Level.lvl is workspace-scoped. A second framework must not queue
    # create against the existing file (ChangeSet create-or-fail).
    existing_lvl = workspace / "CATIAV5Level.lvl"
    check("first framework wrote CATIAV5Level.lvl", existing_lvl.is_file())
    sentinel = (
        existing_lvl.read_text(encoding="utf-8") if existing_lvl.is_file() else ""
    ) + "\n// SENTINEL_DO_NOT_OVERWRITE\n"
    existing_lvl.write_text(sentinel, encoding="utf-8")
    ctx2 = ActionContext(workspace)
    second = create_framework(ctx2, "SecondFramework")
    check(
        "second framework returns pending",
        second.get("status") == "pending",
        second.get("message", ""),
    )
    created_keys = list((second.get("changeset") or {}).get("created") or {})
    check(
        "second framework does not queue existing CATIAV5Level.lvl",
        not any(Path(k).name == "CATIAV5Level.lvl" for k in created_keys),
        str(created_keys),
    )
    second_apply = ChangeSet.from_dict(second.get("changeset", {})).apply(
        workspace_root=workspace
    )
    check(
        "second framework applies with existing .lvl",
        second_apply["status"] == "applied",
        str(second_apply.get("errors", [])),
    )
    check(
        "existing CATIAV5Level.lvl content unchanged",
        existing_lvl.is_file() and existing_lvl.read_text(encoding="utf-8") == sentinel,
    )
    check(
        "second framework .edu exists",
        (workspace / "SecondFramework.edu" / "Imakefile.mk").exists(),
    )

    # Generated tests must use APIs available in B28, not an invented test framework.
    generated_tests = workspace / "generated_tests"
    testcase_result = TemplateGenerator().generate("testcase", "GeneratedTest", generated_tests)
    generated_header = (generated_tests / "GeneratedTest.h").read_text(encoding="utf-8")
    generated_source = (generated_tests / "GeneratedTest.cpp").read_text(encoding="utf-8")
    check("testcase generation succeeds", testcase_result.get("status") == "success", str(testcase_result))
    check("testcase omits unavailable CATTestCase", '#include "CATTestCase.h"' not in generated_header and "public CATTestCase" not in generated_header and ": CATTestCase(" not in generated_source)
    check("testcase uses supported CATAssert", "CATAssert(" in generated_source)
    check("testcase omits unavailable suite macros", "CATBeginTestSuite" not in generated_source and "CATAddTest" not in generated_source)

    # Static diagnostics must reject the legacy patterns found by the real TTEST build.
    legacy_source = workspace / "CombinedFramework.edu" / "CoreModule.m" / "src" / "LegacyTest.h"
    legacy_source.write_text('#include "CATTestCase.h"\n', encoding="utf-8")
    legacy_addin = legacy_source.with_name("LegacyAddin.cpp")
    legacy_addin.write_text("CATImplementHeaderResources(LegacyHdr, CATCommandHeader, LegacyHdr);\n", encoding="utf-8")
    legacy_snapshot = WorkspaceAnalyzer(workspace).analyze()
    legacy_diagnostics = DiagnosticsEngine(legacy_snapshot)
    legacy_diagnostics.run_all()
    compile_problems = [d.problem for d in legacy_diagnostics.diagnostics if d.category == "compile_contract"]
    check("diagnostics detect unavailable CATTestCase", any("CATTestCase" in p for p in compile_problems), str(compile_problems))
    check("diagnostics detect invalid header macro", any("CommandHeader" in p for p in compile_problems), str(compile_problems))

    # The documented direct `build.py <workspace> -a` CLI form must remain valid.
    cli_calls = []
    with patch.object(sys, "argv", ["build.py", str(workspace), "-a"]), \
            patch.object(build_module, "build_workspace", side_effect=lambda ws, opts, timeout, **kw: cli_calls.append((ws, opts, timeout)) or {"status": "success"}), \
            patch.object(build_module, "output_json", return_value=None):
        build_module.main()
    check("build CLI accepts direct -a", bool(cli_calls) and cli_calls[0][1] == "-a", str(cli_calls))

    # CLI JSON must not carry the full raw mkmk log (repair.py keeps it via
    # the Python API; the CLI shows only a tail + the on-disk log path).
    big_output = "x\n" * 5000
    fake_log = str(workspace / "logs" / "build.log")
    fat_result = {
        "status": "failed",
        "error_count": 1,
        "errors": [{"file": "a.cpp", "line": 1, "code": "C2440", "message": "boom"}],
        "output": big_output,
        "output_log": fake_log,
    }
    slim = build_module.slim_result_for_cli(fat_result)
    check(
        "CLI slim drops raw output",
        "output" not in slim,
        str(sorted(slim.keys())),
    )
    check(
        "CLI slim keeps structured errors",
        slim.get("errors") == fat_result["errors"] and slim.get("error_count") == 1,
        str(slim.get("errors")),
    )
    check(
        "CLI slim keeps bounded tail",
        0 < len(slim.get("output_tail", "")) <= 2000,
        str(len(slim.get("output_tail", ""))),
    )
    check(
        "CLI slim points at on-disk log",
        slim.get("output_log") == fake_log,
        str(slim.get("output_log")),
    )
    no_output = {"status": "success"}
    check(
        "CLI slim tolerates missing output",
        "output_tail" not in build_module.slim_result_for_cli(no_output),
        str(build_module.slim_result_for_cli(no_output)),
    )
    # main() applies slimming by default and --full-output opts out.
    captured = []
    with patch.object(sys, "argv", ["build.py", str(workspace)]), \
            patch.object(build_module, "build_workspace", return_value=dict(fat_result)), \
            patch.object(build_module, "output_json", side_effect=lambda r, exit_code=0: captured.append(r)):
        build_module.main()
    check(
        "main slims output by default",
        bool(captured) and "output" not in captured[0] and "output_tail" in captured[0],
        str(sorted(captured[0].keys())) if captured else "no capture",
    )
    captured.clear()
    with patch.object(sys, "argv", ["build.py", str(workspace), "--full-output"]), \
            patch.object(build_module, "build_workspace", return_value=dict(fat_result)), \
            patch.object(build_module, "output_json", side_effect=lambda r, exit_code=0: captured.append(r)):
        build_module.main()
    check(
        "main keeps full output with --full-output",
        bool(captured) and captured[0].get("output") == big_output,
        str(sorted(captured[0].keys())) if captured else "no capture",
    )

    kernel_calls = []
    with patch.object(cade_module, "_kernel", side_effect=lambda mode, text, workspace=None: kernel_calls.append((mode, text, workspace)) or {"status": "ok", "message": "mock"}), \
            patch.object(cade_module, "_print_kernel", return_value=None):
        cade_module.cmd_diagnose([str(workspace)])
    check("diagnose CLI uses positional workspace", bool(kernel_calls) and kernel_calls[0][2] == str(workspace), str(kernel_calls))

    # Conflicting merge must not silently select the last writer.
    conflict_path = workspace / "conflict.txt"
    first = ChangeSet(action="first", description="first")
    second = ChangeSet(action="second", description="second")
    first.add_create(conflict_path, "first")
    second.add_create(conflict_path, "second")
    merged = merge_changesets(first, second)
    conflict_apply = merged.apply(workspace_root=workspace)
    check("merge conflict blocks apply", conflict_apply["status"] == "rejected", str(conflict_apply.get("errors", [])))
    check("merge conflict writes no file", not conflict_path.exists())

    # Wrapper/system errors must count even when mkmk returns zero. B28 uses
    # mkmk-ERROR; make-ERROR remains a compatibility variant.
    wrapper_output = (
        "   # mkmk-ERROR: C:\\Build Output\\Broken Module.m\n"
        "mkmk-ERROR: C:\\Build Output\\Second Module.m\n"
        "# make-ERROR: C:\\Build Output\\Legacy Module.m\n"
        "  # syst-ERROR: C:\\Program Files\\Dassault Systemes\\broken.obj: access denied\n"
    )
    parsed_wrapper = parse_mkmk_output(wrapper_output)
    check("mkmk/make/syst errors are parsed", parsed_wrapper["error_count"] == 4, str(parsed_wrapper))
    wrapper_codes = [e.get("code") for e in parsed_wrapper["errors"]]
    check("mkmk wrapper code is preserved", wrapper_codes.count("mkmk-ERROR") == 2, str(wrapper_codes))
    syst_errors = [e for e in parsed_wrapper["errors"] if e.get("message") == "access denied"]
    check("syst error preserves message", len(syst_errors) == 1 and syst_errors[0].get("code") == "syst-ERROR", str(parsed_wrapper["errors"]))
    check("wrapper Windows path with spaces is parsed", any(e.get("file") == "Broken Module.m" for e in parsed_wrapper["errors"]), str(parsed_wrapper["errors"]))

    prose_output = (
        "Documentation says mkmk-ERROR: this is only an example.\n"
        "prefix # syst-ERROR: C:\\Build\\broken.obj: not a real record\n"
        "mkmk completed successfully\n"
    )
    parsed_prose = parse_mkmk_output(prose_output)
    check("wrapper tokens in prose are ignored", parsed_prose["error_count"] == 0, str(parsed_prose))
    single_wrapper = parse_mkmk_output("# mkmk-ERROR: C:\\Build Output\\OnlyOnce.m")
    check("one wrapper line is counted once", single_wrapper["error_count"] == 1, str(single_wrapper))

    # P0: 1 root-cause compile error followed by artifact-missing wrappers
    # collapses to error_count == 1; wrappers stay visible but flagged.
    # Build paths from a tempfile root to satisfy the no-hardcoded-paths gate.
    mock_root = str(workspace).replace("/", "\\")
    cascade_output = (
        f"{mock_root}\\MyModule.m\\src\\MyFile.cpp(42): error C2440: cannot convert\n"
        f"# make-ERROR: {mock_root}\\win_b64\\code\\bin\\MyModule.dll: No such file or directory\n"
        f"  # syst-ERROR: {mock_root}\\win_b64\\code\\lib\\MyModule.lib: No such file or directory\n"
    )
    parsed_cascade = parse_mkmk_output(cascade_output)
    check("root cause counted once despite artifact fallout",
          parsed_cascade["error_count"] == 1, str(parsed_cascade))
    check("artifact wrappers flagged cascade",
          parsed_cascade["cascade_count"] == 2, str(parsed_cascade))
    check("cascade wrappers stay visible in errors list",
          len(parsed_cascade["errors"]) == 3, str(parsed_cascade["errors"]))
    check("cascade flag survives to_dict",
          sum(1 for e in parsed_cascade["errors"] if e.get("cascade")) == 2,
          str(parsed_cascade["errors"]))
    check("wrapper count kept for build verdict",
          parsed_cascade["wrapper_error_count"] == 2, str(parsed_cascade))

    # A wrapper that is NOT artifact fallout stays counted even when a root
    # cause exists (distinct config/license failure, not a missing artifact).
    mixed_output = (
        "file.cpp(10): error C2143: syntax error\n"
        "# mkmk-ERROR: license checkout failed\n"
    )
    parsed_mixed = parse_mkmk_output(mixed_output)
    check("non-artifact wrapper stays counted alongside root cause",
          parsed_mixed["error_count"] == 2 and parsed_mixed["cascade_count"] == 0,
          str(parsed_mixed))

    # P0: GBK mkmk/MSVC output decodes to readable Chinese, not U+FFFD.
    gbk_line = (b"MyFile.cpp(42): error C2440: \xce\xde\xb7\xa8\xb4\xd3"
                b" 'const char *' \xd7\xaa\xbb\xbb\xce\xaa 'char *'")
    decoded_gbk = build_module._decode_mkmk_output(gbk_line)
    check("gbk mkmk output decodes to readable Chinese",
          "\u65e0\u6cd5\u4ece" in decoded_gbk
          and "\u8f6c\u6362\u4e3a" in decoded_gbk
          and "\ufffd" not in decoded_gbk, decoded_gbk)
    utf8_text = "note: \u65e0\u6cd5\u4ece (utf-8)"
    check("utf-8 output still decodes as utf-8",
          build_module._decode_mkmk_output(utf8_text.encode("utf-8")) == utf8_text)
    check("empty output decodes to empty string",
          build_module._decode_mkmk_output(b"") == "")

    # P2: C4819 codepage warnings are quarantined out of actionable warnings —
    # they fire once per non-ASCII source file on every build and drown real
    # warnings, but they are environment noise, not defects to fix in code.
    c4819_output = (
        f"{mock_root}\\MyModule.m\\src\\Alpha.cpp(1): warning C4819: codepage 936 cannot represent a character\n"
        f"{mock_root}\\MyModule.m\\src\\Beta.cpp(1): warning C4819: codepage 936 cannot represent a character\n"
        f"{mock_root}\\MyModule.m\\src\\Alpha.cpp(9): warning C4819: codepage 936 cannot represent a character\n"
        f"{mock_root}\\MyModule.m\\src\\Alpha.cpp(42): warning C4101: 'unused' : unreferenced local variable\n"
    )
    parsed_cp = parse_mkmk_output(c4819_output)
    check("C4819 quarantined out of actionable warnings",
          parsed_cp["warning_count"] == 1
          and all(w["code"] != "C4819" for w in parsed_cp["warnings"]), str(parsed_cp))
    check("codepage warnings counted separately",
          parsed_cp["codepage_warning_count"] == 3, str(parsed_cp))
    check("codepage warning files deduped and sorted",
          parsed_cp["codepage_warning_files"] == ["src/Alpha.cpp", "src/Beta.cpp"],
          str(parsed_cp["codepage_warning_files"]))
    check("actionable warning still surfaces",
          parsed_cp["warnings"][0]["code"] == "C4101", str(parsed_cp["warnings"]))

    from parser import MkmkParser
    summary_parser = MkmkParser()
    summary_parser.parse(c4819_output)
    summary_text = summary_parser.get_summary()
    # Trailer must stay GBK-encodable: the ✓/✗ glyphs in get_summary crash
    # print() on a zh-CN console, so sanitize before handing it to check().
    check("summary counts codepage apart from warnings",
          "1 warning(s)" in summary_text and "3 codepage C4819" in summary_text,
          summary_text.replace("✓", "ok:").replace("✗", "fail:"))
    clean_summary = MkmkParser()
    clean_summary.parse(f"{mock_root}\\MyModule.m\\src\\Alpha.cpp(1): warning C4819: codepage 936\n")
    clean_text = clean_summary.get_summary()
    check("codepage-only output still summarizes as successful",
          clean_text.startswith("✓ Build successful"),
          clean_text.replace("✓", "ok:").replace("✗", "fail:"))

    # Build verification must reject stale or implausible target DLLs.
    bin_dir = workspace / "win_b64" / "code" / "bin"
    bin_dir.mkdir(parents=True)
    target_dll = bin_dir / "TargetModule.dll"
    target_dll.write_bytes(b"x" * 2048)
    build_start = datetime.now()
    stale_time = (build_start - timedelta(minutes=5)).timestamp()
    os.utime(target_dll, (stale_time, stale_time))
    stale_verify = verify_build(
        workspace,
        expected_modules=["TargetModule"],
        build_start_time=build_start,
    )
    check("stale target DLL fails verification", not stale_verify["ok"], str(stale_verify["issues"]))
    check("stale DLL issue is explicit", any("stale" in issue.lower() for issue in stale_verify["issues"]), str(stale_verify["issues"]))

    fresh_time = (build_start + timedelta(seconds=1)).timestamp()
    os.utime(target_dll, (fresh_time, fresh_time))
    target_dll.write_bytes(b"tiny")
    tiny_verify = verify_build(
        workspace,
        expected_modules=["TargetModule"],
        build_start_time=build_start,
    )
    check("tiny target DLL fails verification", not tiny_verify["ok"], str(tiny_verify["issues"]))

    # Mixed module results must identify only stale/missing targets.
    fresh_dll = bin_dir / "FreshModule.dll"
    stale_dll = bin_dir / "StaleModule.dll"
    fresh_dll.write_bytes(b"f" * 2048)
    stale_dll.write_bytes(b"s" * 2048)
    os.utime(fresh_dll, (fresh_time, fresh_time))
    os.utime(stale_dll, (stale_time, stale_time))
    mixed_verify = verify_build(
        workspace,
        expected_modules=["FreshModule", "StaleModule", "MissingModule"],
        build_start_time=build_start,
    )
    mixed_issues = mixed_verify["issues"]
    check("mixed module verification fails", not mixed_verify["ok"], str(mixed_issues))
    check("mixed verification identifies stale module", any("StaleModule.dll" in issue and "stale" in issue for issue in mixed_issues), str(mixed_issues))
    check("mixed verification accepts fresh module", not any("FreshModule.dll" in issue for issue in mixed_issues), str(mixed_issues))
    check("mixed verification identifies missing module", any("missingmodule.dll" in issue.lower() and "not found" in issue.lower() for issue in mixed_issues), str(mixed_issues))

    # The final cache and log must reflect post-build verification, not pre-verification success.
    build_ws = workspace / "mock_build"
    build_fw = build_ws / "MockFramework.edu"
    build_mod = build_fw / "MockModule.m"
    (build_fw / "IdentityCard").mkdir(parents=True)
    (build_fw / "IdentityCard" / "IdentityCard.h").write_text("// identity", encoding="utf-8")
    (build_fw / "Imakefile.mk").write_text("", encoding="utf-8")
    build_mod.mkdir()
    (build_mod / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY", encoding="utf-8")

    class MemoryLogger:
        instances = []

        def __init__(self, *_args, **_kwargs):
            self.lines = []
            self.__class__.instances.append(self)

        def clear(self):
            self.lines.clear()

        def write(self, message):
            self.lines.append(str(message))

    class MemoryCache:
        instances = []

        def __init__(self, *_args, **_kwargs):
            self.data = {}
            self.__class__.instances.append(self)

        def load(self):
            return dict(self.data)

        def save(self, data):
            self.data = dict(data)

    class FakeEnvironment:
        _build_bat = None

        def load_config(self):
            return True

        def build_time_command(self, _workspace, _options):
            return ["fake-build"], "fake-build"

        def run_command(self, command, _workspace=None):
            # IdentityCard preparation calls CAAEnvironment.run_command before mkmk.
            # This fixture only exists to reach post-build verification.
            return ["fake-ic"], command

    # Real subprocess.run without text=True yields bytes — the mock must too,
    # otherwise build output decoding is exercised against the wrong type.
    # C4819 lines ride along to prove build_result quarantines them (P2).
    fake_process = SimpleNamespace(
        returncode=0,
        stdout=(
            f"{mock_root}\\MockModule.m\\src\\Noise.cpp(1): warning C4819: codepage 936\n"
            f"{mock_root}\\MockModule.m\\src\\Noise.cpp(5): warning C4819: codepage 936\n"
            "build completed"
        ).encode("utf-8"),
        stderr=b"",
    )
    failed_verification = {"ok": False, "issues": ["MockModule.dll: stale DLL"]}
    with patch.object(build_module, "Logger", MemoryLogger), \
            patch.object(build_module, "Cache", MemoryCache), \
            patch.object(build_module, "CAAEnvironment", FakeEnvironment), \
            patch.object(build_module, "setup_prerequisite_path", return_value={"status": "success"}), \
            patch.object(build_module.subprocess, "run", return_value=fake_process), \
            patch.object(build_module, "verify_build", return_value=failed_verification), \
            patch.object(build_module, "sync_runtime_view", return_value={"synced": [], "errors": [], "ok": True}):
        # skip_gate: this fixture is intentionally minimal (no src/) and
        # targets post-build verification, not the pre-build gate.
        mocked_build = build_module.build_workspace(build_ws, skip_gate=True)

    final_cache = MemoryCache.instances[-1].data
    final_log = [line for logger in MemoryLogger.instances for line in logger.lines]
    check("verification failure changes returned build status", mocked_build["status"] == "failed_verification", str(mocked_build))
    check(
        "verification failure keeps compile success separate",
        mocked_build.get("execution", {}).get("status") == "success"
        and mocked_build.get("verification", {}).get("envelope_status") == "failed",
        str(mocked_build.get("execution")) + " " + str(mocked_build.get("verification")),
    )
    check("final cache stores verification failure", final_cache.get("status") == "failed_verification", str(final_cache))
    check("final cache preserves prerequisite workspace", final_cache.get("prereq_workspace") == str(build_ws), str(final_cache))
    check("final build log stores verification failure", any("Status: failed_verification" in line for line in final_log), str(final_log))

    successful_verification = {"ok": True, "issues": [], "dll_count": 1, "dlls": [{"name": "MockModule.dll"}]}
    expected_verification = dict(successful_verification)
    MemoryLogger.instances.clear()
    MemoryCache.instances.clear()
    with patch.object(build_module, "Logger", MemoryLogger), \
            patch.object(build_module, "Cache", MemoryCache), \
            patch.object(build_module, "CAAEnvironment", FakeEnvironment), \
            patch.object(build_module, "setup_prerequisite_path", return_value={"status": "success"}), \
            patch.object(build_module.subprocess, "run", return_value=fake_process), \
            patch.object(build_module, "verify_build", return_value=successful_verification), \
            patch.object(build_module, "sync_runtime_view", return_value={"synced": [], "errors": [], "ok": True}):
        # skip_gate: intentionally minimal fixture (see above).
        successful_build = build_module.build_workspace(build_ws, skip_gate=True)
    check("successful build returns verification evidence", successful_build.get("verification", {}).get("dlls") == successful_verification["dlls"] and successful_build.get("verification", {}).get("ok") is True, str(successful_build.get("verification")))
    check(
        "successful build envelope separates execution and verification",
        successful_build.get("execution", {}).get("status") == "success"
        and successful_build.get("verification", {}).get("envelope_status") == "passed",
        str(successful_build.get("execution")) + " " + str(successful_build.get("verification")),
    )
    cached_verification = MemoryCache.instances[-1].data.get("verification", {})
    check(
        "successful cache stores verification evidence",
        cached_verification.get("dlls") == expected_verification["dlls"]
        and cached_verification.get("ok") is True,
        str(cached_verification),
    )
    check("build result quarantines C4819 noise",
          successful_build.get("codepage_warning_count") == 2
          and successful_build.get("codepage_warning_files") == ["src/Noise.cpp"]
          and successful_build.get("warning_count") == 0, str(successful_build))

    failed_process = SimpleNamespace(
        returncode=1,
        stdout=b"mkmk-ERROR: compile failed\n",
        stderr=b"",
    )

    def fake_run(cmd, **_kwargs):
        # mkCreateIC shares subprocess.run. Only the mkmk command should fail.
        if isinstance(cmd, list) and cmd and cmd[0] == "fake-build":
            return failed_process
        return SimpleNamespace(returncode=0, stdout=b"EXIT_CODE=0\n", stderr=b"")

    with patch.object(build_module, "Logger", MemoryLogger), \
            patch.object(build_module, "Cache", MemoryCache), \
            patch.object(build_module, "CAAEnvironment", FakeEnvironment), \
            patch.object(build_module, "setup_prerequisite_path", return_value={"status": "success"}), \
            patch.object(build_module.subprocess, "run", side_effect=fake_run), \
            patch.object(build_module, "verify_build", return_value=failed_verification), \
            patch.object(build_module, "sync_runtime_view", return_value={"synced": [], "errors": [], "ok": True}):
        compile_failed = build_module.build_workspace(build_ws, skip_gate=True)
    check(
        "compile failure does not report post-build verification",
        compile_failed.get("status") == "failed"
        and compile_failed.get("execution", {}).get("status") == "failed"
        and compile_failed.get("verification", {}).get("envelope_status") == "not_run",
        str(compile_failed.get("status")) + " " + str(compile_failed.get("execution")) + " " + str(compile_failed.get("verification")),
    )

    # Repair must diagnose the output returned by this build, not stale cache data.
    repair_ws = workspace / "repair"
    repair_ws.mkdir()
    Cache("build.json", workspace_root=repair_ws).save({
        "output": "old.cpp(1): error C2143: stale cached failure"
    })
    current_build = {
        "status": "failed",
        "output": "current.cpp(7): error C1083: Cannot open include file: 'Current.h'",
        "error_count": 1,
    }
    repair_loop = RepairLoop(repair_ws, with_build=True)
    with patch("build.build_workspace", return_value=current_build):
        build_diagnosis = repair_loop._diagnose_build()
    build_files = [d.get("file") for d in build_diagnosis["diagnostics"]]
    check("repair uses current build output", "current.cpp" in build_files, str(build_diagnosis))
    check("repair ignores stale cached output", "old.cpp" not in build_files, str(build_diagnosis))

    failed_without_details = {"status": "error", "message": "tool invocation failed", "output": ""}
    with patch("build.build_workspace", return_value=failed_without_details):
        failed_diagnosis = repair_loop._diagnose_build()
    check("unparsed build failure remains diagnostic", failed_diagnosis["total"] == 1, str(failed_diagnosis))

    # Static-only repair results must never imply that build verification ran.
    static_clean = RepairLoop(repair_ws, with_build=False)
    static_clean._diagnose_static = lambda: {"total": 0, "auto_fixable": 0, "diagnostics": []}
    clean_result = static_clean.run()
    check("static clean message discloses no build", "static analysis only" in clean_result.message.lower(), clean_result.message)

    static_fix = RepairLoop(repair_ws, with_build=False)
    static_fix._diagnose_static = lambda: {
        "total": 1,
        "auto_fixable": 1,
        "diagnostics": [{
            "severity": "error",
            "message": "missing generated file",
            "file": "generated.h",
            "auto_fixable": True,
            "fix_plan": {
                "action": "create_file",
                "file": "generated.h",
                "line": "// generated",
            },
        }],
    }
    fixed_result = static_fix.run()
    check("static fix succeeds", fixed_result.state == RepairState.FIXED, fixed_result.message)
    check("static fix discloses no build", "build verification was not run" in fixed_result.message.lower(), fixed_result.message)
    # A fix that applied must hand back the real rollback id minted by apply()
    # (BackupManager), never a synthetic value.
    check("static fix returns the real rollback id",
          len(fixed_result.backup_ids) == 1 and fixed_result.backup_ids[0],
          str(fixed_result.backup_ids))

    # delete_file: diagnostics._check_orphaned emits FixAction.DELETE_FILE with
    # auto_fixable=True. Without a delete branch the ChangeSet came back empty,
    # so the run burned all retries and escalated while the orphan survived.
    orphan_dir = repair_ws / "TestFW.edu" / "TestMod.m" / "src"
    orphan_dir.mkdir(parents=True)
    orphan = orphan_dir / "Orphan.cpp"
    orphan.write_text("// orphan content\n", encoding="utf-8")

    delete_fix = RepairLoop(repair_ws, with_build=False)
    delete_fix._diagnose_static = lambda: {
        "total": 1,
        "auto_fixable": 1,
        "diagnostics": [{
            "severity": "warning",
            "message": f"orphaned file {orphan.name}",
            "file": str(orphan),
            "auto_fixable": True,
            "fix_plan": {
                "action": "delete_file",
                "file": str(orphan),
                "description": f"Remove orphaned file {orphan.name}",
            },
        }],
    }
    delete_result = delete_fix.run()
    check("delete_file fix reaches FIXED",
          delete_result.state == RepairState.FIXED, delete_result.message)
    check("delete_file actually removes the orphan", not orphan.exists(),
          f"exists={orphan.exists()}")
    check("delete_file records a rollback id",
          len(delete_result.backup_ids) == 1, str(delete_result.backup_ids))

    # Deleting is the one fix with no in-memory fallback, so the persisted
    # BackupManager entry must be able to bring the file back.
    if delete_result.backup_ids:
        with patch.object(build_module, "verify_build", return_value={}):
            restored = backup_module.rollback_operation(
                repair_ws, delete_result.backup_ids[0]
            )
        check("delete_file rollback restores the orphan",
              restored.get("status") == "success" and orphan.exists()
              and orphan.read_text(encoding="utf-8") == "// orphan content\n",
              str(restored.get("status")))
    else:
        check("delete_file rollback restores the orphan", False,
              "no rollback id to restore from")

    # Escalation must not advertise a restore path when nothing was applied.
    noop_fix = RepairLoop(repair_ws, with_build=False)
    noop_fix._diagnose_static = lambda: {
        "total": 1, "auto_fixable": 1,
        "diagnostics": [{
            "severity": "error", "message": "already there", "file": "generated.h",
            "auto_fixable": True,
            # create_file on an existing path yields an empty ChangeSet.
            "fix_plan": {"action": "create_file", "file": "generated.h", "line": "x"},
        }],
    }
    noop_result = noop_fix.run()
    check("empty-ChangeSet run applies nothing so reports no rollback points",
          noop_result.backup_ids == [], str(noop_result.backup_ids))
    check("no-rollback escalation omits the restore hint",
          "backup_id=" not in noop_result.message
          and "nothing to roll back" in noop_result.message.lower(),
          noop_result.message)

    # Addins are neither interfaces nor generic components; workbench names are unique.
    analyzer_fw = workspace / "AnalyzerFramework.edu"
    (analyzer_fw / "IdentityCard").mkdir(parents=True)
    (analyzer_fw / "IdentityCard" / "IdentityCard.h").write_text("", encoding="utf-8")
    analyzer_mod = analyzer_fw / "AnalyzerModule.m"
    local_interfaces = analyzer_mod / "LocalInterfaces"
    src_dir = analyzer_mod / "src"
    local_interfaces.mkdir(parents=True)
    src_dir.mkdir()
    (analyzer_mod / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY", encoding="utf-8")
    (local_interfaces / "SampleWorkbenchAddin.h").write_text(
        "class SampleWorkbenchAddin : public CATBaseUnknown { CATDeclareClass; };",
        encoding="utf-8",
    )
    (src_dir / "SampleWorkbench.cpp").write_text(
        "CATCmdWorkbench SampleWorkbench;", encoding="utf-8"
    )
    (src_dir / "SampleWorkbenchAddin.cpp").write_text(
        "CATIAfrGeneralWksAddin CreateCommands CreateToolbars", encoding="utf-8"
    )
    analyzer_snapshot = WorkspaceAnalyzer(workspace).analyze()
    analyzed_fw = next(fw for fw in analyzer_snapshot.frameworks if fw.name == "AnalyzerFramework.edu")
    analyzed_mod = analyzed_fw.modules[0]
    check("addin is not classified as interface", "SampleWorkbenchAddin" not in [i.name for i in analyzed_mod.interfaces])
    check("addin is not classified as component", "SampleWorkbenchAddin" not in [c.name for c in analyzed_mod.components])
    workbench_names = [wb.name for wb in analyzed_fw.workbenches]
    check("workbench names are unique", len(workbench_names) == len(set(workbench_names)), str(workbench_names))
finally:
    shutil.rmtree(workspace, ignore_errors=True)

# ── gc_stale_buckets: workspace bucket retention ─────────────────────────
# Buckets accumulate forever otherwise (662 stale ones pruned on 2026-07-31).
gc_root = Path(tempfile.mkdtemp(prefix="cade_gc_test_"))
try:
    stale = gc_root / "deadbeef"
    stale.mkdir()
    (stale / "build.log").write_text("old", encoding="utf-8")
    past = (datetime.now() - timedelta(days=31)).timestamp()
    os.utime(stale / "build.log", (past, past))
    os.utime(stale, (past, past))
    fresh = gc_root / "cafef00d"
    fresh.mkdir()
    (fresh / "build.log").write_text("new", encoding="utf-8")
    (gc_root / "index.json").write_text("{}", encoding="utf-8")  # non-bucket file

    removed = gc_stale_buckets(gc_root)
    check("gc removes bucket idle > 30 days", removed == 1 and not stale.exists())
    check("gc keeps fresh bucket", fresh.exists())
    check("gc never touches non-bucket files", (gc_root / "index.json").exists())
    check("gc throttles rescan within 24h", gc_stale_buckets(gc_root) == 0)
    check("gc never raises on missing root",
          gc_stale_buckets(gc_root / "nonexistent_xyz") == 0)
finally:
    shutil.rmtree(gc_root, ignore_errors=True)

# ── gc_stale_buckets: self-describing buckets reclaim a deleted workspace ──
# A test run buckets a temp workspace and deletes it; a TTL-only rule kept that
# bucket for 30 days, so every mirror shipped the residue. Buckets now record
# their workspace root, and a provably-gone root is reclaimed immediately.
gc_root2 = Path(tempfile.mkdtemp(prefix="cade_gc_marker_"))
try:
    def _bucket_for(ws: Path) -> Path:
        return gc_root2 / hashlib.md5(str(ws.resolve()).encode()).hexdigest()[:8]

    def _make_bucket(ws: Path, recorded: Path = None) -> Path:
        bucket = _bucket_for(ws)
        bucket.mkdir()
        (bucket / "build.log").write_text("run", encoding="utf-8")
        if recorded is not None:
            (bucket / ".workspace_root").write_text(str(recorded.resolve()), encoding="utf-8")
        return bucket

    live_ws = gc_root2 / "live_ws"
    live_ws.mkdir()
    dead_ws = gc_root2 / "dead_ws"
    dead_ws.mkdir()
    live_bucket = _make_bucket(live_ws, live_ws)
    dead_bucket = _make_bucket(dead_ws, dead_ws)
    shutil.rmtree(dead_ws)  # the temp workspace a finished test run leaves behind

    removed_dead = gc_stale_buckets(gc_root2)
    check("gc reclaims bucket whose workspace is gone",
          removed_dead == 1 and not dead_bucket.exists())
    check("gc keeps fresh bucket whose workspace exists", live_bucket.exists())

    # Negative control: a marker that does not hash back to its own bucket name
    # is not trusted. The record here points at a root that really is gone, so
    # without the integrity check this bucket would be deleted immediately.
    forged_ws = gc_root2 / "forged_ws"
    forged_ws.mkdir()
    gone_other = gc_root2 / "gone_other"
    gone_other.mkdir()
    forged_bucket = _make_bucket(forged_ws, gone_other)
    shutil.rmtree(forged_ws)
    shutil.rmtree(gone_other)
    (gc_root2 / ".gc_marker").unlink(missing_ok=True)
    gc_stale_buckets(gc_root2)
    check("gc distrusts a marker that does not match its bucket name",
          forged_bucket.exists())

    # A legacy bucket with no marker is governed by TTL alone (pre-existing rule).
    legacy = gc_root2 / "0badc0de"
    legacy.mkdir()
    (legacy / "build.log").write_text("legacy", encoding="utf-8")
    (gc_root2 / ".gc_marker").unlink(missing_ok=True)
    gc_stale_buckets(gc_root2)
    check("gc keeps fresh markerless bucket", legacy.exists())

    # The pre-existing TTL rule is unchanged: the marker only ever adds
    # reclamation, so an idle bucket is still reclaimed even when its workspace
    # lives.
    idle_live_ws = gc_root2 / "idle_live_ws"
    idle_live_ws.mkdir()
    idle_live_bucket = _make_bucket(idle_live_ws, idle_live_ws)
    past = (datetime.now() - timedelta(days=45)).timestamp()
    for f in idle_live_bucket.rglob("*"):
        os.utime(f, (past, past))
    os.utime(idle_live_bucket, (past, past))
    (gc_root2 / ".gc_marker").unlink(missing_ok=True)
    gc_stale_buckets(gc_root2)
    check("gc still applies the TTL rule to an idle bucket with a live workspace",
          not idle_live_bucket.exists())
finally:
    shutil.rmtree(gc_root2, ignore_errors=True)

# ── Logger/Cache label their own bucket with the workspace root ──────────
label_ws = Path(tempfile.mkdtemp(prefix="cade_bucket_label_"))
label_skill = Path(tempfile.mkdtemp(prefix="cade_bucket_skill_"))
try:
    import utils as utils_module
    with patch.object(utils_module, "__file__", str(label_skill / "skills" / "utils.py")):
        label_logger = utils_module.Logger("build.log", workspace_root=label_ws)
        label_cache = utils_module.Cache("build.json", workspace_root=label_ws)
    for obj, attr, kind in ((label_logger, "log_path", "logs"), (label_cache, "cache_path", "cache")):
        bucket_dir = getattr(obj, attr).parent
        marker = bucket_dir / ".workspace_root"
        check(f"{kind} bucket records its workspace root",
              marker.is_file()
              and marker.read_text(encoding="utf-8").strip() == str(label_ws.resolve()),
              f"bucket={bucket_dir}")
    check("bucket name is the workspace hash",
          label_logger.log_path.parent.name == label_cache.cache_path.parent.name
          == hashlib.md5(str(label_ws.resolve()).encode()).hexdigest()[:8])
finally:
    shutil.rmtree(label_ws, ignore_errors=True)
    shutil.rmtree(label_skill, ignore_errors=True)

# ── module / .edu path resolution: Runtime View + validate ─────────
path_ws = Path(tempfile.mkdtemp(prefix="cade_path_resolve_"))
try:
    fw = path_ws / "PathFw.edu"
    mod = fw / "PathMod.m"
    (fw / "IdentityCard").mkdir(parents=True)
    (fw / "IdentityCard" / "IdentityCard.h").write_text("// ic", encoding="utf-8")
    (fw / "Imakefile.mk").write_text("", encoding="utf-8")
    mod.mkdir()
    (mod / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY", encoding="utf-8")
    msg = fw / "CNext" / "resources" / "msgcatalog"
    (msg / "Simplified_Chinese").mkdir(parents=True)
    (msg / "PathFw.CATNls").write_text("Title=\"PathFw\";\n", encoding="utf-8")
    (msg / "Simplified_Chinese" / "PathFw.CATNls").write_bytes(
        "Title=\"\xb2\xe2\xca\xd4\";\n".encode("latin-1")
    )
    dico_dir = fw / "CNext" / "code" / "dictionary"
    dico_dir.mkdir(parents=True)
    (dico_dir / "PathFw.dico").write_text("PathMod PathMod\n", encoding="utf-8")

    sync_from_mod = build_module.sync_runtime_view(mod)
    nls_en = path_ws / "win_b64" / "resources" / "msgcatalog" / "PathFw.CATNls"
    nls_zh = (
        path_ws / "win_b64" / "resources" / "msgcatalog"
        / "Simplified_Chinese" / "PathFw.CATNls"
    )
    dico_rv = path_ws / "win_b64" / "code" / "dictionary" / "PathFw.dico"
    leaked = mod / "win_b64"
    check("module-scoped sync writes NLS to workspace root",
          nls_en.is_file(), str(sync_from_mod.get("synced", [])))
    check("module-scoped sync includes Simplified_Chinese",
          nls_zh.is_file(), str(sync_from_mod.get("synced", [])))
    check("module-scoped sync writes dico to workspace root", dico_rv.is_file())
    check("module-scoped sync does not create Module.m/win_b64", not leaked.exists())

    shutil.rmtree(path_ws / "win_b64", ignore_errors=True)
    sync_from_edu = build_module.sync_runtime_view(fw)
    check(".edu-scoped sync still lands on workspace root",
          nls_zh.is_file() and not (fw / "win_b64").exists(),
          str(sync_from_edu.get("synced", [])))

    health_edu = build_module.validate_workspace(fw)
    check("validate_workspace(.edu) can_build",
          health_edu.get("can_build") is True, str(health_edu))
    check("validate_workspace(.edu) does not report missing framework",
          not any("No .edu framework found" in i for i in health_edu.get("issues", [])),
          str(health_edu.get("issues", [])))
    health_mod = build_module.validate_workspace(mod)
    check("validate_workspace(.m) still module mode",
          health_mod.get("mode") == "module" and health_mod.get("can_build") is True,
          str(health_mod))
    resolved = build_module._resolve_workspace_root
    check("_resolve_workspace_root(.m) is workspace root", resolved(mod) == path_ws)
    check("_resolve_workspace_root(.edu) is workspace root", resolved(fw) == path_ws)
    check("_resolve_workspace_root(root) is unchanged", resolved(path_ws) == path_ws)
finally:
    shutil.rmtree(path_ws, ignore_errors=True)

# ── backup_id uniqueness: rollback points must never be overwritten ──────
# create_backup() used to slice strftime("%Y%m%d_%H%M%S_%f")[:17], keeping one
# microsecond digit. Every backup made inside the same ~100 ms window got the
# same id, and mkdir(exist_ok=True) silently reused the directory, so an
# earlier rollback point was destroyed while rollback() still reported
# success (restoring an intermediate state).
uniq_ws = Path(tempfile.mkdtemp(prefix="cade_backup_unique_"))
# Hoisted out of the try body so the finally clause can always reach it.
rv_root = Path(tempfile.mkdtemp(prefix="cade_rv_test_"))
try:
    src = uniq_ws / "UniqFW.edu" / "UniqMod.m" / "src"
    src.mkdir(parents=True)
    target = src / "Uniq.CATNls"
    true_original = 'A.Title = "a";\n'
    target.write_text(true_original, encoding="utf-8")

    mgr = BackupManager(uniq_ws)
    burst_ids = [mgr.create_backup(ChangeSet(action=f"burst{i}", description="b"))
                 for i in range(25)]
    check("backup ids are unique across a rapid burst",
          len(set(burst_ids)) == len(burst_ids),
          f"{len(set(burst_ids))} distinct of {len(burst_ids)}")
    check("each burst backup has its own directory",
          len([d for d in mgr.backup_dir.iterdir() if d.is_dir()]) == len(burst_ids),
          f"{len([d for d in mgr.backup_dir.iterdir() if d.is_dir()])} dirs")

    # Two sequential edits to the same file must each keep their own rollback
    # point, and the later one must not hold the earlier one's content.
    snapshots = []
    for content in ['B.Title = "b";', 'C.Title = "c";', 'D.Title = "d";']:
        cs = ChangeSet(action="seq", description="seq")
        cs.add_patch(Patch(file=target, operation="append", target="", content=content))
        snapshots.append(cs.apply(workspace_root=uniq_ws).get("rollback_id"))
    check("sequential backups on one file get distinct ids",
          len(set(snapshots)) == 3, str(snapshots))

    first_saved = (mgr.backup_dir / snapshots[0] / "modified"
                   / "UniqFW.edu" / "UniqMod.m" / "src" / "Uniq.CATNls")
    first_ok = (first_saved.is_file()
                and first_saved.read_text(encoding="utf-8") == true_original)
    check("earliest rollback point still holds the true original", first_ok,
          "" if first_ok else
          ("missing snapshot" if not first_saved.is_file() else "content mismatch"))

    # Roll back the OLDEST id: must restore the original, not an intermediate.
    restored = mgr.rollback(snapshots[0])
    restored_content = target.read_text(encoding="utf-8")
    oldest_ok = restored.get("status") == "success" and restored_content == true_original
    check("rolling back the oldest id restores the true original", oldest_ok,
          "" if oldest_ok else f"status={restored.get('status')} content={restored_content!r}")

    # Deterministic collision: freeze the clock so every call produces the
    # same base id, then verify the suffix loop allocates distinct dirs.
    frozen = datetime(2026, 1, 1, 0, 0, 0, 123456)

    class _FrozenDatetime:
        @staticmethod
        def now():
            return frozen

    with patch.object(backup_module, "datetime", _FrozenDatetime):
        frozen_ids = [
            mgr.create_backup(ChangeSet(action=f"frozen{i}", description="f"))
            for i in range(3)
        ]
    check("same-microsecond backups get suffixes instead of colliding",
          frozen_ids == ["20260101_000000_123456",
                         "20260101_000000_123456_1",
                         "20260101_000000_123456_2"],
          str(frozen_ids))
    check("each suffixed id has its own directory",
          all((mgr.backup_dir / i).is_dir() for i in frozen_ids))
    check("suffixed ids stay valid for _validate_backup_id",
          all(mgr._validate_backup_id(i) is None for i in frozen_ids))
    # ── create_runtime_view() CLI lifecycle ──────────────────────
    # runtime_view.py::create_runtime_view backs `python runtime_view.py
    # --create`. It is a *different* implementation from
    # build.create_runtime_view (which `cade rv` uses and whose finally is
    # already correct). This one writes .mkcreate_output.tmp and
    # .mkcreate_run.bat into the workspace itself, and its cleanup used to sit
    # inside the try body — so the timeout and exception handlers returned
    # straight past it and left both files in the user's workspace.
    # These fixtures live outside `workspace`: its own finally (L626) already
    # removed the root, so anything re-created under it survived the run.
    mk_ws = rv_root / "runtime_view_ws"
    fake_catia = rv_root / "fake_catia"
    mk_cmd_dir = fake_catia / "win_b64" / "code" / "command"
    mk_cmd_dir.mkdir(parents=True, exist_ok=True)
    (mk_cmd_dir / "mkinit.bat").write_text("@echo off\r\n", encoding="ascii")
    (mk_cmd_dir / "mkCreateRuntimeView.bat").write_text(
        "@echo off\r\n", encoding="ascii"
    )

    # Same tool layout minus mkinit.bat, to exercise the early return that
    # fires before the temp paths are assigned.
    noinit_catia = rv_root / "fake_catia_noinit"
    noinit_dir = noinit_catia / "win_b64" / "code" / "command"
    noinit_dir.mkdir(parents=True, exist_ok=True)
    (noinit_dir / "mkCreateRuntimeView.bat").write_text(
        "@echo off\r\n", encoding="ascii"
    )

    class _SilentLogger:
        def __init__(self, *args, **kwargs):
            pass

        def write(self, *args, **kwargs):
            pass

        def clear(self):
            pass

    class _SilentCache:
        def __init__(self, *args, **kwargs):
            pass

        def save(self, *args, **kwargs):
            pass

    def _run_runtime_view(run_patch, install):
        shutil.rmtree(mk_ws, ignore_errors=True)
        mk_ws.mkdir(parents=True, exist_ok=True)

        class _Env:
            config = {"CATIA_INSTALL": install}

            def load_config(self):
                return True

            def get_architecture(self):
                return "win_b64"

            def initialize(self):
                return {"ok": True}

            def resolve_tck_id(self):
                return None

            def run_command(self, cmd, ws):
                mkinit = Path(install) / "win_b64" / "code" / "command" / "mkinit.bat"
                if not mkinit.exists():
                    raise FileNotFoundError(f"mkinit.bat not found: {mkinit}")
                return [cmd], cmd

        with patch.object(build_module, "CAAEnvironment", _Env), patch.object(
            build_module.subprocess, "run", **run_patch
        ):
            return runtime_view_module.create_runtime_view(mk_ws)

    def _mkcreate_residue():
        return [
            name
            for name in (".mkcreate_output.tmp", ".mkcreate_run.bat")
            if (mk_ws / name).exists()
        ]

    def _fake_success(*_args, **_kwargs):
        # Stand in for mkCreateRuntimeView actually producing the view.
        # subprocess.run's argv is positional, hence *args.
        (mk_ws / "win_b64" / "code").mkdir(parents=True, exist_ok=True)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    ok_result = _run_runtime_view({"side_effect": _fake_success}, str(fake_catia))
    check("runtime_view success reports success",
          ok_result.get("status") == "success", str(ok_result.get("status")))
    check("runtime_view success leaves no .mkcreate_* files",
          _mkcreate_residue() == [], str(_mkcreate_residue()))

    timeout_result = _run_runtime_view(
        {"side_effect": subprocess.TimeoutExpired("cmd", 300)}, str(fake_catia)
    )
    check("runtime_view timeout keeps its timeout status",
          timeout_result.get("status") == "timeout",
          str(timeout_result.get("status")))
    check("runtime_view timeout leaves no .mkcreate_* files",
          _mkcreate_residue() == [], str(_mkcreate_residue()))

    boom_result = _run_runtime_view(
        {"side_effect": RuntimeError("boom")}, str(fake_catia)
    )
    check("runtime_view exception keeps its error status",
          boom_result.get("status") == "error", str(boom_result.get("status")))
    check("runtime_view exception leaves no .mkcreate_* files",
          _mkcreate_residue() == [], str(_mkcreate_residue()))

    # Early return fires before tmpfile/batfile are assigned; the finally
    # guard must tolerate those still being None instead of raising.
    early_result = _run_runtime_view({"side_effect": _fake_success}, str(noinit_catia))
    check("runtime_view missing mkinit.bat returns error, not a crash",
          early_result.get("status") == "error",
          str(early_result.get("message"))[:70])
    check("runtime_view missing mkinit.bat leaves no .mkcreate_* files",
          _mkcreate_residue() == [], str(_mkcreate_residue()))
finally:
    shutil.rmtree(uniq_ws, ignore_errors=True)
    shutil.rmtree(rv_root, ignore_errors=True)

# ── merge_changesets: contract alignment & data integrity (R-1) ───────────
# 1. Binary payloads were dropped by merge_changesets(), leading to apply() rejection.
# 2. created + patch was falsely flagged as conflict.
# 3. Contributor metadata was lost.
# 4. Same-content created across ChangeSets is idempotent.
merge_ws = Path(tempfile.mkdtemp(prefix="cade_merge_cs_"))
try:
    # (1) Binary payload preservation through merge_changesets & disk write
    bin_cs1 = ChangeSet(action="cmd", description="create command")
    bin_file = merge_ws / "icon.bmp"
    bin_data = b"\x42\x4d\x1e\x00\x00\x00\x00\x00\x00\x00\x1a\x00\x00\x00"
    bin_cs1.add_create_binary(bin_file, bin_data)
    bin_cs2 = ChangeSet(action="doc", description="docs")
    bin_cs2.add_create(merge_ws / "doc.txt", "doc text")

    merged_bin = merge_changesets(bin_cs1, bin_cs2)
    check("merge_changesets carries over _binary payload",
          str(bin_file) in merged_bin._binary and merged_bin._binary[str(bin_file)] == bin_data)
    bin_apply = merged_bin.apply(workspace_root=merge_ws)
    check("merged binary changeset applies successfully",
          bin_apply["status"] == "applied", str(bin_apply.get("errors", [])))
    check("merged binary file written to disk",
          bin_file.is_file() and bin_file.read_bytes() == bin_data)

    # (2) created + patch is valid and does not raise conflict
    patch_file = merge_ws / "patched.txt"
    cs_create = ChangeSet(action="create", description="create file")
    cs_create.add_create(patch_file, "line1\nline2\n")
    cs_patch = ChangeSet(action="patch", description="patch file")
    cs_patch.add_patch(Patch(file=patch_file, operation="append", target="", content="line3\n"))

    merged_patch = merge_changesets(cs_create, cs_patch)
    check("merge_changesets allows created + patch without conflict",
          "merge_conflicts" not in merged_patch.metadata,
          str(merged_patch.metadata.get("merge_conflicts", [])))
    patch_apply = merged_patch.apply(workspace_root=merge_ws)
    check("merged created + patch applies cleanly",
          patch_apply["status"] == "applied", str(patch_apply.get("errors", [])))
    check("patched file contains both original and appended content",
          patch_file.is_file()
          and "line1" in patch_file.read_text(encoding="utf-8")
          and "line3" in patch_file.read_text(encoding="utf-8"))

    # (3) Contributor metadata preservation
    cs_meta1 = ChangeSet(action="c1", description="c1")
    cs_meta1.merge_metadata(author="Alice", generator="v1")
    cs_meta2 = ChangeSet(action="c2", description="c2")
    cs_meta2.merge_metadata(tool="CADETool", generator="v1")

    merged_meta = merge_changesets(cs_meta1, cs_meta2)
    check("merge_changesets preserves contributor metadata keys",
          merged_meta.metadata.get("author") == "Alice" and
          merged_meta.metadata.get("tool") == "CADETool" and
          merged_meta.metadata.get("generator") == "v1",
          str(merged_meta.metadata))

    # (4) Idempotent on same-content created vs conflict on differing content
    cs_idem1 = ChangeSet(action="i1", description="i1")
    cs_idem2 = ChangeSet(action="i2", description="i2")
    idem_path = merge_ws / "same.txt"
    cs_idem1.add_create(idem_path, "identical")
    cs_idem2.add_create(idem_path, "identical")
    merged_idem = merge_changesets(cs_idem1, cs_idem2)
    check("same-content created across changesets is idempotent",
          "merge_conflicts" not in merged_idem.metadata and
          merged_idem.created.get(str(idem_path)) == "identical",
          str(merged_idem.metadata.get("merge_conflicts", [])))

    # (5) R-1-B: Differing binary payloads on same path keep first and warn
    bin_diff_1 = ChangeSet(action="b1", description="b1")
    bin_diff_2 = ChangeSet(action="b2", description="b2")
    diff_bin_file = merge_ws / "conflict_icon.bmp"
    data1 = b"\x42\x4d\x01\x01"
    data2 = b"\x42\x4d\x02\x02"
    bin_diff_1.add_create_binary(diff_bin_file, data1)
    bin_diff_2.add_create_binary(diff_bin_file, data2)
    merged_diff_bin = merge_changesets(bin_diff_1, bin_diff_2)
    check("differing binary payloads keeps first queued bytes",
          merged_diff_bin._binary.get(str(diff_bin_file)) == data1)
    check("differing binary payloads emits conflict warning",
          any("binary conflict" in w for w in merged_diff_bin.warnings),
          str(merged_diff_bin.warnings))

    # (6) R-1-B: Contributor metadata key conflict keeps first and warns
    meta_c1 = ChangeSet(action="m1", description="m1")
    meta_c2 = ChangeSet(action="m2", description="m2")
    meta_c1.merge_metadata(priority="high")
    meta_c2.merge_metadata(priority="low")
    merged_meta_conflict = merge_changesets(meta_c1, meta_c2)
    check("metadata conflict keeps first queued value",
          merged_meta_conflict.metadata.get("priority") == "high",
          str(merged_meta_conflict.metadata))
    check("metadata conflict emits warning",
          any("metadata conflict" in w for w in merged_meta_conflict.warnings),
          str(merged_meta_conflict.warnings))

    # (7) R-1-B: Immutability of input changesets (pure function semantics)
    orig_c1 = ChangeSet(action="orig1", description="orig1")
    orig_c1.add_create(merge_ws / "f1.txt", "content1")
    orig_c1.merge_metadata(k1="v1")
    orig_c2 = ChangeSet(action="orig2", description="orig2")
    orig_c2.add_create(merge_ws / "f2.txt", "content2")
    orig_c2.merge_metadata(k2="v2")

    c1_created_before = dict(orig_c1.created)
    c1_meta_before = dict(orig_c1.metadata)
    c2_created_before = dict(orig_c2.created)

    _ = merge_changesets(orig_c1, orig_c2)

    check("merge_changesets does not mutate input cs1 created",
          orig_c1.created == c1_created_before)
    check("merge_changesets does not mutate input cs1 metadata",
          orig_c1.metadata == c1_meta_before)
    check("merge_changesets does not mutate input cs2 created",
          orig_c2.created == c2_created_before)

    # (8) R-1-B: Cross-ChangeSet created vs modified conflict
    cs_cross_create = ChangeSet(action="cr", description="cr")
    cs_cross_modify = ChangeSet(action="mo", description="mo")
    cross_file = merge_ws / "cross.txt"
    cs_cross_create.add_create(cross_file, "created content")
    cs_cross_modify.add_modify(cross_file, "modified content")
    merged_cross = merge_changesets(cs_cross_create, cs_cross_modify)
    check("cross-changeset created + modified flags conflict",
          any("conflict on" in c.lower() for c in merged_cross.metadata.get("merge_conflicts", [])),
          str(merged_cross.metadata.get("merge_conflicts", [])))

    # (9) R-1-B: Inheritance of existing merge_conflicts from inputs
    cs_with_conflict = ChangeSet(action="conflicted", description="conflicted")
    cs_with_conflict.metadata["merge_conflicts"] = ["prior conflict on file.txt"]
    cs_normal = ChangeSet(action="norm", description="norm")
    merged_inherited = merge_changesets(cs_with_conflict, cs_normal)
    check("existing merge_conflicts carried over without loss",
          "prior conflict on file.txt" in merged_inherited.metadata.get("merge_conflicts", []),
          str(merged_inherited.metadata.get("merge_conflicts", [])))
finally:
    shutil.rmtree(merge_ws, ignore_errors=True)

# ── add_command_to_workbench: decoupled 4-param Header & Pre-validation (R-2-C) ──
# S1 (0 HeaderClass): Derives AddinClassHeader + injects MacDeclareHeader + 4-param registration
# S2 (1 HeaderClass): Reuses existing HeaderClass, does not duplicate MacDeclareHeader
# S3 (>1 HeaderClass): Multiple MacDeclareHeader declarations -> refuses to guess, zero mutations
# S4 (完全重复注册): Same (HeaderClass, HeaderID, LoadName, ClassName) -> idempotent, no modifications
# S5 (同 identity 异 payload): Same (HeaderClass, HeaderID) with different LoadName/ClassName -> conflict error
# S6 (Metadata E2E): create_executable_command full flow carries load_name/class_name/module/command
# S7 (Orchestrator Pre-validation): Pre-validation Gate fails before any mutation; ChangeSet is None / empty
# S8 (External Header 隔离): Addin source contains NO #include "{Command}Header.h"
# S9 (Lexical false-positive): Comments & string literals do not trigger false declarations or conflicts
# S10 (created/modified/disk 三来源): Correctly reads from and writes to disk, cs.modified, and cs.created
wb_ws = Path(tempfile.mkdtemp(prefix="cade_wb_test_"))
try:
    fw_dir = wb_ws / "TestFW.edu"
    (fw_dir / "IdentityCard").mkdir(parents=True)
    (fw_dir / "IdentityCard" / "IdentityCard.h").write_text("// ic", encoding="utf-8")
    (fw_dir / "Imakefile.mk").write_text("", encoding="utf-8")

    mod_dir = fw_dir / "TestMod.m"
    src_dir = mod_dir / "src"
    src_dir.mkdir(parents=True)
    (mod_dir / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY", encoding="utf-8")

    # (1) Existing disk command
    (src_dir / "DiskCmd.cpp").write_text(
        "CATStateCommand BuildGraph\n", encoding="utf-8"
    )

    # Workbench with Addin source (0 headers declared)
    addin_cpp = src_dir / "SampleWorkbenchAddin.cpp"
    addin_initial = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include <iostream>\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_initial, encoding="utf-8")

    ctx = ActionContext(wb_ws)

    # ── S1: 0 HeaderClass ──
    r1 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod")
    check("S1: add_command_to_workbench status is success/pending",
          r1.get("status") in ("success", "pending"), str(r1))
    cs1_mod = r1.get("changeset", {}).get("modified", {})
    new_addin_1 = cs1_mod.get(str(addin_cpp), "")
    check("S1: derives and injects MacDeclareHeader(SampleWorkbenchAddinHeader)",
          "MacDeclareHeader(SampleWorkbenchAddinHeader);" in new_addin_1, new_addin_1)
    check("S1: registers 4-param header in CreateCommands()",
          'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);' in new_addin_1, new_addin_1)
    check("S1: declaration inserted below includes",
          '#include <iostream>\n\nMacDeclareHeader(SampleWorkbenchAddinHeader);' in new_addin_1, new_addin_1)

    # ── S2: 1 HeaderClass ──
    addin_single_hdr = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include "CATCommandHeader.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(CustomWksHeader);\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_single_hdr, encoding="utf-8")
    ctx.refresh(force=True)
    r2 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod")
    check("S2: status is success/pending", r2.get("status") in ("success", "pending"), str(r2))
    new_addin_2 = r2.get("changeset", {}).get("modified", {}).get(str(addin_cpp), "")
    check("S2: reuses existing CustomWksHeader in registration",
          'new CustomWksHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);' in new_addin_2, new_addin_2)
    check("S2: does not inject duplicate MacDeclareHeader",
          new_addin_2.count("MacDeclareHeader") == 1, new_addin_2)

    # ── S3: >1 HeaderClass ──
    addin_multi_hdr = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include "CATCommandHeader.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(HeaderOne);\n'
        'MacDeclareHeader(HeaderTwo);\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_multi_hdr, encoding="utf-8")
    ctx.refresh(force=True)
    r3 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod")
    check("S3: multiple declarations return error", r3.get("status") == "error", str(r3))
    check("S3: error message explains multiple declarations",
          "multiple MacDeclareHeader" in r3.get("message", ""), r3.get("message", ""))
    check("S3: no changeset modifications returned",
          r3.get("changeset") is None, str(r3))

    # ── S4: 完全重复注册 (Idempotency) ──
    addin_with_reg = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include "CATCommandHeader.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(SampleWorkbenchAddinHeader);\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_with_reg, encoding="utf-8")
    ctx.refresh(force=True)
    r4 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod")
    check("S4: idempotent call succeeds/pending", r4.get("status") in ("success", "pending"), str(r4))
    r4_mod = r4.get("changeset", {}).get("modified", {})
    check("S4: identical registration produces no modifications",
          str(addin_cpp) not in r4_mod, str(r4_mod))

    # ── S5: 同 identity 异 payload (Conflict) ──
    # Case A: Different LoadName
    r5a = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="DifferentMod")
    check("S5a: different LoadName returns error", r5a.get("status") == "error", str(r5a))
    check("S5a: error reports conflict", "conflict" in r5a.get("message", "").lower(), r5a.get("message", ""))

    # Case B: Different ClassName
    cs_diff_cls = ChangeSet(action="diff", description="diff")
    cs_diff_cls.merge_metadata(class_name="DifferentClass", load_name="TestMod", command="DiskCmd")
    r5b = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", cs=cs_diff_cls)
    check("S5b: different ClassName returns error", r5b.get("status") == "error", str(r5b))
    check("S5b: error reports conflict", "conflict" in r5b.get("message", "").lower(), r5b.get("message", ""))

    # ── S6: Metadata E2E (create_executable_command) ──
    addin_cpp.write_text(addin_single_hdr, encoding="utf-8")
    ctx.refresh(force=True)
    r6 = create_executable_command(
        ctx,
        name="E2ECmd",
        module="TestMod.m",
        framework="TestFW.edu",
        add_to_workbench="SampleWorkbench",
        load_name="CustomLoadName",
    )
    check("S6: create_executable_command returns pending", r6.get("status") == "pending", str(r6))
    cs6 = r6.get("changeset", {})
    meta6 = cs6.get("metadata", {})
    check("S6: metadata contains command", meta6.get("command") == "E2ECmd", str(meta6))
    check("S6: metadata contains class_name", meta6.get("class_name") == "E2ECmd", str(meta6))
    check("S6: metadata contains load_name", meta6.get("load_name") == "CustomLoadName", str(meta6))
    check("S6: metadata contains module", meta6.get("module") == "TestMod.m", str(meta6))
    addin_6 = cs6.get("modified", {}).get(str(addin_cpp), "")
    check("S6: 4-param header registration in Addin source",
          'new CustomWksHeader("E2ECmdHdr", "CustomLoadName", "E2ECmd", (void *)NULL);' in addin_6, addin_6)

    # ── S7: Orchestrator Pre-validation Gate (A-3 Closure) ──
    # Case A: Missing workbench
    r7a = create_executable_command(
        ctx,
        name="GateFailCmdA",
        module="TestMod.m",
        framework="TestFW.edu",
        add_to_workbench="NonExistentWorkbench",
    )
    check("S7a: pre-validation fails for missing workbench", r7a.get("status") == "error", str(r7a))
    check("S7a: changeset is None (zero mutation)", r7a.get("changeset") is None, str(r7a))

    # Case B: Multi-header workbench fails at pre-validation gate
    addin_cpp.write_text(addin_multi_hdr, encoding="utf-8")
    ctx.refresh(force=True)
    r7b = create_executable_command(
        ctx,
        name="GateFailCmdB",
        module="TestMod.m",
        framework="TestFW.edu",
        add_to_workbench="SampleWorkbench",
    )
    check("S7b: pre-validation fails for multi-header workbench", r7b.get("status") == "error", str(r7b))
    check("S7b: changeset is None (zero mutation)", r7b.get("changeset") is None, str(r7b))
    check("S7b: no command files created on disk", not (src_dir / "GateFailCmdB.cpp").exists())

    # Case C: Missing CreateCommands() method in Addin source
    addin_missing_cc = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include "CATCommandHeader.h"\n\n'
        '// CATCmdWorkbench\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(CustomWksHeader);\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_missing_cc, encoding="utf-8")
    ctx.refresh(force=True)
    r7c = create_executable_command(
        ctx,
        name="GateFailCmdC",
        module="TestMod.m",
        framework="TestFW.edu",
        add_to_workbench="SampleWorkbench",
    )
    check("S7c: pre-validation fails for missing CreateCommands()", r7c.get("status") == "error", str(r7c))
    check("S7c: error explains CreateCommands missing", "CreateCommands" in r7c.get("message", ""), r7c.get("message", ""))
    check("S7c: changeset is None (zero mutation)", r7c.get("changeset") is None, str(r7c))
    check("S7c: no command files created on disk", not (src_dir / "GateFailCmdC.cpp").exists())

    # Case D: Registration payload conflict at pre-validation gate
    addin_conflict = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include "CATCommandHeader.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(CustomWksHeader);\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new CustomWksHeader("GateFailCmdDHdr", "ExistingMod", "OtherClass", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_conflict, encoding="utf-8")
    ctx.refresh(force=True)
    r7d = create_executable_command(
        ctx,
        name="GateFailCmdD",
        module="TestMod.m",
        framework="TestFW.edu",
        add_to_workbench="SampleWorkbench",
        load_name="TestMod",
    )
    check("S7d: pre-validation fails for payload conflict", r7d.get("status") == "error", str(r7d))
    check("S7d: error mentions conflict", "conflict" in r7d.get("message", "").lower(), r7d.get("message", ""))
    check("S7d: changeset is None (zero mutation)", r7d.get("changeset") is None, str(r7d))
    check("S7d: no command files created on disk", not (src_dir / "GateFailCmdD.cpp").exists())

    # Case E: Completely identical registration (idempotent) passes pre-validation gate
    addin_idempotent = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include "CATCommandHeader.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(CustomWksHeader);\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new CustomWksHeader("GatePassCmdEHdr", "CustomLoadName", "GatePassCmdE", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_idempotent, encoding="utf-8")
    ctx.refresh(force=True)
    r7e = create_executable_command(
        ctx,
        name="GatePassCmdE",
        module="TestMod.m",
        framework="TestFW.edu",
        add_to_workbench="SampleWorkbench",
        load_name="CustomLoadName",
    )
    check("S7e: pre-validation passes for idempotent registration", r7e.get("status") == "pending", str(r7e))
    cs7e = r7e.get("changeset", {})
    check("S7e: idempotent addin has no modification queued",
          str(addin_cpp) not in cs7e.get("modified", {}), str(cs7e.get("modified", {})))

    # ── S8: External Header 隔离 ──
    check("S8: new_addin_1 has no DiskCmdHeader.h include",
          '#include "DiskCmdHeader.h"' not in new_addin_1, new_addin_1)
    check("S8: new_addin_2 has no DiskCmdHeader.h include",
          '#include "DiskCmdHeader.h"' not in new_addin_2, new_addin_2)
    check("S8: addin_6 has no E2ECmdHeader.h include",
          '#include "E2ECmdHeader.h"' not in addin_6, addin_6)

    # ── S9: Lexical false-positive ──
    addin_lexical = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include <iostream>\n\n'
        '// MacDeclareHeader(FakeCommentHeader);\n'
        '/* MacDeclareHeader(FakeBlockCommentHeader);\n'
        '   new SampleWorkbenchAddinHeader("DiskCmdHdr", "ConflictMod", "ConflictClass", (void *)NULL);\n'
        '*/\n'
        'const char* dummy = "MacDeclareHeader(FakeStringHeader)";\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    // new SampleWorkbenchAddinHeader("DiskCmdHdr", "CommentMod", "CommentClass", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_lexical, encoding="utf-8")
    ctx.refresh(force=True)
    r9 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod")
    check("S9: status is success/pending despite comment traps",
          r9.get("status") in ("success", "pending"), str(r9))
    new_addin_9 = r9.get("changeset", {}).get("modified", {}).get(str(addin_cpp), "")
    check("S9: ignores fake headers in comments and derives AddinClassHeader",
          "MacDeclareHeader(SampleWorkbenchAddinHeader);" in new_addin_9, new_addin_9)
    check("S9: injects 4-param registration without false conflict",
          'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);' in new_addin_9, new_addin_9)

    # ── S10: created / modified / disk 三来源 ──
    # 10a. cs.modified: Addin source in cs.modified is preserved and extended
    cs_mod = ChangeSet(action="mod", description="mod")
    cs_mod.add_modify(addin_cpp, addin_initial + "\n// pre-existing change in cs.modified\n")
    r10a = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod", cs=cs_mod)
    new_addin_10a = r10a.get("changeset", {}).get("modified", {}).get(str(addin_cpp), "")
    check("S10a: preserves pre-existing change in cs.modified",
          "// pre-existing change in cs.modified" in new_addin_10a, new_addin_10a)
    check("S10a: registers command in cs.modified content",
          'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);' in new_addin_10a, new_addin_10a)

    # 10b. cs.created: Addin source in cs.created is updated in cs.created, not moved to cs.modified
    cs_created = ChangeSet(action="create", description="create")
    fake_created_addin = src_dir / "NewWorkbenchAddin.cpp"
    fake_created_content = (
        '#include "NewWorkbenchAddin.h"\n\n'
        'void NewWorkbenchAddin::CreateCommands() {\n'
        '}\n'
    )
    cs_created.add_create(fake_created_addin, fake_created_content)
    wb_obj = next((w for w in ctx.snapshot.get_all_workbenches() if w.name.lower() == "sampleworkbench"), None)
    orig_addin_source = wb_obj.addin_source
    wb_obj.addin_source = fake_created_addin
    try:
        r10b = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod", cs=cs_created)
        check("S10b: updates cs.created[str(addin)]",
              str(fake_created_addin) in cs_created.created, str(cs_created.created.keys()))
        check("S10b: does not put created addin into cs.modified",
              str(fake_created_addin) not in cs_created.modified, str(cs_created.modified.keys()))
        check("S10b: created content has 4-param header registration",
              'new NewWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);' in cs_created.created[str(fake_created_addin)],
              cs_created.created[str(fake_created_addin)])
    finally:
        wb_obj.addin_source = orig_addin_source
finally:
    shutil.rmtree(wb_ws, ignore_errors=True)

# ── R-3-A: Resource Binding (.CATNls, .CATRsc, Icon Binary, Pre-validation Gate) ──
# RA1 (无既有 CATNls/CATRsc): Creates {HeaderClass}.CATNls & {HeaderClass}.CATRsc & Simplified_Chinese
# RA2 (磁盘已有相同配置): Disk-state idempotency: ChangeSet does not re-add or modify identical resources
# RA3 (CATNls 同 key 异值冲突): Gate & add_command_to_workbench return conflict error
# RA4 (CATRsc 同 key 异值冲突): Gate & add_command_to_workbench return conflict error
# RA5 (已有其他 Header 资源): Appends new header resources while preserving existing entries
# RA6 (中文 NLS 编码与目录): Simplified_Chinese/{HeaderClass}.CATNls generated and readable as GBK
# RA7 (Resource Host 不存在): Pre-validation Gate catches missing host before CS creation (A-3 zero mutation)
# RA8 (端到端编排调用): create_executable_command full flow produces C++, Header reg, NLS, RSC
# RA9 (同一 ChangeSet 连续两次 queue): Staged-state idempotency: duplicate queueing produces no extra lines
# RA10 (图标文件内容冲突): Target icon exists with different bytes -> hard conflict error
ra_ws = Path(tempfile.mkdtemp(prefix="cade_ra_test_"))
try:
    fw_dir = ra_ws / "TestFW.edu"
    (fw_dir / "IdentityCard").mkdir(parents=True)
    (fw_dir / "IdentityCard" / "IdentityCard.h").write_text("// ic", encoding="utf-8")
    (fw_dir / "Imakefile.mk").write_text("", encoding="utf-8")

    mod_dir = fw_dir / "TestMod.m"
    src_dir = mod_dir / "src"
    src_dir.mkdir(parents=True)
    (mod_dir / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY", encoding="utf-8")

    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph\n", encoding="utf-8")

    addin_cpp = src_dir / "SampleWorkbenchAddin.cpp"
    addin_initial = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include <iostream>\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_initial, encoding="utf-8")

    ctx = ActionContext(ra_ws)

    # ── RA1: 无既有 CATNls / CATRsc ──
    r_ra1 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod")
    check("RA1: add_command_to_workbench status is success/pending",
          r_ra1.get("status") in ("success", "pending"), str(r_ra1))
    cs_ra1 = r_ra1.get("changeset", {})
    created_ra1 = cs_ra1.get("created", {})

    nls_path_ra1 = fw_dir / "CNext" / "resources" / "msgcatalog" / "SampleWorkbenchAddinHeader.CATNls"
    rsc_path_ra1 = fw_dir / "CNext" / "resources" / "msgcatalog" / "SampleWorkbenchAddinHeader.CATRsc"
    zh_nls_path_ra1 = fw_dir / "CNext" / "resources" / "msgcatalog" / "Simplified_Chinese" / "SampleWorkbenchAddinHeader.CATNls"

    check("RA1: creates English CATNls in ChangeSet", str(nls_path_ra1) in created_ra1, str(created_ra1.keys()))
    check("RA1: creates CATRsc in ChangeSet", str(rsc_path_ra1) in created_ra1, str(created_ra1.keys()))
    check("RA1: creates Simplified_Chinese CATNls in ChangeSet", str(zh_nls_path_ra1) in created_ra1, str(created_ra1.keys()))

    nls_content_ra1 = created_ra1.get(str(nls_path_ra1), "")
    check("RA1: English CATNls has HeaderClass.HeaderID.Title",
          'SampleWorkbenchAddinHeader.DiskCmdHdr.Title     = "DiskCmd";' in nls_content_ra1, nls_content_ra1)
    check("RA1: English CATNls has HeaderClass.HeaderID.ShortHelp",
          'SampleWorkbenchAddinHeader.DiskCmdHdr.ShortHelp = "DiskCmd";' in nls_content_ra1, nls_content_ra1)

    rsc_content_ra1 = created_ra1.get(str(rsc_path_ra1), "")
    check("RA1: CATRsc has HeaderClass.HeaderID.Icon.Normal",
          'SampleWorkbenchAddinHeader.DiskCmdHdr.Icon.Normal = "I_diskcmd";' in rsc_content_ra1, rsc_content_ra1)

    # ── RA2: 磁盘已有完全相同资源 (磁盘态幂等) ──
    ChangeSet.from_dict(cs_ra1).apply(workspace_root=ra_ws)
    ctx.refresh(force=True)

    r_ra2 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod")
    check("RA2: status is success/pending", r_ra2.get("status") in ("success", "pending"), str(r_ra2))
    cs_ra2 = r_ra2.get("changeset", {})
    created_ra2 = cs_ra2.get("created", {})
    modified_ra2 = cs_ra2.get("modified", {})

    check("RA2: NLS not re-created", str(nls_path_ra1) not in created_ra2, str(created_ra2.keys()))
    check("RA2: RSC not re-created", str(rsc_path_ra1) not in created_ra2, str(created_ra2.keys()))
    check("RA2: NLS not modified on disk-state match", str(nls_path_ra1) not in modified_ra2, str(modified_ra2.keys()))
    check("RA2: RSC not modified on disk-state match", str(rsc_path_ra1) not in modified_ra2, str(modified_ra2.keys()))

    # ── RA3: CATNls 同 key 异值冲突 ──
    r_ra3 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod", title="ConflictingTitle")
    check("RA3: returns error on NLS value conflict", r_ra3.get("status") == "error", str(r_ra3))
    check("RA3: error reports conflict", "conflict" in r_ra3.get("message", "").lower(), r_ra3.get("message", ""))

    # ── RA4: CATRsc 同 key 异值冲突 ──
    r_ra4 = add_command_to_workbench(ctx, "DiskCmd", "SampleWorkbench", load_name="TestMod", icon="ConflictingIcon")
    check("RA4: returns error on RSC value conflict", r_ra4.get("status") == "error", str(r_ra4))
    check("RA4: error reports conflict", "conflict" in r_ra4.get("message", "").lower(), r_ra4.get("message", ""))

    # ── RA5: 工作台已有其他 Header 资源 ──
    existing_nls_with_other = (
        nls_path_ra1.read_text(encoding="utf-8")
        + '\nSampleWorkbenchAddinHeader.OtherCmdHdr.Title     = "Other Title";\n'
    )
    nls_path_ra1.write_text(existing_nls_with_other, encoding="utf-8")

    (src_dir / "NewCmd.cpp").write_text("CATStateCommand BuildGraph\n", encoding="utf-8")
    ctx.refresh(force=True)
    r_ra5 = add_command_to_workbench(ctx, "NewCmd", "SampleWorkbench", load_name="TestMod")
    check("RA5: status is success/pending", r_ra5.get("status") in ("success", "pending"), str(r_ra5))
    cs_ra5 = r_ra5.get("changeset", {})
    mod_ra5 = cs_ra5.get("modified", {})
    check("RA5: NLS is in modified", str(nls_path_ra1) in mod_ra5, str(mod_ra5.keys()))
    new_nls_content_5 = mod_ra5.get(str(nls_path_ra1), "")
    check("RA5: preserves existing OtherCmdHdr", "OtherCmdHdr" in new_nls_content_5, new_nls_content_5)
    check("RA5: appends NewCmdHdr", "NewCmdHdr" in new_nls_content_5, new_nls_content_5)

    # ── RA6: 中文 NLS 编码与目录 ──
    check("RA6: Simplified_Chinese directory exists", zh_nls_path_ra1.parent.exists(), str(zh_nls_path_ra1.parent))
    check("RA6: Simplified_Chinese file exists on disk", zh_nls_path_ra1.exists(), str(zh_nls_path_ra1))
    zh_bytes = zh_nls_path_ra1.read_bytes()
    zh_text = zh_bytes.decode("gbk")
    check("RA6: file is valid GBK and contains Chinese comments/entries", "命令头" in zh_text, zh_text)

    # ── RA7: Resource Host 不存在 (Pre-validation Gate & 零污染) ──
    from meta_model import Workbench
    wb_nohost = Workbench(path=addin_cpp, name="NoHostWorkbench", framework=None, addin_source=addin_cpp)
    ctx.snapshot.frameworks[0].workbenches.append(wb_nohost)
    try:
        r_ra7 = create_executable_command(
            ctx,
            name="NoHostCmd",
            module="TestMod.m",
            framework="TestFW.edu",
            add_to_workbench="NoHostWorkbench",
        )
        check("RA7: pre-validation gate fails when workbench has no framework",
              r_ra7.get("status") == "error", str(r_ra7))
        check("RA7: error explains missing framework",
              "framework" in r_ra7.get("message", "").lower(), r_ra7.get("message", ""))
        check("RA7: changeset is None (zero mutation)", r_ra7.get("changeset") is None, str(r_ra7))
        check("RA7: no command source created on disk", not (src_dir / "NoHostCmd.cpp").exists())
    finally:
        ctx.snapshot.frameworks[0].workbenches.remove(wb_nohost)

    # ── RA8: 端到端编排调用 (create_executable_command) ──
    r_ra8 = create_executable_command(
        ctx,
        name="E2EResCmd",
        module="TestMod.m",
        framework="TestFW.edu",
        add_to_workbench="SampleWorkbench",
        tooltip="Execute E2E Command",
        icon_style="geo",
    )
    check("RA8: create_executable_command returns pending", r_ra8.get("status") == "pending", str(r_ra8))
    cs_ra8 = r_ra8.get("changeset", {})
    created_ra8 = cs_ra8.get("created", {})
    mod_ra8 = cs_ra8.get("modified", {})

    cmd_cpp_ra8 = src_dir / "E2EResCmd.cpp"
    check("RA8: creates command source file", str(cmd_cpp_ra8) in created_ra8, str(created_ra8.keys()))

    addin_ra8 = mod_ra8.get(str(addin_cpp), "")
    check("RA8: registers 4-param header in Addin source",
          'new SampleWorkbenchAddinHeader("E2EResCmdHdr", "TestMod", "E2EResCmd", (void *)NULL);' in addin_ra8, addin_ra8)

    nls_ra8 = mod_ra8.get(str(nls_path_ra1), created_ra8.get(str(nls_path_ra1), ""))
    check("RA8: workbench NLS has E2EResCmd entries", "E2EResCmdHdr.Title" in nls_ra8, nls_ra8)
    rsc_ra8 = mod_ra8.get(str(rsc_path_ra1), created_ra8.get(str(rsc_path_ra1), ""))
    check("RA8: workbench RSC has E2EResCmd icon entry", "E2EResCmdHdr.Icon.Normal" in rsc_ra8, rsc_ra8)

    # ── RA9: 同一 ChangeSet 连续两次 queue (内存态幂等) ──
    from actions import inspect_header_resources, queue_header_resources
    cs_ra9 = ChangeSet(action="ra9", description="ra9")
    insp_ra9 = inspect_header_resources(
        ctx,
        workbench_name="SampleWorkbench",
        header_class="SampleWorkbenchAddinHeader",
        header_id="StagedIdempotentCmdHdr",
        command_name="StagedCmd",
        title="Staged Title",
        tooltip="Staged Tooltip",
        icon="staged_icon",
        cs=cs_ra9,
    )
    check("RA9: inspection status ok", insp_ra9.get("status") == "ok", str(insp_ra9))
    queue_header_resources(cs_ra9, insp_ra9, source="test_ra9")
    nls_key_ra9 = str(insp_ra9["nls_file"])
    rsc_key_ra9 = str(insp_ra9["rsc_file"])

    first_nls = cs_ra9.created.get(nls_key_ra9, cs_ra9.modified.get(nls_key_ra9, ""))
    first_rsc = cs_ra9.created.get(rsc_key_ra9, cs_ra9.modified.get(rsc_key_ra9, ""))

    # Second queue call on the exact same ChangeSet
    queue_header_resources(cs_ra9, insp_ra9, source="test_ra9")
    second_nls = cs_ra9.created.get(nls_key_ra9, cs_ra9.modified.get(nls_key_ra9, ""))
    second_rsc = cs_ra9.created.get(rsc_key_ra9, cs_ra9.modified.get(rsc_key_ra9, ""))

    check("RA9: NLS staged content identical after second queue (no duplicated lines)",
          first_nls == second_nls, f"First:\n{first_nls}\nSecond:\n{second_nls}")
    check("RA9: RSC staged content identical after second queue (no duplicated lines)",
          first_rsc == second_rsc, f"First:\n{first_rsc}\nSecond:\n{second_rsc}")

    # ── RA10: 图标文件内容冲突 ──
    (src_dir / "IconConflictCmd.cpp").write_text("CATStateCommand BuildGraph\n", encoding="utf-8")
    ctx.refresh(force=True)
    icon_dir_ra = fw_dir / "CNext" / "resources" / "graphic" / "icons" / "normal"
    icon_dir_ra.mkdir(parents=True, exist_ok=True)
    conflict_icon_file = icon_dir_ra / "I_conflict_icon.bmp"
    conflict_icon_file.write_bytes(b"BYTE_ORIGINAL_ON_DISK")

    r_ra10 = add_command_to_workbench(
        ctx,
        "IconConflictCmd",
        "SampleWorkbench",
        load_name="TestMod",
        icon="conflict_icon",
        icon_bytes=b"BYTE_DIFFERENT_INCOMING",
    )
    check("RA10: returns error on icon binary conflict", r_ra10.get("status") == "error", str(r_ra10))
    check("RA10: error message reports binary conflict",
          "Icon binary conflict" in r_ra10.get("message", ""), r_ra10.get("message", ""))
finally:
    shutil.rmtree(ra_ws, ignore_errors=True)

# ── R-3-B: Explicit Toolbar Mounting (attach_command_to_toolbar & inspect_toolbar_mount) ──
# RB1  (0 Toolbar): Returns error when CreateToolbars() contains no toolbars
# RB2  (1 Toolbar 隐式选择): Auto-selects the only toolbar when toolbar_id is omitted
# RB3  (1 Toolbar 显式选择): Selects the toolbar when toolbar_id matches
# RB4  (>1 Toolbar 无 ID): Rejects ambiguity with error listing available toolbars
# RB5  (>1 Toolbar 显式选择): Selects the specified toolbar among multiple
# RB6  (无效 toolbar_id): Returns error when requested toolbar_id does not exist
# RB7  (空 Toolbar 挂载): Uses SetAccessChild on empty toolbar container
# RB8  (非空 Toolbar 挂载): Uses SetAccessNext on existing starter chain
# RB9  (多 Toolbar 链表隔离): Mutating one toolbar does not affect or cross-link another toolbar
# RB10 (MountKey 幂等零变更): (ToolbarID, HeaderID) already mounted -> ChangeSet zero mutation
# RB11 (跨 Toolbar 复用同一 Header): Same HeaderID mounted to different toolbar creates independent starter
# RB12 (Starter 变量名冲突去重): Colliding starter variable name gets deterministic numeric suffix
# RB13 (Menubar 容器排除): Container without AddToolbarView is ignored, not recognized as toolbar
# RB14 (事务门禁零变更): Inspection error results in changeset=None, leaves caller CS untouched
# RB15 (异常链表拓扑拦截): Forking / cycle / multiple SetAccessChild detected and rejected as hard error
# RB16 (语句残缺 / 缺失方法拦截): Incomplete C++ statement or missing CreateToolbars() rejected as hard error
rb_ws = Path(tempfile.mkdtemp(prefix="cade_rb_test_"))
try:
    from actions import attach_command_to_toolbar, inspect_toolbar_mount  # noqa: F401

    fw_dir = rb_ws / "TestFW.edu"
    (fw_dir / "IdentityCard").mkdir(parents=True)
    (fw_dir / "IdentityCard" / "IdentityCard.h").write_text("// ic", encoding="utf-8")
    (fw_dir / "Imakefile.mk").write_text("", encoding="utf-8")

    mod_dir = fw_dir / "TestMod.m"
    src_dir = mod_dir / "src"
    src_dir.mkdir(parents=True)
    (mod_dir / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY", encoding="utf-8")

    addin_cpp = src_dir / "SampleWorkbenchAddin.cpp"
    addin_header = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include <iostream>\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '}\n\n'
    )

    ctx = ActionContext(rb_ws)

    # ── RB1: 0 Toolbar ──
    addin_cpp.write_text(
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    return NULL;\n'
        '}\n',
        encoding="utf-8",
    )
    r_rb1 = attach_command_to_toolbar(ctx, "SampleWorkbench", "DiskCmdHdr")
    check("RB1: 0 toolbar returns error", r_rb1.get("status") == "error", str(r_rb1))
    check("RB1: error message explains no toolbars found",
          "no toolbars found" in r_rb1.get("message", "").lower(), r_rb1.get("message", ""))
    check("RB1: changeset is None (zero mutation)", r_rb1.get("changeset") is None, str(r_rb1))

    # ── RB13: Menubar 容器排除 (仅含 Menubar 仍报 0 toolbar) ──
    addin_cpp.write_text(
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pMenuBar, MenuBar);\n'
        '    SetAddinMenu(pMenuBar, 1);\n'
        '    return pMenuBar;\n'
        '}\n',
        encoding="utf-8",
    )
    r_rb13 = attach_command_to_toolbar(ctx, "SampleWorkbench", "DiskCmdHdr")
    check("RB13: Menubar lacking AddToolbarView is excluded (0 toolbar error)",
          r_rb13.get("status") == "error" and "no toolbars found" in r_rb13.get("message", "").lower(),
          str(r_rb13))

    # ── RB2 & RB7: 1 Toolbar 隐式选择 & 空 Toolbar 挂载 (SetAccessChild) ──
    addin_cpp.write_text(
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pSingleTlb, SingleTlb);\n'
        '    AddToolbarView(pSingleTlb, 1, Right);\n'
        '    return pSingleTlb;\n'
        '}\n',
        encoding="utf-8",
    )
    r_rb2 = attach_command_to_toolbar(ctx, "SampleWorkbench", "FirstCmdHdr")
    check("RB2: 1 toolbar implicit selection succeeds", r_rb2.get("status") in ("success", "pending"), str(r_rb2))
    cs_rb2 = r_rb2.get("changeset", {})
    check("RB2: metadata has selected toolbar_id", cs_rb2.get("metadata", {}).get("toolbar_id") == "SingleTlb", str(cs_rb2))
    ChangeSet.from_dict(cs_rb2).apply(workspace_root=rb_ws)

    content_rb2 = addin_cpp.read_text(encoding="utf-8")
    check("RB7: empty toolbar uses SetAccessChild",
          "SetAccessChild(pSingleTlb, pFirstCmdStr);" in content_rb2, content_rb2)
    check("RB7: creates Starter with correct NewAccess",
          "NewAccess(CATCmdStarter, pFirstCmdStr, FirstCmdStr);" in content_rb2, content_rb2)
    check("RB7: binds HeaderID via SetAccessCommand",
          'SetAccessCommand(pFirstCmdStr, "FirstCmdHdr");' in content_rb2, content_rb2)

    # ── RB8: 非空 Toolbar 挂载 (SetAccessNext) ──
    r_rb8 = attach_command_to_toolbar(ctx, "SampleWorkbench", "SecondCmdHdr")
    check("RB8: appending to non-empty toolbar succeeds", r_rb8.get("status") in ("success", "pending"), str(r_rb8))
    cs_rb8 = r_rb8.get("changeset", {})
    ChangeSet.from_dict(cs_rb8).apply(workspace_root=rb_ws)

    content_rb8 = addin_cpp.read_text(encoding="utf-8")
    check("RB8: non-empty toolbar uses SetAccessNext linking to predecessor",
          "SetAccessNext(pFirstCmdStr, pSecondCmdStr);" in content_rb8, content_rb8)
    check("RB8: original SetAccessChild is preserved intact",
          "SetAccessChild(pSingleTlb, pFirstCmdStr);" in content_rb8, content_rb8)

    # ── RB3: 1 Toolbar 显式选择 ──
    r_rb3 = attach_command_to_toolbar(ctx, "SampleWorkbench", "ThirdCmdHdr", toolbar_id="SingleTlb")
    check("RB3: explicit toolbar_id matching the 1 toolbar succeeds",
          r_rb3.get("status") in ("success", "pending"), str(r_rb3))
    cs_rb3 = r_rb3.get("changeset", {})
    ChangeSet.from_dict(cs_rb3).apply(workspace_root=rb_ws)

    content_rb3 = addin_cpp.read_text(encoding="utf-8")
    check("RB3: third command linked via SetAccessNext",
          "SetAccessNext(pSecondCmdStr, pThirdCmdStr);" in content_rb3, content_rb3)

    # ── RB6: 无效 toolbar_id ──
    r_rb6 = attach_command_to_toolbar(ctx, "SampleWorkbench", "InvalidTlbCmdHdr", toolbar_id="NonExistentTlb")
    check("RB6: returns error when toolbar_id does not exist", r_rb6.get("status") == "error", str(r_rb6))
    check("RB6: error message indicates missing toolbar and lists available",
          "NonExistentTlb" in r_rb6.get("message", "") and "SingleTlb" in r_rb6.get("message", ""),
          r_rb6.get("message", ""))
    check("RB6: changeset is None on invalid toolbar_id", r_rb6.get("changeset") is None, str(r_rb6))

    # ── RB10: MountKey 幂等零变更 ──
    r_rb10 = attach_command_to_toolbar(ctx, "SampleWorkbench", "SecondCmdHdr", toolbar_id="SingleTlb")
    check("RB10: already mounted command returns pending", r_rb10.get("status") in ("success", "pending"), str(r_rb10))
    cs_rb10 = r_rb10.get("changeset", {})
    check("RB10: created dict is empty on idempotent mount", cs_rb10.get("created") == {}, str(cs_rb10))
    check("RB10: modified dict is empty on idempotent mount", cs_rb10.get("modified") == {}, str(cs_rb10))
    check("RB10: metadata flags is_idempotent=True",
          cs_rb10.get("metadata", {}).get("is_idempotent") is True, str(cs_rb10))

    # ── RB4 & RB5: 多 Toolbar 场景 (无 ID 拒绝猜测 & 显式选择) ──
    addin_multi = (
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb1, FirstTlb);\n'
        '    AddToolbarView(pTlb1, 1, Right);\n'
        '    NewAccess(CATCmdStarter, pS1, S1);\n'
        '    SetAccessCommand(pS1, "Cmd1Hdr");\n'
        '    SetAccessChild(pTlb1, pS1);\n\n'
        '    NewAccess(CATCmdContainer, pTlb2, SecondTlb);\n'
        '    AddToolbarView(pTlb2, 1, Bottom);\n'
        '    NewAccess(CATCmdStarter, pS2, S2);\n'
        '    SetAccessCommand(pS2, "OtherCmdHdr");\n'
        '    SetAccessChild(pTlb2, pS2);\n\n'
        '    return pTlb1;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_multi, encoding="utf-8")

    r_rb4 = attach_command_to_toolbar(ctx, "SampleWorkbench", "MultiTestCmdHdr")
    check("RB4: >1 toolbar without toolbar_id returns error", r_rb4.get("status") == "error", str(r_rb4))
    check("RB4: error message lists both available toolbars",
          "FirstTlb" in r_rb4.get("message", "") and "SecondTlb" in r_rb4.get("message", ""),
          r_rb4.get("message", ""))
    check("RB4: changeset is None on ambiguity error", r_rb4.get("changeset") is None, str(r_rb4))

    r_rb5 = attach_command_to_toolbar(ctx, "SampleWorkbench", "MultiTestCmdHdr", toolbar_id="SecondTlb")
    check("RB5: explicit selection among multiple toolbars succeeds",
          r_rb5.get("status") in ("success", "pending"), str(r_rb5))
    cs_rb5 = r_rb5.get("changeset", {})
    ChangeSet.from_dict(cs_rb5).apply(workspace_root=rb_ws)

    content_rb5 = addin_cpp.read_text(encoding="utf-8")
    check("RB5: attaches to specified SecondTlb",
          "SetAccessNext(pS2, pMultiTestCmdStr);" in content_rb5, content_rb5)

    # ── RB9: 多 Toolbar 链表隔离性 ──
    check("RB9: FirstTlb starter pS1 has no SetAccessNext",
          "SetAccessNext(pS1," not in content_rb5, content_rb5)
    check("RB9: FirstTlb remains isolated and unchanged",
          "SetAccessChild(pTlb1, pS1);" in content_rb5, content_rb5)

    # ── RB11: 跨 Toolbar 复用同一 Header (在不同 Toolbar 独立挂载) ──
    # Cmd1Hdr is in FirstTlb; attach it now to SecondTlb
    r_rb11 = attach_command_to_toolbar(ctx, "SampleWorkbench", "Cmd1Hdr", toolbar_id="SecondTlb")
    check("RB11: mounting same HeaderID to different toolbar succeeds",
          r_rb11.get("status") in ("success", "pending"), str(r_rb11))
    cs_rb11 = r_rb11.get("changeset", {})
    check("RB11: not idempotent across different toolbars (produces mutation)",
          cs_rb11.get("modified") != {}, str(cs_rb11))
    ChangeSet.from_dict(cs_rb11).apply(workspace_root=rb_ws)

    content_rb11 = addin_cpp.read_text(encoding="utf-8")
    check("RB11: SecondTlb now links Cmd1 starter at the end of its chain",
          'SetAccessCommand(pCmd1Str, "Cmd1Hdr");' in content_rb11 and
          "SetAccessNext(pMultiTestCmdStr, pCmd1Str);" in content_rb11,
          content_rb11)
    check("RB11: FirstTlb original mount of Cmd1Hdr untouched",
          'SetAccessCommand(pS1, "Cmd1Hdr");' in content_rb11 and
          "SetAccessChild(pTlb1, pS1);" in content_rb11,
          content_rb11)

    # ── RB12: Starter 变量名冲突去重 ──
    # pS1 is already in the file. S1Hdr sanitizes to token S1, base_var pS1Str.
    # But let's check with an existing token: add NewAccess(CATCmdStarter, pDedupStr, ...)
    addin_dedup = (
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb1, FirstTlb);\n'
        '    AddToolbarView(pTlb1, 1, Right);\n'
        '    NewAccess(CATCmdStarter, pDedupStr, DedupStr);\n'
        '    SetAccessCommand(pDedupStr, "OldHdr");\n'
        '    SetAccessChild(pTlb1, pDedupStr);\n'
        '    return pTlb1;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_dedup, encoding="utf-8")
    r_rb12 = attach_command_to_toolbar(ctx, "SampleWorkbench", "DedupHdr", toolbar_id="FirstTlb")
    check("RB12: mounting header with colliding var name succeeds",
          r_rb12.get("status") in ("success", "pending"), str(r_rb12))
    cs_rb12 = r_rb12.get("changeset", {})
    mod_rb12 = cs_rb12.get("modified", {})
    content_rb12 = list(mod_rb12.values())[0]
    check("RB12: colliding starter var renamed with suffix _2",
          "pDedupStr_2" in content_rb12 and "DedupStr_2" in content_rb12,
          content_rb12)
    check("RB12: renamed starter linked via SetAccessNext",
          "SetAccessNext(pDedupStr, pDedupStr_2);" in content_rb12,
          content_rb12)

    # ── RB14: 事务门禁零变更 (Pre-validation Gate) ──
    caller_cs = ChangeSet(action="caller_test", description="caller owned CS")
    r_rb14 = attach_command_to_toolbar(ctx, "SampleWorkbench", "GateCmdHdr", toolbar_id="BadTlb", cs=caller_cs)
    check("RB14: gate failure returns error", r_rb14.get("status") == "error", str(r_rb14))
    check("RB14: changeset is None in result", r_rb14.get("changeset") is None, str(r_rb14))
    check("RB14: caller ChangeSet created is completely empty", caller_cs.created == {}, str(caller_cs.created))
    check("RB14: caller ChangeSet modified is completely empty", caller_cs.modified == {}, str(caller_cs.modified))

    # ── RB15: 异常链表拓扑拦截 (Fork, Cycle, Multiple SetAccessChild) ──
    # 15a: Multiple SetAccessChild
    addin_cpp.write_text(
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb, BadTlb);\n'
        '    AddToolbarView(pTlb, 1, Right);\n'
        '    NewAccess(CATCmdStarter, pS1, S1);\n'
        '    NewAccess(CATCmdStarter, pS2, S2);\n'
        '    SetAccessChild(pTlb, pS1);\n'
        '    SetAccessChild(pTlb, pS2);\n'
        '    return pTlb;\n'
        '}\n',
        encoding="utf-8",
    )
    r_rb15a = attach_command_to_toolbar(ctx, "SampleWorkbench", "CmdHdr")
    check("RB15a: multiple SetAccessChild rejected as error", r_rb15a.get("status") == "error", str(r_rb15a))
    check("RB15a: error reports multiple SetAccessChild", "multiple setaccesschild" in r_rb15a.get("message", "").lower(), r_rb15a.get("message", ""))
    check("RB15a: changeset is None", r_rb15a.get("changeset") is None, str(r_rb15a))

    # 15b: Fork/branching in chain
    addin_cpp.write_text(
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb, BadTlb);\n'
        '    AddToolbarView(pTlb, 1, Right);\n'
        '    NewAccess(CATCmdStarter, pS1, S1);\n'
        '    NewAccess(CATCmdStarter, pS2, S2);\n'
        '    NewAccess(CATCmdStarter, pS3, S3);\n'
        '    SetAccessChild(pTlb, pS1);\n'
        '    SetAccessNext(pS1, pS2);\n'
        '    SetAccessNext(pS1, pS3);\n'
        '    return pTlb;\n'
        '}\n',
        encoding="utf-8",
    )
    r_rb15b = attach_command_to_toolbar(ctx, "SampleWorkbench", "CmdHdr")
    check("RB15b: forking/branching chain rejected as error", r_rb15b.get("status") == "error", str(r_rb15b))
    check("RB15b: error reports branching/fork", "fork" in r_rb15b.get("message", "").lower() or "branching" in r_rb15b.get("message", "").lower(), r_rb15b.get("message", ""))
    check("RB15b: changeset is None", r_rb15b.get("changeset") is None, str(r_rb15b))

    # 15c: Cycle in chain
    addin_cpp.write_text(
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb, BadTlb);\n'
        '    AddToolbarView(pTlb, 1, Right);\n'
        '    NewAccess(CATCmdStarter, pS1, S1);\n'
        '    NewAccess(CATCmdStarter, pS2, S2);\n'
        '    SetAccessChild(pTlb, pS1);\n'
        '    SetAccessNext(pS1, pS2);\n'
        '    SetAccessNext(pS2, pS1);\n'
        '    return pTlb;\n'
        '}\n',
        encoding="utf-8",
    )
    r_rb15c = attach_command_to_toolbar(ctx, "SampleWorkbench", "CmdHdr")
    check("RB15c: cycle in chain rejected as error", r_rb15c.get("status") == "error", str(r_rb15c))
    check("RB15c: error reports cycle", "cycle" in r_rb15c.get("message", "").lower(), r_rb15c.get("message", ""))
    check("RB15c: changeset is None", r_rb15c.get("changeset") is None, str(r_rb15c))

    # ── RB16: 语句残缺 / 缺失 CreateToolbars() ──
    # 16a: Incomplete statement
    addin_cpp.write_text(
        addin_header +
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb, BadTlb);\n'
        '    AddToolbarView(pTlb, 1, Right);\n'
        '    NewAccess(CATCmdStarter, pS1, S1);\n'
        '    SetAccessChild(pTlb, pS1);\n'
        '    SetAccessNext(pS1);\n'
        '    return pTlb;\n'
        '}\n',
        encoding="utf-8",
    )
    r_rb16a = attach_command_to_toolbar(ctx, "SampleWorkbench", "CmdHdr")
    check("RB16a: incomplete statement rejected as error", r_rb16a.get("status") == "error", str(r_rb16a))
    check("RB16a: error reports incomplete statement", "incomplete" in r_rb16a.get("message", "").lower(), r_rb16a.get("message", ""))
    check("RB16a: changeset is None", r_rb16a.get("changeset") is None, str(r_rb16a))

    # 16b: Missing CreateToolbars()
    addin_cpp.write_text(
        addin_header +
        '// CreateToolbars() omitted\n',
        encoding="utf-8",
    )
    r_rb16b = attach_command_to_toolbar(ctx, "SampleWorkbench", "CmdHdr")
    check("RB16b: missing CreateToolbars rejected as error", r_rb16b.get("status") == "error", str(r_rb16b))
    check("RB16b: error indicates CreateToolbars not located", "createtoolbars" in r_rb16b.get("message", "").lower(), r_rb16b.get("message", ""))
    check("RB16b: changeset is None", r_rb16b.get("changeset") is None, str(r_rb16b))

finally:
    shutil.rmtree(rb_ws, ignore_errors=True)

# ── R-4-A: Command Cascade Delete & Toolbar Chain Splicing (inspect_delete_command) ──
# DA1  (Command 唯一身份识别与无挂载检测): Resolves 4-param header registration; 0 toolbar splices
# DA2  (单 Toolbar 单 Starter): splice_mode == "remove_only_child"
# DA3  (首节点拆除拓扑缝合): splice_mode == "new_child", SetAccessChild re-targeted to successor
# DA4  (中间节点拆除拓扑缝合): splice_mode == "relink_next", predecessor SetAccessNext linked to successor
# DA5  (尾节点拆除拓扑缝合): splice_mode == "remove_tail", predecessor SetAccessNext removed
# DA6  (空 Toolbar 容器与视图保留): Container NewAccess and AddToolbarView preserved in plan
# DA7  (跨 Toolbar 多重挂载独立缝合): Same HeaderID mounted in two toolbars yields two independent splices
# DA8  (Header 注册缺失硬拦截): Missing header registration returns error, plan is None
# DA9  (Header 重复注册冲突拦截): Duplicate header registration returns error, plan is None
# DA10 (目标 Toolbar 异常链拦截与非目标隔离): Malformed non-target toolbar ignored; malformed target toolbar rejected
# DA11 (事务门禁零变更): inspect_delete_command leaves caller ChangeSet untouched under error
# DA12 (非目标指令与资源隔离): Header and starter of unrelated commands untouched in plan
# DA13 (同一 Toolbar 重复 MountKey 拦截): Duplicate mount of same Header in same toolbar rejected as error
da_ws = Path(tempfile.mkdtemp(prefix="cade_da_test_"))
try:
    from actions import inspect_delete_command, delete_command, inspect_rename_command, rename_command

    fw_dir = da_ws / "TestFW.edu"
    (fw_dir / "IdentityCard").mkdir(parents=True)
    (fw_dir / "IdentityCard" / "IdentityCard.h").write_text("// ic", encoding="utf-8")
    (fw_dir / "Imakefile.mk").write_text("", encoding="utf-8")

    mod_dir = fw_dir / "TestMod.m"
    src_dir = mod_dir / "src"
    src_dir.mkdir(parents=True)
    (mod_dir / "LocalInterfaces").mkdir(parents=True)
    (mod_dir / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY\nLINK_WITH=TestMod", encoding="utf-8")

    # Command implementation files
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    (src_dir / "OtherCmd.cpp").write_text("CATStateCommand BuildGraph OtherCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "OtherCmd.h").write_text("// OtherCmd header\n", encoding="utf-8")

    addin_cpp = src_dir / "SampleWorkbenchAddin.cpp"
    ctx = ActionContext(da_ws)
    ctx.refresh(force=True)

    addin_base_header = (
        '#include "SampleWorkbenchAddin.h"\n'
        '#include <iostream>\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(SampleWorkbenchAddinHeader);\n\n'
    )

    # ── DA1: Command 唯一身份识别与无挂载检测 ──
    addin_da1 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da1, encoding="utf-8")
    r_da1 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA1: inspection succeeds for single unmounted command", r_da1.get("status") == "ok", str(r_da1))
    p_da1 = r_da1.get("plan", {})
    check("DA1: plan command_name matches", p_da1.get("command_name") == "DiskCmd", str(p_da1))
    check("DA1: plan class_name matches", p_da1.get("class_name") == "DiskCmd", str(p_da1))
    check("DA1: plan header_class matches", p_da1.get("header_class") == "SampleWorkbenchAddinHeader", str(p_da1))
    check("DA1: plan header_id matches", p_da1.get("header_id") == "DiskCmdHdr", str(p_da1))
    check("DA1: plan load_name matches", p_da1.get("load_name") == "TestMod", str(p_da1))
    check("DA1: plan toolbar_splices is empty", p_da1.get("toolbar_splices") == [], str(p_da1))
    check("DA1: plan command_files contains DiskCmd.cpp and DiskCmd.h",
          any("DiskCmd.cpp" in f for f in p_da1.get("command_files", [])) and
          any("DiskCmd.h" in f for f in p_da1.get("command_files", [])),
          str(p_da1.get("command_files")))

    # ── DA2: 单 Toolbar 单 Starter (Mode 1: remove_only_child) ──
    addin_da2 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pSingleTlb, SingleTlb);\n'
        '    AddToolbarView(pSingleTlb, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pDiskCmdStr, DiskCmdStr);\n'
        '    SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");\n'
        '    SetAccessChild(pSingleTlb, pDiskCmdStr);\n'
        '    return pSingleTlb;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da2, encoding="utf-8")
    r_da2 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA2: inspection succeeds for single starter toolbar", r_da2.get("status") == "ok", str(r_da2))
    p_da2 = r_da2.get("plan", {})
    splices_da2 = p_da2.get("toolbar_splices", [])
    check("DA2: exactly one toolbar splice", len(splices_da2) == 1, str(splices_da2))
    s_da2 = splices_da2[0] if splices_da2 else {}
    check("DA2: splice_mode is remove_only_child", s_da2.get("splice_mode") == "remove_only_child", str(s_da2))
    check("DA2: starter_var is pDiskCmdStr", s_da2.get("starter_var") == "pDiskCmdStr", str(s_da2))
    check("DA2: prev_starter_var is None", s_da2.get("prev_starter_var") is None, str(s_da2))
    check("DA2: next_starter_var is None", s_da2.get("next_starter_var") is None, str(s_da2))
    check("DA2: statements_to_add is empty", s_da2.get("statements_to_add") == [], str(s_da2))

    # ── DA6: 空 Toolbar 容器与视图保留 ──
    stmts_rem_da2 = s_da2.get("statements_to_remove", [])
    check("DA6: CATCmdContainer not in statements_to_remove",
          not any("CATCmdContainer" in stmt for stmt in stmts_rem_da2), str(stmts_rem_da2))
    check("DA6: AddToolbarView not in statements_to_remove",
          not any("AddToolbarView" in stmt for stmt in stmts_rem_da2), str(stmts_rem_da2))
    check("DA6: SetAccessChild included in statements_to_remove",
          any("SetAccessChild" in stmt for stmt in stmts_rem_da2), str(stmts_rem_da2))

    # Multi-starter chain fixture: pS1 (DiskCmdHdr) -> pS2 (SecondCmdHdr) -> pS3 (ThirdCmdHdr)
    multi_chain_toolbars = (
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb, MultiTlb);\n'
        '    AddToolbarView(pTlb, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pS1, S1Str);\n'
        '    SetAccessCommand(pS1, "DiskCmdHdr");\n'
        '    NewAccess(CATCmdStarter, pS2, S2Str);\n'
        '    SetAccessCommand(pS2, "SecondCmdHdr");\n'
        '    NewAccess(CATCmdStarter, pS3, S3Str);\n'
        '    SetAccessCommand(pS3, "ThirdCmdHdr");\n'
        '    SetAccessChild(pTlb, pS1);\n'
        '    SetAccessNext(pS1, pS2);\n'
        '    SetAccessNext(pS2, pS3);\n'
        '    return pTlb;\n'
        '}\n'
    )

    # ── DA3: 首节点拆除拓扑缝合 (Mode 2: new_child) ──
    addin_da3 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '    new SampleWorkbenchAddinHeader("SecondCmdHdr", "TestMod", "OtherCmd", (void *)NULL);\n'
        '}\n\n' +
        multi_chain_toolbars
    )
    addin_cpp.write_text(addin_da3, encoding="utf-8")
    r_da3 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA3: inspection succeeds for head starter", r_da3.get("status") == "ok", str(r_da3))
    s_da3 = r_da3.get("plan", {}).get("toolbar_splices", [{}])[0]
    check("DA3: splice_mode is new_child", s_da3.get("splice_mode") == "new_child", str(s_da3))
    check("DA3: starter_var is pS1", s_da3.get("starter_var") == "pS1", str(s_da3))
    check("DA3: prev_starter_var is None", s_da3.get("prev_starter_var") is None, str(s_da3))
    check("DA3: next_starter_var is pS2", s_da3.get("next_starter_var") == "pS2", str(s_da3))
    check("DA3: statements_to_add links pS2 as new child",
          "SetAccessChild(pTlb, pS2);" in s_da3.get("statements_to_add", []), str(s_da3))

    # ── DA4: 中间节点拆除拓扑缝合 (Mode 3: relink_next) ──
    multi_chain_middle = multi_chain_toolbars.replace(
        'SetAccessCommand(pS1, "DiskCmdHdr");\n    NewAccess(CATCmdStarter, pS2, S2Str);\n    SetAccessCommand(pS2, "SecondCmdHdr");',
        'SetAccessCommand(pS1, "FirstCmdHdr");\n    NewAccess(CATCmdStarter, pS2, S2Str);\n    SetAccessCommand(pS2, "DiskCmdHdr");'
    )
    addin_da4 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("FirstCmdHdr", "TestMod", "OtherCmd", (void *)NULL);\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n' +
        multi_chain_middle
    )
    addin_cpp.write_text(addin_da4, encoding="utf-8")
    r_da4 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA4: inspection succeeds for middle starter", r_da4.get("status") == "ok", str(r_da4))
    s_da4 = r_da4.get("plan", {}).get("toolbar_splices", [{}])[0]
    check("DA4: splice_mode is relink_next", s_da4.get("splice_mode") == "relink_next", str(s_da4))
    check("DA4: starter_var is pS2", s_da4.get("starter_var") == "pS2", str(s_da4))
    check("DA4: prev_starter_var is pS1", s_da4.get("prev_starter_var") == "pS1", str(s_da4))
    check("DA4: next_starter_var is pS3", s_da4.get("next_starter_var") == "pS3", str(s_da4))
    check("DA4: statements_to_add links pS1 directly to pS3",
          "SetAccessNext(pS1, pS3);" in s_da4.get("statements_to_add", []), str(s_da4))

    # ── DA5: 尾节点拆除拓扑缝合 (Mode 4: remove_tail) ──
    multi_chain_tail = multi_chain_toolbars.replace(
        'SetAccessCommand(pS3, "ThirdCmdHdr");',
        'SetAccessCommand(pS3, "DiskCmdHdr");'
    ).replace(
        'SetAccessCommand(pS1, "DiskCmdHdr");',
        'SetAccessCommand(pS1, "FirstCmdHdr");'
    )
    addin_da5 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("FirstCmdHdr", "TestMod", "OtherCmd", (void *)NULL);\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n' +
        multi_chain_tail
    )
    addin_cpp.write_text(addin_da5, encoding="utf-8")
    r_da5 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA5: inspection succeeds for tail starter", r_da5.get("status") == "ok", str(r_da5))
    s_da5 = r_da5.get("plan", {}).get("toolbar_splices", [{}])[0]
    check("DA5: splice_mode is remove_tail", s_da5.get("splice_mode") == "remove_tail", str(s_da5))
    check("DA5: starter_var is pS3", s_da5.get("starter_var") == "pS3", str(s_da5))
    check("DA5: prev_starter_var is pS2", s_da5.get("prev_starter_var") == "pS2", str(s_da5))
    check("DA5: next_starter_var is None", s_da5.get("next_starter_var") is None, str(s_da5))
    check("DA5: statements_to_add is empty", s_da5.get("statements_to_add") == [], str(s_da5))

    # ── DA7: 跨 Toolbar 多重挂载独立缝合 ──
    two_toolbars_content = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlbA, ToolbarA);\n'
        '    AddToolbarView(pTlbA, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pA1, A1Str);\n'
        '    SetAccessCommand(pA1, "OtherHdrA");\n'
        '    NewAccess(CATCmdStarter, pA2, A2Str);\n'
        '    SetAccessCommand(pA2, "DiskCmdHdr");\n'
        '    SetAccessChild(pTlbA, pA1);\n'
        '    SetAccessNext(pA1, pA2);\n\n'
        '    NewAccess(CATCmdContainer, pTlbB, ToolbarB);\n'
        '    AddToolbarView(pTlbB, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pB1, B1Str);\n'
        '    SetAccessCommand(pB1, "DiskCmdHdr");\n'
        '    NewAccess(CATCmdStarter, pB2, B2Str);\n'
        '    SetAccessCommand(pB2, "OtherHdrB");\n'
        '    SetAccessChild(pTlbB, pB1);\n'
        '    SetAccessNext(pB1, pB2);\n'
        '    return pTlbA;\n'
        '}\n'
    )
    addin_cpp.write_text(two_toolbars_content, encoding="utf-8")
    r_da7 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA7: inspection succeeds for multi-toolbar mounts", r_da7.get("status") == "ok", str(r_da7))
    splices_da7 = r_da7.get("plan", {}).get("toolbar_splices", [])
    check("DA7: exactly 2 splices generated", len(splices_da7) == 2, str(splices_da7))
    s_a = next((s for s in splices_da7 if s.get("toolbar_id") == "ToolbarA"), {})
    s_b = next((s for s in splices_da7 if s.get("toolbar_id") == "ToolbarB"), {})
    check("DA7: ToolbarA splice is remove_tail", s_a.get("splice_mode") == "remove_tail" and s_a.get("starter_var") == "pA2", str(s_a))
    check("DA7: ToolbarB splice is new_child", s_b.get("splice_mode") == "new_child" and s_b.get("starter_var") == "pB1", str(s_b))

    # ── DA8: Header 注册缺失硬拦截 ──
    addin_da8 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    // DiskCmd registration missing entirely\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da8, encoding="utf-8")
    r_da8 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA8: missing header registration rejected as error", r_da8.get("status") == "error", str(r_da8))
    check("DA8: error indicates not found", "not found" in r_da8.get("error", "").lower(), r_da8.get("error", ""))
    check("DA8: plan is None", r_da8.get("plan") is None, str(r_da8))

    # ── DA9: Header 重复注册冲突拦截 ──
    addin_da9 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr2", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da9, encoding="utf-8")
    r_da9 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA9: duplicate header registration rejected as error", r_da9.get("status") == "error", str(r_da9))
    check("DA9: error indicates duplicate", "duplicate" in r_da9.get("error", "").lower(), r_da9.get("error", ""))
    check("DA9: plan is None", r_da9.get("plan") is None, str(r_da9))

    # ── DA10: 目标 Toolbar 异常链拦截与非目标隔离 ──
    addin_da10_isolated = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlbA, ToolbarA);\n'
        '    AddToolbarView(pTlbA, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pA1, A1Str);\n'
        '    SetAccessCommand(pA1, "DiskCmdHdr");\n'
        '    SetAccessChild(pTlbA, pA1);\n\n'
        '    NewAccess(CATCmdContainer, pTlbC, ToolbarC);\n'
        '    AddToolbarView(pTlbC, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pC1, C1Str);\n'
        '    NewAccess(CATCmdStarter, pC2, C2Str);\n'
        '    NewAccess(CATCmdStarter, pC3, C3Str);\n'
        '    SetAccessChild(pTlbC, pC1);\n'
        '    SetAccessNext(pC1, pC2);\n'
        '    SetAccessNext(pC1, pC3);\n'
        '    return pTlbA;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da10_isolated, encoding="utf-8")
    r_da10_iso = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA10: non-target toolbar with malformed fork is ignored (inspection succeeds)",
          r_da10_iso.get("status") == "ok", str(r_da10_iso))
    check("DA10: plan contains only ToolbarA splice",
          len(r_da10_iso.get("plan", {}).get("toolbar_splices", [])) == 1, str(r_da10_iso))

    addin_da10_target_fail = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlbA, ToolbarA);\n'
        '    AddToolbarView(pTlbA, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pA1, A1Str);\n'
        '    NewAccess(CATCmdStarter, pA2, A2Str);\n'
        '    NewAccess(CATCmdStarter, pA3, A3Str);\n'
        '    SetAccessCommand(pA1, "DiskCmdHdr");\n'
        '    SetAccessChild(pTlbA, pA1);\n'
        '    SetAccessNext(pA1, pA2);\n'
        '    SetAccessNext(pA1, pA3);\n'
        '    return pTlbA;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da10_target_fail, encoding="utf-8")
    r_da10_fail = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA10: malformed chain on target toolbar rejected as error",
          r_da10_fail.get("status") == "error", str(r_da10_fail))
    check("DA10: error message identifies fork/branching",
          "fork" in r_da10_fail.get("error", "").lower() or "branching" in r_da10_fail.get("error", "").lower(),
          r_da10_fail.get("error", ""))

    # 10b: 非目标 Toolbar 包含残缺语法语句不污染目标 Toolbar
    addin_da10b_syntax_iso = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlbA, ToolbarA);\n'
        '    AddToolbarView(pTlbA, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pA1, A1Str);\n'
        '    SetAccessCommand(pA1, "DiskCmdHdr");\n'
        '    SetAccessChild(pTlbA, pA1);\n\n'
        '    NewAccess(CATCmdContainer, pTlbC, ToolbarC);\n'
        '    AddToolbarView(pTlbC, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pC1, C1Str);\n'
        '    SetAccessChild(pTlbC, pC1);\n'
        '    SetAccessNext(pC1);\n'  # Incomplete statement in non-target ToolbarC
        '    return pTlbA;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da10b_syntax_iso, encoding="utf-8")
    r_da10b = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA10b: non-target toolbar incomplete syntax does not pollute target toolbar",
          r_da10b.get("status") == "ok", str(r_da10b))

    # 10c: 目标 Toolbar 的 first_starter 存在多前驱汇聚必须被拦截
    addin_da10c_first_starter_pred = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlbA, ToolbarA);\n'
        '    AddToolbarView(pTlbA, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pA1, A1Str);\n'
        '    NewAccess(CATCmdStarter, pX, XStr);\n'
        '    NewAccess(CATCmdStarter, pY, YStr);\n'
        '    SetAccessCommand(pA1, "DiskCmdHdr");\n'
        '    SetAccessChild(pTlbA, pA1);\n'
        '    SetAccessNext(pX, pA1);\n'
        '    SetAccessNext(pY, pA1);\n'
        '    return pTlbA;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da10c_first_starter_pred, encoding="utf-8")
    r_da10c = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA10c: multiple predecessors to first_starter rejected as error",
          r_da10c.get("status") == "error", str(r_da10c))
    check("DA10c: error message identifies multiple predecessors to first_starter",
          "multiple predecessors" in r_da10c.get("error", "").lower() and "pa1" in r_da10c.get("error", "").lower(),
          r_da10c.get("error", ""))

    # ── DA11: 事务门禁零变更 ──
    caller_cs = ChangeSet(action="caller_audit", description="caller audit CS")
    r_da11 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench", cs=caller_cs)
    check("DA11: inspect returns error on malformed target", r_da11.get("status") == "error", str(r_da11))
    check("DA11: caller CS created is empty", caller_cs.created == {}, str(caller_cs.created))
    check("DA11: caller CS modified is empty", caller_cs.modified == {}, str(caller_cs.modified))
    check("DA11: caller CS deleted is empty", caller_cs.deleted == [], str(caller_cs.deleted))
    check("DA11: caller CS warnings is empty", caller_cs.warnings == [], str(caller_cs.warnings))

    # ── DA12: 非目标指令与资源隔离 ──
    addin_da12 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("OtherCmdHdr", "TestMod", "OtherCmd", (void *)NULL);\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb, SingleTlb);\n'
        '    AddToolbarView(pTlb, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pOtherStr, OtherStr);\n'
        '    SetAccessCommand(pOtherStr, "OtherCmdHdr");\n'
        '    NewAccess(CATCmdStarter, pDiskCmdStr, DiskCmdStr);\n'
        '    SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");\n'
        '    SetAccessChild(pTlb, pOtherStr);\n'
        '    SetAccessNext(pOtherStr, pDiskCmdStr);\n'
        '    return pTlb;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da12, encoding="utf-8")
    r_da12 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA12: inspection succeeds alongside other commands", r_da12.get("status") == "ok", str(r_da12))
    p_da12 = r_da12.get("plan", {})
    check("DA12: plan header_statement contains DiskCmdHdr only",
          "DiskCmdHdr" in p_da12.get("header_statement", "") and "OtherCmdHdr" not in p_da12.get("header_statement", ""),
          p_da12.get("header_statement", ""))
    s_da12 = p_da12.get("toolbar_splices", [{}])[0]
    check("DA12: toolbar splice affects pDiskCmdStr only",
          s_da12.get("starter_var") == "pDiskCmdStr" and s_da12.get("splice_mode") == "remove_tail",
          str(s_da12))
    check("DA12: statements_to_remove does not remove declaration or command of OtherCmd",
          not any("NewAccess(CATCmdStarter, pOtherStr" in stmt or "OtherCmdHdr" in stmt for stmt in s_da12.get("statements_to_remove", [])),
          str(s_da12.get("statements_to_remove")))

    # ── DA13: 同一 Toolbar 重复 MountKey 拦截 ──
    addin_da13 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pTlb, SingleTlb);\n'
        '    AddToolbarView(pTlb, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pS1, S1Str);\n'
        '    SetAccessCommand(pS1, "DiskCmdHdr");\n'
        '    NewAccess(CATCmdStarter, pS2, S2Str);\n'
        '    SetAccessCommand(pS2, "DiskCmdHdr");\n'
        '    SetAccessChild(pTlb, pS1);\n'
        '    SetAccessNext(pS1, pS2);\n'
        '    return pTlb;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da13, encoding="utf-8")
    r_da13 = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA13: duplicate MountKey in same toolbar rejected as error", r_da13.get("status") == "error", str(r_da13))
    check("DA13: error identifies duplicate mount", "duplicate mount" in r_da13.get("error", "").lower(), r_da13.get("error", ""))
    check("DA13: plan is None", r_da13.get("plan") is None, str(r_da13))

    # ══════════════════════════════════════════════════════════════════
    # R-4-A Phase 2: Command Cascade Delete Execution Tests (DA14~DA20)
    # ══════════════════════════════════════════════════════════════════

    res_dir = fw_dir / "CNext" / "resources" / "msgcatalog"
    res_dir.mkdir(parents=True, exist_ok=True)
    nls_file = res_dir / "SampleWorkbenchAddinHeader.CATNls"
    nls_file.write_text('SampleWorkbenchAddinHeader.DiskCmdHdr.Title = "Disk Command";\n', encoding="utf-8")
    rsc_file = res_dir / "SampleWorkbenchAddinHeader.CATRsc"
    rsc_file.write_text('SampleWorkbenchAddinHeader.DiskCmdHdr.Icon.Normal = "I_DiskCmd";\n', encoding="utf-8")
    icon_dir = fw_dir / "CNext" / "resources" / "graphic" / "icons" / "normal"
    icon_dir.mkdir(parents=True, exist_ok=True)
    icon_file = icon_dir / "I_DiskCmd.bmp"
    icon_file.write_bytes(b"BMfakebmpheader")

    # ── DA14: 真实级联删除执行 (Mode 1: remove_only_child) ──
    addin_cpp.write_text(addin_da2, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da14 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA14: delete_command returns pending status", r_da14.get("status") == "pending", str(r_da14))
    cs_dict_da14 = r_da14.get("changeset", {})
    check("DA14: changeset dict contains deleted files", len(cs_dict_da14.get("deleted", [])) >= 2, str(cs_dict_da14.get("deleted")))
    cs_da14 = ChangeSet.from_dict(cs_dict_da14)
    apply_da14 = cs_da14.apply(workspace_root=da_ws)
    check("DA14: changeset apply succeeds", apply_da14.get("status") == "applied", str(apply_da14))
    check("DA14: DiskCmd.cpp physically deleted", not (src_dir / "DiskCmd.cpp").exists())
    check("DA14: DiskCmd.h physically deleted", not (mod_dir / "LocalInterfaces" / "DiskCmd.h").exists())
    addin_post_da14 = addin_cpp.read_text(encoding="utf-8")
    check("DA14: DiskCmd registration removed from CreateCommands", "DiskCmd" not in addin_post_da14, addin_post_da14)
    check("DA14: Toolbar container preserved in CreateToolbars", "NewAccess(CATCmdContainer, pSingleTlb, SingleTlb);" in addin_post_da14)
    check("DA14: AddToolbarView preserved", "AddToolbarView(pSingleTlb, 1, Top);" in addin_post_da14)
    check("DA14: Starter pDiskCmdStr removed from CreateToolbars", "pDiskCmdStr" not in addin_post_da14)
    check("DA14: CATNls file preserved on disk", nls_file.exists())
    check("DA14: CATRsc file preserved on disk", rsc_file.exists())
    check("DA14: icon file preserved on disk", icon_file.exists())
    check("DA14: orphan resources reported in metadata", len(cs_da14.metadata.get("orphan_resources", [])) >= 2, str(cs_da14.metadata))

    # ── DA15: 首节点物理删除与拓扑缝合 (Mode 2: new_child) ──
    addin_cpp.write_text(addin_da3, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da15 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA15: delete_command returns pending status", r_da15.get("status") == "pending", str(r_da15))
    cs_da15 = ChangeSet.from_dict(r_da15.get("changeset", {}))
    apply_da15 = cs_da15.apply(workspace_root=da_ws)
    check("DA15: changeset apply succeeds", apply_da15.get("status") == "applied", str(apply_da15))
    addin_post_da15 = addin_cpp.read_text(encoding="utf-8")
    check("DA15: SetAccessChild now points to pS2", "SetAccessChild(pTlb, pS2);" in addin_post_da15, addin_post_da15)
    check("DA15: pS1 starter removed", "pS1" not in addin_post_da15, addin_post_da15)
    check("DA15: pS2 and pS3 remain intact", "pS2" in addin_post_da15 and "pS3" in addin_post_da15, addin_post_da15)
    check("DA15: SetAccessNext(pS2, pS3) remains intact", "SetAccessNext(pS2, pS3);" in addin_post_da15, addin_post_da15)
    check("DA15: SecondCmdHdr remains in CreateCommands", "SecondCmdHdr" in addin_post_da15, addin_post_da15)

    # ── DA16: 中间节点物理删除与拓扑缝合 (Mode 3: relink_next) ──
    addin_cpp.write_text(addin_da4, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da16 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA16: delete_command returns pending status", r_da16.get("status") == "pending", str(r_da16))
    cs_da16 = ChangeSet.from_dict(r_da16.get("changeset", {}))
    apply_da16 = cs_da16.apply(workspace_root=da_ws)
    check("DA16: changeset apply succeeds", apply_da16.get("status") == "applied", str(apply_da16))
    addin_post_da16 = addin_cpp.read_text(encoding="utf-8")
    check("DA16: SetAccessNext seamlessly bridges pS1 to pS3", "SetAccessNext(pS1, pS3);" in addin_post_da16, addin_post_da16)
    check("DA16: pS2 starter removed", "pS2" not in addin_post_da16, addin_post_da16)
    check("DA16: SetAccessChild(pTlb, pS1) remains intact", "SetAccessChild(pTlb, pS1);" in addin_post_da16, addin_post_da16)
    check("DA16: FirstCmdHdr remains in CreateCommands", "FirstCmdHdr" in addin_post_da16, addin_post_da16)

    # ── DA17: 尾节点物理删除与拓扑截断 (Mode 4: remove_tail) ──
    addin_cpp.write_text(addin_da5, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da17 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA17: delete_command returns pending status", r_da17.get("status") == "pending", str(r_da17))
    cs_da17 = ChangeSet.from_dict(r_da17.get("changeset", {}))
    apply_da17 = cs_da17.apply(workspace_root=da_ws)
    check("DA17: changeset apply succeeds", apply_da17.get("status") == "applied", str(apply_da17))
    addin_post_da17 = addin_cpp.read_text(encoding="utf-8")
    check("DA17: pS3 removed from CreateToolbars", "pS3" not in addin_post_da17, addin_post_da17)
    check("DA17: SetAccessChild(pTlb, pS1) remains", "SetAccessChild(pTlb, pS1);" in addin_post_da17, addin_post_da17)
    check("DA17: SetAccessNext(pS1, pS2) remains", "SetAccessNext(pS1, pS2);" in addin_post_da17, addin_post_da17)

    # ── DA18: 多工具栏物理删除原子缝合 ──
    addin_cpp.write_text(two_toolbars_content, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da18 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA18: delete_command returns pending status", r_da18.get("status") == "pending", str(r_da18))
    cs_da18 = ChangeSet.from_dict(r_da18.get("changeset", {}))
    apply_da18 = cs_da18.apply(workspace_root=da_ws)
    check("DA18: changeset apply succeeds", apply_da18.get("status") == "applied", str(apply_da18))
    addin_post_da18 = addin_cpp.read_text(encoding="utf-8")
    check("DA18: pA2 removed from ToolbarA", "pA2" not in addin_post_da18, addin_post_da18)
    check("DA18: pA1 remains in ToolbarA", "pA1" in addin_post_da18, addin_post_da18)
    check("DA18: pB1 removed from ToolbarB", "pB1" not in addin_post_da18, addin_post_da18)
    check("DA18: pB2 remains in ToolbarB", "pB2" in addin_post_da18, addin_post_da18)
    check("DA18: ToolbarB SetAccessChild points to pB2", "SetAccessChild(pTlbB, pB2);" in addin_post_da18, addin_post_da18)
    check("DA18: ToolbarA container intact", "NewAccess(CATCmdContainer, pTlbA, ToolbarA);" in addin_post_da18)
    check("DA18: ToolbarB container intact", "NewAccess(CATCmdContainer, pTlbB, ToolbarB);" in addin_post_da18)

    # ── DA19: 预检失败的事务门禁零变更 ──
    addin_cpp.write_text(addin_da10_target_fail, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    caller_cs_da19 = ChangeSet(action="caller_audit", description="caller audit")
    r_da19 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench", cs=caller_cs_da19)
    check("DA19: delete_command returns error on malformed target", r_da19.get("status") == "error", str(r_da19))
    check("DA19: caller CS created is empty", caller_cs_da19.created == {})
    check("DA19: caller CS modified is empty", caller_cs_da19.modified == {})
    check("DA19: caller CS deleted is empty", caller_cs_da19.deleted == [])
    check("DA19: DiskCmd.cpp still exists on disk", (src_dir / "DiskCmd.cpp").exists())
    check("DA19: DiskCmd.h still exists on disk", (mod_dir / "LocalInterfaces" / "DiskCmd.h").exists())

    # ── DA20: 回滚安全性验证 ──
    addin_cpp.write_text(addin_da2, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    cs_da20 = ChangeSet(action="delete_command", description="delete with rollback test")
    r_da20 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench", cs=cs_da20)
    check("DA20: delete_command returns pending status", r_da20.get("status") == "pending", str(r_da20))
    apply_da20 = cs_da20.apply(workspace_root=da_ws)
    check("DA20: apply succeeds", apply_da20.get("status") == "applied", str(apply_da20))
    check("DA20: files deleted after apply", not (src_dir / "DiskCmd.cpp").exists())
    # Rollback
    rb_res = cs_da20.rollback()
    check("DA20: rollback succeeds", rb_res.get("status") == "rolled_back", str(rb_res))
    check("DA20: DiskCmd.cpp restored after rollback", (src_dir / "DiskCmd.cpp").exists())
    check("DA20: DiskCmd.h restored after rollback", (mod_dir / "LocalInterfaces" / "DiskCmd.h").exists())
    check("DA20: Addin content restored after rollback", "DiskCmdHdr" in addin_cpp.read_text(encoding="utf-8"))

    # ── DA21: 语句移除严格限定在函数作用域内 (P1 Scope Bound) ──
    addin_da21 = (
        addin_base_header +
        'void SampleWorkbenchAddin::HelperBefore() {\n'
        '    // Identical statement appearing before CreateCommands\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pSingleTlb, SingleTlb);\n'
        '    AddToolbarView(pSingleTlb, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pDiskCmdStr, DiskCmdStr);\n'
        '    SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");\n'
        '    SetAccessChild(pSingleTlb, pDiskCmdStr);\n'
        '    return pSingleTlb;\n'
        '}\n\n'
        'void SampleWorkbenchAddin::HelperAfter() {\n'
        '    // Identical statement appearing after CreateToolbars\n'
        '    SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da21, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da21 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    cs_da21 = ChangeSet.from_dict(r_da21.get("changeset", {}))
    apply_da21 = cs_da21.apply(workspace_root=da_ws)
    check("DA21: changeset apply succeeds", apply_da21.get("status") == "applied", str(apply_da21))
    addin_post_da21 = addin_cpp.read_text(encoding="utf-8")
    cc_post_da21 = addin_post_da21.split("CreateCommands()")[1].split("CreateToolbars()")[0]
    check("DA21: CreateCommands scope statement removed", "DiskCmdHdr" not in cc_post_da21, cc_post_da21)
    check("DA21: HelperBefore scope statement intact",
          'HelperBefore() {\n    // Identical statement appearing before CreateCommands\n    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);' in addin_post_da21,
          addin_post_da21)
    check("DA21: HelperAfter scope statement intact",
          'HelperAfter() {\n    // Identical statement appearing after CreateToolbars\n    SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");' in addin_post_da21,
          addin_post_da21)

    # ── DA22: Imakefile 词元边界精确清理，防止子串误伤 (P1 Token Match) ──
    imk_da22 = (
        'BUILT_OBJECT_TYPE=SHARED LIBRARY\n'
        'LINK_WITH=JS0GROUP JS0CORBA\n\n'
        'SOURCES = \\\n'
        '    DiskCmd.cpp \\\n'
        '    DiskCmdHelper.cpp \\\n'
        '    DiskCmdExtra.cpp\n'
    )
    (mod_dir / "Imakefile.mk").write_text(imk_da22, encoding="utf-8")
    addin_cpp.write_text(addin_da2, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da22 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    cs_da22 = ChangeSet.from_dict(r_da22.get("changeset", {}))
    apply_da22 = cs_da22.apply(workspace_root=da_ws)
    check("DA22: changeset apply succeeds", apply_da22.get("status") == "applied", str(apply_da22))
    imk_post_da22 = (mod_dir / "Imakefile.mk").read_text(encoding="utf-8")
    check("DA22: DiskCmd.cpp cleanly removed from Imakefile", "DiskCmd.cpp" not in imk_post_da22, imk_post_da22)
    check("DA22: DiskCmdHelper.cpp preserved in Imakefile", "DiskCmdHelper.cpp" in imk_post_da22, imk_post_da22)
    check("DA22: DiskCmdExtra.cpp preserved in Imakefile", "DiskCmdExtra.cpp" in imk_post_da22, imk_post_da22)
    check("DA22: LINK_WITH directives intact", "LINK_WITH=JS0GROUP JS0CORBA" in imk_post_da22, imk_post_da22)
    check("DA22: BUILT_OBJECT_TYPE intact", "BUILT_OBJECT_TYPE=SHARED LIBRARY" in imk_post_da22, imk_post_da22)

    # ── DA23: CRLF 保真 + 制表符 + 多行续行链精确剔除 (Imakefile Fidelity) ──
    imk_da23 = (
        "BUILT_OBJECT_TYPE=SHARED LIBRARY\r\n"
        "LINK_WITH=JS0GROUP JS0CORBA\r\n\r\n"
        "SOURCES = A.cpp \\\r\n"
        "\tDiskCmd.cpp \\\r\n"
        "\tDiskCmdHelper.cpp \\\r\n"
        "\tTail.cpp\r\n"
    )
    (mod_dir / "Imakefile.mk").write_bytes(imk_da23.encode("utf-8"))
    addin_cpp.write_text(addin_da2, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    r_da23 = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    cs_da23 = ChangeSet.from_dict(r_da23.get("changeset", {}))
    apply_da23 = cs_da23.apply(workspace_root=da_ws)
    check("DA23: changeset apply succeeds", apply_da23.get("status") == "applied", str(apply_da23))
    imk_bytes_post_da23 = (mod_dir / "Imakefile.mk").read_bytes()
    imk_post_da23 = imk_bytes_post_da23.decode("utf-8")
    # Verify CRLF preservation
    check("DA23: CRLF line endings preserved", b"\r\n" in imk_bytes_post_da23 and imk_post_da23.count("\r\n") == 6, imk_post_da23)
    check("DA23: DiskCmd.cpp cleanly removed", "DiskCmd.cpp" not in imk_post_da23, imk_post_da23)
    check("DA23: DiskCmdHelper.cpp preserved", "DiskCmdHelper.cpp" in imk_post_da23, imk_post_da23)
    check("DA23: tabs on remaining lines preserved", "\tDiskCmdHelper.cpp \\\r\n" in imk_post_da23, repr(imk_post_da23))
    check("DA23: continuation chain syntax valid", "SOURCES = A.cpp \\\r\n\tDiskCmdHelper.cpp \\\r\n\tTail.cpp" in imk_post_da23, repr(imk_post_da23))

    # ── DA24: 损坏的 CreateCommands 作用域硬拦截与 ChangeSet 零变更 (Scope Gate) ──
    # CreateToolbars must be present: the analyzer only classifies a source as a
    # workbench when it sees both CreateCommands and CreateToolbars. Without it
    # the test never reaches the scope gate and instead trips "Workbench not
    # found", which is a different failure than the one under test.
    addin_da24 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    // Missing closing brace - broken syntax\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        'void SampleWorkbenchAddin::CreateToolbars() {\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da24, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text("CATStateCommand BuildGraph DiskCmd\n", encoding="utf-8")
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text("// DiskCmd header\n", encoding="utf-8")
    # These fixtures are written straight to disk, bypassing ChangeSet, so they
    # do not advance the write epoch. Force a re-analysis so the assertions see
    # the files they just wrote instead of a cached snapshot.
    ctx.refresh(force=True)
    caller_cs_da24 = ChangeSet(action="caller_test", description="caller test")
    r_da24_inspect = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench", cs=caller_cs_da24)
    check("DA24: inspect fails on unbalanced CreateCommands", r_da24_inspect.get("status") == "error", str(r_da24_inspect))
    check("DA24: error indicates scope extraction failure", "reliably extract" in r_da24_inspect.get("error", "").lower() or "unbalanced" in r_da24_inspect.get("error", "").lower(), r_da24_inspect.get("error", ""))
    check("DA24: caller ChangeSet created remains empty", caller_cs_da24.created == {})
    check("DA24: caller ChangeSet modified remains empty", caller_cs_da24.modified == {})
    check("DA24: caller ChangeSet deleted remains empty", caller_cs_da24.deleted == [])

    r_da24_exec = delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA24: delete_command returns structured error", r_da24_exec.get("status") == "error", str(r_da24_exec))
    check("DA24: delete_command produces no changeset", r_da24_exec.get("changeset") is None)
    check("DA24: disk file DiskCmd.cpp was not deleted", (src_dir / "DiskCmd.cpp").exists())

    # ── DA25: 损坏的 CreateToolbars / 多重定义硬拦截 (Toolbar Scope Gate) ──
    # Scenario A: Broken CreateToolbars scope when Header is referenced
    addin_da25_broken_tb = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer *SampleWorkbenchAddin::CreateToolbars() {\n'
        '    // Missing balanced braces\n'
        '    NewAccess(CATCmdContainer, pSampleTlb, SampleTlb);\n'
        '    SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");\n'
    )
    addin_cpp.write_text(addin_da25_broken_tb, encoding="utf-8")
    ctx.refresh(force=True)
    r_da25_inspect_tb = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA25: broken CreateToolbars rejected as error", r_da25_inspect_tb.get("status") == "error", str(r_da25_inspect_tb))
    check("DA25: error mentions CreateToolbars scope", "createtoolbars" in r_da25_inspect_tb.get("error", "").lower(), r_da25_inspect_tb.get("error", ""))

    # Scenario B: Multiple CreateCommands definitions rejected
    addin_da25_multi_cc = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateCommands(int overload) {\n'
        '    // Overload definition\n'
        '}\n\n'
        'CATCmdContainer *SampleWorkbenchAddin::CreateToolbars() {\n'
        '    return NULL;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_da25_multi_cc, encoding="utf-8")
    ctx.refresh(force=True)
    r_da25_inspect_multi = inspect_delete_command(ctx, "DiskCmd", workbench_name="SampleWorkbench")
    check("DA25: multiple CreateCommands rejected as error", r_da25_inspect_multi.get("status") == "error", str(r_da25_inspect_multi))
    check("DA25: error mentions multiple definitions", "multiple" in r_da25_inspect_multi.get("error", "").lower(), r_da25_inspect_multi.get("error", ""))

    # ══════════════════════════════════════════════════════════════════
    # R-4-B Phase 1: Command Rename Pre-validation & Semantic Contract (inspect_rename_command)
    # RN1  (标准合法命令重命名): Plan structure complete; HeaderID stable; source_snapshot hashes present
    # RN2  (新名称已存在): Collision with existing command in module/workspace rejected
    # RN3  (非法 C++ 标识符): Invalid characters/digits rejected
    # RN4  (类声明/定义/构造/析构精准替换): Bounded replacements; comments & string literals untouched
    # RN5  (CATCreateClass 宏精确更新): CATCreateClass(DiskCmd) -> CATCreateClass(NewDiskCmd)
    # RN6  (相似前缀命令隔离): DiskCmdHelper / DiskCmdExtra untouched
    # RN7  (Imakefile 相似文件名隔离): DiskCmd.cpp renamed, DiskCmdHelper.cpp intact
    # RN8  (4 参数 Header 第三参数精确更新): ClassName updated, HeaderID/LoadName/NULL strictly preserved
    # RN9  (HeaderID 稳定与 Toolbar 引用零变动): Toolbar audited, needs_update is False
    # RN10 (歧义 Header 注册硬拦截): Ambiguous header matches rejected as error
    # RN11 (预检失败 ChangeSet 零变更): Pre-validation failure leaves caller ChangeSet untouched
    # RN12 (目标重命名文件冲突拦截): Pre-existing target file on disk or staged rejected
    # RN13 (staged ChangeSet 内容优先): Reads staged changes before disk
    # RN14 (ChangeSet 语义与故障恢复验证):
    #       RN14a: Normal apply
    #       RN14b: Normal rollback
    #       RN14c: Target conflict hard rejection before any write
    #       RN14d: Mid-flight failure recovery preserves old files & cleans new files
    #       RN14e: Multi-file batch atomicity
    # RN15 (资源保护与只读审计): NLS/RSC/Icon audited, status preserved, no mutation tasks
    # ══════════════════════════════════════════════════════════════════

    # ── 准备环境：重新部署 DiskCmd 源码与工作台 ──
    diskcmd_h_code = (
        '#ifndef DiskCmd_H\n'
        '#define DiskCmd_H\n\n'
        '#include "CATCommand.h"\n\n'
        'class ExportedByTestMod DiskCmd : public CATCommand {\n'
        '    CATDeclareClass;\n'
        'public:\n'
        '    DiskCmd();\n'
        '    virtual ~DiskCmd();\n'
        '    virtual CATStatusChangeRC Activate(CATCommand *iFromClient, CATNotification *iEvtDat);\n'
        '};\n\n'
        '#endif\n'
    )
    diskcmd_cpp_code = (
        '#include "DiskCmd.h"\n'
        '#include "CATCreateExternalObject.h"\n\n'
        '// CATStateCommand BuildGraph DiskCmd\n\n'
        'CATCreateClass(DiskCmd);\n\n'
        'DiskCmd::DiskCmd() : CATCommand(NULL, "DiskCmd") {\n'
        '    const char* keep_literal = "DiskCmd";\n'
        '    DiskCmdHelper* pHelper = NULL;\n'
        '}\n\n'
        'DiskCmd::~DiskCmd() {\n'
        '}\n\n'
        'CATStatusChangeRC DiskCmd::Activate(CATCommand *iFromClient, CATNotification *iEvtDat) {\n'
        '    return CATStatusChangeRCCompleted;\n'
        '}\n'
    )
    (mod_dir / "LocalInterfaces" / "DiskCmd.h").write_text(diskcmd_h_code, encoding="utf-8")
    (src_dir / "DiskCmd.cpp").write_text(diskcmd_cpp_code, encoding="utf-8")
    imk_rn = (
        'BUILT_OBJECT_TYPE=SHARED LIBRARY\n'
        'LINK_WITH=JS0GROUP JS0CORBA\n\n'
        'SOURCES = \\\n'
        '    DiskCmd.cpp \\\n'
        '    DiskCmdHelper.cpp\n'
    )
    (mod_dir / "Imakefile.mk").write_text(imk_rn, encoding="utf-8")
    addin_rn = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'CATCmdContainer* SampleWorkbenchAddin::CreateToolbars() {\n'
        '    NewAccess(CATCmdContainer, pSingleTlb, SingleTlb);\n'
        '    AddToolbarView(pSingleTlb, 1, Top);\n'
        '    NewAccess(CATCmdStarter, pDiskCmdStr, DiskCmdStr);\n'
        '    SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");\n'
        '    SetAccessChild(pSingleTlb, pDiskCmdStr);\n'
        '    return pSingleTlb;\n'
        '}\n'
    )
    addin_cpp.write_text(addin_rn, encoding="utf-8")
    # Fixture written straight to disk, bypassing ChangeSet: no epoch advance,
    # so force a re-analysis instead of trusting the TTL-cached snapshot.
    ctx.refresh(force=True)

    # ── RN1: 标准合法命令重命名 Plan 检查 ──
    r_rn1 = inspect_rename_command(ctx, "DiskCmd", "NewDiskCmd", workbench_name="SampleWorkbench")
    check("RN1: inspect_rename_command succeeds", r_rn1.get("status") == "ok", str(r_rn1))
    p_rn1 = r_rn1.get("plan", {})
    check("RN1: plan old_name matches", p_rn1.get("command_identity", {}).get("old_name") == "DiskCmd")
    check("RN1: plan new_name matches", p_rn1.get("command_identity", {}).get("new_name") == "NewDiskCmd")
    check("RN1: plan module matches", p_rn1.get("command_identity", {}).get("module") == "TestMod.m")
    check("RN1: plan file_renames count == 2", len(p_rn1.get("file_renames", [])) == 2)
    for fr in p_rn1.get("file_renames", []):
        check("RN1: file_rename has source_snapshot with hash",
              "content_hash" in fr.get("source_snapshot", {}) and "content_length" in fr.get("source_snapshot", {}))

    # ── RN2: 新名称已存在硬拦截 ──
    (src_dir / "ExistingCmd.cpp").write_text("// ExistingCmd\n", encoding="utf-8")
    ctx.refresh()
    r_rn2 = inspect_rename_command(ctx, "DiskCmd", "ExistingCmd", workbench_name="SampleWorkbench")
    check("RN2: existing command name rejected as error", r_rn2.get("status") == "error", str(r_rn2))
    check("RN2: error message indicates already exists", "already exists" in r_rn2.get("error", "").lower(), r_rn2.get("error", ""))
    (src_dir / "ExistingCmd.cpp").unlink()
    ctx.refresh()

    # ── RN3: 非法 C++ 标识符硬拦截 ──
    r_rn3a = inspect_rename_command(ctx, "DiskCmd", "123BadCmd")
    check("RN3a: digit prefix rejected", r_rn3a.get("status") == "error" and "identifier" in r_rn3a.get("error", "").lower())
    r_rn3b = inspect_rename_command(ctx, "DiskCmd", "Bad-Cmd")
    check("RN3b: hyphen rejected", r_rn3b.get("status") == "error" and "identifier" in r_rn3b.get("error", "").lower())
    r_rn3c = inspect_rename_command(ctx, "DiskCmd", "Bad Cmd")
    check("RN3c: whitespace rejected", r_rn3c.get("status") == "error" and "identifier" in r_rn3c.get("error", "").lower())
    r_rn3d = inspect_rename_command(ctx, "DiskCmd", "DiskCmd")
    check("RN3d: identical name rejected", r_rn3d.get("status") == "error" and "identical" in r_rn3d.get("error", "").lower())

    # ── RN4: 类声明、定义、构造函数、析构函数精准语义替换 ──
    h_fr = next((fr for fr in p_rn1.get("file_renames", []) if fr.get("is_header")), {})
    h_new = h_fr.get("new_content", "")
    check("RN4: include guard ifndef updated", "#ifndef NewDiskCmd_H" in h_new, h_new)
    check("RN4: include guard define updated", "#define NewDiskCmd_H" in h_new, h_new)
    check("RN4: class declaration updated", "class ExportedByTestMod NewDiskCmd : public CATCommand" in h_new, h_new)
    check("RN4: ctor declaration updated", "NewDiskCmd();" in h_new, h_new)
    check("RN4: dtor declaration updated", "~NewDiskCmd();" in h_new, h_new)

    cpp_fr = next((fr for fr in p_rn1.get("file_renames", []) if not fr.get("is_header")), {})
    cpp_new = cpp_fr.get("new_content", "")
    check("RN4: ctor definition updated", "NewDiskCmd::NewDiskCmd()" in cpp_new, cpp_new)
    check("RN4: dtor definition updated", "NewDiskCmd::~NewDiskCmd()" in cpp_new, cpp_new)
    check("RN4: member function scope updated", "NewDiskCmd::Activate(" in cpp_new, cpp_new)
    check("RN4: string literal untouched", '"DiskCmd"' in cpp_new, cpp_new)

    # ── RN5: CATCreateClass 宏精确更新 ──
    check("RN5: CATCreateClass macro updated", "CATCreateClass(NewDiskCmd);" in cpp_new, cpp_new)

    # ── RN6: 相似前缀命令隔离 ──
    check("RN6: DiskCmdHelper untouched in cpp", "DiskCmdHelper* pHelper = NULL;" in cpp_new, cpp_new)

    # ── RN7: Imakefile 相似文件名隔离 ──
    imk_upd = p_rn1.get("imakefile_updates", {})
    imk_new = imk_upd.get("new_content", "")
    check("RN7: DiskCmd.cpp renamed in Imakefile", "NewDiskCmd.cpp" in imk_new, imk_new)
    check("RN7: DiskCmdHelper.cpp preserved in Imakefile", "DiskCmdHelper.cpp" in imk_new, imk_new)
    check("RN7: LINK_WITH intact in Imakefile", "LINK_WITH=JS0GROUP JS0CORBA" in imk_new, imk_new)

    # ── RN8: 4 参数 Header 第三参数精确更新 ──
    hdr_upd = p_rn1.get("header_update", {})
    check("RN8: header_class stable", hdr_upd.get("header_class") == "SampleWorkbenchAddinHeader")
    check("RN8: header_id strictly stable", hdr_upd.get("header_id") == "DiskCmdHdr")
    check("RN8: load_name strictly stable", hdr_upd.get("load_name") == "TestMod")
    check("RN8: old_class_name matches", hdr_upd.get("old_class_name") == "DiskCmd")
    check("RN8: new_class_name matches", hdr_upd.get("new_class_name") == "NewDiskCmd")
    expected_new_stmt = 'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "NewDiskCmd", (void *)NULL);'
    check("RN8: new_statement replaces third parameter only", hdr_upd.get("new_statement") == expected_new_stmt, hdr_upd.get("new_statement"))

    # ── RN9: HeaderID 稳定与 Toolbar 引用零变动 ──
    tb_refs = p_rn1.get("toolbar_references", [])
    check("RN9: toolbar_references found", len(tb_refs) == 1, str(tb_refs))
    check("RN9: starter_var is pDiskCmdStr", tb_refs[0].get("starter_var") == "pDiskCmdStr")
    check("RN9: header_id is DiskCmdHdr", tb_refs[0].get("header_id") == "DiskCmdHdr")
    check("RN9: needs_update is False", tb_refs[0].get("needs_update") is False)

    # ── RN10: 歧义 Header 注册硬拦截 ──
    addin_rn10 = (
        addin_base_header +
        'void SampleWorkbenchAddin::CreateCommands() {\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr1", "TestMod", "DiskCmd", (void *)NULL);\n'
        '    new SampleWorkbenchAddinHeader("DiskCmdHdr2", "TestMod", "DiskCmd", (void *)NULL);\n'
        '}\n\n'
        'void SampleWorkbenchAddin::CreateToolbars() {}\n'
    )
    addin_cpp.write_text(addin_rn10, encoding="utf-8")
    r_rn10 = inspect_rename_command(ctx, "DiskCmd", "NewDiskCmd", workbench_name="SampleWorkbench")
    check("RN10: ambiguous header registration rejected as error", r_rn10.get("status") == "error", str(r_rn10))
    check("RN10: error indicates ambiguous", "ambiguous" in r_rn10.get("error", "").lower(), r_rn10.get("error", ""))
    addin_cpp.write_text(addin_rn, encoding="utf-8")

    # ── RN11: 预检失败 ChangeSet 零变更 ──
    caller_cs_rn11 = ChangeSet(action="caller_audit", description="caller audit")
    r_rn11 = inspect_rename_command(ctx, "DiskCmd", "123BadCmd", cs=caller_cs_rn11)
    check("RN11: inspect returns error on bad name", r_rn11.get("status") == "error", str(r_rn11))
    check("RN11: caller CS created is empty", caller_cs_rn11.created == {})
    check("RN11: caller CS modified is empty", caller_cs_rn11.modified == {})
    check("RN11: caller CS deleted is empty", caller_cs_rn11.deleted == [])

    # ── RN12: 目标重命名文件冲突拦截 ──
    (src_dir / "NewDiskCmd.cpp").write_text("// collision\n", encoding="utf-8")
    r_rn12 = inspect_rename_command(ctx, "DiskCmd", "NewDiskCmd", workbench_name="SampleWorkbench")
    check("RN12: existing target file rejected as error", r_rn12.get("status") == "error", str(r_rn12))
    check("RN12: error indicates target file already exists", "already exists" in r_rn12.get("error", "").lower(), r_rn12.get("error", ""))
    (src_dir / "NewDiskCmd.cpp").unlink()

    # ── RN13: staged ChangeSet 内容优先 ──
    staged_cs = ChangeSet(action="staged_preview", description="staged preview")
    staged_addin_content = addin_rn.replace("DiskCmdStr", "StagedDiskCmdStr")
    staged_cs.add_modify(addin_cpp, staged_addin_content)
    r_rn13 = inspect_rename_command(ctx, "DiskCmd", "NewDiskCmd", workbench_name="SampleWorkbench", cs=staged_cs)
    check("RN13: inspect succeeds with staged ChangeSet", r_rn13.get("status") == "ok", str(r_rn13))

    # ── RN14a: ChangeSet 文件重命名正常 apply ──
    test_old = mod_dir / "test_old.txt"
    test_new = mod_dir / "test_new.txt"
    test_old.write_text("old original content", encoding="utf-8")
    cs_rn14a = ChangeSet(action="rename_file", description="rn14a test")
    cs_rn14a.add_create(test_new, "new updated content")
    cs_rn14a.add_delete(test_old)
    res_14a = cs_rn14a.apply(workspace_root=da_ws)
    check("RN14a: apply succeeds", res_14a.get("status") == "applied", str(res_14a))
    check("RN14a: new file created", test_new.exists() and test_new.read_text(encoding="utf-8") == "new updated content")
    check("RN14a: old file deleted", not test_old.exists())

    # ── RN14b: ChangeSet 文件重命名正常 rollback ──
    rb_14b = cs_rn14a.rollback()
    check("RN14b: rollback succeeds", rb_14b.get("status") == "rolled_back", str(rb_14b))
    check("RN14b: old file restored", test_old.exists() and test_old.read_text(encoding="utf-8") == "old original content")
    check("RN14b: new file deleted", not test_new.exists())
    test_old.unlink(missing_ok=True)

    # ── RN14c: 目标已存在冲突预检硬拦截，旧文件不受影响 ──
    test_old_c = mod_dir / "test_old_c.txt"
    test_new_c = mod_dir / "test_new_c.txt"
    test_old_c.write_text("old content", encoding="utf-8")
    test_new_c.write_text("pre-existing target", encoding="utf-8")
    cs_rn14c = ChangeSet(action="rename_file", description="rn14c collision")
    cs_rn14c.add_create(test_new_c, "new content")
    cs_rn14c.add_delete(test_old_c)
    res_14c = cs_rn14c.apply(workspace_root=da_ws)
    check("RN14c: apply rejected on collision", res_14c.get("status") == "rejected", str(res_14c))
    check("RN14c: old file untouched", test_old_c.exists() and test_old_c.read_text(encoding="utf-8") == "old content")
    check("RN14c: pre-existing target untouched", test_new_c.exists() and test_new_c.read_text(encoding="utf-8") == "pre-existing target")
    test_old_c.unlink(missing_ok=True)
    test_new_c.unlink(missing_ok=True)

    # ── RN14d: 中途失败故障恢复，清除新文件恢复旧文件 ──
    test_old_d = mod_dir / "test_old_d.txt"
    test_new_d = mod_dir / "test_new_d.txt"
    test_old_d.write_text("old original d", encoding="utf-8")
    cs_rn14d = ChangeSet(action="rename_file", description="rn14d failure recovery")
    cs_rn14d.add_create(test_new_d, "new content d")
    cs_rn14d.add_delete(test_old_d)
    cs_rn14d._deleted_backups[str(test_old_d)] = ("old original d", None)
    test_new_d.write_text("new content d", encoding="utf-8")
    test_old_d.unlink()
    cs_rn14d._rollback_operations(
        created_paths=[str(test_new_d)],
        modified_paths=[],
        deleted_paths=[str(test_old_d)],
        patched_paths=[],
    )
    check("RN14d: old file restored via recovery", test_old_d.exists() and test_old_d.read_text(encoding="utf-8") == "old original d")
    check("RN14d: partially created new file removed via recovery", not test_new_d.exists())
    test_old_d.unlink(missing_ok=True)

    # ── RN14e: 多文件批次原子重命名 ──
    f1_old = mod_dir / "f1_old.txt"
    f1_new = mod_dir / "f1_new.txt"
    f2_old = mod_dir / "f2_old.txt"
    f2_new = mod_dir / "f2_new.txt"
    f1_old.write_text("f1 old", encoding="utf-8")
    f2_old.write_text("f2 old", encoding="utf-8")
    cs_rn14e = ChangeSet(action="rename_batch", description="rn14e batch")
    cs_rn14e.add_create(f1_new, "f1 new")
    cs_rn14e.add_delete(f1_old)
    cs_rn14e.add_create(f2_new, "f2 new")
    cs_rn14e.add_delete(f2_old)
    res_14e = cs_rn14e.apply(workspace_root=da_ws)
    check("RN14e: batch apply succeeds", res_14e.get("status") == "applied", str(res_14e))
    check("RN14e: all new files exist", f1_new.exists() and f2_new.exists())
    check("RN14e: all old files deleted", (not f1_old.exists()) and (not f2_old.exists()))
    rb_14e = cs_rn14e.rollback()
    check("RN14e: batch rollback succeeds", rb_14e.get("status") == "rolled_back", str(rb_14e))
    check("RN14e: all old files restored", f1_old.exists() and f2_old.exists())
    check("RN14e: all new files removed", (not f1_new.exists()) and (not f2_new.exists()))
    f1_old.unlink(missing_ok=True)
    f2_old.unlink(missing_ok=True)

    # ── RN15: 资源保护与只读审计 ──
    res_report = p_rn1.get("resource_impact_report", {})
    check("RN15: resource status is preserved", res_report.get("status") == "preserved")
    check("RN15: reason confirms stable HeaderID", "stable" in res_report.get("reason", "").lower())
    aff_res = res_report.get("affected_resources", [])
    check("RN15: affected resources found", len(aff_res) > 0, str(aff_res))
    check("RN15: plan has no resource mutation tasks", "resource_updates" not in p_rn1)

    # ══════════════════════════════════════════════════════════════════
    # R-4-B Phase 2: Command Rename Physical Execution (rename_command)
    # RN16 (端到端物理执行 rename_command 与 apply)
    # RN17 (物理执行后的 rollback 完整对称还原)
    # RN18 (源文件 Hash 篡改故障注入防并发拦截)
    # RN19 (多工作台显式指定 workbench_name 精确执行与非目标隔离)
    # RN20 (与 staged ChangeSet 混合编排原子性与预检零变更)
    # ══════════════════════════════════════════════════════════════════

    # ── RN16: 端到端物理执行 rename_command 与 apply ──
    ctx.refresh()
    r_rn16 = rename_command(ctx, "DiskCmd", "NewDiskCmd", workbench_name="SampleWorkbench")
    check("RN16: rename_command succeeds", r_rn16.get("status") == "pending", str(r_rn16))
    cs_dict_16 = r_rn16.get("changeset")
    check("RN16: changeset returned in result", cs_dict_16 is not None)
    check("RN16: plan attached to result", r_rn16.get("plan") is not None)

    cs_16 = ChangeSet.from_dict(cs_dict_16)
    res_apply_16 = cs_16.apply(workspace_root=da_ws)
    check("RN16: cs apply succeeds", res_apply_16.get("status") == "applied", str(res_apply_16))

    new_h = mod_dir / "LocalInterfaces" / "NewDiskCmd.h"
    new_cpp = src_dir / "NewDiskCmd.cpp"
    old_h = mod_dir / "LocalInterfaces" / "DiskCmd.h"
    old_cpp = src_dir / "DiskCmd.cpp"
    imake_path = mod_dir / "Imakefile.mk"

    check("RN16: new header file created", new_h.exists())
    check("RN16: new cpp file created", new_cpp.exists())
    check("RN16: old header file deleted", not old_h.exists())
    check("RN16: old cpp file deleted", not old_cpp.exists())

    new_h_text = new_h.read_text(encoding="utf-8")
    new_cpp_text = new_cpp.read_text(encoding="utf-8")
    check("RN16: class declaration updated", "class ExportedByTestMod NewDiskCmd : public CATCommand" in new_h_text)
    check("RN16: constructor updated in header", "NewDiskCmd();" in new_h_text)
    check("RN16: destructor updated in header", "~NewDiskCmd();" in new_h_text)
    check("RN16: CATCreateClass updated", "CATCreateClass(NewDiskCmd)" in new_cpp_text)
    check("RN16: constructor scope updated", "NewDiskCmd::NewDiskCmd()" in new_cpp_text)
    check("RN16: destructor scope updated", "NewDiskCmd::~NewDiskCmd()" in new_cpp_text)
    check("RN16: include updated", '#include "NewDiskCmd.h"' in new_cpp_text)
    check("RN16: literal preserved", 'const char* keep_literal = "DiskCmd";' in new_cpp_text)
    check("RN16: helper symbol preserved", 'DiskCmdHelper* pHelper = NULL;' in new_cpp_text)

    imake_text_16 = imake_path.read_text(encoding="utf-8")
    check("RN16: Imakefile updated to new token", "NewDiskCmd.cpp" in imake_text_16)
    check("RN16: Imakefile DiskCmdHelper preserved", "DiskCmdHelper.cpp" in imake_text_16)

    addin_text_16 = addin_cpp.read_text(encoding="utf-8")
    check("RN16: header registration updated to NewDiskCmd", 'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "NewDiskCmd", (void *)NULL);' in addin_text_16)
    check("RN16: old header registration removed", 'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd"' not in addin_text_16)
    check("RN16: toolbar starter references stable HeaderID", 'SetAccessCommand(pDiskCmdStr, "DiskCmdHdr");' in addin_text_16)

    # ── RN17: 物理执行后的 rollback 完整对称还原 ──
    rb_res_17 = cs_16.rollback()
    check("RN17: rollback succeeds", rb_res_17.get("status") == "rolled_back", str(rb_res_17))
    check("RN17: old header file restored", old_h.exists())
    check("RN17: old cpp file restored", old_cpp.exists())
    check("RN17: new header file deleted", not new_h.exists())
    check("RN17: new cpp file deleted", not new_cpp.exists())

    imake_text_17 = imake_path.read_text(encoding="utf-8")
    check("RN17: Imakefile restored to DiskCmd.cpp", "DiskCmd.cpp" in imake_text_17)
    check("RN17: Imakefile NewDiskCmd.cpp removed", "NewDiskCmd.cpp" not in imake_text_17)

    addin_text_17 = addin_cpp.read_text(encoding="utf-8")
    check("RN17: header registration restored to DiskCmd", 'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);' in addin_text_17)

    # ── RN18: 源文件 Hash 篡改故障注入（防并发篡改拦截） ──
    ctx.refresh()
    r_plan_18 = inspect_rename_command(ctx, "DiskCmd", "TamperTargetCmd", workbench_name="SampleWorkbench")
    check("RN18: pre-inspection succeeds", r_plan_18.get("status") == "ok")
    plan_18 = r_plan_18.get("plan")

    original_cpp_content = old_cpp.read_text(encoding="utf-8")
    old_cpp.write_text(original_cpp_content + "\n// Concurrent external tamper\n", encoding="utf-8")

    caller_cs_18 = ChangeSet(action="tamper_test", description="tamper test")
    r_rn18 = rename_command(ctx, "DiskCmd", "TamperTargetCmd", workbench_name="SampleWorkbench", cs=caller_cs_18, plan=plan_18)
    check("RN18: concurrent modification rejected as error", r_rn18.get("status") == "error", str(r_rn18))
    err_msg_18 = r_rn18.get("message", "") or r_rn18.get("error", "")
    check("RN18: error mentions modified concurrently", "modified concurrently" in err_msg_18.lower() or "not found" in err_msg_18.lower(), str(r_rn18))
    check("RN18: caller ChangeSet zero created mutation", caller_cs_18.created == {})
    check("RN18: caller ChangeSet zero modified mutation", caller_cs_18.modified == {})
    check("RN18: caller ChangeSet zero deleted mutation", caller_cs_18.deleted == [])

    # 还原 DiskCmd.cpp 并验证恢复正常
    old_cpp.write_text(original_cpp_content, encoding="utf-8")
    ctx.refresh()

    # ── RN19: 多工作台环境中显式指定 workbench_name 的精确定位执行 ──
    another_mod_dir = fw_dir / "AnotherMod.m"
    another_src_dir = another_mod_dir / "src"
    another_src_dir.mkdir(parents=True, exist_ok=True)
    another_addin_cpp = another_src_dir / "AnotherWorkbenchAddin.cpp"
    another_addin_content = (
        '#include "AnotherWorkbenchAddin.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        'MacDeclareHeader(AnotherWorkbenchHeader);\n\n'
        'void AnotherWorkbenchAddin::CreateCommands() {\n'
        '    new AnotherWorkbenchHeader("AnotherCmdHdr", "TestMod", "OtherCmd", (void *)NULL);\n'
        '}\n\n'
        'void AnotherWorkbenchAddin::CreateToolbars() {}\n'
    )
    another_addin_cpp.write_text(another_addin_content, encoding="utf-8")
    ctx.refresh()

    r_rn19 = rename_command(ctx, "DiskCmd", "NewDiskCmdWb", workbench_name="SampleWorkbench")
    check("RN19: rename_command with explicit workbench succeeds", r_rn19.get("status") == "pending", str(r_rn19))
    cs_19 = ChangeSet.from_dict(r_rn19.get("changeset"))
    res_apply_19 = cs_19.apply(workspace_root=da_ws)
    check("RN19: apply succeeds", res_apply_19.get("status") == "applied", str(res_apply_19))

    addin_text_19 = addin_cpp.read_text(encoding="utf-8")
    check("RN19: target SampleWorkbench updated", 'new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "NewDiskCmdWb", (void *)NULL);' in addin_text_19)
    another_addin_text_19 = another_addin_cpp.read_text(encoding="utf-8")
    check("RN19: non-target AnotherWorkbench untouched", another_addin_text_19 == another_addin_content)

    # 恢复原状
    cs_19.rollback()
    shutil.rmtree(another_mod_dir, ignore_errors=True)
    ctx.refresh()

    # ── RN20: 与 staged ChangeSet 混合编排的事务原子性验证 ──
    mixed_cs = ChangeSet(action="mixed_pipeline", description="mixed pipeline")
    extra_file = mod_dir / "extra_config.txt"
    mixed_cs.add_create(extra_file, "initial extra config")

    r_rn20 = rename_command(ctx, "DiskCmd", "StagedDiskCmd", workbench_name="SampleWorkbench", cs=mixed_cs)
    check("RN20: rename_command succeeds into mixed ChangeSet", r_rn20.get("status") == "pending", str(r_rn20))
    check("RN20: extra_file still present in created", str(extra_file) in mixed_cs.created)
    check("RN20: new command files staged in created", str(src_dir / "StagedDiskCmd.cpp") in mixed_cs.created)
    check("RN20: old command files staged in deleted", old_cpp in mixed_cs.deleted)

    failed_rename_res = rename_command(ctx, "DiskCmd", "123BadName", workbench_name="SampleWorkbench", cs=mixed_cs)
    check("RN20: invalid name rejected as error", failed_rename_res.get("status") == "error")
    check("RN20: existing created entries intact", str(extra_file) in mixed_cs.created)
    check("RN20: no corrupted state introduced", "123BadName" not in str(mixed_cs.created))

    # ══════════════════════════════════════════════════════════════════
    # R-4-B Hardening Phase: Plan Identity Binding, Physical Byte Hash & Scope Resilience
    # RN21 (错误 Plan 串供与非法路径硬拦截)
    # RN22 (原始物理字节级 Hash 防并发篡改与非 UTF-8 / GBK 编码校验)
    # RN23 (显式指定工作台 CreateCommands 作用域损坏硬拦截)
    # RN24 (含有目标命令线索的工作台损坏硬拦截 vs 无关工作台损坏安全隔离)
    # RN25 (ChangeSet merge 删除交叉冲突硬拦截: created/modified/deleted ↔ deleted)
    # RN26 (GBK modified 文件物理字节级无损回滚)
    # ══════════════════════════════════════════════════════════════════

    # ── RN21: 错误 Plan 串供与非法路径硬拦截 ──
    ctx.refresh()
    r_rn21_good = inspect_rename_command(ctx, "DiskCmd", "PlanSafeCmd", workbench_name="SampleWorkbench")
    check("RN21: valid base plan generated", r_rn21_good.get("status") == "ok")
    good_plan = copy.deepcopy(r_rn21_good.get("plan"))

    # 21a: Plan schema version mismatch
    bad_schema_plan = copy.deepcopy(good_plan)
    bad_schema_plan["plan_schema_version"] = "1.0"
    r_rn21a = rename_command(ctx, "DiskCmd", "PlanSafeCmd", workbench_name="SampleWorkbench", plan=bad_schema_plan)
    check("RN21a: bad schema version rejected", r_rn21a.get("status") == "error" and "plan_schema_version" in r_rn21a.get("message", "").lower(), str(r_rn21a))

    # 21b: Command identity mismatch (attempt to use plan for another command)
    bad_id_plan = copy.deepcopy(good_plan)
    bad_id_plan["command_identity"]["old_name"] = "DifferentCmd"
    r_rn21b = rename_command(ctx, "DiskCmd", "PlanSafeCmd", workbench_name="SampleWorkbench", plan=bad_id_plan)
    check("RN21b: identity old_name mismatch rejected", r_rn21b.get("status") == "error" and "mismatch" in r_rn21b.get("message", "").lower(), str(r_rn21b))

    # 21c: Path traversal boundary violation (path outside target module)
    bad_path_plan = copy.deepcopy(good_plan)
    bad_path_plan["file_renames"][0]["old_path"] = str(da_ws / "OutsideSecret.h")
    bad_path_plan["file_renames"][0]["new_path"] = str(da_ws / "OutsideSecretNew.h")
    r_rn21c = rename_command(ctx, "DiskCmd", "PlanSafeCmd", workbench_name="SampleWorkbench", plan=bad_path_plan)
    check("RN21c: outside path rejected", r_rn21c.get("status") == "error" and "outside" in r_rn21c.get("message", "").lower(), str(r_rn21c))

    # 21d: File rename transformation mismatch
    bad_trans_plan = copy.deepcopy(good_plan)
    bad_trans_plan["file_renames"][0]["new_path"] = str(mod_dir / "LocalInterfaces" / "HackedCmd.h")
    r_rn21d = rename_command(ctx, "DiskCmd", "PlanSafeCmd", workbench_name="SampleWorkbench", plan=bad_trans_plan)
    check("RN21d: filename transformation mismatch rejected", r_rn21d.get("status") == "error" and "does not match" in r_rn21d.get("message", "").lower(), str(r_rn21d))

    # 21e: Header update target class mismatch
    bad_hdr_plan = copy.deepcopy(good_plan)
    bad_hdr_plan["header_update"]["new_class_name"] = "DifferentClass"
    r_rn21e = rename_command(ctx, "DiskCmd", "PlanSafeCmd", workbench_name="SampleWorkbench", plan=bad_hdr_plan)
    check("RN21e: header update class mismatch rejected", r_rn21e.get("status") == "error" and "mismatch" in r_rn21e.get("message", "").lower(), str(r_rn21e))

    # ── RN22: 原始物理字节级 Hash 防并发篡改与非 UTF-8 / GBK 编码校验 ──
    # Create a command source file with GBK encoding & CRLF
    gbk_comment_bytes = "// GBK 中文测试 注释\r\n".encode("gbk")
    orig_cpp_bytes = old_cpp.read_bytes()
    old_cpp.write_bytes(orig_cpp_bytes + gbk_comment_bytes)
    ctx.refresh()

    r_rn22_plan = inspect_rename_command(ctx, "DiskCmd", "GbkCmd", workbench_name="SampleWorkbench")
    check("RN22: inspect succeeds on GBK source", r_rn22_plan.get("status") == "ok", str(r_rn22_plan))
    p_rn22 = r_rn22_plan.get("plan", {})
    cpp_rn22 = next(fr for fr in p_rn22.get("file_renames", []) if not fr.get("is_header"))
    expected_gbk_hash = hashlib.sha256(old_cpp.read_bytes()).hexdigest()
    check("RN22: source_snapshot hash matches raw bytes", cpp_rn22["source_snapshot"]["content_hash"] == expected_gbk_hash)

    # Tamper with the raw bytes by appending a single byte
    old_cpp.write_bytes(old_cpp.read_bytes() + b" ")
    r_rn22_tamper = rename_command(ctx, "DiskCmd", "GbkCmd", workbench_name="SampleWorkbench", plan=p_rn22)
    check("RN22: concurrent raw byte tampering detected and rejected", r_rn22_tamper.get("status") == "error" and "modified concurrently" in r_rn22_tamper.get("message", "").lower(), str(r_rn22_tamper))

    # Restore original DiskCmd.cpp
    old_cpp.write_bytes(orig_cpp_bytes)
    ctx.refresh()

    # ── RN23: 显式指定工作台 CreateCommands 作用域损坏硬拦截 ──
    corrupt_addin_content = (
        '#include "SampleWorkbenchAddin.h"\n'
        'CATIAfrGeneralWksAddin\n'
        'void SampleWorkbenchAddin::CreateCommands(\n'  # Syntax corruption: unclosed paren
        '   new SampleWorkbenchAddinHeader("DiskCmdHdr", "TestMod", "DiskCmd", (void *)NULL);\n'
    )
    addin_cpp.write_text(corrupt_addin_content, encoding="utf-8")
    r_rn23 = inspect_rename_command(ctx, "DiskCmd", "NewDiskCmd", workbench_name="SampleWorkbench")
    check("RN23: corrupted CreateCommands in specified workbench rejected", r_rn23.get("status") == "error", str(r_rn23))
    check("RN23: error explicitly mentions CreateCommands scope extraction", "createcommands() scope" in r_rn23.get("error", "").lower(), str(r_rn23))
    addin_cpp.write_text(addin_rn, encoding="utf-8")
    ctx.refresh()

    # ── RN24: 含有目标命令线索的工作台损坏硬拦截 vs 无关工作台损坏安全隔离 ──
    # 24a: When workbench_name is None, if a corrupted workbench contains clue for DiskCmd -> hard error
    corrupt_mod_dir = fw_dir / "CorruptMod.m"
    corrupt_src_dir = corrupt_mod_dir / "src"
    corrupt_src_dir.mkdir(parents=True, exist_ok=True)
    corrupt_addin_cpp = corrupt_src_dir / "CorruptWorkbenchAddin.cpp"
    # Corrupted CreateCommands but explicitly references DiskCmd
    corrupt_addin_cpp.write_text(
        '#include "CorruptWorkbenchAddin.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        '// Workbench references DiskCmd\n'
        'void CorruptWorkbenchAddin::CreateCommands(\n'  # syntax broken: unclosed paren
        '   new CorruptHeader("DiskCmdHdr", "CorruptMod", "DiskCmd", (void *)NULL);\n\n'
        'void CorruptWorkbenchAddin::CreateToolbars() {}\n',
        encoding="utf-8"
    )
    (corrupt_mod_dir / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE=SHARED LIBRARY\nSOURCES = CorruptWorkbenchAddin.cpp\n", encoding="utf-8")
    ctx.refresh(force=True)

    r_rn24a = inspect_rename_command(ctx, "DiskCmd", "NewDiskCmd")
    check("RN24a: corrupted workbench with target clue is rejected as error", r_rn24a.get("status") == "error", str(r_rn24a))
    check("RN24a: error mentions references command but scope extraction failed", "references command 'diskcmd'" in r_rn24a.get("error", "").lower(), str(r_rn24a))

    # 24b: Corrupted workbench is completely unrelated (does NOT reference DiskCmd) -> ignored, normal workbench matches!
    corrupt_addin_cpp.write_text(
        '#include "CorruptWorkbenchAddin.h"\n\n'
        'CATIAfrGeneralWksAddin\n\n'
        '// Workbench for UnrelatedFeature only\n'
        'void CorruptWorkbenchAddin::CreateCommands(\n'  # syntax broken: unclosed paren
        '   new UnrelatedHeader("UnrelatedHdr", "CorruptMod", "UnrelatedCmd", (void *)NULL);\n\n'
        'void CorruptWorkbenchAddin::CreateToolbars() {}\n',
        encoding="utf-8"
    )
    ctx.refresh(force=True)

    r_rn24b = inspect_rename_command(ctx, "DiskCmd", "NewDiskCmd")
    check("RN24b: unrelated corrupted workbench is safely isolated", r_rn24b.get("status") == "ok", str(r_rn24b))
    check("RN24b: plan matches valid SampleWorkbench", r_rn24b.get("plan", {}).get("header_update", {}).get("workbench_name") == "SampleWorkbench")

    # Cleanup corrupt module
    shutil.rmtree(corrupt_mod_dir, ignore_errors=True)
    ctx.refresh(force=True)

    # ── RN25: ChangeSet merge 删除交叉冲突硬拦截 ──
    cs_c = ChangeSet(action="create_f", description="create X")
    cs_c.add_create(da_ws / "file_x.txt", "content x")

    cs_d = ChangeSet(action="delete_f", description="delete X")
    cs_d.add_delete(da_ws / "file_x.txt")

    merged_cd = merge_changesets(cs_c, cs_d)
    check("RN25a: created vs deleted conflict detected", any("created in one ChangeSet and deleted in another" in c for c in merged_cd.metadata.get("merge_conflicts", [])))

    cs_m = ChangeSet(action="modify_f", description="modify Y")
    cs_m.add_modify(da_ws / "file_y.txt", "modified y")

    cs_dy = ChangeSet(action="delete_y", description="delete Y")
    cs_dy.add_delete(da_ws / "file_y.txt")

    merged_md = merge_changesets(cs_m, cs_dy)
    check("RN25b: modified vs deleted conflict detected", any("modified in one ChangeSet and deleted in another" in c for c in merged_md.metadata.get("merge_conflicts", [])))

    cs_d1 = ChangeSet(action="del_z1", description="delete Z 1")
    cs_d1.add_delete(da_ws / "file_z.txt")
    cs_d2 = ChangeSet(action="del_z2", description="delete Z 2")
    cs_d2.add_delete(da_ws / "file_z.txt")

    merged_dd = merge_changesets(cs_d1, cs_d2)
    check("RN25c: duplicate deletion conflict detected", any("duplicate deletion across ChangeSets" in c for c in merged_dd.metadata.get("merge_conflicts", [])))

    # ── RN26: GBK modified 文件物理字节级无损回滚 ──
    gbk_test_file = mod_dir / "gbk_sample.txt"
    gbk_orig_bytes = "第一行 GBK 中文内容\r\n第二行 特殊字符 § №\r\n".encode("gbk")
    gbk_test_file.write_bytes(gbk_orig_bytes)

    cs_gbk = ChangeSet(action="modify_gbk", description="test gbk modification rollback")
    cs_gbk.add_modify(gbk_test_file, "New modified content")
    res_apply_gbk = cs_gbk.apply(workspace_root=da_ws)
    check("RN26: gbk modify apply succeeds", res_apply_gbk.get("status") == "applied")
    check("RN26: gbk file modified", gbk_test_file.read_bytes() != gbk_orig_bytes)

    res_rb_gbk = cs_gbk.rollback()
    check("RN26: gbk modify rollback succeeds", res_rb_gbk.get("status") == "rolled_back")
    check("RN26: gbk file restored bit-for-bit identical", gbk_test_file.read_bytes() == gbk_orig_bytes)
    gbk_test_file.unlink(missing_ok=True)

finally:
    shutil.rmtree(da_ws, ignore_errors=True)

# ── W-1-A: Workbench Create Inspection & Deterministic Plan (inspect_create_workbench) ──
# WB1 (标准合法 Workbench 预检生成完整 Plan): schema 2.0, dependencies audit, file_creations, patches
# WB2 (已存在同名 Workbench / Addin 冲突与非法 C++ 标识符硬拦截)
# WB3 (非 SHARED LIBRARY 模块类型硬拦截: BUILT_OBJECT_TYPE != 'SHARED LIBRARY')
# WB4 (损坏或不可解析的 IdentityCard.xml 硬拦截)
# WB5 (缺失或不可解析的 Imakefile.mk 硬拦截)
# WB6 (DICO 映射冲突硬拦截)
# WB7 (依赖注入只读 Plan 验证: 物理字节哈希快照与零磁盘副作用)
# WB8 (预检失败与成功时调用者 ChangeSet 零变更)
wb_ws = Path(tempfile.mkdtemp(prefix="cade_wb_test_"))
try:
    from actions import inspect_create_workbench

    fw_dir = wb_ws / "TestFW.edu"
    ic_dir = fw_dir / "IdentityCard"
    ic_dir.mkdir(parents=True)
    ic_xml = ic_dir / "IdentityCard.xml"
    ic_content_valid = (
        '<?xml version="1.0" encoding="iso-8859-1"?>\n'
        '<eduFramework xmlns="http://www.3ds.ic" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
        '  <prerequisite name="System" access="Protected" />\n'
        '</eduFramework>\n'
    )
    ic_xml.write_text(ic_content_valid, encoding="utf-8")
    (fw_dir / "Imakefile.mk").write_text("", encoding="utf-8")

    dico_dir = fw_dir / "CNext" / "code" / "dictionary"
    dico_dir.mkdir(parents=True)
    dico_file = dico_dir / "TestFW.dico"
    dico_content_valid = "# TestFW dictionary\n"
    dico_file.write_text(dico_content_valid, encoding="utf-8")

    # Shared Library module
    mod_shared = fw_dir / "SharedMod.m"
    src_shared = mod_shared / "src"
    src_shared.mkdir(parents=True)
    (mod_shared / "LocalInterfaces").mkdir(parents=True)
    imake_shared = mod_shared / "Imakefile.mk"
    imake_shared_content = "BUILT_OBJECT_TYPE = SHARED LIBRARY\nLINK_WITH = JS0GROUP\n"
    imake_shared.write_text(imake_shared_content, encoding="utf-8")

    ic_bytes_initial = ic_xml.read_bytes()
    imake_bytes_initial = imake_shared.read_bytes()
    dico_bytes_initial = dico_file.read_bytes()

    # Non-shared module (for WB3)
    mod_arch = fw_dir / "ArchMod.m"
    (mod_arch / "src").mkdir(parents=True)
    (mod_arch / "LocalInterfaces").mkdir(parents=True)
    (mod_arch / "Imakefile.mk").write_text("BUILT_OBJECT_TYPE = ARCHIVE\nLINK_WITH = JS0GROUP\n", encoding="utf-8")

    ctx_wb = ActionContext(wb_ws)
    ctx_wb.refresh(force=True)

    # ── WB1: 标准合法 Workbench 预检生成完整 Plan (schema 2.0) ──
    r_wb1 = inspect_create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB1: inspection succeeds", r_wb1.get("status") == "ok", str(r_wb1))
    check("WB1: error is None", r_wb1.get("error") is None, str(r_wb1))
    plan1 = r_wb1.get("plan", {})
    check("WB1: plan_schema_version is 2.0", plan1.get("plan_schema_version") == "2.0", str(plan1))
    ident1 = plan1.get("workbench_identity", {})
    check("WB1: identity name is DemoWb", ident1.get("name") == "DemoWb", str(ident1))
    check("WB1: identity addin_class is DemoWbAddin", ident1.get("addin_class") == "DemoWbAddin", str(ident1))
    check("WB1: identity module is SharedMod.m", ident1.get("module") == "SharedMod.m", str(ident1))
    check("WB1: identity module_bare_name is SharedMod", ident1.get("module_bare_name") == "SharedMod", str(ident1))

    # 验证 file_creations 内容
    fcreations1 = plan1.get("file_creations", [])
    check("WB1: at least 4 file creations planned", len(fcreations1) >= 4, str(len(fcreations1)))
    h_creation = next((fc for fc in fcreations1 if "DemoWbAddin.h" in fc.get("path", "")), None)
    check("WB1: DemoWbAddin.h creation planned", h_creation is not None)
    if h_creation:
        check("WB1: header declares CATIAfrGeneralWksAddin", "CATIAfrGeneralWksAddin" in h_creation.get("content", ""))
        check("WB1: header declares CreateCommands and CreateToolbars",
              "CreateCommands()" in h_creation.get("content", "") and "CreateToolbars()" in h_creation.get("content", ""))

    cpp_creation = next((fc for fc in fcreations1 if "DemoWbAddin.cpp" in fc.get("path", "")), None)
    check("WB1: DemoWbAddin.cpp creation planned", cpp_creation is not None)
    if cpp_creation:
        check("WB1: cpp implements DataExtension with self class name",
              "CATImplementClass(DemoWbAddin" in cpp_creation.get("content", "") and "DemoWbAddin);" in cpp_creation.get("content", ""))
        check("WB1: cpp has TIE_CATIAfrGeneralWksAddin", "TIE_CATIAfrGeneralWksAddin(DemoWbAddin)" in cpp_creation.get("content", ""))
        check("WB1: cpp creates toolbar starter container", "NewAccess(CATCmdContainer, pToolbarStarter" in cpp_creation.get("content", ""))

    # 验证零磁盘写入副作用
    check("WB1: disk has no DemoWbAddin.h", not (mod_shared / "LocalInterfaces" / "DemoWbAddin.h").exists())
    check("WB1: disk has no DemoWbAddin.cpp", not (src_shared / "DemoWbAddin.cpp").exists())

    # ── WB2: 已存在同名冲突与非法标识符硬拦截 ──
    # 2a: 非法标识符
    r_wb2a = inspect_create_workbench(ctx_wb, "123BadWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB2a: invalid identifier rejected as error", r_wb2a.get("status") == "error", str(r_wb2a))
    check("WB2a: error mentions invalid C++ identifier", "invalid c++ identifier" in r_wb2a.get("error", "").lower(), r_wb2a.get("error", ""))
    check("WB2a: plan is None", r_wb2a.get("plan") is None)

    # 2b: 磁盘拟创建目标文件已存在冲突
    test_h_collision = mod_shared / "LocalInterfaces" / "DemoWbAddin.h"
    test_h_collision.write_text("// existing collision", encoding="utf-8")
    r_wb2b = inspect_create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB2b: target file collision rejected as error", r_wb2b.get("status") == "error", str(r_wb2b))
    check("WB2b: error mentions target file already exists", "already exists" in r_wb2b.get("error", "").lower(), r_wb2b.get("error", ""))
    test_h_collision.unlink()

    # ── WB3: 非 SHARED LIBRARY 模块类型硬拦截 ──
    r_wb3 = inspect_create_workbench(ctx_wb, "ArchWb", framework="TestFW.edu", module="ArchMod.m")
    check("WB3: non-shared library rejected as error", r_wb3.get("status") == "error", str(r_wb3))
    check("WB3: error mentions expected 'SHARED LIBRARY'", "expected 'shared library'" in r_wb3.get("error", "").lower(), r_wb3.get("error", ""))
    check("WB3: plan is None", r_wb3.get("plan") is None)

    # ── WB4: 损坏或不可解析的 IdentityCard.xml 硬拦截 ──
    ic_xml.write_text("<eduFramework><broken_xml_no_close>", encoding="utf-8")
    r_wb4 = inspect_create_workbench(ctx_wb, "XmlWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB4: corrupted xml rejected as error", r_wb4.get("status") == "error", str(r_wb4))
    check("WB4: error mentions malformed or corrupted", "malformed or corrupted" in r_wb4.get("error", "").lower(), r_wb4.get("error", ""))
    check("WB4: plan is None", r_wb4.get("plan") is None)
    ic_xml.write_text(ic_content_valid, encoding="utf-8")

    # ── WB5: 缺失或不可解析的 Imakefile.mk 硬拦截 ──
    imake_shared.write_text("SOME_VAR = 123\n# No BUILT_OBJECT_TYPE\n", encoding="utf-8")
    r_wb5 = inspect_create_workbench(ctx_wb, "ImkFailWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB5: missing BUILT_OBJECT_TYPE rejected as error", r_wb5.get("status") == "error", str(r_wb5))
    check("WB5: error mentions missing BUILT_OBJECT_TYPE", "missing built_object_type" in r_wb5.get("error", "").lower(), r_wb5.get("error", ""))
    imake_shared.write_text(imake_shared_content, encoding="utf-8")

    # ── WB6: DICO 映射冲突硬拦截 ──
    dico_file.write_text("ConflictWbAddin  CATIAfrGeneralWksAddin  libSharedMod\n", encoding="utf-8")
    r_wb6 = inspect_create_workbench(ctx_wb, "ConflictWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB6: dico mapping collision rejected as error", r_wb6.get("status") == "error", str(r_wb6))
    check("WB6: error mentions dictionary mapping already exists", "already exists" in r_wb6.get("error", "").lower(), r_wb6.get("error", ""))
    check("WB6: plan is None", r_wb6.get("plan") is None)
    dico_file.write_text(dico_content_valid, encoding="utf-8")

    # ── WB7: 依赖注入只读 Plan 验证 ──
    dep_audit = plan1.get("dependencies_audit", {})
    check("WB7: missing prerequisite ApplicationFrame detected", dep_audit.get("missing_prereqs") == ["ApplicationFrame"], str(dep_audit))
    check("WB7: missing library CATApplicationFrame detected", dep_audit.get("missing_libs") == ["CATApplicationFrame"], str(dep_audit))

    patches1 = plan1.get("patches", [])
    ic_patch = next((p for p in patches1 if p.get("kind") == "identitycard"), None)
    check("WB7: IdentityCard patch planned", ic_patch is not None)
    if ic_patch:
        check("WB7: ic patch injects ApplicationFrame prerequisite",
              'prerequisite name="ApplicationFrame"' in ic_patch.get("new_content", ""))
        import xml.etree.ElementTree as ET
        parsed_patched_xml = ET.fromstring(ic_patch.get("new_content", ""))
        check("WB7: patched XML parses cleanly", parsed_patched_xml is not None)

    imake_patch = next((p for p in patches1 if p.get("kind") == "imakefile"), None)
    check("WB7: Imakefile patch planned", imake_patch is not None)
    if imake_patch:
        check("WB7: imake patch injects CATApplicationFrame library",
              "CATApplicationFrame" in imake_patch.get("new_content", ""))

    dico_patch = next((p for p in patches1 if p.get("kind") == "dictionary"), None)
    check("WB7: dictionary patch planned", dico_patch is not None)
    if dico_patch:
        check("WB7: dico patch adds DemoWbAddin CATIAfrGeneralWksAddin libSharedMod",
              "DemoWbAddin  CATIAfrGeneralWksAddin  libSharedMod" in dico_patch.get("new_content", ""))

    # 磁盘字节级零改变
    check("WB7: disk IdentityCard.xml content unchanged", ic_xml.read_text(encoding="utf-8") == ic_content_valid)
    check("WB7: disk Imakefile.mk content unchanged", imake_shared.read_text(encoding="utf-8") == imake_shared_content)
    check("WB7: disk TestFW.dico content unchanged", dico_file.read_text(encoding="utf-8") == dico_content_valid)

    # ── WB8: 预检失败与成功时调用者 ChangeSet 零变更 ──
    caller_cs_fail = ChangeSet(action="caller_test", description="caller fail test")
    inspect_create_workbench(ctx_wb, "123BadWb", framework="TestFW.edu", module="SharedMod.m", cs=caller_cs_fail)
    check("WB8: caller CS created is empty on failure", caller_cs_fail.created == {})
    check("WB8: caller CS modified is empty on failure", caller_cs_fail.modified == {})
    check("WB8: caller CS deleted is empty on failure", caller_cs_fail.deleted == [])

    caller_cs_succ = ChangeSet(action="caller_test", description="caller success test")
    inspect_create_workbench(ctx_wb, "SuccessWb", framework="TestFW.edu", module="SharedMod.m", cs=caller_cs_succ)
    check("WB8: caller CS created is empty on success", caller_cs_succ.created == {})
    check("WB8: caller CS modified is empty on success", caller_cs_succ.modified == {})
    check("WB8: caller CS deleted is empty on success", caller_cs_succ.deleted == [])

    # ── W-1-B: Workbench Create Physical Execution & ChangeSet Dual Transaction (create_workbench) ──
    from actions import create_workbench

    # ── WB9: Pending 状态纯内存暂存与零物理变更 ──
    r_wb9 = create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB9: create_workbench succeeds with pending ChangeSet", r_wb9.get("status") == "pending", str(r_wb9))
    cs9 = ChangeSet.from_dict(r_wb9.get("changeset", {}))
    check("WB9: ChangeSet action is create_workbench", cs9 is not None and cs9.action == "create_workbench")
    check("WB9: ChangeSet has 5 created files", len(cs9.created) == 5, str(list(cs9.created.keys())))
    check("WB9: ChangeSet has 3 modified files", len(cs9.modified) == 3, str(list(cs9.modified.keys())))
    check("WB9: disk DemoWbAddin.h not yet created", not (mod_shared / "LocalInterfaces" / "DemoWbAddin.h").exists())
    check("WB9: disk IdentityCard.xml still unchanged", ic_xml.read_text(encoding="utf-8") == ic_content_valid)

    # ── WB10: apply() 端到端物理落地与语法/格式校验 ──
    res_apply9 = cs9.apply(workspace_root=wb_ws)
    check("WB10: apply succeeds", res_apply9.get("status") == "applied", str(res_apply9))
    addin_h_file = mod_shared / "LocalInterfaces" / "DemoWbAddin.h"
    addin_cpp_file = mod_shared / "src" / "DemoWbAddin.cpp"
    nls_en_file = fw_dir / "CNext" / "resources" / "msgcatalog" / "DemoWbAddin.CATNls"
    nls_zh_file = fw_dir / "CNext" / "resources" / "msgcatalog" / "Simplified_Chinese" / "DemoWbAddin.CATNls"
    rsc_file = fw_dir / "CNext" / "resources" / "msgcatalog" / "DemoWbAddin.CATRsc"

    check("WB10: DemoWbAddin.h physically created", addin_h_file.is_file())
    check("WB10: DemoWbAddin.cpp physically created", addin_cpp_file.is_file())
    check("WB10: DemoWbAddin.CATNls EN physically created", nls_en_file.is_file())
    check("WB10: DemoWbAddin.CATNls ZH physically created", nls_zh_file.is_file())
    check("WB10: DemoWbAddin.CATRsc physically created", rsc_file.is_file())
    check("WB10: dico contains DemoWbAddin mapping", "DemoWbAddin  CATIAfrGeneralWksAddin  libSharedMod" in dico_file.read_text(encoding="utf-8"))
    check("WB10: IdentityCard.xml contains ApplicationFrame prerequisite", "ApplicationFrame" in ic_xml.read_text(encoding="utf-8"))
    check("WB10: Imakefile.mk contains CATApplicationFrame in LINK_WITH", "CATApplicationFrame" in imake_shared.read_text(encoding="utf-8"))

    # ── WB11: 工作区分析器发现与元数据绑定闭环 ──
    ctx_wb.refresh(force=True)
    wb_snap = ctx_wb.snapshot
    refreshed_fw = wb_snap.get_framework("TestFW.edu")
    check("WB11: framework has discovered workbenches", len(refreshed_fw.workbenches) >= 1)
    discovered_wb = next((w for w in refreshed_fw.workbenches if w.name == "DemoWb"), None)
    check("WB11: DemoWb discovered by analyzer", discovered_wb is not None)
    if discovered_wb:
        check("WB11: DemoWb has matching addin source", discovered_wb.addin_source is not None and discovered_wb.addin_source.name == "DemoWbAddin.cpp")

    # ── WB14: rollback() 物理双向对称还原 ──
    res_rb9 = cs9.rollback()
    check("WB14: rollback succeeds", res_rb9.get("status") == "rolled_back", str(res_rb9))
    check("WB14: DemoWbAddin.h deleted on disk", not addin_h_file.exists())
    check("WB14: DemoWbAddin.cpp deleted on disk", not addin_cpp_file.exists())
    check("WB14: DemoWbAddin.CATNls EN deleted on disk", not nls_en_file.exists())
    check("WB14: DemoWbAddin.CATNls ZH deleted on disk", not nls_zh_file.exists())
    check("WB14: DemoWbAddin.CATRsc deleted on disk", not rsc_file.exists())
    check("WB14: IdentityCard.xml raw bytes restored 100%", ic_xml.read_bytes() == ic_bytes_initial)
    check("WB14: Imakefile.mk raw bytes restored 100%", imake_shared.read_bytes() == imake_bytes_initial)
    check("WB14: TestFW.dico raw bytes restored 100%", dico_file.read_bytes() == dico_bytes_initial)

    # ── WB16: 回滚后工作区环境洁净再预检验证 ──
    ctx_wb.refresh(force=True)
    r_wb16 = inspect_create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m")
    check("WB16: inspect succeeds after rollback", r_wb16.get("status") == "ok", str(r_wb16))
    plan16 = r_wb16.get("plan")
    check("WB16: plan generated cleanly after rollback", plan16 is not None)

    # ── WB12: 并发修改防篡改硬拦截 ──
    ic_xml.write_text(ic_content_valid + "<!-- concurrent modification -->\n", encoding="utf-8")
    r_wb12 = create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m", plan=plan16)
    check("WB12: concurrent tampering detected and rejected", r_wb12.get("status") == "error", str(r_wb12))
    err12 = r_wb12.get("message") or r_wb12.get("error") or ""
    check("WB12: error message mentions concurrent modification", "concurrent modification" in err12.lower(), str(r_wb12))
    check("WB12: no files created on disk", not addin_h_file.exists())
    # 恢复 IdentityCard.xml 原始内容
    ic_xml.write_bytes(ic_bytes_initial)

    # ── WB13: Plan 身份篡改、版本异常与突现文件硬拦截 ──
    # 13a: 版本异常
    bad_plan_ver = dict(plan16)
    bad_plan_ver["plan_schema_version"] = "1.0"
    r_wb13a = create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m", plan=bad_plan_ver)
    check("WB13a: incompatible plan schema rejected", r_wb13a.get("status") == "error", str(r_wb13a))

    # 13b: 身份不匹配
    bad_plan_id = dict(plan16)
    bad_plan_id["workbench_identity"] = dict(plan16["workbench_identity"], name="MismatchWb")
    r_wb13b = create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m", plan=bad_plan_id)
    check("WB13b: identity mismatch rejected", r_wb13b.get("status") == "error", str(r_wb13b))

    # 13c: 突现文件硬拦截（预检后磁盘突然出现同名文件）
    addin_h_file.write_text("// sudden collision before create_workbench", encoding="utf-8")
    r_wb13c = create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m", plan=plan16)
    check("WB13c: sudden file collision rejected", r_wb13c.get("status") == "error", str(r_wb13c))
    err13c = r_wb13c.get("message") or r_wb13c.get("error") or ""
    check("WB13c: error mentions already exists on disk", "already exists on disk" in err13c.lower(), str(r_wb13c))
    addin_h_file.unlink()

    # ── WB15: 外部 ChangeSet 编排兼容 ──
    ext_cs = ChangeSet(action="composite_workflow", description="external caller workflow")
    ext_file = wb_ws / "ExternalUserFile.txt"
    ext_cs.add_create(ext_file, "external user file content")
    r_wb15 = create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m", plan=plan16, cs=ext_cs)
    check("WB15: create_workbench with caller cs succeeds", r_wb15.get("status") == "pending", str(r_wb15))
    cs15 = ChangeSet.from_dict(r_wb15.get("changeset", {}))
    check("WB15: caller file retained in staged ChangeSet", str(ext_file) in cs15.created)
    check("WB15: addin header staged in caller ChangeSet", str(addin_h_file) in cs15.created)
    check("WB15: metadata merged with workbench info", cs15.metadata.get("workbench") == "DemoWb")

    # ── WB17: 中途写入失败自动恢复与原子性回滚保证 ──
    fail_cs = ChangeSet(action="create_workbench", description="partial failure recovery test")
    will_be_reverted = mod_shared / "LocalInterfaces" / "TempNormalFile.h"
    fail_cs.add_create(will_be_reverted, "normal content to be reverted")

    # 构造一个因为父路径是文件而导致 mkdir/write 必崩的非法路径
    blocker_file = mod_shared / "LocalInterfaces" / "blocker_regular_file"
    blocker_file.write_text("i am a regular file, not a directory", encoding="utf-8")
    unreachable_path = blocker_file / "unreachable_sub_file.h"
    fail_cs.add_create(unreachable_path, "unreachable content")

    res_fail17 = fail_cs.apply(workspace_root=wb_ws)
    check("WB17: apply fails on invalid path", res_fail17.get("status") == "failed", str(res_fail17))
    check("WB17: partial write is rolled back and normal file removed", not will_be_reverted.exists())
    blocker_file.unlink()

    # ── WB18: 外部 ChangeSet 冲突隔离 ──
    conflict_cs = ChangeSet(action="caller_cs", description="caller with conflicting staged create")
    conflict_cs.add_create(addin_h_file, "conflicting different addin header")
    r_wb18 = create_workbench(ctx_wb, "DemoWb", framework="TestFW.edu", module="SharedMod.m", plan=plan16, cs=conflict_cs)
    check("WB18: caller ChangeSet conflict detected and rejected", r_wb18.get("status") == "error", str(r_wb18))
    err18 = r_wb18.get("message") or r_wb18.get("error") or ""
    check("WB18: error mentions conflict", "conflict on" in err18.lower(), str(r_wb18))

    # ── W-1-C: Workbench B28 Runtime Build & Resource Closure (WB19～WB24) ──
    # ── WB19: generate_icon=True 规划并暂存 22x22 官方 BMP 图标 ──
    r_wb19 = create_workbench(
        ctx_wb, "IconWb", framework="TestFW.edu", module="SharedMod.m", generate_icon=True
    )
    check("WB19: create_workbench with generate_icon succeeds", r_wb19.get("status") == "pending", str(r_wb19))
    cs19 = ChangeSet.from_dict(r_wb19.get("changeset", {}))
    icon_target_path = fw_dir / "CNext" / "resources" / "graphic" / "icons" / "normal" / "I_IconWb.bmp"
    check("WB19: icon path staged in created list", str(icon_target_path) in cs19.created)
    check("WB19: icon content marked as [BINARY]", cs19.created.get(str(icon_target_path)) == "[BINARY]")
    check("WB19: icon binary payload retained in ChangeSet", str(icon_target_path) in cs19._binary)
    icon_data = cs19._binary.get(str(icon_target_path), b"")
    check("WB19: icon binary has non-trivial size", len(icon_data) > 100, f"size={len(icon_data)}")

    # ── WB20: apply() 落地 22x22 格式验证 ──
    res_apply19 = cs19.apply(workspace_root=wb_ws)
    check("WB20: apply with icon succeeds", res_apply19.get("status") == "applied", str(res_apply19))
    check("WB20: icon physically exists on disk", icon_target_path.is_file())
    import struct
    bmp_bytes = icon_target_path.read_bytes()
    w, h = struct.unpack("<ii", bmp_bytes[18:26])
    check("WB20: icon dimensions are 22x22", w == 22 and h == 22, f"w={w}, h={h}")

    # ── WB21: 工作台编译命令链生成与依赖配置校验（构建准备前置审计） ──
    from env import CAAEnvironment
    test_env = CAAEnvironment()
    test_env.initialize()
    has_mkinit = bool(test_env.config.get("CATIA_INSTALL")) and (
        Path(test_env.config.get("CATIA_INSTALL")) / "win_b64" / "code" / "command" / "mkinit.bat"
    ).exists()
    if has_mkinit:
        cmd, display = test_env.build_time_command(wb_ws, "-u")
        test_env.cleanup_build_bat()
        check("WB21: build_time_command generates non-empty command", len(cmd) > 0)
        check("WB21: display chain includes tck_profile", "tck_profile" in display)
        check("WB21: display chain includes mkmk", "mkmk" in display.lower())
    else:
        check("WB21: build command skipped in mock env", True)

    imake_now = imake_shared.read_text(encoding="utf-8")
    ic_now = ic_xml.read_text(encoding="utf-8")
    check("WB21: Imakefile contains CATApplicationFrame", "CATApplicationFrame" in imake_now)
    check("WB21: IdentityCard contains ApplicationFrame", "ApplicationFrame" in ic_now)

    # ── WB22: 运行时资源视图同步（独立派生产物复制测试） ──
    from icon_provider import copy_icons_to_runtime
    runtime_icon_dir = wb_ws / "win_b64" / "resources" / "graphic" / "icons" / "normal"
    copy_icons_to_runtime(wb_ws)
    synced_icon = runtime_icon_dir / "I_IconWb.bmp"
    check("WB22: icon synced to win_b64 runtime view", synced_icon.is_file())
    if synced_icon.is_file():
        check("WB22: synced icon bytes match source", synced_icon.read_bytes() == bmp_bytes)

    # ── WB23: 包含二进制图标的 100% 对称回滚验证 ──
    res_rb19 = cs19.rollback()
    check("WB23: rollback succeeds", res_rb19.get("status") == "rolled_back", str(res_rb19))
    check("WB23: icon physically deleted on disk", not icon_target_path.exists())
    addin_icon_h = mod_shared / "LocalInterfaces" / "IconWbAddin.h"
    check("WB23: addin header deleted on disk", not addin_icon_h.exists())
    check("WB23: TestFW.dico restored 100%", dico_file.read_bytes() == dico_bytes_initial)
    check("WB23: Imakefile.mk restored 100%", imake_shared.read_bytes() == imake_bytes_initial)
    check("WB23: IdentityCard.xml restored 100%", ic_xml.read_bytes() == ic_bytes_initial)

    # ── WB24: CATIA B28 安装环境与 win_b64 架构配置静态探测 ──
    has_b28 = bool(test_env.config.get("CATIA_INSTALL"))
    check("WB24: B28 installation detected", has_b28, str(test_env.config.get("CATIA_INSTALL")))
    arch = test_env.get_architecture() if hasattr(test_env, "get_architecture") else "win_b64"
    check("WB24: architecture is win_b64", arch == "win_b64", arch)

    # ── WB25: 方案 A 严格拦截已有同名图标（防止静默覆盖与回滚误删） ──
    icons_normal_dir = fw_dir / "CNext" / "resources" / "graphic" / "icons" / "normal"
    icons_normal_dir.mkdir(parents=True, exist_ok=True)
    existing_icon_path = icons_normal_dir / "I_ExistingIconWb.bmp"
    orig_icon_payload = b"BM_FAKE_EXISTING_BMP_DATA_123456789"
    existing_icon_path.write_bytes(orig_icon_payload)

    ctx_wb.refresh(force=True)
    r_inspect_coll = inspect_create_workbench(
        ctx_wb, "ExistingIconWb", framework="TestFW.edu", module="SharedMod.m", generate_icon=True
    )
    check("WB25: inspect rejects existing icon collision", r_inspect_coll.get("status") == "error", str(r_inspect_coll))
    err_coll = r_inspect_coll.get("error") or ""
    check("WB25: inspect error mentions icon already exists", "already exists on disk" in err_coll.lower(), err_coll)

    # 构造跳过 inspect 直接调用 create_workbench 场景，验证执行期 Gate 3 仍然硬拦截
    mock_plan_coll = {
        "plan_schema_version": "2.0",
        "workbench_identity": {
            "name": "ExistingIconWb",
            "addin_class": "ExistingIconWbAddin",
            "framework": "TestFW.edu",
            "module": "SharedMod.m",
            "module_bare_name": "SharedMod",
        },
        "file_creations": [
            {"path": str(existing_icon_path), "kind": "icon_binary", "content": "[BINARY]", "binary_b64": "QUJD"},
        ],
        "patches": [],
        "source_snapshots": [],
        "dependencies_audit": {},
    }
    r_create_coll = create_workbench(
        ctx_wb, "ExistingIconWb", framework="TestFW.edu", module="SharedMod.m", plan=mock_plan_coll
    )
    check("WB25: create Gate 3 rejects existing icon collision", r_create_coll.get("status") == "error", str(r_create_coll))
    check("WB25: existing icon untouched on disk", existing_icon_path.read_bytes() == orig_icon_payload)
    existing_icon_path.unlink()

    # ── WB26: Runtime View 事务边界确证（派生缓存独立于 ChangeSet 回滚） ──
    # 验证 synced_icon 存在于 win_b64，未被源码级 ChangeSet 误认并删除（符合派生可重建构建缓存定义）
    check("WB26: win_b64 runtime artifact survives source rollback as derived cache", synced_icon.exists())

    # ── WB27: 运行时字典同步排除 .caa_backups 等隐藏备份（防止有效条目被旧备份静默覆盖） ──
    from build import _copy_dictionaries_to_runtime
    dico_backup_dir = wb_ws / ".caa_backups" / "20260101_000000" / "modified" / "TestFW.edu" / "CNext" / "code" / "dictionary"
    dico_backup_dir.mkdir(parents=True, exist_ok=True)
    fake_stale_dico = dico_backup_dir / "TestFW.dico"
    fake_stale_dico.write_text("// STALE_BACKUP_EMPTY\n", encoding="utf-8")

    real_fw_dico = fw_dir / "CNext" / "code" / "dictionary" / "TestFW.dico"
    real_fw_dico.parent.mkdir(parents=True, exist_ok=True)
    valid_dico_content = "RealValidAddin  CATIAfrGeneralWksAddin  libSharedMod\n"
    real_fw_dico.write_text(valid_dico_content, encoding="utf-8")

    _copy_dictionaries_to_runtime(wb_ws)
    rv_dico_path = wb_ws / "win_b64" / "code" / "dictionary" / "TestFW.dico"
    check("WB27: runtime dictionary exists after sync", rv_dico_path.is_file())
    rv_dico_content = rv_dico_path.read_text(encoding="utf-8") if rv_dico_path.is_file() else ""
    check("WB27: runtime dictionary retains valid content without stale backup override", "RealValidAddin" in rv_dico_content and "STALE_BACKUP" not in rv_dico_content, rv_dico_content)

    # ── W-2-A: Workbench Delete Inspection & Deterministic Plan (inspect_delete_workbench) ──
    from actions import inspect_delete_workbench, verify_workbench_delete_plan, delete_workbench

    # 为 DW1～DW10 构造受控的标准待删除工作台 DelWb
    del_wb_h = mod_shared / "LocalInterfaces" / "DelWbAddin.h"
    del_wb_cpp = mod_shared / "src" / "DelWbAddin.cpp"
    del_wb_nls = fw_dir / "CNext" / "resources" / "msgcatalog" / "DelWbAddin.CATNls"
    del_wb_nls_zh = fw_dir / "CNext" / "resources" / "msgcatalog" / "Simplified_Chinese" / "DelWbAddin.CATNls"
    del_wb_rsc = fw_dir / "CNext" / "resources" / "msgcatalog" / "DelWbAddin.CATRsc"
    del_wb_bmp = fw_dir / "CNext" / "resources" / "graphic" / "icons" / "normal" / "I_DelWb.bmp"

    del_wb_h.write_text(
        '#ifndef DelWbAddin_H\n#define DelWbAddin_H\n#include "CATBaseUnknown.h"\n'
        'class DelWbAddin : public CATBaseUnknown {\n  CATDeclareClass;\npublic:\n'
        '  DelWbAddin();\n  virtual ~DelWbAddin();\n  void CreateCommands();\n  CATCmdContainer* CreateToolbars();\n};\n#endif\n',
        encoding="utf-8"
    )
    del_wb_cpp.write_text(
        '#include "DelWbAddin.h"\n#include "CATCreateWorkshop.h"\n'
        'CATImplementClass(DelWbAddin, DataExtension, CATBaseUnknown, CATnull);\n'
        '#include "TIE_CATIAfrGeneralWksAddin.h"\nTIE_CATIAfrGeneralWksAddin(DelWbAddin);\n'
        'DelWbAddin::DelWbAddin() {}\nDelWbAddin::~DelWbAddin() {}\n'
        'void DelWbAddin::CreateCommands() {\n'
        '  new SharedCmd1Header("SharedCmd1Hdr", "SharedMod", "SharedCmd1", (void *)NULL);\n'
        '  new ExclusiveCmdHeader("ExclusiveCmdHdr", "SharedMod", "ExclusiveCmd", (void *)NULL);\n'
        '}\n'
        'CATCmdContainer* DelWbAddin::CreateToolbars() {\n'
        '  NewAccess(CATCmdContainer, pTlb, DelWbTlb);\n'
        '  NewAccess(CATCmdStarter, pStr1, Str1);\n'
        '  SetAccessCommand(pStr1, "SharedCmd1Hdr");\n'
        '  SetAccessChild(pTlb, pStr1);\n'
        '  AddToolbarView(pTlb, 1, Top);\n'
        '  return pTlb;\n'
        '}\n',
        encoding="utf-8"
    )
    del_wb_nls.parent.mkdir(parents=True, exist_ok=True)
    del_wb_nls.write_text("DelWbAddin.Title = \"Del Workbench\";\n", encoding="utf-8")
    del_wb_nls_zh.parent.mkdir(parents=True, exist_ok=True)
    del_wb_nls_zh.write_text("DelWbAddin.Title = \"删除工作台\";\n", encoding="utf-8")
    del_wb_rsc.write_text("DelWbAddin.Icon.Normal = \"I_DelWb\";\n", encoding="utf-8")
    del_wb_bmp.parent.mkdir(parents=True, exist_ok=True)
    del_wb_bmp.write_bytes(b"BM_FAKE_DEL_WB_BMP_PAYLOAD_22X22")

    # 创建共存的 OtherWb 以验证跨工作台挂载命令识别 (DW7)
    other_wb_h = mod_shared / "LocalInterfaces" / "OtherWbAddin.h"
    other_wb_cpp = mod_shared / "src" / "OtherWbAddin.cpp"
    other_wb_h.write_text('#ifndef OtherWbAddin_H\n#define OtherWbAddin_H\n#endif\n', encoding="utf-8")
    other_wb_cpp.write_text(
        '#include "OtherWbAddin.h"\nCATImplementClass(OtherWbAddin, DataExtension, CATBaseUnknown, CATnull);\n'
        '#include "TIE_CATIAfrGeneralWksAddin.h"\nTIE_CATIAfrGeneralWksAddin(OtherWbAddin);\n'
        'void OtherWbAddin::CreateCommands() {\n'
        '  new SharedCmd1Header("SharedCmd1Hdr", "SharedMod", "SharedCmd1", (void *)NULL);\n'
        '}\n'
        'CATCmdContainer* OtherWbAddin::CreateToolbars() { return (CATCmdContainer*)0; }\n',
        encoding="utf-8"
    )

    dico_file.write_text(
        "DelWbAddin  CATIAfrGeneralWksAddin  libSharedMod\n"
        "OtherWbAddin  CATIAfrGeneralWksAddin  libSharedMod\n",
        encoding="utf-8"
    )

    ctx_wb.refresh(force=True)

    # ── DW1: Workbench 不存在时拒绝 ──
    r_dw1 = inspect_delete_workbench(ctx_wb, "NonExistentWb", framework="TestFW.edu")
    check("DW1: reject non-existent workbench", r_dw1.get("status") == "error", str(r_dw1))
    check("DW1: error message clarifies not found", "not found" in r_dw1.get("error", "").lower(), str(r_dw1))

    # ── DW2: Addin / Workbench 身份不匹配时拒绝 ──
    r_dw2 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", module="WrongMod.m")
    check("DW2: reject module mismatch", r_dw2.get("status") == "error", str(r_dw2))
    check("DW2: error specifies wrong module", "not 'WrongMod.m'" in r_dw2.get("error", ""), str(r_dw2))

    # ── DW3: 宿主模块文件边界防御 (真实调用 Gate 2) ──
    wb_target_obj = None
    for f in ctx_wb.snapshot.frameworks:
        for w in f.workbenches:
            if w.name.lower() == "delwb":
                wb_target_obj = w
                break
    check("DW3: target workbench object found", wb_target_obj is not None)
    orig_addin_source = wb_target_obj.addin_source
    wb_target_obj.addin_source = wb_ws / "EscapeFile.cpp"
    r_dw3 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    check("DW3: path traversal rejected with error", r_dw3.get("status") == "error", str(r_dw3))
    check("DW3: error message identifies path traversal", "traversal" in r_dw3.get("error", "").lower() or "out-of-boundary" in r_dw3.get("error", "").lower(), str(r_dw3.get("error")))
    check("DW3: plan is None on traversal rejection", r_dw3.get("plan") is None)
    wb_target_obj.addin_source = orig_addin_source

    # ── DW4: DICO 映射不存在时拒绝 ──
    dico_backup_dw = dico_file.read_text(encoding="utf-8")
    dico_file.write_text("OtherWbAddin  CATIAfrGeneralWksAddin  libSharedMod\n", encoding="utf-8")
    r_dw4 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    check("DW4: reject missing dico entry", r_dw4.get("status") == "error", str(r_dw4))
    check("DW4: error specifies dico entry missing", "not found" in r_dw4.get("error", "").lower(), str(r_dw4))
    dico_file.write_text(dico_backup_dw, encoding="utf-8")

    # ── DW5: DICO 多重模糊匹配时拒绝 ──
    dico_file.write_text(
        "DelWbAddin  CATIAfrGeneralWksAddin  libSharedMod\n"
        "DelWbAddin  CATIAfrGeneralWksAddin  libSharedMod\n",
        encoding="utf-8"
    )
    r_dw5 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    check("DW5: reject multiple ambiguous dico entries", r_dw5.get("status") == "error", str(r_dw5))
    check("DW5: error specifies multiple ambiguous", "multiple ambiguous" in r_dw5.get("error", "").lower(), str(r_dw5))
    dico_file.write_text(dico_backup_dw, encoding="utf-8")

    # ── DW6: 图标被多个组件共享时禁止删除 (标记 preserve) ──
    shared_rsc_file = fw_dir / "CNext" / "resources" / "msgcatalog" / "OtherComponent.CATRsc"
    shared_rsc_file.write_text('OtherComponent.Icon.Normal = "I_DelWb";\n', encoding="utf-8")
    r_dw6 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    check("DW6: inspection succeeds with shared icon", r_dw6.get("status") == "ok", str(r_dw6))
    plan6 = r_dw6.get("plan", {})
    del_paths_6 = [fd["path"] for fd in plan6.get("file_deletions", [])]
    check("DW6: shared icon NOT in file_deletions", not any("I_DelWb.bmp" in p for p in del_paths_6), str(del_paths_6))
    pres_paths_6 = [pr["path"] for pr in plan6.get("preserved_resources", [])]
    check("DW6: shared icon is in preserved_resources", any("I_DelWb.bmp" in p for p in pres_paths_6), str(pres_paths_6))
    check("DW6: warning issued for preserved shared icon", any("referenced by other components" in w for w in plan6.get("warnings", [])))
    shared_rsc_file.unlink()

    # ── DW7: Command 被多个 Workbench 引用时仅允许 DETACH_ONLY ──
    r_dw7 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    check("DW7: inspection succeeds", r_dw7.get("status") == "ok", str(r_dw7))
    plan7 = r_dw7.get("plan", {})
    cmd_rels_7 = plan7.get("command_relations", [])
    shared_cmd_rel = next((c for c in cmd_rels_7 if c.get("header_id") == "SharedCmd1Hdr"), None)
    check("DW7: shared command identified", shared_cmd_rel is not None, str(cmd_rels_7))
    if shared_cmd_rel:
        check("DW7: external_references is KNOWN_STATIC_REFERENCES_DETECTED", shared_cmd_rel.get("external_references") == "KNOWN_STATIC_REFERENCES_DETECTED")
        check("DW7: recommended_action is DETACH_ONLY", shared_cmd_rel.get("recommended_action") == "DETACH_ONLY")
        check("DW7: ownership is UNKNOWN", shared_cmd_rel.get("ownership") == "UNKNOWN")
    # 验证独占/未证实命令同样保持 DETACH_ONLY 与 UNKNOWN 所有权
    excl_cmd_rel = next((c for c in cmd_rels_7 if c.get("header_id") == "ExclusiveCmdHdr"), None)
    check("DW7: exclusive command identified", excl_cmd_rel is not None)
    if excl_cmd_rel:
        check("DW7: exclusive recommended_action is also DETACH_ONLY", excl_cmd_rel.get("recommended_action") == "DETACH_ONLY")
        check("DW7: exclusive ownership is UNKNOWN", excl_cmd_rel.get("ownership") == "UNKNOWN")
        check("DW7: exclusive external_references is EXTERNAL_REFERENCE_COVERAGE_INCOMPLETE", excl_cmd_rel.get("external_references") == "EXTERNAL_REFERENCE_COVERAGE_INCOMPLETE")

    # ── DW8: 外部引用不确定时进入 BLOCKED (禁止级联删除命令) ──
    r_dw8 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", cascade_commands=True)
    check("DW8: cascade_commands blocked", r_dw8.get("status") == "blocked", str(r_dw8))
    check("DW8: error mentions cascade delete commands blocked", "cascade delete commands blocked" in r_dw8.get("error", "").lower(), str(r_dw8))
    check("DW8: plan is None when blocked", r_dw8.get("plan") is None)

    # ── DW9: 源文件或 DICO 被修改后，计划失效校验 ──
    r_dw9 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    plan9 = r_dw9.get("plan", {})
    v_ok, v_err = verify_workbench_delete_plan(plan9)
    check("DW9: clean plan verification succeeds", v_ok, str(v_err))
    # 模拟并发篡改 DICO
    dico_file.write_text(dico_backup_dw + "// concurrent edit\n", encoding="utf-8")
    v_bad, v_bad_err = verify_workbench_delete_plan(plan9)
    check("DW9: tampered dico invalidates plan", not v_bad)
    check("DW9: error specifies modified content or length", "modified" in (v_bad_err or "").lower(), str(v_bad_err))
    dico_file.write_text(dico_backup_dw, encoding="utf-8")

    # ── DW10: 只读审计对磁盘和调用者 ChangeSet 零副作用 ──
    caller_cs_dw10 = ChangeSet(action="caller_cs", description="caller untouched test")
    addin_h_before_b = del_wb_h.read_bytes()
    addin_cpp_before_b = del_wb_cpp.read_bytes()
    dico_before_b = dico_file.read_bytes()

    inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", cs=caller_cs_dw10)
    check("DW10: caller CS created remains empty", len(caller_cs_dw10.created) == 0)
    check("DW10: caller CS modified remains empty", len(caller_cs_dw10.modified) == 0)
    check("DW10: caller CS deleted remains empty", len(caller_cs_dw10.deleted) == 0)
    check("DW10: addin header untouched on disk", del_wb_h.read_bytes() == addin_h_before_b)
    check("DW10: addin cpp untouched on disk", del_wb_cpp.read_bytes() == addin_cpp_before_b)
    check("DW10: dico untouched on disk", dico_file.read_bytes() == dico_before_b)

    # ══════════════════════════════════════════════════════════════════
    # W-2-B: Workbench Physical Atomic Deletion & ChangeSet Transaction
    # DW11 (Pending 内存暂存与零物理变更): delete_workbench returns pending, 0 files deleted/modified
    # DW12 (apply() 物理落地与 DICO 精确更新): Addin files deleted, DICO target line removed, OtherWb line untouched
    # DW13 (rollback() 100% 对称字节还原): Deleted files & modified DICO restored with 100% exact byte match
    # DW14 (共享资源豁免保护): Preserved resources (I_DelWb.bmp) remain untouched across apply()
    # DW15 (挂载命令源码豁免保护): Command source files remain 100% untouched across apply()
    # DW16 (并发篡改与 Plan 失效拦截): Plan with modified file fails Gate 2 with caller CS untouched
    # DW17 (调用方 ChangeSet 冲突隔离): Existing conflict in created/modified rejected before execution
    # DW18 (执行期故障注入与现场复原): Mid-flight error during apply triggers rollback restoring all files
    # DW19 (Plan 完整性摘要与篡改拦截): plan_digest mismatch fails verification and blocks execution
    # DW20 (Plan 内部矛盾拦截): File cannot be scheduled for both deletion and patch in same plan
    # DW21 (路径规范化冲突隔离): Normalized path and case-insensitive conflict detection in caller CS
    # DW22 (重复回滚幂等性验证): Idempotent repeated rollback without secondary damage
    # ══════════════════════════════════════════════════════════════════

    # ── DW11: Pending 内存暂存与零物理变更 ──
    r_dw11 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    check("DW11: status is pending", r_dw11.get("status") == "pending", str(r_dw11))
    cs_dw11 = r_dw11.get("changeset")
    check("DW11: changeset returned", cs_dw11 is not None)
    check("DW11: staged deleted count", len(cs_dw11.deleted) >= 5, str(cs_dw11.deleted))
    check("DW11: staged modified count (dico)", len(cs_dw11.modified) == 1, str(cs_dw11.modified))
    # 验证物理文件此时仍然完好无损（纯内存暂存）
    check("DW11: addin header still on disk", del_wb_h.is_file())
    check("DW11: addin source still on disk", del_wb_cpp.is_file())
    check("DW11: dico file still has original content", dico_file.read_text(encoding="utf-8") == dico_backup_dw)

    # ── DW12: apply() 物理落地与 DICO 精确更新 ──
    apply_res_12 = cs_dw11.apply(workspace_root=wb_ws)
    check("DW12: apply status is applied", apply_res_12.get("status") == "applied", str(apply_res_12))
    check("DW12: addin header deleted on disk", not del_wb_h.exists())
    check("DW12: addin cpp deleted on disk", not del_wb_cpp.exists())
    check("DW12: nls deleted on disk", not del_wb_nls.exists())
    check("DW12: nls_zh deleted on disk", not del_wb_nls_zh.exists())
    check("DW12: rsc deleted on disk", not del_wb_rsc.exists())
    dico_after_12 = dico_file.read_text(encoding="utf-8")
    check("DW12: DelWbAddin removed from dico", "DelWbAddin" not in dico_after_12)
    check("DW12: OtherWbAddin preserved in dico", "OtherWbAddin" in dico_after_12)

    # ── DW13: rollback() 100% 对称字节还原 ──
    rb_res_13 = cs_dw11.rollback()
    check("DW13: rollback status is rolled_back", rb_res_13.get("status") == "rolled_back", str(rb_res_13))
    check("DW13: addin header restored with exact bytes", del_wb_h.is_file() and del_wb_h.read_bytes() == addin_h_before_b)
    check("DW13: addin cpp restored with exact bytes", del_wb_cpp.is_file() and del_wb_cpp.read_bytes() == addin_cpp_before_b)
    check("DW13: dico restored with exact bytes", dico_file.read_bytes() == dico_before_b)

    # ── DW14: 共享资源豁免保护 ──
    # 模拟共享图标 (在 OtherComponent.CATRsc 引用)
    shared_rsc_file = fw_dir / "CNext" / "resources" / "msgcatalog" / "OtherComponent.CATRsc"
    shared_rsc_file.write_text('OtherComponent.Icon.Normal = "I_DelWb";\n', encoding="utf-8")
    del_wb_bmp_before_b = del_wb_bmp.read_bytes()

    r_dw14 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    cs_dw14 = r_dw14.get("changeset")
    check("DW14: shared icon NOT in deleted list", not any(del_wb_bmp.resolve() == p.resolve() for p in cs_dw14.deleted))
    cs_dw14.apply(workspace_root=wb_ws)
    check("DW14: shared icon still exists after apply", del_wb_bmp.is_file())
    check("DW14: shared icon byte unchanged", del_wb_bmp.read_bytes() == del_wb_bmp_before_b)
    cs_dw14.rollback()
    shared_rsc_file.unlink()

    # ── DW15: 挂载命令源码豁免保护 ──
    # 创建模拟的命令文件
    cmd_h = mod_shared / "LocalInterfaces" / "SharedCmd1.h"
    cmd_cpp = mod_shared / "src" / "SharedCmd1.cpp"
    cmd_h.write_text("#ifndef SharedCmd1_H\n#define SharedCmd1_H\n#endif\n", encoding="utf-8")
    cmd_cpp.write_text('#include "SharedCmd1.h"\n', encoding="utf-8")
    cmd_h_b = cmd_h.read_bytes()
    cmd_cpp_b = cmd_cpp.read_bytes()

    r_dw15 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    cs_dw15 = r_dw15.get("changeset")
    check("DW15: command header not in deleted list", not any(cmd_h.resolve() == p.resolve() for p in cs_dw15.deleted))
    check("DW15: command cpp not in deleted list", not any(cmd_cpp.resolve() == p.resolve() for p in cs_dw15.deleted))
    cs_dw15.apply(workspace_root=wb_ws)
    check("DW15: command header untouched on disk", cmd_h.read_bytes() == cmd_h_b)
    check("DW15: command cpp untouched on disk", cmd_cpp.read_bytes() == cmd_cpp_b)
    cs_dw15.rollback()
    cmd_h.unlink()
    cmd_cpp.unlink()

    # ── DW16: 并发篡改与 Plan 失效拦截 ──
    r_plan16 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    plan16 = r_plan16.get("plan")
    # 篡改源文件
    del_wb_h.write_text("// tampered content\n", encoding="utf-8")
    caller_cs_16 = ChangeSet(action="caller_16", description="test tampering")
    r_dw16 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", plan=plan16, cs=caller_cs_16)
    check("DW16: tampered plan rejected", r_dw16.get("status") == "error", str(r_dw16))
    check("DW16: error indicates verification failure", "verification failed" in r_dw16.get("message", "").lower(), r_dw16.get("message"))
    check("DW16: caller CS remains empty on rejection", len(caller_cs_16.deleted) == 0 and len(caller_cs_16.modified) == 0)
    del_wb_h.write_bytes(addin_h_before_b)

    # ── DW17: 调用方 ChangeSet 冲突隔离 ──
    caller_cs_17 = ChangeSet(action="caller_17", description="test conflict isolation")
    # 外部 CS 已经 staged 了对待删文件的修改或创建
    caller_cs_17.add_modify(del_wb_cpp, "// external modification")
    r_dw17 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", cs=caller_cs_17)
    check("DW17: ChangeSet conflict rejected", r_dw17.get("status") == "error", str(r_dw17))
    check("DW17: error specifies conflict", "conflict" in r_dw17.get("message", "").lower(), r_dw17.get("message"))

    # ── DW18: 执行期故障注入与现场复原 ──
    r_dw18 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    cs_dw18 = r_dw18.get("changeset")
    # 注入一个不存在或非法的 patch 来触发 apply 内部异常
    cs_dw18.add_patch(Patch(file=wb_ws / "NonExistentPath" / "BadFile.txt", operation="insert_after", target="NONE", content="FAIL"))
    apply_res_18 = cs_dw18.apply(workspace_root=wb_ws)
    check("DW18: apply fails on injected fault", apply_res_18.get("status") in ("failed", "rejected"), str(apply_res_18))
    # 验证现场文件被完整回滚复原
    check("DW18: addin header still on disk after failure rollback", del_wb_h.read_bytes() == addin_h_before_b)
    check("DW18: addin cpp still on disk after failure rollback", del_wb_cpp.read_bytes() == addin_cpp_before_b)
    check("DW18: dico still on disk after failure rollback", dico_file.read_bytes() == dico_before_b)

    # ── DW19: Plan 完整性摘要与篡改拦截 ──
    r_plan19 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    plan19 = r_plan19.get("plan", {})
    check("DW19: clean plan has plan_digest", bool(plan19.get("plan_digest")))
    tampered_plan19 = dict(plan19)
    tampered_plan19["file_deletions"] = list(plan19["file_deletions"]) + [{"path": str(wb_ws / "Extra.txt"), "kind": "extra", "action": "delete"}]
    v_ok19, v_err19 = verify_workbench_delete_plan(tampered_plan19)
    check("DW19: tampered plan_digest fails verification", not v_ok19)
    check("DW19: error indicates integrity violation", "integrity violation" in (v_err19 or "").lower(), str(v_err19))
    r_dw19 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", plan=tampered_plan19)
    check("DW19: delete_workbench rejects tampered plan", r_dw19.get("status") == "error", str(r_dw19))

    # ── DW20: Plan 内部矛盾拦截 (同一文件同时标记 Delete 与 Patch) ──
    from actions import compute_workbench_delete_plan_digest
    r_plan20 = inspect_delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    plan20 = r_plan20.get("plan", {})
    conflict_plan20 = dict(plan20)
    conflict_plan20["file_deletions"] = list(plan20["file_deletions"]) + [{"path": str(dico_file), "kind": "dico", "action": "delete"}]
    conflict_plan20["plan_digest"] = compute_workbench_delete_plan_digest(conflict_plan20)
    r_dw20 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", plan=conflict_plan20)
    check("DW20: internal delete-patch conflict rejected", r_dw20.get("status") == "error", str(r_dw20))
    check("DW20: error specifies cannot be scheduled for both deletion and patch", "both deletion and patch" in r_dw20.get("message", "").lower(), r_dw20.get("message"))

    # ── DW21: 路径规范化冲突隔离 (跨格式与大小写匹配) ──
    caller_cs_21 = ChangeSet(action="caller_21", description="test normalized conflict")
    weird_path = str(del_wb_cpp).upper().replace("/", "\\")
    caller_cs_21.add_modify(Path(weird_path), "// modified with weird path formatting")
    r_dw21 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu", cs=caller_cs_21)
    check("DW21: normalized path conflict detected", r_dw21.get("status") == "error", str(r_dw21))
    check("DW21: conflict error message reported", "conflict" in r_dw21.get("message", "").lower(), r_dw21.get("message"))

    # ── DW22: 重复回滚幂等性验证 ──
    r_dw22 = delete_workbench(ctx_wb, "DelWb", framework="TestFW.edu")
    cs_dw22 = r_dw22.get("changeset")
    app_res_22 = cs_dw22.apply(workspace_root=wb_ws)
    check("DW22: initial apply succeeds", app_res_22.get("status") == "applied", str(app_res_22))
    check("DW22: addin cpp deleted after apply", not del_wb_cpp.exists())
    rb1 = cs_dw22.rollback()
    check("DW22: first rollback succeeds", rb1.get("status") == "rolled_back" and len(rb1.get("errors", [])) == 0, str(rb1))
    check("DW22: addin cpp restored", del_wb_cpp.read_bytes() == addin_cpp_before_b)
    rb2 = cs_dw22.rollback()
    check("DW22: repeated rollback succeeds without error", rb2.get("status") == "rolled_back" and len(rb2.get("errors", [])) == 0, str(rb2))
    check("DW22: addin cpp still intact after repeated rollback", del_wb_cpp.read_bytes() == addin_cpp_before_b)
    check("DW22: dico still intact after repeated rollback", dico_file.read_bytes() == dico_before_b)

    # ── W-3-A: Workbench Command Detach Inspection & Deterministic Plan (inspect_detach_command) ──
    from actions import (
        inspect_detach_command,
        verify_workbench_detach_plan,
        compute_workbench_detach_plan_digest,
        detach_command,
        _extract_create_commands_scope,
        _extract_create_toolbars_scope,
    )

    # 构造标准 Detach 测试工作台 DetachWb
    detach_wb_dir = mod_shared / "LocalInterfaces"
    detach_src_dir = mod_shared / "src"
    detach_wb_h = detach_wb_dir / "DetachWbAddin.h"
    detach_wb_cpp = detach_src_dir / "DetachWbAddin.cpp"

    detach_wb_h.write_text("""#ifndef DetachWbAddin_H
#define DetachWbAddin_H
#include "CATBaseUnknown.h"
class DetachWbAddin : public CATBaseUnknown {
    CATDeclareClass;
public:
    void CreateCommands();
    CATCmdContainer* CreateToolbars();
};
#endif
""", encoding="utf-8")

    detach_cpp_template = """// DetachWbAddin.cpp
#include "DetachWbAddin.h"
#include "CATCommandHeader.h"
#include "CATCmdContainer.h"
#include "CATCmdStarter.h"

MacDeclareHeader(DetachHeader);

void DetachWbAddin::CreateCommands()
{
    new DetachHeader("CmdSingleHdr", "CmdMod", "CmdSingle", (void*)NULL);
    new DetachHeader("CmdHeadHdr", "CmdMod", "CmdHead", (void*)NULL);
    new DetachHeader("CmdMidHdr", "CmdMod", "CmdMid", (void*)NULL);
    new DetachHeader("CmdTailHdr", "CmdMod", "CmdTail", (void*)NULL);
    new DetachHeader("CmdStandaloneHdr", "CmdMod", "CmdStandalone", (void*)NULL);
}

CATCmdContainer* DetachWbAddin::CreateToolbars()
{
    NewAccess(CATCmdContainer, pTlbSingle, TlbSingle);
    AddToolbarView(pTlbSingle, 1, Top);
    NewAccess(CATCmdStarter, pStarterSingle, SingleStarter);
    SetAccessCommand(pStarterSingle, "CmdSingleHdr");
    SetAccessChild(pTlbSingle, pStarterSingle);

    NewAccess(CATCmdContainer, pTlbMulti, TlbMulti);
    AddToolbarView(pTlbMulti, 1, Top);
    NewAccess(CATCmdStarter, pStarterHead, HeadStarter);
    SetAccessCommand(pStarterHead, "CmdHeadHdr");
    SetAccessChild(pTlbMulti, pStarterHead);

    NewAccess(CATCmdStarter, pStarterMid, MidStarter);
    SetAccessCommand(pStarterMid, "CmdMidHdr");
    SetAccessNext(pStarterHead, pStarterMid);

    NewAccess(CATCmdStarter, pStarterTail, TailStarter);
    SetAccessCommand(pStarterTail, "CmdTailHdr");
    SetAccessNext(pStarterMid, pStarterTail);

    return pTlbSingle;
}
"""
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")

    dico_file.write_text(
        dico_file.read_text(encoding="utf-8") + "DetachWbAddin  CATIAfrGeneralWksAddin  libSharedMod\n",
        encoding="utf-8"
    )
    ctx_wb.refresh(force=True)

    # ── DC1: 目标工作台不存在时拒绝 ──
    r_dc1 = inspect_detach_command(ctx_wb, "NonExistentWb", "CmdSingleHdr")
    check("DC1: reject non-existent workbench", r_dc1.get("status") == "error", str(r_dc1))
    check("DC1: error message clarifies not found", "not found" in r_dc1.get("error", "").lower(), str(r_dc1))
    check("DC1: plan is None", r_dc1.get("plan") is None)

    # ── DC2: 目标 HeaderID 在 CreateCommands 中不存在时拒绝 ──
    r_dc2 = inspect_detach_command(ctx_wb, "DetachWb", "NoSuchHeaderHdr")
    check("DC2: reject missing header registration", r_dc2.get("status") == "error", str(r_dc2))
    check("DC2: error specifies not found in CreateCommands", "not found in createcommands" in r_dc2.get("error", "").lower(), str(r_dc2))
    check("DC2: plan is None", r_dc2.get("plan") is None)

    # ── DC3: Addin.cpp 越界或路径逃逸时拒绝 ──
    wb_detach_obj = None
    for f in ctx_wb.snapshot.frameworks:
        for w in f.workbenches:
            if w.name.lower() == "detachwb":
                wb_detach_obj = w
                break
    check("DC3: target workbench object found", wb_detach_obj is not None)
    orig_detach_src = wb_detach_obj.addin_source
    wb_detach_obj.addin_source = wb_ws / "EscapeDetach.cpp"
    r_dc3 = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC3: path traversal rejected with error", r_dc3.get("status") == "error", str(r_dc3))
    check("DC3: error identifies traversal", "traversal" in r_dc3.get("error", "").lower() or "out-of-boundary" in r_dc3.get("error", "").lower(), str(r_dc3))
    check("DC3: plan is None", r_dc3.get("plan") is None)
    wb_detach_obj.addin_source = orig_detach_src

    # ── DC4: CreateCommands 作用域损坏 (大括号不平衡或语法损坏) 时拒绝 ──
    broken_cpp = detach_cpp_template.replace("void DetachWbAddin::CreateCommands()", "void DetachWbAddin::CreateCommands( broken_syntax")
    detach_wb_cpp.write_text(broken_cpp, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_dc4 = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC4: malformed CreateCommands rejected", r_dc4.get("status") == "error", str(r_dc4))
    check("DC4: error specifies scope extraction failure", "createcommands() scope" in r_dc4.get("error", "").lower(), str(r_dc4))
    check("DC4: plan is None", r_dc4.get("plan") is None)
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # ── DC5: 4 种 Starter 拓扑模式只读识别与缝合计划生成 ──
    # DC5a: remove_only_child
    r_dc5a = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC5a: inspect succeeds", r_dc5a.get("status") == "ok", str(r_dc5a))
    splices_5a = r_dc5a.get("plan", {}).get("toolbar_splices", [])
    check("DC5a: exactly 1 toolbar splice", len(splices_5a) == 1, str(splices_5a))
    check("DC5a: splice_mode is remove_only_child", splices_5a[0].get("splice_mode") == "remove_only_child", str(splices_5a[0]))
    check("DC5a: target starter is pStarterSingle", splices_5a[0].get("starter_var") == "pStarterSingle")
    check("DC5a: prev and next are None", splices_5a[0].get("prev_starter") is None and splices_5a[0].get("next_starter") is None)
    check("DC5a: statements_to_add is empty", len(splices_5a[0].get("statements_to_add", [])) == 0)

    # DC5b: new_child (首节点重织)
    r_dc5b = inspect_detach_command(ctx_wb, "DetachWb", "CmdHeadHdr")
    check("DC5b: inspect succeeds", r_dc5b.get("status") == "ok", str(r_dc5b))
    splices_5b = r_dc5b.get("plan", {}).get("toolbar_splices", [])
    check("DC5b: exactly 1 toolbar splice", len(splices_5b) == 1, str(splices_5b))
    check("DC5b: splice_mode is new_child", splices_5b[0].get("splice_mode") == "new_child", str(splices_5b[0]))
    check("DC5b: target starter is pStarterHead", splices_5b[0].get("starter_var") == "pStarterHead")
    check("DC5b: next starter is pStarterMid", splices_5b[0].get("next_starter") == "pStarterMid")
    check("DC5b: statements_to_add re-wires child", "SetAccessChild(pTlbMulti, pStarterMid);" in splices_5b[0].get("statements_to_add", []))

    # DC5c: relink_next (中间节点接驳)
    r_dc5c = inspect_detach_command(ctx_wb, "DetachWb", "CmdMidHdr")
    check("DC5c: inspect succeeds", r_dc5c.get("status") == "ok", str(r_dc5c))
    splices_5c = r_dc5c.get("plan", {}).get("toolbar_splices", [])
    check("DC5c: exactly 1 toolbar splice", len(splices_5c) == 1, str(splices_5c))
    check("DC5c: splice_mode is relink_next", splices_5c[0].get("splice_mode") == "relink_next", str(splices_5c[0]))
    check("DC5c: prev is pStarterHead and next is pStarterTail", splices_5c[0].get("prev_starter") == "pStarterHead" and splices_5c[0].get("next_starter") == "pStarterTail")
    check("DC5c: statements_to_add relinks chain", "SetAccessNext(pStarterHead, pStarterTail);" in splices_5c[0].get("statements_to_add", []))

    # DC5d: remove_tail (尾节点移除)
    r_dc5d = inspect_detach_command(ctx_wb, "DetachWb", "CmdTailHdr")
    check("DC5d: inspect succeeds", r_dc5d.get("status") == "ok", str(r_dc5d))
    splices_5d = r_dc5d.get("plan", {}).get("toolbar_splices", [])
    check("DC5d: exactly 1 toolbar splice", len(splices_5d) == 1, str(splices_5d))
    check("DC5d: splice_mode is remove_tail", splices_5d[0].get("splice_mode") == "remove_tail", str(splices_5d[0]))
    check("DC5d: prev is pStarterMid and next is None", splices_5d[0].get("prev_starter") == "pStarterMid" and splices_5d[0].get("next_starter") is None)
    check("DC5d: statements_to_add is empty", len(splices_5d[0].get("statements_to_add", [])) == 0)

    # ── DC6: 重复/多重歧义 HeaderID 注册时拒绝 ──
    dup_cpp = detach_cpp_template.replace(
        'new DetachHeader("CmdSingleHdr", "CmdMod", "CmdSingle", (void*)NULL);',
        'new DetachHeader("CmdSingleHdr", "CmdMod", "CmdSingle", (void*)NULL);\n    new DetachHeader("CmdSingleHdr", "CmdMod", "CmdSingleDup", (void*)NULL);'
    )
    detach_wb_cpp.write_text(dup_cpp, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_dc6 = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC6: reject duplicate header registrations", r_dc6.get("status") == "error", str(r_dc6))
    check("DC6: error specifies ambiguous registrations", "multiple ambiguous" in r_dc6.get("error", "").lower(), str(r_dc6))
    check("DC6: plan is None on duplicate", r_dc6.get("plan") is None)
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # ── DC7: 损坏/孤立 Starter 拓扑硬阻断 (BLOCKED_UNRESOLVED_TOPOLOGY) ──
    orphan_cpp = detach_cpp_template.replace(
        'return pTlbSingle;',
        'NewAccess(CATCmdStarter, pOrphanStarter, OrphanStarter);\n    SetAccessCommand(pOrphanStarter, "CmdSingleHdr");\n    return pTlbSingle;'
    )
    detach_wb_cpp.write_text(orphan_cpp, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_dc7 = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC7: reject orphaned starter", r_dc7.get("status") == "error", str(r_dc7))
    check("DC7: topology status is BLOCKED_UNRESOLVED_TOPOLOGY", r_dc7.get("topology_status") == "BLOCKED_UNRESOLVED_TOPOLOGY", str(r_dc7))
    check("DC7: error specifies orphaned starter", "orphaned starter" in r_dc7.get("error", "").lower(), str(r_dc7))
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # ── DC8: 纯只读审计验证与 Plan 2.0 签名防篡改 (零磁盘与零 ChangeSet 副作用) ──
    cs_dc8 = ChangeSet(action="dc8_caller", description="calling cs")
    bytes_before_dc8 = detach_wb_cpp.read_bytes()

    r_dc8 = inspect_detach_command(ctx_wb, "DetachWb", "CmdStandaloneHdr", cs=cs_dc8)
    check("DC8: inspect succeeds for standalone header", r_dc8.get("status") == "ok", str(r_dc8))
    plan_dc8 = r_dc8.get("plan", {})
    check("DC8: schema version is 2.0", plan_dc8.get("plan_schema_version") == "2.0")
    check("DC8: plan_type is detach_command", plan_dc8.get("plan_type") == "detach_command")
    check("DC8: topology_status is DETACH_HEADER_ONLY", plan_dc8.get("topology_status") == "DETACH_HEADER_ONLY")
    check("DC8: file_deletions is strictly empty", len(plan_dc8.get("file_deletions", [])) == 0)
    check("DC8: imakefile_modifications is strictly empty", len(plan_dc8.get("imakefile_modifications", [])) == 0)
    check("DC8: command_source_preserved is True", plan_dc8.get("command_source_preserved") is True)
    check("DC8: source_snapshots contains addin cpp", str(detach_wb_cpp) in plan_dc8.get("source_snapshots", {}))
    check("DC8: plan has valid plan_digest", bool(plan_dc8.get("plan_digest")))

    v_ok, v_err = verify_workbench_detach_plan(plan_dc8)
    check("DC8: clean plan passes verify_workbench_detach_plan", v_ok is True and v_err is None, str(v_err))

    # 篡改测试
    tampered_plan = dict(plan_dc8)
    tampered_plan["target_command"] = {"header_id": "TamperedHdr", "header_class": "TamperedCls"}
    v_bad, v_bad_err = verify_workbench_detach_plan(tampered_plan)
    check("DC8: tampered plan fails verification", v_bad is False and "integrity violation" in (v_bad_err or "").lower(), str(v_bad_err))

    # 磁盘与调用方 ChangeSet 零修改确证
    check("DC8: addin cpp bytes 100% untouched on disk", detach_wb_cpp.read_bytes() == bytes_before_dc8)
    check("DC8: caller ChangeSet created is empty", len(cs_dc8.created) == 0)
    check("DC8: caller ChangeSet modified is empty", len(cs_dc8.modified) == 0)
    check("DC8: caller ChangeSet deleted is empty", len(cs_dc8.deleted) == 0)
    check("DC8: caller ChangeSet patches is empty", len(cs_dc8.patches) == 0)

    # ── DC9: Plan 身份绑定与参数一致性校验门禁 ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_plan_dc9 = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC9: inspect succeeds", r_plan_dc9.get("status") == "ok")
    plan_dc9 = r_plan_dc9.get("plan")

    # 伪造 workbench_name
    r_bad_wb = detach_command(ctx_wb, "DifferentWb", "CmdSingleHdr", plan=plan_dc9)
    check("DC9: reject workbench name mismatch", r_bad_wb.get("status") == "error")
    check("DC9: error specifies workbench mismatch", "identity mismatch" in r_bad_wb.get("message", "").lower())

    # 伪造 header_id
    r_bad_hdr = detach_command(ctx_wb, "DetachWb", "DifferentHdr", plan=plan_dc9)
    check("DC9: reject header ID mismatch", r_bad_hdr.get("status") == "error")
    check("DC9: error specifies command mismatch", "command mismatch" in r_bad_hdr.get("message", "").lower())

    # 伪造 framework
    r_bad_fw = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", framework="WrongFW", plan=plan_dc9)
    check("DC9: reject framework mismatch", r_bad_fw.get("status") == "error")
    check("DC9: error specifies framework mismatch", "framework mismatch" in r_bad_fw.get("message", "").lower())

    # 伪造 module
    r_bad_mod = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", module="WrongMod", plan=plan_dc9)
    check("DC9: reject module mismatch", r_bad_mod.get("status") == "error")
    check("DC9: error specifies module mismatch", "module mismatch" in r_bad_mod.get("message", "").lower())

    # ── DC10: Plan 并发防篡改与验签门禁 ──
    tampered_dc10 = dict(plan_dc9)
    tampered_dc10["target_command"] = {"header_id": "TamperedHdr", "header_class": "TamperedCls"}
    r_tamp = detach_command(ctx_wb, "DetachWb", "TamperedHdr", plan=tampered_dc10)
    check("DC10: tampered plan rejected by detach_command", r_tamp.get("status") == "error")
    check("DC10: error notes plan_digest mismatch", "integrity violation" in r_tamp.get("message", "").lower())

    # 外部并发写修改磁盘文件
    detach_wb_cpp.write_text(detach_cpp_template + "\n// concurrent edit", encoding="utf-8")
    r_concurr = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", plan=plan_dc9)
    check("DC10: concurrent file edit rejected", r_concurr.get("status") == "error")
    check("DC10: error specifies content modified", "modified since plan generation" in r_concurr.get("message", "").lower())
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # ── DC11: 调用方 ChangeSet 事务冲突隔离门禁 ──
    cs_conflict = ChangeSet(action="test_conflict", description="conflict cs")
    cs_conflict.created[str(detach_wb_cpp)] = "dummy content"
    r_conf_create = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", cs=cs_conflict)
    check("DC11: reject detach on file staged for creation", r_conf_create.get("status") == "error")
    check("DC11: error identifies creation conflict", "staged for creation" in r_conf_create.get("message", "").lower())

    cs_conflict2 = ChangeSet(action="test_conflict2", description="conflict cs 2")
    cs_conflict2.deleted.append(detach_wb_cpp)
    r_conf_del = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", cs=cs_conflict2)
    check("DC11: reject detach on file staged for deletion", r_conf_del.get("status") == "error")
    check("DC11: error identifies deletion conflict", "staged for deletion" in r_conf_del.get("message", "").lower())

    # ── DC12: remove_only_child 模式物理落地 ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_dc12 = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC12: detach_command returns pending", r_dc12.get("status") == "pending")
    cs_dc12 = r_dc12.get("changeset")
    check("DC12: changeset is not None", cs_dc12 is not None)
    check("DC12: modified contains addin cpp", str(detach_wb_cpp) in cs_dc12.modified)
    check("DC12: preserved_commands has CmdSingleHdr", "CmdSingleHdr" in r_dc12.get("preserved_commands", []))

    apply_res12 = cs_dc12.apply()
    check("DC12: apply succeeds", apply_res12.get("status") == "applied" and len(apply_res12.get("errors", [])) == 0, str(apply_res12))

    cpp_after_12 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC12: header registration line removed", 'new DetachHeader("CmdSingleHdr"' not in cpp_after_12)
    check("DC12: starter single NewAccess removed", "NewAccess(CATCmdStarter, pStarterSingle, SingleStarter);" not in cpp_after_12)
    check("DC12: starter single SetAccessCommand removed", 'SetAccessCommand(pStarterSingle, "CmdSingleHdr");' not in cpp_after_12)
    check("DC12: starter single SetAccessChild removed", "SetAccessChild(pTlbSingle, pStarterSingle);" not in cpp_after_12)
    check("DC12: toolbar container pTlbSingle preserved", "NewAccess(CATCmdContainer, pTlbSingle, TlbSingle);" in cpp_after_12)
    check("DC12: multi toolbar commands preserved", 'new DetachHeader("CmdHeadHdr"' in cpp_after_12)

    # ── DC13: new_child 模式物理落地 (首节点接驳) ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_dc13 = detach_command(ctx_wb, "DetachWb", "CmdHeadHdr")
    check("DC13: detach_command returns pending", r_dc13.get("status") == "pending")
    cs_dc13 = r_dc13.get("changeset")
    apply_res13 = cs_dc13.apply()
    check("DC13: apply succeeds", apply_res13.get("status") == "applied" and len(apply_res13.get("errors", [])) == 0, str(apply_res13))

    cpp_after_13 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC13: head header registration removed", 'new DetachHeader("CmdHeadHdr"' not in cpp_after_13)
    check("DC13: head starter NewAccess removed", "NewAccess(CATCmdStarter, pStarterHead, HeadStarter);" not in cpp_after_13)
    check("DC13: old SetAccessChild(pTlbMulti, pStarterHead) removed", "SetAccessChild(pTlbMulti, pStarterHead);" not in cpp_after_13)
    check("DC13: old SetAccessNext(pStarterHead, pStarterMid) removed", "SetAccessNext(pStarterHead, pStarterMid);" not in cpp_after_13)
    check("DC13: new SetAccessChild(pTlbMulti, pStarterMid) spliced in", "SetAccessChild(pTlbMulti, pStarterMid);" in cpp_after_13)
    check("DC13: tail starter link preserved", "SetAccessNext(pStarterMid, pStarterTail);" in cpp_after_13)

    # ── DC14: relink_next 模式物理落地 (中间节点接驳) ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_dc14 = detach_command(ctx_wb, "DetachWb", "CmdMidHdr")
    check("DC14: detach_command returns pending", r_dc14.get("status") == "pending")
    cs_dc14 = r_dc14.get("changeset")
    apply_res14 = cs_dc14.apply()
    check("DC14: apply succeeds", apply_res14.get("status") == "applied" and len(apply_res14.get("errors", [])) == 0, str(apply_res14))

    cpp_after_14 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC14: mid header registration removed", 'new DetachHeader("CmdMidHdr"' not in cpp_after_14)
    check("DC14: mid starter NewAccess removed", "NewAccess(CATCmdStarter, pStarterMid, MidStarter);" not in cpp_after_14)
    check("DC14: old SetAccessNext(pStarterHead, pStarterMid) removed", "SetAccessNext(pStarterHead, pStarterMid);" not in cpp_after_14)
    check("DC14: old SetAccessNext(pStarterMid, pStarterTail) removed", "SetAccessNext(pStarterMid, pStarterTail);" not in cpp_after_14)
    check("DC14: new SetAccessNext(pStarterHead, pStarterTail) spliced in", "SetAccessNext(pStarterHead, pStarterTail);" in cpp_after_14)
    check("DC14: head SetAccessChild preserved", "SetAccessChild(pTlbMulti, pStarterHead);" in cpp_after_14)

    # ── DC15: remove_tail 模式物理落地 (尾节点解挂) ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_dc15 = detach_command(ctx_wb, "DetachWb", "CmdTailHdr")
    check("DC15: detach_command returns pending", r_dc15.get("status") == "pending")
    cs_dc15 = r_dc15.get("changeset")
    apply_res15 = cs_dc15.apply()
    check("DC15: apply succeeds", apply_res15.get("status") == "applied" and len(apply_res15.get("errors", [])) == 0, str(apply_res15))

    cpp_after_15 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC15: tail header registration removed", 'new DetachHeader("CmdTailHdr"' not in cpp_after_15)
    check("DC15: tail starter NewAccess removed", "NewAccess(CATCmdStarter, pStarterTail, TailStarter);" not in cpp_after_15)
    check("DC15: link to tail SetAccessNext(pStarterMid, pStarterTail) removed", "SetAccessNext(pStarterMid, pStarterTail);" not in cpp_after_15)
    check("DC15: head to mid link preserved", "SetAccessNext(pStarterHead, pStarterMid);" in cpp_after_15)
    check("DC15: head SetAccessChild preserved", "SetAccessChild(pTlbMulti, pStarterHead);" in cpp_after_15)

    # ── DC16: 对称事务回滚与命令免疫保障 ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    raw_bytes_before_16 = detach_wb_cpp.read_bytes()
    sha_before_16 = hashlib.sha256(raw_bytes_before_16).hexdigest()
    dico_bytes_before_16 = dico_file.read_bytes()
    imake_bytes_before_16 = (mod_shared / "Imakefile.mk").read_bytes()

    r_dc16 = detach_command(ctx_wb, "DetachWb", "CmdMidHdr")
    cs_dc16 = r_dc16.get("changeset")
    cs_dc16.apply()

    check("DC16: file modified on disk after apply", detach_wb_cpp.read_bytes() != raw_bytes_before_16)

    # 回滚
    cs_dc16.rollback()
    raw_bytes_after_rb = detach_wb_cpp.read_bytes()
    sha_after_rb = hashlib.sha256(raw_bytes_after_rb).hexdigest()

    check("DC16: physical bytes 100% restored after rollback", raw_bytes_after_rb == raw_bytes_before_16)
    check("DC16: sha256 matches exactly after rollback", sha_after_rb == sha_before_16)
    check("DC16: dico file 100% untouched", dico_file.read_bytes() == dico_bytes_before_16)
    check("DC16: imakefile 100% untouched", (mod_shared / "Imakefile.mk").read_bytes() == imake_bytes_before_16)

    # 幂等回滚
    cs_dc16.rollback()
    check("DC16: idempotent rollback maintains exact bytes", detach_wb_cpp.read_bytes() == raw_bytes_before_16)

    # ── DC17: 外部 ChangeSet 已有目标 Addin 的 modified 暂存时阻断 ──
    cs_conflict3 = ChangeSet(action="test_conflict3", description="conflict cs modified")
    cs_conflict3.modified[str(detach_wb_cpp)] = "dummy modified content"
    r_conf_mod = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", cs=cs_conflict3)
    check("DC17: reject detach on file staged for modification", r_conf_mod.get("status") == "error")
    check("DC17: error identifies modification conflict", "staged for modification" in r_conf_mod.get("message", "").lower())
    check("DC17: error code is CHANGESET_CONFLICT", r_conf_mod.get("error") == "CHANGESET_CONFLICT")

    # ── DC18: 严格解码与破坏性编码阻断 ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_plan_dc18 = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC18: inspect succeeds for valid template", r_plan_dc18.get("status") == "ok")
    plan_dc18 = copy.deepcopy(r_plan_dc18.get("plan"))

    # 在源文件中写入非 UTF-8 且非 GBK 的非法字节序列，同时保留 header_statement 便于通过 verify_workbench_detach_plan 的语句检查
    bad_bytes = detach_cpp_template.encode("utf-8") + b"\n// invalid byte sequence: \xff\xfe\xfd\x80\n"
    detach_wb_cpp.write_bytes(bad_bytes)
    # 同步更新 plan 的 snapshot hash 与 digest，使 Gate 2 验签通过，专门测试 Gate 4 的严格解码门禁
    plan_dc18["source_snapshots"][str(detach_wb_cpp)] = {
        "sha256": hashlib.sha256(bad_bytes).hexdigest(),
        "byte_length": len(bad_bytes),
        "encoding": "utf-8",
        "newline": "LF",
    }
    plan_dc18["plan_digest"] = compute_workbench_detach_plan_digest(plan_dc18)

    r_dc18 = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", plan=plan_dc18)
    check("DC18: corrupt encoding rejected by detach_command", r_dc18.get("status") == "error")
    check("DC18: error code is SOURCE_ENCODING_ERROR", r_dc18.get("error") == "SOURCE_ENCODING_ERROR")
    check("DC18: error message identifies strict encoding failure", "cannot be decoded with strict" in r_dc18.get("message", "").lower())

    # ── DC19: 变换后置结构验证（Post-transformation Assertions）门禁 ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_plan_dc19 = inspect_detach_command(ctx_wb, "DetachWb", "CmdMidHdr")
    plan_dc19 = copy.deepcopy(r_plan_dc19.get("plan"))

    # Case 1: 模拟生成重复或未预期的拼接语句（向 statements_to_add 注入不会被添加的语句）
    plan_dc19_bad_add = copy.deepcopy(plan_dc19)
    plan_dc19_bad_add["toolbar_splices"][0]["statements_to_add"].append("SetAccessNext(pNonExistent, pGhost);")
    plan_dc19_bad_add["plan_digest"] = compute_workbench_detach_plan_digest(plan_dc19_bad_add)

    raw_before_dc19 = detach_wb_cpp.read_bytes()
    r_dc19_add = detach_command(ctx_wb, "DetachWb", "CmdMidHdr", plan=plan_dc19_bad_add)
    check("DC19: post-assertion catches missing added statement", r_dc19_add.get("status") == "error")
    check("DC19: error code is POST_TRANSFORMATION_ASSERTION_FAILED", r_dc19_add.get("error") == "POST_TRANSFORMATION_ASSERTION_FAILED")
    check("DC19: error details statement count mismatch", "appear exactly 1 time" in r_dc19_add.get("message", "").lower())
    check("DC19: zero write on post-assertion failure", detach_wb_cpp.read_bytes() == raw_before_dc19)

    # Case 2: 模拟未被完全移除的待删语句
    plan_dc19_bad_rem = copy.deepcopy(plan_dc19)
    # 注入一个存在于文件头部但在 CreateToolbars() 范围外无法被删除的语句
    plan_dc19_bad_rem["toolbar_splices"][0]["statements_to_remove"].append('#include "CATCommandHeader.h"')
    plan_dc19_bad_rem["plan_digest"] = compute_workbench_detach_plan_digest(plan_dc19_bad_rem)

    r_dc19_rem = detach_command(ctx_wb, "DetachWb", "CmdMidHdr", plan=plan_dc19_bad_rem)
    check("DC19: post-assertion catches unremoved statement", r_dc19_rem.get("status") == "error")
    check("DC19: error code is POST_TRANSFORMATION_ASSERTION_FAILED", r_dc19_rem.get("error") == "POST_TRANSFORMATION_ASSERTION_FAILED")
    check("DC19: error specifies statement still present", "statement to remove still present" in r_dc19_rem.get("message", "").lower())
    check("DC19: zero write on statement still present", detach_wb_cpp.read_bytes() == raw_before_dc19)

    # ── DC20: 复杂多工具栏与复合回滚序列验证 (往返/幂等/重放) ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    raw_bytes_orig_20 = detach_wb_cpp.read_bytes()
    sha_orig_20 = hashlib.sha256(raw_bytes_orig_20).hexdigest()
    dico_bytes_orig_20 = dico_file.read_bytes()
    imake_bytes_orig_20 = (mod_shared / "Imakefile.mk").read_bytes()
    
    mock_cmd_cpp = mod_shared / "src" / "CmdHead.cpp"
    mock_cmd_cpp.write_text('// CmdHead implementation\n#include "CATCommand.h"\n', encoding="utf-8")
    mock_cmd_bytes_orig_20 = mock_cmd_cpp.read_bytes()

    # 序列 1: detach → apply → rollback
    r_seq1 = detach_command(ctx_wb, "DetachWb", "CmdHeadHdr")
    cs_seq1 = r_seq1.get("changeset")
    check("DC20: seq1 detach pending", r_seq1.get("status") == "pending")
    res_apply1 = cs_seq1.apply()
    check("DC20: seq1 apply succeeds", res_apply1.get("status") == "applied" and len(res_apply1.get("errors", [])) == 0)
    check("DC20: seq1 disk modified", detach_wb_cpp.read_bytes() != raw_bytes_orig_20)
    res_rb1 = cs_seq1.rollback()
    check("DC20: seq1 rollback succeeds", res_rb1.get("status") == "rolled_back")
    check("DC20: seq1 raw bytes restored", detach_wb_cpp.read_bytes() == raw_bytes_orig_20)
    check("DC20: seq1 sha256 restored", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_orig_20)

    # 序列 2: detach → apply → rollback → rollback (幂等回滚)
    r_seq2 = detach_command(ctx_wb, "DetachWb", "CmdTailHdr")
    cs_seq2 = r_seq2.get("changeset")
    cs_seq2.apply()
    check("DC20: seq2 disk modified", detach_wb_cpp.read_bytes() != raw_bytes_orig_20)
    cs_seq2.rollback()
    check("DC20: seq2 first rollback restored", detach_wb_cpp.read_bytes() == raw_bytes_orig_20)
    res_rb2_dup = cs_seq2.rollback()
    check("DC20: seq2 duplicate rollback status ok", res_rb2_dup.get("status") == "rolled_back")
    check("DC20: seq2 duplicate rollback maintains exact bytes", detach_wb_cpp.read_bytes() == raw_bytes_orig_20)

    # 序列 3: detach → apply → rollback → apply → rollback (重放与再次回滚)
    r_seq3 = detach_command(ctx_wb, "DetachWb", "CmdMidHdr")
    cs_seq3 = r_seq3.get("changeset")
    cs_seq3.apply()
    check("DC20: seq3 first apply modified", detach_wb_cpp.read_bytes() != raw_bytes_orig_20)
    cs_seq3.rollback()
    check("DC20: seq3 first rollback restored", detach_wb_cpp.read_bytes() == raw_bytes_orig_20)
    cs_seq3.apply()
    check("DC20: seq3 replay apply modified", detach_wb_cpp.read_bytes() != raw_bytes_orig_20)
    cs_seq3.rollback()
    check("DC20: seq3 replay rollback restored", detach_wb_cpp.read_bytes() == raw_bytes_orig_20)
    check("DC20: seq3 final sha256 matches exactly", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_orig_20)

    # 验证全部关联资源零污染
    check("DC20: command source file 100% untouched", mock_cmd_cpp.read_bytes() == mock_cmd_bytes_orig_20)
    check("DC20: dico file 100% untouched", dico_file.read_bytes() == dico_bytes_orig_20)
    check("DC20: imakefile 100% untouched", (mod_shared / "Imakefile.mk").read_bytes() == imake_bytes_orig_20)
    mock_cmd_cpp.unlink()

    # ── DC21: 多工具栏交叉共存下的精确解耦与工具栏拓扑隔离 ──
    multi_tlb_template = """// DetachWbAddin.cpp
#include "DetachWbAddin.h"
#include "CATCommandHeader.h"
#include "CATCmdContainer.h"
#include "CATCmdStarter.h"

MacDeclareHeader(DetachHeader);

void DetachWbAddin::CreateCommands()
{
    new DetachHeader("CmdA1Hdr", "CmdMod", "CmdA1", (void*)NULL);
    new DetachHeader("CmdA2Hdr", "CmdMod", "CmdA2", (void*)NULL);
    new DetachHeader("CmdA3Hdr", "CmdMod", "CmdA3", (void*)NULL);
    new DetachHeader("CmdB1Hdr", "CmdMod", "CmdB1", (void*)NULL);
    new DetachHeader("CmdB2Hdr", "CmdMod", "CmdB2", (void*)NULL);
}

CATCmdContainer* DetachWbAddin::CreateToolbars()
{
    NewAccess(CATCmdContainer, pTlbAlpha, TlbAlpha);
    AddToolbarView(pTlbAlpha, 1, Top);
    NewAccess(CATCmdStarter, pStarterA1, StarterA1);
    SetAccessCommand(pStarterA1, "CmdA1Hdr");
    SetAccessChild(pTlbAlpha, pStarterA1);

    NewAccess(CATCmdStarter, pStarterA2, StarterA2);
    SetAccessCommand(pStarterA2, "CmdA2Hdr");
    SetAccessNext(pStarterA1, pStarterA2);

    NewAccess(CATCmdStarter, pStarterA3, StarterA3);
    SetAccessCommand(pStarterA3, "CmdA3Hdr");
    SetAccessNext(pStarterA2, pStarterA3);

    NewAccess(CATCmdContainer, pTlbBeta, TlbBeta);
    AddToolbarView(pTlbBeta, 1, Top);
    NewAccess(CATCmdStarter, pStarterB1, StarterB1);
    SetAccessCommand(pStarterB1, "CmdB1Hdr");
    SetAccessChild(pTlbBeta, pStarterB1);

    NewAccess(CATCmdStarter, pStarterB2, StarterB2);
    SetAccessCommand(pStarterB2, "CmdB2Hdr");
    SetAccessNext(pStarterB1, pStarterB2);

    return pTlbAlpha;
}
"""
    detach_wb_cpp.write_text(multi_tlb_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    raw_before_dc21 = detach_wb_cpp.read_bytes()
    sha_before_dc21 = hashlib.sha256(raw_before_dc21).hexdigest()

    # 针对 TlbAlpha 中的中间命令 CmdA2Hdr 进行审计与解耦
    r_plan_dc21 = inspect_detach_command(ctx_wb, "DetachWb", "CmdA2Hdr")
    check("DC21: inspect multi-toolbar succeeds", r_plan_dc21.get("status") == "ok")
    plan_dc21 = r_plan_dc21.get("plan", {})
    splices_dc21 = plan_dc21.get("toolbar_splices", [])
    check("DC21: targets only one toolbar splice", len(splices_dc21) == 1)
    check("DC21: correctly binds to TlbAlpha", splices_dc21[0].get("toolbar_id") == "TlbAlpha")
    check("DC21: splice mode is relink_next", splices_dc21[0].get("splice_mode") == "relink_next")
    check("DC21: prev starter is pStarterA1", splices_dc21[0].get("prev_starter") == "pStarterA1")
    check("DC21: next starter is pStarterA3", splices_dc21[0].get("next_starter") == "pStarterA3")

    # 执行物理落地
    r_dc21 = detach_command(ctx_wb, "DetachWb", "CmdA2Hdr", plan=plan_dc21)
    check("DC21: detach execution returns pending", r_dc21.get("status") == "pending")
    cs_dc21 = r_dc21.get("changeset")
    res_apply_21 = cs_dc21.apply()
    check("DC21: apply succeeds", res_apply_21.get("status") == "applied" and len(res_apply_21.get("errors", [])) == 0)

    # 检查磁盘内容：TlbAlpha 成功重织，TlbBeta 100% 保持原样
    content_dc21 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC21: CmdA2Hdr registration removed", 'new DetachHeader("CmdA2Hdr"' not in content_dc21)
    check("DC21: pStarterA2 removed", 'pStarterA2' not in content_dc21)
    check("DC21: relink statement added", 'SetAccessNext(pStarterA1, pStarterA3);' in content_dc21)
    # 隔离断言：TlbBeta 所有语句原封未动
    beta_statements = [
        "NewAccess(CATCmdContainer, pTlbBeta, TlbBeta);",
        "AddToolbarView(pTlbBeta, 1, Top);",
        "NewAccess(CATCmdStarter, pStarterB1, StarterB1);",
        'SetAccessCommand(pStarterB1, "CmdB1Hdr");',
        "SetAccessChild(pTlbBeta, pStarterB1);",
        "NewAccess(CATCmdStarter, pStarterB2, StarterB2);",
        'SetAccessCommand(pStarterB2, "CmdB2Hdr");',
        "SetAccessNext(pStarterB1, pStarterB2);",
    ]
    check("DC21: TlbBeta completely isolated and untouched", all(stmt in content_dc21 for stmt in beta_statements))

    # 回滚并验证字节一致
    res_rb_21 = cs_dc21.rollback()
    check("DC21: rollback succeeds", res_rb_21.get("status") == "rolled_back")
    check("DC21: 100% byte restoration after multi-toolbar detach", detach_wb_cpp.read_bytes() == raw_before_dc21)
    check("DC21: sha256 identical", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_before_dc21)

    # ── DC22: 行内与行间 C++ 注释混合防御 (单行/行尾/块注释结构性保护) ──
    comment_cpp_template = """// DetachWbAddin.cpp
#include "DetachWbAddin.h"
#include "CATCommandHeader.h"
#include "CATCmdContainer.h"
#include "CATCmdStarter.h"

// Header class declaration
MacDeclareHeader(DetachHeader); // trailing header comment

/* Multi-line comment before CreateCommands()
   Demonstrating structural resilience against C++ comments */
void DetachWbAddin::CreateCommands()
{
    // Section: Single command header with inline comment
    new DetachHeader("CmdSingleHdr", "CmdMod", "CmdSingle", (void*)NULL); // target header
    /* block comment */ new DetachHeader("CmdKeepHdr", "CmdMod", "CmdKeep", (void*)NULL);
}

CATCmdContainer* DetachWbAddin::CreateToolbars()
{
    /* Container setup */
    NewAccess(CATCmdContainer, pTlbSingle, TlbSingle); // container line
    AddToolbarView(pTlbSingle, 1, Top);

    // Starter definition with trailing comments
    NewAccess(CATCmdStarter, pStarterSingle, SingleStarter); // starter inline
    SetAccessCommand(pStarterSingle, "CmdSingleHdr"); /* block comment on command */
    SetAccessChild(pTlbSingle, pStarterSingle); // child link comment

    return pTlbSingle;
}
"""
    detach_wb_cpp.write_text(comment_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    raw_before_dc22 = detach_wb_cpp.read_bytes()
    sha_before_dc22 = hashlib.sha256(raw_before_dc22).hexdigest()

    # 审计带有复杂注释的代码
    r_plan_dc22 = inspect_detach_command(ctx_wb, "DetachWb", "CmdSingleHdr")
    check("DC22: inspect succeeds despite mixed comments", r_plan_dc22.get("status") == "ok")
    plan_dc22 = r_plan_dc22.get("plan", {})
    check("DC22: splice mode resolved correctly", plan_dc22.get("toolbar_splices", [])[0].get("splice_mode") == "remove_only_child")

    # 执行解耦
    r_dc22 = detach_command(ctx_wb, "DetachWb", "CmdSingleHdr", plan=plan_dc22)
    check("DC22: detach execution returns pending", r_dc22.get("status") == "pending")
    cs_dc22 = r_dc22.get("changeset")
    res_apply_22 = cs_dc22.apply()
    check("DC22: apply succeeds with comment preservation", res_apply_22.get("status") == "applied" and len(res_apply_22.get("errors", [])) == 0)

    # 验证变换后的代码质量
    content_dc22 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC22: target header statement removed", 'new DetachHeader("CmdSingleHdr"' not in content_dc22)
    check("DC22: kept command header intact", 'new DetachHeader("CmdKeepHdr"' in content_dc22)
    check("DC22: preserved multi-line comment block", "Multi-line comment before CreateCommands()" in content_dc22)
    check("DC22: preserved inline block comment", "/* block comment */" in content_dc22)
    check("DC22: preserved container trailing comment", "// container line" in content_dc22)

    # 作用域结构未被破坏断言
    check("DC22: CreateCommands scope valid after comment detach", _extract_create_commands_scope(content_dc22) is not None)
    check("DC22: CreateToolbars scope valid after comment detach", _extract_create_toolbars_scope(content_dc22) is not None)

    # 回滚并确认字节级无损
    res_rb_22 = cs_dc22.rollback()
    check("DC22: rollback succeeds", res_rb_22.get("status") == "rolled_back")
    check("DC22: 100% byte restoration with comments", detach_wb_cpp.read_bytes() == raw_before_dc22)
    check("DC22: sha256 identical", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_before_dc22)

    # ── DC23: 多宏与复杂宏包裹 Header 注册生命周期 (共享宏保留 vs 独占宏安全移除) ──
    multi_macro_template = """// DetachWbAddin.cpp
#include "DetachWbAddin.h"
#include "CATCommandHeader.h"
#include "CATCmdContainer.h"
#include "CATCmdStarter.h"

MacDeclareHeader(SharedHeader);
MacDeclareHeader(UniqueHeader);

void DetachWbAddin::CreateCommands()
{
    new SharedHeader("CmdShared1Hdr", "CmdMod", "CmdShared1", (void*)NULL);
    new SharedHeader("CmdShared2Hdr", "CmdMod", "CmdShared2", (void*)NULL);
    new UniqueHeader("CmdUniqueHdr", "CmdMod", "CmdUnique", (void*)NULL);
}

CATCmdContainer* DetachWbAddin::CreateToolbars()
{
    NewAccess(CATCmdContainer, pTlbMacro, TlbMacro);
    AddToolbarView(pTlbMacro, 1, Top);
    NewAccess(CATCmdStarter, pStarterS1, StarterS1);
    SetAccessCommand(pStarterS1, "CmdShared1Hdr");
    SetAccessChild(pTlbMacro, pStarterS1);

    NewAccess(CATCmdStarter, pStarterS2, StarterS2);
    SetAccessCommand(pStarterS2, "CmdShared2Hdr");
    SetAccessNext(pStarterS1, pStarterS2);

    NewAccess(CATCmdStarter, pStarterU, StarterU);
    SetAccessCommand(pStarterU, "CmdUniqueHdr");
    SetAccessNext(pStarterS2, pStarterU);

    return pTlbMacro;
}
"""
    detach_wb_cpp.write_text(multi_macro_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    raw_before_dc23 = detach_wb_cpp.read_bytes()
    sha_before_dc23 = hashlib.sha256(raw_before_dc23).hexdigest()

    # 阶段 1: 解耦 CmdShared1Hdr，SharedHeader 还有 CmdShared2Hdr 使用，必须保留 MacDeclareHeader(SharedHeader)
    r_plan_dc23_1 = inspect_detach_command(ctx_wb, "DetachWb", "CmdShared1Hdr")
    check("DC23: inspect shared header command succeeds", r_plan_dc23_1.get("status") == "ok")
    r_dc23_1 = detach_command(ctx_wb, "DetachWb", "CmdShared1Hdr", plan=r_plan_dc23_1.get("plan"))
    cs_dc23_1 = r_dc23_1.get("changeset")
    cs_dc23_1.apply()
    content_after_23_1 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC23: CmdShared1Hdr removed", 'new SharedHeader("CmdShared1Hdr"' not in content_after_23_1)
    check("DC23: MacDeclareHeader(SharedHeader) PRESERVED because CmdShared2Hdr exists", "MacDeclareHeader(SharedHeader);" in content_after_23_1)
    check("DC23: MacDeclareHeader(UniqueHeader) intact", "MacDeclareHeader(UniqueHeader);" in content_after_23_1)

    # 阶段 2: 接着解耦独占宏命令 CmdUniqueHdr，无其他命令使用 UniqueHeader，必须安全移除 MacDeclareHeader(UniqueHeader)
    ctx_wb.refresh(force=True)
    r_plan_dc23_2 = inspect_detach_command(ctx_wb, "DetachWb", "CmdUniqueHdr")
    check("DC23: inspect unique header command succeeds", r_plan_dc23_2.get("status") == "ok")
    r_dc23_2 = detach_command(ctx_wb, "DetachWb", "CmdUniqueHdr", plan=r_plan_dc23_2.get("plan"))
    cs_dc23_2 = r_dc23_2.get("changeset")
    cs_dc23_2.apply()
    content_after_23_2 = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC23: CmdUniqueHdr removed", 'new UniqueHeader("CmdUniqueHdr"' not in content_after_23_2)
    check("DC23: MacDeclareHeader(UniqueHeader) SAFELY REMOVED", "MacDeclareHeader(UniqueHeader);" not in content_after_23_2)
    check("DC23: MacDeclareHeader(SharedHeader) STILL PRESERVED for CmdShared2Hdr", "MacDeclareHeader(SharedHeader);" in content_after_23_2)

    # 阶段 3: 级联回滚，两阶段修改完全逆序复原
    cs_dc23_2.rollback()
    cs_dc23_1.rollback()
    check("DC23: two-stage cascade rollback restored exact bytes", detach_wb_cpp.read_bytes() == raw_before_dc23)
    check("DC23: sha256 identical after cascade rollback", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_before_dc23)

    # ── DC24: 复杂往返全生命周期原子性验证 (多工具栏/宏/注释综合复合往返) ──
    complex_lifecycle_template = """// DetachWbAddin.cpp
#include "DetachWbAddin.h"
#include "CATCommandHeader.h"
#include "CATCmdContainer.h"
#include "CATCmdStarter.h"

// Macro declarations
MacDeclareHeader(SharedAlphaHeader);
MacDeclareHeader(SoleBetaHeader);

/* Comprehensive lifecycle test case
   Combining multi-toolbars, inline comments, and multi-macros */
void DetachWbAddin::CreateCommands()
{
    // Tool A commands
    new SharedAlphaHeader("CmdA1Hdr", "CmdMod", "CmdA1", (void*)NULL); // first
    new SharedAlphaHeader("CmdA2Hdr", "CmdMod", "CmdA2", (void*)NULL); // second
    // Tool B command
    new SoleBetaHeader("CmdB1Hdr", "CmdMod", "CmdB1", (void*)NULL); /* sole */
}

CATCmdContainer* DetachWbAddin::CreateToolbars()
{
    /* Toolbar Alpha setup */
    NewAccess(CATCmdContainer, pTlbAlpha, TlbAlpha);
    AddToolbarView(pTlbAlpha, 1, Top);
    NewAccess(CATCmdStarter, pStarterA1, StarterA1); // starter A1
    SetAccessCommand(pStarterA1, "CmdA1Hdr");
    SetAccessChild(pTlbAlpha, pStarterA1);

    NewAccess(CATCmdStarter, pStarterA2, StarterA2); // starter A2
    SetAccessCommand(pStarterA2, "CmdA2Hdr");
    SetAccessNext(pStarterA1, pStarterA2);

    /* Toolbar Beta setup */
    NewAccess(CATCmdContainer, pTlbBeta, TlbBeta);
    AddToolbarView(pTlbBeta, 1, Top);
    NewAccess(CATCmdStarter, pStarterB1, StarterB1);
    SetAccessCommand(pStarterB1, "CmdB1Hdr");
    SetAccessChild(pTlbBeta, pStarterB1);

    return pTlbAlpha;
}
"""
    detach_wb_cpp.write_text(complex_lifecycle_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    raw_before_dc24 = detach_wb_cpp.read_bytes()
    sha_before_dc24 = hashlib.sha256(raw_before_dc24).hexdigest()

    # 执行解耦 CmdB1Hdr (remove_only_child 模式，且 SoleBetaHeader 被彻底移除)
    r_dc24 = detach_command(ctx_wb, "DetachWb", "CmdB1Hdr")
    check("DC24: detach pending", r_dc24.get("status") == "pending")
    cs_dc24 = r_dc24.get("changeset")

    # Cycle 1: Apply
    res_apply_24 = cs_dc24.apply()
    check("DC24: cycle 1 apply succeeds", res_apply_24.get("status") == "applied" and len(res_apply_24.get("errors", [])) == 0)
    check("DC24: cycle 1 disk modified", detach_wb_cpp.read_bytes() != raw_before_dc24)
    content_dc24_applied = detach_wb_cpp.read_text(encoding="utf-8")
    check("DC24: sole macro removed", "MacDeclareHeader(SoleBetaHeader);" not in content_dc24_applied)
    check("DC24: TlbBeta starter removed", "pStarterB1" not in content_dc24_applied)
    check("DC24: TlbAlpha undisturbed", "pStarterA2" in content_dc24_applied)

    # Cycle 1: Rollback
    res_rb_24 = cs_dc24.rollback()
    check("DC24: cycle 1 rollback succeeds", res_rb_24.get("status") == "rolled_back")
    check("DC24: cycle 1 raw bytes restored", detach_wb_cpp.read_bytes() == raw_before_dc24)
    check("DC24: cycle 1 sha256 restored", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_before_dc24)

    # Cycle 2: Idempotent duplicate rollback
    res_rb_24_dup = cs_dc24.rollback()
    check("DC24: cycle 2 idempotent rollback ok", res_rb_24_dup.get("status") == "rolled_back")
    check("DC24: cycle 2 raw bytes intact", detach_wb_cpp.read_bytes() == raw_before_dc24)

    # Cycle 3: Replay apply and rollback
    cs_dc24.apply()
    check("DC24: cycle 3 replay apply modified", detach_wb_cpp.read_bytes() != raw_before_dc24)
    cs_dc24.rollback()
    check("DC24: cycle 3 replay rollback restored", detach_wb_cpp.read_bytes() == raw_before_dc24)
    check("DC24: cycle 3 final sha256 matches exactly", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_before_dc24)

    # ══════════════════════════════════════════════════════════════════
    # ── W-4: Release Hardening & Cross-Lifecycle Acceptance (W4-1 ~ W4-5) ──
    # ══════════════════════════════════════════════════════════════════

    # ── W4-1: 跨生命周期集成测试 (Create W-1 → Synthetic Mount Fixture → Detach W-3 → Delete W-2) ──
    ctx_wb.refresh(force=True)
    dico_raw_before_w4 = dico_file.read_bytes()
    imake_raw_before_w4 = imake_shared.read_bytes()

    # Step 1: 创建全新工作台 W4Wb (W-1-B)
    r_w4_create = create_workbench(ctx_wb, "W4Wb", framework="TestFW.edu", module="SharedMod.m", generate_icon=True)
    check("W4-1: create_workbench returns pending", r_w4_create.get("status") == "pending")
    cs_w4_create = r_w4_create.get("changeset")
    if isinstance(cs_w4_create, dict):
        cs_w4_create = ChangeSet.from_dict(cs_w4_create)
    res_w4_cr_apply = cs_w4_create.apply(workspace_root=wb_ws)
    check("W4-1: create apply succeeds", res_w4_cr_apply.get("status") == "applied")

    w4_addin_cpp = mod_shared / "src" / "W4WbAddin.cpp"
    check("W4-1: W4WbAddin.cpp exists on disk", w4_addin_cpp.is_file())
    check("W4-1: DICO updated with W4WbAddin", "W4WbAddin" in dico_file.read_text(encoding="utf-8"))

    # Step 2: 注入合成挂载代码夹具 (Synthetic Mount Fixture, 挂载 CmdW4Hdr)
    w4_addin_content = """// W4WbAddin.cpp
#include "W4WbAddin.h"
#include "CATCommandHeader.h"
#include "CATCmdContainer.h"
#include "CATCmdStarter.h"
#include "TIE_CATIAfrGeneralWksAddin.h"

TIE_CATIAfrGeneralWksAddin(W4WbAddin);

MacDeclareHeader(W4Header);

void W4WbAddin::CreateCommands()
{
    new W4Header("CmdW4Hdr", "SharedMod", "CmdW4", (void*)NULL);
}

CATCmdContainer* W4WbAddin::CreateToolbars()
{
    NewAccess(CATCmdContainer, pTlbW4, TlbW4);
    AddToolbarView(pTlbW4, 1, Top);
    NewAccess(CATCmdStarter, pStarterW4, StarterW4);
    SetAccessCommand(pStarterW4, "CmdW4Hdr");
    SetAccessChild(pTlbW4, pStarterW4);
    return pTlbW4;
}
"""
    w4_addin_cpp.write_text(w4_addin_content, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # Step 3: 执行命令解耦 (W-3-B)
    r_w4_detach = detach_command(ctx_wb, "W4Wb", "CmdW4Hdr")
    check("W4-1: detach_command returns pending", r_w4_detach.get("status") == "pending")
    cs_w4_detach = r_w4_detach.get("changeset")
    if isinstance(cs_w4_detach, dict):
        cs_w4_detach = ChangeSet.from_dict(cs_w4_detach)
    res_w4_dt_apply = cs_w4_detach.apply(workspace_root=wb_ws)
    check("W4-1: detach apply succeeds", res_w4_dt_apply.get("status") == "applied")
    w4_after_detach = w4_addin_cpp.read_text(encoding="utf-8")
    check("W4-1: CmdW4Hdr header statement removed", 'new W4Header("CmdW4Hdr"' not in w4_after_detach)
    check("W4-1: pStarterW4 removed from toolbar", "pStarterW4" not in w4_after_detach)

    # Step 4: 执行工作台逆向删除 (W-2-B)
    ctx_wb.refresh(force=True)
    r_w4_del = delete_workbench(ctx_wb, "W4Wb", framework="TestFW.edu")
    check("W4-1: delete_workbench returns pending", r_w4_del.get("status") == "pending")
    cs_w4_del = r_w4_del.get("changeset")
    if isinstance(cs_w4_del, dict):
        cs_w4_del = ChangeSet.from_dict(cs_w4_del)
    res_w4_del_apply = cs_w4_del.apply(workspace_root=wb_ws)
    check("W4-1: delete apply succeeds", res_w4_del_apply.get("status") == "applied")
    check("W4-1: W4WbAddin.cpp deleted from disk", not w4_addin_cpp.exists())
    check("W4-1: DICO entry cleanly removed", "W4WbAddin" not in dico_file.read_text(encoding="utf-8"))

    # Step 5: 逆向三阶段回滚复原
    cs_w4_del.rollback()
    check("W4-1: rollback delete restores W4WbAddin.cpp", w4_addin_cpp.is_file())
    cs_w4_detach.rollback()
    check("W4-1: rollback detach restores mounted command", "CmdW4Hdr" in w4_addin_cpp.read_text(encoding="utf-8"))
    cs_w4_create.rollback()
    check("W4-1: rollback create removes all generated files", not w4_addin_cpp.exists())
    check("W4-1: DICO restored to pre-w4 exact bytes", dico_file.read_bytes() == dico_raw_before_w4)
    check("W4-1: Imakefile restored to pre-w4 exact bytes", imake_shared.read_bytes() == imake_raw_before_w4)

    # ── W4-2: 跨生命周期 ChangeSet 交叉冲突矩阵硬隔离 (Cross-Lifecycle Conflict Defense) ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # Case 1: 外部 ChangeSet 已标记目标为 deleted，detach_command 必须拦截 (CHANGESET_CONFLICT)
    external_cs_del = ChangeSet(action="external_del", description="external deletion")
    external_cs_del.add_delete(detach_wb_cpp)
    r_conf_del = detach_command(ctx_wb, "DetachWb", "CmdHeadHdr", cs=external_cs_del)
    check("W4-2: reject detach on file already staged for deletion", r_conf_del.get("status") == "error")
    check("W4-2: error code is CHANGESET_CONFLICT on delete conflict", r_conf_del.get("error") == "CHANGESET_CONFLICT")

    # Case 2: 外部 ChangeSet 已标记目标为 created，detach_command 必须拦截 (CHANGESET_CONFLICT)
    external_cs_cr = ChangeSet(action="external_cr", description="external creation")
    external_cs_cr.add_create(detach_wb_cpp, "// pending content")
    r_conf_cr = detach_command(ctx_wb, "DetachWb", "CmdHeadHdr", cs=external_cs_cr)
    check("W4-2: reject detach on file already staged for creation", r_conf_cr.get("status") == "error")
    check("W4-2: error code is CHANGESET_CONFLICT on create conflict", r_conf_cr.get("error") == "CHANGESET_CONFLICT")

    # Case 3: 外部 ChangeSet 已标记目标为 modified，delete_workbench 必须拦截 (CHANGESET_CONFLICT)
    external_cs_mod = ChangeSet(action="external_mod", description="external modification")
    external_cs_mod.add_modify(detach_wb_cpp, "// pending mod content")
    r_conf_wb_del = delete_workbench(ctx_wb, "DetachWb", framework="TestFW.edu", cs=external_cs_mod)
    check("W4-2: reject delete_workbench on file already staged for modification", r_conf_wb_del.get("status") == "error")
    check("W4-2: error mentions changeset conflict on delete vs modified", "conflict" in r_conf_wb_del.get("message", "").lower())

    # ── W4-3: 极端边界与非规范语法防御清单 (Boundary Defenses & Hard Blocking Checklist) ──
    # 边界 1: 非法 C++ 标识符拦截
    r_bnd_1 = inspect_detach_command(ctx_wb, "Invalid-Wb-Name!", "CmdHeadHdr")
    check("W4-3: reject invalid C++ identifier in workbench name", r_bnd_1.get("status") == "error")
    r_bnd_1b = inspect_detach_command(ctx_wb, "DetachWb", "Invalid-Hdr-Name!")
    check("W4-3: reject invalid C++ identifier in header id", r_bnd_1b.get("status") == "error")

    # 边界 2: CreateCommands 签名损坏/非标准宏语法导致大括号不平衡
    bad_syntax_cpp = detach_cpp_template.replace("void DetachWbAddin::CreateCommands()", "void DetachWbAddin::CreateCommands( UNBALANCED_MACRO(")
    detach_wb_cpp.write_text(bad_syntax_cpp, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_bnd_2 = inspect_detach_command(ctx_wb, "DetachWb", "CmdHeadHdr")
    check("W4-3: hard block on malformed CreateCommands scope", r_bnd_2.get("status") == "error")
    check("W4-3: error details scope extraction failure", "createcommands() scope" in r_bnd_2.get("error", "").lower())
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # 边界 3: 动态拓扑/无法追溯容器的孤立 Starter
    orphan_starter_cpp = detach_cpp_template.replace(
        "return pTlbSingle;",
        'NewAccess(CATCmdStarter, pDangling, DanglingStarter);\n    SetAccessCommand(pDangling, "CmdHeadHdr");\n    return pTlbSingle;'
    )
    detach_wb_cpp.write_text(orphan_starter_cpp, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_bnd_3 = inspect_detach_command(ctx_wb, "DetachWb", "CmdHeadHdr")
    check("W4-3: hard block on orphaned starter topology", r_bnd_3.get("topology_status") == "BLOCKED_UNRESOLVED_TOPOLOGY")
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # 边界 4: 同一工具栏内重复挂载相同 HeaderID
    dup_mount_cpp = detach_cpp_template.replace(
        'SetAccessCommand(pStarterTail, "CmdTailHdr");',
        'SetAccessCommand(pStarterTail, "CmdHeadHdr");'
    )
    detach_wb_cpp.write_text(dup_mount_cpp, encoding="utf-8")
    ctx_wb.refresh(force=True)
    r_bnd_4 = inspect_detach_command(ctx_wb, "DetachWb", "CmdHeadHdr")
    check("W4-3: hard block on duplicate header mount in same toolbar", r_bnd_4.get("topology_status") == "BLOCKED_UNRESOLVED_TOPOLOGY")
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)

    # 边界 5: 未知所有权命令级联删除硬阻断
    r_bnd_5 = inspect_delete_workbench(ctx_wb, "DetachWb", framework="TestFW.edu", cascade_commands=True)
    check("W4-3: block cascade command deletion when ownership is unknown", r_bnd_5.get("status") == "blocked")
    check("W4-3: error identifies unproven command ownership", "command ownership cannot be proven" in r_bnd_5.get("error", "").lower())

    # ── W4-4: 失败路径零写入与调用方 ChangeSet 零污染契约 (Zero Mutation on Error) ──
    safe_target_file = mod_shared / "src" / "SafeKeep.txt"
    safe_target_file.write_text("initial safe content\n", encoding="utf-8")
    raw_safe_before = safe_target_file.read_bytes()
    raw_detach_before = detach_wb_cpp.read_bytes()

    clean_caller_cs = ChangeSet(action="caller_job", description="caller context")
    clean_caller_cs.add_modify(safe_target_file, "staged modification\n")

    r_err_detach = detach_command(ctx_wb, "DetachWb", "NonExistentCommandHdr", cs=clean_caller_cs)
    check("W4-4: detach returns error on missing header", r_err_detach.get("status") == "error")
    check("W4-4: target Addin.cpp byte-invariant on error", detach_wb_cpp.read_bytes() == raw_detach_before)
    check("W4-4: caller safe file byte-invariant on error", safe_target_file.read_bytes() == raw_safe_before)
    check("W4-4: caller cs created unchanged", len(clean_caller_cs.created) == 0)
    check("W4-4: caller cs deleted unchanged", len(clean_caller_cs.deleted) == 0)
    check("W4-4: caller cs modified untouched by detach", str(detach_wb_cpp) not in clean_caller_cs.modified)
    check("W4-4: caller cs only holds its own staged file", len(clean_caller_cs.modified) == 1)
    safe_target_file.unlink(missing_ok=True)

    # ── W4-5: 连续幂等回滚与字节完全还原保证 (Idempotent Rollback & Invariance) ──
    detach_wb_cpp.write_text(detach_cpp_template, encoding="utf-8")
    ctx_wb.refresh(force=True)
    raw_base_w45 = detach_wb_cpp.read_bytes()
    sha_base_w45 = hashlib.sha256(raw_base_w45).hexdigest()

    r_w45 = detach_command(ctx_wb, "DetachWb", "CmdHeadHdr")
    cs_w45 = r_w45.get("changeset")
    if isinstance(cs_w45, dict):
        cs_w45 = ChangeSet.from_dict(cs_w45)
    cs_w45.apply(workspace_root=wb_ws)
    check("W4-5: disk modified after apply", detach_wb_cpp.read_bytes() != raw_base_w45)

    rb_res_1 = cs_w45.rollback()
    check("W4-5: first rollback succeeds", rb_res_1.get("status") == "rolled_back")
    check("W4-5: bytes restored on first rollback", detach_wb_cpp.read_bytes() == raw_base_w45)
    check("W4-5: sha256 identical on first rollback", hashlib.sha256(detach_wb_cpp.read_bytes()).hexdigest() == sha_base_w45)

    rb_res_2 = cs_w45.rollback()
    check("W4-5: second rollback succeeds idempotently", rb_res_2.get("status") == "rolled_back")
    check("W4-5: bytes identical after second rollback", detach_wb_cpp.read_bytes() == raw_base_w45)

    rb_res_3 = cs_w45.rollback()
    check("W4-5: third rollback succeeds idempotently", rb_res_3.get("status") == "rolled_back")
    check("W4-5: bytes identical after third rollback", detach_wb_cpp.read_bytes() == raw_base_w45)

finally:
    shutil.rmtree(wb_ws, ignore_errors=True)

print(f"\nProduction regressions: {passed}/{total}")
if failures:
    print("Failures:")
    for failure in failures:
        print(f"  - {failure}")
    sys.exit(1)
print("All production regression tests passed")
sys.exit(0)
