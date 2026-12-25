#!/usr/bin/env python3
"""
Icon System Test Suite (v4.0 — Official-Only)
==============================================
Validates the Official-Only icon pipeline: semantic analysis, official
stem resolution, badge glyph rendering, BMP format, cache, and fallback.

Run: python test_icons.py
"""

import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from icon_provider import (
    VERB_MAP, BADGE_GLYPHS, ICON_HASH,
    DEFAULT_OFFICIAL_STEM,
    get_icon, resolve_icon, resolve_icon_ex,
    analyze_command, normalize_command_name,
    official_candidate_stem, resolve_official_icon, _official_icons_dir,
    _render_badge_plate, _render_placeholder, copy_icons_to_runtime, CACHE_DIR,
    _GENERATED_ICONS_DIR, _GENERATED_BASE_MAP,
    resolve_generated_stem, resolve_generated_icon,
)

total = passed = 0

def check(label, ok, detail=""):
    global total, passed
    total += 1; passed += 1 if ok else 0
    s = "PASS" if ok else "FAIL"
    print(f"  [{s}] {label}" + (f" — {detail}" if detail else ""))


# ═══════════════════════════════════════════════════════════════
#  PART A: Badge Glyph Completeness
# ═══════════════════════════════════════════════════════════════
print("=" * 60)
print("  A. Badge Glyph Completeness")
print("=" * 60)

# Extract badge glyph names from source
src = (SKILL_ROOT / "skills" / "icon_provider.py").read_text(encoding="utf-8")
all_glyphs = sorted(set(re.findall(r'"([a-z][a-z0-9_-]*)"\s*:\s*lambda', src)))

check("Badge glyph count == 23", len(all_glyphs) == 23,
      f"{len(all_glyphs)} glyphs found")

# Runtime extraction must match the test-side regex
check("BADGE_GLYPHS == source regex", set(all_glyphs) == set(BADGE_GLYPHS),
      f"{len(BADGE_GLYPHS)} runtime vs {len(all_glyphs)} source")

# Every VERB_MAP value must be a valid badge glyph
verb_glyphs = set(VERB_MAP.values())
missing = verb_glyphs - set(all_glyphs)
check("VERB_MAP → valid glyphs", len(missing) == 0,
      f"{len(missing)} missing: {missing}" if missing else "all covered")


# ═══════════════════════════════════════════════════════════════
#  PART B: Badge Glyph Rendering Integrity
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  B. Badge Glyph Rendering Integrity")
print("=" * 60)

render_ok = render_fail = 0
seen_hashes = set()
dup_count = 0

for name in all_glyphs:
    try:
        plate = _render_badge_plate(name, 8)
        # Convert to BMP bytes for format check
        import io
        buf = io.BytesIO()
        plate.convert("RGB").save(buf, format="BMP")
        data = buf.getvalue()
    except Exception as e:
        render_fail += 1
        print(f"  [FAIL] {name}: {e}")
        continue

    # Must have visible pixels (non-gray)
    px = data[54:]
    bg_rgb = (192, 192, 192)
    non_zero = 0
    for i in range(0, len(px) - 2, 3):
        b, g, r = px[i], px[i+1], px[i+2]
        if abs(r-bg_rgb[0]) >= 24 or abs(g-bg_rgb[1]) >= 24 or abs(b-bg_rgb[2]) >= 24:
            non_zero += 1
    if non_zero == 0:
        render_fail += 1
        print(f"  [FAIL] {name}: 0 visible pixels")
        continue

    px_hash = hash(bytes(px))
    if px_hash in seen_hashes:
        dup_count += 1
    seen_hashes.add(px_hash)
    render_ok += 1

check("All badge glyphs render", render_fail == 0,
      f"{render_ok}/{render_ok+render_fail} pass")

check("No duplicate glyph renders", dup_count == 0,
      f"{dup_count} duplicate pixel hashes across {len(all_glyphs)} glyphs")


# ═══════════════════════════════════════════════════════════════
#  PART C: Public API
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  C. Public API")
print("=" * 60)

# resolve_icon returns official stem or None
r = resolve_icon("CreateHoleCmd")
check("resolve_icon(CreateHoleCmd) -> I_Hole", r == "I_Hole", r)

r = resolve_icon("TotallyUnknownCmd")
check("resolve_icon(unknown) -> None", r is None, str(r))

# get_icon with cache
for f in CACHE_DIR.glob("*.bmp"):
    f.unlink()
for f in CACHE_DIR.glob("*.png"):
    f.unlink()

p1 = get_icon("CreateHoleCmd")
p2 = get_icon("CreateHoleCmd")
check("get_icon cache hit", p1 is not None and p2 is not None and p1 == p2,
      f"path={p1}")

# get_icon handles unknown gracefully (placeholder or default official)
p3 = get_icon("nonexistent_xyz")
check("get_icon fallback", p3 is not None and p3.exists())


# ═══════════════════════════════════════════════════════════════
#  PART D: Semantic Analysis
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  D. Semantic Analysis")
print("=" * 60)

sem = analyze_command("CreateCircleCmd")
check("semantic CreateCircleCmd EXACT", sem.operation == "CREATE"
      and sem.obj == "circle" and sem.confidence == "EXACT",
      f"{sem.operation}/{sem.obj}/{sem.confidence}")

sem = analyze_command("AutoRenameCmd")
check("semantic AutoRenameCmd EDIT/rename", sem.operation == "EDIT"
      and sem.obj == "rename" and "auto" in sem.modifier,
      f"{sem.operation}/{sem.obj}/{sem.modifier}")

sem = analyze_command("createhole")  # fused lowercase
check("semantic fused COMPOUND", sem.obj == "hole" and sem.badge == "plus"
      and sem.confidence == "COMPOUND", f"{sem.obj}/{sem.confidence}")

sem = analyze_command("TotallyUnknownCmd")
check("semantic FALLBACK", sem.base is None
      and sem.confidence == "FALLBACK", f"{sem.base}/{sem.confidence}")

check("normalize suffix chain", normalize_command_name("CreateHoleDlgCmd")
      == "CreateHole", normalize_command_name("CreateHoleDlgCmd"))

check("normalize keeps CAT-prefix semantics",
      normalize_command_name("CATPartCmd") == "CATPart",
      normalize_command_name("CATPartCmd"))

# Level 3 longest-first: 'pattern'(7) must beat 'part'(4)
b, g = resolve_icon_ex("PartpatternX")
check("longest-first substring", b == "I_CircularPattern" or b is None,
      f"pattern-related: {b}")

check("ICON_HASH format", isinstance(ICON_HASH, str) and len(ICON_HASH) == 8,
      ICON_HASH)

# Entity hint
b, g = resolve_icon_ex("FooCmd", hint="hole")
check("entity hint overrides name", b == "I_Hole", f"{b} (hint='hole')")

b, g = resolve_icon_ex("CreateFooCmd", hint="fillet")
check("hint + verb badge compose", b == "I_Fillet" and g == "plus", f"{b}+{g}")

sem = analyze_command("FooCmd", hint="hole")
check("hint confidence EXACT", sem.confidence == "EXACT"
      and sem.obj == "hole", f"{sem.obj}/{sem.confidence}")


# ═══════════════════════════════════════════════════════════════
#  PART E: Official Stem Resolution
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  E. Official Stem Resolution")
print("=" * 60)

check("hole -> I_Hole", official_candidate_stem("hole") == "I_Hole",
      official_candidate_stem("hole"))
check("sketch alias -> I_Sketcher",
      official_candidate_stem("sketch") == "I_Sketcher",
      official_candidate_stem("sketch"))
check("remove alias -> I_RemoveBody",
      official_candidate_stem("remove") == "I_RemoveBody",
      official_candidate_stem("remove"))
check("rename alias -> I_RenameFamily",
      official_candidate_stem("rename") == "I_RenameFamily",
      official_candidate_stem("rename"))
check("bom alias -> I_DNBBOMtoXML",
      official_candidate_stem("bom") == "I_DNBBOMtoXML",
      official_candidate_stem("bom"))
check("color alias -> I_AutomaticColorProperty",
      official_candidate_stem("color") == "I_AutomaticColorProperty",
      official_candidate_stem("color"))
check("properties alias -> I_Properties",
      official_candidate_stem("properties") == "I_Properties",
      official_candidate_stem("properties"))
check("circular pattern",
      official_candidate_stem("pattern", ("circular",)) == "I_CircularPattern",
      official_candidate_stem("pattern", ("circular",)))
check("bare pattern denied", official_candidate_stem("pattern") is None)
check("part+asm weak-blocked",
      official_candidate_stem("part", ("to", "asm")) is None)
check("bare part allowed", official_candidate_stem("part") == "I_Part",
      official_candidate_stem("part"))
check("loft alias -> I_ICMLoftLT (S6)",
      official_candidate_stem("loft") == "I_ICMLoftLT",
      official_candidate_stem("loft"))
check("numeric stem (no anchor -> default)",
      official_candidate_stem("numeric") == "I_Numeric",
      official_candidate_stem("numeric"))
check("tool denied (S5-verified)", official_candidate_stem("tool") is None)
check("mode denied (S5-verified)", official_candidate_stem("mode") is None)
check("assemble denied (S5-verified)", official_candidate_stem("assemble") is None)
check("reference denied (S5-verified)", official_candidate_stem("reference") is None)

