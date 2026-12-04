#!/usr/bin/env python3
"""
Unit Tests for CATIA CAA Independent Tool Object Developer (Mode B)
===================================================================
Tests `tool_object_developer.py::generate_tool_object`.
Verifies Part-root mounting, SpecTree navigation, and strict negative
assertions ensuring topological/build interfaces are NEVER generated.
"""

from pathlib import Path
import sys
import tempfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from tool_object_developer import generate_tool_object, render_tool_object_files  # noqa: E402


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
    res = generate_tool_object(
        workspace_dir="/mock/workspace",
        tool_name="CADETestConfig",
        dry_run=True,
    )
    assert res["ok"] is True
    assert res["mount_mode"] == "part"
    assert res["super_type"] == "MechanicalSet@MechMod.feat"
    assert res["files_count"] == 8
    assert any("CADETestConfigNavigate.cpp" in p for p in res["files_generated"])
    assert any("CADETestConfigCreateCmd.cpp" in p for p in res["files_generated"])
    # Negative assertions
    assert not any("Build" in p for p in res["files_generated"])
    assert not any("Algorithm" in p for p in res["files_generated"])


def test_real_file_generation_and_structure():
    with tempfile.TemporaryDirectory() as tmpdir:
        res = generate_tool_object(
            workspace_dir=tmpdir,
            tool_name="CADEAssistantTool",
            framework_name="CADEAssistantFw",
            module_name="CADEAssistantMod.m",
            catalog_name="CADEAssistantCat",
        )
        assert res["ok"] is True
        fw_dir = Path(tmpdir) / "CADEAssistantFw.edu"
        assert (fw_dir / "IdentityCard" / "IdentityCard.xml").is_file()
        assert (fw_dir / "CADEAssistantMod.m" / "Imakefile.mk").is_file()
        assert (fw_dir / "CNext" / "code" / "dictionary" / "CADEAssistantFw.edu.dico").is_file()
        assert (fw_dir / "CNext" / "resources" / "graphic" / "CADEAssistantCat.osm").is_file()

        local_dir = fw_dir / "CADEAssistantMod.m" / "LocalInterfaces"
        assert (local_dir / "CADEAssistantToolNavigate.h").is_file()
        assert (local_dir / "CADEAssistantToolCreateCmd.h").is_file()
        assert not (local_dir / "CADEAssistantToolBuild.h").exists()
        assert not (local_dir / "CADEAssistantToolBuildShape.h").exists()

        src_dir = fw_dir / "CADEAssistantMod.m" / "src"
        assert (src_dir / "CADEAssistantToolNavigate.cpp").is_file()
        assert (src_dir / "CADEAssistantToolCreateCmd.cpp").is_file()
        assert not (src_dir / "CADEAssistantToolBuild.cpp").exists()
        assert not (src_dir / "CADEAssistantToolBuildShape.cpp").exists()


def test_negative_topological_assertions():
    with tempfile.TemporaryDirectory() as tmpdir:
        generate_tool_object(
            workspace_dir=tmpdir,
            tool_name="CADENonTopoTool",
        )
        fw_dir = Path(tmpdir) / "CADENonTopoToolFw.edu"
        imake_content = (fw_dir / "CADENonTopoToolMod.m" / "Imakefile.mk").read_text(encoding="utf-8")

        # Must NOT link topological operators or geometry creation
        assert "TopologicalOperators" not in imake_content
        assert "GeometricObjects" not in imake_content
        assert "CATTopologicalObjects" not in imake_content

        # Dictionary must NOT register build interfaces
        dico_content = (fw_dir / "CNext" / "code" / "dictionary" / "CADENonTopoToolFw.edu.dico").read_text(encoding="utf-8")
        assert "CATIBuild" not in dico_content
        assert "CATIBuildShape" not in dico_content
        assert "CATIShapeFeatureProperties" not in dico_content
        assert "CATINavigateObject" in dico_content
        assert "CATIParmPublisher" not in dico_content


