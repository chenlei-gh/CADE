#!/usr/bin/env python3
"""Direct tests for package mount rules.

Registered in test_master.SUITES as "Package Mount Rules" now that the
`package` mount route is a supported generator entry.
"""

from pathlib import Path
import sys

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from package_mount_rules import (  # noqa: E402
    PackageRuleError,
    merge_dico_records,
    merge_prerequisites,
    parse_dico,
    parse_identity_card,
    validate_catalogs,
)


A_DICO = """
# Mode A feature dictionary
CAADateStamp CATIBuild libCAADateStampMod
CAADateStamp CATIBuildShape libCAADateStampMod
CAADateStamp CATIShapeFeatureProperties libCAADateStampMod
"""

B_DICO = """
# Mode B tool dictionary
CAAToolStamp CATINavigateObject libCAAToolStampMod
"""

HOST_DICO = """
HostPackageAddin CATIAfrGeneralWksAddin libHostPackageMod
"""

A_CARD = """<?xml version="1.0" encoding="iso-8859-1"?>
<eduFramework xmlns="http://www.3ds.ic">
  <prerequisite name="System" access="Protected"/>
  <prerequisite name="GeometricObjects" access="Protected"/>
  <prerequisite name="PartInterfaces" access="Protected"/>
  <prerequisite name="ApplicationFrame" access="Protected"/>
</eduFramework>
"""

B_CARD = """<?xml version="1.0" encoding="iso-8859-1"?>
<eduFramework xmlns="http://www.3ds.ic">
  <prerequisite name="System" access="Protected"/>
  <prerequisite name="ObjectModelerNavigator" access="Protected"/>
  <prerequisite name="ApplicationFrame" access="Protected"/>
</eduFramework>
"""

HOST_CARD = """<?xml version="1.0" encoding="iso-8859-1"?>
<eduFramework xmlns="http://www.3ds.ic">
  <prerequisite name="System" access="Protected"/>
  <prerequisite name="ApplicationFrame" access="Protected"/>
  <prerequisite name="Dialog" access="Protected"/>
  <prerequisite name="DialogEngine" access="Protected"/>
</eduFramework>
"""

A_CATALOG = {
    "startup": "CAADateStamp",
    "client_id": "CAADateStampClient",
    "catalog_file": "CAADateStampCatalog.CATfct",
    "supertype": "MechanicalFormFeature",
    "has_backup_startup": True,
}

B_CATALOG = {
    "startup": "CAAToolStamp",
    "client_id": "CAAToolStampClient",
    "catalog_file": "CAAToolStampCatalog.CATfct",
    "supertype": "MechanicalSet",
    "has_backup_startup": False,
}


total = passed = 0


def test(name, fn):
    global total, passed
    total += 1
    try:
        fn()
        passed += 1
        print(f"  PASS: {name}")
    except Exception as exc:
        print(f"  FAIL: {name} - {exc}")
        import traceback
        traceback.print_exc()


def _cards():
    return {
        "A": parse_identity_card(A_CARD, source="A"),
        "B": parse_identity_card(B_CARD, source="B"),
        "Host": parse_identity_card(HOST_CARD, source="Host"),
    }


def test_dico_merge_keeps_three_modules_distinct():
    merged = merge_dico_records({
        "A": parse_dico(A_DICO, source="A"),
        "B": parse_dico(B_DICO, source="B"),
        "Host": parse_dico(HOST_DICO, source="Host"),
    })
    assert merged["count"] == 5
    text = merged["text"]
    assert "CAADateStamp CATIBuild libCAADateStampMod" in text
    assert "CAAToolStamp CATINavigateObject libCAAToolStampMod" in text
    assert "HostPackageAddin CATIAfrGeneralWksAddin libHostPackageMod" in text
    assert "<?xml" not in text


def test_identical_dico_line_collapses_inside_one_module():
    records = parse_dico(A_DICO + A_DICO, source="A")
    merged = merge_dico_records({"A": records, "B": [], "Host": []})
    assert merged["count"] == 3


