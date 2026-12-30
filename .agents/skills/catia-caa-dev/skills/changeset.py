"""
CATIA CAA ChangeSet System
==========================
Preview-before-apply pattern for all workspace modifications.

Design principle:
  Every action produces a ChangeSet first.
  AI reviews the ChangeSet before applying.
  All actions are reversible (rollback).

ChangeSet structure:
  {
    "created":  {path: content, ...},   # New files to create
    "modified": {path: new_content, ...}, # Existing files to modify
    "deleted":  [FilePath, ...],   # Files to delete
    "patches":  [Patch, ...],      # Inline edits for modified files
    "warnings": [str, ...],        # Non-blocking warnings
    "metadata": {...},             # Action-specific info
  }

Safety guarantees (v3.2.1+):
  - All paths validated against workspace_root (P0-001)
  - Atomic apply: pre-validate → apply → rollback-partial on failure (P0-003)
  - Deleted files backed up and restorable via rollback (P0-005)
  - Patch operations verify exact match count (P1-007)
  - Full serialization round-trip including patches (P1-002)
  - merge_changesets detects same-path conflicts (P1-008)
"""

from __future__ import annotations

import base64
import difflib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from utils import decode_text_strict, read_text_strict, render_template, text_encoding_for
import snapshot_invalidation


def _text_encoding_for(path: Path) -> str:
    """Text encoding for written files (delegates to ``utils.text_encoding_for``)."""
    return text_encoding_for(path)


def _detect_line_ending(raw: Optional[bytes]) -> bytes:
    """Return LF if an existing file is predominantly LF, else CRLF."""
    if not raw:
        return b"\r\n"
    crlf_count = raw.count(b"\r\n")
    lf_only_count = raw.count(b"\n") - crlf_count
    if lf_only_count > crlf_count:
        return b"\n"
    return b"\r\n"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes atomically via sibling temp file + fsync + os.replace.

    On short-write, disk-full, or encoding/IO errors before replacement, the
    destination file remains completely untouched and the temp file is cleaned up.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            fd = -1  # owned by file object now
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


# ─── Patch ───────────────────────────────────────────────────────


@dataclass
class Patch:
    """A single inline edit to an existing file"""

    file: Path
    operation: str  # "insert_after" | "replace" | "append" | "delete_lines"
    target: str  # line marker or regex
    content: str  # content to insert/replace
    line_start: Optional[int] = None
    line_end: Optional[int] = None

    def to_dict(self) -> Dict:
        d = {
            "file": str(self.file),
            "operation": self.operation,
            "target": self.target,
            "content": self.content,
            "content_preview": self.content[:80] + "..."
            if len(self.content) > 80
            else self.content,
        }
        if self.line_start is not None:
            d["line_start"] = self.line_start
        if self.line_end is not None:
            d["line_end"] = self.line_end
        return d

    @classmethod
    def from_dict(cls, d: Dict) -> "Patch":
        """Reconstruct Patch from dict (full round-trip support)"""
        return cls(
            file=Path(d["file"]),
            operation=d.get("operation", "insert_after"),
            target=d.get("target", ""),
            content=d.get("content", ""),
            line_start=d.get("line_start"),
            line_end=d.get("line_end"),
        )


# ─── ChangeSet ───────────────────────────────────────────────────


