# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""
CATIA CAA Independent Tool Object Developer (Mode B)
===================================================
Generates production-grade CATIA V5 Independent Tool Object modules mounted
under the Part root node (outside PartBody).

Key architectural boundaries:
  - Startup inherits `MechanicalSet@MechMod.feat` or `MechanicalElement@MechMod.feat`
  - NEVER implements `CATIBuild` or `CATIBuildShape` (strictly non-topological)
  - NEVER derives `CATIShapeFeatureProperties`
  - Mounts to Part root node via `CATIDescendants::Append`
  - SpecTree visualization managed via `CATINavigateObject`
  - Imakefile.mk uses verified B28 LINK_WITH set (b28_link_with.md 3.2, topological operators excluded)
"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

# Ensure skills/ directory is in sys.path for robust standalone invocation
_SKILLS_DIR = Path(__file__).resolve().parent
if str(_SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(_SKILLS_DIR))

from generator_common import (  # noqa: E402
    bare_framework_name,
    escape_cpp_str,
    read_template,
    require_framework_name,
    require_identifier,
)


TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "tool_object"


def _read_template(template_name: str) -> str:
    return read_template(TEMPLATE_DIR, template_name, "Tool object")


def _sanitize_name(name: str) -> str:
    return require_identifier(name, "tool name")


def _sanitize_framework_name(name: str) -> str:
    return require_framework_name(name)


def _escape_cpp_str(val: Any) -> str:
    return escape_cpp_str(val)


