#!/usr/bin/env python3
"""
Unit Tests for CATIA CAA Tool Mount Selector Facade (MFF-3.2d)
==============================================================
Tests `mount_selector.py::generate_custom_tool` and `list_supported_mount_modes`.
Verifies strict explicit mode routing, coexistence of Mode A & Mode B
in a single workspace, and non-guessing error boundaries.
"""

from pathlib import Path
import sys
import tempfile

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from mount_selector import (  # noqa: E402
    generate_custom_tool,
    list_supported_mount_modes,
)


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


def test_list_supported_mount_modes():
    modes = list_supported_mount_modes()
    assert modes == ["partbody", "part", "package"]


def test_route_mode_a_partbody():
    res = generate_custom_tool(
        workspace_dir="/mock",
        name="CAAPartBodyFeature",
        mount_mode="partbody",
        dry_run=True,
    )
    assert res["ok"] is True
    assert res["mount_mode"] == "partbody"
    assert "CATIBuild" in res["interfaces"]
    assert "CATIBuildShape" in res["interfaces"]


def test_route_mode_b_part():
    res = generate_custom_tool(
        workspace_dir="/mock",
        name="CAAPartRootTool",
        mount_mode="part",
        dry_run=True,
    )
    assert res["ok"] is True
    assert res["mount_mode"] == "part"
    assert "CATINavigateObject" in res["interfaces"]
    assert "CATIBuild" not in res["interfaces"]
    assert "CATIBuildShape" not in res["interfaces"]


def test_strict_rejection_of_unspecified_or_invalid_modes():
    # None
    try:
        generate_custom_tool("/mock", "TestTool", mount_mode=None)  # type: ignore
        assert False, "Should raise ValueError on None"
    except ValueError as e:
        assert "forbidden" in str(e).lower() or "explicit" in str(e).lower()

    # Empty string
    try:
        generate_custom_tool("/mock", "TestTool", mount_mode="")
        assert False, "Should raise ValueError on empty string"
    except ValueError as e:
        assert "explicitly specified" in str(e)

    # Invalid mode string
    try:
        generate_custom_tool("/mock", "TestTool", mount_mode="unknown_mode")
        assert False, "Should raise ValueError on unknown mode"
    except ValueError as e:
        assert "Unsupported mount_mode 'unknown_mode'" in str(e)


def test_coexistence_in_single_workspace():
    with tempfile.TemporaryDirectory() as tmpdir:
        # 1. Mount Mode A (PartBody Feature)
        res_a = generate_custom_tool(
            workspace_dir=tmpdir,
            name="CAADateStampSolid",
            mount_mode="partbody",
            framework_name="CAAMechanicalFw",
            module_name="CAADateStampMod.m",
            catalog_name="CAADateStampCatalog",
        )
        assert res_a["ok"] is True

        # 2. Mount Mode B (Part Root Tool Object)
        res_b = generate_custom_tool(
            workspace_dir=tmpdir,
            name="CAADateStampSettings",
            mount_mode="part",
            framework_name="CAAToolsFw",
            module_name="CAASettingsMod.m",
            catalog_name="CAASettingsCatalog",
        )
        assert res_b["ok"] is True

        ws = Path(tmpdir)
        # Check both frameworks exist independently
        assert (ws / "CAAMechanicalFw.edu" / "CAADateStampMod.m" / "LocalInterfaces" / "CAADateStampSolidBuild.h").is_file()
        assert (ws / "CAAToolsFw.edu" / "CAASettingsMod.m" / "LocalInterfaces" / "CAADateStampSettingsNavigate.h").is_file()

        # Both OSM catalogs exist
        assert (ws / "CAAMechanicalFw.edu" / "CNext" / "resources" / "graphic" / "CAADateStampCatalog.osm").is_file()
        assert (ws / "CAAToolsFw.edu" / "CNext" / "resources" / "graphic" / "CAASettingsCatalog.osm").is_file()


def test_package_route_dry_run_and_write():
    # Windows treats "/mock" as "D:\\mock", which may already exist, so a
    # disposable directory is the only reliable "dry-run wrote nothing" proof.
    with tempfile.TemporaryDirectory() as dry_root:
        dry = generate_custom_tool(
            workspace_dir=dry_root,
            name="EntryPkg",
            mount_mode="package",
            dry_run=True,
        )
        assert dry["ok"] is True
        assert dry["mount_mode"] == "package"
        assert dry["generated_by_cade"] is True
        assert dry["mount_mode_registered"] is True
        assert dry["framework_e5"] == "NOT_EVALUATED"
        assert dry["proves_runtime"] is False
        assert dry["framework_name"] == "EntryPkgFw.edu"
        assert dry["modules"] == {
            "A": "EntryPkgAMod.m",
            "B": "EntryPkgBMod.m",
            "Host": "EntryPkgHostMod.m",
        }
        assert all(Path(path).is_absolute() for path in dry["files_generated"])
        assert not (Path(dry_root) / "EntryPkgFw.edu").exists()

    try:
        generate_custom_tool(
            "/mock", "EntryPkg", mount_mode="package", include_probe=True, dry_run=True,
        )
        assert False, "package must reject include_probe"
    except ValueError as exc:
        assert "include_probe" in str(exc)

    try:
        generate_custom_tool(
            "/mock", "EntryPkg", mount_mode="package",
            framework_name="OtherFw", dry_run=True,
        )
        assert False, "package must reject an explicit framework"
    except ValueError as exc:
        assert "framework_name" in str(exc)

    with tempfile.TemporaryDirectory() as tmpdir:
        written = generate_custom_tool(
            workspace_dir=tmpdir,
            name="EntryPkg",
            mount_mode="package",
            framework_name="MyFramework",
            module_name="MyModule.m",
        )
        assert written["mount_mode_registered"] is True
        assert written["framework_e5"] == "NOT_EVALUATED"
        assert written["proves_runtime"] is False
        fw = Path(tmpdir) / "EntryPkgFw.edu"
        assert (fw / "EntryPkgAMod.m" / "Imakefile.mk").is_file()
        assert (fw / "EntryPkgBMod.m" / "Imakefile.mk").is_file()
        assert (fw / "EntryPkgHostMod.m" / "Imakefile.mk").is_file()
        assert all(Path(path).is_absolute() for path in written["files_generated"])


def main():
    print("Running test_mount_selector...")
    test("List supported mount modes", test_list_supported_mount_modes)
    test("Route to Mode A (partbody)", test_route_mode_a_partbody)
    test("Route to Mode B (part)", test_route_mode_b_part)
    test("Strict rejection of unspecified or invalid modes", test_strict_rejection_of_unspecified_or_invalid_modes)
    test("Coexistence of Mode A & B in single workspace", test_coexistence_in_single_workspace)
    test("Registered package route without runtime claim", test_package_route_dry_run_and_write)

    print(f"\nMount Selector Facade: {passed}/{total} tests passed.")
    return passed == total


if __name__ == "__main__":
    if not main():
        sys.exit(1)
