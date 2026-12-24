"""
CATIA CAA Development Utilities
================================
Purpose: Common utilities for all skills
"""

import hashlib
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

# Workspace-scoped Logger/Cache buckets (logs/<hash>/, cache/<hash>/) are
# append-only: every test run or new workspace creates a bucket that is never
# reclaimed, so they accumulate forever (662 stale buckets were pruned by hand
# on 2026-07-31). Test runs build a temp workspace, bucket it, then delete the
# workspace — those buckets are garbage the moment the run ends, yet a pure
# TTL rule keeps them for _BUCKET_TTL_DAYS, so every mirror shipped the
# residue. Each bucket therefore records the workspace root it belongs to in
# _BUCKET_MARKER, and gc_stale_buckets() deletes a bucket as soon as that root
# is provably gone. Every other bucket keeps the original rule (idle for more
# than _BUCKET_TTL_DAYS), so the marker only ever adds reclamation.
_BUCKET_NAME = re.compile(r"^[0-9a-f]{8}$")
_BUCKET_TTL_DAYS = 30
_GC_INTERVAL_SEC = 86400  # idle scan at most once per day per bucket root
_BUCKET_MARKER = ".workspace_root"  # resolved root a bucket belongs to
_GC_MARKER = ".gc_marker"


def _bucket_hash(workspace_root: Path) -> str:
    """Name of the bucket owning workspace_root (must stay byte-stable)."""
    return hashlib.md5(str(Path(workspace_root).resolve()).encode()).hexdigest()[:8]


def _write_bucket_marker(bucket: Path, workspace_root: Path) -> None:
    """Record the resolved workspace root inside its bucket (best-effort).

    This is what lets gc_stale_buckets() tell a bucket whose workspace was
    deleted from one that is merely idle. Never raises: a missing marker only
    degrades reclamation back to the TTL rule.
    """
    try:
        recorded = str(Path(workspace_root).resolve())
        marker = bucket / _BUCKET_MARKER
        if marker.is_file():
            if marker.read_text(encoding="utf-8", errors="replace").strip() == recorded:
                return
        marker.write_text(recorded, encoding="utf-8")
    except Exception:
        pass


def _bucket_workspace_state(bucket: Path) -> str:
    """Classify a bucket's workspace as "alive", "gone" or "unknown".

    "unknown" covers every case that must not be acted on: no marker (legacy
    bucket), unreadable marker, a marker that does not hash back to this
    bucket's own name, or a recorded path whose volume anchor is missing — an
    unmounted drive is not a deleted workspace.
    """
    try:
        marker = bucket / _BUCKET_MARKER
        if not marker.is_file():
            return "unknown"
        recorded = marker.read_text(encoding="utf-8", errors="replace").strip()
        if not recorded:
            return "unknown"
        # Integrity: the recorded root must be the one this bucket was named
        # for, otherwise the marker cannot be trusted to describe this bucket.
        if hashlib.md5(recorded.encode()).hexdigest()[:8] != bucket.name:
            return "unknown"
        root = Path(recorded)
        if root.exists():
            return "alive"
        anchor = Path(root.anchor)
        if not root.anchor or not anchor.exists():
            return "unknown"
        return "gone"
    except Exception:
        return "unknown"


def gc_stale_buckets(bucket_root: Path) -> int:
    """Delete workspace buckets under bucket_root that are provably garbage.

    A bucket is deleted when its recorded workspace root no longer exists, or
    — for every other bucket, marker or not — when it has been idle for more
    than _BUCKET_TTL_DAYS. The second rule is the pre-existing behaviour and is
    left exactly as it was, so a bucket is never kept longer than before.

    Only 8-hex-char directories are candidates; regular files at the root
    (indexes, telemetry) are never touched. The idle scan is throttled to one
    pass per day via a marker file; the dead-workspace check costs one small
    read per bucket, so it runs on every call — that is what lets a test run's
    buckets disappear before the next mirror. Best-effort: any failure returns
    0 and never raises — GC must not break a build.
    """
    try:
        marker = bucket_root / _GC_MARKER
        now = time.time()
        idle_scan = not (
            marker.exists() and now - marker.stat().st_mtime < _GC_INTERVAL_SEC
        )
        if idle_scan:
            marker.touch()

        cutoff = now - _BUCKET_TTL_DAYS * 86400
        removed = 0
        for bucket in bucket_root.iterdir():
            if not bucket.is_dir() or not _BUCKET_NAME.match(bucket.name):
                continue
            if _bucket_workspace_state(bucket) == "gone":
                shutil.rmtree(bucket, ignore_errors=True)
                removed += 1
                continue
            if not idle_scan:
                continue
            newest = max(
                (f.stat().st_mtime for f in bucket.rglob("*") if f.is_file()),
                default=bucket.stat().st_mtime,
            )
            if newest < cutoff:
                shutil.rmtree(bucket, ignore_errors=True)
                removed += 1
        return removed
    except Exception:
        return 0