def render_tool_object_files(
    tool_name: str,
    framework_name: Optional[str] = None,
    module_name: Optional[str] = None,
    catalog_name: Optional[str] = None,
    client_id: Optional[str] = None,
    tool_type: str = "set",
    parameters: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """Return relative-path content for a tool object. Does not write files.

    The public generator keeps its original write path and return fields.
    In-memory orchestration uses this entry so it can merge before any write.
    """
    return _compose_tool_object(
        tool_name=tool_name,
        framework_name=framework_name,
        module_name=module_name,
        catalog_name=catalog_name,
        client_id=client_id,
        tool_type=tool_type,
        parameters=parameters,
    )["files"]


def _compose_tool_object(
    tool_name: str,
    framework_name: Optional[str],
    module_name: Optional[str],
    catalog_name: Optional[str],
    client_id: Optional[str],
    tool_type: str,
    parameters: Optional[List[Dict[str, Any]]],
) -> Dict[str, Any]:
    tool_name = _sanitize_name(tool_name)
    fw_name = _sanitize_framework_name(framework_name) if framework_name else f"{tool_name}Fw.edu"
    mod_name = module_name if module_name else f"{tool_name}Mod.m"
    if not mod_name.endswith(".m"):
        mod_name = f"{mod_name}.m"
    cat_name = catalog_name if catalog_name else f"{tool_name}Catalog"
    if cat_name.endswith(".CATfct"):
        cat_name = cat_name[:-7]
    cid = client_id if client_id else f"{tool_name}ClientId"

    if tool_type not in ("set", "element"):
        raise ValueError(f"Invalid tool_type '{tool_type}': must be either 'set' or 'element'.")

    if tool_type == "set":
        base_ref = "MechanicalSet@`MechMod.feat`"
        super_type = "MechanicalSet@MechMod.feat"
        container_feature = ""
    else:
        base_ref = "MechanicalElement@`MechMod.feat`"
        super_type = "MechanicalElement@MechMod.feat"
        # R28 (verified on a real Part): CATIDescendants::Append silently refuses
        # to hang a MechanicalElement-derived StartUp directly off the Part root.
        # It returns S_OK, throws nothing, and leaves the child count unchanged.
        # The same call succeeds one level down, under a MechanicalSet.
        # CAAMmrMultiMeasureAndMeasureSetCatalog.osm declares both StartUps in one
        # catalog for exactly this reason, and CAAMmrMultiMeasureStCmd never appends
        # the element to the Part root.
        #
        # The container is declared in the same catalog, after the element feature
        # line, because package_orchestrator._FEATURE_LINE takes the first feature
        # line as the B StartUp and package_mount_rules requires it to be the
        # element. The container adds no attribute and no dictionary record: it is
        # reached through the specification tree, never through CATINavigateObject.
        # The comment below is read by package_orchestrator._catalog_from_osm, which
        # scans the whole file for two forbidden literals. It must therefore not spell
        # them out, not even to say they are absent.
        container_feature = (
            "\n"
            "    // ----------------------------------------------------------------------\n"
            "    // Mount container. A MechanicalElement StartUp cannot be appended to the\n"
            "    // Part root in R28; it is appended under this MechanicalSet instead.\n"
            "    // Same catalog and same client id as the element above.\n"
            "    // ----------------------------------------------------------------------\n"
            f"    feature `{tool_name}Set` MechanicalSet@`MechMod.feat` #startup {{\n"
            "    }\n"
        )

    params = parameters or [
        {"name": "ToolEnabled", "type": "int", "default": 1, "comment": "Enable/Disable flag"},
        {"name": "ConfigVersion", "type": "string", "default": "1.0", "comment": "Tool configuration version"},
    ]

    osm_attrs: List[str] = []
    init_attrs: List[str] = []

    for p in params:
        p_name = _sanitize_name(p["name"])
        p_type = p.get("type", "int")
        p_def = p.get("default", 0)

        if p_type == "int":
            osm_attrs.append(f"      int `{p_name}` #in")
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->SetInteger(pKey, {int(p_def)});\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        elif p_type == "string":
            escaped_def = _escape_cpp_str(p_def)
            osm_attrs.append(f"      string `{p_name}` #in")
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->SetString(pKey, CATUnicodeString(\"{escaped_def}\"));\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        elif p_type == "double":
            osm_attrs.append(f"      double `{p_name}` #in")
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->SetDouble(pKey, {float(p_def)});\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        else:
            raise ValueError(f"Unsupported parameter type '{p_type}' for '{p_name}'.")

    files = _render_tool_object_files(
        tool_name=tool_name,
        fw_name=fw_name,
        mod_name=mod_name,
        mod_pure_name=mod_name[:-2] if mod_name.endswith(".m") else mod_name,
        cat_name=cat_name,
        cid=cid,
        base_ref=base_ref,
        str_osm_attrs="\n".join(osm_attrs),
        str_init_attrs="\n".join(init_attrs),
        container_feature=container_feature,
        tool_type=tool_type,
    )
    return {
        "files": files,
        "tool_name": tool_name,
        "framework_name": fw_name,
        "module_name": mod_name,
        "catalog_name": cat_name,
        "client_id": cid,
        "tool_type": tool_type,
        "super_type": super_type,
        # Only tool_type="element" mounts through a container. None otherwise.
        "container_startup": f"{tool_name}Set" if tool_type == "element" else None,
        "interfaces": [
            "CATINavigateObject",
        ],
    }


def _render_mount_body(tool_type: str) -> str:
    """Return the mount block of the B module's own create command.

    ``set`` keeps the Part-root append exactly as before, because a
    MechanicalSet StartUp does mount at the Part root in R28 and the existing
    tests assert that literal. ``element`` creates the container first, hangs it
    off the Part root, and appends the element under it.
    """
    if tool_type != "element":
        return (
            "  // ----------------------------------------------------------------------------\n"
            "  // Mount at Part Root via CATIDescendants::Append\n"
            "  // ----------------------------------------------------------------------------\n"
            "  CATIDescendants* pPartDescendants = NULL;\n"
            "  rc = spPart->QueryInterface(IID_CATIDescendants, (void**)&pPartDescendants);\n"
            "  if (SUCCEEDED(rc) && pPartDescendants)\n"
            "  {\n"
            "    pPartDescendants->Append(spTool);\n"
            "    pPartDescendants->Release();\n"
            "    pPartDescendants = NULL;\n"
            "  }\n"
            "  else\n"
            "  {\n"
            "    // Append failed: Roll back instance using LifeCycleObject::remove()\n"
            "    LifeCycleObject_var spLifeCycle = spTool;\n"
            "    if (spLifeCycle != NULL_var)\n"
            "    {\n"
            "      spLifeCycle->remove();\n"
            "    }\n"
            "    spTool = NULL_var;\n"
            "  }\n"
        )
    return (
        "  // ----------------------------------------------------------------------------\n"
        "  // Mount under a MechanicalSet container, never at the Part root.\n"
        "  // R28: appending a MechanicalElement StartUp to the Part root returns S_OK,\n"
        "  // throws nothing, and leaves the child count unchanged. The same call works\n"
        "  // one level down, under a MechanicalSet.\n"
        "  // ----------------------------------------------------------------------------\n"
        "  CATUnicodeString containerType(\"{{CONTAINER_STARTUP}}\");\n"
        "  CATISpecObject_var spContainer;\n"
        "  rc = E_FAIL;\n"
        "  CATTry\n"
        "  {\n"
        "    CATOsmSUHandler containerHandler(containerType, clientId, catalogName);\n"
        "    rc = containerHandler.Instanciate(spContainer, piPrtContainer);\n"
        "  }\n"
        "  CATCatch(CATError, err)\n"
        "  {\n"
        "    if (err) ::Flush(err);\n"
        "    rc = E_FAIL;\n"
        "  }\n"
        "  CATEndTry\n"
        "\n"
        "  bool mounted = false;\n"
        "  if (SUCCEEDED(rc) && spContainer != NULL_var)\n"
        "  {\n"
        "    CATIDescendants* pPartDescendants = NULL;\n"
        "    rc = spPart->QueryInterface(IID_CATIDescendants, (void**)&pPartDescendants);\n"
        "    if (SUCCEEDED(rc) && pPartDescendants)\n"
        "    {\n"
        "      pPartDescendants->Append(spContainer);\n"
        "      pPartDescendants->Release();\n"
        "      pPartDescendants = NULL;\n"
        "    }\n"
        "\n"
        "    CATIDescendants* pContainerDescendants = NULL;\n"
        "    rc = spContainer->QueryInterface(IID_CATIDescendants, (void**)&pContainerDescendants);\n"
        "    if (SUCCEEDED(rc) && pContainerDescendants)\n"
        "    {\n"
        "      pContainerDescendants->Append(spTool);\n"
        "      pContainerDescendants->Release();\n"
        "      pContainerDescendants = NULL;\n"
        "      mounted = true;\n"
        "    }\n"
        "  }\n"
        "\n"
        "  if (!mounted)\n"
        "  {\n"
        "    // Roll back both so the Part keeps no half-mounted pair.\n"
        "    LifeCycleObject_var spToolLife = spTool;\n"
        "    if (spToolLife != NULL_var) spToolLife->remove();\n"
        "    LifeCycleObject_var spContainerLife = spContainer;\n"
        "    if (spContainerLife != NULL_var) spContainerLife->remove();\n"
        "    spTool = NULL_var;\n"
        "  }\n"
    )


def _render_tool_object_files(
    tool_name: str,
    fw_name: str,
    mod_name: str,
    mod_pure_name: str,
    cat_name: str,
    cid: str,
    base_ref: str,
    str_osm_attrs: str,
    str_init_attrs: str,
    container_feature: str = "",
    tool_type: str = "set",
) -> Dict[str, str]:
    files_to_generate: Dict[str, str] = {}

    # 1. IdentityCard.xml
    ic_content = _read_template("ToolObjectIdentityCard.xml.tpl")
    files_to_generate[f"{fw_name}/IdentityCard/IdentityCard.xml"] = ic_content

    # 2. Imakefile.mk
    imake_content = _read_template("ToolObjectImakefile.mk.tpl")
    files_to_generate[f"{fw_name}/{mod_name}/Imakefile.mk"] = imake_content

    # 3. Dictionary (strictly CATINavigateObject — never topological build interfaces)
    dico_tpl = _read_template("ToolObject.dico.tpl")
    dico_content = (
        dico_tpl.replace("{{TOOL_NAME}}", tool_name)
        .replace("{{MODULE_NAME}}", mod_pure_name)
    )
    # Bare framework name: CNEXT does not resolve a `<name>.edu.dico` under
    # CATDictionaryPath, so a suffixed name disables every interface record.
    files_to_generate[
        f"{fw_name}/CNext/code/dictionary/{bare_framework_name(fw_name)}.dico"
    ] = dico_content

    # 4. OSM (placed under CNext/resources/graphic/ for compile_osm_catalogs & sync_runtime_view)
    osm_tpl = _read_template("ToolObject.osm.tpl")
    osm_content = (
        osm_tpl.replace("{{CATALOG_NAME}}", cat_name)
        .replace("{{TOOL_NAME}}", tool_name)
        .replace("{{BASE_STARTUP_REF}}", base_ref)
        .replace("{{OSM_ATTRIBUTES}}", str_osm_attrs)
        .replace("{{CONTAINER_FEATURE}}", container_feature)
    )
    files_to_generate[f"{fw_name}/CNext/resources/graphic/{cat_name}.osm"] = osm_content

    # 5. Navigate Header & Source
    nav_h_tpl = _read_template("ToolObjectNavigate.h.tpl")
    nav_h = nav_h_tpl.replace("{{TOOL_NAME}}", tool_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{tool_name}Navigate.h"] = nav_h

    nav_cpp_tpl = _read_template("ToolObjectNavigate.cpp.tpl")
    nav_cpp = nav_cpp_tpl.replace("{{TOOL_NAME}}", tool_name)
    files_to_generate[f"{fw_name}/{mod_name}/src/{tool_name}Navigate.cpp"] = nav_cpp

    # 6. CreateCmd Header & Source
    cmd_h_tpl = _read_template("ToolObjectCreateCmd.h.tpl")
    cmd_h = cmd_h_tpl.replace("{{TOOL_NAME}}", tool_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{tool_name}CreateCmd.h"] = cmd_h

    cmd_cpp_tpl = _read_template("ToolObjectCreateCmd.cpp.tpl")
    cmd_cpp = (
        cmd_cpp_tpl.replace("{{TOOL_NAME}}", tool_name)
        .replace("{{CATALOG_NAME}}", cat_name)
        .replace("{{CLIENT_ID}}", _escape_cpp_str(cid))
        .replace("{{CMD_INIT_TOOL_ATTRS}}", str_init_attrs)
        # The mount block itself carries {{CONTAINER_STARTUP}}, so it has to be
        # substituted before that placeholder is resolved.
        .replace("{{MOUNT_UNDER_CONTAINER}}", _render_mount_body(tool_type))
        .replace("{{CONTAINER_STARTUP}}", f"{tool_name}Set")
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{tool_name}CreateCmd.cpp"] = cmd_cpp

    return files_to_generate


def generate_tool_object(
    workspace_dir: str | Path,
    tool_name: str,
    framework_name: Optional[str] = None,
    module_name: Optional[str] = None,
    catalog_name: Optional[str] = None,
    client_id: Optional[str] = None,
    tool_type: str = "set",
    parameters: Optional[List[Dict[str, Any]]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Generates a complete, verified CATIA CAA Part-Root Tool Object (Mode B).

    Args:
        workspace_dir: Root workspace directory path.
        tool_name: Name of the tool object (e.g. CADEToolConfig).
        framework_name: Optional framework name (default: <tool_name>Fw.edu).
        module_name: Optional module name (default: <tool_name>Mod.m).
        catalog_name: Catalog name for OSM/CATfct (default: <tool_name>Catalog).
        client_id: Client ID for CATOsmSUHandler (default: <tool_name>ClientId).
        tool_type: "set" (MechanicalSet) or "element" (MechanicalElement).
        parameters: List of configuration parameter dicts.
        dry_run: If True, returns generation plan without writing files.

    Returns:
        Dict with status, generated files list, mount_mode, and interface manifest.
    """
    composed = _compose_tool_object(
        tool_name=tool_name,
        framework_name=framework_name,
        module_name=module_name,
        catalog_name=catalog_name,
        client_id=client_id,
        tool_type=tool_type,
        parameters=parameters,
    )
    files_to_generate = composed["files"]

    root_path = Path(workspace_dir)
    generated_paths: List[str] = []

    if not dry_run:
        for rel_path, content in files_to_generate.items():
            full_path = root_path / rel_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            full_path.write_text(content, encoding="utf-8")
            generated_paths.append(str(full_path))
    else:
        generated_paths = [str(root_path / rel) for rel in files_to_generate.keys()]

    return {
        "ok": True,
        "mount_mode": "part",
        "tool_name": composed["tool_name"],
        "framework_name": composed["framework_name"],
        "module_name": composed["module_name"],
        "catalog_name": composed["catalog_name"],
        "tool_type": composed["tool_type"],
        "super_type": composed["super_type"],
        "interfaces": list(composed["interfaces"]),
        "files_generated": generated_paths,
        "files_count": len(generated_paths),
        "dry_run": dry_run,
    }
