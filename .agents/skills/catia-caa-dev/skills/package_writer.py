# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""Write the A/B/Host package into a workspace.

This is the write step the in-memory composer deliberately does not perform.
It renders through ``compose_package_in_memory`` and then writes every file
under the workspace, refusing to write anything outside it.

Nothing here compiles, starts CATIA, or registers ``mount_mode="package"``.
A successful write is file-placement evidence only. Registration is decided
by ``mount_selector.generate_custom_tool``, which is the only caller allowed
to set ``mount_mode_registered`` true.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from package_orchestrator import compose_package_in_memory


def write_package(
    workspace_root: str,
    package_name: str,
    *,
    overwrite: bool = False,
    tool_type: str = "set",
    boolean_type: str = "CATBoolUnion",
    a_parameters: Optional[List[Dict[str, Any]]] = None,
    b_parameters: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Render the three-module package and write it under ``workspace_root``.

    Every path is checked to resolve inside the workspace before any file is
    created, so a malformed relative path cannot escape it. Direct calls stay
    unregistered; only the selector may claim the package route.
    """
    root = Path(workspace_root).resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace root does not exist: {root}")

    result = compose_package_in_memory(
        package_name,
        generate_host=True,
        tool_type=tool_type,
        boolean_type=boolean_type,
        a_parameters=a_parameters,
        b_parameters=b_parameters,
    )
    files: Dict[str, str] = result["files"]

    targets: List[Path] = []
    for rel_path in files:
        candidate = (root / rel_path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise ValueError(
                f"Refusing to write outside the workspace: {rel_path} -> {candidate}"
            ) from None
        targets.append(candidate)

    if not overwrite:
        existing = [str(path) for path in targets if path.exists()]
        if existing:
            raise ValueError(
                "Refusing to overwrite existing files (pass overwrite=True): "
                + ", ".join(existing[:5])
            )

    written: List[str] = []
    for rel_path, content in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        written.append(rel_path)

    return {
        "ok": True,
        "written": True,
        "file_count": len(written),
        "workspace_root": str(root),
        "framework_name": result["framework_name"],
        "modules": result["modules"],
        "start_command": result["start_command"],
        "observe_start_command": result["observe_start_command"],
        "dico_record_count": result["dico_record_count"],
        "integrity": result["integrity"],
        "proves_runtime": False,
        "mount_mode_registered": False,
        "framework_e5": "NOT_EVALUATED",
        "files": written,
    }


def _main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write the A/B/Host package into a CAA workspace"
    )
    parser.add_argument("workspace_root", help="Workspace root (contains <Pkg>Fw.edu)")
    parser.add_argument("package_name", help="Package name, e.g. AuditPkg")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace files that already exist",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = write_package(
            args.workspace_root, args.package_name, overwrite=args.overwrite
        )
    except ValueError as exc:
        payload = {"ok": False, "written": False, "error": str(exc)}
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(f"Wrote {result['file_count']} files to {result['workspace_root']}")
        print(f"  start:   {result['start_command']}")
        print(f"  observe: {result['observe_start_command']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
