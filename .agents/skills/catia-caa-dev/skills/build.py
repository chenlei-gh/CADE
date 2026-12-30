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
import base64
import ctypes
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Make this importable as `from build import build_workspace` regardless of
# caller cwd/sys.path (a bare relative `from env import ...` below only
# works if skills/ happens to already be on sys.path -- true when run as
# `python build.py` from inside skills/, or via cade.py which does this
# same insert, but NOT true for a direct python-binding import from an
# arbitrary cwd; see capabilities.yaml python: build.build_workspace).
sys.path.insert(0, str(Path(__file__).parent))

from env import CAAEnvironment
from parser import parse_mkmk_output
from utils import Cache, Logger, format_duration, output_json, read_text_strict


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

    def _safe_sha256(path: Path) -> Optional[str]:
        try:
            import hashlib
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    dll_entries = []
    for d in dlls:
        entry = {"name": d.name, "size": d.stat().st_size}
        digest = _safe_sha256(d)
        if digest:
            entry["sha256"] = digest
        dll_entries.append(entry)

    return {
        "dll_count": len(dlls),
        "dlls": dll_entries,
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


# ─── Feature Catalog (.osm -> .CATfct) Compilation (MFF-2.3) ─────

_CATFCT_CLIENT_ID_MARKER = b"ZnVsbF9hY2Nlc3NfcGFzc3dvcmQ\x0e\x00\x00\x00"
_CATFCT_CLIENT_ID_PREFIX = b"ZnVsbF9hY2Nlc3NfcGFzc3dvcmQ"


def _get_windows_csidl_paths() -> Dict[str, str]:
    """Resolve Windows CSIDL_* paths used by CATEnv files without relying on shell expansion."""
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    local_appdata = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    personal = str(Path.home() / "Documents")
    if sys.platform == "win32":
        try:
            buf = ctypes.create_unicode_buffer(260)
            shell32 = ctypes.windll.shell32
            for csidl, key in ((0x001A, "APPDATA"), (0x001C, "LOCAL_APPDATA"), (0x0005, "PERSONAL")):
                if shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
                    if key == "APPDATA":
                        appdata = buf.value
                    elif key == "LOCAL_APPDATA":
                        local_appdata = buf.value
                    elif key == "PERSONAL":
                        personal = buf.value
        except Exception:
            pass
    tmpdir = os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
    return {
        "CSIDL_APPDATA": appdata,
        "CSIDL_LOCAL_APPDATA": local_appdata,
        "CSIDL_PERSONAL": personal,
        "DSKEY_TMPDIR": tmpdir,
    }


def _expand_catenv_tokens(value: str, csidl_map: Dict[str, str]) -> str:
    """Expand CSIDL_*, DSKEY_TMPDIR, and %VAR% placeholders in a CATEnv value."""
    expanded = value.strip()
    for token, replacement in csidl_map.items():
        if token in expanded:
            expanded = expanded.replace(token, replacement)

    def _replace_pct(m: re.Match) -> str:
        var_name = m.group(1)
        return os.environ.get(var_name, "")

    expanded = re.sub(r"%([^%]+)%", _replace_pct, expanded)
    return expanded


def _resolve_p3_runtime_settings(caa_env: CAAEnvironment) -> Dict[str, str]:
    """Resolve CATIA_P3 runtime settings (CATUserSettingPath, CATTemp, CATErrorLog, etc.).

    Uses CATIA_P3*.txt (never CAA_RADE / CATSettings\\RADE, which causes
    CATfctEditorAssistant to fail with RC=18). Ensures parent directories exist,
    treating CATErrorLog as a *file* path (creating .parent only).
    """
    csidl_map = _get_windows_csidl_paths()
    catenv_dir = Path(caa_env.get_catenv_dir())
    user_catenv = Path(csidl_map["CSIDL_APPDATA"]) / "DassaultSystemes" / "CATEnv"

    candidates: List[Path] = []
    ver = (caa_env.config.get("CATIA_VERSION") or "").strip()
    default_env = ""
    try:
        default_env = caa_env.get_default_env() or ""
    except Exception:
        pass

    for base_dir in (catenv_dir, user_catenv):
        if not base_dir.exists():
            continue
        txt_files = sorted(
            f for f in base_dir.glob("*.txt")
            if f.is_file() and "RADE" not in f.name.upper() and "CATIA_P3" in f.name.upper()
        )
        # Rank exact default env or matching version first
        txt_files.sort(
            key=lambda p: (
                0 if (default_env and p.stem.lower() == default_env.lower()) else 1,
                0 if (ver and ver.upper() in p.name.upper()) else 1,
                p.name.lower(),
            )
        )
        candidates.extend(txt_files)

    wanted_keys = {
        "CATUserSettingPath",
        "CATReferenceSettingPath",
        "CATTemp",
        "CATErrorLog",
        "CATReport",
        "USER_HOME",
        "CATMetasearchPath",
        "CATW3PublishPath",
        "CATSharedWorkbookPath",
    }
    settings: Dict[str, str] = {}
    for fpath in candidates:
        try:
            content = read_text_strict(fpath)
        except (OSError, UnicodeDecodeError):
            continue
        parsed_any = False
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("!") or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            if key in wanted_keys:
                settings[key] = _expand_catenv_tokens(val, csidl_map)
                parsed_any = True
        if parsed_any and settings.get("CATUserSettingPath"):
            break

    default_settings_dir = str(Path(csidl_map["CSIDL_APPDATA"]) / "DassaultSystemes" / "CATSettings")
    user_setting = settings.get("CATUserSettingPath", "")
    if not user_setting or "RADE" in user_setting.upper():
        settings["CATUserSettingPath"] = default_settings_dir

    settings.setdefault("CATTemp", str(Path(csidl_map["CSIDL_LOCAL_APPDATA"]) / "DassaultSystemes" / "CATTemp"))
    settings.setdefault("CATReport", str(Path(csidl_map["CSIDL_LOCAL_APPDATA"]) / "DassaultSystemes" / "CATReport"))
    settings.setdefault("CATErrorLog", str(Path(settings["CATTemp"]) / "error.log"))
    settings.setdefault("USER_HOME", csidl_map["CSIDL_PERSONAL"])

    dir_keys = ("CATUserSettingPath", "CATTemp", "CATReport", "USER_HOME")
    for dk in dir_keys:
        val = settings.get(dk)
        if val:
            try:
                Path(val).mkdir(parents=True, exist_ok=True)
            except OSError:
                pass

    err_log = settings.get("CATErrorLog")
    if err_log:
        try:
            err_path = Path(err_log)
            # CATErrorLog is a file path (e.g. .../CATTemp/error.log); create parent only.
            err_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    return settings


def _extract_client_id_from_catfct(fct_path: Path) -> Optional[str]:
    """Extract embedded client_id from an existing .CATfct binary.

    B28 stores the client id under base64 key `ZnVsbF9hY2Nlc3NfcGFzc3dvcmQ`
    (`full_access_password`) + 4-byte tag + 4-byte little-endian length `n` +
    base64 payload (which may omit `=` padding and be followed by `#\\x00`).
    """
    try:
        data = fct_path.read_bytes()
    except OSError:
        return None

    pos = data.find(_CATFCT_CLIENT_ID_MARKER)
    len_offset = pos + len(_CATFCT_CLIENT_ID_MARKER) if pos != -1 else -1
    if pos == -1:
        pos = data.find(_CATFCT_CLIENT_ID_PREFIX)
        if pos == -1:
            return None
        len_offset = pos + len(_CATFCT_CLIENT_ID_PREFIX) + 4

    if len_offset + 4 > len(data):
        return None

    payload_len = struct.unpack_from("<I", data, len_offset)[0]
    if payload_len == 0 or payload_len > 256:
        return None

    start = len_offset + 4
    if start + payload_len > len(data):
        return None

    raw_b64 = data[start : start + payload_len]
    cleaned = raw_b64.rstrip(b"\x00#").strip()
    if not cleaned:
        return None

    pad = (-len(cleaned)) % 4
    if pad:
        cleaned = cleaned + (b"=" * pad)

    try:
        decoded = base64.b64decode(cleaned, validate=True).decode("utf-8", errors="strict").strip()
        return decoded or None
    except Exception:
        return None


def _split_cpp_args(arg_str: str) -> List[str]:
    """Split C++ function arguments respecting parentheses and string literals."""
    args: List[str] = []
    cur: List[str] = []
    depth = 0
    in_str = False
    escape = False
    for ch in arg_str:
        if escape:
            cur.append(ch)
            escape = False
            continue
        if in_str:
            cur.append(ch)
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            cur.append(ch)
        elif ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            if depth > 0:
                depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        args.append(tail)
    return args


def _resolve_cpp_string_expr(expr: str, source_before: str) -> Optional[str]:
    """Resolve a C++ string literal, CATUnicodeString(\"...\"), or local string variable."""
    s = expr.strip()
    m_lit = re.fullmatch(r'(?:CATUnicodeString\s*\(\s*)?"([^"]+)"(?:\s*\))?', s)
    if m_lit:
        return m_lit.group(1)

    m_ident = re.fullmatch(r"[A-Za-z_]\w*", s)
    if not m_ident:
        return None
    var = m_ident.group(0)

    patterns = [
        re.compile(rf'\b{re.escape(var)}\s*=\s*(?:CATUnicodeString\s*\(\s*)?"([^"]+)"(?:\s*\))?'),
        re.compile(rf'\b{re.escape(var)}\s*\(\s*"([^"]+)"\s*\)'),
        re.compile(rf'#define\s+{re.escape(var)}\s+"([^"]+)"'),
    ]
    best_pos = -1
    best_val: Optional[str] = None
    for pat in patterns:
        for m in pat.finditer(source_before):
            if m.start() > best_pos:
                best_pos = m.start()
                best_val = m.group(1)
    return best_val


def _extract_client_id_from_sources(fw_dir: Path, catalog_filename: str) -> Optional[str]:
    """Extract client_id for `catalog_filename` from CATOsmSUHandler calls in `fw_dir`."""
    cat_stem = Path(catalog_filename).stem
    skip_dirs = {"LocalGenerated", "Objects", "CNext", ".git"}
    src_files: List[Path] = []
    for ext in ("*.cpp", "*.h", "*.hpp"):
        for p in sorted(fw_dir.rglob(ext)):
            if any(part in skip_dirs for part in p.relative_to(fw_dir).parts):
                continue
            src_files.append(p)

    call_re = re.compile(r"\bCATOsmSUHandler\b(?:\s+[A-Za-z_]\w*)?\s*\(")
    weak_matches: List[str] = []

    for sf in src_files:
        try:
            text = read_text_strict(sf)
        except (OSError, UnicodeDecodeError):
            continue
        for m in call_re.finditer(text):
            open_paren = m.end() - 1
            depth = 0
            in_str = False
            escape = False
            close_paren = -1
            for idx in range(open_paren, len(text)):
                ch = text[idx]
                if escape:
                    escape = False
                    continue
                if in_str:
                    if ch == "\\":
                        escape = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        close_paren = idx
                        break
            if close_paren == -1:
                continue

            arg_str = text[open_paren + 1 : close_paren]
            args = _split_cpp_args(arg_str)
            prefix = text[: m.start()]

            if len(args) >= 3:
                storage = _resolve_cpp_string_expr(args[2], prefix)
                cid = _resolve_cpp_string_expr(args[1], prefix)
                if cid:
                    if storage and (
                        storage.lower() == catalog_filename.lower()
                        or Path(storage).stem.lower() == cat_stem.lower()
                    ):
                        return cid
                    if storage is None:
                        weak_matches.append(cid)
            elif len(args) == 2:
                ident = _resolve_cpp_string_expr(args[0], prefix)
                cid = _resolve_cpp_string_expr(args[1], prefix)
                if cid and ident and "@" in ident:
                    cat_part = ident.split("@", 1)[1].replace("`", "").strip()
                    if (
                        cat_part.lower() == catalog_filename.lower()
                        or Path(cat_part).stem.lower() == cat_stem.lower()
                    ):
                        return cid

    if len(set(weak_matches)) == 1:
        return weak_matches[0]
    return None


def _extract_catalog_client_id(
    fw_dir: Path,
    osm_path: Path,
    fct_path: Path,
    explicit_client_id: Optional[str] = None,
) -> Tuple[Optional[str], str]:
    """Resolve client_id from explicit param -> existing .CATfct -> C++ sources."""
    if explicit_client_id and explicit_client_id.strip():
        return explicit_client_id.strip(), "explicit"
    if fct_path.exists():
        cid = _extract_client_id_from_catfct(fct_path)
        if cid:
            return cid, "catfct"
    cid = _extract_client_id_from_sources(fw_dir, fct_path.name)
    if cid:
        return cid, "source"
    return None, "missing"


def _strip_osm_comments(text: str) -> str:
    """Strip // line comments and /* ... */ block comments outside quotes/backticks."""
    out: List[str] = []
    i = 0
    n = len(text)
    in_dq = False
    in_bq = False
    escape = False
    while i < n:
        ch = text[i]
        if escape:
            out.append(ch)
            escape = False
            i += 1
            continue
        if in_dq:
            out.append(ch)
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_dq = False
            i += 1
            continue
        if in_bq:
            out.append(ch)
            if ch == "`":
                in_bq = False
            i += 1
            continue
        if ch == '"':
            in_dq = True
            out.append(ch)
            i += 1
        elif ch == "`":
            in_bq = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _find_matching_brace(text: str, open_idx: int) -> int:
    """Find matching '}' for '{' at open_idx, ignoring strings/backticks."""
    depth = 0
    in_dq = False
    in_bq = False
    escape = False
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if escape:
            escape = False
            continue
        if in_dq:
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_dq = False
            continue
        if in_bq:
            if ch == "`":
                in_bq = False
            continue
        if ch == '"':
            in_dq = True
        elif ch == "`":
            in_bq = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _split_osm_statements(body: str) -> List[str]:
    """Split block body into individual statements on newlines or top-level ';'."""
    stmts: List[str] = []
    cur: List[str] = []
    paren_depth = 0
    brace_depth = 0
    in_dq = False
    in_bq = False
    escape = False
    for ch in body:
        if escape:
            cur.append(ch)
            escape = False
            continue
        if in_dq:
            cur.append(ch)
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_dq = False
            continue
        if in_bq:
            cur.append(ch)
            if ch == "`":
                in_bq = False
            continue
        if ch == '"':
            in_dq = True
            cur.append(ch)
        elif ch == "`":
            in_bq = True
            cur.append(ch)
        elif ch == "(":
            paren_depth += 1
            cur.append(ch)
        elif ch == ")":
            if paren_depth > 0:
                paren_depth -= 1
            cur.append(ch)
        elif ch == "{":
            brace_depth += 1
            cur.append(ch)
        elif ch == "}":
            if brace_depth > 0:
                brace_depth -= 1
            cur.append(ch)
        elif (ch == "\n" or (ch == ";" and paren_depth == 0 and brace_depth == 0)):
            s = "".join(cur).strip()
            if s:
                stmts.append(s)
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        stmts.append(tail)
    return stmts


def _tokenize_osm_header(header: str) -> List[str]:
    """Split a feature/container header into top-level tokens respecting backticks and parens."""
    tokens: List[str] = []
    cur: List[str] = []
    paren_depth = 0
    in_dq = False
    in_bq = False
    for ch in header.strip():
        if in_dq:
            cur.append(ch)
            if ch == '"':
                in_dq = False
            continue
        if in_bq:
            cur.append(ch)
            if ch == "`":
                in_bq = False
            continue
        if ch == '"':
            in_dq = True
            cur.append(ch)
        elif ch == "`":
            in_bq = True
            cur.append(ch)
        elif ch == "(":
            paren_depth += 1
            cur.append(ch)
        elif ch == ")":
            if paren_depth > 0:
                paren_depth -= 1
            cur.append(ch)
        elif ch.isspace() and paren_depth == 0:
            if cur:
                tokens.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))
    return tokens


