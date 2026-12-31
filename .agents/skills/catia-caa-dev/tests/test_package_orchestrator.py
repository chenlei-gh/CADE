#!/usr/bin/env python3
"""Direct tests for the in-memory A/B/Host composer.

This file is intentionally not registered in test_master.SUITES.
The composer does not register mount_mode="package", does not write files,
and does not compile. Passing tests here are not CATIA runtime evidence.
"""

from pathlib import Path
import re
import sys
import tempfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

import build  # noqa: E402
from mount_selector import SUPPORTED_MOUNT_MODES, generate_custom_tool  # noqa: E402
from package_host_generator import (  # noqa: E402
    HOST_FORBIDDEN_LINK_LIBRARIES,
    HOST_LINK_WITH,
    check_host_integrity,
    parse_link_with,
    render_host_module_files,
)
from package_mount_rules import PackageRuleError  # noqa: E402
from package_orchestrator import compose_package_in_memory  # noqa: E402


HOST_CARD = """<?xml version="1.0" encoding="iso-8859-1"?>
<eduFramework xmlns="http://www.3ds.ic">
  <prerequisite name="System" access="Protected"/>
  <prerequisite name="ApplicationFrame" access="Protected"/>
  <prerequisite name="Dialog" access="Protected"/>
  <prerequisite name="DialogEngine" access="Protected"/>
  <prerequisite name="ObjectModelerBase" access="Protected"/>
  <prerequisite name="ObjectSpecsModeler" access="Protected"/>
  <prerequisite name="MecModInterfaces" access="Protected"/>
  <prerequisite name="Visualization" access="Protected"/>
  <prerequisite name="VisualizationBase" access="Protected"/>
</eduFramework>
"""

HOST_DICO = "PkgHostAddin CATIAfrGeneralWksAddin libPkgHostMod\n"

EXPECTED_RUNTIME_CHECKS = [
    "C1_coexist",
    "C2_document_restore",
    "C2_process_restart",
    "C3_identify_a",
    "C3_identify_b",
    "C3_path_a",
    "C3_path_b",
    "C3_modify_a",
    "C3_modify_b",
    "C3_delete_b",
    "C3_delete_a",
]


def test_caller_supplied_host_unchanged():
    """The earlier contract (no Host sources) must behave exactly as before."""
    with tempfile.TemporaryDirectory() as tmpdir:
        before = set(Path(tmpdir).rglob("*"))
        result = compose_package_in_memory(
            "Pkg",
            tool_type="set",
            host_identity_card=HOST_CARD,
            host_dico=HOST_DICO,
        )
        after = set(Path(tmpdir).rglob("*"))
        assert after == before, "composer must not create files"
        assert result["written"] is False
        assert result["mount_mode_registered"] is False
        assert result["package_complete"] is False
        assert result["host_sources_included"] is False
        assert result["framework_name"] == "PkgFw.edu"
        assert result["modules"] == {"A": "PkgAMod.m", "B": "PkgBMod.m"}

        files = result["files"]
        card = files["PkgFw.edu/IdentityCard/IdentityCard.xml"]
        dico = files["PkgFw.edu/CNext/code/dictionary/PkgFw.dico"]
        assert card.count("<prerequisite ") == result["prerequisite_count"]
        assert "GeometricObjects" in card
        assert "ObjectModelerNavigator" in card
        assert "PkgAFeature CATIBuild libPkgAMod" in dico
        assert "PkgBTool CATINavigateObject libPkgBMod" in dico
        assert "PkgHostAddin CATIAfrGeneralWksAddin libPkgHostMod" in dico
        # A contributes CATIBuild / CATIBuildShape / CATIShapeFeatureProperties /
        # CATIParmPublisher / CATIEdit, B contributes CATINavigateObject, and the
        # caller-supplied Host contributes its single Addin record.
        assert result["dico_record_count"] == 7
        assert "PkgAFeature CATIParmPublisher libPkgAMod" in dico
        assert "PkgAFeature CATIEdit libPkgAMod" in dico

        a_osm = files["PkgFw.edu/CNext/resources/graphic/PkgACatalog.osm"]
        b_osm = files["PkgFw.edu/CNext/resources/graphic/PkgBCatalog.osm"]
        assert "MechanicalFormFeature" in a_osm and "#backup_startup" in a_osm
        assert "MechanicalSet" in b_osm and "#backup_startup" not in b_osm
        assert "PkgAMod.m/Imakefile.mk" in "".join(files)
        assert "TopologicalOperators" not in files["PkgFw.edu/PkgBMod.m/Imakefile.mk"]
        assert "Host module sources" in result["missing"]
        assert "PkgFw.edu/Imakefile.mk" not in files
        assert "Host" not in result["modules"]


