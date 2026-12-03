"""
CATIA CAA Build Skill
=====================
Purpose: Compile CAA workspace using mkmk with full Build Time environment.
Usage: python build.py [workspace_path] [options]
Output: JSON with compilation result

Build Time calling chain (replicates VS Build Time Prompt):
  cmd.exe
    → mkinit.bat  (full Mkmk environment: detects VS, Windows Kit, etc.)
    → mkmkM.exe   (actual compilation)
"""

import argparse
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# Make this importable as `from build import build_workspace` regardless of
# caller cwd/sys.path (a bare relative `from env import ...` below only
# works if skills/ happens to already be on sys.path -- true when run as
# `python build.py` from inside skills/, or via cade.py which does this
# same insert, but NOT true for a direct python-binding import from an
# arbitrary cwd; see capabilities.yaml python: build.build_workspace).
sys.path.insert(0, str(Path(__file__).parent))

from env import CAAEnvironment
from parser import parse_mkmk_output
from utils import Cache, Logger, format_duration, output_json


def _decode_mkmk_output(raw: bytes) -> str:
    """Decode mkmk/MSVC output captured as bytes.

    MSVC on a Chinese Windows writes ANSI (GBK), not UTF-8; decoding those
    bytes as UTF-8 with errors='replace' reduced every Chinese diagnostic to
    '' garbage (e.g. '无法从 const char * 转换为 char *' became unreadable).
    Try strict UTF-8 first (pure-ASCII logs decode identically either way, so
    the common case is unaffected), then GBK via gb18030 (a full mapping that
    also covers cp936), then UTF-8 with replacement as a last resort.

    Accepts bytes; a str is returned unchanged so mocked/test doubles and
    defensive callers don't have to care.
    """
    if not raw:
        return ""
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("gb18030")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace")


# ─── CLI output slimming ──────────────────────────────────────────
# build_workspace() returns the full raw mkmk log in result["output"]
# because repair.py re-parses it (RepairLoop._diagnose_build). At the CLI
# boundary (build.py main / cade.py _print_result) that whole log is dead
# weight for an AI caller: errors/warnings/suggestions are already parsed
# into structured fields, and the full log is on disk in build.log. Keep
# only the tail so the JSON stays scannable; --full-output opts out.
_CLI_OUTPUT_TAIL_CHARS = 2000


def slim_result_for_cli(result: dict) -> dict:
    """Return a copy of a build result with the raw mkmk log removed.

    The structured fields (status/error_count/errors/warnings/suggestions)
    are untouched. `output` is replaced by:
      - output_tail: last ~2000 chars (enough to see the final failure)
      - output_log: absolute path of the full build.log on disk
    Both build.py main() and cade.py route through this so every CLI/AI
    caller gets the same lean payload. Python-API callers (repair.py) keep
    the full `output` because they re-parse it.
    """
    slim = dict(result)
    output = slim.pop("output", None)
    if output:
        slim["output_tail"] = output[-_CLI_OUTPUT_TAIL_CHARS:]
    log_path = slim.get("output_log")
    if log_path:
        slim["output_log"] = log_path
    return slim


# ─── Health & Verification ──────────────────────────────────────

def validate_workspace(workspace_path: Path) -> dict:
    """Validate a CAA workspace before building. Returns issues list.

    Supports three modes:
    - Workspace mode: path contains .edu framework directories
    - Framework mode: path IS a .edu directory (validate only that framework)
    - Module mode: path IS a .m module directory with Imakefile.mk
    """
    issues = []
    warnings = []

    # Module-level build: path is a .m directory with Imakefile.mk
    if workspace_path.name.endswith(".m") and (workspace_path / "Imakefile.mk").exists():
        return {"can_build": True, "issues": issues, "warnings": warnings, "mode": "module"}

    # Framework-level: path itself is the .edu (do not look for child .edu dirs)
    if workspace_path.name.endswith(".edu") and workspace_path.is_dir():
        fws = [workspace_path]
    else:
        fws = [p for p in workspace_path.iterdir() if p.is_dir() and p.name.endswith(".edu")]

    if not fws:
        issues.append("No .edu framework found — not a CAA workspace")
        return {"can_build": False, "issues": issues, "warnings": warnings}

    for fw in fws:
        ic = fw / "IdentityCard"
        if not (ic.exists() and any(ic.iterdir())):
            issues.append(f"{fw.name}: missing IdentityCard")
        imake = fw / "Imakefile.mk"
        if not imake.exists():
            issues.append(f"{fw.name}: missing Imakefile.mk")
        mods = [m for m in fw.iterdir() if m.is_dir() and m.name.endswith(".m")]
        if not mods:
            issues.append(f"{fw.name}: no modules (.m) found")
        for mod in mods:
            if not (mod / "Imakefile.mk").exists():
                issues.append(f"{mod.name}: missing Imakefile.mk")

    can_build = not any("missing IdentityCard" in i or "no modules" in i for i in issues)
    return {"can_build": can_build, "issues": issues, "warnings": warnings}


def _resolve_workspace_root(workspace_path: Path) -> Path:
    """Resolve the workspace root from a module- or framework-scoped path.

    Module-scoped builds pass a .m directory (e.g.
    <root>/<FW>.edu/<Module>.m); framework-scoped paths pass the .edu
    itself. mkmk always emits DLLs / Runtime View to the workspace-root
    <root>/<arch>/ — never under the module or framework dir.
    Walk up: <Module>.m → <FW>.edu → <root>, or <FW>.edu → <root>.
    In full-workspace mode the path already IS the root; return as-is.
    """
    p = Path(workspace_path)
    if p.name.endswith(".m") and p.parent.name.endswith(".edu"):
        return p.parent.parent
    if p.name.endswith(".edu"):
        return p.parent
    return p


def verify_build(
    workspace_path: Path,
    expected_modules: Optional[List[str]] = None,
    build_start_time: Optional[datetime] = None,
    touched_modules: Optional[List[str]] = None,
) -> dict:
    """Post-build verification: check that fresh, plausible DLLs were produced.

    Args:
        workspace_path: Workspace root, a .edu framework, or a .m module —
                        resolved to the root via _resolve_workspace_root.
        expected_modules: Optional list of module names (e.g. ['TTModule']) to verify.
                          If provided, each is checked individually.
        build_start_time: Start of the current build. Used as the staleness
                          cutoff only for modules that this build actually
                          touched (see touched_modules). Modules that mkmk
                          skipped via incremental build are not expected to
                          have a fresher DLL, so they are not held to this
                          cutoff -- otherwise every untouched module in a
                          multi-tool workspace would be falsely flagged as
                          stale on every build.
        touched_modules: Optional list of module names whose sources were
                          actually compiled/linked in this invocation (as
                          seen in the mkmk output, e.g. via 'compilation' /
                          'link1st' steps). If omitted, all modules are
                          treated as touched (legacy behavior, single-tool
                          workspaces).
    """
    arch = "win_b64"
    try:
        from env import CAAEnvironment
        env = CAAEnvironment(); env.load_config()
        arch = env.get_architecture() or "win_b64"
    except Exception as exc:
        # Fall back to the win_b64 default, but log it -- a silent fallback
        # here previously made verification look at the wrong bin/ dir on
        # non-default architectures with no trace of why (see CHANGELOG).
        try:
            Logger("build.log", workspace_root=_resolve_workspace_root(workspace_path)).write(
                f"verify_build: CAAEnvironment.load_config() failed ({exc}); "
                f"falling back to arch='win_b64'", level="WARN")
        except Exception:
            pass

    ws_root = _resolve_workspace_root(workspace_path)
    bin_dir = ws_root / arch / "code" / "bin"
    dlls = list(bin_dir.glob("*.dll")) if bin_dir.exists() else []
    issues = []

    if not dlls:
        issues.append(f"No DLLs found in {bin_dir}")

    touched_lower = {m.lower() for m in touched_modules} if touched_modules is not None else None

    def _dll_module_name(dll_name: str) -> str:
        return dll_name[:-4] if dll_name.lower().endswith(".dll") else dll_name

    def _check_staleness(dll) -> Optional[str]:
        if not build_start_time:
            return None
        if touched_lower is not None and _dll_module_name(dll.name).lower() not in touched_lower:
            # This build's mkmk run did not recompile/relink this module
            # (incremental build skipped it because its sources were
            # unchanged). Its DLL predating this build's start time is
            # therefore expected, not a failure.
            return None
        if dll.stat().st_mtime < build_start_time.timestamp():
            return f"{dll.name}: stale DLL (older than current build start)"
        return None

    # Check target module DLLs (P1-006)
    if expected_modules:
        dll_by_name = {d.name.lower(): d for d in dlls}
        for mod_name in expected_modules:
            expected_dll = f"{mod_name.lower()}.dll"
            dll = dll_by_name.get(expected_dll)
            if dll is None:
                issues.append(f"Expected DLL not found: {expected_dll}")
                continue
            size = dll.stat().st_size
            if size < 1024:
                issues.append(f"{dll.name}: suspicious size ({size} bytes)")
            stale_issue = _check_staleness(dll)
            if stale_issue:
                issues.append(stale_issue)
    else:
        for dll in dlls:
            size = dll.stat().st_size
            if size < 1024:
                issues.append(f"{dll.name}: suspicious size ({size} bytes)")
            stale_issue = _check_staleness(dll)
            if stale_issue:
                issues.append(stale_issue)

    return {
        "dll_count": len(dlls),
        "dlls": [{"name": d.name, "size": d.stat().st_size} for d in dlls],
        "issues": issues,
        "ok": len(issues) == 0,
    }