def test_osm_inheritance_set_and_element():
    with tempfile.TemporaryDirectory() as tmpdir:
        # 1. MechanicalSet (default)
        generate_tool_object(
            workspace_dir=tmpdir,
            tool_name="CADESetTool",
            tool_type="set",
        )
        osm_set = (Path(tmpdir) / "CADESetToolFw.edu" / "CNext" / "resources" / "graphic" / "CADESetToolCatalog.osm").read_text(encoding="utf-8")
        assert "feature `CADESetTool` MechanicalSet@`MechMod.feat` #startup" in osm_set
        assert "int `ToolEnabled` #in" in osm_set
        assert "string `ConfigVersion` #in" in osm_set
        assert "MechanicalFormFeature" not in osm_set

        # 2. MechanicalElement
        generate_tool_object(
            workspace_dir=tmpdir,
            tool_name="CADEElementTool",
            tool_type="element",
        )
        osm_elem = (Path(tmpdir) / "CADEElementToolFw.edu" / "CNext" / "resources" / "graphic" / "CADEElementToolCatalog.osm").read_text(encoding="utf-8")
        assert "feature `CADEElementTool` MechanicalElement@`MechMod.feat` #startup" in osm_elem
        assert "MechanicalFormFeature" not in osm_elem


def test_cpp_source_part_root_mount_and_rollback():
    with tempfile.TemporaryDirectory() as tmpdir:
        generate_tool_object(
            workspace_dir=tmpdir,
            tool_name="CADEMountTool",
        )
        src_dir = Path(tmpdir) / "CADEMountToolFw.edu" / "CADEMountToolMod.m" / "src"

        # Navigate.cpp: SpecTree expansion
        nav_cpp = (src_dir / "CADEMountToolNavigate.cpp").read_text(encoding="utf-8")
        assert "CATINavigateObject" in nav_cpp
        assert "CATIDescendants" in nav_cpp
        assert "GetDirectChildren" in nav_cpp

        # CreateCmd.cpp: Part root mount via CATIDescendants::Append and rollback
        cmd_cpp = (src_dir / "CADEMountToolCreateCmd.cpp").read_text(encoding="utf-8")
        assert "CATIDescendants" in cmd_cpp
        assert "pPartDescendants->Append(spTool)" in cmd_cpp
        assert "LifeCycleObject" in cmd_cpp
        assert "remove()" in cmd_cpp
        assert "InsertInProceduralView" not in cmd_cpp, "Must NOT insert into procedural view"


def test_render_tool_object_files_does_not_write():
    with tempfile.TemporaryDirectory() as tmpdir:
        before = set(Path(tmpdir).rglob("*"))
        files = render_tool_object_files(
            tool_name="CADEMemoryTool",
            framework_name="PkgFw",
            module_name="PkgBMod.m",
            catalog_name="PkgBCatalog",
            client_id="PkgBClientId",
            tool_type="element",
        )
        after = set(Path(tmpdir).rglob("*"))
        assert after == before, "render_tool_object_files must not create files"
        assert len(files) == 8
        osm_key = "PkgFw.edu/CNext/resources/graphic/PkgBCatalog.osm"
        assert "MechanicalElement@`MechMod.feat`" in files[osm_key]
        assert "#backup_startup" not in files[osm_key]
        assert "CATIBuild" not in files["PkgFw.edu/CNext/code/dictionary/PkgFw.edu.dico"]
        assert "TopologicalOperators" not in files["PkgFw.edu/PkgBMod.m/Imakefile.mk"]

        dry = generate_tool_object(
            workspace_dir="/mock/workspace",
            tool_name="CADEMemoryTool",
            framework_name="PkgFw",
            module_name="PkgBMod.m",
            catalog_name="PkgBCatalog",
            client_id="PkgBClientId",
            tool_type="element",
            dry_run=True,
        )
        assert dry["files_count"] == len(files)
        assert dry["super_type"] == "MechanicalElement@MechMod.feat"
        assert "files" not in dry


def test_invalid_names_and_types():
    try:
        generate_tool_object("/mock", "Invalid-Name")
        assert False, "Should raise ValueError on invalid name"
    except ValueError:
        pass

    try:
        generate_tool_object("/mock", "ValidName", tool_type="unsupported_type")
        assert False, "Should raise ValueError on invalid tool_type"
    except ValueError:
        pass


def main():
    print("Running test_tool_object_developer...")
    test("Dry run generation", test_dry_run_generation)
    test("Real file generation and folder structure", test_real_file_generation_and_structure)
    test("Strict negative topological assertions", test_negative_topological_assertions)
    test("OSM inheritance for set and element types", test_osm_inheritance_set_and_element)
    test("C++ Part-root mount and rollback contracts", test_cpp_source_part_root_mount_and_rollback)
    test("Invalid name and type defense", test_invalid_names_and_types)
    test("In-memory render writes nothing", test_render_tool_object_files_does_not_write)

    print(f"\nTool Object Developer: {passed}/{total} tests passed.")
    return passed == total


if __name__ == "__main__":
    if not main():
        sys.exit(1)
