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
import sys
from typing import Any, Dict, List, Optional

# Ensure skills/ directory is in sys.path for robust standalone invocation
_SKILLS_DIR = Path(__file__).resolve().parent
if str(_SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(_SKILLS_DIR))

from generator_common import (  # noqa: E402
    bare_framework_name as _bare_framework_name,
    escape_cpp_str,
    read_template,
    require_framework_name,
    require_identifier,
)


TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "form_feature"

_BOOLEAN_TO_POLARITY = {
    "CATBoolUnion": "EltAdd",
    "CATBoolRemoval": "EltRemove",
    "CATBoolIntersection": "EltIntersect",
}


def _read_template(template_name: str) -> str:
    return read_template(TEMPLATE_DIR, template_name, "Form feature")


def _sanitize_name(name: str) -> str:
    return require_identifier(name, "feature name")


def _sanitize_framework_name(name: str) -> str:
    return require_framework_name(name)


def _escape_cpp_str(val: Any) -> str:
    return escape_cpp_str(val)


def _build_parameter_code(params: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Turn a parameter list into the code fragments every template needs.

    Single source of truth for parameter handling. Both the public generator
    and the package orchestration path call this, so the two can never drift.

    Each parameter may set ``panel_visible`` (default True):

    * True  - the catalog declares ``specobject`` and the value is a real
      CATICkeParm created through CATICkeParmFactory, so the CATIA parameter
      panel and F(x) can edit it. Reads go through
      GetSpecObject -> CATICkeParm -> Value()->AsXxx().
    * False - the catalog declares the native OSM type (double / int / string)
      and the value is read and written with GetXxx / SetXxx. Cheaper, but the
      parameter panel will not show it.

    ``#in`` is emitted in both cases: it controls update propagation, not panel
    visibility. With ``#out`` a value change does not mark the host feature for
    update and CATIBuild::Build is never dispatched.
    """
    osm_attrs: List[str] = []
    param_members: List[str] = []
    read_params: List[str] = []
    init_attrs: List[str] = []
    apply_edit_attrs: List[str] = []
    parm_attr_entries: List[str] = []
    edit_param_members: List[str] = []
    edit_param_init: List[str] = []

    for p in params:
        p_name = _sanitize_name(p["name"])
        p_type = p.get("type", "double")
        p_def = p.get("default", 0.0)
        panel_visible = bool(p.get("panel_visible", True))

        if p_type not in ("double", "int", "string"):
            raise ValueError(f"Unsupported parameter type '{p_type}' for '{p_name}'.")

        # C++ type of the parameter, in the Algorithm struct and in the command.
        if p_type == "double":
            cpp_type = "double"
            fallback = f"{float(p_def)}"
        elif p_type == "int":
            cpp_type = "int"
            fallback = f"{int(p_def)}"
        else:
            cpp_type = "CATUnicodeString"
            fallback = f'CATUnicodeString("{_escape_cpp_str(p_def)}")'

        param_members.append(f"  {cpp_type} {p_name};")
        # Edit-mode working copy. Populated from the feature when the command
        # starts in edit mode, modified by the editing UI, then written back.
        edit_param_members.append(f"  {cpp_type} m_{p_name};")

        # ----------------------------------------------------------------
        # Catalog declaration
        # ----------------------------------------------------------------
        if panel_visible:
            osm_attrs.append(f"      specobject `{p_name}` #in")
            parm_attr_entries.append(f'    "{p_name}",')
        else:
            osm_attrs.append(f"      {p_type} `{p_name}` #in")

        # ----------------------------------------------------------------
        # Read (BuildShape)
        #
        # GetInteger / GetDouble / GetString on a specobject attribute throws
        # or returns garbage, so a panel-visible attribute is always read
        # through GetSpecObject -> CATICkeParm -> Value()->AsXxx().
        #
        # Unit note: CATICkeInst::AsReal() returns SI units (metres) while the
        # Algorithm parameters are authored in millimetres, hence * 1000.0.
        # CATICkeInst exposes AsInteger / AsReal / AsString only; there is no
        # AsDouble and no GetString on that interface.
        # ----------------------------------------------------------------
        if not panel_visible:
            native_get = {"double": "GetDouble", "int": "GetInteger", "string": "GetString"}[p_type]
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        params.{p_name} = piSpecAttrAccessOnThis->{native_get}(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }} else {{\n"
                f"        params.{p_name} = {fallback};\n"
                f"      }}\n"
                f"    }}"
            )
        else:
            as_expr = {
                "double": "spVal->AsReal() * 1000.0",
                "int": "spVal->AsInteger()",
                "string": "spVal->AsString()",
            }[p_type]
            read_params.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piSpecAttrAccessOnThis->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        CATISpecObject_var spSpec = piSpecAttrAccessOnThis->GetSpecObject(pKey);\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"        CATICkeParm_var spParm = spSpec;\n"
                f"        if (NULL_var != spParm) {{\n"
                f"          CATICkeInst_var spVal = spParm->Value();\n"
                f"          if (NULL_var != spVal) {{\n"
                f"            params.{p_name} = {as_expr};\n"
                f"          }} else {{\n"
                f"            params.{p_name} = {fallback};\n"
                f"          }}\n"
                f"        }} else {{\n"
                f"          params.{p_name} = {fallback};\n"
                f"        }}\n"
                f"      }} else {{\n"
                f"        params.{p_name} = {fallback};\n"
                f"      }}\n"
                f"    }}"
            )

        # ----------------------------------------------------------------
        # Initial value on creation (CreateCmd)
        #
        # CATICkeParmFactory::CreateLength takes MKS (metres); the declared
        # default is authored in millimetres.
        # ----------------------------------------------------------------
        if not panel_visible:
            native_set = {"double": "SetDouble", "int": "SetInteger", "string": "SetString"}[p_type]
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        piAttrAccess->{native_set}(pKey, {fallback});\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )
        else:
            if p_type == "double":
                factory, value_expr = "CreateLength", f"{float(p_def)} / 1000.0"
            elif p_type == "int":
                factory, value_expr = "CreateInteger", f"{int(p_def)}"
            else:
                factory, value_expr = "CreateString", fallback
            init_attrs.append(
                f"    {{\n"
                f"      CATISpecAttrKey* pKey = piAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"      if (pKey) {{\n"
                f"        CATICkeParm_var spParm = spParmFactory->{factory}(CATUnicodeString(\"{p_name}\"), {value_expr});\n"
                f"        if (NULL_var != spParm) {{\n"
                f"          piAttrAccess->SetSpecObject(pKey, CATISpecObject_var(spParm));\n"
                f"        }}\n"
                f"        pKey->Release(); pKey = NULL;\n"
                f"      }}\n"
                f"    }}"
            )

        # ----------------------------------------------------------------
        # Edit mode: load the current value into the working copy
        # ----------------------------------------------------------------
        if not panel_visible:
            native_get = {"double": "GetDouble", "int": "GetInteger", "string": "GetString"}[p_type]
            edit_param_init.append(
                f"  {{\n"
                f"    CATISpecAttrKey* pKey = spEditAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"    if (pKey != NULL) {{\n"
                f"      m_{p_name} = spEditAttrAccess->{native_get}(pKey);\n"
                f"      pKey->Release(); pKey = NULL;\n"
                f"    }}\n"
                f"  }}"
            )
        else:
            as_expr = {
                "double": "spVal->AsReal() * 1000.0",
                "int": "spVal->AsInteger()",
                "string": "spVal->AsString()",
            }[p_type]
            edit_param_init.append(
                f"  {{\n"
                f"    CATISpecAttrKey* pKey = spEditAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"    if (pKey != NULL) {{\n"
                f"      CATISpecObject_var spSpec = spEditAttrAccess->GetSpecObject(pKey);\n"
                f"      pKey->Release(); pKey = NULL;\n"
                f"      CATICkeParm_var spParm = spSpec;\n"
                f"      if (NULL_var != spParm) {{\n"
                f"        CATICkeInst_var spVal = spParm->Value();\n"
                f"        if (NULL_var != spVal) m_{p_name} = {as_expr};\n"
                f"      }}\n"
                f"    }}\n"
                f"  }}"
            )

        # ----------------------------------------------------------------
        # Edit write-back (CreateCmd::ApplyEditToFeature)
        #
        # The value written is always the working copy m_<name>, never the
        # declared default: writing the default would reset a value the user
        # changed in the tree every time the feature is double-clicked.
        #
        # SetInteger / SetDouble on a specobject attribute throws. The throw is
        # swallowed by the enclosing CATTry, which aborts every following
        # assignment and the final Update(). Each write is therefore wrapped on
        # its own.
        # ----------------------------------------------------------------
        if not panel_visible:
            native_set = {"double": "SetDouble", "int": "SetInteger", "string": "SetString"}[p_type]
            apply_edit_attrs.append(
                f"  {{\n"
                f"    CATISpecAttrKey* pKey = spAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"    if (pKey != NULL) {{\n"
                f"      CATTry\n"
                f"      {{\n"
                f"        spAttrAccess->{native_set}(pKey, m_{p_name});\n"
                f"      }}\n"
                f"      CATCatch(CATError, err)\n"
                f"      {{\n"
                f"        if (err) ::Flush(err);\n"
                f"      }}\n"
                f"      CATEndTry\n"
                f"      pKey->Release(); pKey = NULL;\n"
                f"    }}\n"
                f"  }}"
            )
        else:
            # Valuate takes MKS for a length parameter; m_<name> is in mm.
            valuate_arg = f"m_{p_name} / 1000.0" if p_type == "double" else f"m_{p_name}"
            apply_edit_attrs.append(
                f"  {{\n"
                f"    CATISpecAttrKey* pKey = spAttrAccess->GetAttrKey(\"{p_name}\");\n"
                f"    if (pKey != NULL) {{\n"
                f"      CATISpecObject_var spSpec = spAttrAccess->GetSpecObject(pKey);\n"
                f"      CATICkeParm_var spParm = spSpec;\n"
                f"      if (NULL_var != spParm) {{\n"
                f"        CATTry\n"
                f"        {{\n"
                f"          spParm->Valuate({valuate_arg});\n"
                f"        }}\n"
                f"        CATCatch(CATError, err)\n"
                f"        {{\n"
                f"          if (err) ::Flush(err);\n"
                f"        }}\n"
                f"        CATEndTry\n"
                f"      }}\n"
                f"      pKey->Release(); pKey = NULL;\n"
                f"    }}\n"
                f"  }}"
            )

    return {
        "osm_attrs": osm_attrs,
        "param_members": param_members,
        "read_params": read_params,
        "init_attrs": init_attrs,
        "apply_edit_attrs": apply_edit_attrs,
        "parm_attr_entries": parm_attr_entries,
        "edit_param_members": edit_param_members,
        "edit_param_init": edit_param_init,
    }


def _default_parameters() -> List[Dict[str, Any]]:
    return [
        {"name": "Length", "type": "double", "default": 10.0, "comment": "Feature length in mm"},
        {"name": "Width", "type": "double", "default": 20.0, "comment": "Feature width in mm"},
        {"name": "Height", "type": "double", "default": 5.0, "comment": "Feature height in mm"},
    ]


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

    params = parameters or _default_parameters()
    code = _build_parameter_code(params)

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
        str_osm_attrs="\n".join(code["osm_attrs"]),
        str_param_members="\n".join(code["param_members"]),
        str_read_params="\n".join(code["read_params"]),
        str_init_attrs="\n".join(code["init_attrs"]),
        str_apply_edit_attrs="\n".join(code["apply_edit_attrs"]),
        str_parm_attr_entries="\n".join(code["parm_attr_entries"]),
        str_edit_param_members="\n".join(code["edit_param_members"]),
        str_load_edited_values="\n".join(code["edit_param_init"]),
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
            "CATIParmPublisher",
            "CATIEdit",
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
    str_apply_edit_attrs: str,
    str_parm_attr_entries: str,
    str_edit_param_members: str,
    str_load_edited_values: str,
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
    # The dictionary file is named after the framework WITHOUT the .edu suffix.
    # CNEXT does not resolve a `<name>.edu.dico` under CATDictionaryPath, so a
    # suffixed name silently disables every interface record in the file.
    # meta_model.Framework.dictionary_path() states the same rule.
    files_to_generate[
        f"{fw_name}/CNext/code/dictionary/{_bare_framework_name(fw_name)}.dico"
    ] = dico_content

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
    cmd_h = (
        cmd_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{CMD_EDIT_PARAM_MEMBERS}}", str_edit_param_members)
    )
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}CreateCmd.h"] = cmd_h

    cmd_cpp_tpl = _read_template("FormFeatureCreateCmd.cpp.tpl")
    cmd_cpp = (
        cmd_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{CATALOG_NAME}}", cat_name)
        .replace("{{CLIENT_ID}}", _escape_cpp_str(cid))
        .replace("{{CMD_INIT_FEATURE_ATTRS}}", str_init_attrs)
        .replace("{{CMD_APPLY_EDIT_ATTRS}}", str_apply_edit_attrs)
        .replace("{{CMD_LOAD_EDITED_VALUES}}", str_load_edited_values)
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}CreateCmd.cpp"] = cmd_cpp

    # ------------------------------------------------------------------------
    # CATIParmPublisher: makes the parameters visible in the parameter panel
    # and in F(x). Without it the panel stays empty even when every attribute
    # holds a valid CATICkeParm.
    # ------------------------------------------------------------------------
    pp_h_tpl = _read_template("FormFeatureParmPublisher.h.tpl")
    pp_h = pp_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}ParmPublisher.h"] = pp_h

    pp_cpp_tpl = _read_template("FormFeatureParmPublisher.cpp.tpl")
    pp_cpp = (
        pp_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
        .replace("{{PARM_ATTR_ENTRIES}}", str_parm_attr_entries)
    )
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}ParmPublisher.cpp"] = pp_cpp

    # ------------------------------------------------------------------------
    # CATIEdit: double-click on the tree node reopens the command in edit mode.
    # ------------------------------------------------------------------------
    edit_h_tpl = _read_template("FormFeatureEdit.h.tpl")
    edit_h = edit_h_tpl.replace("{{FEATURE_NAME}}", feature_name)
    files_to_generate[f"{fw_name}/{mod_name}/LocalInterfaces/{feature_name}Edit.h"] = edit_h

    edit_cpp_tpl = _read_template("FormFeatureEdit.cpp.tpl")
    edit_cpp = edit_cpp_tpl.replace("{{FEATURE_NAME}}", feature_name)
    files_to_generate[f"{fw_name}/{mod_name}/src/{feature_name}Edit.cpp"] = edit_cpp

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

    params = parameters or _default_parameters()

    # B28 OSM forbids inline default literals; defaults are applied through
    # CATISpecAttrAccess / CATICkeParmFactory.
    code = _build_parameter_code(params)

    str_osm_attrs = "\n".join(code["osm_attrs"])
    str_param_members = "\n".join(code["param_members"])
    str_read_params = "\n".join(code["read_params"])
    str_init_attrs = "\n".join(code["init_attrs"])
    str_apply_edit_attrs = "\n".join(code["apply_edit_attrs"])
    str_parm_attr_entries = "\n".join(code["parm_attr_entries"])
    str_edit_param_members = "\n".join(code["edit_param_members"])
    str_load_edited_values = "\n".join(code["edit_param_init"])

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
        str_apply_edit_attrs=str_apply_edit_attrs,
        str_parm_attr_entries=str_parm_attr_entries,
        str_edit_param_members=str_edit_param_members,
        str_load_edited_values=str_load_edited_values,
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
            "CATIParmPublisher",
            "CATIEdit",
        ],
        "files_generated": generated_paths,
        "files_count": len(generated_paths),
        "dry_run": dry_run,
    }