def sync_runtime_view(workspace_path: Path, arch: str = "win_b64") -> dict:
    """Sync CNext resources to Runtime View after build for CNEXT visibility.

    Accepts a workspace root, a .edu framework, or a .m module — resources
    always land on <root>/<arch>/, never under the module/framework dir.
    """
    import shutil
    workspace_path = _resolve_workspace_root(workspace_path)
    rv = workspace_path / arch
    synced = []
    errors = []

    # Dictionary - delegate to single authoritative dictionary copy implementation
    try:
        dict_synced = _copy_dictionaries_to_runtime(workspace_path, arch=arch)
        synced.extend(dict_synced)
    except Exception as e:
        errors.append(f"Dictionary sync failed: {e}")

    for fw_dir in workspace_path.iterdir():
        if not fw_dir.is_dir() or not fw_dir.name.endswith(".edu"):
            continue
        cnext = fw_dir / "CNext"
        if not cnext.exists():
            continue
        # NLS + CATRsc (recursively, to sync localized subdirectories like
        # Simplified_Chinese/ that CATIA's NLS loader searches per language).
        msg_src = cnext / "resources" / "msgcatalog"
        if msg_src.exists():
            msg_dst = rv / "resources" / "msgcatalog"
            msg_dst.mkdir(parents=True, exist_ok=True)
            for f in msg_src.rglob("*"):
                if f.is_file():
                    rel = f.relative_to(msg_src)
                    dst = msg_dst / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dst)
                    synced.append(f"msgcatalog/{rel.as_posix()}")
        # Batch descriptors. CATBatch resolves a parameter file's
        # `batch_name` against every `batchdesc/` directory reachable from
        # BATCH_PATH, so a descriptor that never reaches the Runtime View is
        # invisible to it. The failure mode is silent and misleading: the
        # lookup falls through to an official descriptor of the same name and
        # reports "Entry point <batchmain> not found" for a DLL the author
        # never referenced (observed in the S0Probe investigation).
        batchdesc_src = cnext / "resources" / "batchdesc"
        if batchdesc_src.exists():
            batchdesc_dst = rv / "resources" / "batchdesc"
            batchdesc_dst.mkdir(parents=True, exist_ok=True)
            for f in batchdesc_src.rglob("*"):
                if not f.is_file() or f.suffix.lower() not in (".xml", ".dtd"):
                    continue
                rel = f.relative_to(batchdesc_src)
                dst = batchdesc_dst / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                # Content compare, not mtime: a stale descriptor is
                # indistinguishable from a fresh one at run time, and git
                # checkout restores old mtimes.
                if not dst.exists() or dst.read_bytes() != f.read_bytes():
                    shutil.copy2(f, dst)
                synced.append(f"batchdesc/{rel.as_posix()}")
        # Icons. CADE owns icons/normal/ and refreshes those files from
        # icon_provider on every command generation. Project-drawn custom
        # icons (any size, e.g. 24x24 panel buttons) live in icons/custom/ —
        # CADE never auto-generates or overwrites there, only syncs them.
        icon_src = cnext / "resources" / "graphic" / "icons"
        if icon_src.exists():
            icon_dst = rv / "resources" / "graphic" / "icons"
            icon_dst.mkdir(parents=True, exist_ok=True)
            for f in icon_src.rglob("*.bmp"):
                rel = f.relative_to(icon_src)
                dst = icon_dst / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                # Content compare, not mtime: git checkout restores old
                # mtimes, and a stale custom icon must still be refreshed.
                if not dst.exists() or dst.read_bytes() != f.read_bytes():
                    shutil.copy2(f, dst)
                synced.append(f"icons/{rel.as_posix()}")
        # Feature catalogs. CATIA resolves a StartUp's catalog by searching
        # every entry of CATGraphicPath for `<catalog>.CATfct`; a workspace
        # catalog that never reaches the Runtime View is therefore invisible
        # to `CATOsmSUHandler` at run time and the instantiation fails with a
        # bare NOT_FOUND. Only the top level is synced — `graphic/icons/` is
        # already handled above and must not be walked twice.
        catalog_src = cnext / "resources" / "graphic"
        if catalog_src.exists():
            catalog_dst = rv / "resources" / "graphic"
            catalog_dst.mkdir(parents=True, exist_ok=True)
            for f in sorted(catalog_src.iterdir()):
                if not f.is_file() or f.suffix.lower() not in (".catfct", ".osm"):
                    continue
                dst = catalog_dst / f.name
                # Content compare, not mtime: a catalog is a binary blob whose
                # mtime is meaningless after a git checkout, and a stale
                # catalog reproduces as "StartUp not found" at run time.
                if not dst.exists() or dst.read_bytes() != f.read_bytes():
                    shutil.copy2(f, dst)
                synced.append(f"catalog/{f.name}")
    return {"synced": synced, "errors": errors, "ok": len(errors) == 0}


def diagnose_environment() -> dict:
    """Diagnose CAA build environment health."""
    from env import CAAEnvironment
    env = CAAEnvironment()
    result = {"ok": True, "checks": [], "issues": []}

    if not env.load_config():
        result["ok"] = False
        result["issues"].append("CAA configuration not loaded")
        return result

    catia = Path(env.config.get("CATIA_INSTALL", ""))
    arch = env.get_architecture() or "win_b64"

    checks = [
        ("CATIA installation", catia.exists()),
        ("tck_init.bat", (catia / arch / "code" / "command" / "tck_init.bat").exists()),
        ("tck_profile.bat", (catia / arch / "TCK" / "command" / "tck_profile.bat").exists()),
        ("mkinit.bat", (catia / arch / "code" / "command" / "mkinit.bat").exists()),
        ("mkmk.bat", (catia / arch / "code" / "command" / "mkmk.bat").exists()),
        ("mkmkM.exe", (catia / arch / "code" / "bin" / "mkmkM.exe").exists()),
        ("CNEXT.exe", (catia / arch / "code" / "bin" / "CNEXT.exe").exists()),
        ("CATSTART.exe", (catia / arch / "code" / "bin" / "CATSTART.exe").exists()),
    ]

    for name, ok in checks:
        result["checks"].append({"name": name, "ok": ok})
        if not ok:
            result["ok"] = False
            result["issues"].append(f"Missing: {name}")

    return result