def test_same_binding_from_two_modules_is_rejected():
    shared = parse_dico(
        "CAADateStamp CATIBuild libCAADateStampMod\n",
        source="shared",
    )
    try:
        merge_dico_records({"A": shared, "B": [], "Host": shared})
    except PackageRuleError as exc:
        assert "declared by both A and Host" in str(exc)
    else:
        raise AssertionError("cross-module duplicate was accepted")


def test_conflicting_library_is_rejected():
    first = parse_dico(
        "HostPackageAddin CATIAfrGeneralWksAddin libHostPackageMod\n",
        source="Host",
    )
    second = parse_dico(
        "HostPackageAddin CATIAfrGeneralWksAddin libOtherMod\n",
        source="A",
    )
    try:
        merge_dico_records({"A": second, "B": [], "Host": first})
    except PackageRuleError as exc:
        assert "dictionary conflict" in str(exc)
        assert "libOtherMod" in str(exc)
    else:
        raise AssertionError("conflicting dictionary libraries were accepted")


def test_b_cannot_register_topology_interfaces():
    illegal = parse_dico("CAAToolStamp CATIBuild libCAAToolStampMod\n", source="B")
    try:
        merge_dico_records({"A": [], "B": illegal, "Host": []})
    except PackageRuleError as exc:
        assert "topology interface CATIBuild" in str(exc)
    else:
        raise AssertionError("B topology registration was accepted")


def test_malformed_dictionary_line_is_rejected():
    for text in (
        "CAADateStamp CATIBuild libCAADateStampMod extra\n",
        "CAADateStamp,libCAADateStampMod,CAADateStampBuild\n",
        "CAADateStamp CATIBuild lib.CAADateStampMod\n",
    ):
        try:
            parse_dico(text, source="bad")
        except PackageRuleError as exc:
            assert "illegal dictionary line" in str(exc)
        else:
            raise AssertionError(f"malformed line accepted: {text!r}")


def test_prerequisite_union_keeps_each_owner_once():
    merged = merge_prerequisites(_cards())
    names = [item["name"] for item in merged["prerequisites"]]
    assert names.count("System") == 1
    assert names.count("ApplicationFrame") == 1
    assert "GeometricObjects" in names
    assert "PartInterfaces" in names
    assert "ObjectModelerNavigator" in names
    assert "DialogEngine" in names
    assert merged["not_a_load_order"] is True
    assert merged["host_does_not_link_implementations"] is True


def test_prerequisite_access_conflict_is_rejected():
    cards = _cards()
    cards["Host"] = [
        item if item["name"] != "System" else {"name": "System", "access": "Public"}
        for item in cards["Host"]
    ]
    try:
        merge_prerequisites(cards)
    except PackageRuleError as exc:
        assert "access conflict" in str(exc)
        assert "System" in str(exc)
    else:
        raise AssertionError("different prerequisite access was accepted")


def test_b_cannot_absorb_topology_prerequisite():
    cards = _cards()
    cards["B"] = list(cards["B"]) + [{
        "name": "TopologicalOperators",
        "access": "Protected",
    }]
    try:
        merge_prerequisites(cards)
    except PackageRuleError as exc:
        assert "TopologicalOperators" in str(exc)
    else:
        raise AssertionError("B absorbed an A topology prerequisite")


def test_a_cannot_absorb_navigator_prerequisite():
    cards = _cards()
    cards["A"] = list(cards["A"]) + [{
        "name": "ObjectModelerNavigator",
        "access": "Protected",
    }]
    try:
        merge_prerequisites(cards)
    except PackageRuleError as exc:
        assert "ObjectModelerNavigator" in str(exc)
    else:
        raise AssertionError("A absorbed B's navigator prerequisite")


