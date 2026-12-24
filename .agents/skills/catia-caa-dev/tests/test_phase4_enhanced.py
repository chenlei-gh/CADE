#!/usr/bin/env python3
"""
Phase 4 Tests - Enhanced Intents and Recommendations
=====================================================
Test remaining intent functions and intelligent recommendations.
"""

import atexit
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

# Add skills to path
skill_root = Path(__file__).parent.parent
sys.path.insert(0, str(skill_root / "skills"))

from actions import ActionContext

# Create an isolated temporary workspace with minimal CAA skeleton
_tmp_dir = tempfile.mkdtemp(prefix="cade_phase4_")
atexit.register(shutil.rmtree, _tmp_dir, True)
WORKSPACE = _tmp_dir

_fw_dir = Path(WORKSPACE) / "TestFramework"
_mod_dir = _fw_dir / "TestModule.m"
(_fw_dir / "IdentityCard").mkdir(parents=True, exist_ok=True)
(_fw_dir / "IdentityCard" / "IdentityCard.xml").write_text(
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<codeFramework xmlns="http://www.3ds.ic" name="TestFramework">\n'
    "</codeFramework>\n",
    encoding="utf-8",
)
(_fw_dir / "CNext" / "code" / "dictionary").mkdir(parents=True, exist_ok=True)
(_fw_dir / "CNext" / "code" / "dictionary" / "TestFramework.dico").write_text(
    "# TestFramework dictionary\n",
    encoding="utf-8",
)
(_mod_dir / "src").mkdir(parents=True, exist_ok=True)
(_mod_dir / "LocalInterfaces").mkdir(parents=True, exist_ok=True)
(_mod_dir / "Imakefile.mk").write_text(
    "BUILT_OBJECT_TYPE=SHARED LIBRARY\n\n"
    "LINK_WITH = JS0GROUP \\\n\n",
    encoding="utf-8",
)

print("=" * 80)
print("Phase 4 Tests - Enhanced Intents and Recommendations")
print("=" * 80)

ctx = ActionContext(WORKSPACE)
passed = 0
failed = 0
results = []