def test_generated_host_package():
    """generate_host=True renders the three-module file set and passes integrity."""
    with tempfile.TemporaryDirectory() as tmpdir:
        before = set(Path(tmpdir).rglob("*"))
        result = compose_package_in_memory("Pkg", generate_host=True)
        after = set(Path(tmpdir).rglob("*"))
        assert after == before, "composer must not create files"

        assert result["written"] is False
        assert result["mount_mode_registered"] is False
        assert result["package_complete"] is True
        assert result["host_sources_included"] is True
        assert result["framework_e5"] == "NOT_EVALUATED"
        assert result["missing"] == []
        assert result["start_command"] == 'StartCommand "PkgHostMod.PkgCreateCmd"'
        assert result["nls_zh_gbk_required"] is True
        assert result["modules"] == {
            "A": "PkgAMod.m",
            "B": "PkgBMod.m",
            "Host": "PkgHostMod.m",
        }

        # Runtime evidence is never promoted by a Python test.
        assert list(result["runtime_evidence"]) == EXPECTED_RUNTIME_CHECKS
        assert set(result["runtime_evidence"].values()) == {"NOT_EVALUATED"}

        checks = result["integrity"]["checks"]
        assert checks["three_modules_shared_library"] == "PASS"
        assert checks["framework_registration"] == "PASS"
        assert checks["host_launch_files"] == "PASS"
        assert checks["host_link_isolation"] == "PASS"
        assert checks["dico_records"] == "PASS"
        # The orchestrator does not know SUPPORTED_MOUNT_MODES; it must not
        # claim the legacy routes were checked.
        assert checks["legacy_routes"] == "NOT_EVALUATED"
        assert result["integrity"]["proves_runtime"] is False

        files = result["files"]

        # Framework registration: exactly three lines, in order.
        fw_imake = files["PkgFw.edu/Imakefile.mk"]
        assert re.findall(r"^MODULES \+= (\S+)$", fw_imake, re.M) == [
            "PkgAMod", "PkgBMod", "PkgHostMod",
        ]

        # Each module is a SHARED LIBRARY.
        for module in ("PkgAMod.m", "PkgBMod.m", "PkgHostMod.m"):
            imake = files[f"PkgFw.edu/{module}/Imakefile.mk"]
            assert re.search(r"^BUILT_OBJECT_TYPE\s*=\s*SHARED LIBRARY", imake, re.M), module

        # Host link line is the compiled baseline and nothing else.
        host_imake = files["PkgFw.edu/PkgHostMod.m/Imakefile.mk"]
        assert parse_link_with(host_imake) == HOST_LINK_WITH
        for banned in HOST_FORBIDDEN_LINK_LIBRARIES + ["libPkgAMod", "libPkgBMod"]:
            assert banned not in host_imake, banned
        assert result["integrity"]["checks"]["uuid_static_library_present"] == "ABSENT"

        # Dictionary: A(5) + B(1) + Host(1) records, Host registers only its Addin.
        dico = files["PkgFw.edu/CNext/code/dictionary/PkgFw.dico"]
        assert len([l for l in dico.splitlines() if l.strip()]) == 7
        assert "PkgHostAddin CATIAfrGeneralWksAddin libPkgHostMod" in dico
        assert dico.count("PkgHostAddin") == 1

        # IdentityCard: union; A's topology and B's navigator both present,
        # and the Host's ObjectSpecsLegacy (owner of CATLISTV_CATISpecObject.h).
        card = files["PkgFw.edu/IdentityCard/IdentityCard.xml"]
        names = re.findall(r'<prerequisite name="([^"]+)"', card)
        assert len(names) == len(set(names)) == result["prerequisite_count"]
        for expected in ("TopologicalOperators", "ObjectModelerNavigator", "ObjectSpecsLegacy"):
            assert expected in names, expected

        # Host launch files agree on one identifier.
        addin_cpp = files["PkgFw.edu/PkgHostMod.m/src/PkgHostAddin.cpp"]
        assert "MacDeclareHeader(PkgCreateCmdHdr);" in addin_cpp
        assert re.search(r'new PkgCreateCmdHdr\(\s*"PkgHostMod\.PkgCreateCmd"', addin_cpp)
        assert "TIE_CATIAfrGeneralWksAddin(PkgHostAddin);" in addin_cpp
        assert "PkgA" not in addin_cpp and "PkgB" not in addin_cpp
        cmd_h = files["PkgFw.edu/PkgHostMod.m/LocalInterfaces/PkgCreateCmd.h"]
        assert "public CATStateCommand" in cmd_h

        # No Host catalog, no toolbar Starter command, no CATRsc.
        assert not [p for p in files if p.endswith(".osm") and "Host" in p]
        assert not [p for p in files if p.endswith(".CATRsc")]
        assert "CATCmdStarter.h" not in addin_cpp
        assert "NewCommand" not in addin_cpp and "AddCommand" not in addin_cpp

        # Only the keys the Host actually uses.
        nls = files["PkgFw.edu/CNext/resources/msgcatalog/PkgFw.edu.CATNls"]
        assert len([l for l in nls.splitlines() if l.strip()]) == 19
        assert "PkgFw.edu.PkgHostAddin.Title" in nls
        assert "PkgCreateCmdHdr.Title" in nls
        assert "PkgObserveCmdHdr.Title" in nls

        # ModifyCmd handles both native tk_double and panel-visible tk_specobject.
        modify_cpp = files["PkgFw.edu/PkgHostMod.m/src/PkgModifyCmd.cpp"]
        assert "attrKind == tk_double" in modify_cpp
        assert "attrKind == tk_specobject" in modify_cpp
        assert "CreateLength(" in modify_cpp
        assert "spParm->Valuate(" in modify_cpp
        assert "KnowledgeItf" in host_imake
        assert "KnowledgeInterfaces" in names