def test_concatenated_identity_cards_are_not_xml():
    try:
        parse_identity_card(A_CARD + B_CARD, source="concat")
    except PackageRuleError as exc:
        assert "invalid IdentityCard XML" in str(exc)
    else:
        raise AssertionError("concatenated IdentityCard XML was accepted")


def test_dual_catalogs_stay_separate():
    result = validate_catalogs({"A": A_CATALOG, "B": B_CATALOG})
    assert result["separate_files"] is True
    assert result["catalogs"]["A"]["supertype"] == "MechanicalFormFeature"
    assert result["catalogs"]["B"]["supertype"] == "MechanicalSet"


def test_one_client_id_cannot_cover_both_catalogs():
    shared = dict(B_CATALOG)
    shared["client_id"] = A_CATALOG["client_id"]
    try:
        validate_catalogs({"A": A_CATALOG, "B": shared})
    except PackageRuleError as exc:
        assert "client_id" in str(exc)
    else:
        raise AssertionError("one client id was accepted for both catalogs")


def test_b_cannot_copy_backup_startup_or_catalog_manager():
    copied = dict(B_CATALOG)
    copied["has_backup_startup"] = True
    try:
        validate_catalogs({"A": A_CATALOG, "B": copied})
    except PackageRuleError as exc:
        assert "#backup_startup" in str(exc)
    else:
        raise AssertionError("B copied A's backup startup")

    managed = dict(B_CATALOG)
    managed["has_catalog_manager"] = True
    try:
        validate_catalogs({"A": A_CATALOG, "B": managed})
    except PackageRuleError as exc:
        assert "catalog_manager" in str(exc)
    else:
        raise AssertionError("custom catalog_manager was accepted")


def test_host_has_no_catalog_and_b_can_be_element():
    try:
        validate_catalogs({"A": A_CATALOG, "B": B_CATALOG, "Host": B_CATALOG})
    except PackageRuleError as exc:
        assert "Host must not own" in str(exc)
    else:
        raise AssertionError("Host catalog was accepted")

    element = dict(B_CATALOG)
    element["supertype"] = "MechanicalElement"
    result = validate_catalogs({"A": A_CATALOG, "B": element})
    assert result["catalogs"]["B"]["supertype"] == "MechanicalElement"


def main():
    print("Package Mount Rules (unregistered)")
    print("=" * 60)
    test("DICO merge keeps A, B, and Host distinct", test_dico_merge_keeps_three_modules_distinct)
    test("Identical DICO line collapses inside one module", test_identical_dico_line_collapses_inside_one_module)
    test("Same binding from two modules is rejected", test_same_binding_from_two_modules_is_rejected)
    test("Conflicting library is rejected", test_conflicting_library_is_rejected)
    test("B cannot register topology interfaces", test_b_cannot_register_topology_interfaces)
    test("Malformed dictionary line is rejected", test_malformed_dictionary_line_is_rejected)
    test("Prerequisite union keeps each owner once", test_prerequisite_union_keeps_each_owner_once)
    test("Prerequisite access conflict is rejected", test_prerequisite_access_conflict_is_rejected)
    test("B cannot absorb topology prerequisite", test_b_cannot_absorb_topology_prerequisite)
    test("A cannot absorb navigator prerequisite", test_a_cannot_absorb_navigator_prerequisite)
    test("Concatenated IdentityCards are not XML", test_concatenated_identity_cards_are_not_xml)
    test("Dual catalogs stay separate", test_dual_catalogs_stay_separate)
    test("One client id cannot cover both catalogs", test_one_client_id_cannot_cover_both_catalogs)
    test("B cannot copy backup startup or catalog manager", test_b_cannot_copy_backup_startup_or_catalog_manager)
    test("Host has no catalog and B can be an element", test_host_has_no_catalog_and_b_can_be_element)
    print("=" * 60)
    print(f"Package Mount Rules: {passed}/{total} tests passed.")
    return passed == total


if __name__ == "__main__":
    if not main():
        sys.exit(1)
