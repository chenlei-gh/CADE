#!/usr/bin/env python3
"""
Phase 2 Convergence & Distillation Tests
========================================
Tests:
  #3 ECRCL — deterministic error-cluster root-cause localization & tier shift
  #4 Cost-aware stopping — time budget, build budget, oscillation, stagnation
  #5 Offline rule distillation — temp filtering, HeaderMap split, CLI JSON
"""

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SKILL = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL / "skills"))
sys.path.insert(0, str(SKILL / "tools"))

from repair import RepairLoop, RepairState
from repair_convergence import (
    ConvergenceTracker,
    classify_flip_tier_shift,
    cluster_root_causes,
    compact_clusters,
    diagnostic_tier,
)
from distill_rules import (
    distill_telemetry,
    format_markdown,
    is_synthetic_workspace,
)

total = passed = 0


def ck(label, ok, detail=""):
    global total, passed
    total += 1
    passed += 1 if ok else 0
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))


print("=" * 68)
print("  TEST: Phase 2 (ECRCL + Cost-Aware Stopping + Rule Distillation)")
print("=" * 68)

# ═══════════════════════════════════════════════════════════════════
# [1] ECRCL root-cause clustering (#3)
# ═══════════════════════════════════════════════════════════════════
print("\n[1] ECRCL root-cause clustering")

sample_diags = [
    # Tier 3 linker fallout in same module as compile error
    {"category": "compilation", "code": "LNK2019", "file": "DemoFw.edu/DemoMod.m/src/Foo.obj", "line": 0, "message": "unresolved external symbol Foo::Run"},
    {"category": "compilation", "code": "LNK2001", "file": "DemoFw.edu/DemoMod.m/src/Bar.obj", "line": 0, "message": "unresolved external symbol Bar::Init"},
    # Same-file cascade behind Tier 0 C1083
    {"category": "compilation", "code": "C2027", "file": "DemoFw.edu/DemoMod.m/src/Foo.cpp", "line": 42, "message": "use of undefined type 'MissingType'"},
    {"category": "compilation", "code": "C2039", "file": "DemoFw.edu/DemoMod.m/src/Foo.cpp", "line": 55, "message": "'GetValue': is not a member of 'MissingType'"},
    # Cross-file identical C1083 (root in header, repeat in .cpp)
    {"category": "compilation", "code": "C1083", "file": "DemoFw.edu/DemoMod.m/src/Foo.cpp", "line": 12, "message": "Cannot open include file: 'MissingHdr.h': No such file or directory"},
    {"category": "compilation", "code": "C1083", "file": "DemoFw.edu/DemoMod.m/src/Bar.cpp", "line": 8, "message": "Cannot open include file: 'MissingHdr.h': No such file or directory"},
    # Header-to-source propagation referencing MissingHdr
    {"category": "compilation", "code": "C2504", "file": "DemoFw.edu/DemoMod.m/src/Baz.cpp", "line": 20, "message": "'MissingHdr': base class undefined"},
    # Independent root cause in another module
    {"category": "compilation", "code": "C2143", "file": "OtherFw.edu/OtherMod.m/src/Qux.cpp", "line": 15, "message": "syntax error: missing ';' before '}'"},
]

rep = cluster_root_causes(sample_diags)
ck("compresses 8 diags into 2 root clusters",
   rep["cluster_count"] == 2 and rep["suppressed_count"] == 6,
   f"clusters={rep['cluster_count']}, suppressed={rep['suppressed_count']}")
ck("positive compression ratio",
   rep["compression_ratio"] == 0.75,
   f"ratio={rep['compression_ratio']}")
ck("top root cluster is Tier 0 C1083 MissingHdr.h",
   rep["clusters"][0]["tier"] == 0 and rep["clusters"][0]["code"] == "C1083"
   and rep["clusters"][0]["symbol"] == "MissingHdr.h",
   f"top={rep['clusters'][0]['code']} {rep['clusters'][0]['symbol']}")
ck("header cluster merges 3 .cpp and 2 .obj affected files",
   len(rep["clusters"][0]["affected_files"]) == 5,
   f"files={rep['clusters'][0]['affected_files']}")
