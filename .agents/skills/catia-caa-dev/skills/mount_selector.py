# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""
CATIA CAA Unified Tool Mount Selector (Facade)
==============================================
Provides a unified entry point for generating CATIA V5 custom tools with explicit
mount routing between Mode A (PartBody solid historical chain), Mode B (Part root node),
and the A/B/Host package.

Architecture Contract:
  - mount_mode == "partbody" -> Mode A: Mechanical Form Feature (CATIBuildShape + CATIBuild + ProceduralView)
  - mount_mode == "part"     -> Mode B: Independent Tool Object (CATINavigateObject + CATIDescendants::Append)
  - mount_mode == "package"  -> one Framework, three Modules (A, B, Host). Names are derived
    from the package name. This route never claims Framework E5.
  - Any unspecified, None, or unknown mount_mode is strictly REJECTED. Implicit guessing is forbidden.
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

_SKILL_DIR = Path(__file__).resolve().parent
if str(_SKILL_DIR) not in sys.path:
    sys.path.insert(0, str(_SKILL_DIR))

from form_feature_developer import generate_form_feature
from package_orchestrator import compose_package_in_memory
from package_writer import write_package
from tool_object_developer import generate_tool_object


SUPPORTED_MOUNT_MODES = ("partbody", "part", "package")
_KERNEL_DEFAULT_FRAMEWORKS = {"MyFramework", "MyFramework.edu"}
_KERNEL_DEFAULT_MODULES = {"MyModule", "MyModule.m"}


def list_supported_mount_modes() -> List[str]:
    """Returns the list of supported mount mode identifiers."""
    return list(SUPPORTED_MOUNT_MODES)


def generate_custom_tool(
    workspace_dir: str | Path,
    name: str,
    mount_mode: str,
    framework_name: Optional[str] = None,
    module_name: Optional[str] = None,
    catalog_name: Optional[str] = None,
    client_id: Optional[str] = None,
    tool_type: str = "set",
    parameters: Optional[List[Dict[str, Any]]] = None,
    boolean_type: str = "CATBoolUnion",
    dry_run: bool = False,
    include_probe: bool = False,
) -> Dict[str, Any]:
    """Unified entry point for generating custom CATIA CAA tools.

    Routes execution according to the explicit mount_mode parameter:
      - 'partbody': Generates a native Mechanical Form Feature (Mode A)
      - 'part': Generates an independent Part-root Tool Object (Mode B)
      - 'package': Generates one Framework with A, B, and Host modules

    Args:
        workspace_dir: Target CAA workspace directory.
        name: Name of the feature, tool object, or package.
        mount_mode: Explicit mounting destination: 'partbody', 'part', or 'package'.
        framework_name: Optional framework name.
        module_name: Optional module name.
        catalog_name: Optional catalog name.
        client_id: Optional client ID.
        tool_type: Used for Mode B ('set' or 'element').
        parameters: Optional parameter definitions.
        boolean_type: Used for Mode A ('CATBoolUnion', 'CATBoolRemoval', 'CATBoolIntersection').
        dry_run: If True, returns generation plan without writing files.

    Raises:
        ValueError: If mount_mode is not explicitly 'partbody', 'part', or 'package'.
    """
    if not mount_mode or not isinstance(mount_mode, str):
        raise ValueError(
            "Mount mode must be explicitly specified as 'partbody' "
            "(Mode A: Mechanical Form Feature in PartBody), 'part' "
            "(Mode B: Independent Tool Object under Part root), or 'package' "
            "(A/B/Host package). Implicit guessing is strictly forbidden."
        )

    mode_normalized = mount_mode.strip().lower()

    if mode_normalized == "partbody":
        return generate_form_feature(
            workspace_dir=workspace_dir,
            feature_name=name,
            framework_name=framework_name,
            module_name=module_name,
            catalog_name=catalog_name,
            client_id=client_id,
            parameters=parameters,
            boolean_type=boolean_type,
            dry_run=dry_run,
            include_probe=include_probe,
        )
    elif mode_normalized == "part":
        return generate_tool_object(
            workspace_dir=workspace_dir,
            tool_name=name,
            framework_name=framework_name,
            module_name=module_name,
            catalog_name=catalog_name,
            client_id=client_id,
            tool_type=tool_type,
            parameters=parameters,
            dry_run=dry_run,
        )
    elif mode_normalized == "package":
        return _generate_package(
            workspace_dir=workspace_dir,
            package_name=name,
            framework_name=framework_name,
            module_name=module_name,
            tool_type=tool_type,
            parameters=parameters,
            boolean_type=boolean_type,
            dry_run=dry_run,
            include_probe=include_probe,
        )
    else:
        raise ValueError(
            f"Unsupported mount_mode '{mount_mode}'. Valid choices are: {list(SUPPORTED_MOUNT_MODES)}. "
            f"Mode A ('partbody') creates a feature in PartBody; Mode B ('part') creates an independent tool object; "
            f"'package' creates one Framework with A, B, and Host modules."
        )


