# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""Renders the Host module of a future A/B package.

The Host orchestrates creation through public CAA APIs only. It does not
call, include, or link the A or B implementation modules. Every file is
rendered from the ``package_host`` templates, which follow the compiled
``HostLinkProbe`` and the loaded ``HostLoadProbe``. Nothing here writes a
workspace, compiles, or registers ``mount_mode="package"``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

# Ensure skills/ directory is in sys.path for robust standalone invocation
_SKILLS_DIR = Path(__file__).resolve().parent
if str(_SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(_SKILLS_DIR))

from generator_common import escape_cpp_str, read_template  # noqa: E402

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "package_host"

# LINK_WITH baseline compiled in HostLinkProbe. Do not extend it by recall.
HOST_LINK_WITH: List[str] = [
    "JS0GROUP",
    "JS0FM",
    "CATApplicationFrame",
    "CATDialogEngine",
    "DI0PANV2",
    "CATObjectModelerBase",
    "CATObjectSpecsModeler",
    "CATMecModInterfaces",
    "KnowledgeItf",
    "CATVisualization",
    "CATViz",
]

# ObjectSpecsModelerUUID is a static library. Removed from the default template
# link line after R28 E3 + E4/C1~C3 ablation (0 bytes DLL delta, 11/11 checks
# passed without it). Integrity checks record it; they never fail on it.
HOST_UUID_STATIC_LIBRARY = "ObjectSpecsModelerUUID"

# Never valid in the Host link line: topology belongs to A, navigation to B,
# and implementation libraries are located through the dictionary at run time.
HOST_FORBIDDEN_LINK_LIBRARIES: List[str] = [
    "CATGeometricObjects",
    "CATTopologicalOperators",
    "CATTopologicalObjects",
    "CATGMModelInterfaces",
    "CATGMOperatorsInterfaces",
    "CATObjectModelerNavigator",
]

# Host IdentityCard prerequisites. The first nine are proven by the two
# probes. ObjectSpecsLegacy owns CATLISTV_CATISpecObject.h, which the C1
# counting code includes; A and B both already carry this prerequisite.
HOST_PREREQUISITES: List[str] = [
    "System",
    "ApplicationFrame",
    "Dialog",
    "DialogEngine",
    "ObjectModelerBase",
    "ObjectSpecsModeler",
    "MecModInterfaces",
    "Visualization",
    "VisualizationBase",
    "ObjectSpecsLegacy",
    "KnowledgeInterfaces",
]

HOST_PREREQUISITE_ACCESS = "Protected"

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MODULE_LINE = re.compile(r"^\s*MODULES\s*\+=\s*(\S+)\s*$", re.MULTILINE)
_BUILT_OBJECT = re.compile(r"^\s*BUILT_OBJECT_TYPE\s*=\s*SHARED LIBRARY\s*$", re.MULTILINE)
_LINK_TOKEN = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")


def _read_template(template_name: str) -> str:
    return read_template(TEMPLATE_DIR, template_name, "Package Host")


# ---------------------------------------------------------------------------
# CADE mode markers.
#
# R28 (verified on a real Part): CATIDescendants::Append refuses to hang a
# MechanicalElement-derived StartUp directly off the Part root. It returns
# S_OK, throws nothing, and leaves the child count unchanged. The same call
# succeeds one level down, under a MechanicalSet. B therefore hangs under a
# container, and every command that looks for B must search the Part subtree
# while never descending into the in-work PartBody.
#
# Each affected region in a template is written as
#
#     /*CADE:SET*/
#     <the original text, untouched>
#     /*CADE:ELEMENT*/
#     <the element-mode text>
#     /*CADE:END*/
#
# so tool_type="set" renders byte-identical sources and the four packages that
# already hold Framework E5 cannot regress. The C++ stays in the template where
# it can be reviewed and compiled; nothing is duplicated into Python strings.
# ---------------------------------------------------------------------------