def _parse_feature_header(header: str) -> Dict[str, Any]:
    """Parse `<name>[#idx] [<supertype>] [#facet ...]` after `feature `."""
    tokens = _tokenize_osm_header(header)
    if not tokens:
        return {"name": "", "diezele": "", "supertype": "", "facets": [], "raw_header": header}

    raw_name = tokens[0]
    m_name = re.fullmatch(r"(`[^`]+`|[^#\s]+)(#\d+)?", raw_name)
    if m_name:
        feat_name = m_name.group(1).replace("`", "").strip()
        diezele = m_name.group(2) or ""
    else:
        feat_name = raw_name.replace("`", "").strip()
        diezele = ""

    supertype = ""
    facets: List[str] = []
    for tok in tokens[1:]:
        if tok.startswith("#"):
            facets.append(tok)
        elif not supertype:
            supertype = tok
        else:
            facets.append(tok)

    return {
        "name": feat_name,
        "diezele": diezele,
        "supertype": supertype,
        "facets": facets,
        "raw_header": header.strip(),
    }


def _parse_osm_document(text: str) -> Dict[str, Any]:
    """Parse an OSM file into structured document, containers, and features."""
    stripped = _strip_osm_comments(text)
    m_doc = re.search(r"\bdocument\s+(`[^`]+`|[^\s{]+)\s*\{", stripped)
    if not m_doc:
        return {"valid": False, "error": "Missing `document <name> { ... }` block"}

    doc_name = m_doc.group(1).replace("`", "").strip()
    doc_open = m_doc.end() - 1
    doc_close = _find_matching_brace(stripped, doc_open)
    if doc_close == -1:
        return {"valid": False, "error": "Unbalanced `{}` in OSM document"}

    doc_body = stripped[doc_open + 1 : doc_close]
    histories: List[str] = []
    check_revisions: List[str] = []
    doc_metadata: List[str] = []
    containers: List[Dict[str, Any]] = []

    i = 0
    n = len(doc_body)
    while i < n:
        while i < n and doc_body[i].isspace():
            i += 1
        if i >= n:
            break

        if doc_body.startswith("container", i) and (i + 9 < n and doc_body[i + 9].isspace()):
            brace_idx = doc_body.find("{", i)
            if brace_idx == -1:
                return {"valid": False, "error": "Malformed `container` block (missing `{`)"}
            c_header = doc_body[i + len("container") : brace_idx].strip()
            c_close = _find_matching_brace(doc_body, brace_idx)
            if c_close == -1:
                return {"valid": False, "error": "Unbalanced `{}` in `container` block"}
            c_tokens = _tokenize_osm_header(c_header)
            c_name = c_tokens[0].replace("`", "").strip() if c_tokens else ""
            c_mods = c_tokens[1:]
            c_body = doc_body[brace_idx + 1 : c_close]

            features: List[Dict[str, Any]] = []
            catalog_managers: List[str] = []
            other_stmts: List[str] = []

            j = 0
            cn = len(c_body)
            while j < cn:
                while j < cn and c_body[j].isspace():
                    j += 1
                if j >= cn:
                    break
                if c_body.startswith("feature", j) and (j + 7 < cn and c_body[j + 7].isspace()):
                    f_brace = c_body.find("{", j)
                    if f_brace == -1:
                        return {"valid": False, "error": "Malformed `feature` block (missing `{`)"}
                    f_header = c_body[j + len("feature") : f_brace].strip()
                    f_close = _find_matching_brace(c_body, f_brace)
                    if f_close == -1:
                        return {"valid": False, "error": "Unbalanced `{}` in `feature` block"}
                    f_body = c_body[f_brace + 1 : f_close]
                    parsed_hdr = _parse_feature_header(f_header)
                    raw_stmts = _split_osm_statements(f_body)

                    mlc_version = ""
                    feat_uuid = ""
                    user_stmts: List[str] = []
                    for st in raw_stmts:
                        if re.match(r"^#mlc::version\s*=", st):
                            mlc_version = st
                        elif re.match(r"^#uuid\s*=", st):
                            feat_uuid = st
                        else:
                            user_stmts.append(st)

                    features.append(
                        {
                            "name": parsed_hdr["name"],
                            "diezele": parsed_hdr["diezele"],
                            "supertype": parsed_hdr["supertype"],
                            "facets": parsed_hdr["facets"],
                            "mlc_version": mlc_version,
                            "uuid": feat_uuid,
                            "statements": user_stmts,
                        }
                    )
                    j = f_close + 1
                else:
                    # Read until newline or ';' or next '{'
                    line_end = j
                    paren_d = 0
                    in_dq = False
                    in_bq = False
                    while line_end < cn:
                        ch = c_body[line_end]
                        if in_dq:
                            if ch == '"' and c_body[line_end - 1 : line_end] != "\\":
                                in_dq = False
                        elif in_bq:
                            if ch == "`":
                                in_bq = False
                        else:
                            if ch == '"':
                                in_dq = True
                            elif ch == "`":
                                in_bq = True
                            elif ch == "(":
                                paren_d += 1
                            elif ch == ")" and paren_d > 0:
                                paren_d -= 1
                            elif ch == "{" and paren_d == 0:
                                sub_close = _find_matching_brace(c_body, line_end)
                                if sub_close == -1:
                                    return {"valid": False, "error": "Unbalanced `{}` inside container"}
                                line_end = sub_close + 1
                                break
                            elif (ch == "\n" or ch == ";") and paren_d == 0:
                                line_end += 1
                                break
                        line_end += 1
                    stmt = c_body[j:line_end].strip().rstrip(";").strip()
                    if stmt:
                        m_cm = re.match(r"^catalog_manager\s+(.+)$", stmt)
                        if m_cm:
                            catalog_managers.append(m_cm.group(1).strip())
                        else:
                            other_stmts.append(stmt)
                    j = line_end

            containers.append(
                {
                    "name": c_name,
                    "modifiers": c_mods,
                    "raw_header": c_header,
                    "catalog_managers": catalog_managers,
                    "features": features,
                    "other_statements": other_stmts,
                }
            )
            i = c_close + 1
        else:
            line_end = i
            paren_d = 0
            in_dq = False
            in_bq = False
            while line_end < n:
                ch = doc_body[line_end]
                if in_dq:
                    if ch == '"' and doc_body[line_end - 1 : line_end] != "\\":
                        in_dq = False
                elif in_bq:
                    if ch == "`":
                        in_bq = False
                else:
                    if ch == '"':
                        in_dq = True
                    elif ch == "`":
                        in_bq = True
                    elif ch == "(":
                        paren_d += 1
                    elif ch == ")" and paren_d > 0:
                        paren_d -= 1
                    elif (ch == "\n" or ch == ";") and paren_d == 0:
                        line_end += 1
                        break
                line_end += 1
            stmt = doc_body[i:line_end].strip().rstrip(";").strip()
            if stmt:
                if stmt.startswith("history("):
                    histories.append(stmt)
                elif stmt.startswith("check_revision("):
                    check_revisions.append(stmt)
                else:
                    doc_metadata.append(stmt)
            i = line_end

    if not containers:
        return {"valid": False, "error": "OSM document contains no `container` block"}

    return {
        "valid": True,
        "doc_name": doc_name,
        "histories": histories,
        "check_revisions": check_revisions,
        "doc_metadata": doc_metadata,
        "containers": containers,
    }


