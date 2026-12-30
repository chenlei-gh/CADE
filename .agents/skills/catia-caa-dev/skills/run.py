"""
CATIA CAA Run Skill
===================
Purpose: Start CATIA Runtime View (CNEXT)
Usage: python run.py [options]
Output: JSON with runtime status
"""

import argparse
import glob
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

# See build.py for why this is required: a bare `from env import ...` only
# works if skills/ happens to already be on sys.path (true for `python
# run.py` or via cade.py's own insert; not true for a direct python-binding
# import from an arbitrary cwd, e.g. capabilities.yaml python: run.start_catia_runtime).
sys.path.insert(0, str(Path(__file__).parent))

from env import CAAEnvironment
from utils import Cache, Logger, output_json

# Startup detection polling interval (seconds). The sleep and the elapsed-time
# accounting MUST use the same constant: they previously disagreed (0.5s sleep
# vs 0.2s accounting), so an actual 5s wait was logged as "2.0s".
POLL_INTERVAL = 0.5
POLL_MAX_ATTEMPTS = 30

# Grace period after taskkill before re-checking whether a PID really died.
PROCESS_EXIT_SETTLE = 0.5

# Age beyond which an unreferenced cade_run_*.bat is treated as an orphan.
# NOTE: this is NOT a "still launching?" window — the batch blocks on
# `call mkrun` for the whole CATIA session, so a live file can be hours old
# (observed >20 min). Safety comes from the in-use check, not this threshold;
# the age test only avoids paying for a WMIC query on freshly written files.
STALE_BAT_AGE_SECONDS = 3600


def _clean_cnext_sessions():
    """Remove CNEXT session files that trigger 'hot restart unavailable' prompt."""
    appdata = os.environ.get("LOCALAPPDATA", "")
    if not appdata:
        return
    temp_dir = Path(appdata) / "DassaultSystemes" / "CATTemp"
    if not temp_dir.exists():
        return
    # All files that trigger hot-restart or recovery prompts
    patterns = ["SessionInfoFile_*", "AbendTrace_*", "CNext*.roll", "error.log"]
    for pattern in patterns:
        for f in glob.glob(str(temp_dir / pattern)):
            try:
                os.remove(f)
            except OSError:
                pass


def _check_process_running_win32(process_name: str):
    """Fast Windows-native process query filtered by name.

    Reuses the unified get_processes_snapshot_win32() enumeration engine.
    """
    if sys.platform != "win32":
        return None
    snapshot = get_processes_snapshot_win32()
    if getattr(get_processes_snapshot_win32, "last_status", None) != "ok":
        return None
    target = process_name.lower()
    return [
        {"pid": p["pid"], "name": p["name"]}
        for p in snapshot
        if p.get("name", "").lower() == target
    ]


def get_processes_snapshot_win32() -> list:
    """Return snapshot of all running processes with pid, parent_pid, and name (Win32).

    last_status / last_reason distinguish an empty process list from a failed
    snapshot. Callers that replace this function in tests are treated as ok
    unless they set the same attributes.
    """
    get_processes_snapshot_win32.last_status = "ok"
    get_processes_snapshot_win32.last_reason = None
    if sys.platform != "win32":
        get_processes_snapshot_win32.last_status = "unsupported"
        get_processes_snapshot_win32.last_reason = "process_snapshot_unsupported"
        return []
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        TH32CS_SNAPPROCESS = 0x00000002
        h_snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if h_snap == -1 or h_snap == 0xFFFFFFFF:
            get_processes_snapshot_win32.last_status = "failed"
            get_processes_snapshot_win32.last_reason = "process_snapshot_failed"
            return []

        class PROCESSENTRY32(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_char * 260),
            ]

        pe = PROCESSENTRY32()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
        processes = []
        success = kernel32.Process32First(h_snap, ctypes.byref(pe))
        while success:
            exe_name = pe.szExeFile.decode("latin1", errors="replace")
            processes.append({
                "pid": int(pe.th32ProcessID),
                "parent_pid": int(pe.th32ParentProcessID),
                "name": exe_name,
            })
            success = kernel32.Process32Next(h_snap, ctypes.byref(pe))
        kernel32.CloseHandle(h_snap)
        return processes
    except Exception:
        get_processes_snapshot_win32.last_status = "failed"
        get_processes_snapshot_win32.last_reason = "process_snapshot_failed"
        return []


def get_process_creation_time_win32(pid: int) -> float | None:
    """Return Unix timestamp of process creation time via GetProcessTimes (Win32).

    last_reason is set when the query itself fails, so a missing timestamp is
    not reported as "no process".
    """
    get_process_creation_time_win32.last_reason = None
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        PROCESS_QUERY_INFORMATION = 0x0400

        h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h_proc:
            h_proc = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
        if not h_proc:
            err = int(kernel32.GetLastError() or 0)
            if err == 5:
                get_process_creation_time_win32.last_reason = "insufficient_privileges"
            elif err in (6, 87):
                get_process_creation_time_win32.last_reason = "process_disappeared"
            else:
                get_process_creation_time_win32.last_reason = "process_query_failed"
            return None

        class FILETIME(ctypes.Structure):
            _fields_ = [
                ("dwLowDateTime", wintypes.DWORD),
                ("dwHighDateTime", wintypes.DWORD),
            ]

        ft_creation = FILETIME()
        ft_exit = FILETIME()
        ft_kernel = FILETIME()
        ft_user = FILETIME()

        ok = kernel32.GetProcessTimes(
            h_proc,
            ctypes.byref(ft_creation),
            ctypes.byref(ft_exit),
            ctypes.byref(ft_kernel),
            ctypes.byref(ft_user),
        )
        kernel32.CloseHandle(h_proc)
        if not ok:
            return None

        intervals = (ft_creation.dwHighDateTime << 32) | ft_creation.dwLowDateTime
        unix_time = (intervals / 10000000.0) - 11644473600.0
        return unix_time
    except Exception:
        return None


def _loaded_modules_result(modules, is_complete, return_details: bool):
    """Stable PSAPI return contract.

    Default callers receive the module list. Completeness is only available
    when return_details is True. Never hang state off the list object.
    """
    copied = list(modules or [])
    if return_details:
        return copied, bool(is_complete)
    return copied


def _psapi_buffer_status(needed_bytes: int, capacity_bytes: int, attempt: int, max_attempts: int) -> str:
    """Decide whether an EnumProcessModulesEx buffer is usable.

    Returns:
        complete: needed_bytes fits; the buffer may be read.
        grow: needed_bytes does not fit and another attempt is allowed.
        incomplete: still short on the last attempt. Do not treat the buffer as a list.
    """
    if needed_bytes <= capacity_bytes:
        return "complete"
    if attempt >= max_attempts - 1:
        return "incomplete"
    return "grow"


def get_process_loaded_modules(pid: int, return_details: bool = False):
    """
    Get full list of module file paths loaded into a process via Win32 PSAPI EnumProcessModulesEx.

    Args:
        pid: Process ID to inspect
        return_details: If True, return (modules: list, paths_complete: bool)

    Returns:
        List of module file path strings (or tuple if return_details=True).

    Two different completeness facts are tracked, because they fail
    independently:
      * handle enumeration complete — EnumProcessModulesEx fit the buffer
      * module paths complete — every enumerated handle also yielded a path
    A truncated path buffer is not a full module list, so callers that need
    exact-path evidence must be told about it.
    """
    if sys.platform != "win32" or not pid:
        return ([], True) if return_details else []

    def _finish(modules, is_complete):
        # A list has no is_complete attribute. Attaching one raises
        # AttributeError, which the outer except used to turn into [].
        return _loaded_modules_result(modules, is_complete, return_details)

    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        PROCESS_QUERY_INFORMATION = 0x0400
        PROCESS_VM_READ = 0x0010
        LIST_MODULES_ALL = 0x03
        # Default ctypes prototypes truncate 64-bit HMODULE values to c_long.
        # GetModuleFileNameExW then raises OverflowError, and the outer except
        # used to report that as an empty module list.
        # Keep EnumProcessModulesEx on the default prototype: byref(HMODULE array)
        # is not an LP_c_void_p, and a strict POINTER(HMODULE) argtype rejects it.
        # GetModuleFileNameExW must accept a pointer-sized HMODULE or 64-bit
        # module addresses raise OverflowError and look like an empty list.
        kernel32.OpenProcess.restype = wintypes.HANDLE
        psapi.GetModuleFileNameExW.argtypes = [
            wintypes.HANDLE,
            wintypes.HMODULE,
            wintypes.LPWSTR,
            wintypes.DWORD,
        ]
        psapi.GetModuleFileNameExW.restype = wintypes.DWORD

        h_process = kernel32.OpenProcess(
            PROCESS_QUERY_INFORMATION | PROCESS_VM_READ,
            False,
            pid,
        )
        if not h_process:
            return _finish([], False)

        try:
            # Grow until cbNeeded fits. A truncated buffer is not a module list.
            # https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-enumprocessmodulesex
            current_capacity = 1024
            max_attempts = 4
            cb_needed = wintypes.DWORD()
            h_mods = None
            is_complete = False

            for attempt in range(max_attempts):
                h_mods = (wintypes.HMODULE * current_capacity)()
                res = psapi.EnumProcessModulesEx(
                    h_process,
                    ctypes.byref(h_mods),
                    ctypes.sizeof(h_mods),
                    ctypes.byref(cb_needed),
                    LIST_MODULES_ALL,
                )
                if not res:
                    return _finish([], False)

                needed_bytes = cb_needed.value
                current_bytes = ctypes.sizeof(h_mods)
                status = _psapi_buffer_status(needed_bytes, current_bytes, attempt, max_attempts)
                if status == "complete":
                    is_complete = True
                    break
                if status == "incomplete":
                    # Do not slice the short buffer and return it as the module list.
                    return _finish([], False)

                needed_count = (needed_bytes + ctypes.sizeof(wintypes.HMODULE) - 1) // ctypes.sizeof(wintypes.HMODULE)
                current_capacity = max(current_capacity * 2, needed_count)

            if not is_complete or h_mods is None:
                return _finish([], False)

            needed_count = cb_needed.value // ctypes.sizeof(wintypes.HMODULE)
            if needed_count > len(h_mods):
                return _finish([], False)
            actual_count = needed_count
            modules = []
            filename_buf = ctypes.create_unicode_buffer(1024)
            paths_complete = True
            for i in range(actual_count):
                h_mod = h_mods[i]
                if not h_mod:
                    continue
                length = psapi.GetModuleFileNameExW(
                    h_process,
                    h_mod,
                    filename_buf,
                    len(filename_buf),
                )
                if length <= 0:
                    # Handle enumerated but path unavailable: the list is short.
                    paths_complete = False
                    continue
                if length >= len(filename_buf):
                    # Truncated path. Treat as incomplete rather than pass a
                    # clipped string off as an exact absolute path.
                    paths_complete = False
                    continue
                modules.append(filename_buf.value)

            # is_complete covers handle enumeration; a caller that needs exact
            # paths must also respect paths_complete. Both are surfaced so the
            # caller can fail closed instead of silently accepting a short list.
            return _finish(modules, paths_complete)
        finally:
            kernel32.CloseHandle(h_process)
    except Exception:
        return _loaded_modules_result([], False, return_details)