ck("compact_clusters caps sample_symptoms and reports more_symptoms",
   len(compact_clusters(rep, max_symptoms_per_cluster=2)[0]["sample_symptoms"]) == 2
   and compact_clusters(rep, max_symptoms_per_cluster=2)[0]["more_symptoms"] == 4)

# Standalone linker errors without compile error group by (module, LNK)
lnk_only = [
    {"category": "compilation", "code": "LNK2019", "file": "A.edu/M.m/src/x.obj", "line": 0, "message": "unresolved A"},
    {"category": "compilation", "code": "LNK2001", "file": "A.edu/M.m/src/y.obj", "line": 0, "message": "unresolved B"},
]
lnk_rep = cluster_root_causes(lnk_only)
ck("standalone LNK errors cluster into 1 module link cluster",
   lnk_rep["cluster_count"] == 1 and lnk_rep["clusters"][0]["count"] == 2,
   f"count={lnk_rep['cluster_count']}")

# Tier-shift annotation
ts_unmask = classify_flip_tier_shift(
    [{"code": "C1083"}],
    [{"code": "C2039"}],
)
ck("C1083 -> C2039 annotated as unmasked_downstream",
   ts_unmask["unmasked_downstream"] is True
   and ts_unmask["fixed_min_tier"] == 0
   and ts_unmask["introduced_min_tier"] == 2)
ts_peer = classify_flip_tier_shift(
    [{"code": "C2653"}],
    [{"code": "C2504"}],
)
ck("C2653 -> C2504 is NOT unmasked_downstream (same tier)",
   ts_peer["unmasked_downstream"] is False)
ck("diagnostic_tier orders C1083 < C2653 < C2039 < LNK2019",
   diagnostic_tier({"code": "C1083"}) < diagnostic_tier({"code": "C2653"})
   < diagnostic_tier({"code": "C2039"}) < diagnostic_tier({"code": "LNK2019"}))

# ═══════════════════════════════════════════════════════════════════
# [2] Cost-aware stopping (#4)
# ═══════════════════════════════════════════════════════════════════
print("\n[2] Cost-aware stopping")

# 2a. Build budget stops before spawning verify rebuild
ws_b = Path(tempfile.mkdtemp(prefix="cade_p2_budget_"))
try:
    (ws_b / "A.cpp").write_text("// stub\n", encoding="utf-8")
    loop_b = RepairLoop(workspace_root=ws_b, with_build=True, max_build_calls=1)
    loop_b._diagnose_static = lambda: {"total": 0, "auto_fixable": 0, "diagnostics": []}
    b_calls = {"n": 0}
    def _fake_build_b():
        b_calls["n"] += 1
        return {
            "total": 1, "auto_fixable": 1,
            "diagnostics": [{
                "severity": "error", "category": "compilation", "code": "C2653",
                "file": "A.cpp", "message": "not a class",
                "auto_fixable": True,
                "fix_plan": {"action": "append_line", "file": "A.cpp", "line": "// fix"},
            }],
        }
    loop_b._diagnose_build = _fake_build_b
    res_b = loop_b.run()
    ck("build_budget_exceeded stops before 2nd build",
       res_b.state == RepairState.ESCALATED
       and res_b.stop_reason == "build_budget_exceeded"
       and b_calls["n"] == 1
       and res_b.budget_report.get("build_calls") == 1,
       f"stop={res_b.stop_reason}, calls={b_calls['n']}")
finally:
    shutil.rmtree(ws_b, ignore_errors=True)

# 2b. Time budget exceeded before initial build
ws_t = Path(tempfile.mkdtemp(prefix="cade_p2_time_"))
try:
    loop_t = RepairLoop(workspace_root=ws_t, with_build=True, time_budget_s=0.0)
    loop_t._diagnose_static = lambda: {"total": 0, "auto_fixable": 0, "diagnostics": []}
    t_calls = {"n": 0}
    loop_t._diagnose_build = lambda: (t_calls.__setitem__("n", t_calls["n"] + 1) or {"total": 0, "auto_fixable": 0, "diagnostics": []})
    res_t = loop_t.run()
    ck("time_budget_exceeded=0 stops before initial build",
       res_t.state == RepairState.ESCALATED
       and res_t.stop_reason == "time_budget_exceeded"
       and t_calls["n"] == 0,
       f"stop={res_t.stop_reason}, calls={t_calls['n']}")
