#!/usr/bin/env python3
"""
Unit Tests for CATIA CAA Mechanical Form Feature Developer (Mode A)
===================================================================
Tests `form_feature_developer.py::generate_form_feature`.
Verifies complete generation, B28 link libraries, OSM inheritance,
interface registrations, and clean architecture decoupling.
"""

from pathlib import Path
import sys
import tempfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from form_feature_developer import generate_form_feature  # noqa: E402


total = passed = 0


def test(name, fn):
    global total, passed
    total += 1
    try:
        fn()
        passed += 1
        print(f"  PASS: {name}")
    except Exception as e:
        print(f"  FAIL: {name} - {e}")
        import traceback
        traceback.print_exc()


def test_dry_run_generation():
    res = generate_form_feature(
        workspace_dir="/mock/workspace",
        feature_name="CAATestPad",
        dry_run=True,
    )
    assert res["ok"] is True
    assert res["mount_mode"] == "partbody"
    assert res["super_type"] == "MechanicalFormFeature#65@MechMod.feat"
    assert res["files_count"] == 18
    assert any("CAATestPadBuild.cpp" in p for p in res["files_generated"])
    assert any("CAATestPadBuildShape.cpp" in p for p in res["files_generated"])
    assert any("CAATestPadAlgorithm.cpp" in p for p in res["files_generated"])
    assert any("CAATestPadParmPublisher.cpp" in p for p in res["files_generated"])
    assert any("CAATestPadEdit.cpp" in p for p in res["files_generated"])
    assert "CATIParmPublisher" in res["interfaces"]
    assert "CATIEdit" in res["interfaces"]


def test_real_file_generation_and_structure():
    with tempfile.TemporaryDirectory() as tmpdir:
        res = generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAAPlateSolid",
            framework_name="CAAPlateFw",
            module_name="CAAPlateMod.m",
            catalog_name="CAAPlateCat",
        )
        assert res["ok"] is True
        fw_dir = Path(tmpdir) / "CAAPlateFw.edu"
        assert (fw_dir / "IdentityCard" / "IdentityCard.xml").is_file()
        assert (fw_dir / "CAAPlateMod.m" / "Imakefile.mk").is_file()
        assert (fw_dir / "CNext" / "code" / "dictionary" / "CAAPlateFw.dico").is_file()
        assert (fw_dir / "CNext" / "resources" / "graphic" / "CAAPlateCat.osm").is_file()

        # Check LocalInterfaces
        local_dir = fw_dir / "CAAPlateMod.m" / "LocalInterfaces"
        assert (local_dir / "CAAPlateSolidAlgorithm.h").is_file()
        assert (local_dir / "CAAPlateSolidBuildShape.h").is_file()
        assert (local_dir / "CAAPlateSolidBuild.h").is_file()
        assert (local_dir / "CAAPlateSolidProperties.h").is_file()
        assert (local_dir / "CAAPlateSolidCreateCmd.h").is_file()
        assert (local_dir / "CAAPlateSolidParmPublisher.h").is_file()
        assert (local_dir / "CAAPlateSolidEdit.h").is_file()

        # Check src
        src_dir = fw_dir / "CAAPlateMod.m" / "src"
        assert (src_dir / "CAAPlateSolidAlgorithm.cpp").is_file()
        assert (src_dir / "CAAPlateSolidBuildShape.cpp").is_file()
        assert (src_dir / "CAAPlateSolidBuild.cpp").is_file()
        assert (src_dir / "CAAPlateSolidProperties.cpp").is_file()
        assert (src_dir / "CAAPlateSolidCreateCmd.cpp").is_file()
        assert (src_dir / "CAAPlateSolidParmPublisher.cpp").is_file()
        assert (src_dir / "CAAPlateSolidEdit.cpp").is_file()


def test_osm_inheritance_and_no_catalog_manager():
    with tempfile.TemporaryDirectory() as tmpdir:
        generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAAStudSolid",
        )
        osm_path = Path(tmpdir) / "CAAStudSolidFw.edu" / "CNext" / "resources" / "graphic" / "CAAStudSolidCatalog.osm"
        content = osm_path.read_text(encoding="utf-8")
        assert "feature `CAAStudSolid` MechanicalFormFeature#65@`MechMod.feat` #startup #backup_startup(`FeatureBackUpGeoElem3D`#110@`MechMod.feat`)" in content
        assert "catalog_manager" not in content, "Mode A Form Feature must NOT declare catalog_manager"