def _record(name: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    tag = "[OK]" if ok else "[FAIL]"
    if ok:
        passed += 1
    else:
        failed += 1
    results.append((name, ok))
    suffix = f": {detail}" if detail else ""
    print(f"{tag} {name}{suffix}")


# ============================================================================
# Test 1: Import Check
# ============================================================================

print("\n[Test 1] Import Check")
print("-" * 80)

try:
    from intents import (
        create_component_with_interfaces,
        create_extension,
        create_feature,
    )

    _record("Import Check", True, "All Phase 4 functions imported successfully")
except ImportError as e:
    _record("Import Check", False, f"Import error: {e}")

# ============================================================================
# Test 2: create_feature - basic
# ============================================================================

print("\n[Test 2] create_feature - Basic")
print("-" * 80)

try:
    result = create_feature(
        ctx,
        name="TestFeature",
        module="TestModule.m",
        framework="TestFramework",
        attributes=[
            {"name": "Length", "type": "CATLength", "default": "10mm"},
            {"name": "Angle", "type": "CATAngle", "default": "90deg"},
        ],
        with_factory=True,
    )

    if (
        result["status"] == "error"
        and result.get("action") == "do_not_fix"
        and result.get("capability") == "create_feature"
    ):
        _record("create_feature (basic)", True, "correctly refused (do_not_fix)")
    else:
        _record(
            "create_feature (basic)",
            False,
            f"unexpected result={result}",
        )
except Exception as e:
    traceback.print_exc()
    _record("create_feature (basic)", False, f"Exception: {e}")

# ============================================================================
# Test 3: create_feature - minimal
# ============================================================================

print("\n[Test 3] create_feature - Minimal")
print("-" * 80)

try:
    result = create_feature(
        ctx,
        name="MinimalFeature",
        module="TestModule.m",
        framework="TestFramework",
        with_factory=False,
        with_catalog=False,
    )

    if (
        result["status"] == "error"
        and result.get("action") == "do_not_fix"
        and result.get("capability") == "create_feature"
    ):
        _record("create_feature (minimal)", True, "correctly refused (do_not_fix)")
    else:
        _record(
            "create_feature (minimal)",
            False,
            f"unexpected result={result}",
        )
except Exception as e:
    traceback.print_exc()
    _record("create_feature (minimal)", False, f"Exception: {e}")

# ============================================================================
# Test 4: create_extension
# ============================================================================

print("\n[Test 4] create_extension")
print("-" * 80)

try:
    result = create_extension(
        ctx,
        name="TestExtension",
        target_object="CATPart",
        module="TestModule.m",
        framework="TestFramework",
        data_members=[
            {"name": "_length", "type": "double"},
            {"name": "_name", "type": "CATUnicodeString"},
        ],
        implements=["CATIMyExt"],
    )

    if (
        result["status"] == "error"
        and "No verified B28 implementation recipe" in result.get("message", "")
    ):
        _record("create_extension (unverified interface)", True, "correctly refused")
    else:
        _record(
            "create_extension (unverified interface)",
            False,
            f"unexpected result={result}",
        )
except Exception as e:
    traceback.print_exc()
    _record("create_extension (with interfaces)", False, f"Exception: {e}")

# ============================================================================
# Test 5: create_extension - without interfaces
# ============================================================================

print("\n[Test 5] create_extension - No interfaces")
print("-" * 80)

try:
    result = create_extension(
        ctx,
        name="SimpleExt",
        target_object="CATProduct",
        module="TestModule.m",
        framework="TestFramework",
        data_members=[{"name": "_count", "type": "int"}],
    )

    if (
        result["status"] == "error"
        and "without a verified interface recipe" in result.get("message", "")
    ):
        _record("create_extension (no interfaces)", True, "correctly refused")
    else:
        _record(
            "create_extension (no interfaces)",
            False,
            f"unexpected result={result}",
        )
except Exception as e:
    traceback.print_exc()
    _record("create_extension (no interfaces)", False, f"Exception: {e}")

# ============================================================================
# Test 5b: create_extension - verified CATI3DGeoVisu recipe
# ============================================================================

print("\n[Test 5b] create_extension - Verified CATI3DGeoVisu")
print("-" * 80)

try:
    result = create_extension(
        ctx,
        name="VisuExt",
        target_object="CATPart",
        module="TestModule.m",
        framework="TestFramework",
        implements=["CATI3DGeoVisu"],
    )

    if result["status"] == "pending":
        print(f"     Extension: {result['extension']['name']}")
        print(f"     Target: {result['extension']['target']}")
        print(f"     Interfaces: {result['extension']['interfaces']}")
        _record("create_extension (CATI3DGeoVisu)", True, "status=pending")
    else:
        _record(
            "create_extension (CATI3DGeoVisu)",
            False,
            f"unexpected status={result.get('status')}: {result.get('message')}",
        )
except Exception as e:
    traceback.print_exc()
    _record("create_extension (CATI3DGeoVisu)", False, f"Exception: {e}")

# ============================================================================
# Test 6: create_component_with_interfaces
# ============================================================================

print("\n[Test 6] create_component_with_interfaces")
print("-" * 80)

try:
    result = create_component_with_interfaces(
        ctx,
        name="MultiIfaceComponent",
        module="TestModule.m",
        framework="TestFramework",
        implements=["IMyInterface1", "IMyInterface2", "IMyInterface3"],
        use_tie=True,
        generate_skeleton=True,
    )

    if result["status"] == "pending":
        print(f"     Component: {result['component']['name']}")
        print(f"     Interfaces: {result['component']['total_interfaces']}")
        print(f"     Uses TIE: {result['component']['tie_usage']}")
        print(f"     Next steps: {len(result.get('next_steps', []))}")
        for step in result.get("next_steps", [])[:3]:
            print(f"       - {step}")
        _record("create_component_with_interfaces", True, "status=pending")
    else:
        _record(
            "create_component_with_interfaces",
            False,
            f"unexpected status={result.get('status')}: {result.get('message')}",
        )
except Exception as e:
    traceback.print_exc()
    _record("create_component_with_interfaces", False, f"Exception: {e}")

# ============================================================================
# Test 7: create_component_with_interfaces - no interfaces
# ============================================================================

print("\n[Test 7] create_component_with_interfaces - No interfaces")
print("-" * 80)

try:
    result = create_component_with_interfaces(
        ctx, name="SimpleComponent", module="TestModule.m", framework="TestFramework"
    )

    if result["status"] == "pending":
        print(f"     Interfaces: {result['component']['total_interfaces']}")
        _record("create_component_with_interfaces (simple)", True, "status=pending")
    else:
        _record(
            "create_component_with_interfaces (simple)",
            False,
            f"unexpected status={result.get('status')}: {result.get('message')}",
        )
except Exception as e:
    traceback.print_exc()
    _record("create_component_with_interfaces (simple)", False, f"Exception: {e}")

# ============================================================================
# Test 8-11: suggest_next_action / workspace health — REMOVED (phantom)
# ============================================================================

# suggest_next_action and _analyze_workspace_health were phantom capabilities
# (no production route) and have been removed.

# ============================================================================
# Summary
# ============================================================================

print("\n" + "=" * 80)
print("Phase 4 Enhanced Intents Tests Complete")
print("=" * 80)
print(f"\nResults: {passed} passed, {failed} failed")
for name, ok in results:
    print(f"  [{'OK' if ok else 'FAIL'}] {name}")

if failed:
    sys.exit(1)

print("\nPhase 4 enhancements verified!")
