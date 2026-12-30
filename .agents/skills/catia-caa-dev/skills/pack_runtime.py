#!/usr/bin/env python3
"""
CADE Runtime Delivery Packer & Resumable Task State (Phase 3)
=============================================================
Pure-stdlib runtime packaging and safe resume tracking:
  - Versioned manifest schema (schema_version == 1), zero hardcoded DLL/entry counts
  - Excludes debug artifacts and local caches by default
  - Detects dirty git modules and blocks formal release unless allow_dirty=True
  - Verifies expected DLL SHA-256 digests against disk before packing
  - Computes diff against previous release ZIP (added / removed / changed)
  - Embeds RELEASE.txt and RELEASE.json inside the archive
  - Writes atomically via temp file + full CRC (`testzip`) + SHA-256 readback check
  - Persists resumable delivery task state so interrupted build->pack runs never
    re-apply changes and never reuse invalidated build artifacts
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple
import zipfile

MANIFEST_SCHEMA_VERSION = 1
DELIVERY_SCHEMA_VERSION = 1

DEFAULT_EXCLUDE_PATTERNS = (
    "*.pdb",
    "*.ilk",
    "*.exp",
    "*.lib",
    "*Cache*.json",
    "VisualStudio*",
    "__pycache__",
    "*.pyc",
    "*.prev.*",
    "*.tmp",
    "*.bak",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_arcname(name: str) -> str:
    arc = name.replace("\\", "/").lstrip("/")
    parts = [p for p in arc.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError(f"Unsafe archive path containing '..': {name}")
    return "/".join(parts)


def _is_excluded(rel_path: str, patterns: Tuple[str, ...]) -> bool:
    norm = rel_path.replace("\\", "/")
    parts = norm.split("/")
    base = parts[-1]
    for pat in patterns:
        if fnmatch.fnmatch(base, pat) or fnmatch.fnmatch(norm, pat):
            return True
        if any(fnmatch.fnmatch(part, pat) for part in parts):
            return True
    return False


def _read_git_state(workspace_root: Path) -> Dict[str, Any]:
    """Read-only git HEAD SHA and dirty status (fail-open when not a git repo)."""
    state: Dict[str, Any] = {"is_git_repo": False, "source_rev": None, "dirty_files": []}
    try:
        inside = subprocess.run(
            ["git", "--no-pager", "rev-parse", "--is-inside-work-tree"],
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if inside.returncode != 0 or (inside.stdout or "").strip().lower() != "true":
            return state
        state["is_git_repo"] = True
        rev = subprocess.run(
            ["git", "--no-pager", "rev-parse", "HEAD"],
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if rev.returncode == 0:
            sha = (rev.stdout or "").strip()
            if sha:
                state["source_rev"] = sha
        st = subprocess.run(
            ["git", "--no-pager", "--no-optional-locks", "status", "--porcelain"],
            cwd=str(workspace_root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if st.returncode == 0:
            state["dirty_files"] = [
                line[3:].strip()
                for line in (st.stdout or "").splitlines()
                if len(line) > 3 and line.strip()
            ]
    except Exception:
        pass
    return state


def load_pack_manifest(manifest_path: Path) -> Dict[str, Any]:
    """Load and validate a versioned pack_runtime JSON manifest."""
    path = Path(manifest_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("pack manifest root must be a JSON object")
    if data.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported manifest schema_version={data.get('schema_version')!r}; "
            f"expected {MANIFEST_SCHEMA_VERSION}"
        )
    if not data.get("package_name") or not isinstance(data.get("package_name"), str):
        raise ValueError("pack manifest missing non-empty string 'package_name'")
    arch = str(data.get("arch") or "win_b64").strip()
    if not arch or "/" in arch or "\\" in arch or ".." in arch:
        raise ValueError(f"Invalid manifest arch: {arch!r}")

    excludes = tuple(data.get("exclude_patterns") or DEFAULT_EXCLUDE_PATTERNS)
    tools_data = data.get("tools_data") or []
    if not isinstance(tools_data, list):
        raise ValueError("pack manifest 'tools_data' must be a list")

    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "package_name": data["package_name"],
        "arch": arch,
        "dll_allowlist": list(data["dll_allowlist"]) if data.get("dll_allowlist") is not None else None,
        "include_dictionary": bool(data.get("include_dictionary", True)),
        "include_product_ic": bool(data.get("include_product_ic", True)),
        "include_resources": bool(data.get("include_resources", True)),
        "required_sections": list(data.get("required_sections") or ["dlls"]),
        "tools_data": tools_data,
        "exclude_patterns": excludes,
    }


def _collect_dir_files(
    src_dir: Path,
    arc_prefix: str,
    excludes: Tuple[str, ...],
    readonly: bool = False,
    section: str = "",
) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    if not src_dir.is_dir():
        return entries
    for file_path in sorted(p for p in src_dir.rglob("*") if p.is_file()):
        rel = file_path.relative_to(src_dir).as_posix()
        if _is_excluded(rel, excludes):
            continue
        arcname = _normalize_arcname(f"{arc_prefix}/{rel}")
        entries.append({
            "src": str(file_path),
            "arcname": arcname,
            "size": file_path.stat().st_size,
            "sha256": _sha256_file(file_path),
            "readonly": readonly,
            "section": section,
        })
    return entries


def _diff_against_previous_zip(
    entries: List[Dict[str, Any]],
    previous_zip: Optional[Path],
) -> Dict[str, Any]:
    if not previous_zip:
        return {"compared": False, "reason": "no_previous_zip"}
    prev_path = Path(previous_zip)
    if not prev_path.is_file():
        return {"compared": False, "reason": "previous_zip_not_found", "previous_zip": str(prev_path)}

    prev_map: Dict[str, Tuple[int, str]] = {}
    with zipfile.ZipFile(prev_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir() or info.filename in ("RELEASE.txt", "RELEASE.json"):
                continue
            data = zf.read(info.filename)
            prev_map[_normalize_arcname(info.filename)] = (info.file_size, _sha256_bytes(data))

    cur_map = {e["arcname"]: (e["size"], e["sha256"]) for e in entries}
    added = sorted(k for k in cur_map if k not in prev_map)
    removed = sorted(k for k in prev_map if k not in cur_map)
    changed = sorted(
        k for k in cur_map
        if k in prev_map and cur_map[k][1] != prev_map[k][1]
    )
    unchanged_count = len(cur_map) - len(added) - len(changed)
    return {
        "compared": True,
        "previous_zip": str(prev_path),
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged_count": unchanged_count,
    }


def build_pack_plan(
    workspace_root: Path,
    manifest: Dict[str, Any],
    previous_zip: Optional[Path] = None,
    allow_dirty: bool = False,
    expected_dll_digests: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Assemble and validate the full file plan for pack_runtime (read-only)."""
    ws = Path(workspace_root).resolve()
    arch = manifest["arch"]
    excludes = tuple(manifest.get("exclude_patterns") or DEFAULT_EXCLUDE_PATTERNS)
    issues: List[str] = []
    warnings: List[str] = []
    entries: List[Dict[str, Any]] = []

    bin_dir = ws / arch / "code" / "bin"
    dll_entries: List[Dict[str, Any]] = []
    allow = {n.lower() for n in manifest["dll_allowlist"]} if manifest.get("dll_allowlist") is not None else None
    if bin_dir.is_dir():
        for fp in sorted(bin_dir.iterdir()):
            if not fp.is_file():
                continue
            if _is_excluded(fp.name, excludes):
                continue
            if fp.suffix.lower() != ".dll":
                continue
            if allow is not None and fp.name.lower() not in allow:
                continue
            dll_entries.append({
                "src": str(fp),
                "arcname": _normalize_arcname(f"{arch}/code/bin/{fp.name}"),
                "size": fp.stat().st_size,
                "sha256": _sha256_file(fp),
                "readonly": False,
                "section": "dlls",
            })
    if allow is not None:
        found = {Path(e["src"]).name.lower() for e in dll_entries}
        for req in sorted(allow - found):
            issues.append(f"Missing required DLL listed in manifest: {req}")
    if "dlls" in manifest.get("required_sections", []) and not dll_entries:
        issues.append(f"Required section 'dlls' is empty under {bin_dir}")
    entries.extend(dll_entries)

    section_specs = [
        ("dictionary", manifest.get("include_dictionary", True), ws / arch / "code" / "dictionary", f"{arch}/code/dictionary"),
        ("product_ic", manifest.get("include_product_ic", True), ws / arch / "code" / "productIC", f"{arch}/code/productIC"),
        ("resources", manifest.get("include_resources", True), ws / arch / "resources", f"{arch}/resources"),
    ]
    for sec_name, enabled, src_dir, arc_prefix in section_specs:
        if not enabled:
            continue
        sec_entries = _collect_dir_files(src_dir, arc_prefix, excludes, section=sec_name)
        if sec_name in manifest.get("required_sections", []) and not sec_entries:
            issues.append(f"Required section '{sec_name}' is empty or missing: {src_dir}")
        entries.extend(sec_entries)

    for td in manifest.get("tools_data", []):
        if not isinstance(td, dict) or not td.get("src"):
            issues.append(f"Invalid tools_data entry: {td!r}")
            continue
        src_path = (ws / td["src"]).resolve()
        try:
            src_path.relative_to(ws)
        except ValueError:
            issues.append(f"tools_data src escapes workspace root: {td['src']}")
            continue
        dest_prefix = _normalize_arcname(str(td.get("dest") or td["src"]))
        readonly = bool(td.get("readonly", True))
        td_entries = _collect_dir_files(src_path, dest_prefix, excludes, readonly=readonly, section="tools_data")
        if td.get("required", False) and not td_entries:
            issues.append(f"Required tools_data source missing or empty: {td['src']}")
        entries.extend(td_entries)

    # Deduplicate by arcname (later entry for identical arcname is an error)
    seen_arcs: Dict[str, str] = {}
    for e in entries:
        arc = e["arcname"]
        if arc in seen_arcs:
            issues.append(f"Duplicate archive entry '{arc}' from '{seen_arcs[arc]}' and '{e['src']}'")
        else:
            seen_arcs[arc] = e["src"]

    # Expected DLL digest verification
    actual_dll_digests = {Path(e["src"]).name: e["sha256"] for e in dll_entries}
    if expected_dll_digests:
        lower_actual = {k.lower(): (k, v) for k, v in actual_dll_digests.items()}
        for name, expected_sha in expected_dll_digests.items():
            hit = lower_actual.get(name.lower())
            if not hit:
                issues.append(f"Expected DLL for digest check is missing: {name}")
            elif hit[1].lower() != str(expected_sha).lower():
                issues.append(
                    f"DLL digest mismatch for {hit[0]}: expected {expected_sha[:12]}, got {hit[1][:12]}"
                )

    git_state = _read_git_state(ws)
    if git_state["dirty_files"]:
        msg = f"Workspace has {len(git_state['dirty_files'])} uncommitted file(s)"
        if allow_dirty:
            warnings.append(f"{msg} (allowed by allow_dirty=True)")
        else:
            issues.append(f"{msg}; refusing formal release without allow_dirty=True")

    diff = _diff_against_previous_zip(entries, previous_zip)
    manifest_digest = _sha256_bytes(
        json.dumps(
            {k: list(v) if isinstance(v, tuple) else v for k, v in sorted(manifest.items())},
            sort_keys=True,
        ).encode("utf-8")
    )

    return {
        "ok": len(issues) == 0,
        "workspace": str(ws),
        "package_name": manifest["package_name"],
        "arch": arch,
        "manifest_schema_version": manifest["schema_version"],
        "manifest_digest": manifest_digest,
        "source_rev": git_state["source_rev"],
        "dirty_files": git_state["dirty_files"],
        "dll_digests": actual_dll_digests,
        "entry_count": len(entries),
        "entries": entries,
        "diff": diff,
        "issues": issues,
        "warnings": warnings,
    }