def check_process_running(process_name: str) -> list:
    """
    Check if a process is running using Windows native commands (P2-009 fix).

    Args:
        process_name: Process name (e.g., "CNEXT.exe") — validated for safety.

    Returns:
        List of dictionaries with process information
    """
    import re
    if not process_name or not process_name.strip():
        return []
    if not re.match(r'^[a-zA-Z0-9_.\-]+\.exe$', process_name):
        return []

    # Fast path: sub-10ms native snapshot on Windows
    native_res = _check_process_running_win32(process_name)
    if native_res is not None:
        return native_res

    running_processes = []
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {process_name}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if result.stdout.strip():
            for line in result.stdout.strip().split("\n"):
                if process_name.lower() in line.lower():
                    parts = line.split()
                    if len(parts) >= 2:
                        try:
                            running_processes.append(
                                {"pid": int(parts[1]), "name": parts[0]}
                            )
                        except (ValueError, IndexError):
                            pass
    except Exception:
        pass

    return running_processes


def identify_target_cnext(
    launcher_pid: int = None,
    t_start: float = None,
    baseline_pids: set = None,
    max_window_seconds: float = 30.0,
) -> tuple:
    """Identify the exact CNEXT.exe instance spawned for this launch (L2).

    Args:
        launcher_pid: PID of the launcher process (e.g. cmd.exe spawned by Popen)
        t_start: Unix timestamp when launch was initiated
        baseline_pids: Set of CNEXT PIDs that existed BEFORE launch initiation
        max_window_seconds: Upper bound for creation time window to reject stale/unrelated launches

    Returns:
        (status, cnext_pid, evidence_dict)
        status in ("PASS", "FAIL", "UNKNOWN", "AMBIGUOUS")
    """
    snapshot = get_processes_snapshot_win32()
    snap_status = getattr(get_processes_snapshot_win32, "last_status", "ok")
    if snap_status == "failed":
        return "FAIL", None, {
            "reason": getattr(get_processes_snapshot_win32, "last_reason", None) or "process_snapshot_failed",
        }
    if snap_status == "unsupported":
        return "FAIL", None, {"reason": "process_snapshot_unsupported"}
    cnext_procs = [p for p in snapshot if p["name"].lower() == "cnext.exe"]

    if not cnext_procs:
        running = check_process_running("CNEXT.exe")
        if not running:
            return "FAIL", None, {"reason": "no_cnext_process_found"}
        cnext_procs = [{"pid": r["pid"], "parent_pid": None, "name": "CNEXT.exe"} for r in running]

    # Filter out baseline PIDs if provided (cannot be the newly spawned instance)
    if baseline_pids:
        fresh_cnext_procs = [p for p in cnext_procs if p["pid"] not in baseline_pids]
    else:
        fresh_cnext_procs = cnext_procs

    # Method 1: Check if launcher_pid is direct parent or ancestor
    if launcher_pid and snapshot:
        pid_to_parent = {p["pid"]: p["parent_pid"] for p in snapshot}
        for cp in fresh_cnext_procs:
            curr = cp["pid"]
            visited = set()
            while curr in pid_to_parent and curr not in visited:
                visited.add(curr)
                parent = pid_to_parent.get(curr)
                if parent == launcher_pid:
                    return "PASS", cp["pid"], {
                        "cnext_pid": cp["pid"],
                        "launcher_pid": launcher_pid,
                        "identification_method": "process_tree_ancestor_match",
                    }
                curr = parent

    # Method 2: Check creation time window with strict lower AND upper bounds (R-02 fix)
    query_failures = []
    if t_start:
        t_lower = t_start - 2.0
        t_upper = t_start + max_window_seconds
        candidates = []
        for cp in fresh_cnext_procs:
            ctime = get_process_creation_time_win32(cp["pid"])
            query_reason = getattr(get_process_creation_time_win32, "last_reason", None)
            if ctime is None and query_reason:
                query_failures.append(query_reason)
            if ctime is not None:
                # Started strictly within the launch window
                if t_lower <= ctime <= t_upper:
                    candidates.append((cp["pid"], ctime))
        if len(candidates) == 1:
            return "PASS", candidates[0][0], {
                "cnext_pid": candidates[0][0],
                "launcher_pid": launcher_pid,
                "identification_method": "creation_time_window_match",
                "creation_time": candidates[0][1],
                "t_start": t_start,
                "window": [t_lower, t_upper],
            }
        elif len(candidates) > 1:
            return "AMBIGUOUS", None, {
                "reason": "multiple_cnext_in_creation_window",
                "candidate_pids": [c[0] for c in candidates],
            }

    # Method 3: Unverified instances (R-02 fix: cannot prove correlation without tree or time evidence)
    # Fall back to observing existing unverified instance for P5.3 snapshot evidence (L2 UNKNOWN)
    target_unverified = fresh_cnext_procs if fresh_cnext_procs else cnext_procs
    privilege_blocked = bool(query_failures) and all(
        reason == "insufficient_privileges" for reason in query_failures
    )
    disappeared = bool(query_failures) and all(
        reason == "process_disappeared" for reason in query_failures
    )
    if len(target_unverified) == 1:
        if disappeared:
            return "FAIL", None, {
                "reason": "process_disappeared",
                "observed_pid": target_unverified[0]["pid"],
                "note": "Snapshot listed a CNEXT PID that could not be queried because it was gone.",
            }
        reason = (
            "insufficient_privileges"
            if privilege_blocked
            else "sole_cnext_without_tree_or_time_correlation"
        )
        return "UNKNOWN", target_unverified[0]["pid"], {
            "cnext_pid": target_unverified[0]["pid"],
            "launcher_pid": launcher_pid,
            "identification_method": "single_global_instance_unverified",
            "reason": reason,
            "note": "Single CNEXT detected but lacked parentage or creation-window correlation to this launch",
        }
    elif len(target_unverified) > 1:
        reason = (
            "insufficient_privileges"
            if privilege_blocked
            else "multiple_instances_cannot_disambiguate"
        )
        return "AMBIGUOUS", None, {
            "reason": reason,
            "observed_pids": [p["pid"] for p in target_unverified],
        }

    return "FAIL", None, {"reason": "no_cnext_process_found"}


def verify_module_loaded(pid: int, expected_dll_path: Path) -> tuple:
    """Verify L3: Check if expected_dll_path is loaded in process pid.

    Returns:
        (status, evidence_dict)
        status in ("PASS", "FAIL", "UNKNOWN", "NOT_RUN")
    """
    if not pid:
        return "NOT_RUN", {"reason": "no_cnext_pid_available"}

    loaded_res = get_process_loaded_modules(pid, return_details=True)
    if isinstance(loaded_res, tuple):
        loaded_modules, is_complete = loaded_res
    else:
        loaded_modules = loaded_res
        is_complete = getattr(loaded_modules, "is_complete", True)

    if not is_complete:
        return "UNKNOWN", {
            "reason": "module_enumeration_incomplete_capacity_exceeded",
            "enumeration_complete": False,
            "module_paths_complete": False,
            "total_loaded_modules": len(loaded_modules or []),
            "note": (
                "PSAPI buffer did not hold every module, enumeration failed, or at least "
                "one module path could not be read in full. Not a FAIL and not a module list."
            ),
        }
    if not loaded_modules:
        return "UNKNOWN", {"reason": "cannot_enumerate_process_modules_insufficient_privileges_or_exited"}

    exp_resolved = str(Path(expected_dll_path).resolve()).lower()
    exp_basename = Path(expected_dll_path).name.lower()
    matched = None
    same_name_others = []
    for mod in loaded_modules:
        mod_path = Path(mod)
        mod_resolved = str(mod_path.resolve()).lower()
        if mod_resolved == exp_resolved:
            if matched is None:
                matched = mod
        elif mod_path.name.lower() == exp_basename:
            same_name_others.append(mod)

    def _safe_sha256(p: Path):
        try:
            if not p.is_file():
                return None
            import hashlib
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    exp_sha256 = _safe_sha256(Path(expected_dll_path))

    if matched:
        ev = {
            "expected_path": exp_resolved,
            "matched_path": matched,
            "match_scope": "exact_absolute_physical_path",
            "enumeration_complete": True,
            "module_paths_complete": True,
            "duplicate_same_name_paths": same_name_others,
        }
        if exp_sha256:
            ev["expected_dll_sha256"] = exp_sha256
        return "PASS", ev

    if same_name_others:
        ev = {
            "expected_path": exp_resolved,
            "total_loaded_modules": len(loaded_modules),
            "match_found": False,
            "failure_kind": "stale_same_name_dll",
            "same_name_loaded_paths": same_name_others,
            "enumeration_complete": True,
            "module_paths_complete": True,
            "note": (
                "A DLL with the same filename is loaded from a different directory; "
                "this may be a stale or shadowing copy."
            ),
        }
        if exp_sha256:
            ev["expected_dll_sha256"] = exp_sha256
        return "FAIL", ev

    ev = {
        "expected_path": exp_resolved,
        "total_loaded_modules": len(loaded_modules),
        "match_found": False,
        "failure_kind": "not_loaded_possibly_deferred",
        "same_name_loaded_paths": [],
        "enumeration_complete": True,
        "module_paths_complete": True,
        "note": (
            "Target DLL is not currently mapped in the process; it may be delayed/lazy-loaded "
            "or never activated. Do not infer PASS."
        ),
    }
    if exp_sha256:
        ev["expected_dll_sha256"] = exp_sha256
    return "FAIL", ev