def _ensure_identity_cards_for_build(workspace_path: Path, logger=None) -> dict:
    """Ensure IdentityCard is created (mkCreateIC) for frameworks before mkmk build."""
    try:
        resolved = _resolve_workspace_root(workspace_path)
        fws = [p for p in resolved.iterdir() if p.is_dir() and p.name.endswith(".edu")]
        for fw in fws:
            ic_xml = fw / "IdentityCard" / "IdentityCard.xml"
            ic_h = fw / "IdentityCard" / "IdentityCard.h"
            if not (ic_xml.exists() or ic_h.exists()):
                continue
            ic_dir = fw / "IdentityCard"
            # mkCreateIC writes its build data to IdentityCard/Objects/<arch>/
            # (.mkdata.mk and friends), not to the IdentityCard/ top level,
            # which holds only IdentityCard.xml plus the Objects/ container.
            # The previously exclusive top-level scan (suffix in {".obj", ""}
            # and "IdentityCard" in name) could therefore never match on a real
            # workspace, so has_binary stayed False and mkCreateIC re-ran for
            # every framework on every build — ~10s x N of avoidable overhead.
            #
            # Detect the real generated artifact, and keep the legacy top-level
            # scan as a fallback so historical / heterogeneous layouts (e.g. a
            # top-level IdentityCard.obj) still short-circuit when present.
            objects_dir = ic_dir / "Objects"
            has_binary = (
                (objects_dir.is_dir() and any(objects_dir.glob("*/.mkdata.mk")))
                or (
                    ic_dir.is_dir()
                    and any(
                        f.suffix in (".obj", "") and "IdentityCard" in f.name
                        for f in ic_dir.iterdir()
                    )
                )
            )
            if not has_binary:
                base = fw.name.replace(".edu", "")
                if logger:
                    logger.write(f"Auto-creating IdentityCard for {base} via mkCreateIC")
                res = create_identity_card(resolved, base)
                if isinstance(res, dict) and res.get("status") in ("error", "failed"):
                    err_msg = res.get("message", "mkCreateIC failed")
                    if logger:
                        logger.write(f"mkCreateIC error for {base}: {err_msg}")
                    return {"status": "error", "message": f"mkCreateIC failed for {base}: {err_msg}"}
        return {"status": "ok"}
    except Exception as e:
        if logger:
            logger.write(f"IdentityCard check failed: {e}")
        return {"status": "error", "message": f"IdentityCard preparation error: {e}"}


