#!/usr/bin/env python3
"""
Repair Loop Contract Tests (L2)
================================
Verify RepairLoop state machine contract.

Contract:
  - fix in 1 attempt → status=fixed, attempts=1
  - fix after retries → status=fixed, attempts=N
  - max retries exceeded → status=escalated, attempts=3
  - no issues → status=no_issues
"""

import shutil
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL / "skills"))

from repair import RepairLoop, RepairResult, RepairState

total = passed = 0


def ck(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))


print("=" * 60)
print("  Repair Loop Contract Tests (L2)")
print("=" * 60)

# ═══════════════════════════════════════════════════════════════════
# [1] RepairResult data structure
# ═══════════════════════════════════════════════════════════════════
print("\n[1] RepairResult structure")
r = RepairResult(state=RepairState.FIXED, attempts=1, fixes_applied=1)
ck("has state", r.state == RepairState.FIXED)
ck("has attempts", r.attempts == 1)
ck("has fixes_applied", r.fixes_applied == 1)
ck("is_success is True", r.is_success())
ck("to_dict works", isinstance(r.to_dict(), dict))

# ═══════════════════════════════════════════════════════════════════
# [2] RepairResult — escalated
# ═══════════════════════════════════════════════════════════════════
print("\n[2] RepairResult — escalated")
r = RepairResult(state=RepairState.ESCALATED, attempts=3, fixes_applied=0,
                 message="Max retries exceeded")
ck("state is ESCALATED", r.state == RepairState.ESCALATED)
ck("attempts is 3", r.attempts == 3)
ck("is_success is False", not r.is_success())

# ═══════════════════════════════════════════════════════════════════
# [3] RepairResult — no_issues
# ═══════════════════════════════════════════════════════════════════
print("\n[3] RepairResult — no issues")
r = RepairResult(state=RepairState.NO_ISSUES, attempts=0, fixes_applied=0)
ck("state is NO_ISSUES", r.state == RepairState.NO_ISSUES)
ck("is_success is True (no issues = success)", r.is_success())

# ═══════════════════════════════════════════════════════════════════
# [4] RepairLoop — empty workspace (no issues)
# ═══════════════════════════════════════════════════════════════════
print("\n[4] RepairLoop — empty workspace")
ws = Path(tempfile.mkdtemp(prefix="cade_repair_"))
loop = RepairLoop(workspace_root=ws)
result = loop.run()
ck("returns RepairResult", isinstance(result, RepairResult))
ck("no issues in empty workspace",
   result.state in (RepairState.NO_ISSUES, RepairState.FIXED),
   f"state={result.state.value if hasattr(result.state, 'value') else result.state}")