# Batch-2 (S6 index, CATNls-title-verified) — 22 aliases added 2026-08-17
_BATCH2 = {
    "material": "I_ApplyMaterial", "pan": "I_Translate",
    "search": "I_Find", "revolve": "I_RevolutionSurface",
    "boolean": "I_CldBoolean", "arc": "I_ArcCircle",
    "curvature": "I_SurfCurvAna", "drill": "I_DrillHoles",
    "transform": "I_SpdTransform", "statistic": "I_CATFmtFollow",
    "configure": "I_VPMNavConfigure", "table": "I_DrwTable",
    "spring": "I_MldSpring", "boss": "I_SpdBoss", "gear": "I_GearJoint",
    "axis": "I_AxisLine", "annotation": "I_Sch_DatumSymbol",
    "distance": "I_BandAnalysis", "setting": "I_DNBVisuSettings",
    "mill": "I_MfgEndMillTool", "symmetry": "I_ShapeSymmetry",
}
for _tok, _stem in _BATCH2.items():
    check(f"batch2 {_tok} -> {_stem}",
          official_candidate_stem(_tok) == _stem,
          official_candidate_stem(_tok))


# ═══════════════════════════════════════════════════════════════
#  PART F: Official Icon Resolution (CATIA-dependent)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  F. Official Icon Resolution")
print("=" * 60)

off_dir = _official_icons_dir()
check("icons dir probe is Path or None",
      off_dir is None or (hasattr(off_dir, "is_dir") and off_dir.is_dir()),
      str(off_dir))

if off_dir is not None:
    # B28 installed: verify specific resolutions
    hole_off = resolve_official_icon("CreateHoleCmd")
    check("CreateHoleCmd -> I_Hole.bmp",
          hole_off is not None and hole_off.name == "I_Hole.bmp",
          hole_off.name if hole_off else None)
    circ = resolve_official_icon("CreateCircleCmd")
    check("CreateCircleCmd -> I_Circle.bmp",
          circ is not None and circ.name == "I_Circle.bmp",
          circ.name if circ else None)
    sk = resolve_official_icon("CreateSketchCmd")
    check("CreateSketchCmd -> I_Sketcher.bmp",
          sk is not None and sk.name == "I_Sketcher.bmp",
          sk.name if sk else None)
    # Production commands: verified aliases
    rn = resolve_official_icon("CAAAutoRename")
    check("CAAAutoRename -> I_RenameFamily.bmp",
          rn is not None and rn.name == "I_RenameFamily.bmp",
          rn.name if rn else None)
    cl = resolve_official_icon("CAAAutoColor")
    check("CAAAutoColor -> I_AutomaticColorProperty.bmp",
          cl is not None and cl.name == "I_AutomaticColorProperty.bmp",
          cl.name if cl else None)
    # Unknown command -> default fallback
    unk = resolve_official_icon("TotallyUnknownCmd")
    check("Unknown -> default official",
          unk is not None and unk.name == f"{DEFAULT_OFFICIAL_STEM}.bmp",
          unk.name if unk else None)
    # CAABOMTool: 'tool' is DENY -> falls to default
    bom = resolve_official_icon("CAABOMTool")
    check("CAABOMTool -> default (tool DENY)",
          bom is not None and bom.name == f"{DEFAULT_OFFICIAL_STEM}.bmp",
          bom.name if bom else None)
    # CAAPartToAsm: 'part' WEAK + modifier -> falls to default
    pta = resolve_official_icon("CAAPartToAsm")
    check("CAAPartToAsm -> default (part WEAK)",
          pta is not None and pta.name == f"{DEFAULT_OFFICIAL_STEM}.bmp",
          pta.name if pta else None)
    # S5 flips: properties now official; loft stem has no file -> default
    pr = resolve_official_icon("ShowPropertiesCmd")
    check("ShowPropertiesCmd -> I_Properties.bmp",
          pr is not None and pr.name == "I_Properties.bmp",
          pr.name if pr else None)
    lf = resolve_official_icon("CreateLoftCmd")
    check("CreateLoftCmd -> I_ICMLoftLT.bmp (S6 alias)",
          lf is not None and lf.name == "I_ICMLoftLT.bmp",
          lf.name if lf else None)
    # Batch-2 spot-checks: title-verified aliases resolve to real files
    for _cmd, _want in (("ApplyMaterialCmd", "I_ApplyMaterial.bmp"),
                        ("CreateArcCmd", "I_ArcCircle.bmp"),
                        ("CreateTableCmd", "I_DrwTable.bmp")):
        _r = resolve_official_icon(_cmd)
        check(f"{_cmd} -> {_want}",
              _r is not None and _r.name == _want,
              _r.name if _r else None)
else:
    check("B28 not installed: official lookup is None",
          resolve_official_icon("CreateHoleCmd") is None)


# ═══════════════════════════════════════════════════════════════
#  PART G: Composition (official + badge)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  G. Composition (official + badge)")
print("=" * 60)

b, g = resolve_icon_ex("CreateHoleCmd")
check("compose CreateHoleCmd -> I_Hole+plus", b == "I_Hole" and g == "plus",
      f"{b}+{g}")

b, g = resolve_icon_ex("HoleAnalysisCmd")
check("compose HoleAnalysisCmd -> I_Hole+chart", b == "I_Hole" and g == "chart",
      f"{b}+{g}")

b, g = resolve_icon_ex("MeasureDistanceCmd")
check("compose MeasureDistanceCmd -> I_BandAnalysis+ruler (S6)",
      b == "I_BandAnalysis" and g == "ruler", f"{b}+{g}")

b, g = resolve_icon_ex("createhole")
check("compose fused 'createhole' -> I_Hole+plus", b == "I_Hole" and g == "plus",
      f"{b}+{g}")

b, g = resolve_icon_ex("CreateCircleCmd")
check("compose CreateCircleCmd -> I_Circle+plus", b == "I_Circle" and g == "plus",
      f"{b}+{g}")

b, g = resolve_icon_ex("RenameInstanceCmd")
check("compose RenameInstanceCmd -> I_Instance+pencil (verb consumed)",
      b == "I_Instance" and g == "pencil", f"{b}+{g}")

b, g = resolve_icon_ex("RenameFamilyCmd")
check("compose RenameFamilyCmd -> I_RenameFamily+pencil",
      b == "I_RenameFamily" and g == "pencil", f"{b}+{g}")

b, g = resolve_icon_ex("CheckModelCmd")
check("compose CheckModelCmd -> I_Model+check (verb consumed)",
      b == "I_Model" and g == "check", f"{b}+{g}")


# ═══════════════════════════════════════════════════════════════
#  PART H: Icon Freshness on Compile
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  H. Icon Freshness on Compile")
print("=" * 60)

import tempfile

try:
    from actions import ActionContext, create_command

    tmp = Path(tempfile.mkdtemp())
    try:
        fw = tmp / "TestFw.edu"
        (fw / "IdentityCard").mkdir(parents=True)
        (fw / "IdentityCard" / "IdentityCard.h").write_text(
            'AddPrereqComponent("System",Public);')
        mod = fw / "TestMod.m"
        (mod / "src").mkdir(parents=True)
        (mod / "LocalInterfaces").mkdir()
        (mod / "Imakefile.mk").write_text("MODULE=TestMod\nSOURCES = \\")
        icons_dir = fw / "CNext" / "resources" / "graphic" / "icons" / "normal"
        icons_dir.mkdir(parents=True)

        # Pre-existing stale icon
        stale = icons_dir / "I_freshcmd.bmp"
        stale.write_bytes(b"STALE-GARBAGE-ICON")

        ctx = ActionContext(str(tmp))
        ctx.refresh()
        result = create_command(ctx, "FreshCmd", "TestMod.m")
        check("create_command pending", result["status"] == "pending",
              result.get("status", "?"))

        from changeset import ChangeSet
        cs = ChangeSet.from_dict(result["changeset"]) if isinstance(result["changeset"], dict) else result["changeset"]
        # An authorized ChangeSet carries a touched-path baseline, so apply()
        # refuses to run without a workspace_root to verify it against
        # (changeset.py step 0a2). Production always supplies one
        # (kernel._apply_changeset_dict); a bare apply() would be rejected here
        # and silently leave the stale icon on disk.
        unrooted = cs.apply()
        check("authorized changeset refuses bare apply",
              unrooted.get("status") == "rejected", str(unrooted.get("status")))
        applied = cs.apply(workspace_root=tmp)
        check("authorized changeset applies with workspace_root",
              applied.get("status") == "applied", str(applied.get("errors")))

        new_bytes = stale.read_bytes()
        check("stale icon overwritten", new_bytes != b"STALE-GARBAGE-ICON"
              and len(new_bytes) > 100, f"{len(new_bytes)} bytes")
        # Must be a valid 22x22 BMP. Bit depth depends on the source:
        # FreshCmd has no official match -> default I_P3DefaultIcon (4-bit
        # palette, copied byte-for-byte so CNEXT background transparency
        # works); a 24-bit BMP would show a flat background box in CATIA.
        check("fresh icon is 22x22 BMP (palette or 24bpp)",
              new_bytes[:2] == b"BM"
              and abs(int.from_bytes(new_bytes[18:22], "little", signed=True)) == 22
              and int.from_bytes(new_bytes[28:30], "little") in (4, 8, 24))

        # Runtime sync
        rv_icon = tmp / "win_b64" / "resources" / "graphic" / "icons" / "normal" / "I_freshcmd.bmp"
        rv_icon.parent.mkdir(parents=True, exist_ok=True)
        rv_icon.write_bytes(b"OLD-RUNTIME-ICON")
        copy_icons_to_runtime(tmp)
        check("runtime icon refreshed", rv_icon.read_bytes() == new_bytes)
        rv_icon.write_bytes(b"OLD-RUNTIME-ICON")
        copy_icons_to_runtime(mod)
        check("copy_icons_to_runtime(.m) still writes workspace root",
              rv_icon.read_bytes() == new_bytes and not (mod / "win_b64").exists())

        # Entity hint flows through create_command
        ctx3 = ActionContext(str(tmp))
        ctx3.refresh()
        r3 = create_command(ctx3, "ZzzCmd", "TestMod.m", category="hole")
        cs3 = ChangeSet.from_dict(r3["changeset"]) if isinstance(r3["changeset"], dict) else r3["changeset"]
        applied3 = cs3.apply(workspace_root=tmp)
        check("entity-hint changeset applies with workspace_root",
              applied3.get("status") == "applied", str(applied3.get("errors")))
        hinted = icons_dir / "I_zzzcmd.bmp"
        check("entity-hint icon written", hinted.exists(),
              f"{hinted.name} {hinted.stat().st_size if hinted.exists() else 0}B")
        if hinted.exists():
            hb, _ = resolve_icon_ex("ZzzCmd", hint="hole")
            check("opaque name + hint -> official stem", hb == "I_Hole", hb)

        # Identical icon not rewritten
        ctx2 = ActionContext(str(tmp))
        ctx2.refresh()
        r2 = create_command(ctx2, "FreshCmd", "TestMod.m")
        cs2 = r2["changeset"]
        bin_paths = cs2.get("_binary", {}) if isinstance(cs2, dict) else {}
        check("identical icon not rewritten",
              not any("I_freshcmd" in p for p in bin_paths))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