def test_dico_interfaces():
    with tempfile.TemporaryDirectory() as tmpdir:
        generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAABoltSolid",
        )
        dico_path = Path(tmpdir) / "CAABoltSolidFw.edu" / "CNext" / "code" / "dictionary" / "CAABoltSolidFw.dico"
        content = dico_path.read_text(encoding="utf-8")
        assert "CAABoltSolid    CATIBuild                   libCAABoltSolidMod" in content
        assert "CAABoltSolid    CATIBuildShape              libCAABoltSolidMod" in content
        assert "CAABoltSolid    CATIShapeFeatureProperties  libCAABoltSolidMod" in content
        assert "CAABoltSolid    CATIParmPublisher           libCAABoltSolidMod" in content
        assert "CAABoltSolid    CATIEdit                    libCAABoltSolidMod" in content
        assert "CATIPrtProceduralView" not in content


def test_dico_filename_is_bare_framework_name():
    """The dictionary file must NOT carry the .edu suffix.

    CNEXT does not resolve `<name>.edu.dico` under CATDictionaryPath. A
    suffixed name builds, compiles the catalog, and still registers nothing:
    every interface record in the file is silently ignored, so the feature
    does not appear in the tree and StartCommand cannot find its commands.
    This was a real defect; assert the rule so it cannot come back.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        for fw in ("CAANutSolidFw.edu", "CAANutSolidFw"):
            generate_form_feature(
                workspace_dir=tmpdir,
                feature_name="CAANutSolid",
                framework_name=fw,
            )
            dict_dir = Path(tmpdir) / "CAANutSolidFw.edu" / "CNext" / "code" / "dictionary"
            names = sorted(p.name for p in dict_dir.glob("*.dico"))
            assert names == ["CAANutSolidFw.dico"], names


def test_link_with_and_identity_card():
    with tempfile.TemporaryDirectory() as tmpdir:
        generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAAPinSolid",
        )
        imake_path = Path(tmpdir) / "CAAPinSolidFw.edu" / "CAAPinSolidMod.m" / "Imakefile.mk"
        content = imake_path.read_text(encoding="utf-8")
        # Must link topological operators & geometric objects for solid features
        assert "TopologicalOperators" in content
        assert "GeometricObjects" in content
        assert "CATMecModInterfaces" in content or "MecModInterfaces" in content

        ic_path = Path(tmpdir) / "CAAPinSolidFw.edu" / "IdentityCard" / "IdentityCard.xml"
        ic_content = ic_path.read_text(encoding="utf-8")
        assert 'name="ObjectSpecsModeler"' in ic_content
        assert 'name="MecModInterfaces"' in ic_content
        assert 'name="TopologicalOperators"' in ic_content


def test_cpp_source_contracts():
    with tempfile.TemporaryDirectory() as tmpdir:
        generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAAStepSolid",
            boolean_type="CATBoolRemoval",
        )
        src_dir = Path(tmpdir) / "CAAStepSolidFw.edu" / "CAAStepSolidMod.m" / "src"

        # BuildShape: builds local shape Topo C, DeleteScope, StoreProcReport(..., 0)
        bs_cpp = (src_dir / "CAAStepSolidBuildShape.cpp").read_text(encoding="utf-8")
        assert "DeleteScope()" in bs_cpp
        assert "CAAStepSolidAlgorithm::Compute" in bs_cpp
        assert "NoCopy" in bs_cpp
        assert "StoreProcReport" in bs_cpp

        # Build: dual branch (first feature vs subsequent feature)
        b_cpp = (src_dir / "CAAStepSolidBuild.cpp").read_text(encoding="utf-8")
        assert "piGeomFactory->CreateBody()" in b_cpp
        assert "pResultBody->AddDomain" in b_cpp
        assert "CATCreateDynBoolean" in b_cpp
        assert "Copy" in b_cpp
        assert "StoreProcReport" in b_cpp

        # CreateCmd: mounts into PartBody
        cmd_cpp = (src_dir / "CAAStepSolidCreateCmd.cpp").read_text(encoding="utf-8")
        assert "CATOsmSUHandler" in cmd_cpp
        assert "CATIPrtProceduralView" in cmd_cpp
        assert "InsertInProceduralView" in cmd_cpp


def test_custom_parameters():
    """Panel-visible parameters become specobject + CATICkeParm by default."""
    with tempfile.TemporaryDirectory() as tmpdir:
        custom_params = [
            {"name": "Radius", "type": "double", "default": 12.5},
            {"name": "StepCount", "type": "int", "default": 4},
            {"name": "Label", "type": "string", "default": "V1"},
        ]
        generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAACylinderSolid",
            parameters=custom_params,
        )
        osm = (Path(tmpdir) / "CAACylinderSolidFw.edu" / "CNext" / "resources" / "graphic" / "CAACylinderSolidCatalog.osm").read_text(encoding="utf-8")
        assert "specobject `Radius` #in" in osm
        assert "specobject `StepCount` #in" in osm
        assert "specobject `Label` #in" in osm
        # CATParmPublisherAdapter needs this attribute or Append silently no-ops.
        assert "component `components` #list" in osm
        # #in controls update propagation; a #out declaration would stop
        # CATIBuild dispatch. Only declaration lines count, not comments.
        decls = [ln for ln in osm.splitlines() if "`" in ln and not ln.strip().startswith("//")]
        assert decls, "expected attribute declarations in the catalog"
        assert all("#out" not in ln for ln in decls)

        cmd_cpp = (Path(tmpdir) / "CAACylinderSolidFw.edu" / "CAACylinderSolidMod.m" / "src" / "CAACylinderSolidCreateCmd.cpp").read_text(encoding="utf-8")
        # CreateLength takes MKS metres; the default is authored in mm.
        assert "CreateLength(CATUnicodeString(\"Radius\"), 12.5 / 1000.0)" in cmd_cpp
        assert "CreateInteger(CATUnicodeString(\"StepCount\"), 4)" in cmd_cpp
        assert "CreateString(CATUnicodeString(\"Label\"), CATUnicodeString(\"V1\"))" in cmd_cpp
        # SetInteger/SetDouble on a specobject attribute throws and aborts the
        # whole write-back, so they must not appear for panel-visible params.
        assert "SetDouble(pKey" not in cmd_cpp
        assert "SetInteger(pKey" not in cmd_cpp
        assert "SetString(pKey" not in cmd_cpp

        bs_cpp = (Path(tmpdir) / "CAACylinderSolidFw.edu" / "CAACylinderSolidMod.m" / "src" / "CAACylinderSolidBuildShape.cpp").read_text(encoding="utf-8")
        # Reads must go through the CATICkeParm; AsReal() returns SI metres.
        assert "spVal->AsReal() * 1000.0" in bs_cpp
        assert "spVal->AsInteger()" in bs_cpp
        assert "spVal->AsString()" in bs_cpp
        assert "GetDouble(pKey)" not in bs_cpp

        h = (Path(tmpdir) / "CAACylinderSolidFw.edu" / "CAACylinderSolidMod.m" / "LocalInterfaces" / "CAACylinderSolidAlgorithm.h").read_text(encoding="utf-8")
        assert "double Radius;" in h
        assert "int StepCount;" in h
        assert "CATUnicodeString Label;" in h


def test_panel_invisible_parameters_keep_native_types():
    """panel_visible=False keeps the native OSM type and Get/SetXxx access."""
    with tempfile.TemporaryDirectory() as tmpdir:
        params = [
            {"name": "Radius", "type": "double", "default": 12.5, "panel_visible": False},
            {"name": "StepCount", "type": "int", "default": 4, "panel_visible": False},
            {"name": "Label", "type": "string", "default": "V1", "panel_visible": False},
        ]
        generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAANativeSolid",
            parameters=params,
        )
        osm = (Path(tmpdir) / "CAANativeSolidFw.edu" / "CNext" / "resources" / "graphic" / "CAANativeSolidCatalog.osm").read_text(encoding="utf-8")
        assert "double `Radius` #in" in osm
        assert "int `StepCount` #in" in osm
        assert "string `Label` #in" in osm
        assert "specobject" not in osm

        cmd_cpp = (Path(tmpdir) / "CAANativeSolidFw.edu" / "CAANativeSolidMod.m" / "src" / "CAANativeSolidCreateCmd.cpp").read_text(encoding="utf-8")
        assert "SetDouble(pKey, 12.5)" in cmd_cpp
        assert "SetInteger(pKey, 4)" in cmd_cpp
        assert 'SetString(pKey, CATUnicodeString("V1"))' in cmd_cpp
        assert "CreateLength" not in cmd_cpp

        # Nothing is panel-visible, so the publisher attribute table is empty.
        pp_cpp = (Path(tmpdir) / "CAANativeSolidFw.edu" / "CAANativeSolidMod.m" / "src" / "CAANativeSolidParmPublisher.cpp").read_text(encoding="utf-8")
        assert '"Radius"' not in pp_cpp
        assert '"StepCount"' not in pp_cpp


def test_parm_publisher_and_edit_contracts():
    """The two new interfaces must be generated with the documented contracts."""
    with tempfile.TemporaryDirectory() as tmpdir:
        generate_form_feature(
            workspace_dir=tmpdir,
            feature_name="CAAEditSolid",
            parameters=[{"name": "Radius", "type": "double", "default": 5.0}],
        )
        fw = Path(tmpdir) / "CAAEditSolidFw.edu" / "CAAEditSolidMod.m"

        pp_cpp = (fw / "src" / "CAAEditSolidParmPublisher.cpp").read_text(encoding="utf-8")
        # Adapter must be consulted first or Knowledge-managed parameters vanish.
        assert "CATParmPublisherAdapter::GetDirectChildren" in pp_cpp
        assert 'TIE_CATIParmPublisher(CAAEditSolidParmPublisher)' in pp_cpp
        assert '"Radius",' in pp_cpp

        edit_cpp = (fw / "src" / "CAAEditSolidEdit.cpp").read_text(encoding="utf-8")
        assert "TIE_CATIEdit(CAAEditSolidEdit)" in edit_cpp
        assert "new CAAEditSolidCreateCmd(pFeature)" in edit_cpp
        # CATIEdit.h: GetInPanelEditor "Must return NULL."
        assert "GetInPanelEditor" in edit_cpp
        assert edit_cpp.count("return NULL;") >= 2

        # Edit mode must not instantiate a second feature.
        cmd_cpp = (fw / "src" / "CAAEditSolidCreateCmd.cpp").read_text(encoding="utf-8")
        assert "_pEditedFeature != NULL" in cmd_cpp
        assert "ApplyEditToFeature()" in cmd_cpp
        assert "LoadEditedValues()" in cmd_cpp
        # The write-back must re-valuate the parm, never the declared default.
        assert "spParm->Valuate(m_Radius / 1000.0)" in cmd_cpp

        cmd_h = (fw / "LocalInterfaces" / "CAAEditSolidCreateCmd.h").read_text(encoding="utf-8")
        assert "double m_Radius;" in cmd_h


def test_invalid_names_and_bool_type():
    try:
        generate_form_feature("/mock", "123InvalidName")
        assert False, "Should raise ValueError on invalid name"
    except ValueError:
        pass

    try:
        generate_form_feature("/mock", "ValidName", boolean_type="InvalidBool")
        assert False, "Should raise ValueError on invalid boolean type"
    except ValueError:
        pass


def main():
    print("Running test_form_feature_developer...")
    test("Dry run generation", test_dry_run_generation)
    test("Real file generation and folder structure", test_real_file_generation_and_structure)
    test("OSM inheritance and no catalog_manager", test_osm_inheritance_and_no_catalog_manager)
    test("Dico interfaces manifest", test_dico_interfaces)
    test("Dico filename is bare framework name", test_dico_filename_is_bare_framework_name)
    test("Imakefile LINK_WITH and IdentityCard", test_link_with_and_identity_card)
    test("C++ source implementation contracts", test_cpp_source_contracts)
    test("Custom parameters injection", test_custom_parameters)
    test("Panel-invisible parameters keep native types", test_panel_invisible_parameters_keep_native_types)
    test("ParmPublisher and Edit contracts", test_parm_publisher_and_edit_contracts)
    test("Invalid name and boolean type defense", test_invalid_names_and_bool_type)

    print(f"\nForm Feature Developer: {passed}/{total} tests passed.")
    return passed == total


if __name__ == "__main__":
    if not main():
        sys.exit(1)