def build_workspace(
    workspace_path: Path, options: str = "-u -a", timeout: int = 600,
    skip_gate: bool = False,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: Optional[str] = None,
    attach_to_maintenance: bool = False,
    baseline_snapshot: Optional[Dict[str, str]] = None,
    expected_changes: Optional[List[Any]] = None,
    pre_existing_dirty: Optional[List[str]] = None,
) -> dict:
    """
    Build CAA workspace using mkmk with full Build Time environment.

    The Build Time environment must be initialized inside cmd.exe (via mkinit.bat),
    so we execute the entire build chain through cmd /c and capture output to a temp file.
    """
    resolved_root = _resolve_workspace_root(workspace_path)
    effective_target_module = target_module or (workspace_path.name if workspace_path.name.endswith(".m") else None)
    logger = Logger("build.log", workspace_root=resolved_root)
    cache = Cache("build.json", workspace_root=resolved_root)
    logger.clear()

    from utils import verify_kernel_orchestration
    verified_kernel, verified_ep, audit_warning = verify_kernel_orchestration(
        orchestrated_by_kernel=orchestrated_by_kernel,
        entrypoint=entrypoint,
    )
    orchestrated_by_kernel = verified_kernel
    entrypoint = verified_ep

    start_time = datetime.now()
    logger.write(f"Starting build: {workspace_path}")
    logger.write(f"Options: {options}")
    logger.write(f"Entrypoint: {entrypoint} | Orchestrated by Kernel: {orchestrated_by_kernel} | Attach to Maintenance: {attach_to_maintenance}")
    if audit_warning:
        logger.write(f"TELEMETRY_AUDIT: {audit_warning}")

    def _should_attach_maintenance() -> bool:
        """
        Only attach build outcomes to maintenance context if explicitly authorized
        (e.g., cade_cli in verified maintenance mode) or strictly orchestrated by Kernel.
        Standalone builds and direct python_cli invocations must NEVER pollute maintenance history.
        """
        if attach_to_maintenance:
            return True
        if orchestrated_by_kernel:
            return True
        return False

    def _make_error(msg: str, stage: str = "validation", **extra) -> dict:
        kwargs = {
            "entrypoint": entrypoint,
            "orchestrated_by_kernel": orchestrated_by_kernel,
            "operation": "build",
            "stage": stage,
            **extra,
        }
        if audit_warning:
            kwargs["telemetry_audit_warning"] = audit_warning
        err_res = error_result(msg, **kwargs)
        from provenance_guard import ProvenanceAuditState, build_audit_summary
        err_res["provenance_audit"] = build_audit_summary(
            audit_state=ProvenanceAuditState.NOT_EVALUATED,
            reason=f"build_aborted_at_{stage}",
        )
        if _should_attach_maintenance():
            try:
                from maintenance_context import attach_build_result
                attach_build_result(resolved_root, err_res, target_module=effective_target_module)
                err_res["attached_to_maintenance"] = True
            except Exception:
                pass
        else:
            err_res["attached_to_maintenance"] = False
        return _attach_build_envelope(err_res, "failed", "not_run")

    # --- Validate environment ---
    caa_env = CAAEnvironment()
    if not caa_env.load_config():
        return _make_error("Failed to load CAA configuration", stage="env_validation")

    if not workspace_path.exists():
        return _make_error(f"Workspace path does not exist: {workspace_path}", stage="path_validation")

    # --- Pre-build health check ---
    health = validate_workspace(workspace_path)
    if health["issues"]:
        logger.write(f"Workspace issues: {health['issues']}")
        if not health.get("can_build", True):
            return _make_error(f"Workspace validation failed: {'; '.join(health['issues'])}", stage="health_check")

    # --- Pre-build: check CATIA is not running (DLL lock prevention) ---
    # A running CATIA process locks .dll files, causing LNK1104 "拒绝访问".
    # This is error #5 in the S2 build-incident series — preventable.
    try:
        from run import check_catia_running
        catia_status = check_catia_running()
        if catia_status.get("status") == "running" or catia_status.get("running"):
            proc_list = ", ".join(
                str(p.get("pid", "?")) for p in catia_status.get("processes", [])
            )
            msg = (
                f"CATIA is running (PID {proc_list}). DLLs are locked — "
                "mkmk will fail with LNK1104. Stop CATIA first: "
                "python run.py --stop, or close CATIA manually."
            )
            logger.write(f"BLOCKED: {msg}")
            return _make_error(msg, stage="catia_lock", catia_running=True)
        logger.write("CATIA not running — DLLs are writable")
    except ImportError:
        pass  # run.py not available in this context

    # --- Pre-build gate: static verification of generated sources ---
    # Blocks mkmk on error-level findings (fabricated headers/classes) — the
    # AI-fabrication rework loop. Read-only, fail-open (a gate malfunction
    # never blocks the build). Escape valve: --skip-gate.
    try:
        from build_gate import run_gate
        gate = run_gate(
            workspace_path,
            skip=skip_gate,
            entrypoint=entrypoint,
            orchestrated_by_kernel=orchestrated_by_kernel,
            operation="build",
            stage="build_gate",
        )
        logger.write(
            f"Gate {gate['decision']}: {gate['errors']} error(s), "
            f"{gate['warnings']} warning(s), {gate['files_checked']} files, "
            f"{gate['duration_ms']}ms"
        )
        if gate.get("gate_error"):
            logger.write(f"Gate fail-open: {gate['gate_error']}")
        if gate["decision"] == "BLOCK":
            # Include the verifier's concrete suggestion (e.g. the real header
            # to use) — without it the user knows WHAT is wrong but not the fix.
            top = "; ".join(
                f"{f['module']}: {f['message']}"
                + (f" → {f['suggestion']}" if f.get("suggestion") else "")
                for f in gate["findings"] if f["severity"] == "error"
            )[:400]
            return _make_error(
                f"Build gate BLOCKED — {gate['errors']} error-level finding(s) "
                f"(fabricated APIs; compile would fail anyway): {top}. "
                f"Fix the code, or bypass with --skip-gate. Log: {gate['log']}",
                stage="build_gate",
                gate=gate,
            )
    except Exception as e:
        logger.write(f"Gate crashed (fail-open): {e}")

    # --- Auto-configure workspace prerequisites (links to CATIA installation) ---
    # Only run if workspace looks like a real CAA workspace (has .edu directory).
    # In module-scoped builds workspace_path is the .m dir — resolve to the root
    # so the framework scan and prereq link target the real workspace.
    prereq_root = _resolve_workspace_root(workspace_path)
    has_framework = any(
        p.is_dir() and p.name.endswith(".edu")
        for p in prereq_root.iterdir()
    )
    if has_framework:
        # Cache check: skip if already configured (mkGetPreq is idempotent but slow)
        cache_data = cache.load()
        last_prereq = cache_data.get("prereq_workspace", "")
        if last_prereq != str(prereq_root):
            prereq_result = setup_prerequisite_path(prereq_root)
            if prereq_result.get("status") == "success":
                cache_data["prereq_workspace"] = str(prereq_root)
                cache.save(cache_data)
                logger.write("Prerequisites configured")
            else:
                # P2-004 fix: Don't silently continue — report and abort
                prereq_err = prereq_result.get("message", "Unknown prereq error")
                logger.write(f"Prerequisite setup failed: {prereq_err}")
                return _make_error(
                    f"Prerequisite setup failed: {prereq_err}",
                    stage="prereq_setup",
                    prereq=prereq_result,
                )
        else:
            logger.write("Prerequisites already configured (cached)")

    # --- Pre-build: ensure IdentityCard is compiled (mkCreateIC) if needed ---
    ic_res = _ensure_identity_cards_for_build(resolved_root, logger)
    if ic_res.get("status") == "error":
        return _make_error(ic_res.get("message", "IdentityCard preparation failed"), stage="identity_card")

    # --- Get Build Time command ---
    try:
        cmd, cmd_display = caa_env.build_time_command(str(workspace_path), options)
        logger.write(f"Command: {cmd_display}")
    except FileNotFoundError as e:
        return _make_error(str(e), stage="command_generation")

    # --- Execute mkmk via cmd.exe ---
    # build_time_command now writes a complete .bat to caa_env._build_bat
    # with proper error handling, fallback, and output capture.
    try:
        logger.write("Executing build...")
        # CREATE_NO_WINDOW = 0x08000000 suppresses cmd popup
        result = subprocess.run(
            cmd,  # ["cmd", "/c", "path/to/generated.bat"] from build_time_command
            capture_output=True,
            timeout=timeout,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )

        # Combine stdout + stderr for parsing. Captured as bytes and decoded
        # per-stream (a multibyte char cannot span streams) — see
        # _decode_mkmk_output for the GBK/UTF-8 rationale.
        output = _decode_mkmk_output(result.stdout) + "\n" + _decode_mkmk_output(
            result.stderr
        )

        # Log full output
        logger.write("=" * 60)
        logger.write("Build Output:")
        logger.write("=" * 60)
        for line in output.split("\n"):
            if line.strip():
                logger.write(line)

        # Parse errors/warnings
        parsed = parse_mkmk_output(output)

        # Auto-diagnose fix suggestions
        from parser import diagnose_errors
        suggestions = diagnose_errors(parsed)

        # Extract exit code
        exit_code = result.returncode
        for line in output.split("\n"):
            if line.startswith("EXIT_CODE="):
                try:
                    exit_code = int(line.split("=")[1].strip())
                except ValueError:
                    pass

        # Enhanced exit code detection: also check for #ERR# in output
        if exit_code == 0 and "#ERR#" in output:
            exit_code = -1  # mkmk sometimes returns 0 even with errors

        # Detect TCK/license errors and provide actionable guidance
        tck_guidance = None
        if "at least, one framework" in output or "at least one framework" in output:
            tck_guidance = (
                "mkmk cannot find workspace frameworks. This typically occurs when "
                "the TCK environment is not properly initialized. "
                "Workaround: Use Visual Studio + RADE plugin for compilation "
                "(see TROUBLESHOOTING_FLOWCHART.md > mkmk Issues > License error)."
            )
        elif "RADE" in output and ("license" in output.lower() or "licensing" in output.lower()):
            tck_guidance = (
                "RADE license not available for CLI compilation. "
                "This is expected without a registered TCK. "
                "Workaround: Use Visual Studio manual compilation "
                "(see SKILL.md Method 3 or FAQ.md Q8)."
            )

        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        # Build verdict contract (SKILL.md > Build 结果判定): fail on non-zero
        # exit, on parsed root-cause errors, OR on any mkmk/make/syst wrapper
        # error line. Wrapper-only failures where mkmk returns 0 must not
        # pass; wrapper lines flagged cascade are excluded from error_count
        # but wrapper_error_count keeps the failure verdict intact.
        if (
            exit_code != 0
            or parsed["error_count"] > 0
            or parsed.get("wrapper_error_count", 0) > 0
        ):
            status = "failed"
            cascade_note = (
                f" (+{parsed['cascade_count']} cascaded)"
                if parsed.get("cascade_count")
                else ""
            )
            message = f"Build failed with {parsed['error_count']} error(s){cascade_note}"
        else:
            status = "success"
            message = "Build successful"

        build_result = {
            "status": status,
            "message": message,
            "entrypoint": entrypoint,
            "orchestrated_by_kernel": orchestrated_by_kernel,
            "operation": "build",
            "stage": "mkmk",
            "error_count": parsed["error_count"],
            "cascade_count": parsed.get("cascade_count", 0),
            "warning_count": parsed["warning_count"],
            # C4819 codepage noise is quarantined out of `warnings`; surface
            # just the count + files so callers know it happened (and which
            # files to save as UTF-8-with-BOM if they want it gone).
            "codepage_warning_count": parsed.get("codepage_warning_count", 0),
            "codepage_warning_files": parsed.get("codepage_warning_files", []),
            "errors": parsed["errors"],
            "warnings": parsed["warnings"],
            "suggestions": suggestions if status == "failed" else [],
            "duration": format_duration(duration),
            "duration_seconds": duration,
            "workspace": str(workspace_path),
            "options": options,
            "timestamp": start_time.isoformat(),
            "return_code": exit_code,
            "output": output,  # Raw mkmk output for repair loop to parse
        }
        # Full log lives here; CLI output drops `output` and points at
        # this file instead (see slim_result_for_cli). getattr because test
        # doubles (MemoryLogger) don't model log_path.
        log_path = getattr(logger, "log_path", None)
        if log_path is not None:
            build_result["output_log"] = str(log_path)
        if tck_guidance:
            build_result["tck_guidance"] = tck_guidance
        if audit_warning:
            build_result["telemetry_audit_warning"] = audit_warning

        # Preserve prerequisite state in the final cache entry. The completed
        # build result is cached only after post-build verification has had a
        # chance to change its status.
        build_result["prereq_workspace"] = str(_resolve_workspace_root(workspace_path))

        # Post-build verification (P1-005 fix)
        # Discover expected module names from frameworks. In module-scoped
        # builds workspace_path is the .m dir, which contains no .edu
        # subdirs — resolve to the workspace root so verify_build's DLL
        # lookup lands in the real <root>/<arch>/code/bin. But scope the
        # expected-module list to just the module being built (not every
        # module in the workspace), because a module-scoped mkmk run only
        # produces this one module's DLL.
        verify_root = _resolve_workspace_root(workspace_path)
        expected_mods = []
        if workspace_path.name.endswith(".m"):
            expected_mods.append(workspace_path.name.replace(".m", ""))
        elif workspace_path.name.endswith(".edu"):
            for mod_dir in workspace_path.iterdir():
                if mod_dir.is_dir() and mod_dir.name.endswith(".m"):
                    expected_mods.append(mod_dir.name.replace(".m", ""))
        else:
            for fw_dir in verify_root.iterdir():
                if fw_dir.is_dir() and fw_dir.name.endswith(".edu"):
                    for mod_dir in fw_dir.iterdir():
                        if mod_dir.is_dir() and mod_dir.name.endswith(".m"):
                            expected_mods.append(mod_dir.name.replace(".m", ""))

        # Determine which modules mkmk actually compiled/linked this run
        # (via '# make:  <Framework>.edu\<Module>.m...' lines). mkmk is
        # incremental: modules whose sources are unchanged are skipped and
        # legitimately keep an older DLL timestamp, so they must not be
        # held to the build_start_time staleness cutoff below. An empty
        # result here is meaningful (nothing needed rebuilding this run,
        # e.g. a no-op re-run) and must NOT be treated as "unknown" --
        # otherwise every already-up-to-date DLL in the workspace gets
        # falsely flagged as stale.
        touched_mods = sorted(set(re.findall(r"#\s*make:\s*\S+?\.edu[\\/](\S+?)\.m\b", output)))
        # Only fall back to "check everything" (None) if the output doesn't
        # even contain a compilation/link section, which means we truly
        # can't tell what mkmk did (unexpected output format).
        has_build_steps = "step: compilation" in output or "step: link1st" in output
        touched_for_verify = touched_mods if has_build_steps else None

        verify = verify_build(
            workspace_path,
            expected_modules=expected_mods if expected_mods else None,
            build_start_time=start_time,
            touched_modules=touched_for_verify,
        )
        build_result["verification"] = verify
        if status == "success" and verify.get("ok"):
            _attach_build_envelope(build_result, "success", "passed", _dll_checks(verify))
        elif status == "success":
            build_result["status"] = "failed_verification"
            build_result["message"] = f"Build compiled but verification failed: {'; '.join(verify['issues'])}"
            _attach_build_envelope(build_result, "success", "failed", _dll_checks(verify))
            logger.write(f"Post-build: {verify['issues']}")
        else:
            # mkmk already failed. verify_build still ran, but its DLL verdict
            # must not be reported as the postcondition for a failed compile.
            verify["postcondition"] = "not_run"
            _attach_build_envelope(build_result, "failed", "not_run")
            if verify["issues"]:
                logger.write(f"Post-build: {verify['issues']}")
        # Sync framework resources to Runtime View for CNEXT visibility (P2-005 fix: all frameworks)
        try:
            sync = sync_runtime_view(verify_root)
            if sync["synced"]:
                logger.write(f"Runtime View synced: {len(sync['synced'])} files")
        except Exception as e:
            # 不能静默：同步失败 = 按钮消失/无图标/旧 dico，必须留痕 (FP-13)
            logger.write(f"WARNING: Runtime View sync failed: {e}")

        # --- Change Provenance Guard Audit Hook (Step 2-D.1) ---
        try:
            from provenance_guard import (
                ProvenanceAuditState,
                build_audit_summary,
                capture_source_snapshot,
                compute_change_provenance,
                validate_provenance_inputs,
            )

            is_valid, err_reason = validate_provenance_inputs(
                baseline_snapshot=baseline_snapshot,
                expected_changes=expected_changes,
                pre_existing_dirty=pre_existing_dirty,
            )
            if not is_valid:
                # 零 I/O：输入不合法或缺失时直接生成 NOT_EVALUATED 摘要，不扫描磁盘
                build_result["provenance_audit"] = build_audit_summary(
                    audit_state=ProvenanceAuditState.NOT_EVALUATED,
                    reason=err_reason,
                )
            else:
                # 仅在输入结构完整有效时才采集物理磁盘快照并执行比对
                current_snap = capture_source_snapshot(verify_root)
                prov_res = compute_change_provenance(
                    baseline_snapshot=baseline_snapshot,
                    current_snapshot=current_snap,
                    expected_changes=expected_changes,
                    pre_existing_dirty=pre_existing_dirty,
                )
                build_result["provenance_audit"] = build_audit_summary(
                    audit_state=ProvenanceAuditState.EVALUATED,
                    reason="evaluation_completed",
                    prov_result=prov_res,
                )
        except Exception as e:
            # 异常隔离：绝不破坏构建主干，仅在审计字典标为 FAILED
            logger.write(f"WARNING: Provenance audit evaluation failed with {type(e).__name__}")
            from provenance_guard import ProvenanceAuditState, build_audit_summary
            build_result["provenance_audit"] = build_audit_summary(
                audit_state=ProvenanceAuditState.FAILED,
                reason="internal_audit_exception",
                error_type=type(e).__name__,
            )

        # Associate build result with active maintenance context if present and authorized (P3-A.1 / P3-A.2)
        if _should_attach_maintenance():
            try:
                from maintenance_context import attach_build_result
                attach_build_result(verify_root, build_result, target_module=effective_target_module)
                build_result["attached_to_maintenance"] = True
            except Exception as e:
                logger.write(f"Maintenance context association non-blocking warning: {e}")
        else:
            build_result["attached_to_maintenance"] = False
            logger.write("Maintenance context association skipped (standalone / unattached build).")

        cache.save(build_result)

        logger.write(
            f"Status: {build_result['status']} | Errors: {parsed['error_count']} | Duration: {format_duration(duration)}"
        )
        return build_result

    except subprocess.TimeoutExpired:
        res = error_result(
            f"Build timeout after {timeout} seconds",
            timeout=timeout,
            entrypoint=entrypoint,
            orchestrated_by_kernel=orchestrated_by_kernel,
            operation="build",
        )
        from provenance_guard import ProvenanceAuditState, build_audit_summary
        res["provenance_audit"] = build_audit_summary(
            audit_state=ProvenanceAuditState.NOT_EVALUATED,
            reason="build_timeout",
        )
        if _should_attach_maintenance():
            try:
                from maintenance_context import attach_build_result
                attach_build_result(resolved_root, res, target_module=effective_target_module)
                res["attached_to_maintenance"] = True
            except Exception as e:
                logger.write(f"Maintenance context association non-blocking warning: {e}")
        else:
            res["attached_to_maintenance"] = False
            logger.write("Maintenance context association skipped (standalone / unattached build).")
        return _attach_build_envelope(res, "error", "not_run")
    except Exception as e:
        res = error_result(
            f"Build exception: {e}",
            exception=str(e),
            entrypoint=entrypoint,
            orchestrated_by_kernel=orchestrated_by_kernel,
            operation="build",
        )
        from provenance_guard import ProvenanceAuditState, build_audit_summary
        res["provenance_audit"] = build_audit_summary(
            audit_state=ProvenanceAuditState.NOT_EVALUATED,
            reason="build_exception",
        )
        if _should_attach_maintenance():
            try:
                from maintenance_context import attach_build_result
                attach_build_result(resolved_root, res, target_module=effective_target_module)
                res["attached_to_maintenance"] = True
            except Exception as e:
                logger.write(f"Maintenance context association non-blocking warning: {e}")
        else:
            res["attached_to_maintenance"] = False
            logger.write("Maintenance context association skipped (standalone / unattached build).")
        return _attach_build_envelope(res, "error", "not_run")
    finally:
        # Clean up temp .bat generated by build_time_command
        try:
            build_bat = getattr(caa_env, "_build_bat", None)
            if build_bat and build_bat.exists():
                build_bat.unlink()
        except Exception:
            pass


