# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""Pure rules for a future A/B/Host package mount.

This module does not generate files, does not write a workspace, and is not
wired into ``generate_custom_tool``. Existing routes stay exactly:

  - ``partbody`` -> Mode A Mechanical Form Feature
  - ``part``     -> Mode B Part-root Tool Object

A package is three independent modules in one framework:

  - A implements the PartBody feature and keeps its topology prerequisites.
  - B implements the Part-root tool object and does not gain topology operators.
  - Host orchestrates creation and probes. It does not link A or B.

Dictionary lines locate interface implementations. StartUp catalogs instantiate
objects. Those two mechanisms are never merged into each other.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple
from xml.etree import ElementTree as ET


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CLIENT_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CATALOG_FILE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.CATfct$")

# First-version safety rule, not a proven CATIA prohibition: A and B must not
# share a client id until a generated package proves same-session lookup.
_ROLE_ORDER = ("A", "B", "Host")

# A owns topology. B must never receive these prerequisites from a package merge.
_A_ONLY_PREREQUISITES = frozenset({
    "GeometricObjects",
    "NewTopologicalObjects",
    "TopologicalOperators",
    "GMModelInterfaces",
    "GMOperatorsInterfaces",
    "PartInterfaces",
})

# B owns navigator display. A does not need this prerequisite.
_B_ONLY_PREREQUISITES = frozenset({
    "ObjectModelerNavigator",
})

_B_FORBIDDEN_INTERFACES = frozenset({
    "CATIBuild",
    "CATIBuildShape",
    "CATIShapeFeatureProperties",
})

_A_SUPERTYPE = "MechanicalFormFeature"
_B_SUPERTYPES = frozenset({"MechanicalSet", "MechanicalElement"})


class PackageRuleError(ValueError):
    """A package input violates a frozen architecture rule."""


def parse_dico(text: str, *, source: str = "<dico>") -> List[Dict[str, Any]]:
    """Parse a dictionary into records. Comments and blank lines are kept out.

    A legal line is exactly three identifiers: ``LateType Interface Library``.
    This matches ``runtime_view._verify_dico_syntax`` and the Host probe
    dictionary. It deliberately rejects the incorrect
    ``component, library, class`` guide format.
    """
    if not isinstance(text, str):
        raise PackageRuleError(f"{source}: dictionary text must be a string")

    records: List[Dict[str, Any]] = []
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 3 or not all(_IDENTIFIER.match(part) for part in parts):
            raise PackageRuleError(
                f"{source}:{line_no}: illegal dictionary line {raw!r}; "
                "expected exactly 3 identifiers: LateType Interface Library"
            )
        records.append({
            "late_type": parts[0],
            "interface": parts[1],
            "library": parts[2],
            "source": source,
            "line": line_no,
        })
    return records


def merge_dico_records(
    module_records: Mapping[str, Sequence[Mapping[str, Any]]],
) -> Dict[str, Any]:
    """Structurally merge A/B/Host dictionary records.

    The same ``(late_type, interface)`` pair may occur once. A repeated pair
    that names another library is a conflict, not something to concatenate.
    """
    roles = _require_roles(module_records)
    merged: List[Dict[str, str]] = []
    seen: Dict[Tuple[str, str], Dict[str, str]] = {}

    for role in roles:
        for record in module_records[role]:
            normalized = _normalize_dico_record(record, role)
            key = (normalized["late_type"], normalized["interface"])
            previous = seen.get(key)
            if previous is None:
                seen[key] = normalized
                merged.append(normalized)
                continue
            if previous["library"] != normalized["library"]:
                raise PackageRuleError(
                    "dictionary conflict: "
                    f"{key[0]} {key[1]} is implemented by "
                    f"{previous['library']} ({previous['role']}) and "
                    f"{normalized['library']} ({role})"
                )
            if previous["role"] != role:
                raise PackageRuleError(
                    "dictionary duplicate: "
                    f"{key[0]} {key[1]} {normalized['library']} is declared by "
                    f"both {previous['role']} and {role}"
                )

    return {
        "records": merged,
        "text": render_dico(merged),
        "count": len(merged),
    }