def _split_supertype_ref(expr: str) -> Tuple[str, Optional[str]]:
    """Normalize a supertype/backup ref like `MechanicalSet`#129@`MechMod.feat`.

    Returns (base_without_diezele, explicit_diezele_or_None).
    """
    cleaned = expr.replace("`", "").strip()
    cleaned = re.sub(r"\s+", "", cleaned)
    m = re.match(r"^([^#@]+)(#\d+)?(@.+)$", cleaned)
    if m:
        return f"{m.group(1)}{m.group(3)}", m.group(2)
    return cleaned, None


def _normalize_osm_statement(stmt: str) -> str:
    """Normalize a single OSM statement (remove backticks, unify '=' spacing, collapse whitespace)."""
    s = stmt.replace("`", "").strip()
    s = re.sub(r"\s*=\s*", " = ", s)
    s = re.sub(r"\s+", " ", s)
    return s


def _normalize_osm_facet(facet: str) -> Tuple[str, Optional[str]]:
    """Normalize a feature header facet, handling `#backup_startup(...)` diezele tolerance."""
    f = facet.replace("`", "").strip()
    m = re.fullmatch(r"#backup_startup\((.+)\)", f)
    if m:
        base, idx = _split_supertype_ref(m.group(1))
        return f"#backup_startup({base})", idx
    return re.sub(r"\s+", " ", f), None