def _verification_envelope(status: str, checks: Optional[List[dict]] = None) -> dict:
    return {"status": status, "checks": checks or []}


def _dll_checks(verify: dict) -> List[dict]:
    """Turn verify_build issues into checks without inventing a second verdict."""
    issues = list(verify.get("issues") or [])
    if not issues and verify.get("ok"):
        return [{"name": "dll", "status": "passed"}]
    return [
        {"name": "dll", "status": "failed", "detail": issue}
        for issue in issues
    ]


def _attach_build_envelope(result: dict, execution_status: str, verification_status: str, checks: Optional[List[dict]] = None) -> dict:
    """Add the P5 envelope without replacing the legacy verify_build dict."""
    result["execution"] = {"status": execution_status}
    legacy = result.get("verification")
    if isinstance(legacy, dict) and ("dlls" in legacy or "ok" in legacy or "issues" in legacy):
        legacy["envelope_status"] = verification_status
        legacy["checks"] = checks or []
    else:
        result["verification"] = _verification_envelope(verification_status, checks)
    return result


def error_result(message: str, **kwargs) -> dict:
    return {
        "status": "error",
        "message": message,
        "error_count": 0,
        "warning_count": 0,
        "errors": [],
        "operation": kwargs.pop("operation", "build"),
        "stage": kwargs.pop("stage", "error"),
        **kwargs,
    }