except ImportError as e:
    check("freshness test imports", False, str(e))


# ═══════════════════════════════════════════════════════════════
#  PART I: HD Multi-Size Rendering
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  I. HD Multi-Size Rendering")
print("=" * 60)

def _bmp_info(data):
    w = abs(int.from_bytes(data[18:22], "little", signed=True))
    h = abs(int.from_bytes(data[22:26], "little", signed=True))
    bpp = int.from_bytes(data[28:30], "little")
    return w, h, bpp

if off_dir is not None:
    # HD from official source
    p48 = get_icon("CreateHoleCmd", size=48)
    check("HD 48x48 from official", p48 is not None and p48.exists())
    if p48:
        d48 = p48.read_bytes()
        w, h, bpp = _bmp_info(d48)
        check("HD 48x48 format", (w, h, bpp) == (48, 48, 24), f"{w}x{h} {bpp}bpp")

    p64 = get_icon("CreateHoleCmd", size=64, format="bmp")
    check("HD 64x64+badge", p64 is not None and p64.exists())
    if p64:
        d64 = p64.read_bytes()
        w, h, bpp = _bmp_info(d64)
        check("HD 64x64 format", (w, h, bpp) == (64, 64, 24), f"{w}x{h} {bpp}bpp")

    # PNG alpha
    pp = get_icon("CreateCircleCmd", size=64, format="png", alpha=True)
    check("PNG output", pp is not None and pp.suffix == ".png"
          and pp.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n",
          pp.name if pp else "?")
    from PIL import Image as _Img
    im = _Img.open(pp)
    _px_iter = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()
    has_alpha = im.mode == "RGBA" and any(a < 255 for *_, a in _px_iter)
    check("PNG transparent background", has_alpha)
else:
    # No CATIA: placeholder rendering
    d48 = _render_placeholder(size=48).read_bytes()
    w, h, bpp = _bmp_info(d48)
    check("placeholder 48x48 format", (w, h, bpp) == (48, 48, 24), f"{w}x{h} {bpp}bpp")

    d22 = _render_placeholder().read_bytes()
    w, h, bpp = _bmp_info(d22)
    check("placeholder 22x22 24-bit", (w, h, bpp) == (22, 22, 24), f"{w}x{h} {bpp}bpp")


# ═══════════════════════════════════════════════════════════════
#  PART J: Placeholder (no-CATIA fallback)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  J. Placeholder Rendering")
print("=" * 60)

# Placeholder must render without error
ph = _render_placeholder("plus")
check("placeholder renders", ph is not None and ph.exists())
if ph:
    d = ph.read_bytes()
    check("placeholder is 22x22 24bpp BMP",
          d[:2] == b"BM"
          and abs(int.from_bytes(d[18:22], "little", signed=True)) == 22
          and int.from_bytes(d[28:30], "little") == 24)
    ph.unlink()  # reading it was the last use

# Placeholder without badge
ph2 = _render_placeholder()
check("placeholder no badge", ph2 is not None and ph2.exists())
if ph2:
    ph2.unlink()  # reading it was the last use


# ═══════════════════════════════════════════════════════════════
#  PART K: Scratch-file ownership
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  K. Scratch-file ownership (get_icon)")
print("=" * 60)

# _compose_official / _render_placeholder hand back a scratch file in %TEMP%
# named with os.getpid(). get_icon copies it into the cache, and that copy is
# the file's last use, so get_icon must remove it. Otherwise every rendered
# (name, badge, size, format) combination stays behind for the life of the
# machine — one per process that ever rendered it.
#
# The names are predictable, and they are compared by name rather than by a
# before/after set diff: the scratch name embeds os.getpid(), so any combo
# rendered earlier in this same process would already be present in the
# "before" snapshot and a set diff would silently see nothing.
_TEMP = Path(os.environ.get("TEMP", "/tmp"))
_SCRATCH_CALLS = [
    ("CreateHoleCmd", 22, "bmp", False),
    ("CreateCircleCmd", 64, "png", True),
    ("nonexistent_xyz", 22, "bmp", False),
    ("CreateHoleCmd", 48, "bmp", False),
]

_scratch_paths = set()
for _name, _size, _fmt, _alpha in _SCRATCH_CALLS:
    _official = resolve_official_icon(_name)
    _badge = resolve_icon_ex(_name)[1]
    _ext = "png" if _fmt == "png" else "bmp"
    if _official is not None:
        _scratch_paths.add(
            _TEMP / f"cade_icon_off_{_official.stem}_{_badge or 'base'}"
                    f"_{_size}_{os.getpid()}.{_ext}"
        )
    _scratch_paths.add(
        _TEMP / f"cade_icon_placeholder_{_badge or 'base'}"
                f"_{_size}_{os.getpid()}.{_ext}"
    )

# Start from a clean slate: drop any scratch file this pid left earlier and
# force real renders, since a cache hit returns before making one.
for _p in _scratch_paths:
    if _p.exists():
        _p.unlink()
for f in CACHE_DIR.glob("*.bmp"):
    f.unlink()
for f in CACHE_DIR.glob("*.png"):
    f.unlink()

for _name, _size, _fmt, _alpha in _SCRATCH_CALLS:
    get_icon(_name, size=_size, format=_fmt, alpha=_alpha)

leaked = sorted(p.name for p in _scratch_paths if p.exists())
check("get_icon leaves no cade_icon_* scratch files", not leaked, str(leaked))

# The cache itself must still be populated — cleanup must not eat the result.
cached_ok = get_icon("CreateHoleCmd").exists()
check("get_icon still populates the cache", cached_ok)

# Deleting the scratch file must not have cost the cached copy its contents.
cached_path = get_icon("CreateHoleCmd")
check("cached icon is still a readable BMP",
      cached_path.read_bytes()[:2] == b"BM")


# ═══════════════════════════════════════════════════════════════
#  PART L: Generated Base Resolution (ADR §3 Rule 7 / §8)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  L. Generated Base Resolution (ADR §3 Rule 7 / §8)")
print("=" * 60)

check("generated icons dir exists", _GENERATED_ICONS_DIR.is_dir(), str(_GENERATED_ICONS_DIR))

# All 4 production assets must exist on disk
for _semantic, _stem in _GENERATED_BASE_MAP.items():
    _f = _GENERATED_ICONS_DIR / f"{_stem}.bmp"
    check(f"asset exists: {_stem}.bmp ({_semantic})", _f.is_file(), str(_f))

# Direct stem resolution and path retrieval
for _semantic, _stem in (
    ("parttoasm", "I_CADEPartToAsm"),
    ("bomtool", "I_CADEBOMTool"),
    ("autocolor", "I_CADEAutoColor"),
    ("autorename", "I_CADEAutoRename"),
):
    check(f"resolve_generated_stem({_semantic}) -> {_stem}",
          resolve_generated_stem(_semantic) == _stem)
    _path = resolve_generated_icon(_semantic)
    check(f"resolve_generated_icon({_semantic}) -> {_stem}.bmp",
          _path is not None and _path.name == f"{_stem}.bmp")