def _normalize_osm_semantics(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Produce canonical semantic dictionary for OSM comparison (ignores history/uuid/backticks)."""
    containers_norm: Dict[str, Dict[str, Any]] = {}
    for cont in parsed.get("containers", []):
        cname = cont["name"]
        feats_norm: Dict[str, Dict[str, Any]] = {}
        for feat in cont.get("features", []):
            sup_base, sup_idx = _split_supertype_ref(feat.get("supertype", ""))
            facets_norm = sorted(_normalize_osm_facet(f) for f in feat.get("facets", []))
            stmts_norm = sorted(_normalize_osm_statement(st) for st in feat.get("statements", []))
            feats_norm[feat["name"]] = {
                "supertype_base": sup_base,
                "supertype_idx": sup_idx,
                "facets": facets_norm,
                "statements": stmts_norm,
            }
        containers_norm[cname] = {
            "catalog_managers": sorted(_normalize_osm_statement(cm) for cm in cont.get("catalog_managers", [])),
            "other_statements": sorted(_normalize_osm_statement(st) for st in cont.get("other_statements", [])),
            "features": feats_norm,
        }
    return {
        "doc_name": parsed.get("doc_name", ""),
        "containers": containers_norm,
    }


def _facets_equivalent(f_exp: List[Tuple[str, Optional[str]]], f_act: List[Tuple[str, Optional[str]]]) -> bool:
    if len(f_exp) != len(f_act):
        return False
    for (b1, idx1), (b2, idx2) in zip(f_exp, f_act):
        if b1 != b2:
            return False
        if idx1 and idx2 and idx1 != idx2:
            return False
    return True


def _diff_osm_semantics(expected_norm: Dict[str, Any], actual_norm: Dict[str, Any]) -> Dict[str, Any]:
    """Compare expected (user .osm) vs actual (described .CATfct) semantic models."""
    reasons: List[str] = []
    extra_features: List[str] = []
    extra_attrs: Dict[str, List[str]] = {}
    missing_items: List[str] = []

    if expected_norm.get("doc_name") != actual_norm.get("doc_name"):
        reasons.append(
            f"document name mismatch: expected '{expected_norm.get('doc_name')}', "
            f"got '{actual_norm.get('doc_name')}'"
        )

    exp_conts = expected_norm.get("containers", {})
    act_conts = actual_norm.get("containers", {})
    for cname in sorted(set(exp_conts) | set(act_conts)):
        if cname not in act_conts:
            reasons.append(f"missing container '{cname}'")
            missing_items.append(f"container:{cname}")
            continue
        if cname not in exp_conts:
            reasons.append(f"unexpected container '{cname}'")
            continue

        ec = exp_conts[cname]
        ac = act_conts[cname]
        if ec["catalog_managers"] != ac["catalog_managers"]:
            reasons.append(
                f"container '{cname}' catalog_manager mismatch: "
                f"expected {ec['catalog_managers']}, got {ac['catalog_managers']}"
            )
        if ec["other_statements"] != ac["other_statements"]:
            reasons.append(f"container '{cname}' statement mismatch")

        ef_map = ec["features"]
        af_map = ac["features"]
        for fname in sorted(set(ef_map) | set(af_map)):
            if fname not in af_map:
                reasons.append(f"missing startup '{fname}'")
                missing_items.append(fname)
                continue
            if fname not in ef_map:
                reasons.append(f"extra startup retained in catalog: '{fname}'")
                extra_features.append(fname)
                continue

            ef = ef_map[fname]
            af = af_map[fname]
            if ef["supertype_base"] != af["supertype_base"]:
                reasons.append(
                    f"startup '{fname}' supertype mismatch: expected '{ef['supertype_base']}', "
                    f"got '{af['supertype_base']}'"
                )
            elif ef["supertype_idx"] and af["supertype_idx"] and ef["supertype_idx"] != af["supertype_idx"]:
                reasons.append(
                    f"startup '{fname}' supertype index mismatch: expected '{ef['supertype_idx']}', "
                    f"got '{af['supertype_idx']}'"
                )

            if not _facets_equivalent(ef["facets"], af["facets"]):
                reasons.append(
                    f"startup '{fname}' facets mismatch: expected {ef['facets']}, got {af['facets']}"
                )

            if ef["statements"] != af["statements"]:
                e_set = set(ef["statements"])
                a_set = set(af["statements"])
                extra = sorted(a_set - e_set)
                missing = sorted(e_set - a_set)
                if extra:
                    extra_attrs[fname] = extra
                    reasons.append(f"startup '{fname}' retained extra statements: {extra}")
                if missing:
                    missing_items.extend(f"{fname}.{m}" for m in missing)
                    reasons.append(f"startup '{fname}' missing statements: {missing}")
                if not extra and not missing:
                    reasons.append(f"startup '{fname}' duplicate statement count mismatch")

    return {
        "equal": len(reasons) == 0,
        "reasons": reasons,
        "extra_in_actual_features": extra_features,
        "extra_in_actual_attrs": extra_attrs,
        "missing_in_actual": missing_items,
    }


def _merge_osm_for_update(user_osm_text: str, base_osm_text: str, is_fresh_create: bool) -> str:
    """Merge user's desired StartUps onto a valid skeleton/described OSM document.

    - Preserves base `history`, `check_revision`, `#maturity`/`#type`, container `#uuid`.
    - For incremental updates (`is_fresh_create=False`), preserves each existing feature's
      `#<idx>` diezele, `#mlc::version`, and `#uuid` to avoid `NoDiezeleOnExistingFeatureError`.
    - Keeps user-written `catalog_manager` directives intact so CATfctEditorAssistant validates them.
    - Emits each feature body statement on its own newline (single-line `{ a b }` fails with RC=8).
    """
    user_p = _parse_osm_document(user_osm_text)
    base_p = _parse_osm_document(base_osm_text)

    base_cont_map = {c["name"]: c for c in base_p.get("containers", [])}
    lines: List[str] = [f"document `{base_p['doc_name']}` {{"]
    for h in base_p.get("histories", []):
        lines.append(f"\t{h}")
    for cr in base_p.get("check_revisions", []):
        lines.append(f"\t{cr}")
    for meta in base_p.get("doc_metadata", []):
        lines.append(f"\t{meta}")

    for u_cont in user_p.get("containers", []):
        b_cont = base_cont_map.get(u_cont["name"])
        if b_cont:
            c_hdr = b_cont["raw_header"]
            b_feat_map = {f["name"]: f for f in b_cont.get("features", [])}
        else:
            c_hdr = u_cont["raw_header"]
            b_feat_map = {}

        lines.append(f"\tcontainer {c_hdr} {{")
        for cm in u_cont.get("catalog_managers", []):
            lines.append(f"\t\tcatalog_manager {cm}")
        for ost in u_cont.get("other_statements", []):
            lines.append(f"\t\t{ost}")

        for u_feat in u_cont.get("features", []):
            fname = u_feat["name"]
            b_feat = None if is_fresh_create else b_feat_map.get(fname)
            if b_feat and b_feat.get("diezele"):
                feat_token = f"`{fname}`{b_feat['diezele']}"
            else:
                feat_token = f"`{fname}`"

            hdr_parts = ["feature", feat_token]
            if u_feat.get("supertype"):
                hdr_parts.append(u_feat["supertype"])
            hdr_parts.extend(u_feat.get("facets", []))
            lines.append("\t\t" + " ".join(hdr_parts) + " {")

            if b_feat:
                if b_feat.get("mlc_version"):
                    lines.append(f"\t\t\t{b_feat['mlc_version']}")
                if b_feat.get("uuid"):
                    lines.append(f"\t\t\t{b_feat['uuid']}")

            for st in u_feat.get("statements", []):
                lines.append(f"\t\t\t{st}")

            lines.append("\t\t}")

        lines.append("// insert here your startups")
        lines.append("\t}")

    lines.append("}")
    return "\n".join(lines) + "\n"


def _find_target_frameworks(workspace_path: Path) -> List[Path]:
    """Return target .edu framework directories for workspace, framework, or module path."""
    p = Path(workspace_path)
    if p.name.endswith(".m") and p.parent.name.endswith(".edu"):
        return [p.parent]
    if p.name.endswith(".edu") and p.is_dir():
        return [p]
    if p.is_dir():
        return sorted(d for d in p.iterdir() if d.is_dir() and d.name.endswith(".edu"))
    return []


def _run_catfct_editor(
    caa_env: CAAEnvironment,
    base_env: Dict[str, str],
    runtime_settings: Dict[str, str],
    args: List[str],
    graphic_paths: List[Path],
    arch: str = "win_b64",
    timeout: int = 120,
) -> Dict[str, Any]:
    """Execute CATfctEditorAssistant.exe with strict CATGraphicPath and P3 settings isolation."""
    catia_install = Path(caa_env.config.get("CATIA_INSTALL", ""))
    exe_path = catia_install / arch / "code" / "bin" / "CATfctEditorAssistant.exe"
    if not exe_path.exists():
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": f"CATfctEditorAssistant.exe not found at {exe_path}",
            "output": f"CATfctEditorAssistant.exe not found at {exe_path}",
        }

    run_env = dict(os.environ)
    run_env.update(base_env)
    run_env.update(runtime_settings)

    gp_parts: List[str] = []
    seen_gp = set()
    for gp in graphic_paths:
        gp_str = str(gp)
        norm_gp = gp_str.lower()
        if norm_gp not in seen_gp:
            gp_parts.append(gp_str)
            seen_gp.add(norm_gp)
    for sys_gp in (base_env.get("CATGraphicPath") or "").split(os.pathsep):
        sys_gp = sys_gp.strip()
        if sys_gp and sys_gp.lower() not in seen_gp:
            gp_parts.append(sys_gp)
            seen_gp.add(sys_gp.lower())
    run_env["CATGraphicPath"] = os.pathsep.join(gp_parts)

    proc = subprocess.run(
        [str(exe_path), *args],
        env=run_env,
        capture_output=True,
        timeout=timeout,
        creationflags=0x08000000 if sys.platform == "win32" else 0,
    )
    stdout = _decode_mkmk_output(proc.stdout)
    stderr = _decode_mkmk_output(proc.stderr)
    output = (stdout + "\n" + stderr).strip()
    return {
        "returncode": proc.returncode,
        "stdout": stdout,
        "stderr": stderr,
        "output": output,
    }


def _atomic_replace_file(src: Path, dst: Path) -> None:
    """Atomically install compiled `.CATfct` to `dst` via staging temp file in `dst.parent`."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.stem}_", suffix=".tmp", dir=str(dst.parent))
    os.close(fd)
    tmp_dst = Path(tmp_name)
    try:
        shutil.copy2(src, tmp_dst)
        os.replace(tmp_dst, dst)
    except Exception:
        if tmp_dst.exists():
            tmp_dst.unlink()
        raise