# ─── Named Build Functions (AI-Friendly) ──────────────────────────


# NOTE: mkmk's usage line is:
#   mkmk [-W WSPath] [-a|-lFW FWlist|framework [framework]|module [module]]
#        [[-g|-ge]|-w|-dev] [-u] ...
# '-a' (or an explicit framework/module name) is a MANDATORY target
# selector, not optional. Flags like '-u' (reset persistent options) and
# '-g' (debug mode) are modifiers only — passing them alone, without a
# target selector, makes mkmk print the misleading
# "must be executed in a workspace containing, at least, one framework"
# error (it's actually a missing-target error, not a real "no framework"
# problem). All whole-workspace build helpers below must therefore always
# include '-a'. Also note mkmk 5.28's documented 'mkmk -help' usage line has
# no '-n' (dry-run) or '-c' (clean) option; '-n' is rejected outright as an
# illegal option ('illegal option -- n'). '-c' is silently accepted (no
# error) but does not appear in the documented option list, so its actual
# effect is unverified/undocumented — clean_build() below therefore relies
# on '-u' (reset persistent compile options) for a full rebuild instead of
# depending on '-c'. dry_run_build() uses '-a -nobuild' (parse/graph update only,
# no actual compilation) to achieve the same effect.


def incremental_build(
    workspace_path: Path,
    timeout: int = 600,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: Optional[str] = None,
    attach_to_maintenance: bool = False,
    baseline_snapshot: Optional[Dict[str, str]] = None,
    expected_changes: Optional[List[Any]] = None,
    pre_existing_dirty: Optional[List[str]] = None,
) -> dict:
    """Incremental build (mkmk -u -a) — most common"""
    return build_workspace(
        workspace_path, "-u -a", timeout,
        entrypoint=entrypoint, orchestrated_by_kernel=orchestrated_by_kernel,
        target_module=target_module,
        attach_to_maintenance=attach_to_maintenance,
        baseline_snapshot=baseline_snapshot,
        expected_changes=expected_changes,
        pre_existing_dirty=pre_existing_dirty,
    )


def full_build(
    workspace_path: Path,
    timeout: int = 1200,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: Optional[str] = None,
    attach_to_maintenance: bool = False,
    baseline_snapshot: Optional[Dict[str, str]] = None,
    expected_changes: Optional[List[Any]] = None,
    pre_existing_dirty: Optional[List[str]] = None,
) -> dict:
    """Full rebuild (mkmk -a)"""
    return build_workspace(
        workspace_path, "-a", timeout,
        entrypoint=entrypoint, orchestrated_by_kernel=orchestrated_by_kernel,
        target_module=target_module,
        attach_to_maintenance=attach_to_maintenance,
        baseline_snapshot=baseline_snapshot,
        expected_changes=expected_changes,
        pre_existing_dirty=pre_existing_dirty,
    )


def clean_build(
    workspace_path: Path,
    timeout: int = 1200,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: Optional[str] = None,
    attach_to_maintenance: bool = False,
    baseline_snapshot: Optional[Dict[str, str]] = None,
    expected_changes: Optional[List[Any]] = None,
    pre_existing_dirty: Optional[List[str]] = None,
) -> dict:
    """Clean then build (mkmk -a -u) — '-u' resets persistent compile options"""
    return build_workspace(
        workspace_path, "-a -u", timeout,
        entrypoint=entrypoint, orchestrated_by_kernel=orchestrated_by_kernel,
        target_module=target_module,
        attach_to_maintenance=attach_to_maintenance,
        baseline_snapshot=baseline_snapshot,
        expected_changes=expected_changes,
        pre_existing_dirty=pre_existing_dirty,
    )


def debug_build(
    workspace_path: Path,
    timeout: int = 600,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: Optional[str] = None,
    attach_to_maintenance: bool = False,
    baseline_snapshot: Optional[Dict[str, str]] = None,
    expected_changes: Optional[List[Any]] = None,
    pre_existing_dirty: Optional[List[str]] = None,
) -> dict:
    """Debug mode build (mkmk -a -g)"""
    return build_workspace(
        workspace_path, "-a -g", timeout,
        entrypoint=entrypoint, orchestrated_by_kernel=orchestrated_by_kernel,
        target_module=target_module,
        attach_to_maintenance=attach_to_maintenance,
        baseline_snapshot=baseline_snapshot,
        expected_changes=expected_changes,
        pre_existing_dirty=pre_existing_dirty,
    )


def dry_run_build(
    workspace_path: Path,
    timeout: int = 60,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: Optional[str] = None,
    attach_to_maintenance: bool = False,
    baseline_snapshot: Optional[Dict[str, str]] = None,
    expected_changes: Optional[List[Any]] = None,
    pre_existing_dirty: Optional[List[str]] = None,
) -> dict:
    """Dry run — update mkmk data/graph without compiling (mkmk -a -nobuild).
    mkmk has no '-n' flag; '-nobuild' is the real equivalent."""
    return build_workspace(
        workspace_path, "-a -nobuild", timeout,
        entrypoint=entrypoint, orchestrated_by_kernel=orchestrated_by_kernel,
        target_module=target_module,
        attach_to_maintenance=attach_to_maintenance,
        baseline_snapshot=baseline_snapshot,
        expected_changes=expected_changes,
        pre_existing_dirty=pre_existing_dirty,
    )