def test_observer_command_is_read_only():
    """The C2 observer must read the tree and never change the document."""
    result = compose_package_in_memory("Pkg", generate_host=True)
    files = result["files"]
    cpp = files["PkgFw.edu/PkgHostMod.m/src/PkgObserveCmd.cpp"]
    header = files["PkgFw.edu/PkgHostMod.m/LocalInterfaces/PkgObserveCmd.h"]
    evidence_h = files["PkgFw.edu/PkgHostMod.m/LocalInterfaces/PkgEvidence.h"]

    assert "public CATStateCommand" in header
    assert "RequestDelayedDestruction()" in cpp

    # Nothing that could create, mount, persist, or destroy an object.
    for forbidden in (
        "Instanciate", "InsertInProceduralView", "->Append(", "->remove()",
        "Save(", "SaveAs", "CATDocumentServices", "->Update()",
    ):
        assert forbidden not in cpp, forbidden

    # Counts come from the tree, and the document path is read, not written.
    assert "GetDirectChildren" in cpp and "CountDirectChildrenByType" in cpp
    assert "pDoc->StorageName()" in cpp
    assert "FatherIs(child, spBody)" in cpp
    assert "FatherIs(child, spPart)" in cpp
    # The void-returning SDK call is centralised in the shared header.
    assert "GetDirectChildren(classId, children);" in evidence_h
    assert "rc = pDescendants->GetDirectChildren" not in evidence_h

    # The observer never writes a verdict: the macro decides which C2 check
    # the observation belongs to.
    unescaped = cpp.replace('\\"', '"')
    assert '"status\": \"%s\"' in unescaped or '"status"' in unescaped
    assert '"OBSERVED"' in unescaped
    assert '"NOT_EVALUATED"' in unescaped
    assert '"PASS"' not in unescaped
    assert '"FAIL"' not in unescaped
    assert '"check_id\": \"C2_observe\"' in unescaped
    for key in (
        "partbody_feature_count", "part_root_tool_count",
        "feature_in_named_partbody", "tool_under_part_root",
        "tool_inside_partbody", "feature_at_part_root",
    ):
        assert f'"{key}"' in unescaped, key

    # Shared helpers own the R28 void-return workaround and the AddRef rule.
    assert "CATTry" in evidence_h and "CATEndTry" in evidence_h
    assert "GetFather()" in evidence_h
    assert "pFather->Release();" in evidence_h

    # Two distinct StartCommand strings, one per evidence phase.
    assert result["start_command"] == 'StartCommand "PkgHostMod.PkgCreateCmd"'
    assert result["observe_start_command"] == 'StartCommand "PkgHostMod.PkgObserveCmd"'
    assert result["integrity"]["checks"]["host_observer_read_only"] == "PASS"
    # A command header is not a dictionary record.
    assert result["dico_record_count"] == 7


