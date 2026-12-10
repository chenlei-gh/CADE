# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""In-memory composer for the A/B/Host package.

This module renders Mode A and Mode B, optionally renders the Host module,
then merges their framework-level dictionary and IdentityCard in memory.
With ``generate_host=False`` it keeps the earlier contract and expects the
caller to supply Host metadata. Nothing here writes a workspace, compiles,
starts CATIA, or registers ``mount_mode="package"``.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from form_feature_developer import render_form_feature_files
from generator_common import bare_framework_name
from package_host_generator import check_host_integrity, render_host_module_files
from package_mount_rules import (
    merge_dico_records,
    merge_prerequisites,
    parse_dico,
    parse_identity_card,
    render_dico,
    validate_catalogs,
)
from tool_object_developer import render_tool_object_files


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FEATURE_LINE = re.compile(
    r"feature\s+`(?P<startup>[A-Za-z_][A-Za-z0-9_]*)`\s+"
    r"(?P<supertype>MechanicalFormFeature|MechanicalSet|MechanicalElement)"
)


def compose_package_in_memory(
    package_name: str,
    *,
    tool_type: str = "set",
    host_identity_card: Optional[str] = None,
    host_dico: Optional[str] = None,
    generate_host: bool = False,
    boolean_type: str = "CATBoolUnion",
    a_parameters: Optional[List[Dict[str, Any]]] = None,
    b_parameters: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Merge rendered A and B with Host metadata into one in-memory package.

    ``generate_host=False`` keeps the original contract: the caller supplies
    ``host_identity_card`` and ``host_dico`` because this step does not
    generate a Host module. An empty Host dictionary is legal; an omitted
    one is not.

    ``generate_host=True`` renders the Host module and the Framework
    Imakefile from the frozen design. The caller-supplied Host metadata is
    then ignored. Either way nothing is written, compiled, or registered,
    and ``mount_mode="package"`` stays unsupported.

    Failure raises before any file can be written.
    """
    if not isinstance(package_name, str) or not _IDENTIFIER.match(package_name):
        raise ValueError(
            f"Invalid package name {package_name!r}: must be a C++ identifier."
        )
    if not generate_host:
        if not isinstance(host_identity_card, str) or not host_identity_card.strip():
            raise ValueError(
                "host_identity_card is required; Host sources are not generated here."
            )
        if not isinstance(host_dico, str):
            raise ValueError(
                "host_dico must be a string. Pass an empty string for no Host records."
            )

    framework_name = f"{package_name}Fw"
    a_module = f"{package_name}AMod.m"
    b_module = f"{package_name}BMod.m"
    a_name = f"{package_name}AFeature"
    b_name = f"{package_name}BTool"
    a_catalog = f"{package_name}ACatalog"
    b_catalog = f"{package_name}BCatalog"
    a_client = f"{package_name}AClientId"
    b_client = f"{package_name}BClientId"

    rendered_a = render_form_feature_files(
        feature_name=a_name,
        framework_name=framework_name,
        module_name=a_module,
        catalog_name=a_catalog,
        client_id=a_client,
        parameters=a_parameters,
        boolean_type=boolean_type,
        include_probe=False,
    )
    rendered_b = render_tool_object_files(
        tool_name=b_name,
        framework_name=framework_name,
        module_name=b_module,
        catalog_name=b_catalog,
        client_id=b_client,
        tool_type=tool_type,
        parameters=b_parameters,
    )

    fw_name = f"{framework_name}.edu"
    a_card_path, a_dico_path, a_osm_path = _framework_paths(fw_name, a_catalog)
    b_card_path, b_dico_path, b_osm_path = _framework_paths(fw_name, b_catalog)
    _require_keys(rendered_a, (a_card_path, a_dico_path, a_osm_path), "A")
    _require_keys(rendered_b, (b_card_path, b_dico_path, b_osm_path), "B")

    # Catalog identity comes from the rendered OSM files, never from the
    # package-name convention, so the Host call sites cannot drift from the
    # catalogs the compiler will actually build.
    catalogs = validate_catalogs({
        "A": _catalog_from_osm(
            rendered_a[a_osm_path],
            client_id=a_client,
            catalog_file=f"{a_catalog}.CATfct",
            role="A",
        ),
        "B": _catalog_from_osm(
            rendered_b[b_osm_path],
            client_id=b_client,
            catalog_file=f"{b_catalog}.CATfct",
            role="B",
        ),
    })

    host: Dict[str, Any]
    if generate_host:
        host = render_host_module_files(
            package_name,
            framework_name=fw_name,
            a_startup=catalogs["catalogs"]["A"]["startup"],
            a_catalog=a_catalog,
            a_client_id=a_client,
            b_startup=catalogs["catalogs"]["B"]["startup"],
            b_catalog=b_catalog,
            b_client_id=b_client,
            # B's mount shape decides which Host regions render. Without this
            # the Host would keep looking for B at the Part root.
            tool_type=tool_type,
        )
        host_card_text = host["identity_card_text"]
        host_dico_text = render_dico([host["dico_record"]])
    else:
        host = {}
        host_card_text = host_identity_card
        host_dico_text = host_dico

    a_records = parse_dico(rendered_a[a_dico_path], source="A")
    b_records = parse_dico(rendered_b[b_dico_path], source="B")
    merged_records = merge_dico_records({
        "A": a_records,
        "B": b_records,
        "Host": parse_dico(host_dico_text, source="Host"),
    })
    merged_cards = merge_prerequisites({
        "A": parse_identity_card(rendered_a[a_card_path], source="A"),
        "B": parse_identity_card(rendered_b[b_card_path], source="B"),
        "Host": parse_identity_card(host_card_text, source="Host"),
    })

    files: Dict[str, str] = {}
    dropped: List[str] = []
    for rel_path, content in rendered_a.items():
        if rel_path in (a_card_path, a_dico_path):
            dropped.append(rel_path)
            continue
        files[rel_path] = content
    for rel_path, content in rendered_b.items():
        if rel_path in (b_card_path, b_dico_path):
            if rel_path not in dropped:
                dropped.append(rel_path)
            continue
        if rel_path in files and files[rel_path] != content:
            raise ValueError(f"A and B rendered different content for {rel_path}")
        files[rel_path] = content

    if generate_host:
        for rel_path, content in host["files"].items():
            if rel_path in files and files[rel_path] != content:
                raise ValueError(f"Host and A/B rendered different content for {rel_path}")
            files[rel_path] = content

    files[a_card_path] = _render_identity_card(merged_cards["prerequisites"])
    files[a_dico_path] = render_dico(merged_records["records"])

    b_module_prefix = f"{fw_name}/{b_module}/"
    b_sources = {
        rel_path: content
        for rel_path, content in files.items()
        if rel_path.startswith(b_module_prefix)
    }
    _reject_topology_in_b(b_sources, b_name)

    integrity: Dict[str, Any] = {
        "ok": False,
        "checks": {},
        "proves_runtime": False,
    }
    if generate_host:
        integrity = check_host_integrity(
            files,
            host,
            a_module=a_module,
            b_module=b_module,
            dico_record_count=merged_records["count"],
            # Derived from the rendered A and B dictionaries, so adding an
            # interface to either template does not break the integrity guard.
            expected_a_records=len(a_records),
            expected_b_records=len(b_records),
        )

    missing: List[str] = []
    if not generate_host:
        missing = [
            "Host module sources",
            "Framework Imakefile with three MODULES lines",
        ]

    return {
        "ok": True,
        "written": False,
        "mount_mode_registered": False,
        # True only when every file of the three-module package is rendered.
        # It is not a runtime claim; see runtime_evidence.
        "package_complete": bool(generate_host),
        "host_sources_included": bool(generate_host),
        "package_name": package_name,
        "framework_name": fw_name,
        "modules": {
            "A": a_module,
            "B": b_module,
            **({"Host": f"{host['host_module']}.m"} if generate_host else {}),
        },
        "files": files,
        "dropped_framework_files": dropped,
        "dico_record_count": merged_records["count"],
        "prerequisite_count": merged_cards["count"],
        "catalogs": catalogs,
        "integrity": integrity,
        # Runtime evidence is produced only by the generated package on R28.
        # Nothing in this module can move these off NOT_EVALUATED.
        "runtime_evidence": {
            "C1_coexist": "NOT_EVALUATED",
            "C2_document_restore": "NOT_EVALUATED",
            "C2_process_restart": "NOT_EVALUATED",
            "C3_identify_a": "NOT_EVALUATED",
            "C3_identify_b": "NOT_EVALUATED",
            "C3_path_a": "NOT_EVALUATED",
            "C3_path_b": "NOT_EVALUATED",
            "C3_modify_a": "NOT_EVALUATED",
            "C3_modify_b": "NOT_EVALUATED",
            "C3_delete_b": "NOT_EVALUATED",
            "C3_delete_a": "NOT_EVALUATED",
        },
        "framework_e5": "NOT_EVALUATED",
        "start_command": host.get("start_command") if generate_host else None,
        # The MechanicalSet B hangs under when tool_type="element"; empty for
        # "set", where B mounts at the Part root and needs no container.
        "b_container_startup": host.get("b_container_startup", "") if generate_host else "",
        "observe_start_command": host.get("observe_start_command") if generate_host else None,
        "inspect_start_command": host.get("inspect_start_command") if generate_host else None,
        "modify_start_command": host.get("modify_start_command") if generate_host else None,
        "delete_start_command": host.get("delete_start_command") if generate_host else None,
        "nls_zh_gbk_required": bool(generate_host),
        "missing": missing,
    }


def _framework_paths(framework_name: str, catalog_name: str) -> tuple:
    # The dictionary file is named after the framework WITHOUT the .edu suffix:
    # CNEXT does not resolve a `<name>.edu.dico` under CATDictionaryPath, so a
    # suffixed name silently disables every interface record in the file.
    return (
        f"{framework_name}/IdentityCard/IdentityCard.xml",
        f"{framework_name}/CNext/code/dictionary/{bare_framework_name(framework_name)}.dico",
        f"{framework_name}/CNext/resources/graphic/{catalog_name}.osm",
    )


def _require_keys(files: Mapping[str, str], keys: Sequence[str], role: str) -> None:
    missing = [key for key in keys if key not in files]
    if missing:
        raise ValueError(f"{role} render is missing {', '.join(missing)}")


def _catalog_from_osm(
    osm_text: str,
    *,
    client_id: str,
    catalog_file: str,
    role: str,
) -> Dict[str, Any]:
    match = _FEATURE_LINE.search(osm_text)
    if match is None:
        raise ValueError(f"{role} OSM has no recognized StartUp feature line")
    if f"`{catalog_file}`" not in osm_text:
        raise ValueError(f"{role} OSM does not name catalog file {catalog_file}")
    return {
        "startup": match.group("startup"),
        "client_id": client_id,
        "catalog_file": catalog_file,
        "supertype": match.group("supertype"),
        "has_backup_startup": "#backup_startup" in osm_text,
        "has_catalog_manager": "catalog_manager" in osm_text,
    }


def _render_identity_card(prerequisites: Sequence[Mapping[str, str]]) -> str:
    lines = [
        '<?xml version="1.0" encoding="iso-8859-1"?>',
        '<eduFramework xmlns="http://www.3ds.ic"',
        '              xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
        '              xsi:schemaLocation="http://www.3ds.ic ICModel.xsd">',
    ]
    for item in prerequisites:
        lines.append(
            f'  <prerequisite name="{item["name"]}" access="{item["access"]}"/>'
        )
    lines.append("</eduFramework>")
    lines.append("")
    return "\n".join(lines)


def _reject_topology_in_b(module_files: Mapping[str, str], tool_name: str) -> None:
    banned = (
        "TopologicalOperators",
        "GeometricObjects",
        "CATIBuild",
        "CATIBuildShape",
        "CATIShapeFeatureProperties",
    )
    for rel_path, content in module_files.items():
        for token in banned:
            if token in content:
                raise ValueError(f"B module file {rel_path} contains forbidden token {token}")
    navigate = f"{tool_name}Navigate.cpp"
    if not any(rel_path.endswith(navigate) for rel_path in module_files):
        raise ValueError(f"B module is missing {navigate}")