def create_runtime_view(
    workspace_path: Path,
    overwrite: bool = False,
    architecture: Optional[str] = None,
) -> dict:
    """Create/update Runtime View (mkCreateRuntimeView) + copy dictionaries.

    Historic authority implementation for Runtime View generation.
    Supports safe overwrite with automatic rollback, architecture steering,
    and post-creation target verification.
    """
    import shutil
    import time
    import os

    workspace_path = _resolve_workspace_root(workspace_path)
    caa_env = CAAEnvironment()
    arch = architecture or caa_env.get_architecture() or "win_b64"
    rt_dir = workspace_path / arch

    # Check existence and handle overwrite safely
    backup_dir = None
    if rt_dir.exists():
        if not overwrite:
            return {
                "status": "exists",
                "message": f"Runtime View already exists at {arch}",
                "created": False,
                "runtime": arch,
                "runtime_path": str(rt_dir),
            }
        else:
            backup_dir = rt_dir.with_name(f".{arch}_backup_{int(time.time() * 1000)}")
            try:
                rt_dir.rename(backup_dir)
            except Exception as e:
                return error_result(f"Failed to safely stage existing Runtime View for overwrite: {e}")

    # Set architecture steering in environment if explicitly requested
    old_arch_env = os.environ.get("MKMK_ARCH")
    result = None
    try:
        if architecture:
            os.environ["MKMK_ARCH"] = architecture
        result = _exec_build_cmd("mkCreateRuntimeView", workspace_path)

        runtime_created = rt_dir.is_dir() and (rt_dir / "code").is_dir()
        cmd_ok = isinstance(result, dict) and result.get("status") in ("success", "ok")

        if runtime_created and cmd_ok:
            # mkCreateRuntimeView may skip dictionary copy — ensure it manually for target arch
            _copy_dictionaries_to_runtime(workspace_path, arch=arch)
            if backup_dir and backup_dir.exists():
                try:
                    shutil.rmtree(backup_dir, ignore_errors=True)
                except Exception:
                    pass

            return {
                "status": "success",
                "message": f"Runtime View created successfully at {arch}",
                "created": True,
                "runtime": arch,
                "runtime_path": str(rt_dir),
                "command_result": result,
            }
        else:
            # Rollback previous runtime view if command failed or runtime structure incomplete
            rollback_failed = False
            rollback_error = None
            if backup_dir and backup_dir.exists():
                try:
                    if rt_dir.exists():
                        shutil.rmtree(rt_dir, ignore_errors=True)
                    backup_dir.rename(rt_dir)
                except Exception as rollback_err:
                    rollback_failed = True
                    rollback_error = str(rollback_err)

            cmd_status = result.get("status") if isinstance(result, dict) else None
            final_status = cmd_status if cmd_status in ("error", "timeout") else "failed"
            base_err = (
                result.get("message")
                if isinstance(result, dict) and result.get("message")
                else f"Failed to create Runtime View at {arch}: command failed or incomplete structure"
            )
            if rollback_failed:
                err_msg = f"{base_err}. CRITICAL: previous Runtime View could not be restored automatically from backup '{backup_dir}': {rollback_error}"
            else:
                err_msg = base_err

            res_dict = {
                "status": final_status,
                "message": err_msg,
                "created": False,
                "runtime": arch,
                "runtime_path": str(rt_dir),
                "command_result": result,
            }
            if rollback_failed:
                res_dict["rollback_failed"] = True
                res_dict["rollback_error"] = rollback_error
            return res_dict
    except Exception as e:
        # Full exception safety: rollback staged backup if unhandled exception occurs
        rollback_failed = False
        rollback_error = None
        if backup_dir and backup_dir.exists():
            try:
                if rt_dir.exists():
                    shutil.rmtree(rt_dir, ignore_errors=True)
                backup_dir.rename(rt_dir)
            except Exception as rollback_err:
                rollback_failed = True
                rollback_error = str(rollback_err)
        err_msg = f"Exception during Runtime View creation at {arch}: {e}"
        if rollback_failed:
            err_msg += f". CRITICAL: previous Runtime View could not be restored automatically from backup '{backup_dir}': {rollback_error}"
        res_dict = error_result(err_msg)
        if rollback_failed:
            res_dict["rollback_failed"] = True
            res_dict["rollback_error"] = rollback_error
        return res_dict
    finally:
        if architecture:
            if old_arch_env is not None:
                os.environ["MKMK_ARCH"] = old_arch_env
            else:
                os.environ.pop("MKMK_ARCH", None)


def _copy_dictionaries_to_runtime(workspace_path: Path, arch: str = "win_b64") -> List[str]:
    """Copy all framework dictionaries to Runtime View's code/dictionary/"""
    import shutil
    workspace_path = _resolve_workspace_root(workspace_path)
    rv_dict = workspace_path / arch / "code" / "dictionary"
    copied = []
    for dico in workspace_path.rglob("CNext/code/dictionary/*.dico"):
        if dico.is_file() and not any(part.startswith(".") for part in dico.parts):
            rv_dict.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dico, rv_dict / dico.name)
            copied.append(f"dictionary/{dico.name}")
    return copied


def multi_create_runtime_view(workspace_path: Path) -> dict:
    """Multi Runtime View (mkMultiCreateRuntimeView)"""
    return _exec_build_cmd("mkMultiCreateRuntimeView", workspace_path)


# ─── Workspace ────────────────────────────────────────────────────


def workspace_info(workspace_path: Path) -> dict:
    """Show workspace info (mkwhereami + mkreadcpd)"""
    return _exec_build_cmd("mkwhereami & mkreadcpd", workspace_path)


def workspace_where(workspace_path: Path) -> dict:
    """Show current workspace location (mkwhereami)"""
    return _exec_build_cmd("mkwhereami", workspace_path)


def workspace_config(workspace_path: Path) -> dict:
    """Read workspace config (mkreadcpd)"""
    return _exec_build_cmd("mkreadcpd", workspace_path)


def workspace_module_info(workspace_path: Path, module: str = None) -> dict:
    """Read module info (mkreadms)"""
    cmd = f"mkreadms {module}" if module else "mkreadms"
    return _exec_build_cmd(cmd, workspace_path)


# ─── Framework ────────────────────────────────────────────────────


def update_framework(workspace_path: Path) -> dict:
    """Update Framework (MkUpToDateAFramework)"""
    return _exec_build_cmd("MkUpToDateAFrameworkM", workspace_path)


def copy_framework(workspace_path: Path, args: str = "") -> dict:
    """Copy Framework (MkCopyFw)"""
    return _exec_build_cmd(f"MkCopyFw {args}".strip(), workspace_path)


def remove_framework(workspace_path: Path, fw_name: str = "") -> dict:
    """Remove Framework (MkRemoveAFramework or mkRmFw)"""
    cmd = f"MkRemoveAFrameworkM {fw_name}" if fw_name else "mkRmFw"
    return _exec_build_cmd(cmd, workspace_path)


# ─── Dependency & Prerequisite ────────────────────────────────────


def dependency_analysis(workspace_path: Path) -> dict:
    """Run dependency analysis (mkmkdepend)"""
    return _exec_build_cmd("mkmkdepend", workspace_path)


def impact_analysis(workspace_path: Path) -> dict:
    """Run impact analysis (mkmkimpact)"""
    return _exec_build_cmd("mkmkimpact", workspace_path)


def get_prerequisite(workspace_path: Path, target: str = "") -> dict:
    """View prerequisite (mkGetPreq)"""
    cmd = f"mkGetPreq {target}" if target else "mkGetPreq"
    return _exec_build_cmd(cmd, workspace_path)


def setup_prerequisite_path(workspace_path: Path, catia_install: str = None) -> dict:
    """
    Set up prerequisite workspace path (mkGetPreq -p).
    Links the CAA workspace to the CATIA installation so mkmk can
    find system frameworks (BSFBuildtimeData, System, etc.).
    
    Equivalent to: mkGetPreq -p "C:/Program Files/Dassault Systemes/B28;"
    """
    if not catia_install:
        from env import CAAEnvironment
        env = CAAEnvironment()
        env.load_config()
        catia_install = env.config.get("CATIA_INSTALL", "")
    if not catia_install:
        return error_result("CATIA installation path not configured")
    cmd = f'mkGetPreq -p "{catia_install};"'
    result = _exec_build_cmd(cmd, workspace_path)
    # Exit code 5 means already configured — non-fatal
    if result.get("status") == "failed" and result.get("exit_code") == 5:
        result["status"] = "success"
        result["message"] = "Prerequisite already configured"
        result["exit_code"] = 0
    return result


def print_prerequisite(workspace_path: Path, target: str = "") -> dict:
    """Print prerequisite tree (mkPrintPreq)"""
    cmd = f"mkPrintPreq {target}" if target else "mkPrintPreq"
    return _exec_build_cmd(cmd, workspace_path)