def test_host_create_cmd_sources():
    """The Host command follows the A/B templates' public-API patterns."""
    result = compose_package_in_memory("Pkg", generate_host=True)
    cpp = result["files"]["PkgFw.edu/PkgHostMod.m/src/PkgCreateCmd.cpp"]

    # Two instantiation sites with full catalog file literals.
    assert cpp.count("CATOsmSUHandler suHandler(") == 2
    assert 'CATUnicodeString catalogName("PkgACatalog.CATfct");' in cpp
    assert 'CATUnicodeString catalogName("PkgBCatalog.CATfct");' in cpp
    # A uses the three-argument form, B the two-argument form.
    assert "suHandler.Instanciate(spFeature, piPrtContainer, NULL)" in cpp
    assert "suHandler.Instanciate(spTool, piPrtContainer)" in cpp
    # Every Instanciate and every mount is guarded: 2 instantiate + 2 mount
    # = 4, plus 1 more for GetDirectChildren, whose SDK signature returns void
    # (CATIDescendants.h L97) so CATInternalError is the only failure signal.
    assert cpp.count("CATTry") == 5
    assert cpp.count("CATCatch(CATError, err)") == 5
    assert cpp.count("CATEndTry") == 5
    # Compile-error regression guard: GetDirectChildren returns void, so
    # assigning it to an HRESULT fails to compile (error C2440 on R28).
    assert "rc = pDescendants->GetDirectChildren" not in cpp
    assert "pDescendants->GetDirectChildren(classId, children);" in cpp
    # Mount APIs are the templates' APIs.
    assert "InsertInProceduralView(spCurrentBody)" in cpp
    assert "pPartDescendants->Append(spTool)" in cpp
    # Command boundary: ends itself, never saves, closes, or updates.
    assert "RequestDelayedDestruction()" in cpp
    for forbidden in ("->Save(", "CATDocumentServices", "->Update()", "CAADateStamp"):
        assert forbidden not in cpp, forbidden
    # The only remove() is B's own template rollback of an unmounted B.
    assert cpp.count("->remove()") == 1
    assert "spLifeCycle->remove()" in cpp
    # Host does not include or reference A/B implementation code.
    for forbidden in ("PkgAFeatureBuild", "PkgBToolNavigate", "CATIBuild", "CATIBuildShape"):
        assert forbidden not in cpp, forbidden
    # Observed values come from the tree.
    assert 'GetDirectChildren(classId, children)' in cpp
    assert '->GetType()' in cpp
    assert 'GetFather()' in cpp
    # C1 evidence schema: no summary field, every expected key present.
    # The C++ source carries the JSON inside escaped string literals, so
    # unescape before comparing.
    unescaped = cpp.replace('\\"', '"')
    assert '"schema_version": "2.0"' in unescaped
    assert '"schema_kind": "ab_coexistence_check"' in unescaped
    assert '"check_id": "C1_coexist"' in unescaped
    assert '"required_for_framework_e5": true' in unescaped
    for key in (
        "document_count", "partbody_feature_count", "part_root_tool_count",
        "feature_in_named_partbody", "tool_under_part_root",
        "tool_inside_partbody", "feature_at_part_root",
    ):
        # once in expected, once in observed
        assert unescaped.count(f'"{key}"') == 2, key
    assert "overall_status" not in unescaped
    assert '"NOT_EVALUATED"' in unescaped and '"PASS"' in unescaped and '"FAIL"' in unescaped