# Production command names and variants in resolve_icon_ex (badge must be None)
_GEN_VARIANTS = (
    ("CAAPartToAsm", "I_CADEPartToAsm"),
    ("CAAPartToAsmCmd", "I_CADEPartToAsm"),
    ("parttoasm", "I_CADEPartToAsm"),
    ("CAABOMTool", "I_CADEBOMTool"),
    ("CAABOMToolCmd", "I_CADEBOMTool"),
    ("bomtool", "I_CADEBOMTool"),
    ("CAAAutoColor", "I_CADEAutoColor"),
    ("CAAAutoColorCmd", "I_CADEAutoColor"),
    ("autocolor", "I_CADEAutoColor"),
    ("CAAAutoRename", "I_CADEAutoRename"),
    ("CAAAutoRenameCmd", "I_CADEAutoRename"),
    ("autorename", "I_CADEAutoRename"),
    ("I_CADEPartToAsm", "I_CADEPartToAsm"),
)
for _cmd, _expected_stem in _GEN_VARIANTS:
    _b, _g = resolve_icon_ex(_cmd)
    check(f"resolve_icon_ex({_cmd}) -> {_expected_stem} + no badge",
          _b == _expected_stem and _g is None, f"{_b}+{_g}")

# End-to-end get_icon returns cached BMP matching generated asset bytes
for _cmd, _expected_stem in (
    ("CAAPartToAsm", "I_CADEPartToAsm"),
    ("CAABOMTool", "I_CADEBOMTool"),
    ("CAAAutoColor", "I_CADEAutoColor"),
    ("CAAAutoRename", "I_CADEAutoRename"),
):
    _p = get_icon(_cmd)
    _gen_bmp = _GENERATED_ICONS_DIR / f"{_expected_stem}.bmp"
    check(f"get_icon({_cmd}) exists", _p is not None and _p.is_file(), str(_p))
    if _p and _gen_bmp.is_file():
        check(f"get_icon({_cmd}) byte-identical to {_expected_stem}.bmp",
              _p.read_bytes() == _gen_bmp.read_bytes())

# Verify create_command & inspect_header_resources CATRsc stem contract (ADR §8)
try:
    from actions import ActionContext, create_command, inspect_header_resources
    _tmp_adr = Path(tempfile.mkdtemp())
    try:
        _fw = _tmp_adr / "AdrFw.edu"
        (_fw / "IdentityCard").mkdir(parents=True)
        (_fw / "IdentityCard" / "IdentityCard.h").write_text('AddPrereqComponent("System",Public);')
        _mod = _fw / "AdrMod.m"
        (_mod / "src").mkdir(parents=True)
        (_mod / "LocalInterfaces").mkdir()
        (_mod / "Imakefile.mk").write_text("MODULE=AdrMod\nSOURCES = \\")

        _ctx = ActionContext(str(_tmp_adr))
        _ctx.refresh()
        _res = create_command(_ctx, "CAAPartToAsm", "AdrMod.m")
        check("create_command(CAAPartToAsm) status pending", _res["status"] == "pending")

        from changeset import ChangeSet
        _cs = ChangeSet.from_dict(_res["changeset"]) if isinstance(_res["changeset"], dict) else _res["changeset"]

        # 1. CATRsc must reference "I_CADEPartToAsm" (not "I_caaparttoasm")
        _rsc_key = str(_fw / "CNext" / "resources" / "msgcatalog" / "CAAPartToAsmHdr.CATRsc")
        _rsc_content = _cs.created.get(_rsc_key, "")
        check("CAAPartToAsm CATRsc Icon.Normal references I_CADEPartToAsm",
              'Icon.Normal = "I_CADEPartToAsm"' in _rsc_content, _rsc_content)
        check("CAAPartToAsm CATRsc Icon.Large references I_CADEPartToAsm_32",
              'Icon.Large  = "I_CADEPartToAsm_32"' in _rsc_content, _rsc_content)

        # 2. Binary icon must be written as I_CADEPartToAsm.bmp and I_CADEPartToAsm_32.bmp
        _ico_key = str(_fw / "CNext" / "resources" / "graphic" / "icons" / "normal" / "I_CADEPartToAsm.bmp")
        _ico_key_32 = str(_fw / "CNext" / "resources" / "graphic" / "icons" / "normal" / "I_CADEPartToAsm_32.bmp")
        check("CAAPartToAsm writes I_CADEPartToAsm.bmp in ChangeSet", _ico_key in _cs._binary)
        check("CAAPartToAsm writes I_CADEPartToAsm_32.bmp in ChangeSet", _ico_key_32 in _cs._binary)
        if _ico_key in _cs._binary:
            _expected_bytes = (_GENERATED_ICONS_DIR / "I_CADEPartToAsm.bmp").read_bytes()
            check("CAAPartToAsm icon bytes match I_CADEPartToAsm.bmp", _cs._binary[_ico_key] == _expected_bytes)
        if _ico_key_32 in _cs._binary:
            _expected_bytes_32 = (_GENERATED_ICONS_DIR / "I_CADEPartToAsm_32.bmp").read_bytes()
            check("CAAPartToAsm 32x32 icon bytes match I_CADEPartToAsm_32.bmp", _cs._binary[_ico_key_32] == _expected_bytes_32)

        # 3. inspect_header_resources resolves I_CADEPartToAsm
        from meta_model import Workbench
        _wb_entity = Workbench(name="AdrWb", path=_fw, framework=_ctx.snapshot.frameworks[0])
        _ctx.snapshot.frameworks[0].workbenches.append(_wb_entity)
        _insp = inspect_header_resources(
            _ctx,
            workbench_name="AdrWb",
            header_class="CAAPartToAsmHdr",
            header_id="CAAPartToAsm",
            command_name="CAAPartToAsm",
            cs=_cs,
        )
        check("inspect_header_resources(CAAPartToAsm) icon_ref == I_CADEPartToAsm",
              _insp.get("icon_ref") == "I_CADEPartToAsm", str(_insp.get("icon_ref")))
        check("inspect_header_resources(CAAPartToAsm) icon_file == I_CADEPartToAsm.bmp",
              _insp.get("icon_file") is not None and _insp["icon_file"].name == "I_CADEPartToAsm.bmp")
    finally:
        shutil.rmtree(_tmp_adr, ignore_errors=True)
except Exception as e:
    check("create_command ADR contract test", False, str(e))


# ═══════════════════════════════════════════════════════════════
#  PART M: Universal Icon Studio (Multi-Resolution & Quality Gate)
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  M. Universal Icon Studio Engine & Deployment")
print("=" * 60)

from icon_studio import UniversalIconStudio, lint_icon_asset, CATIA_BG
from PIL import Image, ImageDraw

# 1. Metaphor Inference
for _tool_name, _expected_metaphor in (
    ("CAADateStamp", "stamp_clock"),
    ("ClockTriggerCmd", "stamp_clock"),
    ("CAAPartToAsm", "part_to_asm"),
    ("MyAssemblyTool", "part_to_asm"),
    ("ExportBOMTable", "bom_table"),
    ("AutoColorProperty", "color_swatch"),
    ("RenameFeatureCmd", "name_card"),
    ("GenericMilling", "cube_solid"),
):
    _m, _ = UniversalIconStudio.resolve_metaphor_from_name(_tool_name)
    check(f"resolve_metaphor_from_name({_tool_name}) -> {_expected_metaphor}",
          _m == _expected_metaphor, _m)