# ─── IdentityCard ─────────────────────────────────────────────────


def create_identity_card(workspace_path: Path, fw_name: str = "") -> dict:
    """Create IdentityCard (mkCreateIC)"""
    cmd = f"mkCreateIC {fw_name}" if fw_name else "mkCreateIC"
    return _exec_build_cmd(cmd, workspace_path)


# ─── Documentation ────────────────────────────────────────────────


def generate_cpp_doc(workspace_path: Path) -> dict:
    """Generate C++ documentation (mkmancpp)"""
    return _exec_build_cmd("mkmancpp", workspace_path)


def generate_idl_doc(workspace_path: Path) -> dict:
    """Generate IDL documentation (mkmanidl)"""
    return _exec_build_cmd("mkmanidl", workspace_path)


def extract_methods(workspace_path: Path) -> dict:
    """Extract method prototypes (mkGetMethodsProto)"""
    return _exec_build_cmd("mkGetMethodsProto", workspace_path)


# ─── Export ───────────────────────────────────────────────────────


def export_symbols(workspace_path: Path, dll: str = "") -> dict:
    """Export DLL symbols (mkexportsymbols)"""
    cmd = f"mkexportsymbols {dll}" if dll else "mkexportsymbols"
    return _exec_build_cmd(cmd, workspace_path)


# ─── Utility ──────────────────────────────────────────────────────


def mkmk_version(workspace_path: Path = None) -> dict:
    """Show mkmk version (mkmkversion)"""
    return _exec_build_cmd("mkmkversion", workspace_path or Path("."))


def run_executable(workspace_path: Path, target: str = "") -> dict:
    """Run executable in build environment (mkrun)"""
    cmd = f"mkrun {target}" if target else "mkrun"
    return _exec_build_cmd(cmd, workspace_path)


def register_vs(workspace_path: Path) -> dict:
    """Register VS integration (mkManageDevenvReg)"""
    return _exec_build_cmd("mkManageDevenvReg", workspace_path)


def build_with_threads(
    workspace_path: Path,
    threads: int = 8,
    timeout: int = 600,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: Optional[str] = None,
    attach_to_maintenance: bool = False,
    baseline_snapshot: Optional[Dict[str, str]] = None,
    expected_changes: Optional[List[Any]] = None,
    pre_existing_dirty: Optional[List[str]] = None,
) -> dict:
    """Multi-threaded build (mkmk -a -j N) — '-a' is the mandatory target selector"""
    return build_workspace(
        workspace_path, f"-a -j {threads}", timeout,
        entrypoint=entrypoint, orchestrated_by_kernel=orchestrated_by_kernel,
        target_module=target_module,
        attach_to_maintenance=attach_to_maintenance,
        baseline_snapshot=baseline_snapshot,
        expected_changes=expected_changes,
        pre_existing_dirty=pre_existing_dirty,
    )


def _exec_build_cmd(command: str, workspace_path: Path, timeout: int = 300) -> dict:
    """Execute a generic Build Time command"""
    import subprocess
    import tempfile
    from datetime import datetime

    resolved_root = _resolve_workspace_root(workspace_path) if workspace_path else None
    logger = Logger("build.log", workspace_root=resolved_root)
    start_time = datetime.now()
    logger.write(f"Running: {command}")

    caa_env = CAAEnvironment()
    if not caa_env.load_config():
        return error_result("Failed to load CAA configuration")

    try:
        cmd, cmd_display = caa_env.run_command(command, str(workspace_path))
        logger.write(f"Command: {cmd_display}")
    except FileNotFoundError as e:
        return error_result(str(e))

    # Use NamedTemporaryFile for atomic temp file creation (P2-008 fix)
    tmpf = tempfile.NamedTemporaryFile(suffix=".tmp", prefix="mkmk_cmd_", delete=False)
    batf = tempfile.NamedTemporaryFile(suffix=".bat", prefix="mkmk_cmd_", delete=False)
    tmpfile = Path(tmpf.name); batfile = Path(batf.name)
    tmpf.close(); batf.close()  # Close handles — we'll read/write manually

    try:
        bat_content = f'@echo off\r\n{cmd_display} > "{tmpfile}" 2>&1\r\necho EXIT_CODE=%ERRORLEVEL% >> "{tmpfile}"\r\n'
        # newline="" prevents Path.write_text's default \n -> \r\n translation
        # from doubling the \r\n already embedded in bat_content, which
        # produces malformed \r\r\n line endings (see env.py build_time_command
        # for the full explanation of the corruption this caused).
        with open(batfile, "w", encoding="ascii", newline="") as bf:
            bf.write(bat_content)

        result = subprocess.run(
            ["cmd", "/c", str(batfile)],
            capture_output=True,
            timeout=timeout,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )

        try:
            output = _decode_mkmk_output(tmpfile.read_bytes())
        except Exception:
            output = _decode_mkmk_output(result.stdout) + "\n" + _decode_mkmk_output(
                result.stderr
            )

        logger.write(output[:2000])

        exit_code = result.returncode
        for line in output.split("\n"):
            if line.startswith("EXIT_CODE="):
                try:
                    exit_code = int(line.split("=")[1].strip())
                except ValueError:
                    pass

        duration = (datetime.now() - start_time).total_seconds()

        return {
            "status": "success" if exit_code == 0 else "failed",
            "message": f"Command completed with exit code {exit_code}",
            "command": command,
            "exit_code": exit_code,
            "duration_seconds": duration,
            "output_tail": output[-500:] if len(output) > 500 else output,
        }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "message": f"Command timed out after {timeout}s", "command": command}
    except Exception as e:
        return error_result(f"Command exception: {e}")
    finally:
        if tmpfile.exists():
            tmpfile.unlink()
        if batfile.exists():
            batfile.unlink()


def main():
    parser = argparse.ArgumentParser(
        description="Build CATIA CAA workspace",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Examples:\n  python build.py                                    # build current workspace\n  python build.py D:\\workspace\\MyFw.edu             # build specific framework\n  python build.py . -g                                  # build with debug info\n  python build.py ./CAAAutoColor.edu/CAAAutoColorCmd.m  # module-scoped build\n  python build.py --timeout 1200",
    )
    parser.add_argument(
        "workspace", nargs="?", default=".", help="Workspace path (default: current)"
    )
    parser.add_argument(
        "options", nargs="?", default="-u -a", help="mkmk options (default: -u -a)"
    )
    parser.add_argument(
        "--timeout", type=int, default=600, help="Timeout in seconds (default: 600)"
    )
    parser.add_argument(
        "--module", "-m", default=None, help="Target module name (e.g. CAABOMToolCmd.m)"
    )
    parser.add_argument(
        "--skip-gate",
        action="store_true",
        help="Skip the pre-build static verification gate (fabricated API check)",
    )
    parser.add_argument(
        "--full-output",
        action="store_true",
        help="Include the full raw mkmk log in the JSON (default: tail only; "
        "full log is always in the build.log pointed to by output_log)",
    )
    # mkmk options are positional values that begin with '-'. parse_known_args
    # keeps the documented `build.py <workspace> -a` form usable without
    # requiring callers to know argparse's `--` escape convention.
    args, unknown = parser.parse_known_args()
    if unknown:
        if args.options != "-u -a" or len(unknown) != 1:
            parser.error("unrecognized arguments: " + " ".join(unknown))
        args.options = unknown[0]

    result = build_workspace(
        Path(args.workspace).resolve(), args.options, args.timeout,
        skip_gate=args.skip_gate,
        entrypoint="python_cli",
        orchestrated_by_kernel=False,
        target_module=args.module,
    )
    if not args.full_output:
        result = slim_result_for_cli(result)
    output_json(result, exit_code=0 if result["status"] == "success" else 1)


if __name__ == "__main__":
    main()