_SIMPLIFIED_CHINESE_DIRS = ("simplified_chinese", "chinese")


def is_simplified_chinese_path(path: Path) -> bool:
    """Return True if any path component is 'Simplified_Chinese' or legacy 'Chinese' (case-insensitive)."""
    return any(part.lower() in _SIMPLIFIED_CHINESE_DIRS for part in Path(path).parts)


def text_encoding_for(path: Path) -> str:
    """Text encoding for written CAA files.

    CATIA V5 reads message catalogs in the system locale codepage, not UTF-8:
    official B28 Simplified_Chinese/*.CATNls files are GBK-encoded. Writing
    Chinese catalogs as UTF-8 makes CNEXT display mojibake. Everything under a
    Simplified_Chinese/ directory is therefore written as GBK; all other files
    stay UTF-8.
    """
    if is_simplified_chinese_path(path):
        return "gbk"
    return "utf-8"


def decode_text_strict(raw: bytes, path: Optional[Path] = None) -> Tuple[str, str]:
    """Strictly decode text bytes without lossy replacement.

    Tries UTF-8 then GBK (reversed when ``path`` is under ``Simplified_Chinese/``
    unless a UTF-8 BOM is present). Raises ``UnicodeDecodeError`` if neither
    encoding succeeds.
    """
    has_utf8_bom = raw.startswith(b"\xef\xbb\xbf")
    if path is not None and is_simplified_chinese_path(path) and not has_utf8_bom:
        candidates = ("gbk", "utf-8")
    else:
        candidates = ("utf-8", "gbk")

    last_err: Optional[UnicodeDecodeError] = None
    for enc in candidates:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError as exc:
            last_err = exc

    target = str(path) if path is not None else "<bytes>"
    assert last_err is not None
    raise UnicodeDecodeError(
        last_err.encoding,
        last_err.object,
        last_err.start,
        last_err.end,
        f"cannot decode '{target}' as {' or '.join(candidates)}: {last_err.reason}",
    )


def read_text_with_encoding(path: Path) -> Tuple[str, str]:
    """Read a text file strictly with universal-newline normalization.

    Returns ``(text, detected_encoding)`` where CRLF/CR are normalized to LF,
    matching ``Path.read_text()`` so callers writing via ``newline="\\r\\n"``
    do not produce doubled ``\\r\\r\\n``.
    """
    p = Path(path)
    text, enc = decode_text_strict(p.read_bytes(), p)
    return text.replace("\r\n", "\n").replace("\r", "\n"), enc


def read_text_strict(path: Path) -> str:
    """Read a text file strictly without ``errors='replace'``."""
    text, _ = read_text_with_encoding(path)
    return text