def _pid_running(pid: int) -> bool:
    """Return True if a CNEXT.exe process with this exact PID is still alive.

    Scoped to the PID rather than the process name: stop_catia loops over
    several PIDs, and a name-only lookup cannot tell whether the specific
    process it just killed actually exited or a sibling is still running.
    """
    return any(p["pid"] == pid for p in check_process_running("CNEXT.exe"))


def _wait_pid_exit(pid: int, attempts: int = 6) -> bool:
    """Wait for a PID to disappear, returning True once it is confirmed gone.

    A force-killed process is not necessarily absent from tasklist on the very
    next query, so a single check would report a false failure for a process
    that is in fact shutting down. Polls with a bounded budget and reports the
    truth if the process is genuinely still alive after it expires.
    """
    for attempt in range(attempts):
        if not _pid_running(pid):
            return True
        if attempt < attempts - 1:
            time.sleep(PROCESS_EXIT_SETTLE)
    return not _pid_running(pid)


def _first_non_pass_level(levels: dict) -> str:
    """Return the lowest level whose status is not PASS, or "NONE".

    highest_verified_level reports the highest PASS and therefore hides a
    failure above it: L3 FAIL with L2 PASS still yields "L2", which reads as
    "verified up to L2" rather than "L2 ok, L3 actively failed". Callers need
    the first level that stopped being proven so a FAIL cannot be mistaken for
    an untested level.
    """
    for lvl in ("L0", "L1", "L2", "L3", "L4", "L5"):
        entry = levels.get(lvl)
        if entry is not None and entry.get("status") != "PASS":
            return lvl
    return "NONE"


