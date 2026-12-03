# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""
CATIA CAA Unified Tool Mount Selector (Facade)
==============================================
Provides a unified entry point for generating CATIA V5 custom tools with explicit
mount routing between Mode A (PartBody solid historical chain) and Mode B (Part root node).

Architecture Contract:
  - mount_mode == "partbody" -> Mode A: Mechanical Form Feature (CATIBuildShape + CATIBuild + ProceduralView)
  - mount_mode == "part"     -> Mode B: Independent Tool Object (CATINavigateObject + CATIDescendants::Append)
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
from tool_object_developer import generate_tool_object


SUPPORTED_MOUNT_MODES = ("partbody", "part")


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

    Args:
        workspace_dir: Target CAA workspace directory.
        name: Name of the feature or tool object.
        mount_mode: Explicit mounting destination: 'partbody' or 'part'.
        framework_name: Optional framework name.
        module_name: Optional module name.
        catalog_name: Optional catalog name.
        client_id: Optional client ID.
        tool_type: Used for Mode B ('set' or 'element').
        parameters: Optional parameter definitions.
        boolean_type: Used for Mode A ('CATBoolUnion', 'CATBoolRemoval', 'CATBoolIntersection').
        dry_run: If True, returns generation plan without writing files.

    Raises:
        ValueError: If mount_mode is not explicitly 'partbody' or 'part'.
    """
    if not mount_mode or not isinstance(mount_mode, str):
        raise ValueError(
            "Mount mode must be explicitly specified as either 'partbody' "
            "(Mode A: Mechanical Form Feature in PartBody) or 'part' "
            "(Mode B: Independent Tool Object under Part root). Implicit guessing is strictly forbidden."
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
    else:
        raise ValueError(
            f"Unsupported mount_mode '{mount_mode}'. Valid choices are: {list(SUPPORTED_MOUNT_MODES)}. "
            f"Mode A ('partbody') creates a feature in PartBody; Mode B ('part') creates an independent tool object."
        )