@dataclass
class ChangeSet:
    """Preview-before-apply change log for a development action"""

    action: str  # "create_command", "delete_module", etc.
    description: str

    created: Dict[str, str] = field(default_factory=dict)  # path → content
    modified: Dict[str, str] = field(default_factory=dict)  # path → new_content
    deleted: List[Path] = field(default_factory=list)
    patches: List[Patch] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    _backups: Dict[str, Tuple[Optional[str], Optional[bytes]]] = field(
        default_factory=dict, repr=False
    )
    _deleted_backups: Dict[str, Tuple[Optional[str], Optional[bytes]]] = field(
        default_factory=dict, repr=False
    )  # path → (original_text, raw_bytes) for deleted files
    _binary: Dict[str, bytes] = field(default_factory=dict, repr=False)
    _applied_created: List[str] = field(default_factory=list, repr=False)
    _applied_modified: List[str] = field(default_factory=list, repr=False)
    _applied_deleted: List[str] = field(default_factory=list, repr=False)
    _applied_patched: List[str] = field(default_factory=list, repr=False)
    # Apply preconditions captured when this object became an authorization
    # ChangeSet. Absent means "not an authorized object" — apply() does not
    # invent a baseline. Present means every touched path must still match.
    preconditions: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    # ── Add helpers ────────────────────────────────────────────────

    def add_create(self, path: Path, content: str):
        self.created[str(path)] = content
        # Invariant: _binary[p] is meaningful only while created[p] is the
        # "[BINARY]" placeholder, because apply() prefers _binary over content.
        # Queuing text for a path that still holds a payload would leave the
        # bytes to silently win and overwrite the text.
        self._discard_stale_binary_payloads()

    def add_create_binary(self, path: Path, data: bytes):
        """Add a binary file (icon, etc.) — written during apply"""
        self._binary[str(path)] = data
        self.add_create(path, "[BINARY]")  # placeholder marker

    def add_create_file(
        self, path: Path, template_path: Path, replacements: Dict[str, str] = None
    ):
        """Add a file to create by reading a template and applying replacements"""
        tpl = Path(template_path)
        if not tpl.is_file():
            hint = ""
            parent = tpl.parent
            if parent.name[:1].isupper() and parent.parent.is_dir():
                lower = parent.parent / parent.name.lower() / tpl.name
                if lower.is_file():
                    hint = f" Did you mean '{lower.as_posix()}'? Template dirs are lowercase."
            raise FileNotFoundError(
                f"Template not found: {tpl.as_posix()}.{hint}"
            )
        content = tpl.read_text(encoding="utf-8")
        if replacements:
            content = render_template(content, replacements)
        self.add_create(path, content)

    def add_modify(self, path: Path, new_content: str):
        self.modified[str(path)] = new_content

    def add_delete(self, path: Path):
        self.deleted.append(path)

    def add_patch(self, patch: Patch):
        self.patches.append(patch)

    def add_warning(self, msg: str):
        self.warnings.append(msg)

    def merge_metadata(self, **kv: Any) -> None:
        """Merge contributor metadata into this ChangeSet.

        Several actions can write into one ChangeSet (create_command +
        create_dialog + add_command_to_workbench). A plain
        `cs.metadata = {...}` assignment would silently drop whatever an
        earlier contributor wrote, so each contributor merges only its own
        keys. Re-writing the same key with the same value stays idempotent; a
        differing value is kept as-is and surfaced as a warning rather than
        resolved silently by call order.
        """
        for key, value in kv.items():
            if key in self.metadata and self.metadata[key] != value:
                self.add_warning(
                    f"metadata conflict on '{key}': kept {self.metadata[key]!r}, "
                    f"ignored {value!r}"
                )
                continue
            self.metadata[key] = value

    def _discard_stale_binary_payloads(self) -> None:
        """Drop payloads whose `created` entry is no longer the placeholder.

        Keeps the invariant that ``_binary[p]`` exists only while
        ``created[p] == "[BINARY]"``. Paths absent from `created` are left
        alone: they never participate in a write, so they are residual data
        rather than a conflicting write semantics.
        """
        for path_str in [
            p for p, content in self.created.items()
            if content != "[BINARY]" and p in self._binary
        ]:
            del self._binary[path_str]

    def merge_binary_from(self, other: "ChangeSet") -> None:
        """Merge `other`'s queued binary payloads into this ChangeSet.

        `_binary` is the byte payload behind a `created` entry whose value is
        the "[BINARY]" placeholder. A merge that copied `created` but dropped
        `_binary` produced a ChangeSet that advertised a file it could never
        write, so the two must travel together.

        The merged `created` value decides, not `other` alone: a payload is
        carried over only for paths that are still binary after the merge. The
        invariant is then re-established against the merged `created`, so a
        payload queued earlier on a path that `other` turned into text does not
        survive to overwrite that text.

        Same bytes is an idempotent no-op; different bytes keep the payload
        already queued and report a warning, rather than letting merge order
        decide.
        """
        for path_str, data in other._binary.items():
            if self.created.get(path_str) != "[BINARY]":
                continue
            existing = self._binary.get(path_str)
            if existing is None:
                self._binary[path_str] = data
            elif existing != data:
                self.add_warning(
                    f"binary conflict on '{path_str}': kept the queued "
                    f"payload ({len(existing)} bytes), ignored "
                    f"{len(data)} bytes from the merged ChangeSet"
                )
        self._discard_stale_binary_payloads()

    @property
    def is_empty(self) -> bool:
        return not (self.created or self.modified or self.deleted or self.patches)

    @property
    def total_changes(self) -> int:
        return (
            len(self.created)
            + len(self.modified)
            + len(self.deleted)
            + len(self.patches)
        )

    # ── Preview ────────────────────────────────────────────────────

    def preview(self) -> str:
        """Human-readable preview of the ChangeSet"""
        lines = [f"ChangeSet: {self.action}", f"  {self.description}", ""]

        if self.created:
            lines.append(f"  ══ Created ({len(self.created)} files) ══")
            for p in self.created:
                lines.append(f"    + {p}")

        if self.modified:
            lines.append(f"  ══ Modified ({len(self.modified)} files) ══")
            for p in self.modified:
                lines.append(f"    ~ {p}")

        if self.patches:
            lines.append(f"  ══ Patches ({len(self.patches)}) ══")
            for p in self.patches:
                lines.append(f"    ⟳ {p.to_dict()['file']}: {p.operation}")

        if self.deleted:
            lines.append(f"  ══ Deleted ({len(self.deleted)} files) ══")
            for p in self.deleted:
                lines.append(f"    - {p}")

        if self.warnings:
            lines.append(f"  ══ Warnings ({len(self.warnings)}) ══")
            for w in self.warnings:
                lines.append(f"    ⚠ {w}")

        return "\n".join(lines)

    # ── Validation ─────────────────────────────────────────────────

    def _validate_paths(self, workspace_root: Path) -> List[str]:
        """Validate all paths are within workspace_root (P0-001 fix).

        Returns:
            List of violation messages (empty = all valid).
        """
        violations = []
        ws = workspace_root.resolve()

        def _check(p: Path, label: str):
            try:
                resolved = p.resolve()
                # Handle paths on different drives — is_relative_to raises ValueError
                is_inside = False
                try:
                    is_inside = resolved.is_relative_to(ws)
                except ValueError:
                    is_inside = False
                if not is_inside:
                    violations.append(
                        f"[{label}] Path '{p}' resolves to '{resolved}' "
                        f"which is outside workspace_root '{ws}'"
                    )
            except (ValueError, OSError) as e:
                violations.append(f"[{label}] Path '{p}' is invalid: {e}")

        for path_str in self.created:
            _check(Path(path_str), "created")
        for path_str in self.modified:
            _check(Path(path_str), "modified")
        for p in self.deleted:
            _check(p, "deleted")
        for patch in self.patches:
            _check(patch.file, "patch")

        return violations

    def _pre_validate_files(self) -> List[str]:
        """Catch file-level issues before any writes (P0-003 fix).

        Returns list of error strings.
        """
        errors = []

        # Check that created files don't already exist and parent would be creatable
        for path_str, content in self.created.items():
            p = Path(path_str)
            # A "[BINARY]" placeholder is only an index into _binary — apply()
            # writes those bytes in place of `content`. When the matching entry
            # is missing (a ChangeSet rebuilt from a dict that lost _binary),
            # apply() used to skip the write and still list the path under
            # "created". Only explicitly queued placeholders are checked here;
            # an icon that never produced bytes is create_command()'s concern,
            # not a malformed ChangeSet.
            if content == "[BINARY]" and path_str not in self._binary:
                errors.append(
                    f"Binary payload missing for created file: {path_str}"
                )
                # The missing bytes are the root cause; also reporting "already
                # exists" would suggest deleting the file, which cannot fix it.
                continue
            # Inverse of the check above, and the last line of defence for the
            # "_binary[p] only counts while created[p] is the placeholder"
            # invariant: add_create()/merge_binary_from() maintain it, so
            # reaching this means an unhandled construction path (or a dict
            # rebuilt by hand). apply() writes _binary in preference to
            # `content`, so this state would silently replace text with bytes.
            if content != "[BINARY]" and path_str in self._binary:
                errors.append(
                    f"Stale binary payload for text created file: {path_str}"
                )
                continue
            if p.exists() and path_str not in self._binary:
                # Binary payloads (icons, etc.) are explicitly queued bytes —
                # overwriting stale renders is their intended semantics.
                errors.append(f"Created file already exists: {path_str}")
            # Only check if parent exists or would be inside workspace_root (no mkdir here)
            parent = p.parent
            if not parent.exists():
                # Only flag if root itself is invalid (e.g. null byte path)
                if parent.parent and not parent.parent.exists():
                    # Grandparent missing → detect but don't mkdir (side-effect-free)
                    pass  # apply() will create full chain as needed

        # Check that modified/deleted/patch files exist
        for path_str in self.modified:
            if not Path(path_str).exists():
                errors.append(f"Modified file not found: {path_str}")

        for p in self.deleted:
            if not p.exists():
                errors.append(f"Deleted file not found: {p}")

        # Patch targets: skip if they're in the created list (will be created first)
        created_paths = set(self.created.keys())
        for patch in self.patches:
            if str(patch.file) not in created_paths and not patch.file.exists():
                errors.append(f"Patch target file not found: {patch.file}")

        return errors

    # ── Apply ──────────────────────────────────────────────────────

    def apply(
        self, dry_run: bool = False, workspace_root: Path = None
    ) -> Dict[str, Any]:
        """Apply all changes atomically.

        If dry_run=True, only validate.
        If workspace_root is provided:
          - All paths are validated against it (P0-001)
          - A backup is created before changes (P0-003)
        If any operation fails, previously-applied operations are rolled back.

        Returns:
            {"status": "applied"|"dry_run"|"partial"|"rejected",
             ...}
        """
        result = {
            "action": self.action,
            "status": "applied",
            "created": [],
            "modified": [],
            "deleted": [],
            "patched": [],
            "warnings": self.warnings.copy(),
            "errors": [],
            "rollback_id": None,
        }

        if dry_run:
            result["status"] = "dry_run"
            result["preview"] = {
                "created": list(self.created.keys()),
                "modified": list(self.modified.keys()),
                "deleted": [str(d) for d in self.deleted],
                "patches": [p.to_dict() for p in self.patches],
            }
            result["execution"] = {"status": "not_run"}
            result["verification"] = {"status": "not_run", "checks": []}
            return result

        # 0a. A merged ChangeSet with unresolved conflicts is never applicable.
        merge_conflicts = self.metadata.get("merge_conflicts", [])
        if merge_conflicts:
            result["status"] = "rejected"
            result["errors"] = [
                "Unresolved ChangeSet merge conflicts: " + "; ".join(merge_conflicts)
            ]
            result["execution"] = {"status": "failed"}
            result["verification"] = {"status": "not_run", "checks": []}
            return result

        # 0a2. Authorization baseline. Only when this ChangeSet was captured
        # as an authorization object. A mismatch rejects before any write,
        # including the backup. Absent preconditions keep the old apply path.
        if self.preconditions:
            if workspace_root is None:
                result["status"] = "rejected"
                result["errors"] = [
                    "Authorized ChangeSet requires workspace_root to check preconditions"
                ]
                result["execution"] = {"status": "failed"}
                result["verification"] = {"status": "not_run", "checks": []}
                return result
            mismatches = self.check_preconditions(workspace_root)
            if mismatches:
                result["status"] = "rejected"
                result["errors"] = [
                    "Workspace no longer matches ChangeSet preconditions: "
                    + "; ".join(mismatches)
                ]
                result["precondition_mismatches"] = mismatches
                result["execution"] = {"status": "failed"}
                result["verification"] = {"status": "not_run", "checks": []}
                return result

        # 0b. Path validation against workspace_root (P0-001)
        if workspace_root:
            violations = self._validate_paths(workspace_root)
            if violations:
                result["status"] = "rejected"
                result["errors"] = violations
                result["execution"] = {"status": "failed"}
                result["verification"] = {"status": "not_run", "checks": []}
                return result

        # 0c. Pre-validate file states (P0-003)
        file_errors = self._pre_validate_files()
        if file_errors:
            result["status"] = "rejected"
            result["errors"] = file_errors
            result["execution"] = {"status": "failed"}
            result["verification"] = {"status": "not_run", "checks": []}
            return result

        # 0d. Create backup if workspace_root provided
        if workspace_root:
            try:
                from backup import BackupManager

                bm = BackupManager(workspace_root)
                result["rollback_id"] = bm.create_backup(self)
            except ImportError:
                pass  # backup module not available, skip

        # 1. Backup modified files (record raw bytes for faithful physical restoration)
        for path_str in self.modified:
            p = Path(path_str)
            if p.exists():
                try:
                    raw = p.read_bytes()
                except Exception:
                    raw = None
                text: Optional[str] = None
                if raw is not None:
                    try:
                        text, _ = decode_text_strict(raw, p)
                    except UnicodeDecodeError:
                        text = None
                self._backups[path_str] = (text, raw)

        # 2. Backup deleted files (P0-005 fix)
        for p in self.deleted:
            if p.exists():
                try:
                    raw = p.read_bytes()
                except Exception:
                    raw = None
                text = None
                if raw is not None:
                    try:
                        text, _ = decode_text_strict(raw, p)
                    except UnicodeDecodeError:
                        text = None
                self._deleted_backups[str(p)] = (text, raw)

        # ── Apply operations (with rollback on failure) ──
        applied_created = []
        applied_modified = []
        applied_deleted = []
        applied_patched = []

        last_error: Optional[str] = None

        try:
            # 3. Create new files
            for path_str, content in self.created.items():
                p = Path(path_str)
                if path_str in self._binary:
                    _atomic_write_bytes(p, self._binary[path_str])
                elif content == "[BINARY]":
                    # Unreachable via apply(): _pre_validate_files() rejects a
                    # placeholder without bytes before any write. Kept as a
                    # guard so a future caller that writes without validating
                    # cannot create an empty file here.
                    pass
                else:
                    # Pre-encode strictly before touching disk so an unencodable
                    # character (e.g. emoji in Simplified_Chinese/*.CATNls) fails
                    # without truncating or writing partial bytes.
                    _atomic_write_bytes(p, self._expected_text_bytes(p, content))
                applied_created.append(path_str)
                result["created"].append(path_str)

            # 4. Apply patches
            for patch in self.patches:
                self._apply_patch(patch)
                applied_patched.append(str(patch.file))
                result["patched"].append(str(patch.file))

            # 5. Modify files
            for path_str, content in self.modified.items():
                mp = Path(path_str)
                orig_raw = self._backups.get(path_str, (None, None))[1]
                payload = self._expected_text_bytes(mp, content, raw_orig=orig_raw)
                if orig_raw is None or payload != orig_raw:
                    _atomic_write_bytes(mp, payload)
                applied_modified.append(path_str)
                result["modified"].append(path_str)

            # 6. Delete files
            for p in self.deleted:
                if p.exists():
                    p.unlink()
                applied_deleted.append(str(p))
                result["deleted"].append(str(p))

        except Exception as e:
            # Rollback all applied operations (P0-003 / R02)
            last_error = str(e)
            rollback_errors = self._rollback_operations(
                applied_created, applied_modified, applied_deleted, applied_patched
            )
            # Disk changed even though the ChangeSet failed — invalidate cached
            # snapshots so the next action sees the rolled-back state, not a
            # throttled pre-apply one.
            snapshot_invalidation.bump()
            result["status"] = "failed"
            result["errors"].append(last_error)
            result["rollback_status"] = "rollback_partial" if rollback_errors else "rolled_back"
            result["rollback_errors"] = rollback_errors
            if rollback_errors:
                failed_paths = ", ".join(err["path"] for err in rollback_errors)
                backup_hint = (
                    f" (backup rollback_id={result['rollback_id']})"
                    if result.get("rollback_id")
                    else ""
                )
                result["errors"].append(
                    f"Rollback incomplete for {len(rollback_errors)} path(s): "
                    f"{failed_paths}{backup_hint}"
                )
            result["execution"] = {"status": "failed"}
            result["verification"] = {
                "status": "not_run",
                "checks": [],
            }
            return result

        # Disk changed: invalidate cached snapshots in this process. Without this
        # a following action on the same ActionContext can be served the
        # pre-apply snapshot by the TTL throttle and report freshly created
        # entities as missing.
        snapshot_invalidation.bump()

        result["execution"] = {"status": "success"}
        result["verification"] = self._verify_postconditions(
            applied_created, applied_modified, applied_deleted, applied_patched
        )
        return result

    def _expected_text_bytes(
        self, path: Path, content: str, raw_orig: Optional[bytes] = None
    ) -> bytes:
        """Bytes apply() emits for text. Must match the writer exactly.

        Preserves raw_orig byte-for-byte (including mixed EOL, BOM, and missing
        trailing newline) when normalized text content is unchanged and encoding
        matches. Otherwise preserves dominant LF vs CRLF for existing files and
        defaults to CRLF for new files or files without newlines.
        """
        enc = _text_encoding_for(path)
        encoded = content.encode(enc, errors="strict")
        if raw_orig is not None:
            try:
                orig_text, orig_enc = decode_text_strict(raw_orig, path)
                norm_orig = orig_text.replace("\r\n", "\n").replace("\r", "\n")
                norm_new = content.replace("\r\n", "\n").replace("\r", "\n")
                enc_match = (orig_enc == enc) or (orig_enc == "utf-8" and enc == "utf-8")
                if enc_match and norm_orig == norm_new:
                    return raw_orig
            except UnicodeDecodeError:
                pass
        # GBK double-byte trailing bytes (0x40..0xFE) never collide with 0x0A/0x0D.
        normalized = encoded.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        if _detect_line_ending(raw_orig) == b"\r\n":
            return normalized.replace(b"\n", b"\r\n")
        return normalized

    def _verify_postconditions(
        self,
        created_paths: List[str],
        modified_paths: List[str],
        deleted_paths: List[str],
        patched_paths: List[str],
    ) -> Dict[str, Any]:
        """Prove the applied ChangeSet landed. Does not infer a new expected state.

        Text and binary creates/modifies are compared to the exact bytes the
        writer emitted. Patched files are existence-only: patch.content is not
        a file image, and v1 does not invent one.
        """
        from provenance_guard import compute_file_sha256

        checks: List[Dict[str, Any]] = []

        def add(name: str, path: str, status: str, detail: str = "") -> None:
            item = {"name": name, "path": path, "status": status}
            if detail:
                item["detail"] = detail
            checks.append(item)

        for path_str in created_paths:
            path = Path(path_str)
            if not path.is_file():
                add("created_exists", path_str, "failed", "file missing after apply")
                continue
            if path_str in self._binary:
                expected = self._binary[path_str]
            elif self.created.get(path_str) == "[BINARY]":
                add("created_bytes", path_str, "failed", "binary payload missing")
                continue
            else:
                expected = self._expected_text_bytes(path, self.created.get(path_str, ""))
            actual = path.read_bytes()
            if actual != expected:
                add(
                    "created_bytes",
                    path_str,
                    "failed",
                    "disk bytes differ from bytes emitted by apply",
                )
                continue
            disk_sha = compute_file_sha256(path)
            add("created_sha256", path_str, "passed", disk_sha)

        for path_str in modified_paths:
            path = Path(path_str)
            if not path.is_file():
                add("modified_exists", path_str, "failed", "file missing after apply")
                continue
            orig_raw = self._backups.get(path_str, (None, None))[1]
            expected = self._expected_text_bytes(
                path, self.modified.get(path_str, ""), raw_orig=orig_raw
            )
            actual = path.read_bytes()
            if actual != expected:
                add(
                    "modified_bytes",
                    path_str,
                    "failed",
                    "disk bytes differ from bytes emitted by apply",
                )
                continue
            disk_sha = compute_file_sha256(path)
            add("modified_sha256", path_str, "passed", disk_sha)

        for path_str in deleted_paths:
            path = Path(path_str)
            if path.exists():
                add("deleted_absent", path_str, "failed", "file still exists after delete")
            else:
                add("deleted_absent", path_str, "passed")

        for path_str in patched_paths:
            path = Path(path_str)
            if path.is_file():
                add(
                    "patched_exists",
                    path_str,
                    "passed",
                    "content hash not_run: patch image is not an authorization input",
                )
            else:
                add("patched_exists", path_str, "failed", "patch target missing after apply")

        failed = [c for c in checks if c["status"] == "failed"]
        return {
            "status": "failed" if failed else "passed",
            "checks": checks,
        }

    def _rollback_operations(
        self,
        created_paths: List[str],
        modified_paths: List[str],
        deleted_paths: List[str],
        patched_paths: List[str],
    ) -> List[Dict[str, str]]:
        """Rollback applied operations in reverse order and report any failures."""
        rollback_errors: List[Dict[str, str]] = []

        # Restore patched files
        for path_str in reversed(patched_paths):
            if path_str in self._backups:
                try:
                    val = self._backups[path_str]
                    text, raw = val if isinstance(val, tuple) else (val, None)
                    p = Path(path_str)
                    if raw is not None:
                        _atomic_write_bytes(p, raw)
                    elif text is not None:
                        _atomic_write_bytes(p, self._expected_text_bytes(p, text))
                except Exception as exc:
                    rollback_errors.append({"path": path_str, "operation": "restore_patched", "error": str(exc)})

        # Restore modified files (prefer raw bytes to preserve encoding, CRLF, and BOM)
        for path_str in reversed(modified_paths):
            if path_str in self._backups:
                try:
                    val = self._backups[path_str]
                    text, raw = val if isinstance(val, tuple) else (val, None)
                    p = Path(path_str)
                    if raw is not None:
                        _atomic_write_bytes(p, raw)
                    elif text is not None:
                        _atomic_write_bytes(p, self._expected_text_bytes(p, text))
                except Exception as exc:
                    rollback_errors.append({"path": path_str, "operation": "restore_modified", "error": str(exc)})

        # Restore deleted files (P0-005)
        for path_str in reversed(deleted_paths):
            if path_str in self._deleted_backups:
                try:
                    (text, raw) = self._deleted_backups[path_str]
                    p = Path(path_str)
                    if raw is not None:
                        _atomic_write_bytes(p, raw)
                    elif text is not None:
                        _atomic_write_bytes(p, self._expected_text_bytes(p, text))
                except Exception as exc:
                    rollback_errors.append({"path": path_str, "operation": "restore_deleted", "error": str(exc)})

        # Remove created files
        for path_str in reversed(created_paths):
            try:
                p = Path(path_str)
                if p.exists():
                    p.unlink()
            except Exception as exc:
                rollback_errors.append({"path": path_str, "operation": "remove_created", "error": str(exc)})

        # Disk changed (restored/removed files): cached snapshots are stale.
        snapshot_invalidation.bump()
        return rollback_errors

    # ── Rollback ───────────────────────────────────────────────────

    def rollback(self) -> Dict[str, Any]:
        """Undo all changes (reverse of apply).

        Handles: created removal, modified restoration, deleted restoration (P0-005).
        """
        result = {
            "action": f"rollback:{self.action}",
            "status": "rolled_back",
            "errors": [],
        }

        # Restore modified files from backups (prefer raw bytes)
        for path_str, backup_val in self._backups.items():
            try:
                text, raw = backup_val if isinstance(backup_val, tuple) else (backup_val, None)
                p = Path(path_str)
                if raw is not None:
                    _atomic_write_bytes(p, raw)
                elif text is not None:
                    _atomic_write_bytes(p, self._expected_text_bytes(p, text))
            except Exception as e:
                result["errors"].append(f"Failed to restore {path_str}: {e}")

        # Remove created files
        for path_str in self.created:
            try:
                p = Path(path_str)
                if p.exists():
                    p.unlink()
            except Exception as e:
                result["errors"].append(f"Failed to remove {path_str}: {e}")

        # Restore deleted files (P0-005 fix)
        for path_str, (text, raw) in self._deleted_backups.items():
            try:
                p = Path(path_str)
                if raw is not None:
                    _atomic_write_bytes(p, raw)
                elif text is not None:
                    _atomic_write_bytes(p, self._expected_text_bytes(p, text))
            except Exception as e:
                result["errors"].append(f"Failed to restore deleted {path_str}: {e}")

        if result["errors"]:
            result["status"] = "rollback_partial"

        # Disk changed: invalidate cached snapshots in this process.
        snapshot_invalidation.bump()

        return result

    # ── Patch execution ────────────────────────────────────────────

    def _apply_patch(self, patch: Patch):
        """Apply a single inline patch to a file.

        Raises ValueError if target not found (P1-007 fix).
        """
        if not patch.file.exists():
            raise FileNotFoundError(f"Patch target not found: {patch.file}")

        try:
            raw = patch.file.read_bytes()
        except Exception:
            raw = None
        if raw is not None:
            content, _ = decode_text_strict(raw, patch.file)
        else:
            content = read_text_strict(patch.file)
        content = content.replace("\r\n", "\n").replace("\r", "\n")
        self._backups[str(patch.file)] = (content, raw)
        lines = content.split("\n")

        if patch.operation == "insert_after":
            matches = 0
            new_lines = []
            for line in lines:
                new_lines.append(line)
                if patch.target in line:
                    new_lines.append(patch.content)
                    matches += 1
            lines = new_lines
            if matches == 0:
                raise ValueError(
                    f"Patch insert_after: target '{patch.target[:60]}' "
                    f"not found in {patch.file}"
                )

        elif patch.operation == "insert_after_brace":
            # Like insert_after, but the insertion point is the first '{'
            # found on or after the target line — not necessarily the same
            # line as target. Needed for C++ function signatures where the
            # opening brace is conventionally placed on its own line (e.g.
            # "void Foo::Bar()\n{\n"). Using plain insert_after in that case
            # would insert content BETWEEN the signature and '{', producing
            # invalid C++ (C2447/C3646/C2761 compiler errors).
            matches = 0
            new_lines = []
            i = 0
            n = len(lines)
            while i < n:
                line = lines[i]
                new_lines.append(line)
                if patch.target in line:
                    # Search forward (including this line) for the brace.
                    j = i
                    found_brace_at = None
                    while j < n and j <= i + 5:  # small lookahead window
                        if "{" in lines[j]:
                            found_brace_at = j
                            break
                        j += 1
                    if found_brace_at is not None and found_brace_at > i:
                        # Emit the lines between target and the brace line,
                        # then the brace line itself, then the content.
                        for k in range(i + 1, found_brace_at + 1):
                            new_lines.append(lines[k])
                        new_lines.append(patch.content)
                        i = found_brace_at + 1
                        matches += 1
                        continue
                    elif found_brace_at == i:
                        new_lines.append(patch.content)
                        matches += 1
                i += 1
            lines = new_lines
            if matches == 0:
                raise ValueError(
                    f"Patch insert_after_brace: target '{patch.target[:60]}' "
                    f"(or its opening brace) not found in {patch.file}"
                )

        elif patch.operation == "append":
            lines.append(patch.content)

        elif patch.operation == "replace":
            matches = 0
            new_lines = []
            for line in lines:
                if patch.target in line:
                    new_lines.append(patch.content)
                    matches += 1
                else:
                    new_lines.append(line)
            if matches == 0:
                raise ValueError(
                    f"Patch replace: target '{patch.target[:60]}' "
                    f"not found in {patch.file}"
                )
            lines = new_lines

        elif patch.operation == "delete_lines":
            if patch.line_start is not None and patch.line_end is not None:
                del lines[patch.line_start - 1 : patch.line_end]

        _atomic_write_bytes(
            patch.file,
            self._expected_text_bytes(patch.file, "\n".join(lines), raw_orig=raw),
        )

    # ── Serialization ──────────────────────────────────────────────

    def touched_paths(self) -> List[str]:
        """Paths this ChangeSet will read or write. Includes binary creates."""
        paths = list(self.created.keys())
        paths.extend(self.modified.keys())
        paths.extend(str(p) for p in self.deleted)
        paths.extend(str(p.file) for p in self.patches)
        paths.extend(self._binary.keys())
        seen = set()
        ordered = []
        for path in paths:
            if path not in seen:
                seen.add(path)
                ordered.append(path)
        return ordered

    def capture_preconditions(self, workspace_root: Path) -> Dict[str, Dict[str, Any]]:
        """Record exists+sha256 for touched paths. Does not serialize.

        Text create paths are expected to be absent: authorizing a create over
        an existing file is refused, because apply() would overwrite something
        this ChangeSet never claimed to own. Binary create paths (_binary) are
        the deliberate exception — overwriting a stale/foreign render is their
        intended semantics (see _pre_validate_files), so an existing target is
        baselined by hash instead of refused. The payload is still written, but
        a later change to that file is caught by check_preconditions().

        modified, deleted, and patch targets are expected to exist, with the
        bytes observed now. A created path that also appears as a patch target
        is still absent: the patch runs against the file this ChangeSet will
        create.
        """
        from provenance_guard import compute_file_sha256, normalize_rel_posix_path

        ws = Path(workspace_root).resolve()
        binary_rels = {
            normalize_rel_posix_path(raw, ws, strict=True)
            for raw in self._binary.keys()
        }
        created_rels = {
            normalize_rel_posix_path(raw, ws, strict=True)
            for raw in list(self.created.keys()) + list(self._binary.keys())
        }
        observed: Dict[str, Dict[str, Any]] = {}
        for raw in self.touched_paths():
            rel = normalize_rel_posix_path(raw, ws, strict=True)
            path = Path(raw)
            if not path.is_absolute():
                path = ws / path
            # Create/binary paths record absence, even if a patch also names them.
            # Do not compare by the raw string: callers mix absolute and relative.
            if rel in created_rels:
                if rel in binary_rels and path.is_file():
                    # Overwriting an existing binary is the intended semantics;
                    # baseline its current bytes so drift is still detected.
                    observed[rel] = {"exists": True, "sha256": compute_file_sha256(path)}
                elif path.exists():
                    raise ValueError(
                        f"Created target already exists at authorization capture: {rel}"
                    )
                else:
                    observed[rel] = {"exists": False, "sha256": None}
            elif path.is_file():
                observed[rel] = {"exists": True, "sha256": compute_file_sha256(path)}
            else:
                observed[rel] = {"exists": False, "sha256": None}
        self.preconditions = observed
        return observed

    def check_preconditions(self, workspace_root: Path) -> List[str]:
        """Return mismatch messages. Empty means the baseline still holds."""
        from provenance_guard import compute_file_sha256, normalize_rel_posix_path

        ws = Path(workspace_root).resolve()
        mismatches = []
        for rel, expected in self.preconditions.items():
            try:
                norm_rel = normalize_rel_posix_path(rel, ws, strict=True)
            except Exception as e:
                mismatches.append(f"Invalid precondition path '{rel}': {e}")
                continue
            path = ws / norm_rel
            exists = path.is_file()
            if bool(expected.get("exists")) != exists:
                mismatches.append(
                    f"{norm_rel}: expected exists={bool(expected.get('exists'))}, now {exists}"
                )
                continue
            expected_sha = expected.get("sha256")
            if exists and expected_sha:
                actual = compute_file_sha256(path)
                if actual != expected_sha:
                    mismatches.append(f"{norm_rel}: content changed since authorization")
        return mismatches

    def to_dict(self) -> Dict:
        payload = {
            "action": self.action,
            "description": self.description,
            "created": dict(self.created),
            "modified": dict(self.modified),
            "deleted": [str(d) for d in self.deleted],
            "patches": [p.to_dict() for p in self.patches],
            "warnings": list(self.warnings),
            "metadata": dict(self.metadata),
            "total_changes": self.total_changes,
            # Binary payloads (icons, etc.) must round-trip through
            # to_dict()/from_dict() — otherwise a create_command() result
            # that's serialized (e.g. returned as a "pending" preview,
            # then reconstructed via from_dict() before apply()) silently
            # loses the icon bytes. apply() would then see the "[BINARY]"
            # placeholder with no matching _binary entry and skip writing
            # the file while still reporting it under "created".
            "_binary": {
                path: base64.b64encode(data).decode("ascii")
                for path, data in self._binary.items()
            },
        }
        if self.preconditions:
            payload["preconditions"] = {
                path: dict(state) for path, state in self.preconditions.items()
            }
        return payload

    @classmethod
    def from_dict(cls, d: Dict) -> "ChangeSet":
        """Reconstruct ChangeSet from dict (full round-trip with patches — P1-002 fix)"""
        cs = cls(
            action=d.get("action", "unknown"), description=d.get("description", "")
        )
        cs.created = dict(d.get("created", {}))
        cs.modified = dict(d.get("modified", {}))
        cs.deleted = [Path(p) for p in d.get("deleted", [])]
        cs.patches = [Patch.from_dict(p) for p in d.get("patches", [])]
        cs.warnings = list(d.get("warnings", []))
        cs.metadata = dict(d.get("metadata", {}))
        cs._binary = {
            path: base64.b64decode(b64)
            for path, b64 in d.get("_binary", {}).items()
        }
        raw_pre = d.get("preconditions") or {}
        cs.preconditions = {
            path: dict(state) for path, state in raw_pre.items() if isinstance(state, dict)
        }
        return cs

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, default=str)