def _render_release_txt(plan: Dict[str, Any], generated_at: str) -> str:
    lines = [
        f"Package: {plan['package_name']}",
        f"Generated: {generated_at}",
        f"Arch: {plan['arch']}",
        f"Manifest-Schema: {plan['manifest_schema_version']}",
        f"Manifest-Digest: {plan['manifest_digest']}",
        f"Source-Rev: {plan.get('source_rev') or 'UNKNOWN'}",
        f"Dirty-Files: {len(plan.get('dirty_files') or [])}",
        f"Releasable: {str(len(plan.get('dirty_files') or []) == 0).lower()}",
        f"File-Count: {plan['entry_count']}",
    ]
    diff = plan.get("diff") or {}
    if diff.get("compared"):
        lines.append(
            f"Diff-vs-Prev: +{len(diff['added'])} -{len(diff['removed'])} "
            f"~{len(diff['changed'])} ={diff['unchanged_count']}"
        )
    else:
        lines.append(f"Diff-vs-Prev: not_compared ({diff.get('reason', 'unknown')})")
    if plan.get("warnings"):
        lines.append("")
        lines.append("Warnings:")
        for w in plan["warnings"]:
            lines.append(f"  - {w}")
    lines.append("")
    lines.append("Files (sha256  size  path):")
    for e in plan["entries"]:
        lines.append(f"  {e['sha256']}  {e['size']:>10}  {e['arcname']}")
    return "\n".join(lines) + "\n"