def _is_unspecified(value: Optional[str], defaults: set) -> bool:
    """Kernel substitutes these names when the request names none."""
    if value is None:
        return True
    text = str(value).strip()
    return not text or text in defaults


def _generate_package(
    workspace_dir: str | Path,
    package_name: str,
    framework_name: Optional[str],
    module_name: Optional[str],
    tool_type: str,
    parameters: Optional[List[Dict[str, Any]]],
    boolean_type: str,
    dry_run: bool,
    include_probe: bool,
) -> Dict[str, Any]:
    """Register the package route without claiming runtime evidence.

    Package names are derived: ``{Name}Fw.edu``, ``{Name}AMod.m``,
    ``{Name}BMod.m``, ``{Name}HostMod.m``. A caller-supplied framework or
    module other than the Kernel defaults is rejected rather than silently
    ignored. ``include_probe`` belongs to Mode A and is refused here.
    """
    if include_probe:
        raise ValueError(
            "include_probe is not valid for mount_mode='package'. "
            "The Host module carries the package probes; Mode A probe generation stays on the partbody route."
        )
    if not _is_unspecified(framework_name, _KERNEL_DEFAULT_FRAMEWORKS):
        raise ValueError(
            "package derives its framework name from the package name "
            f"({package_name}Fw.edu). Refusing explicit framework_name {framework_name!r}."
        )
    if not _is_unspecified(module_name, _KERNEL_DEFAULT_MODULES):
        raise ValueError(
            "package derives A/B/Host module names from the package name. "
            f"Refusing explicit module_name {module_name!r}."
        )

    common = dict(
        tool_type=tool_type,
        boolean_type=boolean_type,
        a_parameters=parameters,
        b_parameters=parameters,
    )
    if dry_run:
        composed = compose_package_in_memory(
            package_name, generate_host=True, **common
        )
        files_generated = [
            str((Path(workspace_dir) / rel).resolve()) for rel in composed["files"]
        ]
        modules = composed["modules"]
        framework = composed["framework_name"]
        start_command = composed["start_command"]
        observe_command = composed["observe_start_command"]
        integrity = composed["integrity"]
        dico_count = composed["dico_record_count"]
    else:
        written = write_package(
            str(workspace_dir),
            package_name,
            overwrite=False,
            **common,
        )
        root = Path(written["workspace_root"])
        files_generated = [str((root / rel).resolve()) for rel in written["files"]]
        modules = written["modules"]
        framework = written["framework_name"]
        start_command = written["start_command"]
        observe_command = written["observe_start_command"]
        integrity = written["integrity"]
        dico_count = written["dico_record_count"]

    return {
        "ok": True,
        "mount_mode": "package",
        "package_name": package_name,
        "framework_name": framework,
        "module_name": modules.get("Host"),
        "modules": modules,
        "catalog_name": None,
        "super_type": None,
        "interfaces": [
            "CATIBuild",
            "CATIBuildShape",
            "CATINavigateObject",
        ],
        "files_generated": files_generated,
        "files_count": len(files_generated),
        "dry_run": dry_run,
        "generated_by_cade": True,
        # Only this registered entry sets the flag. Direct writer calls stay false.
        "mount_mode_registered": True,
        "framework_e5": "NOT_EVALUATED",
        "proves_runtime": False,
        "start_command": start_command,
        "observe_start_command": observe_command,
        "dico_record_count": dico_count,
        "integrity": integrity,
        # Chinese NLS is a UTF-8 source plus a GBK requirement flag. No GBK file.
        "nls_zh_gbk_required": True,
    }