def _catalog_checks(cat_res: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Turn compile_osm_catalogs result into verification envelope checks."""
    if not cat_res or cat_res.get("status") == "no_osm":
        return []
    if cat_res.get("ok"):
        return [{"name": "catalog", "status": "passed"}]
    errors = list(cat_res.get("errors") or ["OSM catalog compilation failed"])
    return [{"name": "catalog", "status": "failed", "detail": err} for err in errors]


def compile_osm_catalogs(
    workspace_path: Path,
    arch: str = "win_b64",
    client_id: Optional[str] = None,
    force: bool = False,
) -> dict:
    """Compile and verify workspace `.osm` files into `.CATfct` feature catalogs (MFF-2.3).

    Flow per `.osm` under `<Framework>.edu/CNext/resources/graphic/`:
      - Fast path: returns `status="no_osm", ok=True` if no `.osm` exists.
      - Idempotent skip: if `.CATfct` exists and `not force`, describes it and compares
        normalized OSM semantics; skips recompilation if semantically identical.
      - Incremental update (`-update-catalog`) when `.CATfct` exists and `not force`:
        preserves `#<idx>` diezele and `#uuid=` on existing startups, runs Stage 3
        `-describe-as-osm` verification. Rejects overwrite if `-update-catalog` silently
        retained removed startups/attributes (B28 additive-only behavior).
      - Clean rebuild (`-create-new-catalog` + `-update-catalog` + Stage 3 verify) when
        `.CATfct` does not exist or `force=True`.
    """
    ws_path = Path(workspace_path)
    frameworks = _find_target_frameworks(ws_path)
    osm_items: List[Tuple[Path, Path]] = []
    for fw in frameworks:
        graphic_dir = fw / "CNext" / "resources" / "graphic"
        if graphic_dir.is_dir():
            for osm_file in sorted(graphic_dir.iterdir()):
                if osm_file.is_file() and osm_file.suffix.lower() == ".osm":
                    osm_items.append((fw, osm_file))

    if not osm_items:
        return {
            "ok": True,
            "status": "no_osm",
            "compiled": [],
            "skipped": [],
            "failed": [],
            "errors": [],
            "details": [],
        }

    caa_env = CAAEnvironment()
    if not caa_env.load_config():
        msg = "Failed to load CAA configuration for CATfctEditorAssistant"
        return {
            "ok": False,
            "status": "failed",
            "compiled": [],
            "skipped": [],
            "failed": [str(osm) for _, osm in osm_items],
            "errors": [msg],
            "details": [{"osm": str(osm), "status": "failed", "error": msg} for _, osm in osm_items],
        }

    detected_arch = arch or caa_env.get_architecture() or "win_b64"
    # Initialize WITHOUT workspace_path so workspace Runtime View is not in base CATGraphicPath
    base_env = caa_env.initialize(workspace_path=None)
    if not base_env:
        msg = "Failed to initialize CATIA base runtime environment for CATfctEditorAssistant"
        return {
            "ok": False,
            "status": "failed",
            "compiled": [],
            "skipped": [],
            "failed": [str(osm) for _, osm in osm_items],
            "errors": [msg],
            "details": [{"osm": str(osm), "status": "failed", "error": msg} for _, osm in osm_items],
        }

    runtime_settings = _resolve_p3_runtime_settings(caa_env)

    compiled: List[str] = []
    skipped: List[str] = []
    failed: List[str] = []
    errors: List[str] = []
    details: List[Dict[str, Any]] = []

    for fw_dir, osm_path in osm_items:
        fct_path = osm_path.with_suffix(".CATfct")
        fct_name = fct_path.name
        item_info: Dict[str, Any] = {
            "framework": fw_dir.name,
            "osm": str(osm_path),
            "catfct": str(fct_path),
        }

        try:
            user_osm_text = read_text_strict(osm_path)
        except (OSError, UnicodeDecodeError) as e:
            err = f"{osm_path.name}: failed to read OSM file: {e}"
            failed.append(fct_name)
            errors.append(err)
            item_info.update({"status": "failed", "error": err})
            details.append(item_info)
            continue

        user_parsed = _parse_osm_document(user_osm_text)
        if not user_parsed.get("valid"):
            err = f"{osm_path.name}: invalid OSM syntax: {user_parsed.get('error', 'parse failed')}"
            failed.append(fct_name)
            errors.append(err)
            item_info.update({"status": "failed", "error": err})
            details.append(item_info)
            continue

        if user_parsed["doc_name"] != fct_name:
            err = (
                f"{osm_path.name}: OSM document name '{user_parsed['doc_name']}' "
                f"does not match target catalog filename '{fct_name}'"
            )
            failed.append(fct_name)
            errors.append(err)
            item_info.update({"status": "failed", "error": err})
            details.append(item_info)
            continue

        user_norm = _normalize_osm_semantics(user_parsed)
        cid, cid_source = _extract_catalog_client_id(fw_dir, osm_path, fct_path, explicit_client_id=client_id)
        if not cid:
            err = (
                f"{osm_path.name}: could not determine catalog client_id "
                f"(checked explicit param, '{fct_name}', and CATOsmSUHandler calls in {fw_dir.name}); "
                f"pass --client-id <id>"
            )
            failed.append(fct_name)
            errors.append(err)
            item_info.update({"status": "failed", "error": err})
            details.append(item_info)
            continue

        item_info["client_id_source"] = cid_source

        with tempfile.TemporaryDirectory(prefix="cade_osm_") as td_str:
            td = Path(td_str)
            existed_before = fct_path.exists()

            if existed_before and not force:
                # Stage 0: describe existing .CATfct (read-only) to check idempotency / gather #idx & #uuid
                s0_dir = td / "s0_desc"
                s0_dir.mkdir(parents=True, exist_ok=True)
                r0 = _run_catfct_editor(
                    caa_env,
                    base_env,
                    runtime_settings,
                    [
                        "-describe-as-osm",
                        "-catalog-name", fct_name,
                        "-with-client-id", cid,
                        "-as", "existing.osm",
                        "-into-directory", str(s0_dir),
                    ],
                    graphic_paths=[fct_path.parent],
                    arch=detected_arch,
                )
                desc_osm_path = s0_dir / "existing.osm"
                if r0["returncode"] != 0 or not desc_osm_path.exists():
                    err = (
                        f"{fct_name}: failed to describe existing catalog (RC={r0['returncode']}): "
                        f"{r0['output']}"
                    )
                    failed.append(fct_name)
                    errors.append(err)
                    item_info.update({"status": "failed", "error": err})
                    details.append(item_info)
                    continue

                base_osm_text = read_text_strict(desc_osm_path)
                base_parsed = _parse_osm_document(base_osm_text)
                if not base_parsed.get("valid"):
                    err = f"{fct_name}: failed to parse described OSM from existing catalog"
                    failed.append(fct_name)
                    errors.append(err)
                    item_info.update({"status": "failed", "error": err})
                    details.append(item_info)
                    continue

                base_norm = _normalize_osm_semantics(base_parsed)
                diff0 = _diff_osm_semantics(user_norm, base_norm)
                if diff0["equal"]:
                    skipped.append(fct_name)
                    item_info.update({"status": "skipped", "reason": "up_to_date"})
                    details.append(item_info)
                    continue

                # Stage 2 (incremental update): merge user edits onto existing catalog metadata
                merged_text = _merge_osm_for_update(user_osm_text, base_osm_text, is_fresh_create=False)
                merged_osm_path = td / "merged_update.osm"
                merged_osm_path.write_text(merged_text, encoding="utf-8")

                s2_dir = td / "s2_out"
                s2_dir.mkdir(parents=True, exist_ok=True)
                r2 = _run_catfct_editor(
                    caa_env,
                    base_env,
                    runtime_settings,
                    [
                        "-update-catalog",
                        "-catalog-name", fct_name,
                        "-with-client-id", cid,
                        "-with-osm", str(merged_osm_path),
                        "-into-directory", str(s2_dir),
                    ],
                    graphic_paths=[fct_path.parent],
                    arch=detected_arch,
                )
                out_fct = s2_dir / fct_name
                if r2["returncode"] != 0 or not out_fct.exists() or out_fct.stat().st_size == 0:
                    err = (
                        f"{fct_name}: incremental -update-catalog failed (RC={r2['returncode']}): "
                        f"{r2['output']}"
                    )
                    failed.append(fct_name)
                    errors.append(err)
                    item_info.update({"status": "failed", "error": err})
                    details.append(item_info)
                    continue
                compile_mode = "incremental"
            else:
                # Stage 1: create fresh empty catalog in isolated s1_dir (no existing catalog in graphic_paths)
                s1_dir = td / "s1_new"
                s1_dir.mkdir(parents=True, exist_ok=True)
                r1 = _run_catfct_editor(
                    caa_env,
                    base_env,
                    runtime_settings,
                    [
                        "-create-new-catalog",
                        "-catalog-name", fct_name,
                        "-with-client-id", cid,
                        "-into-directory", str(s1_dir),
                    ],
                    graphic_paths=[],
                    arch=detected_arch,
                )
                skel_osm_path = s1_dir / f"{fct_path.stem}.osm"
                s1_fct_path = s1_dir / fct_name
                if (
                    r1["returncode"] != 0
                    or not skel_osm_path.exists()
                    or not s1_fct_path.exists()
                    or s1_fct_path.stat().st_size == 0
                ):
                    err = (
                        f"{fct_name}: -create-new-catalog failed (RC={r1['returncode']}): "
                        f"{r1['output']}"
                    )
                    failed.append(fct_name)
                    errors.append(err)
                    item_info.update({"status": "failed", "error": err})
                    details.append(item_info)
                    continue

                skel_osm_text = read_text_strict(skel_osm_path)
                merged_text = _merge_osm_for_update(user_osm_text, skel_osm_text, is_fresh_create=True)
                merged_osm_path = td / "merged_create.osm"
                merged_osm_path.write_text(merged_text, encoding="utf-8")

                # Stage 2: populate startups into fresh catalog
                s2_dir = td / "s2_out"
                s2_dir.mkdir(parents=True, exist_ok=True)
                r2 = _run_catfct_editor(
                    caa_env,
                    base_env,
                    runtime_settings,
                    [
                        "-update-catalog",
                        "-catalog-name", fct_name,
                        "-with-client-id", cid,
                        "-with-osm", str(merged_osm_path),
                        "-into-directory", str(s2_dir),
                    ],
                    graphic_paths=[s1_dir],
                    arch=detected_arch,
                )
                out_fct = s2_dir / fct_name
                if r2["returncode"] != 0 or not out_fct.exists() or out_fct.stat().st_size == 0:
                    err = (
                        f"{fct_name}: -update-catalog failed (RC={r2['returncode']}): "
                        f"{r2['output']}"
                    )
                    failed.append(fct_name)
                    errors.append(err)
                    item_info.update({"status": "failed", "error": err})
                    details.append(item_info)
                    continue
                compile_mode = "rebuild" if (existed_before and force) else "create"

            # Stage 3: describe compiled catalog in s2_dir and verify normalized semantics match user .osm
            s3_dir = td / "s3_verify"
            s3_dir.mkdir(parents=True, exist_ok=True)
            r3 = _run_catfct_editor(
                caa_env,
                base_env,
                runtime_settings,
                [
                    "-describe-as-osm",
                    "-catalog-name", fct_name,
                    "-with-client-id", cid,
                    "-as", "verified.osm",
                    "-into-directory", str(s3_dir),
                ],
                graphic_paths=[s2_dir],
                arch=detected_arch,
            )
            verified_osm_path = s3_dir / "verified.osm"
            if r3["returncode"] != 0 or not verified_osm_path.exists():
                err = (
                    f"{fct_name}: Stage 3 -describe-as-osm verification failed (RC={r3['returncode']}): "
                    f"{r3['output']}"
                )
                failed.append(fct_name)
                errors.append(err)
                item_info.update({"status": "failed", "error": err})
                details.append(item_info)
                continue

            verified_parsed = _parse_osm_document(read_text_strict(verified_osm_path))
            if not verified_parsed.get("valid"):
                err = f"{fct_name}: Stage 3 failed to parse verified OSM output"
                failed.append(fct_name)
                errors.append(err)
                item_info.update({"status": "failed", "error": err})
                details.append(item_info)
                continue

            verified_norm = _normalize_osm_semantics(verified_parsed)
            diff3 = _diff_osm_semantics(user_norm, verified_norm)
            if not diff3["equal"]:
                if diff3["extra_in_actual_features"] or diff3["extra_in_actual_attrs"]:
                    removed_desc = []
                    if diff3["extra_in_actual_features"]:
                        removed_desc.append(f"startups={diff3['extra_in_actual_features']}")
                    if diff3["extra_in_actual_attrs"]:
                        removed_desc.append(f"attributes={diff3['extra_in_actual_attrs']}")
                    err = (
                        f"{fct_name}: CATIA -update-catalog is additive-only and silently retained "
                        f"removed items ({'; '.join(removed_desc)}). Original '{fct_name}' was NOT "
                        f"overwritten. Keep legacy definitions for backward compatibility, or rerun "
                        f"with force=True (--force) to rebuild from scratch (rebuilding regenerates #uuid)."
                    )
                else:
                    err = (
                        f"{fct_name}: Stage 3 semantic verification failed: "
                        + "; ".join(diff3["reasons"])
                    )
                failed.append(fct_name)
                errors.append(err)
                item_info.update({"status": "failed", "error": err, "diff": diff3})
                details.append(item_info)
                continue

            # All checks passed — atomically replace target .CATfct
            _atomic_replace_file(out_fct, fct_path)
            compiled.append(fct_name)
            item_info.update({"status": "compiled", "mode": compile_mode, "size": fct_path.stat().st_size})
            details.append(item_info)

    if failed:
        overall_status = "failed"
    elif compiled:
        overall_status = "compiled"
    else:
        overall_status = "skipped"

    return {
        "ok": len(failed) == 0,
        "status": overall_status,
        "compiled": compiled,
        "skipped": skipped,
        "failed": failed,
        "errors": errors,
        "details": details,
    }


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


def _resolve_target_module_path(
    workspace_path: Path, target_module: str
) -> Tuple[Optional[Path], Optional[str]]:
    """Resolve ``target_module`` under ``workspace_path`` to a unique ``.m`` dir.

    Returns ``(module_path, error_message)``. When ``workspace_path`` is already
    a ``.m`` directory, validates that it matches ``target_module``.
    """
    mod_dir_name = target_module if target_module.endswith(".m") else f"{target_module}.m"
    if workspace_path.name.endswith(".m"):
        if workspace_path.name.lower() == mod_dir_name.lower():
            return workspace_path, None
        return None, (
            f"Target module '{target_module}' does not match module-scoped "
            f"workspace '{workspace_path.name}'"
        )
    if workspace_path.name.endswith(".edu"):
        candidate = workspace_path / mod_dir_name
        if candidate.is_dir():
            return candidate, None
        return None, f"Target module '{target_module}' not found under framework '{workspace_path}'"
    matches = sorted(
        p for p in workspace_path.glob(f"*.edu/{mod_dir_name}") if p.is_dir()
    )
    if not matches:
        return None, f"Target module '{target_module}' not found under workspace '{workspace_path}'"
    if len(matches) > 1:
        listed = ", ".join(str(p.relative_to(workspace_path)) for p in matches)
        return None, f"Target module '{target_module}' is ambiguous across frameworks: {listed}"
    return matches[0], None


def _scope_mkmk_options_to_module(options: str, module_selector: str = "") -> str:
    """Drop whole-workspace ``-a`` for module-directory ``mkmk`` execution.

    On CATIA B28, passing ``<Module>.m`` as a positional argument from the
    workspace root causes ``mkmk`` to treat it as a framework name and fail
    with ``The specified framework [...] belongs to workspace '<no_ws>'``.
    Single-module builds must therefore run with cwd set to the ``.m``
    directory and without ``-a`` or a positional module argument.
    """
    del module_selector  # retained for signature compatibility
    return " ".join(t for t in options.split() if t != "-a")


def _warning_fingerprint(warning: Dict[str, Any]) -> str:
    """Stable warning identity ignoring line numbers (file|code|message)."""
    fpath = str(warning.get("file") or "").replace("\\", "/").strip()
    code = str(warning.get("code") or "").strip()
    msg = " ".join(str(warning.get("message") or "").split())
    return f"{fpath}|{code}|{msg}"


def _compute_warning_diff(
    workspace_root: Path,
    scope_key: str,
    warnings: List[Dict[str, Any]],
    update_baseline: bool = False,
) -> Dict[str, Any]:
    """Diff current warnings against last successful build baseline (fail-open)."""
    current_fps = sorted({_warning_fingerprint(w) for w in (warnings or [])})
    current_set = set(current_fps)
    try:
        from utils import Cache as _BaselineCache
        bl_cache = _BaselineCache("warning_baseline.json", workspace_root=workspace_root)
        data = bl_cache.load()
        if not isinstance(data, dict):
            data = {}
        scopes = data.get("scopes") if isinstance(data.get("scopes"), dict) else {}
        prev_list = scopes.get(scope_key)
        has_baseline = isinstance(prev_list, list)
        if has_baseline:
            prev_set = set(str(x) for x in prev_list)
            baseline_fps = sorted(current_set & prev_set)
            new_fps = sorted(current_set - prev_set)
            resolved_fps = sorted(prev_set - current_set)
        else:
            baseline_fps = []
            new_fps = current_fps
            resolved_fps = []
        if update_baseline:
            scopes[scope_key] = current_fps
            data["scopes"] = scopes
            bl_cache.save(data)
        return {
            "scope": scope_key,
            "has_baseline": has_baseline,
            "baseline_count": len(baseline_fps),
            "new_count": len(new_fps),
            "resolved_count": len(resolved_fps),
            "new": new_fps[:20],
            "resolved": resolved_fps[:20],
        }
    except Exception:
        return {
            "scope": scope_key,
            "has_baseline": False,
            "baseline_count": 0,
            "new_count": len(current_fps),
            "resolved_count": 0,
            "new": current_fps[:20],
            "resolved": [],
        }


def _extract_toolchain_flags(mkmk_output: str) -> Dict[str, Any]:
    """Extract key compiler/linker options from mkmk output (no paths/secrets)."""
    compiler_flags: List[str] = []
    linker_flags: List[str] = []
    cl_pat = re.compile(r"(?:^|\s)(/(?:O[12xdtsbi]|Z[iI7]|M[TD]d?|EH[scra]+|GR-?|W[0-4]|WX|LDd?|GS-?))(?=\s|$)")
    lk_pat = re.compile(r"(?:^|\s)(/(?:DEBUG(?::\S+)?|MACHINE:\S+|OPT:\S+|DLL|INCREMENTAL(?::\S+)?|RELEASE|LTCG))(?=\s|$)", re.IGNORECASE)
    for raw in (mkmk_output or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        lower = line.lower()
        if "cl.exe" in lower or re.search(r"\bcl\s+/", lower):
            for m in cl_pat.finditer(line):
                flag = m.group(1)
                if flag not in compiler_flags:
                    compiler_flags.append(flag)
        if "link.exe" in lower or re.search(r"\blink\s+/", lower):
            for m in lk_pat.finditer(line):
                flag = m.group(1)
                if flag not in linker_flags:
                    linker_flags.append(flag)
    return {
        "compiler": sorted(compiler_flags),
        "linker": sorted(linker_flags),
    }


_MKDATA_FLAG_KEYS = ("LOCAL_CCFLAGS", "LOCAL_POST_CCFLAGS", "OS_FLAGS")
_MKDATA_LINK_FLAG_KEYS = ("LOCAL_LDFLAGS",)
_MKDATA_SETTING_KEYS = (
    "USE_PDB_FILE",
    "MKMK_DEBUG",
    "MKMK_DEBUGEDITANDCONTINUE",
    "MK_BUILD_CONFIGURATION",
    "BUILT_OBJECT_TYPE",
    "TARGET_DYNLINK",
)


def _sanitize_mkdata_flag_tokens(value: str) -> List[str]:
    """Keep compiler/linker switch tokens while dropping paths and assignments."""
    tokens: List[str] = []
    for tok in (value or "").split():
        clean = tok.strip().strip('"').strip("'")
        if not clean:
            continue
        if "\\" in clean or "=" in clean or "/" in clean[1:]:
            continue
        if not clean.startswith(("/", "-")):
            continue
        if ":" in clean and not re.match(r"^[/-][A-Za-z_][A-Za-z0-9_]*:[A-Za-z0-9_.,+-]+$", clean):
            continue
        if clean not in tokens:
            tokens.append(clean)
    return tokens


def _discover_mkdata_files(
    workspace_path: Path,
    workspace_root: Path,
    target_module: Optional[str] = None,
    touched_modules: Optional[List[str]] = None,
    arch: str = "win_b64",
) -> List[Path]:
    """Locate .mkdata.mk files scoped to target/touched modules when available."""
    if workspace_path.is_dir() and workspace_path.name.endswith(".m"):
        direct = workspace_path / "Objects" / arch / ".mkdata.mk"
        return [direct] if direct.is_file() else []

    all_files: Dict[str, Path] = {}
    if workspace_root.is_dir():
        for fw_dir in sorted(workspace_root.iterdir()):
            if not (fw_dir.is_dir() and fw_dir.name.endswith(".edu")):
                continue
            for mod_dir in sorted(fw_dir.iterdir()):
                if not (mod_dir.is_dir() and mod_dir.name.endswith(".m")):
                    continue
                mkdata = mod_dir / "Objects" / arch / ".mkdata.mk"
                if mkdata.is_file():
                    all_files[mod_dir.name.removesuffix(".m")] = mkdata

    if target_module:
        key = target_module.removesuffix(".m")
        return [all_files[key]] if key in all_files else []
    if touched_modules:
        scoped = [all_files[m.removesuffix(".m")] for m in touched_modules if m.removesuffix(".m") in all_files]
        if scoped:
            return scoped
    return [all_files[k] for k in sorted(all_files)]


def _extract_mkdata_toolchain_flags(
    workspace_path: Path,
    workspace_root: Optional[Path] = None,
    target_module: Optional[str] = None,
    touched_modules: Optional[List[str]] = None,
    arch: str = "win_b64",
) -> Dict[str, Any]:
    """Parse allow-listed, path-free toolchain flags from mkmk Objects/<arch>/.mkdata.mk."""
    resolved_root = workspace_root or _resolve_workspace_root(workspace_path)
    mkdata_files = _discover_mkdata_files(
        workspace_path,
        resolved_root,
        target_module=target_module,
        touched_modules=touched_modules,
        arch=arch,
    )
    compiler_flags: List[str] = []
    linker_flags: List[str] = []
    settings: Dict[str, str] = {}
    modules_scanned: List[str] = []
    link_with_libs: set = set()
    real_link_with_libs: set = set()

    for mk_path in mkdata_files:
        try:
            text = mk_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        mod_name = mk_path.parents[2].name if len(mk_path.parents) >= 3 else mk_path.name
        if mod_name not in modules_scanned:
            modules_scanned.append(mod_name)
        for raw in text.splitlines():
            line = raw.strip()
            if not line or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if not val:
                continue
            if key in _MKDATA_FLAG_KEYS:
                for flag in _sanitize_mkdata_flag_tokens(val):
                    if flag not in compiler_flags:
                        compiler_flags.append(flag)
            elif key in _MKDATA_LINK_FLAG_KEYS:
                for flag in _sanitize_mkdata_flag_tokens(val):
                    if flag not in linker_flags:
                        linker_flags.append(flag)
            elif key in _MKDATA_SETTING_KEYS:
                if "\\" in val or "/" in val:
                    continue
                if key not in settings:
                    settings[key] = val
            elif key == "LINK_WITH":
                link_with_libs.update(tok for tok in val.split() if "\\" not in tok and "/" not in tok)
            elif key == "REAL_LINK_WITH":
                real_link_with_libs.update(tok for tok in val.split() if "\\" not in tok and "/" not in tok)

    return {
        "compiler": sorted(compiler_flags),
        "linker": sorted(linker_flags),
        "settings": settings,
        "modules_scanned": sorted(modules_scanned)[:20],
        "link_with_count": len(link_with_libs),
        "real_link_with_count": len(real_link_with_libs),
    }


def _collect_toolchain_flags(
    workspace_path: Path,
    mkmk_output: str,
    workspace_root: Optional[Path] = None,
    target_module: Optional[str] = None,
    touched_modules: Optional[List[str]] = None,
    arch: str = "win_b64",
) -> Dict[str, Any]:
    """Collect toolchain flags from mkmk output and Objects/<arch>/.mkdata.mk."""
    out_flags = _extract_toolchain_flags(mkmk_output)
    mk_flags = _extract_mkdata_toolchain_flags(
        workspace_path,
        workspace_root=workspace_root,
        target_module=target_module,
        touched_modules=touched_modules,
        arch=arch,
    )
    has_out = bool(out_flags["compiler"] or out_flags["linker"])
    has_mk = bool(mk_flags["modules_scanned"])
    if has_out and has_mk:
        source = "mkmk_output+mkdata.mk"
    elif has_mk:
        source = "mkdata.mk"
    elif has_out:
        source = "mkmk_output"
    else:
        source = "unavailable"

    result: Dict[str, Any] = {
        "source": source,
        "compiler": sorted(set(out_flags["compiler"]) | set(mk_flags["compiler"])),
        "linker": sorted(set(out_flags["linker"]) | set(mk_flags["linker"])),
    }
    if has_mk:
        result["settings"] = mk_flags["settings"]
        result["modules_scanned"] = mk_flags["modules_scanned"]
        result["link_with_count"] = mk_flags["link_with_count"]
        result["real_link_with_count"] = mk_flags["real_link_with_count"]
    return result


def _format_toolchain_flags_log_line(flags: Dict[str, Any]) -> str:
    """Render a compact, path-free summary line for build.log."""
    parts = [
        f"Toolchain flags (source={flags.get('source', 'unavailable')}):",
        f"compiler={flags.get('compiler', [])}",
        f"linker={flags.get('linker', [])}",
    ]
    settings = flags.get("settings") or {}
    for key in _MKDATA_SETTING_KEYS:
        if key in settings:
            parts.append(f"{key}={settings[key]}")
    if flags.get("modules_scanned"):
        parts.append(f"modules={len(flags['modules_scanned'])}")
        parts.append(f"link_with={flags.get('link_with_count', 0)}")
        if flags.get("real_link_with_count"):
            parts.append(f"real_link_with={flags['real_link_with_count']}")
    return " ".join(parts)


def _read_git_head_sha(workspace_root: Path) -> Optional[str]:
    """Read current git HEAD SHA for workspace_root (read-only, fail-open to None)."""
    try:
        proc = subprocess.run(
            ["git", "--no-pager", "rev-parse", "HEAD"],
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            sha = (proc.stdout or "").strip()
            if re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                return sha
    except Exception:
        pass
    return None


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
    catalog_client_id: Optional[str] = None,
    force_catalog: bool = False,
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

    # --- Resolve explicit target_module so mkmk & verify_build actually scope to it ---
    mkmk_options = options
    mkmk_cwd = workspace_path
    gate_target = workspace_path
    if target_module:
        mod_path, mod_err = _resolve_target_module_path(workspace_path, target_module)
        if mod_err:
            logger.write(f"ERROR: {mod_err}")
            return _make_error(mod_err, stage="module_resolution")
        effective_target_module = mod_path.name
        gate_target = mod_path
        if not workspace_path.name.endswith(".m"):
            mkmk_cwd = mod_path
            mkmk_options = _scope_mkmk_options_to_module(options, mod_path.name)
            logger.write(
                f"Module-scoped build: target={effective_target_module}, "
                f"cwd={mkmk_cwd}, mkmk_options='{mkmk_options}'"
            )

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
    gate_warnings = []
    try:
        from build_gate import run_gate
        gate = run_gate(
            gate_target,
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
        if gate["decision"] == "WARN":
            gate_warnings = [
                f for f in gate.get("findings", []) if f.get("severity") == "warning"
            ]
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
        cmd, cmd_display = caa_env.build_time_command(str(mkmk_cwd), mkmk_options)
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
            "options": mkmk_options,
            "timestamp": start_time.isoformat(),
            "return_code": exit_code,
            "output": output,  # Raw mkmk output for repair loop to parse
        }
        if mkmk_cwd != workspace_path:
            build_result["build_cwd"] = str(mkmk_cwd)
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
        if gate_warnings:
            build_result["gate_warnings"] = gate_warnings

        # Preserve prerequisite state in the final cache entry. The completed
        # build result is cached only after post-build verification has had a
        # chance to change its status.
        build_result["prereq_workspace"] = str(_resolve_workspace_root(workspace_path))
        source_rev = _read_git_head_sha(_resolve_workspace_root(workspace_path))
        if source_rev:
            build_result["source_rev"] = source_rev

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
        if effective_target_module:
            expected_mods.append(effective_target_module.removesuffix(".m"))
        elif workspace_path.name.endswith(".m"):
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
        build_arch = (
            caa_env.get_architecture()
            if hasattr(caa_env, "get_architecture")
            else "win_b64"
        ) or "win_b64"
        toolchain_flags = _collect_toolchain_flags(
            workspace_path,
            output,
            workspace_root=verify_root,
            target_module=effective_target_module,
            touched_modules=touched_mods,
            arch=build_arch,
        )
        build_result["toolchain_flags"] = toolchain_flags
        logger.write(_format_toolchain_flags_log_line(toolchain_flags))
        # Only fall back to "check everything" (None) if the output doesn't
        # even contain a compilation/link section, which means we truly
        # can't tell what mkmk did (unexpected output format).
        has_build_steps = "step: compilation" in output or "step: link1st" in output
        touched_for_verify = touched_mods if has_build_steps else None

        is_dry_run = "-nobuild" in mkmk_options.split()
        if is_dry_run:
            verify = {
                "ok": True,
                "skipped": True,
                "reason": "nobuild",
                "issues": [],
                "postcondition": "not_run",
                "envelope_status": "not_run",
                "checks": [],
            }
            build_result["verification"] = verify
            build_result["dry_run"] = True
            should_sync = False
            _attach_build_envelope(
                build_result,
                "success" if status == "success" else "failed",
                "not_run",
            )
            logger.write("Dry-run (-nobuild): skipping DLL verification, OSM compile, and Runtime View sync")
        else:
            verify = verify_build(
                workspace_path,
                expected_modules=expected_mods if expected_mods else None,
                build_start_time=start_time,
                touched_modules=touched_for_verify,
            )
            build_result["verification"] = verify
            should_sync = True
            if status == "success" and verify.get("ok"):
                cat_res = compile_osm_catalogs(
                    workspace_path,
                    arch=build_arch,
                    client_id=catalog_client_id,
                    force=force_catalog,
                )
                if cat_res.get("status") != "no_osm":
                    build_result["catalogs"] = cat_res
                if cat_res.get("ok"):
                    _attach_build_envelope(
                        build_result,
                        "success",
                        "passed",
                        _dll_checks(verify) + _catalog_checks(cat_res),
                    )
                    if cat_res.get("compiled"):
                        logger.write(f"OSM catalogs compiled: {cat_res['compiled']}")
                else:
                    should_sync = False
                    cat_errs = cat_res.get("errors") or ["OSM catalog compilation failed"]
                    build_result["status"] = "failed_verification"
                    build_result["message"] = (
                        f"Build compiled but OSM catalog verification failed: {'; '.join(cat_errs)}"
                    )
                    _attach_build_envelope(
                        build_result,
                        "success",
                        "failed",
                        _dll_checks(verify) + _catalog_checks(cat_res),
                    )
                    logger.write(f"Catalog verification failed: {cat_errs}")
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
        # Sync framework resources to Runtime View for CNEXT visibility (P2-005 fix: all frameworks).
        # Skip sync when catalog compilation/verification fails so stale .CATfct is never published.
        if should_sync:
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

        # Compare non-codepage warnings against previous successful build baseline
        if not is_dry_run:
            scope_key = effective_target_module or "__workspace__"
            build_result["warning_diff"] = _compute_warning_diff(
                workspace_root=resolved_root,
                scope_key=scope_key,
                warnings=parsed.get("warnings", []),
                update_baseline=(build_result.get("status") == "success"),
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
    """Rebuild resetting persistent compile options (mkmk -a -u).

    Note: B28 ``mkmk`` has no documented ``-c`` clean option, so this does NOT
    delete ``win_b64`` build artifacts; flag-wise it is equivalent to
    ``incremental_build()`` (``-u -a``) with a longer default timeout.
    """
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
        for _tmp in (tmpfile, batfile):
            try:
                if _tmp.exists():
                    _tmp.unlink()
            except OSError:
                pass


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
    parser.add_argument(
        "--compile-catalogs",
        action="store_true",
        help="Compile .osm feature catalogs to .CATfct and sync Runtime View without running mkmk",
    )
    parser.add_argument(
        "--client-id",
        default=None,
        help="Explicit catalog client_id for CATfctEditorAssistant",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force clean rebuild of .CATfct catalogs from .osm (regenerates #uuid)",
    )
    # mkmk options are positional values that begin with '-'. parse_known_args
    # keeps the documented `build.py <workspace> -a` form usable without
    # requiring callers to know argparse's `--` escape convention.
    args, unknown = parser.parse_known_args()
    if unknown:
        if args.options != "-u -a" or len(unknown) != 1:
            parser.error("unrecognized arguments: " + " ".join(unknown))
        args.options = unknown[0]

    ws_target = Path(args.workspace).resolve()
    if args.compile_catalogs:
        cat_res = compile_osm_catalogs(
            ws_target,
            client_id=args.client_id,
            force=args.force,
        )
        if cat_res.get("ok") and cat_res.get("status") != "no_osm":
            sync_res = sync_runtime_view(ws_target)
            cat_res["sync"] = sync_res
            if not sync_res.get("ok", True):
                cat_res["ok"] = False
                cat_res["status"] = "failed"
                cat_res.setdefault("errors", []).extend(sync_res.get("errors", []))
        output_json(cat_res, exit_code=0 if cat_res.get("ok") else 1)
        return

    result = build_workspace(
        ws_target, args.options, args.timeout,
        skip_gate=args.skip_gate,
        entrypoint="python_cli",
        orchestrated_by_kernel=False,
        target_module=args.module,
        catalog_client_id=args.client_id,
        force_catalog=args.force,
    )
    if not args.full_output:
        result = slim_result_for_cli(result)
    output_json(result, exit_code=0 if result["status"] == "success" else 1)


if __name__ == "__main__":
    main()