finally:
    shutil.rmtree(ws_t, ignore_errors=True)

# 2c. ConvergenceTracker detects oscillation (A -> B -> A)
tr = ConvergenceTracker(time_budget_s=60.0, max_stagnation=5)
d_a = [{"category": "compilation", "code": "C2653", "file": "A.cpp", "message": "err A"}]
d_b = [{"category": "compilation", "code": "C2065", "file": "B.cpp", "message": "err B"}]
tr.seed_initial(d_a, 1)
s1 = tr.record_round(1, d_b, 1, fixes_applied=1)
s2 = tr.record_round(2, d_a, 1, fixes_applied=1)
ck("oscillation detected on A -> B -> A",
   s1 is None and s2 == "oscillation",
   f"s1={s1}, s2={s2}")

# 2d. ConvergenceTracker detects stagnation (no cluster/total drop for 2 rounds)
tr_s = ConvergenceTracker(time_budget_s=60.0, max_stagnation=2)
d_1 = [{"category": "compilation", "code": "C2653", "file": "A.cpp", "message": "err 1"}]
d_2 = [{"category": "compilation", "code": "C2653", "file": "C.cpp", "message": "err 2"}]
tr_s.seed_initial(d_1, 1)
r1 = tr_s.record_round(1, d_2, 1, fixes_applied=1)
d_3 = [{"category": "compilation", "code": "C2653", "file": "D.cpp", "message": "err 3"}]
r2 = tr_s.record_round(2, d_3, 1, fixes_applied=1)
ck("stagnation detected after 2 non-improving rounds",
   r1 is None and r2 == "stagnation",
   f"r1={r1}, r2={r2}")

# 2e. RepairLoop orders fixes by tier and reports unmasked_downstream on C1083 -> C2039
ws_o = Path(tempfile.mkdtemp(prefix="cade_p2_order_"))
try:
    (ws_o / "A.cpp").write_text("// stub\n", encoding="utf-8")
    loop_o = RepairLoop(workspace_root=ws_o, with_build=True)
    loop_o._diagnose_static = lambda: {"total": 0, "auto_fixable": 0, "diagnostics": []}
    seq = iter([
        {
            "total": 2, "auto_fixable": 2,
            "diagnostics": [
                {
                    "severity": "error", "category": "compilation", "code": "C2039",
                    "file": "A.cpp", "message": "not a member",
                    "auto_fixable": True,
                    "fix_plan": {"action": "append_line", "file": "A.cpp", "line": "// tier2"},
                },
                {
                    "severity": "error", "category": "compilation", "code": "C1083",
                    "file": "A.cpp", "message": "Cannot open include file: 'Foo.h'",
                    "auto_fixable": True,
                    "fix_plan": {"action": "append_line", "file": "A.cpp", "line": "// tier0"},
                },
            ],
        },
        {
            "total": 1, "auto_fixable": 0,
            "diagnostics": [{
                "severity": "error", "category": "compilation", "code": "C2440",
                "file": "A.cpp", "message": "cannot convert",
                "auto_fixable": False, "fix_plan": None,
            }],
        },
    ])
    loop_o._diagnose_build = lambda: next(seq)
    res_o = loop_o.run()
    ck("C1083 -> C2440 keeps ESCALATED regression gate and annotates unmasked_downstream",
       res_o.state == RepairState.ESCALATED
       and res_o.stop_reason == "regression"
       and res_o.details[0]["flip_set"]["unmasked_downstream"] is True
       and "deeper compiler tier" in res_o.message,
       f"msg={res_o.message}")
    ck("to_dict includes root_cause_clusters, stop_reason, budget_report",
       all(k in res_o.to_dict() for k in ("root_cause_clusters", "stop_reason", "budget_report")))
finally:
    shutil.rmtree(ws_o, ignore_errors=True)

