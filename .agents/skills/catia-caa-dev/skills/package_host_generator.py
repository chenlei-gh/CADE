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
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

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
    "ObjectSpecsModelerUUID",
    "CATMecModInterfaces",
    "CATVisualization",
    "CATViz",
]

# ObjectSpecsModelerUUID is a static library. Its presence on the link line
# does not prove that any of its objects were pulled in. Integrity checks
# record it; they never fail on it.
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
]

HOST_PREREQUISITE_ACCESS = "Protected"

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MODULE_LINE = re.compile(r"^\s*MODULES\s*\+=\s*(\S+)\s*$", re.MULTILINE)
_BUILT_OBJECT = re.compile(r"^\s*BUILT_OBJECT_TYPE\s*=\s*SHARED LIBRARY\s*$", re.MULTILINE)
_LINK_TOKEN = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*$")


def _read_template(template_name: str) -> str:
    tpl_path = TEMPLATE_DIR / template_name
    if not tpl_path.is_file():
        raise FileNotFoundError(f"Package Host template not found: {tpl_path}")
    return tpl_path.read_text(encoding="utf-8")


def _escape_cpp_str(val: Any) -> str:
    return str(val).replace("\\", "\\\\").replace('"', '\\"')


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
) -> Dict[str, Any]:
    """Render the Host module and the Framework-level files it owns.

    Naming is fixed by the frozen design so the command header identifier,
    the dictionary library, and the module directory cannot drift apart.

    ``a_*`` / ``b_*`` must be the same StartUp, catalog, and client id that
    the A and B modules render. They are substituted into the two
    ``CATOsmSUHandler`` call sites as string literals, which is how
    ``build.compile_osm_catalogs`` recovers each catalog's client id.
    """
    pkg = _require_identifier(package_name, "package name")
    fw = framework_name if framework_name else f"{pkg}Fw.edu"
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*(\.edu)?$", fw):
        raise ValueError(f"Invalid framework name {fw!r}.")
    fw = fw if fw.endswith(".edu") else f"{fw}.edu"

    a_startup = _require_identifier(a_startup or f"{pkg}AFeature", "A StartUp")
    b_startup = _require_identifier(b_startup or f"{pkg}BTool", "B StartUp")
    a_catalog = _require_identifier(a_catalog or f"{pkg}ACatalog", "A catalog")
    b_catalog = _require_identifier(b_catalog or f"{pkg}BCatalog", "B catalog")
    a_client_id = _require_identifier(a_client_id or f"{pkg}AClientId", "A client id")
    b_client_id = _require_identifier(b_client_id or f"{pkg}BClientId", "B client id")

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
    header_identifier = f"{host_module}.{create_cmd}"

    substitutions = {
        "{{PKG}}": pkg,
        "{{FW_NAME}}": fw,
        "{{A_STARTUP}}": _escape_cpp_str(a_startup),
        "{{A_CATALOG}}": _escape_cpp_str(a_catalog),
        "{{A_CLIENT_ID}}": _escape_cpp_str(a_client_id),
        "{{B_STARTUP}}": _escape_cpp_str(b_startup),
        "{{B_CATALOG}}": _escape_cpp_str(b_catalog),
        "{{B_CLIENT_ID}}": _escape_cpp_str(b_client_id),
    }

    def render(template_name: str) -> str:
        text = _read_template(template_name)
        for key, value in substitutions.items():
            text = text.replace(key, value)
        return text

    files: Dict[str, str] = {
        f"{fw}/Imakefile.mk": _render_framework_imakefile(pkg),
        f"{fw}/{host_module}.m/Imakefile.mk": render("PackageHostImakefile.mk.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{host_addin}.h": render("PackageHostAddin.h.tpl"),
        f"{fw}/{host_module}.m/src/{host_addin}.cpp": render("PackageHostAddin.cpp.tpl"),
        f"{fw}/{host_module}.m/LocalInterfaces/{create_cmd}.h": render("PackageCreateCmd.h.tpl"),
        f"{fw}/{host_module}.m/src/{create_cmd}.cpp": render("PackageCreateCmd.cpp.tpl"),
        f"{fw}/CNext/resources/msgcatalog/{fw}.CATNls": render("PackageHost.CATNls.tpl"),
    }

    return {
        "files": files,
        "package_name": pkg,
        "framework_name": fw,
        "host_module": host_module,
        "host_addin": host_addin,
        "create_cmd": create_cmd,
        "header_identifier": header_identifier,
        "start_command": f'StartCommand "{header_identifier}"',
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

    # 3. Host launch files agree on one identifier.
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
    checks["host_launch_files"] = "PASS"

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

    # 6. Dictionary has exactly the five frozen records.
    if dico_record_count != 5:
        raise ValueError(f"integrity: dictionary has {dico_record_count} records, expected 5")
    checks["dico_records"] = "PASS"

    # 7. Old routes untouched until separately authorized.
    if supported_mount_modes is not None:
        if tuple(supported_mount_modes) != ("partbody", "part"):
            raise ValueError(
                "integrity: SUPPORTED_MOUNT_MODES must stay ('partbody', 'part'); "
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