def test_client_id_recovery_from_merged_sources():
    """build.py must recover each catalog's client id from the merged tree.

    The merged framework holds four CATOsmSUHandler call sites (A, B, and two
    in the Host). The catalog compiler must still return A's id for A's
    catalog and B's id for B's catalog.
    """
    result = compose_package_in_memory("Pkg", generate_host=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        for rel, content in result["files"].items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        fw_dir = root / "PkgFw.edu"
        a_id = build._extract_client_id_from_sources(fw_dir, "PkgACatalog.CATfct")
        b_id = build._extract_client_id_from_sources(fw_dir, "PkgBCatalog.CATfct")
        assert a_id == "PkgAClientId", a_id
        assert b_id == "PkgBClientId", b_id


def test_integrity_rejects_polluted_host_link():
    """A Host link line that gains a forbidden library must be rejected."""
    host = render_host_module_files("Pkg")
    base = compose_package_in_memory("Pkg", generate_host=True)
    for pollute in ("CATTopologicalOperators", "CATObjectModelerNavigator", "libPkgAMod"):
        files = dict(base["files"])
        path = "PkgFw.edu/PkgHostMod.m/Imakefile.mk"
        files[path] = files[path].replace("CATViz\n", f"CATViz \\\n{pollute}\n")
        assert pollute in parse_link_with(files[path]), pollute
        try:
            check_host_integrity(
                files, host,
                a_module="PkgAMod.m", b_module="PkgBMod.m", dico_record_count=5,
            )
            raise AssertionError(f"integrity must reject {pollute}")
        except ValueError as exc:
            assert "integrity" in str(exc) and pollute in str(exc)


def test_integrity_rejects_bad_registration_and_routes():
    host = render_host_module_files("Pkg")
    base = compose_package_in_memory("Pkg", generate_host=True)

    # Two MODULES lines instead of three.
    files = dict(base["files"])
    files["PkgFw.edu/Imakefile.mk"] = "MODULES += PkgAMod\nMODULES += PkgBMod\n"
    try:
        check_host_integrity(files, host, a_module="PkgAMod.m", b_module="PkgBMod.m", dico_record_count=5)
        raise AssertionError("integrity must reject a two-module framework")
    except ValueError as exc:
        assert "registers" in str(exc)

    # Four dictionary records instead of five.
    try:
        check_host_integrity(dict(base["files"]), host, a_module="PkgAMod.m", b_module="PkgBMod.m", dico_record_count=4)
        raise AssertionError("integrity must reject a four-record dictionary")
    except ValueError as exc:
        assert "4 records" in str(exc)

    # Dropping a legacy route, reordering, or adding an unknown mode fails.
    for bad in (
        ["part", "partbody", "package"],
        ["partbody", "package"],
        ["partbody", "part", "package", "other"],
    ):
        try:
            check_host_integrity(
                dict(base["files"]), host,
                a_module="PkgAMod.m", b_module="PkgBMod.m", dico_record_count=5,
                supported_mount_modes=bad,
            )
            raise AssertionError(f"integrity must reject routes {bad}")
        except ValueError as exc:
            assert "SUPPORTED_MOUNT_MODES" in str(exc)

    # Legacy routes, with package appended, pass.
    registered = check_host_integrity(
        dict(base["files"]), host,
        a_module="PkgAMod.m", b_module="PkgBMod.m", dico_record_count=5,
        supported_mount_modes=["partbody", "part", "package"],
    )
    assert registered["checks"]["legacy_routes"] == "PASS"

    # The original two-route list still passes.
    ok = check_host_integrity(
        dict(base["files"]), host,
        a_module="PkgAMod.m", b_module="PkgBMod.m", dico_record_count=5,
        supported_mount_modes=list(SUPPORTED_MOUNT_MODES),
    )
    assert ok["checks"]["legacy_routes"] == "PASS"


def test_routes_and_ownership_rules_unchanged():
    registered = generate_custom_tool("/mock", "Pkg", "package", dry_run=True)
    assert registered["mount_mode"] == "package"
    assert registered["mount_mode_registered"] is True
    assert registered["framework_e5"] == "NOT_EVALUATED"
    assert registered["proves_runtime"] is False
    assert SUPPORTED_MOUNT_MODES == ("partbody", "part", "package")
    # The in-memory composer is not the registered entry.
    unregistered = compose_package_in_memory("Pkg", generate_host=True)
    assert unregistered["mount_mode_registered"] is False

    try:
        compose_package_in_memory(
            "Pkg",
            host_identity_card=HOST_CARD.replace(
                'name="Dialog"', 'name="ObjectModelerNavigator"',
            ),
            host_dico=HOST_DICO,
        )
        raise AssertionError("Host must not own B's navigator prerequisite")
    except PackageRuleError:
        pass

    try:
        render_host_module_files("Pkg", a_startup="Same", b_startup="Same")
        raise AssertionError("Host must not share a StartUp between A and B")
    except ValueError:
        pass


def main():
    tests = [
        test_caller_supplied_host_unchanged,
        test_generated_host_package,
        test_host_create_cmd_sources,
        test_observer_command_is_read_only,
        test_client_id_recovery_from_merged_sources,
        test_integrity_rejects_polluted_host_link,
        test_integrity_rejects_bad_registration_and_routes,
        test_routes_and_ownership_rules_unchanged,
    ]
    for test in tests:
        test()
        print(f"  ok  {test.__name__}")
    print(f"Package orchestrator: {len(tests)}/{len(tests)} tests passed.")
    return True


if __name__ == "__main__":
    if not main():
        sys.exit(1)