# 2f. Preview mode attaches root_cause_clusters without invoking build
ws_p = Path(tempfile.mkdtemp(prefix="cade_p2_prev_"))
try:
    loop_p = RepairLoop(workspace_root=ws_p, preview=True)
    loop_p._diagnose_static = lambda: {
        "total": 2, "auto_fixable": 0,
        "diagnostics": [
            {"severity": "error", "category": "static", "code": "C1083", "file": "X.cpp", "message": "Cannot open include file: 'H.h'"},
            {"severity": "error", "category": "static", "code": "C1083", "file": "Y.cpp", "message": "Cannot open include file: 'H.h'"},
        ],
    }
    res_p = loop_p.run()
    ck("preview collapses 2 identical C1083 into 1 cluster",
       res_p.state == RepairState.PREVIEW
       and len(res_p.root_cause_clusters) == 1
       and res_p.root_cause_clusters[0]["count"] == 2)
finally:
    shutil.rmtree(ws_p, ignore_errors=True)

# ═══════════════════════════════════════════════════════════════════
# [3] Offline telemetry rule distillation (#5)
# ═══════════════════════════════════════════════════════════════════
print("\n[3] Offline rule distillation")

ck("is_synthetic_workspace detects Temp/cade_ paths",
   is_synthetic_workspace(r"C:\Users\DELL\AppData\Local\Temp\cade_test_123\ws") is True
   and is_synthetic_workspace(r"D:\Vault\FSWorkspaces") is False)