shutil.rmtree(ws, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════════
# [5] RepairLoop max retries = 3
# ═══════════════════════════════════════════════════════════════════
print("\n[5] RepairLoop max retries")
ck("MAX_RETRIES is defined", hasattr(RepairLoop, "MAX_RETRIES"))
ck("MAX_RETRIES is 3", RepairLoop.MAX_RETRIES == 3)

# ═══════════════════════════════════════════════════════════════════
# [6] RepairState enumeration
# ═══════════════════════════════════════════════════════════════════
print("\n[6] RepairState enumeration")
ck("has FIXED", hasattr(RepairState, "FIXED"))
ck("has ESCALATED", hasattr(RepairState, "ESCALATED"))
ck("has NO_ISSUES", hasattr(RepairState, "NO_ISSUES"))
ck("has IN_PROGRESS", hasattr(RepairState, "IN_PROGRESS"))
ck("has FAILED", hasattr(RepairState, "FAILED"))

# ═══════════════════════════════════════════════════════════════════
# [7] RepairLoop — handles nonexistent workspace
# ═══════════════════════════════════════════════════════════════════
print("\n[7] RepairLoop — nonexistent workspace")
loop = RepairLoop(workspace_root=Path("/nonexistent/path/12345"))
result = loop.run()
ck("handles gracefully",
   isinstance(result, RepairResult),
   f"state={result.state.value if hasattr(result.state, 'value') else result.state}")

# ═══════════════════════════════════════════════════════════════════
# [8] Flip-Set computation (CAG-Nest) & regression gating
# ═══════════════════════════════════════════════════════════════════
print("\n[8] Flip-Set gating & regression stop")
before_d = [
    {"category": "compilation", "code": "C2653", "file": "A.cpp", "message": "not a class"},
    {"category": "compilation", "code": "C1083", "file": "B.cpp", "message": "missing h"},
]
after_better = [
    {"category": "compilation", "code": "C1083", "file": "B.cpp", "message": "missing h"},
]
after_worse = [
    {"category": "compilation", "code": "C1083", "file": "B.cpp", "message": "missing h"},
    {"category": "compilation", "code": "C2065", "file": "A.cpp", "message": "undeclared id"},
]
fs_ok = RepairLoop._compute_flip_set(before_d, after_better)
ck("improving flip-set has regressed=False",
   fs_ok["regressed"] is False and len(fs_ok["fixed"]) == 1
   and len(fs_ok["introduced"]) == 0 and len(fs_ok["unchanged"]) == 1)
fs_bad = RepairLoop._compute_flip_set(before_d, after_worse)
ck("regressing flip-set has regressed=True with introduced error",
   fs_bad["regressed"] is True and len(fs_bad["fixed"]) == 1
   and len(fs_bad["introduced"]) == 1 and len(fs_bad["unchanged"]) == 1)

# Simulate a build repair round that introduces a net-new error: must escalate immediately.
ws_reg = Path(tempfile.mkdtemp(prefix="cade_repair_flip_"))
target_cpp = ws_reg / "A.cpp"
target_cpp.write_text("// stub\n", encoding="utf-8")
loop_reg = RepairLoop(workspace_root=ws_reg, with_build=True)
plan_a = {"action": "append_line", "file": "A.cpp", "line": "// patch A"}
loop_reg._diagnose_static = lambda: {"total": 0, "auto_fixable": 0, "diagnostics": []}
build_seq = iter([
    {
        "total": 1,
        "auto_fixable": 1,
        "diagnostics": [{
            "severity": "error", "category": "compilation", "code": "C2653",
            "file": "A.cpp", "message": "not a class",
            "auto_fixable": True, "fix_plan": plan_a,
        }],
    },
    {
        "total": 1,
        "auto_fixable": 0,
        "diagnostics": [{
            "severity": "error", "category": "compilation", "code": "C2065",
            "file": "A.cpp", "message": "undeclared id",
            "auto_fixable": False, "fix_plan": None,
        }],
    },
])
loop_reg._diagnose_build = lambda: next(build_seq)
res_reg = loop_reg.run()
ck("regression stops on attempt 1 with ESCALATED and flip_set detail",
   res_reg.state == RepairState.ESCALATED
   and res_reg.attempts == 1
   and "new error" in res_reg.message
   and bool(res_reg.details)
   and res_reg.details[0].get("flip_set", {}).get("regressed") is True,
   f"state={res_reg.state}, attempts={res_reg.attempts}, msg={res_reg.message}")
shutil.rmtree(ws_reg, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════════
# [9] Trajectory dedup — identical fix signature is not retried
# ═══════════════════════════════════════════════════════════════════
print("\n[9] Trajectory dedup")
sig1 = RepairLoop._fix_plan_signature({"action": "append_line", "file": "A\\B.cpp", "line": "x"})
sig2 = RepairLoop._fix_plan_signature({"action": "append_line", "file": "a/b.cpp", "line": "x"})
ck("normalized fix signatures match across slash/case", sig1 == sig2)

# Unchanged remaining error with already-tried plan must stop after attempt 1
# instead of re-running mkmk against stale auto_fixable plans.
ws_stale = Path(tempfile.mkdtemp(prefix="cade_repair_stale_"))
(ws_stale / "B.cpp").write_text("// stub\n", encoding="utf-8")
loop_stale = RepairLoop(workspace_root=ws_stale, with_build=True)
plan_b = {"action": "append_line", "file": "B.cpp", "line": "// patch B"}
diag_b = {
    "severity": "error", "category": "compilation", "code": "C2653",
    "file": "B.cpp", "message": "still failing",
    "auto_fixable": True, "fix_plan": plan_b,
}
build_calls = {"n": 0}
def _fake_build_stale():
    build_calls["n"] += 1
    return {"total": 1, "auto_fixable": 1, "diagnostics": [diag_b]}
loop_stale._diagnose_static = lambda: {"total": 0, "auto_fixable": 0, "diagnostics": []}
loop_stale._diagnose_build = _fake_build_stale
res_stale = loop_stale.run()
ck("stale already-tried plan stops without extra mkmk rebuilds",
   res_stale.state == RepairState.ESCALATED
   and res_stale.attempts == 1
   and build_calls["n"] == 2,
   f"attempts={res_stale.attempts}, build_calls={build_calls['n']}")
shutil.rmtree(ws_stale, ignore_errors=True)

print(f"\n{'='*60}")
print(f"  Total: {passed}/{total} passed")
print(f"{'='*60}")
sys.exit(0 if passed == total else 1)