def render_dico(records: Sequence[Mapping[str, str]]) -> str:
    """Render records as one dictionary. This is not string concatenation."""
    lines = [
        f"{record['late_type']} {record['interface']} {record['library']}"
        for record in records
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def parse_identity_card(text: str, *, source: str = "<IdentityCard>") -> List[Dict[str, str]]:
    """Read prerequisite name/access pairs. Comments and element order are data."""
    if not isinstance(text, str) or not text.strip():
        raise PackageRuleError(f"{source}: IdentityCard text is empty")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise PackageRuleError(f"{source}: invalid IdentityCard XML: {exc}") from exc

    if _local_name(root.tag) != "eduFramework":
        raise PackageRuleError(
            f"{source}: IdentityCard root must be eduFramework, got {root.tag}"
        )

    prerequisites: List[Dict[str, str]] = []
    seen = set()
    for child in list(root):
        if _local_name(child.tag) != "prerequisite":
            raise PackageRuleError(
                f"{source}: unexpected IdentityCard element {child.tag}"
            )
        name = (child.get("name") or "").strip()
        access = (child.get("access") or "").strip()
        if not _IDENTIFIER.match(name):
            raise PackageRuleError(f"{source}: illegal prerequisite name {name!r}")
        if not access:
            raise PackageRuleError(f"{source}: prerequisite {name} has no access")
        if name in seen:
            raise PackageRuleError(f"{source}: duplicate prerequisite {name}")
        seen.add(name)
        prerequisites.append({"name": name, "access": access, "source": source})
    return prerequisites


def merge_prerequisites(
    module_cards: Mapping[str, Sequence[Mapping[str, str]]],
) -> Dict[str, Any]:
    """Union prerequisites without treating the card as a load-order file.

    Same name plus ``access="Protected"`` keeps one entry. Any other access
    disagreement fails. Topology prerequisites may come only from A, and
    ``ObjectModelerNavigator`` may come only from B.
    """
    roles = _require_roles(module_cards, allow_host_only=False)
    merged: List[Dict[str, str]] = []
    seen: Dict[str, Dict[str, str]] = {}

    for role in roles:
        for item in module_cards[role]:
            name = str(item.get("name", "")).strip()
            access = str(item.get("access", "")).strip()
            if not _IDENTIFIER.match(name) or not access:
                raise PackageRuleError(
                    f"{role}: prerequisite requires name and access, got {item!r}"
                )
            _check_prerequisite_ownership(name, role)
            previous = seen.get(name)
            if previous is None:
                record = {"name": name, "access": access, "owner": role}
                seen[name] = record
                merged.append(record)
                continue
            if previous["access"] != access:
                raise PackageRuleError(
                    f"prerequisite access conflict: {name} is "
                    f"{previous['access']} ({previous['owner']}) and "
                    f"{access} ({role})"
                )

    return {
        "prerequisites": merged,
        "count": len(merged),
        "not_a_load_order": True,
        "host_does_not_link_implementations": True,
    }


def validate_catalogs(catalogs: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """Validate that A and B keep separate StartUp catalogs.

    Host has no catalog. File names, StartUp names, client ids, and catalog
    files must all differ. A's ``#backup_startup`` must not be copied to B,
    and neither custom catalog may add ``catalog_manager``.
    """
    missing = [role for role in ("A", "B") if role not in catalogs]
    if missing:
        raise PackageRuleError(f"missing catalog role(s): {', '.join(missing)}")
    if "Host" in catalogs:
        raise PackageRuleError("Host must not own a StartUp catalog")

    normalized = {
        "A": _normalize_catalog(catalogs["A"], "A"),
        "B": _normalize_catalog(catalogs["B"], "B"),
    }
    _reject_shared_fields(normalized["A"], normalized["B"])
    return {
        "ok": True,
        "catalogs": normalized,
        "separate_files": True,
        "client_ids_differ": True,
    }


def _require_roles(
    values: Mapping[str, Any],
    *,
    allow_host_only: bool = True,
) -> Tuple[str, ...]:
    unknown = [role for role in values if role not in _ROLE_ORDER]
    if unknown:
        raise PackageRuleError(f"unknown package role(s): {', '.join(unknown)}")
    if not allow_host_only:
        missing = [role for role in _ROLE_ORDER if role not in values]
        if missing:
            raise PackageRuleError(f"missing package role(s): {', '.join(missing)}")
    return tuple(role for role in _ROLE_ORDER if role in values)


def _normalize_dico_record(record: Mapping[str, Any], role: str) -> Dict[str, str]:
    try:
        late_type = str(record["late_type"]).strip()
        interface = str(record["interface"]).strip()
        library = str(record["library"]).strip()
    except KeyError as exc:
        raise PackageRuleError(f"{role}: dictionary record missing {exc}") from exc
    if not all(_IDENTIFIER.match(part) for part in (late_type, interface, library)):
        raise PackageRuleError(
            f"{role}: illegal dictionary record {(late_type, interface, library)!r}"
        )
    if role == "B" and interface in _B_FORBIDDEN_INTERFACES:
        raise PackageRuleError(
            f"B dictionary must not register topology interface {interface}"
        )
    return {
        "role": role,
        "late_type": late_type,
        "interface": interface,
        "library": library,
    }


def _check_prerequisite_ownership(name: str, role: str) -> None:
    if name in _A_ONLY_PREREQUISITES and role != "A":
        raise PackageRuleError(
            f"{role} must not take A's topology prerequisite {name}"
        )
    if name in _B_ONLY_PREREQUISITES and role != "B":
        raise PackageRuleError(
            f"{role} must not take B's navigator prerequisite {name}"
        )


def _normalize_catalog(catalog: Mapping[str, Any], role: str) -> Dict[str, Any]:
    startup = str(catalog.get("startup", "")).strip()
    client_id = str(catalog.get("client_id", "")).strip()
    catalog_file = str(catalog.get("catalog_file", "")).strip()
    supertype = str(catalog.get("supertype", "")).strip()
    if not _IDENTIFIER.match(startup):
        raise PackageRuleError(f"{role}: illegal StartUp name {startup!r}")
    if not _CLIENT_ID.match(client_id):
        raise PackageRuleError(f"{role}: illegal client id {client_id!r}")
    if not _CATALOG_FILE.match(catalog_file):
        raise PackageRuleError(f"{role}: illegal catalog file {catalog_file!r}")

    has_backup = bool(catalog.get("has_backup_startup", False))
    has_manager = bool(catalog.get("has_catalog_manager", False))
    if has_manager:
        raise PackageRuleError(f"{role}: custom OSM must not add catalog_manager")

    if role == "A":
        if not supertype.startswith(_A_SUPERTYPE):
            raise PackageRuleError(
                f"A supertype must be {_A_SUPERTYPE}, got {supertype!r}"
            )
        if not has_backup:
            raise PackageRuleError("A catalog must keep its own #backup_startup")
    else:
        if supertype not in _B_SUPERTYPES:
            raise PackageRuleError(
                "B supertype must be MechanicalSet or MechanicalElement, "
                f"got {supertype!r}"
            )
        if has_backup:
            raise PackageRuleError("B catalog must not copy A's #backup_startup")

    return {
        "role": role,
        "startup": startup,
        "client_id": client_id,
        "catalog_file": catalog_file,
        "supertype": supertype,
        "has_backup_startup": has_backup,
        "has_catalog_manager": False,
    }


def _reject_shared_fields(a_catalog: Mapping[str, Any], b_catalog: Mapping[str, Any]) -> None:
    shared = [
        field
        for field in ("startup", "client_id", "catalog_file")
        if a_catalog[field] == b_catalog[field]
    ]
    if shared:
        raise PackageRuleError(
            "A and B catalogs must differ in " + ", ".join(shared)
        )


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