_SET_MARK = "/*CADE:SET*/"
_ELEMENT_MARK = "/*CADE:ELEMENT*/"
_END_MARK = "/*CADE:END*/"

# Matches one whole marked region, including both branches. DOTALL because a
# region spans many lines; the branches are non-greedy so two adjacent regions
# cannot be swallowed into one.
_MODE_BLOCK = re.compile(
    r"/\*CADE:SET\*/\n(.*?)/\*CADE:ELEMENT\*/\n(.*?)/\*CADE:END\*/\n",
    re.DOTALL,
)


def _apply_mode_blocks(text: str, tool_type: str) -> str:
    """Collapse every CADE marker region to the branch ``tool_type`` selects.

    Raises when a marker is unbalanced or a region is empty on either side,
    because a silently dropped block would produce a Host that compiles but
    looks for B in the wrong place.
    """
    if tool_type not in ("set", "element"):
        raise ValueError(
            f"Invalid tool_type {tool_type!r}: must be either 'set' or 'element'."
        )

    def pick(match: "re.Match[str]") -> str:
        set_text = match.group(1)
        element_text = match.group(2)
        # An element-only addition legitimately has an empty set branch: the
        # template had no such code before. Only an empty element branch is a
        # defect, because it would silently drop element-mode code.
        if not element_text.strip():
            raise ValueError("CADE marker region has an empty element branch")
        return set_text if tool_type == "set" else element_text

    result = _MODE_BLOCK.sub(pick, text)

    leftovers = [m for m in (_SET_MARK, _ELEMENT_MARK, _END_MARK) if m in result]
    if leftovers:
        raise ValueError(
            "Unbalanced CADE mode markers left in rendered text: "
            + ", ".join(leftovers)
        )
    return result


def _escape_cpp_str(val: Any) -> str:
    return escape_cpp_str(val)


