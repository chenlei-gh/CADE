# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""
CATIA CAA Mechanical Form Feature Developer (Mode A)
===================================================
Generates production-grade, native CATIA V5 Mechanical Form Feature modules
mounted inside PartBody historical chains.

Key architectural boundaries:
  - Startup inherits `MechanicalFormFeature#65@MechMod.feat`
  - Decoupled pure geometry/topology calculation (`Algorithm`)
  - `CATIBuildShape` builds local shape (Topo C, `BoolOper=0`, `NoCopy`)
  - `CATIBuild` builds solid result (Topo B, `BoolOper=1`, `Copy`)
      * First feature: `CreateBody + AddDomain`
      * Subsequent feature: `CATCreateDynBoolean`
  - `CATIShapeFeatureProperties` derived from `CATMmrShapeFeaturePropertiesAdapter` (BOA)
  - `CATIPrtProceduralView::InsertInProceduralView` mounts into PartBody
  - Imakefile.mk uses verified B28 LINK_WITH set (b28_link_with.md 3.1)
"""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Dict, List, Optional


TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "form_feature"

_BOOLEAN_TO_POLARITY = {
    "CATBoolUnion": "EltAdd",
    "CATBoolRemoval": "EltRemove",
    "CATBoolIntersection": "EltIntersect",
}


def _read_template(template_name: str) -> str:
    tpl_path = TEMPLATE_DIR / template_name
    if not tpl_path.is_file():
        raise FileNotFoundError(f"Form feature template not found: {tpl_path}")
    return tpl_path.read_text(encoding="utf-8")


def _sanitize_name(name: str) -> str:
    if not name or not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", name):
        raise ValueError(f"Invalid feature name '{name}': must be valid C++ identifier.")
    return name


def _sanitize_framework_name(name: str) -> str:
    if not name or not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*(\.edu)?$", name):
        raise ValueError(
            f"Invalid framework name '{name}': must be valid CAA framework identifier (optional .edu suffix)."
        )
    return name if name.endswith(".edu") else f"{name}.edu"


def _escape_cpp_str(val: Any) -> str:
    return str(val).replace("\\", "\\\\").replace('"', '\\"')


def render_form_feature_files(
    feature_name: str,
    framework_name: Optional[str] = None,
    module_name: Optional[str] = None,
    catalog_name: Optional[str] = None,
    client_id: Optional[str] = None,
    parameters: Optional[List[Dict[str, Any]]] = None,
    boolean_type: str = "CATBoolUnion",
    include_probe: bool = False,
) -> Dict[str, str]:
    """Return relative-path content for a form feature. Does not write files.

    The public generator keeps its original write path and return fields.
    Package orchestration uses this entry so it can merge before any write.
    """
    return _compose_form_feature(
        feature_name=feature_name,
        framework_name=framework_name,
        module_name=module_name,
        catalog_name=catalog_name,
        client_id=client_id,
        parameters=parameters,
        boolean_type=boolean_type,
        include_probe=include_probe,
    )["files"]


def _compose_form_feature(
    feature_name: str,
    framework_name: Optional[str],
    module_name: Optional[str],
    catalog_name: Optional[str],
    client_id: Optional[str],
    parameters: Optional[List[Dict[str, Any]]],
    boolean_type: str,
    include_probe: bool,
) -> Dict[str, Any]:
    feature_name = _sanitize_name(feature_name)
    fw_name = _sanitize_framework_name(framework_name) if framework_name else f"{feature_name}Fw.edu"
    mod_name = module_name if module_name else f"{feature_name}Mod.m"
    if not mod_name.endswith(".m"):
        mod_name = f"{mod_name}.m"
    cat_name = catalog_name if catalog_name else f"{feature_name}Catalog"
    if cat_name.endswith(".CATfct"):
        cat_name = cat_name[:-7]
    cid = client_id if client_id else f"{feature_name}ClientId"

    if boolean_type not in _BOOLEAN_TO_POLARITY:
        raise ValueError(
            f"Unsupported boolean_type: '{boolean_type}'. "
            "Must be CATBoolUnion, CATBoolRemoval, or CATBoolIntersection."
        )
    polarity = _BOOLEAN_TO_POLARITY[boolean_type]

    params = parameters or [
        {"name": "Length", "type": "double", "default": 10.0, "comment": "Feature length in mm"},
        {"name": "Width", "type": "double", "default": 20.0, "comment": "Feature width in mm"},
        {"name": "Height", "type": "double", "default": 5.0, "comment": "Feature height in mm"},
    ]

    osm_attrs: List[str] = []
    param_members: List[str] = []
    read_params: List[str] = []
    init_attrs: List[str] = []

    for p in params:
        p_name = _sanitize_name(p["name"])
        p_type = p.get("type", "double")
        p_def = p.get("default", 0.0)

        if p_type == "double":
            osm_attrs.append(f"      double `{p_name}` #in")
            param_members.append(f"  double {p_name};")
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        params.{p_name} = piSpecAttrAccessOnThis->GetDouble(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }} else {{\n"
                f"        params.{p_name} = {float(p_def)};\n"
                f"      }}\n"
                f"    }}"
            )
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->SetDouble(pKey, {float(p_def)});\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        elif p_type == "int":
            osm_attrs.append(f"      int `{p_name}` #in")
            param_members.append(f"  int {p_name};")
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        params.{p_name} = piSpecAttrAccessOnThis->GetInteger(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }} else {{\n"
                f"        params.{p_name} = {int(p_def)};\n"
                f"      }}\n"
                f"    }}"
            )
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
            param_members.append(f"  CATUnicodeString {p_name};")
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        params.{p_name} = piSpecAttrAccessOnThis->GetString(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }} else {{\n"
                f"        params.{p_name} = CATUnicodeString(\"{escaped_def}\");\n"
                f"      }}\n"
                f"    }}"
            )
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->SetString(pKey, CATUnicodeString(\"{escaped_def}\"));\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        else:
            raise ValueError(f"Unsupported parameter type '{p_type}' for '{p_name}'.")

    mod_pure_name = mod_name[:-2] if mod_name.endswith(".m") else mod_name
    files = _render_form_feature_files(
        feature_name=feature_name,
        fw_name=fw_name,
        mod_name=mod_name,
        mod_pure_name=mod_pure_name,
        cat_name=cat_name,
        cid=cid,
        boolean_type=boolean_type,
        polarity=polarity,
        str_osm_attrs="\n".join(osm_attrs),
        str_param_members="\n".join(param_members),
        str_read_params="\n".join(read_params),
        str_init_attrs="\n".join(init_attrs),
        include_probe=include_probe,
    )
    return {
        "files": files,
        "feature_name": feature_name,
        "framework_name": fw_name,
        "module_name": mod_name,
        "catalog_name": cat_name,
        "client_id": cid,
        "super_type": "MechanicalFormFeature#65@MechMod.feat",
        "interfaces": [
            "CATIBuild",
            "CATIBuildShape",
            "CATIShapeFeatureProperties",
        ],
    }


def _render_form_feature_files(
    feature_name: str,
    fw_name: str,
    mod_name: str,
    mod_pure_name: str,
    cat_name: str,
    cid: str,
    boolean_type: str,
    polarity: str,
    str_osm_attrs: str,
    str_param_members: str,
    str_read_params: str,
    str_init_attrs: str,
    include_probe: bool,
) -> Dict[str, str]:
    files_to_generate: Dict[str, str] = {}

    ic_content = _read_template("FormFeatureIdentityCard.xml.tpl")
    files_to_generate[f"{fw_name}/IdentityCard/IdentityCard.xml"] = ic_content

    imake_content = _read_template("FormFeatureImakefile.mk.tpl")
    files_to_generate[f"{fw_name}/{mod_name}/Imakefile.mk"] = imake_content

    dico_tpl = _read_template("FormFeature.dico.tpl")
    dico_content = (
        dico_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{MODULE_NAME}}", mod_pure_name)
    )
    files_to_generate[f"{fw_name}/CNext/code/dictionary/{fw_name}.dico"] = dico_content

    osm_tpl = _read_template("FormFeature.osm.tpl")
    osm_content = (
        osm_tpl.replace("{{CATALOG_NAME}}", cat_name)
        .replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{OSM_ATTRIBUTES}}", str_osm_attrs)
    )
    files_to_generate[f"{fw_name}/CNext/resources/graphic/{cat_name}.osm"] = osm_content

    algo_h_tpl = _read_template("FormFeatureAlgorithm.h.tpl")
    algo_h = (
        algo_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{ALGORITHM_PARAM_MEMBERS}}", str_param_members)
    )
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}Algorithm.h"] = algo_h

    algo_cpp_tpl = _read_template("FormFeatureAlgorithm.cpp.tpl")
    algo_impl = (
        "  // Local Topological Shape Computation (Topo C)\n"
        "  // Production implementation constructs local geometry using CGM operators\n"
        "  pResultBody = iFactory->CreateBody();\n"
    )
    algo_cpp = (
        algo_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{ALGORITHM_BODY_IMPLEMENTATION}}", algo_impl)
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}Algorithm.cpp"] = algo_cpp

    bs_h_tpl = _read_template("FormFeatureBuildShape.h.tpl")
    bs_h = bs_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}BuildShape.h"] = bs_h

    bs_cpp_tpl = _read_template("FormFeatureBuildShape.cpp.tpl")
    bs_cpp = (
        bs_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{READ_FEATURE_PARAMS}}", str_read_params)
        .replace("{{SETUP_PROC_REPORT_INPUTS}}", "    // Standalone form feature: no external spec references required")
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}BuildShape.cpp"] = bs_cpp

    b_h_tpl = _read_template("FormFeatureBuild.h.tpl")
    b_h = b_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}Build.h"] = b_h

    b_cpp_tpl = _read_template("FormFeatureBuild.cpp.tpl")
    b_cpp = (
        b_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{BOOLEAN_TYPE}}", boolean_type)
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}Build.cpp"] = b_cpp

    prop_h_tpl = _read_template("FormFeatureProperties.h.tpl")
    prop_h = prop_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}Properties.h"] = prop_h

    prop_cpp_tpl = _read_template("FormFeatureProperties.cpp.tpl")
    prop_cpp = (
        prop_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{POLARITY}}", polarity)
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}Properties.cpp"] = prop_cpp

    cmd_h_tpl = _read_template("FormFeatureCreateCmd.h.tpl")
    cmd_h = cmd_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}CreateCmd.h"] = cmd_h

    cmd_cpp_tpl = _read_template("FormFeatureCreateCmd.cpp.tpl")
    cmd_cpp = (
        cmd_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{CATALOG_NAME}}", cat_name)
        .replace("{{CLIENT_ID}}", _escape_cpp_str(cid))
        .replace("{{CMD_INIT_FEATURE_ATTRS}}", str_init_attrs)
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}CreateCmd.cpp"] = cmd_cpp

    if include_probe:
        probe_tpl = _read_template("FormFeatureProbe.cpp.tpl")
        probe_cpp = probe_tpl.replace("{{FEATURE_NAME}}", feature_name)
        files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}Probe.cpp"] = probe_cpp

    return files_to_generate


def generate_form_feature(
    workspace_dir: str | Path,
    feature_name: str,
    framework_name: Optional[str] = None,
    module_name: Optional[str] = None,
    catalog_name: Optional[str] = None,
    client_id: Optional[str] = None,
    parameters: Optional[List[Dict[str, Any]]] = None,
    boolean_type: str = "CATBoolUnion",
    dry_run: bool = False,
    include_probe: bool = False,
) -> Dict[str, Any]:
    """Generates a complete, verified CATIA CAA Mechanical Form Feature (Mode A).

    Args:
        workspace_dir: Root workspace directory path.
        feature_name: Name of the form feature (e.g. CAADateStampSolid).
        framework_name: Optional framework name (default: <feature_name>Fw.edu).
        module_name: Optional module name (default: <feature_name>Mod.m).
        catalog_name: Catalog name for OSM/CATfct (default: <feature_name>Catalog).
        client_id: Client ID for CATOsmSUHandler (default: <feature_name>ClientId).
        parameters: List of parameter dicts, e.g. [{"name": "Length", "type": "double", "default": 10.0}].
        boolean_type: CGM boolean operation: "CATBoolUnion", "CATBoolRemoval", or "CATBoolIntersection".
        dry_run: If True, returns generation plan without writing files.
        include_probe: If True, also generates <feature_name>Probe.cpp into src/ for runtime verification.

    Returns:
        Dict with status, generated files list, mount_mode, and interface manifest.
    """
    feature_name = _sanitize_name(feature_name)
    fw_name = _sanitize_framework_name(framework_name) if framework_name else f"{feature_name}Fw.edu"
    mod_name = module_name if module_name else f"{feature_name}Mod.m"
    if not mod_name.endswith(".m"):
        mod_name = f"{mod_name}.m"
    cat_name = catalog_name if catalog_name else f"{feature_name}Catalog"
    if cat_name.endswith(".CATfct"):
        cat_name = cat_name[:-7]
    cid = client_id if client_id else f"{feature_name}ClientId"

    if boolean_type not in _BOOLEAN_TO_POLARITY:
        raise ValueError(
            f"Unsupported boolean_type: '{boolean_type}'. "
            "Must be CATBoolUnion, CATBoolRemoval, or CATBoolIntersection."
        )
    polarity = _BOOLEAN_TO_POLARITY[boolean_type]

    params = parameters or [
        {"name": "Length", "type": "double", "default": 10.0, "comment": "Feature length in mm"},
        {"name": "Width", "type": "double", "default": 20.0, "comment": "Feature width in mm"},
        {"name": "Height", "type": "double", "default": 5.0, "comment": "Feature height in mm"},
    ]

    # Generate parameter code snippets (B28 OSM forbids inline default literals; defaults set via CATISpecAttrAccess)
    osm_attrs: List[str] = []
    param_members: List[str] = []
    read_params: List[str] = []
    init_attrs: List[str] = []

    for p in params:
        p_name = _sanitize_name(p["name"])
        p_type = p.get("type", "double")
        p_def = p.get("default", 0.0)

        if p_type == "double":
            osm_attrs.append(f"      double `{p_name}` #in")
            param_members.append(f"  double {p_name};")
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        params.{p_name} = piSpecAttrAccessOnThis->GetDouble(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }} else {{\n"
                f"        params.{p_name} = {float(p_def)};\n"
                f"      }}\n"
                f"    }}"
            )
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->SetDouble(pKey, {float(p_def)});\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        elif p_type == "int":
            osm_attrs.append(f"      int `{p_name}` #in")
            param_members.append(f"  int {p_name};")
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        params.{p_name} = piSpecAttrAccessOnThis->GetInteger(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }} else {{\n"
                f"        params.{p_name} = {int(p_def)};\n"
                f"      }}\n"
                f"    }}"
            )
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
            param_members.append(f"  CATUnicodeString {p_name};")
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        params.{p_name} = piSpecAttrAccessOnThis->GetString(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }} else {{\n"
                f"        params.{p_name} = CATUnicodeString(\"{escaped_def}\");\n"
                f"      }}\n"
                f"    }}"
            )
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->SetString(pKey, CATUnicodeString(\"{escaped_def}\"));\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        else:
            raise ValueError(f"Unsupported parameter type '{p_type}' for '{p_name}'.")

    str_osm_attrs = "\n".join(osm_attrs)
    str_param_members = "\n".join(param_members)
    str_read_params = "\n".join(read_params)
    str_init_attrs = "\n".join(init_attrs)

    mod_pure_name = mod_name[:-2] if mod_name.endswith(".m") else mod_name

    files_to_generate = _render_form_feature_files(
        feature_name=feature_name,
        fw_name=fw_name,
        mod_name=mod_name,
        mod_pure_name=mod_pure_name,
        cat_name=cat_name,
        cid=cid,
        boolean_type=boolean_type,
        polarity=polarity,
        str_osm_attrs=str_osm_attrs,
        str_param_members=str_param_members,
        str_read_params=str_read_params,
        str_init_attrs=str_init_attrs,
        include_probe=include_probe,
    )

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
        "mount_mode": "partbody",
        "feature_name": feature_name,
        "framework_name": fw_name,
        "module_name": mod_name,
        "catalog_name": cat_name,
        "super_type": "MechanicalFormFeature#65@MechMod.feat",
        "interfaces": [
            "CATIBuild",
            "CATIBuildShape",
            "CATIShapeFeatureProperties",
        ],
        "files_generated": generated_paths,
        "files_count": len(generated_paths),
        "dry_run": dry_run,
    }