# ─── Helpers ─────────────────────────────────────────────────────


def diff_content(old: str, new: str, context: int = 3) -> str:
    """Generate a unified diff between old and new content"""
    old_lines = old.splitlines(keepends=True)
    new_lines = new.splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines, new_lines, fromfile="before", tofile="after", n=context
    )
    return "".join(diff)


def merge_changesets(*changesets: ChangeSet) -> ChangeSet:
    """Merge multiple ChangeSets into one.

    Detects same-path conflicts while supporting created+patch workflows
    and preserving binary payloads and contributor metadata.
    """
    merged = ChangeSet(action="merged", description="Merged changeset")
    seen_created: set = set()
    seen_modified: set = set()
    seen_deleted: set = set()
    conflicts: List[str] = []

    for cs in changesets:
        # Detect deleted-path conflicts with previously seen paths
        for p in cs.deleted:
            p_str = str(p)
            if p_str in seen_created:
                conflicts.append(f"Conflict on {p_str}: created in one ChangeSet and deleted in another")
            elif p_str in seen_modified:
                conflicts.append(f"Conflict on {p_str}: modified in one ChangeSet and deleted in another")
            elif p_str in seen_deleted:
                conflicts.append(f"Conflict on {p_str}: duplicate deletion across ChangeSets")
            seen_deleted.add(p_str)

        # Detect created-path conflicts
        for path_str, content in cs.created.items():
            if path_str in seen_deleted:
                conflicts.append(f"Conflict on {path_str}: deleted in one ChangeSet and created in another")
            elif path_str in seen_modified:
                conflicts.append(f"Created conflict on {path_str}")
            elif path_str in seen_created:
                if merged.created.get(path_str) != content:
                    conflicts.append(f"Created conflict on {path_str}")
            else:
                merged.created[path_str] = content
            seen_created.add(path_str)

        # Detect modified-path conflicts
        for path_str, content in cs.modified.items():
            if path_str in seen_deleted:
                conflicts.append(f"Conflict on {path_str}: deleted in one ChangeSet and modified in another")
            elif path_str in seen_created or path_str in seen_modified:
                if merged.modified.get(path_str) != content or path_str in seen_created:
                    conflicts.append(f"Modified conflict on {path_str}")
            else:
                merged.modified[path_str] = content
            seen_modified.add(path_str)

        # Merge patches (created+patch is valid)
        for patch in cs.patches:
            merged.patches.append(patch)

        merged.deleted.extend(cs.deleted)
        merged.warnings.extend(cs.warnings)

        # Merge contributor metadata (protect internal merge_conflicts)
        cs_meta = {k: v for k, v in cs.metadata.items() if k != "merge_conflicts"}
        if "merge_conflicts" in cs.metadata:
            conflicts.extend(cs.metadata["merge_conflicts"])
        merged.merge_metadata(**cs_meta)

        # Merge binary payloads
        merged.merge_binary_from(cs)

    merged._discard_stale_binary_payloads()

    if conflicts:
        merged.metadata["merge_conflicts"] = conflicts
        merged.add_warning(
            "Merge conflicts detected: " + "; ".join(conflicts[:5])
            + ("..." if len(conflicts) > 5 else "")
        )

    return merged