def _live_cmd_commandlines() -> str | None:
    """Return the concatenated command lines of all live cmd.exe processes.

    None means the query failed, i.e. in-use state is unknown and callers must
    not delete anything. Querying once and scanning the blob keeps orphan
    reclamation O(1) in subprocess calls instead of one WMIC spawn per file.
    """
    try:
        result = subprocess.run(
            ["wmic", "process", "where", "name='cmd.exe'", "get", "CommandLine"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if result.returncode != 0:
            return None
        return (result.stdout or "").lower()
    except Exception:
        return None


def _reclaim_stale_run_bats(logger=None) -> int:
    """Delete aged, unreferenced cade_run_*.bat files left by killed hosts.

    Self-deletion in the batch body covers the normal and stop_catia paths;
    this only reclaims files whose host cmd.exe was killed before the script
    could finish. A file must clear BOTH the age threshold AND the absence of
    any live cmd.exe reference. The in-use check is what actually protects an
    in-flight launch (a batch parked on `call mkrun` stays alive for the whole
    CATIA session and can far exceed the age threshold); the age test merely
    skips freshly written files before spending a WMIC query on them.
    Bails out entirely when the process query fails (never delete on doubt),
    and swallows per-file errors so reclamation cannot break a launch.

    Residual race: a cmd.exe that picks up a candidate between the WMIC query
    and the unlink would have its file removed underneath it. Not closed, and
    accepted for a once-per-launch safety net.
    """
    candidates = [
        path
        for path in glob.glob(str(Path(tempfile.gettempdir()) / "cade_run_*.bat"))
        if time.time() - os.path.getmtime(path) >= STALE_BAT_AGE_SECONDS
    ]
    if not candidates:
        return 0

    live_cmdlines = _live_cmd_commandlines()
    if live_cmdlines is None:
        return 0

    reclaimed = 0
    for path in candidates:
        try:
            if Path(path).name.lower() in live_cmdlines:
                continue
            os.unlink(path)
            reclaimed += 1
        except OSError:
            pass
    if reclaimed and logger:
        logger.write(f"Reclaimed {reclaimed} stale cade_run_*.bat file(s)")
    return reclaimed


def _runtime_view_state(caa_env, workspace_path):
    """Return (mounted, warning). mounted is True only when <ws>/<arch> exists."""
    if not workspace_path:
        return False, None
    caa_env.load_config()
    arch = caa_env.get_architecture() or "win_b64"
    runtime_view = Path(workspace_path) / arch
    if runtime_view.exists():
        return True, None
    return False, (
        f"Runtime View directory not found: {runtime_view} — "
        "CATDLLPath/CATDictionaryPath/CATMsgCatalogPath will NOT include "
        "this workspace's DLLs. Run build.py first to generate the Runtime View."
    )


def _mkrun_payload_error(cnext_args):
    """Return an error message if cnext_args cannot survive `mkrun -c`.

    mkrun does not parse the -c value with CRT rules: it splits it on plain
    spaces before re-launching CNEXT. All three spellings of a path with a
    space were tried on B28 and all truncate at the first space
    (``Cannot open library C:\\temp\\space``): bare, nested quotes, and
    backslash-escaped quotes. That is an mkrun limitation, not something the
    caller can escape, so refuse instead of writing a launcher that is
    guaranteed to fail silently.
    """
    spaced = [a for a in (cnext_args or []) if " " in str(a)]
    if not spaced:
        return None
    return (
        "mkrun cannot pass an argument containing a space: "
        + ", ".join('"%s"' % str(a) for a in spaced)
        + ". mkrun splits the -c payload on spaces before relaunching CNEXT, "
        "so quoting and escaping are both lost and the path is truncated at "
        "the first space. Move the macro/parameter file to a path without "
        "spaces, or run without a workspace so CATSTART is used instead."
    )


def _mkrun_cmd(caa_env, workspace_path, cnext_args=None, detach=True):
    """Build the mkrun launcher used by every workspace launch.

    CATSTART cannot mount a workspace Runtime View. mkrun, after tck_init /
    tck_profile / mkinit, is the CAA development entry. cnext_args (for
    example -macro / -batch) are handed to CNEXT through `mkrun -c` and
    therefore reach it with the Runtime View paths already set.

    detach=True (interactive start) returns as soon as the window is up, so
    CATIA outlives the Python process. detach=False (macro/batch) runs the
    batch in the foreground so the exit code and timeout belong to CNEXT,
    not to `start`. Returns (cmd_args, batfile).

    Raises ValueError when cnext_args cannot be expressed through `mkrun -c`
    (see _mkrun_payload_error).
    """
    caa_env.load_config()
    catia_path = Path(caa_env.config.get("CATIA_INSTALL", ""))
    arch = caa_env.get_architecture() or "win_b64"
    tck_init = catia_path / arch / "code" / "command" / "tck_init.bat"
    tck_profile = catia_path / arch / "TCK" / "command" / "tck_profile.bat"
    mkinit = catia_path / arch / "code" / "command" / "mkinit.bat"
    code_bin = catia_path / arch / "code" / "bin"
    code_command = catia_path / arch / "code" / "command"
    rv = f"{workspace_path}\\{arch}"
    tck_id = caa_env.resolve_tck_id()
    tck_profile_line = (
        f'call "{tck_profile}" {tck_id} > NUL 2>&1\r\n'
        if tck_profile.exists() and tck_id
        else ""
    )
    # -macro / -batch are CNEXT switches, not mkrun switches. mkrun parses its
    # own argv and aborts on anything it does not know, so appending them after
    # `mkrun` yields "illegal option" and CNEXT never starts. The command to
    # launch is passed through -c, so they have to be spelled
    #   mkrun -c "CNEXT <switches>"
    # mkrun splits that payload on plain spaces, so an argument containing one
    # cannot be expressed at all — fail loudly rather than emit a broken script.
    if cnext_args:
        payload_error = _mkrun_payload_error(cnext_args)
        if payload_error:
            raise ValueError(payload_error)
        parts = [str(arg).replace('"', "") for arg in cnext_args]
        mkrun_tail = 'call mkrun -c "CNEXT ' + " ".join(parts) + '"'
    else:
        mkrun_tail = "call mkrun"
    bat_content = (
        "@echo off\r\n"
        f'call "{tck_init}" > NUL 2>&1\r\n'
        f"{tck_profile_line}"
        f'call "{mkinit}" > NUL 2>&1\r\n'
        f"set PATH={code_bin};{code_command};%PATH%\r\n"
        f"set CATDLLPath={rv}\\code\\bin;%CATDLLPath%\r\n"
        f"set CATDictionaryPath={rv}\\code\\dictionary;%CATDictionaryPath%\r\n"
        f"set CATMsgCatalogPath={rv}\\resources\\msgcatalog;%CATMsgCatalogPath%\r\n"
        f"set CATReffilesPath={rv}\\reffiles;%CATReffilesPath%\r\n"
        f"set CATGraphicPath={rv}\\resources\\graphic;%CATGraphicPath%\r\n"
        f'cd /d "{workspace_path}"\r\n'
        f"{mkrun_tail}\r\n"
        # Self-delete once the script is done. The interpreter exits long
        # before a detached batch does, so a finally-block unlink races the
        # file handle. `(goto)` aborts the interpreter and releases it.
        '(goto) 2>nul & del "%~f0"\r\n'
    )
    # newline="" prevents text-mode \n -> \r\n translation from doubling the
    # \r\n already embedded in bat_content.
    with tempfile.NamedTemporaryFile(
        suffix=".bat", prefix="cade_run_", delete=False,
        mode="w", encoding="ascii", newline="",
    ) as f:
        f.write(bat_content)
        batfile = f.name
    # List form, not a pre-joined string: a TEMP path with spaces must stay
    # one argument, and quoting it inside `start` makes `start` treat it as
    # the window title. See start_catia_runtime.
    if detach:
        return ["cmd", "/c", "start", "/min", "cmd", "/c", batfile], batfile
    return ["cmd", "/c", batfile], batfile


def _catstart_cmd(caa_env, env_name, extra_args):
    """Bare CATSTART launcher. Does not mount any workspace Runtime View."""
    catstart = caa_env.get_catstart_path()
    if not catstart or not catstart.exists():
        return None, None, {"status": "error", "message": "CATSTART.exe not found"}
    if not env_name:
        env_name = caa_env.get_default_env()
    env_dir = caa_env.get_catenv_dir()
    cmd = [
        str(catstart),
        "-run", "CNEXT.exe",
        "-env", env_name,
        "-direnv", env_dir,
    ]
    cmd.extend(extra_args)
    return cmd, os.environ.copy(), None


def start_catia_runtime(
    workspace_path: str = None,
    env_name: str = None,
    wait_for_exit: bool = False,
    timeout: int = 300,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
    target_module: str = None,
) -> dict:
    """
    Start CATIA Runtime View (CNEXT)

    Args:
        workspace_path: Path to workspace with Runtime View (optional)
        env_name: CATIA environment name (e.g., 'CATIA.P3.V5-6R2018.B28')
        wait_for_exit: Wait for CATIA to exit before returning
        timeout: Timeout in seconds for startup detection
        entrypoint: Invocation source ("python_cli" | "cade_cli" | "kernel")
        orchestrated_by_kernel: True iff invoked and controlled by Kernel

    Returns:
        Dictionary with runtime status
    """

    logger = Logger("runtime.log")
    cache = Cache("runtime.json")

    # Do NOT clear the log. Each start used to unlink runtime.log first, so the
    # file only ever held the most recent launch and every earlier diagnostic
    # (including a failed or superseded one) was destroyed. Startup evidence has
    # to stay auditable after the fact; append instead and mark the boundary.
    logger.write("=" * 72, "INFO")
    logger.write("Starting CATIA Runtime View")

    from utils import verify_kernel_orchestration
    verified_kernel, verified_ep, audit_warning = verify_kernel_orchestration(
        orchestrated_by_kernel=orchestrated_by_kernel,
        entrypoint=entrypoint,
    )
    orchestrated_by_kernel = verified_kernel
    entrypoint = verified_ep

    start_time = datetime.now()
    logger.write(f"Entrypoint: {entrypoint} | Orchestrated by Kernel: {orchestrated_by_kernel}")
    if audit_warning:
        logger.write(f"TELEMETRY_AUDIT: {audit_warning}")

    if workspace_path:
        ws = Path(workspace_path)
        if not ws.exists():
            error_msg = f"Workspace path does not exist: {workspace_path}"
            logger.write(error_msg, "ERROR")
            err_res = {
                "status": "error",
                "message": error_msg,
                "entrypoint": entrypoint,
                "orchestrated_by_kernel": orchestrated_by_kernel,
                "operation": "start_runtime",
                "stage": "runtime_start",
            }
            if audit_warning:
                err_res["telemetry_audit_warning"] = audit_warning
            return err_res
        logger.write(f"Workspace: {workspace_path}")

    # Initialize environment
    caa_env = CAAEnvironment()

    # CATSTART handles its own environment via -direnv and -env.
    # We must NOT override standard CATIA env vars - only inject Runtime View paths.
    # Start with clean system environment
    env_vars = os.environ.copy()

    # Only add Runtime View paths if workspace is provided
    runtime_view_mounted = False
    if workspace_path:
        caa_env.load_config()
        arch = caa_env.get_architecture()
        runtime_view = Path(workspace_path) / arch

        if runtime_view.exists():
                runtime_bin = runtime_view / "code" / "bin"
                existing = env_vars.get("CATDLLPath", "")
                env_vars["CATDLLPath"] = str(runtime_bin) + (os.pathsep + existing if existing else "")
                logger.write(f"CATDLLPath += {runtime_bin}")
                print(f"Using Runtime View: {runtime_view}", file=sys.stderr)
                runtime_view_mounted = True
        else:
            warn = (
                f"Runtime View directory not found: {runtime_view} — "
                f"CATDLLPath/CATDictionaryPath/... will NOT include this "
                f"workspace's DLLs even though mkrun is used. Run build.py "
                f"first to generate the Runtime View."
            )
            logger.write(warn, "WARNING")
            print(f"[WARNING] {warn}", file=sys.stderr)

    # Workspace -> mkrun (CAA dev entry, Runtime View mounted).
    # No workspace -> CATSTART. That is a bare session: status can still be
    # "started" while no custom CAA DLL is loaded. Do not treat that as the
    # prescribed entry for verifying workspace tools.
    if workspace_path:
        # Reclaim orphaned bats before creating ours so the new file is not
        # a candidate (it is also too young to qualify).
        _reclaim_stale_run_bats(logger)
        cmd_args, _batfile = _mkrun_cmd(caa_env, workspace_path)
        logger.write(f"Using mkrun (workspace): {workspace_path}")
    else:
        cmd_args, _launch_env, bare_err = _catstart_cmd(
            caa_env, env_name, ["-nowindow"]
        )
        if bare_err:
            logger.write(bare_err["message"], "ERROR")
            return bare_err
        logger.write(f"Using CATSTART: {cmd_args[0]}")
        logger.write(f"Environment: {cmd_args[4]}")
        warning_msg = (
            "No workspace provided — starting a BARE CATIA session. "
            "Runtime View (CATDLLPath/CATDictionaryPath/CATMsgCatalogPath) is "
            "NOT mounted, so custom CAA DLLs will NOT be loaded. "
            "If you need a workspace's CAA tools available, restart with: "
            "python run.py <workspace_path>"
        )
        logger.write(warning_msg, "WARNING")
        print(f"[WARNING] {warning_msg}", file=sys.stderr)

    # Check if CATIA is already running
    running_catia = check_process_running("CNEXT.exe")
    baseline_cnext_pids = set()
    if running_catia:
        logger.write("CATIA is already running — stopping gracefully first")
        stop_catia(force=False)
        time.sleep(2)
        # Clean session files to prevent "热启动不可用" prompt
        _clean_cnext_sessions()
        # Record any remaining persistent PIDs as baseline to avoid false correlation
        baseline_cnext_pids = {p["pid"] for p in check_process_running("CNEXT.exe")}

    # Start CATIA
    try:
        cmd_line = " ".join(f'"{a}"' if " " in a else a for a in cmd_args)
        logger.write(f"Launching: {cmd_line}")

        # Layered Evidence: L0 & L1 static asset verification
        from runtime_view import check_runtime_view_l0, check_runtime_view_l1
        arch = caa_env.get_architecture() or "win_b64"
        if workspace_path:
            l0_res = check_runtime_view_l0(Path(workspace_path), architecture=arch)
            l1_res = check_runtime_view_l1(Path(workspace_path), architecture=arch, target_module=target_module)
            runtime_view_present = (l0_res["status"] == "PASS")
        else:
            l0_res = {"level": "L0", "status": "NOT_RUN", "check": "runtime_view_directory_present", "evidence": {"reason": "no_workspace_provided"}}
            l1_res = {"level": "L1", "status": "NOT_RUN", "check": "runtime_asset_integrity", "evidence": {"reason": "no_workspace_provided"}}
            runtime_view_present = False

        if wait_for_exit:
            # Start and wait for completion
            result = subprocess.run(
                cmd_args,
                env=env_vars,
                timeout=timeout,
                capture_output=True,
            )

            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()

            logger.write(f"CATIA exited with code: {result.returncode}")
            logger.write(f"Duration: {duration:.1f}s")

            levels = {
                "L0": l0_res,
                "L1": l1_res,
                "L2": {"level": "L2", "status": "NOT_RUN", "check": "target_process_identity", "evidence": {"reason": "process_already_exited"}},
                "L3": {"level": "L3", "status": "NOT_RUN", "check": "module_loaded_exact_path", "evidence": {"reason": "process_already_exited"}},
                "L4": {"level": "L4", "status": "NOT_RUN", "check": "object_modeler_dictionary_resolution_and_extension_activation", "evidence": {"reason": "process_already_exited"}},
                "L5": {"level": "L5", "status": "NOT_RUN", "check": "functional_verification", "evidence": {"reason": "process_already_exited"}},
            }
            highest_verified = "L1" if l1_res["status"] == "PASS" else ("L0" if l0_res["status"] == "PASS" else "NONE")

            runtime_result = {
                "status": "exited",
                "message": f"CATIA exited with code {result.returncode}",
                "exit_code": result.returncode,
                "duration_seconds": duration,
                "timestamp": start_time.isoformat(),
                "runtime_view_present": runtime_view_present,
                "runtime_view_mounted": runtime_view_present,  # deprecated alias: directory presence only
                "runtime_view_mounted_deprecated_notice": "runtime_view_mounted only asserts candidate directory presence. Refer to runtime_verification.levels for L0-L5 layered evidence.",
                "runtime_verification": {
                    "highest_verified_level": highest_verified,
                    "first_non_pass_level": _first_non_pass_level(levels),
                    "levels": levels,
                },
                "entrypoint": entrypoint,
                "orchestrated_by_kernel": orchestrated_by_kernel,
                "operation": "start_runtime",
                "stage": "runtime_start",
            }
        else:
            # Use Popen with CREATE_NO_WINDOW to suppress cmd popup.
            # DETACHED_PROCESS ensures CATIA survives Python exit.
            import subprocess as sp

            sp_proc = sp.Popen(
                cmd_args,
                env=env_vars,
                creationflags=sp.DETACHED_PROCESS,
                stdout=sp.DEVNULL,
                stderr=sp.DEVNULL,
            )
            raw_launcher_pid = getattr(sp_proc, 'pid', None)
            launcher_pid = int(raw_launcher_pid) if isinstance(raw_launcher_pid, int) else None

            logger.write(f"Launcher spawned (PID: {launcher_pid}), waiting for CNEXT...")
            runtime_result = None
            detected_cnext_pid = None
            unverified_cnext_pid = None
            cnext_id_status = "FAIL"
            cnext_id_evidence = {}

            for i in range(POLL_MAX_ATTEMPTS):
                time.sleep(POLL_INTERVAL)
                status, cnext_pid, evidence = identify_target_cnext(
                    launcher_pid=launcher_pid,
                    t_start=start_time.timestamp(),
                    baseline_pids=baseline_cnext_pids,
                )
                if status == "PASS" and cnext_pid:
                    detected_cnext_pid = cnext_pid
                    unverified_cnext_pid = None
                    cnext_id_status = status
                    cnext_id_evidence = evidence
                    logger.write(
                        f"CNEXT target identified (PID: {cnext_pid}) via {evidence.get('identification_method')} after {(i + 1) * POLL_INTERVAL:.1f}s"
                    )
                    break
                elif status == "UNKNOWN" and cnext_pid:
                    # AMBIGUOUS sticks. A later unverified PID must not overwrite it
                    # or the final report falls back to the old process.
                    if cnext_id_status != "AMBIGUOUS":
                        unverified_cnext_pid = cnext_pid
                        cnext_id_status = status
                        cnext_id_evidence = evidence
                    logger.write(f"CNEXT observed (PID: {cnext_pid}) without correlation — continuing to poll")
                elif status == "AMBIGUOUS":
                    unverified_cnext_pid = None
                    cnext_id_status = status
                    cnext_id_evidence = evidence
                    logger.write(f"CNEXT instances ambiguous after {(i + 1) * POLL_INTERVAL:.1f}s")
                elif status == "FAIL":
                    # FAIL clears an unverified PID. A later FAIL also replaces
                    # AMBIGUOUS: a stale conflict is not a current observation.
                    # Polling continues so a later correlated PASS can still win.
                    previous_unverified = unverified_cnext_pid
                    unverified_cnext_pid = None
                    fail_evidence = dict(evidence or {})
                    if previous_unverified and fail_evidence.get("reason") == "no_cnext_process_found":
                        fail_evidence["reason"] = "process_disappeared"
                        fail_evidence["previous_pid"] = previous_unverified
                        fail_evidence["note"] = (
                            "The earlier unverified PID is no longer a candidate and is not this launch."
                        )
                    elif (
                        cnext_id_evidence.get("reason") == "process_disappeared"
                        and fail_evidence.get("reason") == "no_cnext_process_found"
                    ):
                        # Continued empty polls must not erase the disappearance classification.
                        fail_evidence = dict(cnext_id_evidence)
                    cnext_id_status = "FAIL"
                    cnext_id_evidence = fail_evidence
                    logger.write(
                        f"CNEXT identification failed ({fail_evidence.get('reason')}) after {(i + 1) * POLL_INTERVAL:.1f}s"
                    )

            # Determine final process identity status and effective PID
            if detected_cnext_pid:
                effective_pid = detected_cnext_pid
                l2_status = "PASS"
            elif cnext_id_status == "AMBIGUOUS":
                effective_pid = None
                l2_status = "AMBIGUOUS"
            elif unverified_cnext_pid:
                effective_pid = unverified_cnext_pid
                l2_status = "UNKNOWN"
            else:
                effective_pid = None
                l2_status = cnext_id_status  # "FAIL"

            # Layered Evidence: L2 & L3
            l2_res = {
                "level": "L2",
                "status": l2_status,
                "check": "target_process_identity",
                "evidence": cnext_id_evidence,
            }

            if l2_status == "PASS" and detected_cnext_pid and workspace_path and runtime_view_present:
                if target_module:
                    norm_mod = target_module[:-2] if target_module.endswith(".m") else target_module
                    target_dll_path = Path(workspace_path) / arch / "code" / "bin" / f"{norm_mod}.dll"
                    l3_status, l3_ev = verify_module_loaded(detected_cnext_pid, target_dll_path)
                    l3_res = {
                        "level": "L3",
                        "status": l3_status,
                        "check": "module_loaded_exact_path",
                        "evidence": l3_ev,
                    }
                else:
                    # R-04 fix: Do NOT substitute arbitrary first DLL; require explicit target_module
                    l3_res = {
                        "level": "L3",
                        "status": "NOT_RUN",
                        "check": "module_loaded_exact_path",
                        "evidence": {
                            "reason": "target_module_not_specified",
                            "note": "L3 exact module verification requires explicit target_module parameter",
                        },
                    }
            else:
                l3_res = {
                    "level": "L3",
                    "status": "NOT_RUN",
                    "check": "module_loaded_exact_path",
                    "evidence": {
                        "reason": (
                            "multiple_instances_ambiguous"
                            if l2_status == "AMBIGUOUS"
                            else (
                                "target_process_not_verified"
                                if unverified_cnext_pid
                                else "cnext_pid_or_workspace_unavailable"
                            )
                        )
                    },
                }

            # L4: Honest boundary — no public uninstrumented probe in B28
            l4_res = {
                "level": "L4",
                "status": "UNKNOWN" if (effective_pid and l2_status in ("PASS", "UNKNOWN")) else "NOT_RUN",
                "check": "object_modeler_dictionary_resolution_and_extension_activation",
                "evidence": {
                    "reason": "no_runtime_hook_in_b28",
                    "note": "CAA V5 B28 provides no public uninstrumented probe for Object Modeler dictionary resolution and extension activation",
                },
            }

            # L5: Functional check (macro/StartCommand not yet invoked)
            l5_res = {
                "level": "L5",
                "status": "NOT_RUN",
                "check": "functional_verification",
                "evidence": {"reason": "no_functional_test_performed"},
            }

            levels = {
                "L0": l0_res,
                "L1": l1_res,
                "L2": l2_res,
                "L3": l3_res,
                "L4": l4_res,
                "L5": l5_res,
            }

            # Compute highest verified level
            highest_verified = "NONE"
            for lvl in ("L5", "L4", "L3", "L2", "L1", "L0"):
                if levels[lvl]["status"] == "PASS":
                    highest_verified = lvl
                    break

            # highest_verified_level alone cannot distinguish "L3 was never
            # tested" from "L3 was tested and failed". Expose the boundary.
            first_non_pass = _first_non_pass_level(levels)

            if l2_status == "PASS" and effective_pid:
                runtime_result = {
                    "status": "started",
                    "message": "CATIA started successfully",
                    "pid": effective_pid,
                    "timestamp": start_time.isoformat(),
                    "runtime_view_present": runtime_view_present,
                    "runtime_view_mounted": runtime_view_present,  # deprecated alias
                    "runtime_view_mounted_deprecated_notice": "runtime_view_mounted only asserts candidate directory presence. Refer to runtime_verification.levels for L0-L5 layered evidence.",
                    "runtime_verification": {
                        "highest_verified_level": highest_verified,
                        "first_non_pass_level": first_non_pass,
                        "levels": levels,
                    },
                    "entrypoint": entrypoint,
                    "orchestrated_by_kernel": orchestrated_by_kernel,
                    "operation": "start_runtime",
                    "stage": "runtime_start",
                }
            elif l2_status == "UNKNOWN" and effective_pid:
                runtime_result = {
                    "status": "started",
                    "message": "CATIA process detected (unverified correlation)",
                    "pid": effective_pid,
                    "timestamp": start_time.isoformat(),
                    "runtime_view_present": runtime_view_present,
                    "runtime_view_mounted": runtime_view_present,  # deprecated alias
                    "runtime_view_mounted_deprecated_notice": "runtime_view_mounted only asserts candidate directory presence. Refer to runtime_verification.levels for L0-L5 layered evidence.",
                    "runtime_verification": {
                        "highest_verified_level": highest_verified,
                        "first_non_pass_level": first_non_pass,
                        "levels": levels,
                    },
                    "entrypoint": entrypoint,
                    "orchestrated_by_kernel": orchestrated_by_kernel,
                    "operation": "start_runtime",
                    "stage": "runtime_start",
                }
            elif l2_status == "AMBIGUOUS":
                runtime_result = {
                    "status": "ambiguous",
                    "message": "Multiple CATIA instances detected but cannot unambiguously associate with launcher",
                    "timestamp": start_time.isoformat(),
                    "runtime_view_present": runtime_view_present,
                    "runtime_view_mounted": runtime_view_present,
                    "runtime_view_mounted_deprecated_notice": "runtime_view_mounted only asserts candidate directory presence. Refer to runtime_verification.levels for L0-L5 layered evidence.",
                    "runtime_verification": {
                        "highest_verified_level": highest_verified,
                        "first_non_pass_level": first_non_pass,
                        "levels": levels,
                    },
                    "entrypoint": entrypoint,
                    "orchestrated_by_kernel": orchestrated_by_kernel,
                    "operation": "start_runtime",
                    "stage": "runtime_start",
                }
            else:
                logger.write("CNEXT still initializing (continuing in background)")
                runtime_result = {
                    "status": "launching",
                    "message": "CATIA launch initiated (still initializing)",
                    "timestamp": start_time.isoformat(),
                    "runtime_view_present": runtime_view_present,
                    "runtime_view_mounted": runtime_view_present,
                    "runtime_view_mounted_deprecated_notice": "runtime_view_mounted only asserts candidate directory presence. Refer to runtime_verification.levels for L0-L5 layered evidence.",
                    "runtime_verification": {
                        "highest_verified_level": highest_verified,
                        "first_non_pass_level": first_non_pass,
                        "levels": levels,
                    },
                    "entrypoint": entrypoint,
                    "orchestrated_by_kernel": orchestrated_by_kernel,
                    "operation": "start_runtime",
                    "stage": "runtime_start",
                }

        # P5.3 Envelope attachment (branch-driven, preserving raw fields)
        raw_snapshot = dict(runtime_result)
        cur_status = runtime_result.get("status")
        if cur_status == "exited":
            runtime_result["execution"] = {
                "status": "completed",
                "action_result": "exited",
                "raw": raw_snapshot,
            }
            runtime_result["verification"] = {
                "status": "not_run",
                "check": "none",
                "evidence": {
                    "reason": "launcher_exit_code_does_not_prove_cnext_lifecycle",
                    "levels": runtime_result["runtime_verification"]["levels"],
                },
            }
        elif cur_status in ("started", "ambiguous"):
            # Dynamic instance_scope based on L2 identity evidence
            l2_scope = "global_image_name_snapshot_only"
            if levels.get("L2", {}).get("status") == "PASS":
                l2_scope = "target_instance_verified"
            elif levels.get("L2", {}).get("status") == "AMBIGUOUS":
                l2_scope = "multiple_instances_unresolved"

            runtime_result["execution"] = {
                "status": "completed",
                "action_result": cur_status,
                "raw": raw_snapshot,
            }
            runtime_result["verification"] = {
                "status": "observed",
                "check": "cnext_process_scan",
                "evidence": {
                    "target_image": "CNEXT.exe",
                    "observed_process": "CNEXT.exe",
                    "pid": runtime_result.get("pid"),
                    "match_found": True,
                    "instance_scope": l2_scope,
                    "highest_verified_level": highest_verified,
                    "first_non_pass_level": runtime_result["runtime_verification"].get("first_non_pass_level"),
                    "levels": runtime_result["runtime_verification"]["levels"],
                },
            }
        elif cur_status == "launching":
            runtime_result["execution"] = {
                "status": "completed",
                "action_result": "launching",
                "raw": raw_snapshot,
            }
            runtime_result["verification"] = {
                "status": "not_run",
                "check": "catia_start_pending",
                "evidence": {
                    "reason": "launch_initiated_polling_window_expired",
                    "v1_classification": "not_specified_in_v1",
                    "highest_verified_level": highest_verified,
                    "first_non_pass_level": runtime_result["runtime_verification"].get("first_non_pass_level"),
                    "levels": runtime_result["runtime_verification"]["levels"],
                },
            }
        else:
            runtime_result["execution"] = {
                "status": "completed",
                "action_result": cur_status,
                "raw": raw_snapshot,
            }
            runtime_result["verification"] = {
                "status": "not_run",
                "check": "none",
                "evidence": {"reason": f"unhandled_status_{cur_status}"},
            }

        if audit_warning:
            runtime_result["telemetry_audit_warning"] = audit_warning

        # Save to cache
        cache.save(runtime_result)

        return runtime_result

    except subprocess.TimeoutExpired:
        error_msg = f"CATIA startup timeout after {timeout} seconds"
        logger.write(error_msg, "ERROR")
        res = {
            "status": "timeout",
            "message": error_msg,
            "timeout_seconds": timeout,
            "entrypoint": entrypoint,
            "orchestrated_by_kernel": orchestrated_by_kernel,
            "operation": "start_runtime",
            "stage": "runtime_start",
        }
        if audit_warning:
            res["telemetry_audit_warning"] = audit_warning
        raw_snapshot = dict(res)
        res["execution"] = {
            "status": "timeout",
            "action_result": "timeout",
            "raw": raw_snapshot,
        }
        res["verification"] = {
            "status": "not_run",
            "check": "none",
            "evidence": {"reason": "startup_timeout"},
        }
        return res

    except Exception as e:
        error_msg = f"Runtime exception: {str(e)}"
        logger.write(error_msg, "ERROR")
        res = {
            "status": "error",
            "message": error_msg,
            "exception": str(e),
            "entrypoint": entrypoint,
            "orchestrated_by_kernel": orchestrated_by_kernel,
            "operation": "start_runtime",
            "stage": "runtime_start",
        }
        if audit_warning:
            res["telemetry_audit_warning"] = audit_warning
        raw_snapshot = dict(res)
        res["execution"] = {
            "status": "error",
            "action_result": "error",
            "raw": raw_snapshot,
        }
        res["verification"] = {
            "status": "not_run",
            "check": "none",
            "evidence": {"reason": "startup_exception"},
        }
        return res


def _quit_catia_via_com(timeout: int = 60) -> tuple:
    """Ask a running CATIA to close itself through COM `Application.Quit`.

    Returns (status, detail) where status is "quit", "unavailable" or "failed".

    A taskkill /F on CNEXT corrupts DialogPosition.CATSettings and can make the
    next launch block on a "Warm Start" recovery modal, which presents to the
    user as "CATIA will not open". COM Quit lets CATIA flush its own state and
    is therefore the only safe way to close an interactive session.
    """
    script = (
        "Option Explicit\r\n"
        "Dim app\r\n"
        "On Error Resume Next\r\n"
        'Set app = GetObject(, "CATIA.Application")\r\n'
        "If Err.Number <> 0 Then WScript.Quit 1\r\n"
        "Err.Clear\r\n"
        "app.Quit\r\n"
        "If Err.Number <> 0 Then WScript.Quit 2\r\n"
        "WScript.Quit 0\r\n"
    )
    try:
        with tempfile.NamedTemporaryFile(
            suffix=".vbs", prefix="cade_quit_", delete=False,
            mode="w", encoding="ascii", newline="",
        ) as f:
            f.write(script)
            script_path = f.name
    except Exception as exc:
        return "unavailable", f"could not write quit script: {type(exc).__name__}: {exc}"

    try:
        result = subprocess.run(
            ["cscript", "//nologo", script_path],
            capture_output=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        return "unavailable", "cscript not found"
    except subprocess.TimeoutExpired:
        return "failed", f"COM Quit did not return within {timeout}s"
    except OSError as exc:
        return "unavailable", f"cscript could not be launched: {exc}"
    except Exception as exc:
        # This path is best-effort with a guaranteed taskkill fallback, so no
        # failure here may abort stop_catia. Any unexpected error (including an
        # injected fault at the OS boundary) degrades to "unavailable" and the
        # caller still gets to kill the process. The exception type is kept in
        # the detail so the degradation stays visible instead of silent.
        return "unavailable", f"COM Quit probe raised {type(exc).__name__}: {exc}"
    finally:
        try:
            os.remove(script_path)
        except OSError:
            pass

    # 1 = no running CATIA reachable through COM. That is not an error: a
    # session started without a registered COM server still has to be stopped.
    if result.returncode == 1:
        return "unavailable", "no CATIA COM server reachable"
    if result.returncode != 0:
        return "failed", f"COM Quit exited with code {result.returncode}"
    return "quit", "CATIA closed through COM Application.Quit"


def stop_catia(
    force: bool = False,
    entrypoint: str = "python_cli",
    orchestrated_by_kernel: bool = False,
) -> dict:
    """
    Stop all running CATIA processes.

    Interactive sessions are closed through COM `Application.Quit` first, because
    a force kill corrupts CATSettings and can block the next launch. taskkill is
    only used for processes COM could not reach, and /F remains the last resort.

    Args:
        force: Skip graceful shutdown entirely and force-kill immediately
        entrypoint: Invocation source ("python_cli" | "cade_cli" | "kernel")
        orchestrated_by_kernel: True iff invoked and controlled by Kernel

    Returns:
        Dictionary with stop result
    """
    from utils import verify_kernel_orchestration
    verified_kernel, verified_ep, audit_warning = verify_kernel_orchestration(
        orchestrated_by_kernel=orchestrated_by_kernel,
        entrypoint=entrypoint,
    )
    orchestrated_by_kernel = verified_kernel
    entrypoint = verified_ep

    running = check_process_running("CNEXT.exe")
    if not running:
        not_running_res = {
            "status": "not_running",
            "message": "CATIA is not running",
            "entrypoint": entrypoint,
            "orchestrated_by_kernel": orchestrated_by_kernel,
            "operation": "stop_runtime",
            "stage": "runtime_stop",
        }
        if audit_warning:
            not_running_res["telemetry_audit_warning"] = audit_warning
        not_running_res["execution"] = {
            "status": "completed",
            "action_result": "not_running",
            "raw": dict(not_running_res),
        }
        not_running_res["verification"] = {
            "status": "observed",
            "check": "cnext_process_scan",
            "evidence": {
                "target_image": "CNEXT.exe",
                "match_found": False,
                "instance_scope": "single_query_snapshot_only",
            },
        }
        return not_running_res

    pids = [p["pid"] for p in running]
    stopped = []
    failed = []
    graceful_method = None
    graceful_detail = None

    # Closing an interactive session through COM lets CATIA flush its own state
    # files. Everything below this block can still force-kill, so a graceful
    # path has to come first whenever the caller did not ask for force.
    if not force:
        graceful_method, graceful_detail = _quit_catia_via_com()
        if graceful_method == "quit":
            # _wait_pid_exit returns True once the PID is gone, so the survivors
            # are the ones that returned False. Selecting on the negated test is
            # what keeps the taskkill fallback alive for a session COM could not
            # close; the inverse silently dropped exactly those PIDs.
            alive = [pid for pid in pids if not _wait_pid_exit(pid, attempts=40)]
            stopped.extend(pid for pid in pids if pid not in alive)
            pids = alive

    taskkill_candidates = list(pids)

    for pid in pids:
        try:
            if not force:
                # Graceful shutdown first
                subprocess.run(
                    ["taskkill", "/PID", str(pid)],
                    capture_output=True,
                    timeout=15,
                )
                time.sleep(5)  # CNEXT needs time to flush state files
                # Check if still running
                if _pid_running(pid):
                    # Force kill
                    subprocess.run(
                        ["taskkill", "/F", "/PID", str(pid)],
                        capture_output=True,
                        timeout=10,
                    )
                    time.sleep(PROCESS_EXIT_SETTLE)
            else:
                # Force kill immediately
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=10,
                )
                time.sleep(PROCESS_EXIT_SETTLE)
        except Exception:
            # Last resort: force kill
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=10,
                )
                time.sleep(PROCESS_EXIT_SETTLE)
            except Exception:
                pass

        # taskkill reports failure through its exit code and never raises, so
        # a bare `stopped.append(pid)` used to claim success for processes
        # that were still alive. Confirm against the live process list instead.
        if _wait_pid_exit(pid):
            stopped.append(pid)
        else:
            failed.append(pid)

    if force:
        method = "force"
    elif graceful_method == "quit":
        method = "com" if not taskkill_candidates else "com+taskkill"
    else:
        method = "graceful+force"
    if failed and not stopped:
        status = "failed"
    elif failed:
        status = "partial"
    else:
        status = "stopped"
    message = f"Stopped {len(stopped)} process(es) [{method}]"
    if failed:
        message += f" — {len(failed)} still running (pid={failed})"
    res = {
        "status": status,
        "message": message,
        "stopped": stopped,
        "failed": failed,
        "entrypoint": entrypoint,
        "orchestrated_by_kernel": orchestrated_by_kernel,
        "operation": "stop_runtime",
        "stage": "runtime_stop",
    }
    if graceful_method is not None:
        res["graceful_method"] = graceful_method
        res["graceful_detail"] = graceful_detail
    if audit_warning:
        res["telemetry_audit_warning"] = audit_warning
    raw_snapshot = dict(res)
    res["execution"] = {
        "status": "completed",
        "action_result": status,
        "raw": raw_snapshot,
    }
    res["verification"] = {
        "status": "observed",
        "check": "cnext_process_scan",
        "evidence": {
            "target_image": "CNEXT.exe",
            "stopped_pids": stopped,
            "failed_pids": failed,
            "instance_scope": "post_stop_process_scan",
        },
    }
    return res


def check_catia_running() -> dict:
    """
    Check if CATIA is currently running

    Returns:
        Dictionary with status information
    """
    running_processes = check_process_running("CNEXT.exe")

    if running_processes:
        return {
            "status": "running",
            "message": f"Found {len(running_processes)} CATIA process(es)",
            "processes": running_processes,
        }
    else:
        return {"status": "not_running", "message": "CATIA is not running"}


# ─── Named Run Functions (AI-Friendly) ────────────────────────────


def run_catia_macro(
    macro_path: str,
    env_name: str = None,
    timeout: int = 300,
    workspace_path: str = None,
) -> dict:
    """
    Run a CATScript macro in CATIA (CNEXT -macro).

    A workspace uses the same mkrun launcher as start_catia_runtime, so
    CATDLLPath/CATDictionaryPath/CATMsgCatalogPath come from the Runtime
    View. CATSTART is only the no-workspace fallback and does not load
    custom CAA DLLs.

    Args:
        macro_path: Path to .CATScript file
        env_name: CATIA environment name (bare CATSTART fallback only)
        timeout: Timeout in seconds
        workspace_path: Workspace whose Runtime View must be visible

    Returns:
        Dictionary with execution result
    """
    mp = Path(macro_path)
    if not mp.is_file():
        return {"status": "error", "message": f"Macro file not found: {macro_path}"}

    caa_env = CAAEnvironment()
    mounted, missing = _runtime_view_state(caa_env, workspace_path)
    if missing:
        print(f"[WARNING] {missing}", file=sys.stderr)

    try:
        if workspace_path:
            macro_args = ["-macro", str(mp)]
            payload_error = _mkrun_payload_error(macro_args)
            if payload_error:
                return {"status": "error", "message": payload_error,
                        "macro": str(macro_path), "launcher": "mkrun"}
            cmd_args, _bat = _mkrun_cmd(
                caa_env, workspace_path, macro_args, detach=False
            )
            launch_env = None
        else:
            cmd_args, launch_env, bare_err = _catstart_cmd(
                caa_env, env_name, ["-nowindow", "-macro", str(mp)]
            )
            if bare_err:
                return bare_err
            print(
                "[WARNING] No workspace provided — macro runs in a BARE "
                "CATIA session. Custom CAA DLLs will NOT be loaded.",
                file=sys.stderr,
            )

        result = subprocess.run(
            cmd_args,
            capture_output=True,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=launch_env,
        )
        return {
            "status": "success" if result.returncode == 0 else "failed",
            "message": f"Macro execution completed (exit {result.returncode})",
            "macro": str(macro_path),
            "exit_code": result.returncode,
            "runtime_view_present": mounted,
            "runtime_view_mounted": mounted,  # deprecated alias: directory presence only
            "runtime_view_mounted_deprecated_notice": "runtime_view_mounted only asserts candidate directory presence. It is not evidence that CATIA mounted the workspace.",
            "launcher": "mkrun" if workspace_path else "CATSTART",
        }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "message": f"Macro timed out after {timeout}s"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


def run_catia_batch(
    batch_script: str = None,
    env_name: str = None,
    timeout: int = 600,
    workspace_path: str = None,
) -> dict:
    """
    Run CATIA in batch mode (CNEXT -batch).

    Same launcher split as run_catia_macro: workspace -> mkrun with the
    Runtime View mounted; no workspace -> bare CATSTART, no custom DLLs.

    Args:
        batch_script: Optional batch script path
        env_name: CATIA environment name (bare CATSTART fallback only)
        timeout: Timeout in seconds
        workspace_path: Workspace whose Runtime View must be visible

    Returns:
        Dictionary with execution result
    """
    caa_env = CAAEnvironment()
    mounted, missing = _runtime_view_state(caa_env, workspace_path)
    if missing:
        print(f"[WARNING] {missing}", file=sys.stderr)

    extra = ["-batch"]
    if batch_script:
        bp = Path(batch_script)
        if not bp.is_file():
            return {"status": "error", "message": f"Batch script not found: {batch_script}"}
        extra.extend(["-macro", batch_script])

    try:
        if workspace_path:
            payload_error = _mkrun_payload_error(extra)
            if payload_error:
                return {"status": "error", "message": payload_error,
                        "launcher": "mkrun"}
            cmd_args, _bat = _mkrun_cmd(
                caa_env, workspace_path, extra, detach=False
            )
            launch_env = None
        else:
            cmd_args, launch_env, bare_err = _catstart_cmd(
                caa_env, env_name, extra
            )
            if bare_err:
                return bare_err
            print(
                "[WARNING] No workspace provided — batch runs in a BARE "
                "CATIA session. Custom CAA DLLs will NOT be loaded.",
                file=sys.stderr,
            )

        result = subprocess.run(
            cmd_args,
            capture_output=True,
            timeout=timeout,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=launch_env,
        )
        return {
            "status": "success" if result.returncode == 0 else "failed",
            "message": f"Batch execution completed (exit {result.returncode})",
            "exit_code": result.returncode,
            "runtime_view_present": mounted,
            "runtime_view_mounted": mounted,  # deprecated alias: directory presence only
            "runtime_view_mounted_deprecated_notice": "runtime_view_mounted only asserts candidate directory presence. It is not evidence that CATIA mounted the workspace.",
            "launcher": "mkrun" if workspace_path else "CATSTART",
        }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "message": f"Batch timed out after {timeout}s"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


def run_catia_with_env(
    env_name: str, workspace_path: str = None, timeout: int = 60
) -> dict:
    """Start CATIA with a specific environment (CNEXT -env)"""
    return start_catia_runtime(
        workspace_path=workspace_path, env_name=env_name, timeout=timeout
    )


def _pe_exports(dll_path: Path):
    """Return the export names of a PE DLL, or _pe_exports on failure.

    Pure stdlib (struct only) — the project ships no dependencies and the
    task is a read-only header walk, so a ctypes/PyWin32 binding would add
    risk without adding information.
    """
    try:
        data = Path(dll_path).read_bytes()
        if len(data) < 0x40 or data[:2] != b"MZ":
            return None
        e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
        if data[e_lfanew:e_lfanew + 4] != b"PE\0\0":
            return None
        coff = e_lfanew + 4
        n_sections = struct.unpack_from("<H", data, coff + 2)[0]
        opt_size = struct.unpack_from("<H", data, coff + 16)[0]
        opt = coff + 20
        magic = struct.unpack_from("<H", data, opt)[0]
        if magic == 0x20B:      # PE32+
            dd_off = opt + 112
        elif magic == 0x10B:    # PE32
            dd_off = opt + 96
        else:
            return None
        export_rva, export_size = struct.unpack_from("<II", data, dd_off)
        if not export_rva or not export_size:
            return []
        sec_off = opt + opt_size
        sections = []
        for i in range(n_sections):
            base = sec_off + i * 40
            vsize, vaddr, rsize, raddr = struct.unpack_from("<IIII", data, base + 8)
            sections.append((vaddr, max(vsize, rsize), raddr))

        def rva_to_off(rva):
            for vaddr, span, raddr in sections:
                if vaddr <= rva < vaddr + span:
                    return raddr + (rva - vaddr)
            return None

        hdr = rva_to_off(export_rva)
        if hdr is None or hdr + 40 > len(data):
            return None
        n_names = struct.unpack_from("<I", data, hdr + 24)[0]
        names_rva = struct.unpack_from("<I", data, hdr + 32)[0]
        names_off = rva_to_off(names_rva)
        if names_off is None:
            return None
        out = []
        for i in range(min(n_names, 4096)):
            str_rva = struct.unpack_from("<I", data, names_off + i * 4)[0]
            s_off = rva_to_off(str_rva)
            if s_off is None:
                continue
            end = data.find(b"\0", s_off)
            if end < 0:
                continue
            out.append(data[s_off:end].decode("ascii", "replace"))
        return out
    except (OSError, struct.error, ValueError):
        return None


def _batch_search_dirs(caa_env, workspace_path):
    """Directories CATBatch scans for a batch descriptor, highest priority first.

    CATBatch resolves a parameter file's `batch_name` against every
    `batchdesc/` directory reachable from BATCH_PATH (string evidence in
    CATBatchUtils.dll), falling back to the CATIA install's own resources.
    The Runtime View must come first so a workspace descriptor shadows an
    official one of the same name.
    """
    dirs = []
    arch = caa_env.get_architecture() or "win_b64"
    if workspace_path:
        rv = Path(workspace_path) / arch / "resources" / "batchdesc"
        dirs.append(rv)
    catia_path = Path(caa_env.config.get("CATIA_INSTALL", "") or "")
    if str(catia_path) not in ("", "."):
        dirs.append(catia_path / arch / "resources" / "batchdesc")
    return dirs


def _read_batch_param(param_file: Path):
    """Extract batch_name + declared input files from a CATBatch parameter XML."""
    import xml.etree.ElementTree as ET

    info = {"batch_name": None, "inputs": [], "outputs": []}
    try:
        root = ET.parse(str(param_file)).getroot()
    except (ET.ParseError, OSError) as e:
        return info, f"parameter file is not well-formed XML: {e}"
    info["batch_name"] = root.get("batch_name")
    for tag, key in (("inputParameters", "inputs"), ("outputParameters", "outputs")):
        for section in root.findall(tag):
            for node in section:
                path = node.get("filePath") or node.get("folderPath")
                if path:
                    info[key].append(path)
    return info, None


def run_caa_batch(
    param_file: str,
    workspace_path: str = None,
    timeout: int = 900,
    dry_run: bool = False,
) -> dict:
    """Run a compiled CAA batch through CATBatch.exe (descriptor-driven).

    This is NOT the same mechanism as run_catia_batch: that one runs a
    *script* through `CNEXT -batch -macro` and needs a CATMain entry point.
    CATBatch loads a *library* and calls its `batchmain` export, resolving
    the library from a descriptor named by the parameter file's batch_name.

    Preflight is the point of this function. CATBatch's own failure mode is
    an AFWIN modal dialog plus a non-zero exit code with no stdout, so every
    check that can be done statically is done before the process starts:
    descriptor found, referenced DLL present, DLL exports `batchmain`, and
    declared input files exist.
    """
    caa_env = CAAEnvironment()
    caa_env.load_config()

    pf = Path(param_file)
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        return ok

    if not add("parameter_file_exists", pf.is_file(), str(pf)):
        return {"status": "error", "message": f"Parameter file not found: {pf}",
                "checks": checks}

    info, parse_err = _read_batch_param(pf)
    if not add("parameter_file_parses", parse_err is None, parse_err or str(pf)):
        return {"status": "error", "message": parse_err, "checks": checks}

    batch_name = info.get("batch_name")
    if not add("batch_name_present", bool(batch_name),
               f"batch_name={batch_name!r}"):
        return {"status": "error",
                "message": "parameter file has no batch_name attribute",
                "checks": checks}

    # Descriptor resolution — the exact place the BatchSample collision happened:
    # a wrong batch_name silently matched an official descriptor and reported
    # "Entry point <batchmain> not found" for a DLL the author never wrote.
    search_dirs = _batch_search_dirs(caa_env, workspace_path)
    descriptor = None
    searched = []
    for d in search_dirs:
        candidate = d / f"{batch_name}.xml"
        searched.append(str(candidate))
        if candidate.is_file():
            descriptor = candidate
            break
    if not add("descriptor_found", descriptor is not None,
               f"batch_name={batch_name!r} searched={searched}"):
        return {"status": "error",
                "message": (f"No batch descriptor named '{batch_name}.xml'. "
                            f"CATBatch would fall back to an official "
                            f"descriptor of the same name and report a "
                            f"misleading 'batchmain not found'."),
                "checks": checks, "searched": searched}

    import xml.etree.ElementTree as ET
    try:
        descriptor_root = ET.parse(str(descriptor)).getroot()
    except (ET.ParseError, OSError) as e:
        add("descriptor_parses", False, f"{descriptor}: {e}")
        return {"status": "error", "message": f"Descriptor is not well-formed XML: {e}",
                "checks": checks}
    add("descriptor_parses", True, str(descriptor))

    commandline = (descriptor_root.get("commandline") or "").strip()
    tokens = commandline.split()
    library = tokens[1] if len(tokens) >= 2 else None
    if not add("descriptor_has_commandline", bool(library),
               f"commandline={commandline!r}"):
        return {"status": "error",
                "message": "descriptor commandline must be 'CATBatch <Library>'",
                "checks": checks}

    # Locate the library on CATDLLPath (Runtime View first, then the install).
    arch = caa_env.get_architecture() or "win_b64"
    dll_dirs = []
    if workspace_path:
        dll_dirs.append(Path(workspace_path) / arch / "code" / "bin")
    catia_path = Path(caa_env.config.get("CATIA_INSTALL", "") or "")
    if str(catia_path) not in ("", "."):
        dll_dirs.append(catia_path / arch / "code" / "bin")
    dll_path = None
    for d in dll_dirs:
        candidate = d / f"{library}.dll"
        if candidate.is_file():
            dll_path = candidate
            break
    if not add("library_found", dll_path is not None,
               f"{library}.dll searched={[str(d) for d in dll_dirs]}"):
        return {"status": "error",
                "message": (f"Descriptor '{batch_name}' points at "
                            f"'{library}.dll', which is not on CATDLLPath. "
                            f"Build the module first."),
                "checks": checks}

    exports = _pe_exports(dll_path)
    if exports is None:
        add("exports_batchmain", None, "could not parse PE export table")
    else:
        if not add("exports_batchmain", "batchmain" in exports,
                   f"{dll_path.name} exports={sorted(exports)}"):
            return {"status": "error",
                    "message": (f"{dll_path.name} does not export 'batchmain'. "
                                f"A CATBatch library is entered through "
                                f"batchmain, not CATMain."),
                    "checks": checks}

    missing_inputs = [p for p in info["inputs"] if not Path(p).exists()]
    add("input_files_exist", not missing_inputs,
        f"missing={missing_inputs}" if missing_inputs else f"{len(info['inputs'])} ok")

    result = {
        "status": "dry_run" if dry_run else "pending",
        "param_file": str(pf),
        "batch_name": batch_name,
        "descriptor": str(descriptor),
        "library": library,
        "dll": str(dll_path) if dll_path else None,
        "checks": checks,
        "preflight_ok": all(c["ok"] is not False for c in checks),
    }

    if missing_inputs or result["preflight_ok"] is False or dry_run:
        if dry_run:
            result["status"] = "dry_run"
            result["message"] = "Preflight completed; CATBatch not started."
        else:
            result["status"] = "error"
            result["message"] = "Preflight failed; CATBatch not started."
        return result

    catbatch = catia_path / arch / "code" / "bin" / "CATBatch.exe"
    if not catbatch.is_file():
        result["status"] = "error"
        result["message"] = f"CATBatch.exe not found: {catbatch}"
        return result

    # CATIA writes its run log to %TEMP%/<32-hex>/. Snapshot the directory set
    # so the log for THIS run can be identified instead of guessing by mtime.
    temp_root = Path(tempfile.gettempdir())
    before = {p.name for p in temp_root.iterdir() if p.is_dir()} if temp_root.is_dir() else set()

    launch_env = caa_env.initialize(workspace_path=workspace_path) or os.environ.copy()
    if workspace_path:
        rv = Path(workspace_path) / arch
        launch_env["BATCH_PATH"] = str(rv)

    try:
        proc = subprocess.run(
            [str(catbatch), str(pf)],
            capture_output=True, timeout=timeout, text=True,
            encoding="utf-8", errors="replace", env=launch_env,
            cwd=str(workspace_path) if workspace_path else None,
        )
    except subprocess.TimeoutExpired:
        result["status"] = "timeout"
        result["message"] = f"CATBatch timed out after {timeout}s"
        return result
    except OSError as e:
        result["status"] = "error"
        result["message"] = f"Failed to launch CATBatch: {e}"
        return result

    after = {p.name for p in temp_root.iterdir() if p.is_dir()} if temp_root.is_dir() else set()
    log_dirs = sorted(after - before)
    result["exit_code"] = proc.returncode
    result["log_dirs"] = [str(temp_root / d) for d in log_dirs]
    result["stdout"] = (proc.stdout or "").strip()[-2000:]
    result["stderr"] = (proc.stderr or "").strip()[-2000:]

    # The new-dir diff above only works when CATBatch writes under %TEMP%. It
    # usually writes to C:\temp instead, which is a DIFFERENT directory than
    # tempfile.gettempdir() on a machine with TMP=/tmp, so the diff comes back
    # empty. CATBatch always names the real location, as "located in <path>" —
    # on stderr when it dies before batchmain, on stdout once a batch runs — so
    # search both and keep the diff as a last resort.
    located = re.search(r"located in <(.+?)>",
                        result["stderr"] + "\n" + result["stdout"])
    if located:
        reported = located.group(1).replace("\\\\", "\\").strip()
        if reported and reported.lower() != "(null)":
            result["log_dirs"] = [reported]

    result["status"] = "success" if proc.returncode == 0 else "failed"
    if proc.returncode != 0 and not result["stdout"] and not result["stderr"]:
        result["message"] = (
            f"CATBatch exited {proc.returncode} with no console output. "
            f"This is the AFWIN signature — read the log under "
            f"{result['log_dirs'] or '%TEMP%/<uuid>/'} for the real cause."
        )
    else:
        result["message"] = f"CATBatch completed (exit {proc.returncode})"

    # 0x80004005 here is a known launcher limitation, not a bug in the batch.
    # B28 testing showed the same Documents.Add/Open calls succeed under
    # `CNEXT -batch -macro` and fail under CATBatch, so the managed session
    # never comes up. Say so, instead of leaving the caller to re-diagnose it.
    if proc.returncode != 0 and "80004005" in (result["stdout"] + result["stderr"]):
        result["known_limitation"] = "catbatch_session"
        result["message"] += (
            " Output contains 0x80004005: CATBatch's managed session did not "
            "come up, so Documents.Add/Open cannot succeed from batchmain. "
            "This is a CATBatch launcher limitation, not a fault in the batch "
            "code or the environment. For document-level work use "
            "run_catia_batch / run_catia_macro instead."
        )
    return result


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description="Start CATIA Runtime View",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=r"""
Examples:
  python run.py D:\workspace                 # Mount Runtime View via mkrun (required)
  python run.py D:\workspace --wait          # Mount, start, and wait for exit
  python run.py --env CATIA.P3.V5-6R2018.B28 D:\workspace
  python run.py --check                      # Check if running (does not start)
  python run.py --stop                       # Stop CATIA (does not start)
  python run.py --dev D:\workspace           # Build + mount Runtime View + start

workspace is a positional argument, not --workspace. Omitting it falls back to
bare CATSTART.exe: CATIA starts, but custom CAA DLLs are not loaded.
Check runtime_view_mounted. status=started does not mean the workspace is mounted.
Do not launch CATSTART.exe or CNEXT.exe from the CATIA install directory.
        """,
    )

    parser.add_argument(
        "workspace",
        nargs="?",
        default=None,
        help="Workspace path. Required to mount Runtime View; omit only for a bare session",
    )

    parser.add_argument(
        "--env",
        type=str,
        default=None,
        help="CATIA environment name (e.g., CATIA.P3.V5-6R2018.B28)",
    )

    parser.add_argument(
        "--wait", action="store_true", help="Wait for CATIA to exit before returning"
    )

    parser.add_argument(
        "--check", action="store_true", help="Check if CATIA is running (do not start)"
    )

    parser.add_argument(
        "--stop", action="store_true", help="Stop all running CATIA processes"
    )

    parser.add_argument(
        "--dev", action="store_true", help="Build then run (shortcut for build+run cycle)"
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Startup timeout in seconds (default: 300)",
    )

    parser.add_argument(
        "--macro",
        type=str,
        default=None,
        help="Run a CATScript macro in CATIA (requires workspace for custom DLLs)",
    )

    args = parser.parse_args()

    # Check mode
    if args.check:
        result = check_catia_running()
        output_json(result, exit_code=0)
        return

    # Stop mode
    if args.stop:
        result = stop_catia(entrypoint="python_cli", orchestrated_by_kernel=False)
        output_json(
            result, exit_code=0 if result["status"] in ["stopped", "not_running"] else 1
        )
        return

    # Macro mode
    if args.macro:
        result = run_catia_macro(
            macro_path=args.macro,
            env_name=args.env,
            timeout=args.timeout,
            workspace_path=args.workspace,
        )
        output_json(result, exit_code=0 if result.get("status") == "success" else 1)
        return

    # Dev mode: build then run
    if args.dev and args.workspace:
        from build import build_workspace
        from pathlib import Path as _Path
        print("Building...", file=sys.stderr)
        build_result = build_workspace(
            _Path(args.workspace),
            entrypoint="python_cli",
            orchestrated_by_kernel=False,
        )
        if build_result.get("status") != "success":
            output_json(build_result, exit_code=1)
            return
        print("Build OK, launching...", file=sys.stderr)

    # Start CATIA
    result = start_catia_runtime(
        workspace_path=args.workspace,
        env_name=args.env,
        wait_for_exit=args.wait,
        timeout=args.timeout,
        entrypoint="python_cli",
        orchestrated_by_kernel=False,
    )

    # Output JSON
    exit_code = 0 if result["status"] in ["started", "exited", "already_running"] else 1
    output_json(result, exit_code=exit_code)


# Alias for backward compatibility
start_catia = start_catia_runtime


if __name__ == "__main__":
    main()