def _verify_zip_integrity(zip_path: Path, expected_hashes: Dict[str, str]) -> Tuple[bool, List[str]]:
    """Re-read ZIP, run full CRC testzip(), and verify SHA-256 of every planned entry."""
    errors: List[str] = []
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                errors.append(f"ZIP CRC failure on entry: {bad}")
                return False, errors
            names = set(zf.namelist())
            for arc, exp_sha in expected_hashes.items():
                if arc not in names:
                    errors.append(f"ZIP missing expected entry: {arc}")
                    continue
                actual_sha = _sha256_bytes(zf.read(arc))
                if actual_sha != exp_sha:
                    errors.append(
                        f"ZIP SHA-256 mismatch on '{arc}': expected {exp_sha[:12]}, got {actual_sha[:12]}"
                    )
    except Exception as exc:
        errors.append(f"ZIP verification failed: {exc}")
    return len(errors) == 0, errors


def execute_pack_runtime(
    workspace_root: Path,
    manifest: Dict[str, Any],
    output_zip: Path,
    previous_zip: Optional[Path] = None,
    allow_dirty: bool = False,
    expected_dll_digests: Optional[Dict[str, str]] = None,
    preview: bool = False,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Build, write atomically, and verify a runtime release ZIP."""
    plan = build_pack_plan(
        workspace_root=workspace_root,
        manifest=manifest,
        previous_zip=previous_zip,
        allow_dirty=allow_dirty,
        expected_dll_digests=expected_dll_digests,
    )
    if preview:
        return {
            "status": "pending_execution" if plan["ok"] else "blocked",
            "preview": True,
            "side_effect_performed": False,
            "plan": {k: v for k, v in plan.items() if k != "entries"},
            "issues": plan["issues"],
            "warnings": plan["warnings"],
        }
    if not plan["ok"]:
        return {
            "status": "blocked",
            "releasable": False,
            "output_zip": None,
            "issues": plan["issues"],
            "warnings": plan["warnings"],
            "dll_digests": plan["dll_digests"],
            "entry_count": plan["entry_count"],
        }

    out_path = Path(output_zip).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now().isoformat()
    releasable = len(plan["dirty_files"]) == 0
    release_txt = _render_release_txt(plan, generated_at)
    release_json = json.dumps(
        {
            "package_name": plan["package_name"],
            "generated_at": generated_at,
            "arch": plan["arch"],
            "manifest_schema_version": plan["manifest_schema_version"],
            "manifest_digest": plan["manifest_digest"],
            "source_rev": plan["source_rev"],
            "dirty_files": plan["dirty_files"],
            "releasable": releasable,
            "dll_digests": plan["dll_digests"],
            "entry_count": plan["entry_count"],
            "diff": plan["diff"],
            "warnings": plan["warnings"],
            "files": [
                {"arcname": e["arcname"], "size": e["size"], "sha256": e["sha256"], "readonly": e["readonly"], "section": e["section"]}
                for e in plan["entries"]
            ],
        },
        indent=2,
        ensure_ascii=False,
    )

    fd, tmp_name = tempfile.mkstemp(prefix=".pack_runtime_", suffix=".zip.tmp", dir=str(out_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        expected_hashes: Dict[str, str] = {}
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for e in plan["entries"]:
                info = zipfile.ZipInfo(e["arcname"])
                info.compress_type = zipfile.ZIP_DEFLATED
                mode = 0o100444 if e["readonly"] else 0o100644
                info.external_attr = mode << 16
                data = Path(e["src"]).read_bytes()
                zf.writestr(info, data)
                expected_hashes[e["arcname"]] = e["sha256"]
            zf.writestr("RELEASE.txt", release_txt.encode("utf-8"))
            zf.writestr("RELEASE.json", release_json.encode("utf-8"))
            expected_hashes["RELEASE.txt"] = _sha256_bytes(release_txt.encode("utf-8"))
            expected_hashes["RELEASE.json"] = _sha256_bytes(release_json.encode("utf-8"))

        ok, verify_errors = _verify_zip_integrity(tmp_path, expected_hashes)
        if not ok:
            tmp_path.unlink(missing_ok=True)
            return {
                "status": "failed",
                "releasable": False,
                "output_zip": None,
                "issues": verify_errors,
                "warnings": plan["warnings"],
            }

        os.replace(tmp_path, out_path)
        zip_sha256 = _sha256_file(out_path)
        result = {
            "status": "success",
            "releasable": releasable,
            "output_zip": str(out_path),
            "zip_sha256": zip_sha256,
            "zip_size": out_path.stat().st_size,
            "entry_count": plan["entry_count"] + 2,  # + RELEASE.txt + RELEASE.json
            "payload_file_count": plan["entry_count"],
            "dll_digests": plan["dll_digests"],
            "source_rev": plan["source_rev"],
            "diff": plan["diff"],
            "crc_verified": True,
            "warnings": plan["warnings"],
            "issues": [],
        }

        if task_id:
            state = load_delivery_state(workspace_root, task_id) or DeliveryTaskState(
                task_id=task_id,
                workspace=str(Path(workspace_root).resolve()),
            )
            state.steps["packed"] = {
                "completed": True,
                "timestamp": generated_at,
                "output_zip": str(out_path),
                "zip_sha256": zip_sha256,
                "manifest_digest": plan["manifest_digest"],
                "source_rev": plan["source_rev"],
                "dll_digests": plan["dll_digests"],
            }
            save_delivery_state(workspace_root, state)

        return result
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return {
            "status": "failed",
            "releasable": False,
            "output_zip": None,
            "issues": [f"Packaging exception: {exc}"],
            "warnings": plan["warnings"],
        }


@dataclass
class DeliveryTaskState:
    """Resumable delivery workflow record (change -> build -> load -> pack)."""
    task_id: str
    workspace: str
    schema_version: int = DELIVERY_SCHEMA_VERSION
    rollback_id: Optional[str] = None
    changeset_id: Optional[str] = None
    source_rev: Optional[str] = None
    steps: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DeliveryTaskState":
        return cls(
            task_id=str(data.get("task_id") or ""),
            workspace=str(data.get("workspace") or ""),
            schema_version=int(data.get("schema_version", DELIVERY_SCHEMA_VERSION)),
            rollback_id=data.get("rollback_id"),
            changeset_id=data.get("changeset_id"),
            source_rev=data.get("source_rev"),
            steps=dict(data.get("steps") or {}),
            updated_at=str(data.get("updated_at") or ""),
        )


def _delivery_state_path(workspace_root: Path, task_id: str) -> Path:
    safe_id = "".join(c for c in task_id if c.isalnum() or c in ("_", "-", "."))
    if not safe_id:
        raise ValueError(f"Invalid delivery task_id: {task_id!r}")
    return Path(workspace_root).resolve() / ".cade" / "delivery" / f"{safe_id}.json"


def save_delivery_state(workspace_root: Path, state: DeliveryTaskState) -> Path:
    path = _delivery_state_path(workspace_root, state.task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    state.updated_at = datetime.now().isoformat()
    payload = json.dumps(state.to_dict(), indent=2, ensure_ascii=False).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".delivery_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return path


def load_delivery_state(workspace_root: Path, task_id: str) -> Optional[DeliveryTaskState]:
    path = _delivery_state_path(workspace_root, task_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        return DeliveryTaskState.from_dict(data)
    except Exception:
        return None


def plan_resume_steps(
    workspace_root: Path,
    task_id: str,
    current_source_rev: Optional[str] = None,
    current_dll_digests: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Decide which delivery steps can be skipped vs re-run safely on resume.

    Rules:
      - `change_applied`: NEVER re-applied once marked completed.
      - `built`: reused ONLY if recorded source_rev and DLL SHA-256 digests still
        match current inputs; otherwise invalidated -> rebuild required.
      - `packed`: reused ONLY if output ZIP still exists and its SHA-256 matches
        and `built` is still valid.
    """
    state = load_delivery_state(workspace_root, task_id)
    if state is None:
        return {
            "found": False,
            "task_id": task_id,
            "skip_steps": [],
            "run_steps": ["change_applied", "built", "packed"],
            "invalidated_reasons": [],
        }

    skip: List[str] = []
    run: List[str] = []
    invalidated: List[str] = []

    if state.steps.get("change_applied", {}).get("completed"):
        skip.append("change_applied")
    else:
        run.append("change_applied")

    built = state.steps.get("built", {})
    built_valid = False
    if built.get("completed"):
        rec_rev = built.get("source_rev") or state.source_rev
        rec_digests = dict(built.get("dll_digests") or {})
        if current_source_rev is not None and rec_rev and current_source_rev != rec_rev:
            invalidated.append(f"built invalidated: source_rev drifted ({rec_rev[:12]} -> {current_source_rev[:12]})")
        elif rec_digests:
            if current_dll_digests is None:
                invalidated.append("built invalidated: current DLL digests unavailable for verification")
            else:
                mismatch = [
                    name for name, sha in rec_digests.items()
                    if str(current_dll_digests.get(name, "")).lower() != str(sha).lower()
                ]
                if mismatch:
                    invalidated.append(f"built invalidated: DLL digest mismatch or missing ({', '.join(sorted(mismatch))})")
                else:
                    built_valid = True
        else:
            invalidated.append("built invalidated: recorded build has no DLL digests")
    if built_valid:
        skip.append("built")
    else:
        run.append("built")

    packed = state.steps.get("packed", {})
    packed_valid = False
    if packed.get("completed") and built_valid:
        zip_path_str = packed.get("output_zip")
        zip_sha = packed.get("zip_sha256")
        if zip_path_str and zip_sha and Path(zip_path_str).is_file():
            if _sha256_file(Path(zip_path_str)).lower() == str(zip_sha).lower():
                packed_valid = True
            else:
                invalidated.append("packed invalidated: output ZIP digest changed")
        else:
            invalidated.append("packed invalidated: output ZIP missing")
    if packed_valid:
        skip.append("packed")
    else:
        run.append("packed")

    return {
        "found": True,
        "task_id": task_id,
        "skip_steps": skip,
        "run_steps": run,
        "invalidated_reasons": invalidated,
    }