def ensure_utf8_stdio() -> None:
    """Reconfigure stdout/stderr to UTF-8 so printing unicode never crashes.

    On Windows the console default code page is often GBK (cp936). Any
    ``print`` of a character outside that page (em-dash, CJK, the ``\\ufffd``
    replacement char that appears in decoded subprocess output) raises
    ``UnicodeEncodeError`` and kills the caller — e.g. test_master.py crashing
    while trying to print a failing suite's details, masking the real failure.
    Reconfiguring to UTF-8 with ``errors=\"replace\"`` makes output robust on
    any code page. Idempotent and safe to call multiple times; a no-op where
    ``reconfigure`` is unavailable (very old Python / redirected streams).
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


class Logger:
    """Simple logger for skills (P2-007 fix: optional workspace-scoped logging)"""

    def __init__(self, log_file: str, workspace_root: Path = None):
        """
        Initialize logger

        Args:
            log_file: Path to log file (in logs/ directory)
            workspace_root: If provided, isolates logs per workspace
        """
        self.skill_root = Path(__file__).parent.parent
        self._workspace_root = workspace_root
        if workspace_root:
            logs_root = self.skill_root / "logs"
            # Reclaim first, then (re)create and label our own bucket: a bucket
            # holding a stale marker for a now-deleted workspace must be
            # removed before this run takes ownership of the same name.
            gc_stale_buckets(logs_root)
            bucket = logs_root / _bucket_hash(workspace_root)
            self.log_path = bucket / log_file
            bucket.mkdir(parents=True, exist_ok=True)
            _write_bucket_marker(bucket, workspace_root)
        else:
            self.log_path = self.skill_root / "logs" / log_file
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_file = str(self.log_path) + ".lock"

    def _ensure_bucket(self) -> None:
        """Recreate the bucket if GC reclaimed it after this object was built.

        gc_stale_buckets() now deletes a bucket as soon as its workspace is
        gone, so a Logger can outlive its workspace (test runs delete their
        temp workspace while still holding one). Never raises.
        """
        try:
            parent = self.log_path.parent
            if not parent.is_dir():
                parent.mkdir(parents=True, exist_ok=True)
                if self._workspace_root is not None:
                    _write_bucket_marker(parent, self._workspace_root)
        except Exception:
            pass

    def _acquire_lock(self) -> bool:
        """Simple file-based lock to prevent concurrent writes (P2-007 fix)."""
        try:
            # Use O_CREAT | O_EXCL for atomic lock creation
            fd = os.open(self._lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            return True
        except (OSError, FileExistsError):
            return False

    def _release_lock(self):
        try:
            os.unlink(self._lock_file)
        except OSError:
            pass

    def write(self, message: str, level: str = "INFO"):
        """Write log entry with file locking (P2-007 fix)"""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{timestamp}] [{level}] {message}\n"

        self._ensure_bucket()

        # Retry with lock
        waited = 0
        while not self._acquire_lock():
            import time
            time.sleep(0.01)
            waited += 0.01
            if waited > 2.0:  # Timeout after 2s
                break

        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(log_entry)
        finally:
            self._release_lock()

    def clear(self):
        """Clear log file"""
        if self.log_path.exists():
            self.log_path.unlink()


class Cache:
    """Simple cache manager for skills (P2-007 fix: optional workspace isolation)"""

    def __init__(self, cache_file: str, workspace_root: Path = None):
        """
        Initialize cache

        Args:
            cache_file: Cache filename (in cache/ directory)
            workspace_root: If provided, isolates cache per workspace
        """
        self.skill_root = Path(__file__).parent.parent
        self._workspace_root = workspace_root
        if workspace_root:
            cache_root = self.skill_root / "cache"
            # Reclaim first, then (re)create and label our own bucket: a bucket
            # holding a stale marker for a now-deleted workspace must be
            # removed before this run takes ownership of the same name.
            gc_stale_buckets(cache_root)
            bucket = cache_root / _bucket_hash(workspace_root)
            self.cache_path = bucket / cache_file
            bucket.mkdir(parents=True, exist_ok=True)
            _write_bucket_marker(bucket, workspace_root)
        else:
            self.cache_path = self.skill_root / "cache" / cache_file
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_file = str(self.cache_path) + ".lock"

    def _ensure_bucket(self) -> None:
        """Recreate the bucket if GC reclaimed it after this object was built.

        gc_stale_buckets() now deletes a bucket as soon as its workspace is
        gone, so a Cache can outlive its workspace (test runs delete their
        temp workspace while still holding one). Never raises.
        """
        try:
            parent = self.cache_path.parent
            if not parent.is_dir():
                parent.mkdir(parents=True, exist_ok=True)
                if self._workspace_root is not None:
                    _write_bucket_marker(parent, self._workspace_root)
        except Exception:
            pass

    def _acquire_lock(self) -> bool:
        """File lock for cache writes (P2-007 fix)."""
        try:
            fd = os.open(self._lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            return True
        except (OSError, FileExistsError):
            return False

    def _release_lock(self):
        try:
            os.unlink(self._lock_file)
        except OSError:
            pass

    def save(self, data: Dict[str, Any]):
        """Save data to cache with atomic write (P2-007 fix)"""
        self._ensure_bucket()
        # Write to temp file, then rename (atomic on same filesystem)
        tmp = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.cache_path)
        except Exception:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
            raise

    def load(self) -> Dict[str, Any]:
        """
        Load data from cache

        Returns:
            Dictionary or empty dict if not found
        """
        if not self.cache_path.exists():
            return {}

        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def clear(self):
        """Clear cache file"""
        if self.cache_path.exists():
            self.cache_path.unlink()


def output_json(data: Dict[str, Any], exit_code: int = 0):
    """
    Output JSON to stdout and exit

    Args:
        data: Dictionary to output
        exit_code: Exit code (0=success, 1=error)
    """
    ensure_utf8_stdio()
    print(json.dumps(data, indent=2, ensure_ascii=False))
    sys.exit(exit_code)


def output_error(message: str, details: Dict[str, Any] = None):
    """
    Output error in JSON format and exit

    Args:
        message: Error message
        details: Additional error details
    """
    error_data = {"status": "error", "message": message}
    if details:
        error_data.update(details)

    output_json(error_data, exit_code=1)


def output_success(message: str, data: Dict[str, Any] = None):
    """
    Output success in JSON format and exit

    Args:
        message: Success message
        data: Additional data
    """
    success_data = {"status": "success", "message": message}
    if data:
        success_data.update(data)

    output_json(success_data, exit_code=0)


def find_workspace_root(start_path: Path = None) -> Path:
    """
    Find CAA workspace root by looking for typical markers

    Args:
        start_path: Starting directory (defaults to cwd)

    Returns:
        Path to workspace root or current directory
    """
    current = start_path or Path.cwd()

    # Look for workspace markers
    markers = ["CNext", "IdentityCard", ".workspace"]

    # Search up to 5 levels
    for _ in range(5):
        for marker in markers:
            if (current / marker).exists():
                return current

        parent = current.parent
        if parent == current:  # Reached root
            break
        current = parent

    # Return original if not found
    return start_path or Path.cwd()


def validate_framework_structure(framework_path: Path) -> Dict[str, Any]:
    """
    Validate basic framework structure

    Args:
        framework_path: Path to framework directory

    Returns:
        Dictionary with validation results
    """
    required = {
        "IdentityCard": framework_path / "IdentityCard",
        "IdentityCard.xml": framework_path / "IdentityCard" / "IdentityCard.xml",
        "Imakefile.mk": framework_path / "Imakefile.mk",
    }
    # Accept .h as fallback
    if not required["IdentityCard.xml"].exists():
        required["IdentityCard.xml"] = framework_path / "IdentityCard" / "IdentityCard.h"

    optional = {
        "PublicInterfaces": framework_path / "PublicInterfaces",
        "LocalInterfaces": framework_path / "LocalInterfaces",
        "src": framework_path / "src",
        "CNext": framework_path / "CNext",
    }

    missing_required = []
    missing_optional = []

    for name, path in required.items():
        if not path.exists():
            missing_required.append(name)

    for name, path in optional.items():
        if not path.exists():
            missing_optional.append(name)

    return {
        "valid": len(missing_required) == 0,
        "missing_required": missing_required,
        "missing_optional": missing_optional,
        "framework_path": str(framework_path),
    }


def format_duration(seconds: float) -> str:
    """
    Format duration in human-readable format

    Args:
        seconds: Duration in seconds

    Returns:
        Formatted string (e.g., "2m 35s")
    """
    if seconds < 60:
        return f"{seconds:.1f}s"

    minutes = int(seconds // 60)
    secs = int(seconds % 60)

    if minutes < 60:
        return f"{minutes}m {secs}s"

    hours = minutes // 60
    minutes = minutes % 60
    return f"{hours}h {minutes}m {secs}s"


def render_template(content: str, replacements: Optional[Dict[str, str]] = None) -> str:
    """
    Unified template rendering — single source of truth.

    Applies replacements in three passes to support multiple placeholder styles:
      1. {{Key}} — mustache/double-brace (full-line placeholders)
      2. <Key> — angle-bracket (inline placeholders)
      3. Key   — plain text (variable/identifier substitution)

    Keys are sorted by length (longest first) to prevent substring corruption.
    e.g., CommandClassName is replaced before ClassName.

    Used by both changeset.py (add_create_file) and generator.py (_replace/_render).

    Args:
        content: Template content with placeholders
        replacements: Dict mapping placeholder keys to replacement values

    Returns:
        Rendered content with all placeholders resolved
    """
    if not replacements:
        return content

    # Sort by key length descending: longer keys first to avoid substring corruption
    # e.g., CommandClassName must be replaced before ClassName
    sorted_keys = sorted(replacements.keys(), key=len, reverse=True)

    # Pass 1: {{Key}} — mustache/double-brace
    for k in sorted_keys:
        content = content.replace("{{" + k + "}}", replacements[k])

    # Pass 2: <Key> — angle-bracket
    for k in sorted_keys:
        content = content.replace(f"<{k}>", replacements[k])

    # Pass 3: Key — plain text (most aggressive, applied last)
    for k in sorted_keys:
        content = content.replace(k, replacements[k])

    return content


def verify_kernel_orchestration(
    orchestrated_by_kernel: bool,
    entrypoint: str = "python_cli",
) -> tuple:
    """
    Verify invocation claims against the actual Python call stack.

    Ensures that telemetry truthfulness is upheld:
    - If orchestrated_by_kernel is declared True, inspect the current call stack
      to confirm that at least one frame originated from `kernel.py` or an instance
      of the `Kernel` class.
    - If no Kernel frame exists in the stack, downgrade orchestrated_by_kernel
      to False and return an explanatory audit warning so external/standalone
      callers cannot fabricate a Kernel orchestration claim.

    Args:
        orchestrated_by_kernel: Declared orchestration state.
        entrypoint: Declared entrypoint identifier.

    Returns:
        tuple of (verified_orchestrated_by_kernel, effective_entrypoint, audit_warning_or_none)
    """
    import inspect

    if not orchestrated_by_kernel:
        return False, entrypoint, None

    # Inspect call stack for kernel.py or Kernel class
    kernel_found = False
    for frame_info in inspect.stack():
        filename = frame_info.filename.replace("\\", "/").lower()
        if filename.endswith("/kernel.py") or filename == "kernel.py":
            kernel_found = True
            break
        for val in frame_info.frame.f_locals.values():
            if (
                val is not None
                and getattr(val, "__class__", None)
                and getattr(val.__class__, "__name__", "") == "Kernel"
            ):
                kernel_found = True
                break
        if kernel_found:
            break

    if kernel_found:
        return True, entrypoint, None

    warning_msg = (
        f"Telemetry audit warning: orchestrated_by_kernel was declared True with entrypoint '{entrypoint}', "
        "but no Kernel frame was detected in the active Python call stack. Downgraded to False."
    )
    effective_entrypoint = entrypoint if entrypoint != "kernel" else "unverified_kernel"
    return False, effective_entrypoint, warning_msg


if __name__ == "__main__":
    # Test utilities
    print("Testing utilities...")

    # Test logger
    logger = Logger("test.log")
    logger.clear()
    logger.write("Test message")
    print("✓ Logger works")

    # Test cache
    cache = Cache("test.json")
    cache.save({"test": "data"})
    data = cache.load()
    assert data["test"] == "data"
    cache.clear()
    print("✓ Cache works")

    # Test duration formatting
    assert format_duration(45.5) == "45.5s"
    assert format_duration(125) == "2m 5s"
    print("\u2713 Duration formatting works")

    # Test render_template
    tmpl = "class <LongName> : public <Name> { /* {{LongName}} */ };"
    result = render_template(tmpl, {"LongName": "MyCmd", "Name": "Cmd"})
    assert "MyCmd" in result and "Cmd" in result
    assert "class MyCmd" in result
    assert "public Cmd" in result
    print("✓ render_template works")

    print("\n\u2713 All utilities working correctly")