# 2. Dynamic Bundle Generation & Verification
_tmp_studio_dir = Path(tempfile.mkdtemp())
try:
    _gen_res = UniversalIconStudio.generate_icon_bundle(
        stem="I_CADETestTool",
        metaphor="stamp_clock",
        badge="plus",
        out_dir=_tmp_studio_dir,
    )
    check("UniversalIconStudio bundle status PASS", _gen_res["status"] == "PASS")

    _files = _gen_res["files"]
    for _k in ("png_512", "png_256", "png_64", "png_32", "png_22", "bmp_normal_22", "bmp_large_32", "manifest"):
        check(f"Bundle emitted {_k}", _k in _files and Path(_files[_k]).exists())

    # Check 32x32 BMP compliance
    _bmp_32_img = Image.open(_files["bmp_large_32"])
    _lint_32 = lint_icon_asset(_bmp_32_img, 32)
    _bmp_32_img.close()
    check("32x32 BMP passes size_exact", _lint_32["checks"]["size_exact"])
    check("32x32 BMP is palettized (8-bit)", _lint_32["checks"]["is_palettized"])
    check("32x32 BMP Palette[0] is CATIA_BG (192, 192, 192)", _lint_32["checks"]["palette_0_is_catia_bg"])
    check("32x32 BMP four corners index 0 pure", _lint_32["checks"]["four_corners_pure_index_0"])
    check("32x32 BMP fg ratio within the derived ceiling",
          _lint_32["checks"]["fg_ratio_in_bounds"],
          f"{_lint_32['checks']['fg_ratio']:.1%} <= {_lint_32['checks']['fg_ratio_ceiling']:.1%}")

    # 3. deploy_tool_icon contract
    _fw_test = _tmp_studio_dir / "DeployFw.edu"
    _rsc_dir = _fw_test / "CNext" / "resources" / "msgcatalog"
    _rsc_dir.mkdir(parents=True)
    _test_rsc = _rsc_dir / "DeployTestHdr.CATRsc"
    _test_rsc.write_text('DeployTestHdr.DeployTest.Icon.Normal = "I_old";\n', encoding="utf-8")

    _dep_res = UniversalIconStudio.deploy_tool_icon("DeployTest", _fw_test, stem="I_CADEDeployTest", asset_dir=_tmp_studio_dir)
    check("deploy_tool_icon status SUCCESS", _dep_res["status"] == "SUCCESS")
    check("deployed normal 22x22 exists", Path(_dep_res["deployed_normal"]).exists())
    check("deployed large 32x32 exists", Path(_dep_res["deployed_large"]).exists())

    _new_rsc_text = _test_rsc.read_text(encoding="utf-8")
    check(".CATRsc updated with Icon.Normal", 'DeployTestHdr.DeployTest.Icon.Normal = "I_CADEDeployTest";' in _new_rsc_text)
    check(".CATRsc updated with Icon.Large", 'DeployTestHdr.DeployTest.Icon.Large = "I_CADEDeployTest_32";' in _new_rsc_text)

    # 3b. Regression: deploying one tool must not repoint other commands.
    # The old implementation rewrote every `.Icon.*` line in every file under
    # msgcatalog, so generating one icon silently retargeted the whole module.
    _sib_rsc = _rsc_dir / "SiblingHdr.CATRsc"
    _sib_before = 'SiblingHdr.Sibling.Icon.Normal = "I_CADESibling";\n'
    _sib_rsc.write_text(_sib_before, encoding="utf-8")
    _mixed_rsc = _rsc_dir / "MixedHdr.CATRsc"
    _mixed_before = (
        'DeployTestHdr.Other.Icon.Normal = "I_other";\n'
        'MixedHdr.Keep.Icon.Normal = "I_CADEKeep";\n'
    )
    _mixed_rsc.write_text(_mixed_before, encoding="utf-8")

    UniversalIconStudio.deploy_tool_icon("DeployTest", _fw_test, stem="I_CADEDeployTest",
                                         asset_dir=_tmp_studio_dir)
    check("deploy leaves a sibling command's .CATRsc untouched",
          _sib_rsc.read_text(encoding="utf-8") == _sib_before)
    _mixed_after = _mixed_rsc.read_text(encoding="utf-8")
    check("deploy rewrites only the matching prefix inside a shared file",
          'MixedHdr.Keep.Icon.Normal = "I_CADEKeep";' in _mixed_after,
          _mixed_after)
    check("deploy does rename the target command's own declaration",
          'DeployTestHdr.Other.Icon.Normal = "I_CADEDeployTest";' in _mixed_after,
          _mixed_after)

    # 4. Micro-icon design contract (22/32 rendered on their own pixel grid)
    from icon_studio import (
        MAX_FG_COLORS, MIN_SHARP_RATIO, MAX_ISOLATED_RATIO,  # noqa: F401
        PIXEL_INK_WIDTH, _PixelGrid, _quantize_to_catia_bmp, CATIA_INK,
    )

    check("micro-icon silhouette is the B28-measured 1 physical pixel",
          PIXEL_INK_WIDTH == 1.0)
    from icon_studio import CONTENT_MARGIN, CONTENT_MIN_EDGE, fg_ratio_ceiling
    check("framing contract keeps a 1px mask margin", CONTENT_MARGIN == 1)
    check("framing contract targets the B28 content bbox",
          CONTENT_MIN_EDGE == {22: 20, 32: 30}, str(CONTENT_MIN_EDGE))
    # The ceiling is derived, not a taste constant: a fully painted subject that
    # still keeps the mask margin occupies (size-2)^2 pixels.
    check("fg ceiling follows the mask margin at 22px",
          abs(fg_ratio_ceiling(22) - 400 / 484) < 1e-9, f"{fg_ratio_ceiling(22):.4f}")
    check("fg ceiling follows the mask margin at 32px",
          abs(fg_ratio_ceiling(32) - 900 / 1024) < 1e-9, f"{fg_ratio_ceiling(32):.4f}")
    for _sz in (22, 32):
        check(f"{_sz}px geometry uses the native {_sz}-unit grid",
              _PixelGrid(_sz, CATIA_BG).design_size == _sz)

    for _metaphor in ("stamp_clock", "part_to_asm", "bom_table",
                      "color_swatch", "name_card", "cube_solid"):
        _r = UniversalIconStudio.generate_icon_bundle(
            stem=f"I_CADE{_metaphor}", metaphor=_metaphor, out_dir=_tmp_studio_dir)
        check(f"metaphor {_metaphor} bundle PASS", _r["status"] == "PASS",
              str(_r["manifest"]["lint_22"].get("failures")))
        for _sz in (22, 32):
            _l = _r["manifest"][f"lint_{_sz}"]
            _c = _l["checks"]
            check(f"{_metaphor} {_sz}px colour budget <= {MAX_FG_COLORS[_sz]}",
                  _c["fg_color_budget_ok"], f"{_c['fg_color_count']} colours")
            check(f"{_metaphor} {_sz}px sharp ratio >= {MIN_SHARP_RATIO}",
                  _c["sharp_ratio_ok"], f"{_c['sharp_ratio']}")
            check(f"{_metaphor} {_sz}px free of dither speckle",
                  _c["no_dither_speckle"], f"{_c['isolated_ratio']}")
            # Framing is part of the generated contract now: every metaphor must
            # fill the canvas like the official set instead of floating small.
            check(f"{_metaphor} {_sz}px fills the official content box",
                  _c["content_reaches_official_framing"],
                  f"bbox={_c['content_bbox']}")
            check(f"{_metaphor} {_sz}px keeps the mask margin",
                  _c["content_keeps_mask_margin"], "")

    # 5. Gate must actually block a degraded asset
    _sc_img = Image.new("RGB", (22, 22), CATIA_BG)
    _sc_d = ImageDraw.Draw(_sc_img)
    for _r_i in range(1, 20):
        _v = int(60 + 195 * (_r_i / 20.0))
        _sc_d.ellipse([11 - _r_i, 11 - _r_i, 11 + _r_i, 11 + _r_i], fill=(_v, _v // 2, 255 - _v))
    _rich = _quantize_to_catia_bmp(_sc_img, 22, max_colors=255)
    check("rich-palette asset FAILs the gate", lint_icon_asset(_rich, 22)["status"] == "FAIL")

    _speck = Image.new("P", (22, 22), 0)
    _speck.putpalette([v for _t in [CATIA_BG, (255, 255, 255)] + [CATIA_BG] * 254 for v in _t])
    for _y_i in range(1, 22, 2):
        for _x_i in range(1, 22, 2):
            if (_x_i + _y_i) % 4 == 0:
                _speck.putpixel((_x_i, _y_i), 1)
    check("dither-speckled asset FAILs the gate",
          "no_dither_speckle" in lint_icon_asset(_speck, 22)["failures"])

    _wrong_bg = Image.new("P", (22, 22), 0)
    _wrong_bg.putpalette([v for _t in [CATIA_INK] * 256 for v in _t])
    check("unexpected background mask FAILs the gate",
          "palette_0_is_catia_bg" in lint_icon_asset(_wrong_bg, 22)["failures"])

    # 5b. A foreground palette entry that duplicates the declared mask colour
    #     would read as a hole in the subject, so G1 must reject it even when
    #     every other layer passes. (Index 0 is excluded from fg by definition;
    #     the risk is the mask colour reappearing at a non-zero index.)
    _hole = Image.new("P", (22, 22), 0)
    _hole.putpalette([v for _t in [CATIA_BG] + [(200, 30, 30)] + [CATIA_BG] * 253
                      + [(200, 30, 30)] for v in _t])
    for _y_i in range(2, 20):
        for _x_i in range(2, 20):
            _hole.putpixel((_x_i, _y_i), 1)
    for _x_i in range(9, 13):
        for _y_i in range(9, 13):
            _hole.putpixel((_x_i, _y_i), 2)     # mask colour at a non-zero index
    _hole_lint = lint_icon_asset(_hole, 22)
    check("foreground reusing the mask colour FAILs the gate",
          "fg_excludes_bg_mask" in _hole_lint["failures"],
          str(_hole_lint["failures"]))

    # 6. A legal non-gray background (official I_Pad style) is accepted. The
    #    subject spans the same 20x20 content box the framing contract requires;
    #    it used to stop at 18x18, which the new gate correctly rejects.
    _ink_img = Image.new("RGB", (22, 22), CATIA_INK)
    _ink_d = ImageDraw.Draw(_ink_img)
    _ink_d.ellipse([1, 1, 20, 20], fill=(255, 255, 150), outline=(255, 255, 255), width=1)
    _ink_d.rectangle([10, 6, 11, 11], fill=(195, 20, 20))
    _ink_d.rectangle([12, 10, 16, 11], fill=(195, 20, 20))
    _ink_bmp = _quantize_to_catia_bmp(_ink_img, 22, bg_color=CATIA_INK, max_colors=16)
    _ink_lint = lint_icon_asset(_ink_bmp, 22, bg_color=CATIA_INK)
    check("ink background accepted when declared", _ink_lint["status"] == "PASS",
          str(_ink_lint["failures"]))

    # 6b. The official audit profile must not demand palette index 0. Real B28
    #     icons keep the background at an arbitrary index (I_Pad uses 13).
    _off = Image.new("P", (22, 22), 1)
    _off.putpalette([v for _t in [(24, 16, 82), CATIA_BG, (255, 255, 150)]
                     + [CATIA_BG] * 253 for v in _t])
    for _y_i in range(6, 16):
        for _x_i in range(6, 16):
            _off.putpixel((_x_i, _y_i), 2)
    _off_lint = lint_icon_asset(_off, 22, profile="official")
    check("official profile accepts a background not at index 0",
          _off_lint["status"] == "PASS", str(_off_lint["failures"]))
    check("official profile does not invent a palette-0 verdict",
          "palette_0_is_catia_bg" not in _off_lint["checks"])
    check("cade profile still rejects that same icon",
          lint_icon_asset(_off, 22)["status"] == "FAIL")
    _bad_corner = _off.copy()
    _bad_corner.putpixel((0, 0), 0)  # ink, not the declared background
    check("official profile still rejects a corner that is not the background",
          "four_corners_are_bg" in lint_icon_asset(
              _bad_corner, 22, profile="official")["failures"])

    # 7. External logo remaster must reach the same bar as built-in metaphors
    _logo_src = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    _logo_d = ImageDraw.Draw(_logo_src)
    _logo_d.rectangle([8, 8, 55, 55], fill=(30, 90, 200, 255),
                      outline=CATIA_INK + (255,), width=3)
    _logo_d.rectangle([20, 20, 43, 43], fill=(255, 255, 150, 255),
                      outline=CATIA_INK + (255,), width=3)
    _logo_path = _tmp_studio_dir / "logo_fixture.png"
    _logo_src.save(_logo_path)
    _logo_res = UniversalIconStudio.generate_icon_bundle(
        stem="I_CADELogoFixture", input_image=_logo_path, out_dir=_tmp_studio_dir)
    check("external logo bundle PASS", _logo_res["status"] == "PASS",
          str(_logo_res["manifest"]["lint_22"].get("failures")))

    # 8. Illegitimate background colour is rejected before any rendering
    _bad_bg = UniversalIconStudio.generate_icon_bundle(
        stem="I_CADEBadBg", metaphor="cube_solid", out_dir=_tmp_studio_dir,
        bg_color=(10, 200, 30))
    check("illegal background colour refused", _bad_bg["status"] == "FAIL")

    # 9. Anything below PASS must never deploy -- no .CATRsc side effects
    _blk_fw = _tmp_studio_dir / "BlockedFw.edu"
    _blk_rsc_dir = _blk_fw / "CNext" / "resources" / "msgcatalog"
    _blk_rsc_dir.mkdir(parents=True)
    _blk_rsc = _blk_rsc_dir / "BlockedHdr.CATRsc"
    _blk_before = 'BlockedHdr.Blocked.Icon.Normal = "I_keepme";\n'
    _blk_rsc.write_text(_blk_before, encoding="utf-8")
    _orig_gen = UniversalIconStudio.generate_icon_bundle.__func__

    def _force_fail(cls, *a, **kw):
        _res = _orig_gen(cls, *a, **kw)
        _res["status"] = "FAIL"
        return _res

    try:
        UniversalIconStudio.generate_icon_bundle = classmethod(_force_fail)
        _blk = UniversalIconStudio.deploy_tool_icon("Blocked", _blk_fw,
                                                    stem="I_CADEBlocked",
                                                    asset_dir=_tmp_studio_dir)
    finally:
        UniversalIconStudio.generate_icon_bundle = classmethod(_orig_gen)
    check("deploy_tool_icon refuses a FAIL bundle", _blk["status"] == "FAIL", _blk["status"])
    check("refused deploy leaves .CATRsc untouched",
          _blk_rsc.read_text(encoding="utf-8") == _blk_before)
    check("refused deploy writes no runtime BMP",
          not list(_blk_fw.glob("CNext/resources/graphic/icons/normal/*.bmp")))
finally:
    shutil.rmtree(_tmp_studio_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
#  PART N: Mainline Workflow Activation & CLI Integration
# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("  N. Mainline Workflow Activation & CLI Integration")
print("=" * 60)

from icon_studio import generate_icon, deploy_icon
from cade import cmd_icon
from requirements import RequirementsClarifier
from kernel import Kernel, KernelMode

_tmp_n_dir = Path(tempfile.mkdtemp())
try:
    # 1. Functional generate_icon
    _n_gen = generate_icon("MyCustomCmd", metaphor="part_to_asm", out_dir=_tmp_n_dir)
    check("generate_icon() returns PASS", _n_gen["status"] == "PASS")
    check("generate_icon() outputs 22 BMP", Path(_n_gen["files"]["bmp_normal_22"]).exists())
    check("generate_icon() outputs 32 BMP", Path(_n_gen["files"]["bmp_large_32"]).exists())

    # 2. Functional deploy_icon
    _n_fw = _tmp_n_dir / "MyFramework.edu"
    _n_rsc_dir = _n_fw / "CNext" / "resources" / "msgcatalog"
    _n_rsc_dir.mkdir(parents=True)
    _n_rsc_file = _n_rsc_dir / "MyCmdHdr.CATRsc"
    _n_rsc_file.write_text('MyCmdHdr.MyCmd.Icon.Normal = "I_Old";\n', encoding="utf-8")

    _n_dep = deploy_icon("MyCmd", framework_dir=_n_fw, asset_dir=_tmp_n_dir)
    check("deploy_icon() returns SUCCESS", _n_dep["status"] == "SUCCESS")
    check("deploy_icon() normal deployed", Path(_n_dep["deployed_normal"]).exists())
    check("deploy_icon() large deployed", Path(_n_dep["deployed_large"]).exists())

    # 3. CLI cmd_icon invocation
    _cli_rc = cmd_icon(["DateStamp", "--out-dir", str(_tmp_n_dir)])
    check("cmd_icon generate exit code 0", _cli_rc == 0)
    _cli_dep_rc = cmd_icon(["DateStamp", "--deploy", str(_n_fw), "--out-dir", str(_tmp_n_dir)])
    check("cmd_icon deploy exit code 0", _cli_dep_rc == 0)

    # 4. RequirementsClarifier intent routing
    _clar = RequirementsClarifier().analyze("给 CAADateStamp 生成一个高清图标")
    check("RequirementsClarifier domain == icon", _clar.domain == "icon")
    _tr = getattr(_clar, "typed_requirement", None)
    check("RequirementsClarifier recommended_intent_type == GenerateIcon",
          _tr is not None and _tr.recommended_intent_type == "GenerateIcon")

    # 5. Kernel execution with preview
    _kernel = Kernel(workspace_root=str(_tmp_n_dir))
    _k_preview = _kernel.execute(KernelMode.DEVELOP, "为 CAADateStamp 制作图标", preview=True)
    check("Kernel preview status == pending_execution", _k_preview.get("status") == "pending_execution")
    _plan = _k_preview.get("data", {}).get("execute_plan", {})
    check("Kernel preview action == generate_icon", _plan.get("action") == "generate_icon")

    # 6. Kernel execution live
    #    The kernel calls generate_icon() with no out_dir when the workspace has
    #    no `.edu` framework, so it writes to icon_studio.ASSETS_DIR -- the real
    #    in-repo asset tree. Redirect that global for the duration of the test,
    #    otherwise every run silently regenerates I_CADECAADateStamp.* into the
    #    repository (the duplicate that had to be deleted twice).
    import icon_studio as _studio_mod
    _saved_assets_dir = _studio_mod.ASSETS_DIR
    _studio_mod.ASSETS_DIR = _tmp_n_dir
    try:
        _k_live = _kernel.execute(KernelMode.DEVELOP, "为 CAADateStamp 制作图标")
    finally:
        _studio_mod.ASSETS_DIR = _saved_assets_dir
    check("Kernel live execution status is successful", str(_k_live.get("status", "")).lower() in ("ok", "pass", "success"), str(_k_live.get("status")))
    check("Kernel live run wrote into the temp dir, not the repo asset tree",
          not (_saved_assets_dir / "I_CADECAADateStamp.bmp").exists()
          or (_tmp_n_dir / "I_CADECAADateStamp.bmp").exists())

    # ── Section O: Icon Studio Audit Regressions ──
    print("\n" + "=" * 60)
    print("  O. Icon Studio Audit Regressions")
    print("=" * 60)

    # O.1 deploy_tool_icon ignores comments and non-Normal/Large .Icon.* keys
    _o_fw = _tmp_n_dir / "RscEdge.edu"
    _o_rsc_dir = _o_fw / "CNext" / "resources" / "msgcatalog"
    _o_rsc_dir.mkdir(parents=True, exist_ok=True)
    _o_rsc = _o_rsc_dir / "EdgeToolHdr.CATRsc"
    _o_rsc.write_text(
        '// EdgeToolHdr.EdgeTool.Icon.Normal = "I_Commented";\n'
        'EdgeToolHdr.EdgeTool.Icon.Normal = "I_EdgeTool"; // inline\n'
        'EdgeToolHdr.EdgeTool.Icon.Focused = "I_EdgeTool_F";\n'
        'EdgeToolHdr.EdgeTool.Icon.Small = "I_EdgeTool_S";\n',
        encoding="utf-8",
    )
    _o_dep = _studio_mod.UniversalIconStudio.deploy_tool_icon(
        "EdgeTool", _o_fw, stem="I_CADEEdgeTool", asset_dir=_tmp_n_dir / "o_assets"
    )
    _o_rsc_out = _o_rsc.read_text(encoding="utf-8")
    check("O.1 deploy succeeds", _o_dep["status"] == "SUCCESS", str(_o_dep))
    check("O.1 commented .Icon.Normal untouched",
          '// EdgeToolHdr.EdgeTool.Icon.Normal = "I_Commented";' in _o_rsc_out, _o_rsc_out)
    check("O.1 .Icon.Focused untouched",
          'EdgeToolHdr.EdgeTool.Icon.Focused = "I_EdgeTool_F";' in _o_rsc_out, _o_rsc_out)
    check("O.1 .Icon.Small untouched",
          'EdgeToolHdr.EdgeTool.Icon.Small = "I_EdgeTool_S";' in _o_rsc_out, _o_rsc_out)
    check("O.1 .Icon.Normal updated preserving inline comment",
          'EdgeToolHdr.EdgeTool.Icon.Normal = "I_CADEEdgeTool"; // inline' in _o_rsc_out, _o_rsc_out)
    check("O.1 .Icon.Large inserted right after Normal",
          'EdgeToolHdr.EdgeTool.Icon.Large = "I_CADEEdgeTool_32";' in _o_rsc_out, _o_rsc_out)

    # O.2 missing input_image fails loudly instead of falling back to cube_solid
    _o_missing = _studio_mod.UniversalIconStudio.generate_icon_bundle(
        "I_CADEMissingLogo",
        input_image=_tmp_n_dir / "does_not_exist.png",
        out_dir=_tmp_n_dir / "o_missing",
    )
    check("O.2 missing input_image returns FAIL",
          _o_missing["status"] == "FAIL" and "not found" in _o_missing.get("reason", ""),
          str(_o_missing))

    # O.3 cmd_icon and icon_studio CLI handle FAIL + Path serialization + --out-dir
    _o_fail_rc = cmd_icon(["MissingImg", "--deploy", str(_o_fw), "--image", str(_tmp_n_dir / "nope.png"), "--out-dir", str(_tmp_n_dir / "o_cli")])
    check("O.3 cmd_icon deploy FAIL exits 1 without TypeError", _o_fail_rc == 1)
    _o_gen_fail_rc = cmd_icon(["MissingImg", "--image", str(_tmp_n_dir / "nope.png"), "--out-dir", str(_tmp_n_dir / "o_cli")])
    check("O.3 cmd_icon generate FAIL exits 1", _o_gen_fail_rc == 1)

    import subprocess as _sp
    _o_cli_out = _tmp_n_dir / "o_sub_out"
    _o_sub_ok = _sp.run(
        [sys.executable, str(SKILL_ROOT / "skills" / "icon_studio.py"),
         "SubTool", "--deploy", str(_o_fw), "--out-dir", str(_o_cli_out)],
        capture_output=True, text=True, timeout=60,
    )
    check("O.3 icon_studio CLI --deploy honours --out-dir",
          _o_sub_ok.returncode == 0 and (_o_cli_out / "I_CADESubTool.bmp").exists(),
          f"rc={_o_sub_ok.returncode} err={_o_sub_ok.stderr[:120]}")
    _o_sub_fail = _sp.run(
        [sys.executable, str(SKILL_ROOT / "skills" / "icon_studio.py"),
         "SubTool", "--image", str(_tmp_n_dir / "nope.png"), "--out-dir", str(_o_cli_out)],
        capture_output=True, text=True, timeout=60,
    )
    check("O.3 icon_studio CLI exits non-zero on FAIL", _o_sub_fail.returncode == 1,
          f"rc={_o_sub_fail.returncode}")

    # O.4 32px badges distinguish analyze / export / import from plus
    from PIL import Image as _OImg
    _o_b_plus = _studio_mod._overlay_pixel_badge(_OImg.new("RGB", (32, 32), _studio_mod.CATIA_BG), "plus").tobytes()
    _o_b_ana = _studio_mod._overlay_pixel_badge(_OImg.new("RGB", (32, 32), _studio_mod.CATIA_BG), "analyze").tobytes()
    _o_b_exp = _studio_mod._overlay_pixel_badge(_OImg.new("RGB", (32, 32), _studio_mod.CATIA_BG), "export").tobytes()
    _o_b_imp = _studio_mod._overlay_pixel_badge(_OImg.new("RGB", (32, 32), _studio_mod.CATIA_BG), "import").tobytes()
    check("O.4 32px analyze != plus", _o_b_ana != _o_b_plus)
    check("O.4 32px export != plus", _o_b_exp != _o_b_plus)
    check("O.4 32px import != plus", _o_b_imp != _o_b_plus)
    check("O.4 32px export != import", _o_b_exp != _o_b_imp)

    # O.5 notch_pocket renders distinct HD & pixel artwork and passes gate
    _o_cube = _studio_mod.UniversalIconStudio.generate_icon_bundle(
        "I_CADETestCube", metaphor="cube_solid", out_dir=_tmp_n_dir / "o_meta"
    )
    _o_pocket = _studio_mod.UniversalIconStudio.generate_icon_bundle(
        "I_CADETestPocket", metaphor="notch_pocket", out_dir=_tmp_n_dir / "o_meta"
    )
    check("O.5 notch_pocket passes gate", _o_pocket["status"] == "PASS",
          str((_o_pocket["manifest"]["lint_22"]["failures"], _o_pocket["manifest"]["lint_32"]["failures"])))
    check("O.5 notch_pocket 512 PNG differs from cube_solid",
          _o_pocket["files"]["png_512"].read_bytes() != _o_cube["files"]["png_512"].read_bytes())
    check("O.5 notch_pocket 22 BMP differs from cube_solid",
          _o_pocket["files"]["bmp_normal_22"].read_bytes() != _o_cube["files"]["bmp_normal_22"].read_bytes())
    check("O.5 notch_pocket 32 BMP differs from cube_solid",
          _o_pocket["files"]["bmp_large_32"].read_bytes() != _o_cube["files"]["bmp_large_32"].read_bytes())

    # O.6 overflow foreground colours map to nearest fg colour, never transparent index 0
    _o_many = _OImg.new("RGBA", (22, 22), (0, 0, 0, 0))
    _o_mpx = _o_many.load()
    for _y in range(1, 21):
        for _x in range(1, 21):
            _o_mpx[_x, _y] = ((_x * 11) % 256, (_y * 12) % 256, ((_x + _y) * 5) % 256, 255)
    _o_q = _studio_mod._quantize_to_catia_bmp(_o_many, 22, max_colors=8)
    _o_qpx = _o_q.load()
    _o_holes = sum(1 for _y in range(1, 21) for _x in range(1, 21) if _o_qpx[_x, _y] == 0)
    check("O.6 quantizer punches no transparent holes on colour overflow", _o_holes == 0, f"holes={_o_holes}")

    # O.7/O.8 external logo with dirty A=0 RGB and semi-transparent edge stays pure
    _o_ext = _tmp_n_dir / "ext_dirty.png"
    _o_src = _OImg.new("RGBA", (64, 64), (255, 0, 255, 0))  # dirty A=0 RGB
    _o_spx = _o_src.load()
    for _y in range(8, 56):
        for _x in range(8, 56):
            _o_spx[_x, _y] = (255, 0, 0, 160 if _x in (8, 55) or _y in (8, 55) else 255)
    _o_src.save(_o_ext, format="PNG")
    _o_pix_ext = _studio_mod._render_pixel_from_image(_o_ext, 22, _studio_mod.CATIA_BG)
    _o_edge_px = _o_pix_ext.getpixel((1, 10))
    check("O.7 semi-transparent red edge stays red without grey bg blend",
          _o_edge_px == (255, 0, 0), f"edge={_o_edge_px}")
    _o_ext_bundle = _studio_mod.UniversalIconStudio.generate_icon_bundle(
        "I_CADEExtDirty", input_image=_o_ext, out_dir=_tmp_n_dir / "o_ext"
    )
    check("O.8 512 master PNG alpha purity PASS on dirty external image",
          _o_ext_bundle["manifest"]["lint_png"]["png_512"]["status"] == "PASS",
          str(_o_ext_bundle["manifest"]["lint_png"]["png_512"]))

    # ── Section P: Icon Activation & execute_plan Closure Regressions ──
    print("\n" + "=" * 60)
    print("  P. Icon Activation & execute_plan Closure Regressions")
    print("=" * 60)

    # P.1 Full preview -> _execute_plan_dict() closure (isolated ASSETS_DIR)
    _p_single_ws = _tmp_n_dir / "p_single_ws"
    _p_single_ws.mkdir(parents=True, exist_ok=True)
    _p_kernel = Kernel(workspace_root=str(_p_single_ws))
    _p_prev = _p_kernel.execute(KernelMode.DEVELOP, "给 CAADateStamp 生成一个高清图标", preview=True)
    check("P.1a preview pending_execution", _p_prev.get("status") == "pending_execution")
    _p_plan = _p_prev.get("data", {}).get("execute_plan", {})
    check("P.1b preview action == generate_icon", _p_plan.get("action") == "generate_icon")
    check("P.1c tool_name extracted as CAADateStamp",
          _p_plan.get("parameters", {}).get("tool_name") == "CAADateStamp",
          str(_p_plan.get("parameters")))

    _saved_assets_dir = _studio_mod.ASSETS_DIR
    _studio_mod.ASSETS_DIR = _tmp_n_dir / "p_assets"
    _studio_mod.ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        _p_exec = _p_kernel._execute_plan_dict(_p_plan)
    finally:
        _studio_mod.ASSETS_DIR = _saved_assets_dir
    check("P.1d execute_plan generate_icon succeeds", _p_exec.get("status") == "ok", str(_p_exec.get("message")))
    check("P.1e output written to isolated ASSETS_DIR",
          (_tmp_n_dir / "p_assets" / "I_CADECAADateStamp.bmp").exists())

    # P.2 Security guards on execute_plan generate_icon
    import copy as _p_copy
    from kernel import compute_plan_digest as _p_digest

    _p_tampered = _p_copy.deepcopy(_p_plan)
    _p_tampered["parameters"]["tool_name"] = "TamperedTool"
    _p_t_res = _p_kernel._execute_plan_dict(_p_tampered)
    check("P.2a tampered digest rejected", _p_t_res.get("status") == "error" and "digest" in _p_t_res.get("message", "").lower())

    _p_extra = _p_copy.deepcopy(_p_plan)
    _p_extra["parameters"]["evil_flag"] = True
    _p_extra["plan_digest"] = _p_digest(_p_extra)
    _p_e_res = _p_kernel._execute_plan_dict(_p_extra)
    check("P.2b extra unknown param rejected", _p_e_res.get("status") == "error")

    _p_trav_name = _p_copy.deepcopy(_p_plan)
    _p_trav_name["parameters"]["tool_name"] = "../evil"
    _p_trav_name["plan_digest"] = _p_digest(_p_trav_name)
    check("P.2c tool_name traversal rejected", _p_kernel._execute_plan_dict(_p_trav_name).get("status") == "error")

    _p_trav_fw = _p_copy.deepcopy(_p_plan)
    _p_trav_fw["parameters"]["framework"] = "../Outside.edu"
    _p_trav_fw["plan_digest"] = _p_digest(_p_trav_fw)
    check("P.2d framework traversal rejected", _p_kernel._execute_plan_dict(_p_trav_fw).get("status") == "error")

    _p_bad_img = _p_copy.deepcopy(_p_plan)
    _p_bad_img["parameters"]["input_image"] = "../secret.png"
    _p_bad_img["plan_digest"] = _p_digest(_p_bad_img)
    check("P.2e relative input_image traversal rejected", _p_kernel._execute_plan_dict(_p_bad_img).get("status") == "error")

    _p_bad_ext = _p_copy.deepcopy(_p_plan)
    _p_bad_ext["parameters"]["input_image"] = "malware.exe"
    _p_bad_ext["plan_digest"] = _p_digest(_p_bad_ext)
    check("P.2f disallowed input_image extension rejected", _p_kernel._execute_plan_dict(_p_bad_ext).get("status") == "error")

    # P.3 Multi-framework workspace selection & ambiguity guard
    _p_multi_ws = _tmp_n_dir / "p_multi_ws"
    (_p_multi_ws / "Alpha.edu").mkdir(parents=True, exist_ok=True)
    (_p_multi_ws / "Beta.edu").mkdir(parents=True, exist_ok=True)
    _p_mk = Kernel(workspace_root=str(_p_multi_ws))

    _p_beta_prev = _p_mk.execute(KernelMode.DEVELOP, "为 Beta.edu 生成 MyCmd 图标", preview=True)
    _p_beta_plan = _p_beta_prev.get("data", {}).get("execute_plan", {})
    check("P.3a explicit Beta.edu selected",
          str(_p_beta_plan.get("parameters", {}).get("framework", "")).endswith("Beta.edu"),
          str(_p_beta_plan.get("parameters")))
    check("P.3b tool_name extracted as MyCmd with Beta.edu",
          _p_beta_plan.get("parameters", {}).get("tool_name") == "MyCmd",
          str(_p_beta_plan.get("parameters")))

    _p_amb_prev = _p_mk.execute(KernelMode.DEVELOP, "为 MyCmd 生成图标", preview=True)
    _p_amb_plan = _p_amb_prev.get("data", {}).get("execute_plan", {})
    check("P.3c multi-edu without explicit fw does not blind-pick",
          _p_amb_plan.get("parameters", {}).get("framework") is None
          and _p_amb_plan.get("preflight", {}).get("ambiguous_framework") is True,
          str(_p_amb_plan))

    # P.4 Diverse CN/EN activation utterances & external image extraction
    _p_cases = [
        ("帮我给 MyCmd 换个 logo", "MyCmd", None),
        ("generate icon for MyCmd", "MyCmd", None),
        ("create an icon for FooTool", "FooTool", None),
        ("remaster logo.png for MyCmd", "MyCmd", "logo.png"),
        ("replace icon for FooTool", "FooTool", None),
        ("优化 FooBar 图标", "FooBar", None),
        ("重绘 FooBar 图标", "FooBar", None),
        ("deploy icon for MyCmd to Alpha.edu", "MyCmd", None),
        ("CAADateStamp 高清图标", "CAADateStamp", None),
    ]
    for _req, _exp_tool, _exp_img in _p_cases:
        _r = _p_mk.execute(KernelMode.DEVELOP, _req, preview=True)
        _pl = _r.get("data", {}).get("execute_plan", {})
        _pr = _pl.get("parameters", {})
        check(f"P.4 route '{_req}' -> {_exp_tool}",
              _r.get("status") == "pending_execution"
              and _pl.get("action") == "generate_icon"
              and _pr.get("tool_name") == _exp_tool
              and _pr.get("input_image") == _exp_img,
              f"status={_r.get('status')}, params={_pr}, msg={_r.get('message')}")

    # P.5 Composite command request must NOT be hijacked by icon route
    _p_comp = _p_mk._parse_icon_request("创建一个带图标的命令 Foo")
    check("P.5a composite CN command request not hijacked", _p_comp is None, str(_p_comp))
    _p_comp_en = _p_mk._parse_icon_request("create a command Foo with icon")
    check("P.5b composite EN command request not hijacked", _p_comp_en is None, str(_p_comp_en))

    # P.6 RequirementsClarifier fixes
    _p_rc1 = RequirementsClarifier().analyze("replace icon for FooTool")
    check("P.6a 'replace icon for FooTool' -> domain=icon", _p_rc1.domain == "icon", _p_rc1.domain)
    check("P.6b 'replace icon for FooTool' not needs_clarification", _p_rc1.status != "needs_clarification", _p_rc1.status)

    _p_rc2 = RequirementsClarifier().analyze("create an icon for FooTool")
    check("P.6c 'create an icon for FooTool' -> goal=icon", _p_rc2.goal == "icon", _p_rc2.goal)
    check("P.6d 'create an icon for FooTool' -> GenerateIcon",
          getattr(_p_rc2.typed_requirement, "recommended_intent_type", None) == "GenerateIcon")

    _p_rc3 = RequirementsClarifier().analyze("更新 Alpha.edu 的图标")
    check("P.6e '更新 Alpha.edu 的图标' -> domain=icon", _p_rc3.domain == "icon", _p_rc3.domain)
    check("P.6f '更新 Alpha.edu 的图标' skips UIGeneratorClarifier",
          _p_rc3.status != "needs_clarification", str(_p_rc3.unresolved))

    _p_rc4 = RequirementsClarifier().analyze("replace part component")
    check("P.6g 'replace part component' does not misroute to icon", _p_rc4.domain != "icon", _p_rc4.domain)

    # P.7 Generic 'logo' no longer maps to stamp_clock
    _p_meta, _ = _studio_mod.UniversalIconStudio.resolve_metaphor_from_name("MyAppLogo")
    check("P.7 generic logo metaphor != stamp_clock", _p_meta == "cube_solid", _p_meta)

    # P.8 Dead import removed from kernel.py
    _p_kernel_src = (Path(__file__).resolve().parent.parent / "skills" / "kernel.py").read_text(encoding="utf-8")
    check("P.8 unused UniversalIconStudio import removed from kernel.py",
          "UniversalIconStudio" not in _p_kernel_src)

finally:
    shutil.rmtree(_tmp_n_dir, ignore_errors=True)


# ═══════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print(f"  RESULT: {passed}/{total} PASSED"
      + (f" ({total-passed} FAILED)" if total-passed > 0 else ""))
print("=" * 60)

# Cleanup
for f in CACHE_DIR.glob("*.bmp"):
    f.unlink()
for f in CACHE_DIR.glob("*.png"):
    f.unlink()

sys.exit(0 if passed == total else 1)
