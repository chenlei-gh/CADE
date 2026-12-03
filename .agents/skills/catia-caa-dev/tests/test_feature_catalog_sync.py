#!/usr/bin/env python3
"""
Feature Catalog Sync Test Suite (MFF-2.4)
==========================================
Validates that `build.py::sync_runtime_view` publishes workspace feature
catalogs (`.CATfct`) and their OSM sources into the Runtime View.

Why this matters: CATIA resolves a StartUp's catalog by scanning every entry
of `CATGraphicPath` for `<catalog>.CATfct`. A catalog that never reaches
`<root>/win_b64/resources/graphic/` is invisible at run time, and
`CATOsmSUHandler::Instanciate` fails with a bare NOT_FOUND that gives no hint
about the missing file. This suite locks down three properties:

  A. `.CATfct` / `.osm` are copied to the Runtime View.
  B. Content changes are re-published (byte compare, not mtime).
  C. Unrelated files are not swept in (only top-level catalog files).

Run: python test_feature_catalog_sync.py
"""

import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from build import sync_runtime_view

total = passed = 0


def check(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    s = "PASS" if ok else "FAIL"
    print(f"  [{s}] {label}" + (f" — {detail}" if detail else ""))


def _make_workspace(root: Path, catalog_bytes: bytes, osm_bytes: bytes) -> Path:
    """Build a minimal workspace holding one .edu framework with a catalog."""
    fw = root / "TestCatalog.edu"
    graphic = fw / "CNext" / "resources" / "graphic"
    graphic.mkdir(parents=True)
    (graphic / "TestCatalog.CATfct").write_bytes(catalog_bytes)
    (graphic / "TestCatalog.osm").write_bytes(osm_bytes)
    # A nested icon must keep going through the icons pipeline, not the
    # catalog pipeline; a stray text file must be ignored entirely.
    (graphic / "icons").mkdir()
    (graphic / "icons" / "TestIcon.bmp").write_bytes(b"BM" + b"\x00" * 32)
    (graphic / "notes.txt").write_text("not a catalog", encoding="utf-8")
    return root


print("=" * 60)
print("  A. Catalog files reach the Runtime View")
print("=" * 60)

with tempfile.TemporaryDirectory() as td:
    ws = _make_workspace(Path(td), b"\x00CATALOG-V1\x00", b"document TestCatalog\n")
    result = sync_runtime_view(ws)

    rv_graphic = Path(td) / "win_b64" / "resources" / "graphic"
    fct = rv_graphic / "TestCatalog.CATfct"
    osm = rv_graphic / "TestCatalog.osm"

    check("sync reports ok", result["ok"] is True, str(result["errors"]))
    check(".CATfct copied to runtime view", fct.exists())
    check(".osm copied to runtime view", osm.exists())
    check(".CATfct bytes match source", fct.read_bytes() == b"\x00CATALOG-V1\x00")
    check(".osm bytes match source", osm.read_bytes() == b"document TestCatalog\n")
    check("catalog listed in synced", "catalog/TestCatalog.CATfct" in result["synced"],
          str([s for s in result["synced"] if s.startswith("catalog/")]))

    print()
    print("=" * 60)
    print("  B. Content changes are re-published")
    print("=" * 60)

    src_fct = ws / "TestCatalog.edu" / "CNext" / "resources" / "graphic" / "TestCatalog.CATfct"
    src_fct.write_bytes(b"\x00CATALOG-V2-LONGER\x00")
    result2 = sync_runtime_view(ws)

    check("second sync reports ok", result2["ok"] is True, str(result2["errors"]))
    check("runtime .CATfct refreshed", fct.read_bytes() == b"\x00CATALOG-V2-LONGER\x00")

    # Identical content on a third pass must be a no-op rather than an error.
    result3 = sync_runtime_view(ws)
    check("idempotent on unchanged content", result3["ok"] is True)
    check("runtime bytes stable", fct.read_bytes() == b"\x00CATALOG-V2-LONGER\x00")

    print()
    print("=" * 60)
    print("  C. Only top-level catalog files are swept in")
    print("=" * 60)

    check("nested .bmp not treated as catalog",
          "catalog/TestIcon.bmp" not in result["synced"])
    check("non-catalog text file ignored",
          not (rv_graphic / "notes.txt").exists(),
          "notes.txt must not be synced")
    check("icon still synced by icons pipeline",
          "icons/TestIcon.bmp" in result["synced"])

print()
print("=" * 60)
print(f"  RESULT: {passed}/{total} checks passed")
print("=" * 60)
if passed != total:
    print("  >>> FAILURES PRESENT <<<")
    sys.exit(1)
print("  >>> ALL CATALOG SYNC CHECKS PASSED <<<")