tmp_dir = Path(tempfile.mkdtemp(prefix="cade_p2_distill_"))
try:
    gate_log = tmp_dir / "build_gate_log.jsonl"
    kernel_log = tmp_dir / "kernel_log.jsonl"
    gate_lines = [
        # Synthetic temp fixture records (must be filtered by default!)
        {"time": "2026-12-20T10:00:00", "workspace": r"C:\Temp\cade_fixture_1\ws", "kind": "finding", "decision": "BLOCK", "rule": "include", "severity": "error", "symbol": "FakeHdr", "module": "TmpMod.m", "message": "bad 'FakeHdr'"},
        {"time": "2026-12-20T10:00:00", "workspace": r"C:\Temp\cade_fixture_1\ws", "kind": "finding", "decision": "BLOCK", "rule": "include", "severity": "error", "symbol": "FakeHdr", "module": "TmpMod.m", "message": "bad 'FakeHdr'"},
        {"time": "2026-12-20T10:00:00", "workspace": r"C:\Temp\cade_fixture_1\ws", "kind": "finding", "decision": "BLOCK", "rule": "include", "severity": "error", "symbol": "FakeHdr", "module": "TmpMod.m", "message": "bad 'FakeHdr'"},
        # Real workspace records: 3x real B28 header, 3x local header, 3x SKIP
        {"time": "2026-12-20T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "CATDynBoolean", "module": "M1.m", "evidence": "header_map", "message": "missing link for 'CATDynBoolean'"},
        {"time": "2026-12-21T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "CATDynBoolean", "module": "M2.m", "evidence": "header_map", "message": "missing link for 'CATDynBoolean'"},
        {"time": "2026-12-22T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "CATDynBoolean", "module": "M1.m", "evidence": "header_map", "message": "missing link for 'CATDynBoolean'"},
        {"time": "2026-12-20T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "clipper.h", "module": "M1.m", "evidence": "header_map", "message": "unknown header 'clipper.h'"},
        {"time": "2026-12-21T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "clipper.h", "module": "M1.m", "evidence": "header_map", "message": "unknown header 'clipper.h'"},
        {"time": "2026-12-22T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "clipper.h", "module": "M1.m", "evidence": "header_map", "message": "unknown header 'clipper.h'"},
        {"time": "2026-12-20T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "run", "decision": "SKIP"},
        {"time": "2026-12-21T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "run", "decision": "SKIP"},
        {"time": "2026-12-22T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "run", "decision": "SKIP"},
        {"time": "2026-12-22T10:05:00", "workspace": r"D:\Work\RealWS", "kind": "run", "decision": "BLOCK"},
    ]
    gate_log.write_text("\n".join(json.dumps(x) for x in gate_lines) + "\n", encoding="utf-8")
    kernel_lines = [
        {"kind": "run", "mode": "develop", "status": "ok", "end_state": "completed", "duration_ms": 100},
        {"kind": "run", "mode": "develop", "status": "error", "end_state": "failed", "duration_ms": 500},
        {"kind": "run", "mode": "analyze", "status": "ok", "end_state": "completed", "duration_ms": 50},
    ]
    kernel_log.write_text("\n".join(json.dumps(x) for x in kernel_lines) + "\n", encoding="utf-8")

    fake_lookup = lambda sym: "TopologicalOperators" if sym == "CATDynBoolean" else None
    dist = distill_telemetry(
        gate_log=gate_log,
        kernel_log=kernel_log,
        min_occurrences=3,
        header_lookup=fake_lookup,
        auto_load_header_map=False,
    )
    ck("distill schema is cade.distilled_rules/1 and read_only",
       dist["schema"] == "cade.distilled_rules/1" and dist["read_only"] is True)
    ck("filters 3 temp fixture records",
       dist["build_gate"]["filtered_temp_records"] == 3
       and all(c["symbol"] != "FakeHdr" for c in dist["build_gate"]["candidates"]))
    cats = {c["symbol"]: c["category"] for c in dist["build_gate"]["candidates"]}
    ck("distinguishes real B28 header from local/third-party header",
       cats.get("CATDynBoolean") == "real_header_missing_link_or_prereq"
       and cats.get("clipper.h") == "non_b28_or_local_header",
       f"cats={cats}")
    ck("detects gate_bypass_hotspot",
       len(dist["build_gate"]["bypass_hotspots"]) == 1
       and dist["build_gate"]["bypass_hotspots"][0]["skip_runs"] == 3)
    ck("summarizes kernel outcomes and latency quantiles",
       dist["kernel"]["runs"] == 3
       and dist["kernel"]["latency_by_mode"]["develop"]["max_ms"] == 500)
    md = format_markdown(dist)
    ck("format_markdown renders table and hotspot section",
       "Top Candidate Rules" in md and "Gate Bypass Hotspots" in md)

    # Real HeaderMap integration check (skipped only if SDK cache absent)
    from distill_rules import _default_header_lookup
    real_lookup = _default_header_lookup()
    if real_lookup is not None:
        ck("default HeaderMap lookup resolves CATDynBoolean -> TopologicalOperators",
           real_lookup("CATDynBoolean") == "TopologicalOperators",
           f"got={real_lookup('CATDynBoolean')}")
        ck("default HeaderMap lookup returns None for clipper.h",
           real_lookup("clipper.h") is None,
           f"got={real_lookup('clipper.h')}")

    # Historical method_index warnings recorded under rule="include",
    # new rule="method" findings, and own-header missing #include warnings.
    extra_lines = [
        {"time": "2026-12-10T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "CATDynBoolean", "module": "M1.m", "evidence": "method_index", "message": "'CATDynBoolean' has no method 'Run' (receiver: pOp)."},
        {"time": "2026-12-11T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "CATDynBoolean", "module": "M2.m", "evidence": "method_index", "message": "'CATDynBoolean' has no method 'Run' (receiver: pOp)."},
        {"time": "2026-12-18T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "CATDynBoolean", "module": "M1.m", "evidence": "method_index", "message": "'CATDynBoolean' has no method 'Run' (receiver: pOp)."},
        {"time": "2026-12-23T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "method", "severity": "warning", "symbol": "CATTopPrism", "module": "M3.m", "evidence": "method_index", "message": "'CATTopPrism' has no method 'Foo' (receiver: pPrism)."},
        {"time": "2026-12-23T11:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "method", "severity": "warning", "symbol": "CATTopPrism", "module": "M3.m", "evidence": "method_index", "message": "'CATTopPrism' has no method 'Foo' (receiver: pPrism)."},
        {"time": "2026-12-23T12:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "method", "severity": "warning", "symbol": "CATTopPrism", "module": "M3.m", "evidence": "method_index", "message": "'CATTopPrism' has no method 'Foo' (receiver: pPrism)."},
        {"time": "2026-12-15T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "OwnHdr.h", "module": "M1.m", "evidence": "header_map", "message": "Missing #include for own header 'OwnHdr.h'"},
        {"time": "2026-12-16T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "OwnHdr.h", "module": "M1.m", "evidence": "header_map", "message": "Missing #include for own header 'OwnHdr.h'"},
        {"time": "2026-12-17T10:00:00", "workspace": r"D:\Work\RealWS", "kind": "finding", "decision": "WARN", "rule": "include", "severity": "warning", "symbol": "OwnHdr.h", "module": "M1.m", "evidence": "header_map", "message": "Missing #include for own header 'OwnHdr.h'"},
    ]
    gate_log.write_text("\n".join(json.dumps(x) for x in gate_lines + extra_lines) + "\n", encoding="utf-8")
    dist2 = distill_telemetry(
        gate_log=gate_log,
        kernel_log=kernel_log,
        min_occurrences=3,
        header_lookup=fake_lookup,
        auto_load_header_map=False,
    )
    by_pair = {(c["rule"], c["symbol"], c["category"]): c for c in dist2["build_gate"]["candidates"]}
    ck("separates historical method_index CATDynBoolean from header_map CATDynBoolean",
       ("include", "CATDynBoolean", "method_index_mismatch") in by_pair
       and ("include", "CATDynBoolean", "real_header_missing_link_or_prereq") in by_pair
       and by_pair[("include", "CATDynBoolean", "method_index_mismatch")].get("sdk_framework") is None
       and by_pair[("include", "CATDynBoolean", "method_index_mismatch")]["first_seen"] == "2026-12-10T10:00:00"
       and by_pair[("include", "CATDynBoolean", "method_index_mismatch")]["last_seen"] == "2026-12-18T10:00:00",
       f"keys={list(by_pair.keys())}")
    ck("classifies rule=method as method_index_mismatch",
       ("method", "CATTopPrism", "method_index_mismatch") in by_pair,
       f"keys={list(by_pair.keys())}")
    ck("classifies Missing #include for own header as own_header_missing_include",
       ("include", "OwnHdr.h", "own_header_missing_include") in by_pair,
       f"keys={list(by_pair.keys())}")
    md2 = format_markdown(dist2)
    ck("format_markdown includes Last Seen column and hotspot last SKIP date",
       "Last Seen" in md2 and "2026-12-18" in md2 and "last SKIP 2026-12-22" in md2,
       md2[:400])
    ck("bypass_hotspot records last_skip and last_block",
       dist2["build_gate"]["bypass_hotspots"][0]["last_skip"] == "2026-12-22T10:00:00"
       and dist2["build_gate"]["bypass_hotspots"][0]["last_block"] == "2026-12-22T10:05:00")

    # Verifier & build_gate contract check: wrong-receiver emits category="method"
    # and _evidence_of maps it to "method_index".
    from verifier import CodeVerifier
    from build_gate import _evidence_of
    _cv = CodeVerifier(SKILL)
    _issues = _cv.verify_file("Bad.cpp", "void f(CATIContainer_var spCont) {\n  spCont->GetAllChildren();\n}\n")
    _wrong = [i for i in _issues if "has no method" in i.message]
    ck("CodeVerifier emits category='method' and build_gate maps to 'method_index'",
       len(_wrong) == 1 and _wrong[0].category == "method" and _evidence_of(_wrong[0]) == "method_index",
       f"wrong={[(i.category, i.message) for i in _wrong]}")

    # CLI --json test
    proc = subprocess.run(
        [
            sys.executable,
            str(SKILL / "tools" / "distill_rules.py"),
            "--gate-log", str(gate_log),
            "--kernel-log", str(kernel_log),
            "--min-occurrences", "3",
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    parsed_cli = json.loads(proc.stdout) if proc.returncode == 0 else {}
    ck("CLI --json exits 0 with valid schema",
       proc.returncode == 0 and parsed_cli.get("schema") == "cade.distilled_rules/1",
       f"rc={proc.returncode}, err={proc.stderr[:120]}")
finally:
    shutil.rmtree(tmp_dir, ignore_errors=True)

print("\n" + "=" * 68)
print(f"  PHASE 2 CONVERGENCE TESTS: {passed}/{total}")
print("=" * 68)
sys.exit(0 if passed == total else 1)