def _require_identifier(value: str, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.match(value):
        raise ValueError(f"Invalid package Host {label} {value!r}: must be a C++ identifier.")
    return value


def render_host_module_files(
    package_name: str,
    *,
    framework_name: Optional[str] = None,
    a_startup: Optional[str] = None,
    a_catalog: Optional[str] = None,
    a_client_id: Optional[str] = None,
    b_startup: Optional[str] = None,
    b_catalog: Optional[str] = None,
    b_client_id: Optional[str] = None,
    tool_type: str = "set",
) -> Dict[str, Any]:
    """Render the Host module and the Framework-level files it owns.

    Naming is fixed by the frozen design so the command header identifier,
    the dictionary library, and the module directory cannot drift apart.

    ``a_*`` / ``b_*`` must be the same StartUp, catalog, and client id that
    the A and B modules render. They are substituted into the two
    ``CATOsmSUHandler`` call sites as string literals, which is how
    ``build.compile_osm_catalogs`` recovers each catalog's client id.

    ``tool_type`` decides where B hangs. ``set`` mounts B at the Part root.
    ``element`` cannot: R28 ``CATIDescendants::Append`` silently refuses a
    MechanicalElement StartUp at the Part root, so the Host creates B's own
    ``MechanicalSet`` container first and appends B under it.
    """
    pkg = _require_identifier(package_name, "package name")
    fw = framework_name if framework_name else f"{pkg}Fw.edu"
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*(\.edu)?$", fw):
        raise ValueError(f"Invalid framework name {fw!r}.")
    fw = fw if fw.endswith(".edu") else f"{fw}.edu"

    if tool_type not in ("set", "element"):
        raise ValueError(
            f"Invalid tool_type {tool_type!r}: must be either 'set' or 'element'."
        )

    a_startup = _require_identifier(a_startup or f"{pkg}AFeature", "A StartUp")
    b_startup = _require_identifier(b_startup or f"{pkg}BTool", "B StartUp")
    a_catalog = _require_identifier(a_catalog or f"{pkg}ACatalog", "A catalog")
    b_catalog = _require_identifier(b_catalog or f"{pkg}BCatalog", "B catalog")
    a_client_id = _require_identifier(a_client_id or f"{pkg}AClientId", "A client id")
    b_client_id = _require_identifier(b_client_id or f"{pkg}BClientId", "B client id")

    # Same name the B module's own create command uses for its container, so the
    # Host and B cannot disagree about which StartUp holds the element.
    b_container = f"{b_startup}Set" if tool_type == "element" else ""

    for label, left, right in (
        ("StartUp", a_startup, b_startup),
        ("catalog", a_catalog, b_catalog),
        ("client id", a_client_id, b_client_id),
    ):
        if left == right:
            raise ValueError(f"A and B must not share the {label} {left!r}.")

    host_module = f"{pkg}HostMod"
    host_addin = f"{pkg}HostAddin"
    create_cmd = f"{pkg}CreateCmd"
    observe_cmd = f"{pkg}ObserveCmd"
    inspect_cmd = f"{pkg}InspectCmd"
    modify_cmd = f"{pkg}ModifyCmd"
    delete_cmd = f"{pkg}DeleteCmd"
    evidence_h = f"{pkg}Evidence"
    header_identifier = f"{host_module}.{create_cmd}"
    observe_header_identifier = f"{host_module}.{observe_cmd}"
    inspect_header_identifier = f"{host_module}.{inspect_cmd}"
    modify_header_identifier = f"{host_module}.{modify_cmd}"
    delete_header_identifier = f"{host_module}.{delete_cmd}"

    substitutions = {
        "{{PKG}}": pkg,
        "{{FW_NAME}}": fw,
        "{{A_STARTUP}}": _escape_cpp_str(a_startup),
        "{{A_CATALOG}}": _escape_cpp_str(a_catalog),
        "{{A_CLIENT_ID}}": _escape_cpp_str(a_client_id),
        "{{B_STARTUP}}": _escape_cpp_str(b_startup),
        "{{B_CATALOG}}": _escape_cpp_str(b_catalog),
        "{{B_CLIENT_ID}}": _escape_cpp_str(b_client_id),
        "{{B_CONTAINER_STARTUP}}": _escape_cpp_str(b_container),
    }

    def render(template_name: str) -> str:
        text = _apply_mode_blocks(_read_template(template_name), tool_type)
        for key, value in substitutions.items():
            text = text.replace(key, value)
        return text

    files: Dict[str, str] = {
        f"{fw}/Imakefile.mk": _render_framework_imakefile(pkg),
        f"{fw}/{host_module}.m/Imakefile.mk": render("PackageHostImakefile.mk.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{host_addin}.h": render("PackageHostAddin.h.tpl"),
        f"{fw}/{host_module}.m/src/{host_addin}.cpp": render("PackageHostAddin.cpp.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{evidence_h}.h": render("PackageEvidence.h.tpl"),
        f"{fw}/{host_module}.m/src/{evidence_h}.cpp": render("PackageEvidence.cpp.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{create_cmd}.h": render("PackageCreateCmd.h.tpl"),
        f"{fw}/{host_module}.m/src/{create_cmd}.cpp": render("PackageCreateCmd.cpp.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{observe_cmd}.h": render("PackageObserveCmd.h.tpl"),
        f"{fw}/{host_module}.m/src/{observe_cmd}.cpp": render("PackageObserveCmd.cpp.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{inspect_cmd}.h": render("PackageInspectCmd.h.tpl"),
        f"{fw}/{host_module}.m/src/{inspect_cmd}.cpp": render("PackageInspectCmd.cpp.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{modify_cmd}.h": render("PackageModifyCmd.h.tpl"),
        f"{fw}/{host_module}.m/src/{modify_cmd}.cpp": render("PackageModifyCmd.cpp.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{delete_cmd}.h": render("PackageDeleteCmd.h.tpl"),
        f"{fw}/{host_module}.m/src/{delete_cmd}.cpp": render("PackageDeleteCmd.cpp.tpl"),
        f"{fw}/CNext/resources/msgcatalog/{fw}.CATNls": render("PackageHost.CATNls.tpl"),
    }

    return {
        "files": files,
        "package_name": pkg,
        "framework_name": fw,
        "host_module": host_module,
        "host_addin": host_addin,
        "create_cmd": create_cmd,
        "observe_cmd": observe_cmd,
        "inspect_cmd": inspect_cmd,
        "modify_cmd": modify_cmd,
        "delete_cmd": delete_cmd,
        "evidence_h": evidence_h,
        "header_identifier": header_identifier,
        "observe_header_identifier": observe_header_identifier,
        "inspect_header_identifier": inspect_header_identifier,
        "modify_header_identifier": modify_header_identifier,
        "delete_header_identifier": delete_header_identifier,
        "start_command": f'StartCommand "{header_identifier}"',
        "observe_start_command": f'StartCommand "{observe_header_identifier}"',
        "inspect_start_command": f'StartCommand "{inspect_header_identifier}"',
        "modify_start_command": f'StartCommand "{modify_header_identifier}"',
        "delete_start_command": f'StartCommand "{delete_header_identifier}"',
        # How many dictionary records the Host contributes. A command header
        # is not a CAA implementation object, so adding the observer does not
        # change this number.
        "dico_record_count": 1,
        "framework_modules": [f"{pkg}AMod", f"{pkg}BMod", host_module],
        "dico_record": {
            "late_type": host_addin,
            "interface": "CATIAfrGeneralWksAddin",
            "library": f"lib{host_module}",
            "role": "Host",
        },
        "identity_card_prerequisites": [
            {"name": name, "access": HOST_PREREQUISITE_ACCESS, "owner": "Host"}
            for name in HOST_PREREQUISITES
        ],
        "identity_card_text": _render_identity_card(HOST_PREREQUISITES),
        "link_with": list(HOST_LINK_WITH),
        "uuid_static_library_present": HOST_UUID_STATIC_LIBRARY in HOST_LINK_WITH,
        "nls_zh_gbk_required": True,
        "a_startup": a_startup,
        "b_startup": b_startup,
        "a_catalog_file": f"{a_catalog}.CATfct",
        "b_catalog_file": f"{b_catalog}.CATfct",
        "a_client_id": a_client_id,
        "b_client_id": b_client_id,
        "tool_type": tool_type,
        # Empty for "set": B mounts at the Part root and needs no container.
        "b_container_startup": b_container,
    }


def _render_framework_imakefile(package_name: str) -> str:
    pkg = _require_identifier(package_name, "package name")
    lines = [
        "# COPYRIGHT DASSAULT SYSTEMES / CADE 2026",
        "#",
        f"# Framework Imakefile.mk for the {pkg} package.",
        "# Three independent modules in one framework.",
        "#",
        "",
        f"MODULES += {pkg}AMod",
        f"MODULES += {pkg}BMod",
        f"MODULES += {pkg}HostMod",
        "",
    ]
    return "\n".join(lines)


def _render_identity_card(prerequisites: List[str]) -> str:
    lines = [
        '<?xml version="1.0" encoding="iso-8859-1"?>',
        '<eduFramework xmlns="http://www.3ds.ic"',
        '              xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
        '              xsi:schemaLocation="http://www.3ds.ic ICModel.xsd">',
    ]
    for name in prerequisites:
        lines.append(f'  <prerequisite name="{name}" access="{HOST_PREREQUISITE_ACCESS}"/>')
    lines.append("</eduFramework>")
    lines.append("")
    return "\n".join(lines)


def parse_link_with(imakefile_text: str) -> List[str]:
    """Return link libraries named in ``LINK_WITH`` / ``WIZARD_LINK_MODULES``.

    Handles the two layouts CADE renders: ``LINK_WITH = $(VAR) \\`` followed by
    ``VAR = \\`` with one library per continuation line, or a flat list. Make
    variables (``$(...)``) and comments are dropped.
    """
    libraries: List[str] = []
    collecting = False
    for raw in imakefile_text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "=" in line and line.split("=", 1)[0].strip().isidentifier():
            lhs, rhs = line.split("=", 1)
            collecting = lhs.strip() in ("LINK_WITH", "WIZARD_LINK_MODULES")
            line = rhs.strip()
        if not collecting:
            continue
        continued = line.endswith("\\")
        line = line[:-1].strip() if continued else line
        for token in line.split():
            if token.startswith("$(") or not _LINK_TOKEN.match(token):
                continue
            if token not in libraries:
                libraries.append(token)
    return libraries


def check_host_integrity(
    files: Mapping[str, str],
    host: Mapping[str, Any],
    *,
    a_module: str,
    b_module: str,
    dico_record_count: int,
    expected_a_records: int = 3,
    expected_b_records: int = 1,
    supported_mount_modes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Pre-compile integrity checks from the frozen design, section 7.3.

    A failure raises ``ValueError`` and names the check. These checks prove
    file completeness only. They do not prove that CATIA loads the package,
    that a StartUp instantiates, or that Framework E5 holds.
    """
    checks: Dict[str, str] = {}

    framework_name = host["framework_name"]
    host_module = host["host_module"]
    a_pure = a_module[:-2] if a_module.endswith(".m") else a_module
    b_pure = b_module[:-2] if b_module.endswith(".m") else b_module

    # 1. Three modules, each with its own SHARED LIBRARY Imakefile.
    module_imakefiles = {
        "A": f"{framework_name}/{a_module}/Imakefile.mk",
        "B": f"{framework_name}/{b_module}/Imakefile.mk",
        "Host": f"{framework_name}/{host_module}.m/Imakefile.mk",
    }
    for role, rel_path in module_imakefiles.items():
        content = files.get(rel_path)
        if content is None:
            raise ValueError(f"integrity: {role} module has no Imakefile at {rel_path}")
        if not _BUILT_OBJECT.search(content):
            raise ValueError(f"integrity: {rel_path} is not BUILT_OBJECT_TYPE=SHARED LIBRARY")
    checks["three_modules_shared_library"] = "PASS"

    # 2. Framework registration: exactly three MODULES lines matching directories.
    fw_imakefile = files.get(f"{framework_name}/Imakefile.mk")
    if fw_imakefile is None:
        raise ValueError(f"integrity: {framework_name}/Imakefile.mk is missing")
    declared = _MODULE_LINE.findall(fw_imakefile)
    expected = host["framework_modules"]
    if declared != expected:
        raise ValueError(
            f"integrity: framework registers {declared!r}, expected exactly {expected!r}"
        )
    checks["framework_registration"] = "PASS"

    # 3. Host launch files agree on one identifier per command.
    addin_cpp = files[f"{framework_name}/{host_module}.m/src/{host['host_addin']}.cpp"]
    header_identifier = host["header_identifier"]
    if f'MacDeclareHeader({host["create_cmd"]}Hdr);' not in addin_cpp:
        raise ValueError("integrity: Addin source has no MacDeclareHeader for the Host command")
    if f'"{header_identifier}"' not in addin_cpp:
        raise ValueError(
            f"integrity: Addin does not register header identifier {header_identifier}"
        )
    cmd_h = files[f"{framework_name}/{host_module}.m/LocalInterfaces/{host['create_cmd']}.h"]
    if "public CATStateCommand" not in cmd_h:
        raise ValueError("integrity: Host command does not derive CATStateCommand")

    # 3b. The observer must be registered the same way, and must not be able
    # to change the document. Its header identifier is the only string the
    # macro may pass to StartCommand for C2.
    observe_cmd = host["observe_cmd"]
    observe_identifier = host["observe_header_identifier"]
    if f'MacDeclareHeader({observe_cmd}Hdr);' not in addin_cpp:
        raise ValueError("integrity: Addin source has no MacDeclareHeader for the observer")
    if f'"{observe_identifier}"' not in addin_cpp:
        raise ValueError(
            f"integrity: Addin does not register observer header {observe_identifier}"
        )
    obs_h = files[f"{framework_name}/{host_module}.m/LocalInterfaces/{observe_cmd}.h"]
    if "public CATStateCommand" not in obs_h:
        raise ValueError("integrity: observer command does not derive CATStateCommand")
    obs_cpp = files[f"{framework_name}/{host_module}.m/src/{observe_cmd}.cpp"]
    for forbidden in (
        "Save(", "SaveAs", "CATDocumentServices", "->Update()",
        "Instanciate", "InsertInProceduralView", "->Append(", "->remove()",
    ):
        if forbidden in obs_cpp:
            raise ValueError(
                f"integrity: observer must be read-only but contains {forbidden}"
            )
    for required in ("GetDirectChildren", "FatherIs", "StorageName()", "ProcessId()"):
        if required not in obs_cpp:
            raise ValueError(f"integrity: observer does not report {required}")
    # FatherIs lives in the shared header; when it stops reading the father,
    # the parent assertions below become meaningless.
    evidence_h_path = f"{framework_name}/{host_module}.m/LocalInterfaces/{host['evidence_h']}.h"
    evidence_h = files.get(evidence_h_path)
    if evidence_h is None:
        raise ValueError(f"integrity: shared evidence header missing at {evidence_h_path}")
    if "GetFather()" not in evidence_h:
        raise ValueError("integrity: shared evidence header does not read GetFather()")
    # The process identity must be defined once. An inline definition in the
    # header would give every translation unit its own static, so two
    # commands in one process would report different identities.
    evidence_cpp_path = f"{framework_name}/{host_module}.m/src/{host['evidence_h']}.cpp"
    evidence_cpp = files.get(evidence_cpp_path)
    if evidence_cpp is None:
        raise ValueError(
            f"integrity: shared evidence implementation missing at {evidence_cpp_path}"
        )
    if "SessionId()" in evidence_h and "inline const char* SessionId" in evidence_h:
        raise ValueError(
            "integrity: SessionId must not be inline in the header "
            "(each translation unit would get its own static)"
        )
    for required in ("ProcessId()", "SessionId()", "GetCurrentProcessId()"):
        if required not in evidence_cpp:
            raise ValueError(
                f"integrity: process identity implementation is missing {required}"
            )
    # The two StartCommand strings the macro needs must both exist.
    if host["observe_start_command"] == host["start_command"]:
        raise ValueError("integrity: create and observe commands share one header identifier")

    # 3c. The three C3 commands. Each is registered, derives CATStateCommand,
    # and stays inside its own job: inspect reads, modify changes one object,
    # delete removes one object. None of them writes a verdict.
    for role, cmd_key, ident_key in (
        ("inspect", "inspect_cmd", "inspect_header_identifier"),
        ("modify", "modify_cmd", "modify_header_identifier"),
        ("delete", "delete_cmd", "delete_header_identifier"),
    ):
        cmd = host[cmd_key]
        identifier = host[ident_key]
        if f'MacDeclareHeader({cmd}Hdr);' not in addin_cpp:
            raise ValueError(f"integrity: Addin has no MacDeclareHeader for {role}")
        if f'"{identifier}"' not in addin_cpp:
            raise ValueError(f"integrity: Addin does not register {role} header {identifier}")
        cmd_header = files[f"{framework_name}/{host_module}.m/LocalInterfaces/{cmd}.h"]
        if "public CATStateCommand" not in cmd_header:
            raise ValueError(f"integrity: {role} command does not derive CATStateCommand")

    inspect_cpp = files[f"{framework_name}/{host_module}.m/src/{host['inspect_cmd']}.cpp"]
    for forbidden in (
        "Save(", "SaveAs", "CATDocumentServices", "->Update()",
        "Instanciate", "InsertInProceduralView", "->Append(",
        "SetDouble", "SetInteger", "RemoveChild", "->remove()",
    ):
        if forbidden in inspect_cpp:
            raise ValueError(f"integrity: inspect must be read-only but contains {forbidden}")
    for required in ("CATPathElement", "CurrentElement()", "FindElement(", "GetType()"):
        if required not in inspect_cpp:
            raise ValueError(f"integrity: inspect does not report {required}")
    if '"PASS"' in inspect_cpp or '"FAIL"' in inspect_cpp:
        raise ValueError("integrity: inspect writes a verdict; that belongs to the evaluator")

    # modify changes exactly one attribute kind per run and never removes.
    modify_cpp = files[f"{framework_name}/{host_module}.m/src/{host['modify_cmd']}.cpp"]
    for forbidden in ("RemoveChild", "->remove()", "Save(", "SaveAs", "Instanciate"):
        if forbidden in modify_cpp:
            raise ValueError(f"integrity: modify must not contain {forbidden}")
    for required in ("SetDouble", "GetDouble", "SetInteger", "GetInteger", "CADE_C3_MODIFY_TARGET"):
        if required not in modify_cpp:
            raise ValueError(f"integrity: modify is missing {required}")

    # delete removes through RemoveChild and re-counts; it never saves.
    delete_cpp = files[f"{framework_name}/{host_module}.m/src/{host['delete_cmd']}.cpp"]
    for forbidden in ("Save(", "SaveAs", "Instanciate", "SetDouble", "SetInteger"):
        if forbidden in delete_cpp:
            raise ValueError(f"integrity: delete must not contain {forbidden}")
    for required in ("RemoveChild", "CADE_C3_DELETE_TARGET", "before_a", "after_a"):
        if required not in delete_cpp:
            raise ValueError(f"integrity: delete is missing {required}")

    checks["host_launch_files"] = "PASS"
    checks["host_observer_read_only"] = "PASS"
    checks["host_c3_commands"] = "PASS"

    # 4. Host link isolation.
    host_libraries = parse_link_with(files[module_imakefiles["Host"]])
    banned_found = [lib for lib in HOST_FORBIDDEN_LINK_LIBRARIES if lib in host_libraries]
    implementation_found = [
        lib for lib in host_libraries if lib in (f"lib{a_pure}", f"lib{b_pure}")
    ]
    if banned_found or implementation_found:
        raise ValueError(
            "integrity: Host links forbidden libraries "
            f"{banned_found + implementation_found}"
        )
    checks["host_link_isolation"] = "PASS"

    # 5. UUID static library is recorded, never a failure.
    checks["uuid_static_library_present"] = (
        "PRESENT" if host["uuid_static_library_present"] else "ABSENT"
    )

    # 6. Dictionary record count matches what A and B declare plus the single
    # Host Addin record. A command header is not a CAA implementation object,
    # so the observer adds no record.
    #
    # The expected total is derived from the A and B dictionaries instead of a
    # frozen literal: adding an interface to the Mode A template (for example
    # CATIParmPublisher and CATIEdit) legitimately changes the A record count,
    # and a hard-coded number would turn that into a false integrity failure.
    expected_dico_records = expected_a_records + expected_b_records + 1
    if dico_record_count != expected_dico_records:
        raise ValueError(
            f"integrity: dictionary has {dico_record_count} records, "
            f"expected {expected_dico_records} "
            f"(A={expected_a_records}, B={expected_b_records}, Host=1)"
        )
    checks["dico_records"] = "PASS"

    # 7. Legacy routes stay registered. package may be appended, never substituted.
    if supported_mount_modes is not None:
        allowed = (("partbody", "part"), ("partbody", "part", "package"))
        if tuple(supported_mount_modes) not in allowed:
            raise ValueError(
                "integrity: SUPPORTED_MOUNT_MODES must be ('partbody', 'part') "
                "or ('partbody', 'part', 'package'); "
                f"got {tuple(supported_mount_modes)!r}"
            )
        checks["legacy_routes"] = "PASS"
    else:
        checks["legacy_routes"] = "NOT_EVALUATED"

    return {
        "ok": True,
        "checks": checks,
        "host_link_with": host_libraries,
        "proves_runtime": False,
    }
