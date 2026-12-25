#!/usr/bin/env python3
"""
Offline Telemetry Rule Distiller (Phase 2: #5)
==============================================
Read-only CLI & library that aggregates CADE's append-only JSONL telemetry
(``cache/build_gate_log.jsonl`` and ``cache/kernel_log.jsonl``) into ranked,
evidence-backed candidate rules / knowledge-gap items for human review.

Key design guarantees:
  1. **Filters synthetic/temp test runs by default** (``Temp``, ``/tmp/``,
     ``cade_*``, ``pytest``, ``mock_build``) so test fixtures do not drown
     real developer workspaces.
  2. **Strictly read-only**: never mutates ``knowledge/``, ``verifier.py``,
     or ``build_gate.py``. Every output item is a *candidate for review*.
  3. **HeaderMap cross-check (fail-open)**: splits repeated ``include``
     findings into real B28 SDK headers (missing ``LINK_WITH``/prereq or
     noisy rule) vs local/third-party/fabricated headers.

Usage:
  python tools/distill_rules.py [--days 90] [--min-occurrences 3] [--json]
  python tools/distill_rules.py --gate-log PATH --kernel-log PATH --out report.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GATE_LOG = SKILL_ROOT / "cache" / "build_gate_log.jsonl"
DEFAULT_KERNEL_LOG = SKILL_ROOT / "cache" / "kernel_log.jsonl"

_TEMP_PATH_RE = re.compile(
    r"(?:appdata[/\\]local[/\\]temp|[/\\]tmp[/\\]|[/\\]temp[/\\]|pytest-|cade_[a-z0-9_]+|mock_build)",
    re.IGNORECASE,
)


def is_synthetic_workspace(workspace: str) -> bool:
    """True when a logged workspace path looks like a temp/test fixture."""
    ws = str(workspace or "").strip()
    if not ws:
        return False
    return bool(_TEMP_PATH_RE.search(ws))


def _load_jsonl(path: Path, days: Optional[int] = None) -> Tuple[List[Dict[str, Any]], int]:
    """Load JSONL records within ``days`` window; returns ``(records, malformed)``."""
    if not path.is_file():
        return [], 0
    cutoff = (datetime.now().timestamp() - days * 86400) if days is not None else None
    records: List[Dict[str, Any]] = []
    malformed = 0
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                malformed += 1
                continue
            if not isinstance(rec, dict):
                malformed += 1
                continue
            if cutoff is not None:
                ts_raw = rec.get("time")
                if ts_raw:
                    try:
                        if datetime.fromisoformat(str(ts_raw)).timestamp() < cutoff:
                            continue
                    except ValueError:
                        pass
            records.append(rec)
    return records, malformed


def _normalize_message_template(message: str) -> str:
    """Collapse quoted symbols and line numbers so identical patterns group."""
    msg = re.sub(r"'[^']+'", "'<SYM>'", str(message or "").strip())
    msg = re.sub(r"\bline\s+\d+\b", "line <N>", msg, flags=re.IGNORECASE)
    return msg[:160]


def _default_header_lookup() -> Optional[Callable[[str], Optional[str]]]:
    """Return ``stem -> framework`` lookup using HeaderMap, or None if unavailable."""
    try:
        skills_dir = str(SKILL_ROOT / "skills")
        if skills_dir not in sys.path:
            sys.path.insert(0, skills_dir)
        from header_map import HeaderMap

        hm = HeaderMap.load(SKILL_ROOT)
        if not hm or hm.header_count == 0:
            return None

        def _lookup(symbol: str) -> Optional[str]:
            stem = symbol.strip()
            if stem.lower().endswith((".h", ".hpp", ".hxx")):
                stem = stem.rsplit(".", 1)[0]
            info = hm.lookup(stem)
            if not info:
                return None
            # HeaderMap.lookup() returns (module_name, framework_name)
            return str(info[1] or "") or None

        return _lookup
    except Exception:
        return None


def _percentile(values: List[int], q: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return s[idx]


def distill_build_gate(
    gate_log: Path,
    *,
    days: Optional[int] = None,
    include_temp: bool = False,
    min_occurrences: int = 3,
    header_lookup: Optional[Callable[[str], Optional[str]]] = None,
    auto_load_header_map: bool = True,
) -> Dict[str, Any]:
    """Distill candidate rules and hotspots from ``build_gate_log.jsonl``."""
    raw_records, malformed = _load_jsonl(gate_log, days=days)
    filtered_temp = 0
    runs: List[Dict[str, Any]] = []
    findings: List[Dict[str, Any]] = []

    for rec in raw_records:
        ws = str(rec.get("workspace") or "")
        if not include_temp and is_synthetic_workspace(ws):
            filtered_temp += 1
            continue
        if rec.get("kind") == "run":
            runs.append(rec)
        elif rec.get("kind") == "finding":
            findings.append(rec)

    if header_lookup is None and auto_load_header_map:
        header_lookup = _default_header_lookup()

    decision_counts = Counter(str(r.get("decision") or "UNKNOWN") for r in runs)
    skip_by_ws: Dict[str, Counter] = defaultdict(Counter)
    last_ts_by_ws: Dict[Tuple[str, str], str] = {}
    for r in runs:
        ws = str(r.get("workspace") or "<unknown>")
        dec = str(r.get("decision") or "UNKNOWN")
        skip_by_ws[ws][dec] += 1
        ts = str(r.get("time") or "")
        if ts:
            prev = last_ts_by_ws.get((ws, dec))
            if prev is None or ts > prev:
                last_ts_by_ws[(ws, dec)] = ts

    bypass_hotspots: List[Dict[str, Any]] = []
    for ws, cnt in sorted(skip_by_ws.items()):
        skips = cnt.get("SKIP", 0)
        blocks = cnt.get("BLOCK", 0)
        if skips >= min_occurrences and skips > blocks:
            bypass_hotspots.append({
                "workspace": ws,
                "skip_runs": skips,
                "block_runs": blocks,
                "total_runs": sum(cnt.values()),
                "last_skip": last_ts_by_ws.get((ws, "SKIP"), ""),
                "last_block": last_ts_by_ws.get((ws, "BLOCK"), ""),
                "category": "gate_bypass_hotspot",
            })

    grouped: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for f in findings:
        rule = str(f.get("rule") or "unknown")
        severity = str(f.get("severity") or "warning")
        symbol = str(f.get("symbol") or "").strip()
        msg = str(f.get("message") or "")
        evidence = str(f.get("evidence") or "")
        ts = str(f.get("time") or "")
        key_token = symbol if symbol else _normalize_message_template(msg)
        # Keep method_index findings separate from header_map include findings
        # even when older logs recorded both under rule="include".
        primary_evidence = (
            "method_index"
            if (rule == "method" or evidence == "method_index" or "has no method" in msg)
            else evidence
        )
        key = (rule, severity, primary_evidence, key_token)
        g = grouped.setdefault(key, {
            "rule": rule,
            "severity": severity,
            "symbol": symbol,
            "key_token": key_token,
            "primary_evidence": primary_evidence,
            "count": 0,
            "decisions": Counter(),
            "evidence": Counter(),
            "workspaces": set(),
            "modules": set(),
            "first_seen": ts,
            "last_seen": ts,
            "sample_message": msg[:200],
        })
        g["count"] += 1
        g["decisions"][str(f.get("decision") or "UNKNOWN")] += 1
        if evidence:
            g["evidence"][evidence] += 1
        if f.get("workspace"):
            g["workspaces"].add(str(f["workspace"]))
        if f.get("module"):
            g["modules"].add(str(f["module"]))
        if ts:
            if not g["first_seen"] or ts < g["first_seen"]:
                g["first_seen"] = ts
            if not g["last_seen"] or ts > g["last_seen"]:
                g["last_seen"] = ts

    candidates: List[Dict[str, Any]] = []
    for g in grouped.values():
        if g["count"] < min_occurrences:
            continue
        is_method_finding = g["primary_evidence"] == "method_index"
        is_own_header = (
            g["rule"] == "include"
            and "Missing #include for own header" in g["sample_message"]
        )
        sdk_fw = None
        if (
            g["rule"] == "include"
            and not is_method_finding
            and not is_own_header
            and g["symbol"]
            and header_lookup is not None
        ):
            try:
                sdk_fw = header_lookup(g["symbol"])
            except Exception:
                sdk_fw = None

        if is_method_finding:
            category = "method_index_mismatch"
            action = (
                f"Review method-index findings on '{g['key_token']}' "
                "(check inheritance resolution, receiver-type scoping, or real wrong-receiver call)."
            )
        elif is_own_header:
            category = "own_header_missing_include"
            action = (
                f"Verify whether '{g['key_token']}' is a real own-header omission "
                "or a local/header-file rule false positive."
            )
        elif g["rule"] == "include" and g["symbol"]:
            if sdk_fw:
                category = "real_header_missing_link_or_prereq"
                action = (
                    f"Verify '{g['symbol']}' (framework {sdk_fw}) LINK_WITH / "
                    "AddPrereqComponent guidance or check rule precision."
                )
            else:
                category = "non_b28_or_local_header"
                action = (
                    f"Confirm whether '{g['symbol']}' is local/third-party or a "
                    "historical fabrication; consider whitelist or doc note."
                )
        elif g["severity"] == "error":
            category = "recurring_block_rule"
            action = (
                f"Investigate recurring BLOCK rule '{g['rule']}' on "
                f"'{g['key_token']}' — candidate for template fix or knowledge card."
            )
        else:
            category = "noisy_warning_candidate"
            action = (
                f"Review high-frequency warning '{g['rule']}' on "
                f"'{g['key_token']}' for false-positive reduction or doc clarity."
            )

        item: Dict[str, Any] = {
            "category": category,
            "rule": g["rule"],
            "severity": g["severity"],
            "symbol": g["symbol"],
            "key_token": g["key_token"],
            "count": g["count"],
            "distinct_workspaces": len(g["workspaces"]),
            "distinct_modules": len(g["modules"]),
            "first_seen": g["first_seen"],
            "last_seen": g["last_seen"],
            "decisions": dict(g["decisions"]),
            "evidence": dict(g["evidence"]),
            "sample_message": g["sample_message"],
            "recommended_review": action,
        }
        if sdk_fw:
            item["sdk_framework"] = sdk_fw
        candidates.append(item)

    candidates.sort(key=lambda c: (-c["count"], c["rule"], c["key_token"]))

    return {
        "log": str(gate_log),
        "exists": gate_log.is_file(),
        "total_records": len(raw_records),
        "malformed_lines": malformed,
        "filtered_temp_records": filtered_temp,
        "real_runs": len(runs),
        "real_findings": len(findings),
        "decisions": dict(decision_counts),
        "candidates": candidates,
        "bypass_hotspots": bypass_hotspots,
    }


def distill_kernel_log(
    kernel_log: Path,
    *,
    days: Optional[int] = None,
    include_temp: bool = False,
) -> Dict[str, Any]:
    """Summarize execution outcomes and latency quantiles from ``kernel_log.jsonl``."""
    raw_records, malformed = _load_jsonl(kernel_log, days=days)
    filtered_temp = 0
    runs: List[Dict[str, Any]] = []
    for rec in raw_records:
        ws = str(rec.get("workspace") or "")
        if not include_temp and ws and is_synthetic_workspace(ws):
            filtered_temp += 1
            continue
        if rec.get("kind") == "run":
            runs.append(rec)

    by_outcome: Counter = Counter()
    durations_by_mode: Dict[str, List[int]] = defaultdict(list)
    for r in runs:
        mode = str(r.get("mode") or "unknown")
        status = str(r.get("status") or "unknown")
        end_state = str(r.get("end_state") or "unknown")
        by_outcome[(mode, status, end_state)] += 1
        dur = r.get("duration_ms")
        if isinstance(dur, (int, float)) and dur >= 0:
            durations_by_mode[mode].append(int(dur))

    outcomes = [
        {"mode": m, "status": s, "end_state": e, "count": c}
        for (m, s, e), c in by_outcome.most_common(20)
    ]
    latency = {
        mode: {
            "count": len(vals),
            "p50_ms": _percentile(vals, 0.50),
            "p95_ms": _percentile(vals, 0.95),
            "max_ms": max(vals),
        }
        for mode, vals in sorted(durations_by_mode.items())
    }
    return {
        "log": str(kernel_log),
        "exists": kernel_log.is_file(),
        "total_records": len(raw_records),
        "malformed_lines": malformed,
        "filtered_temp_records": filtered_temp,
        "runs": len(runs),
        "outcomes": outcomes,
        "latency_by_mode": latency,
    }


def distill_telemetry(
    *,
    gate_log: Path = DEFAULT_GATE_LOG,
    kernel_log: Optional[Path] = DEFAULT_KERNEL_LOG,
    days: Optional[int] = None,
    include_temp: bool = False,
    min_occurrences: int = 3,
    top_n: int = 20,
    header_lookup: Optional[Callable[[str], Optional[str]]] = None,
    auto_load_header_map: bool = True,
) -> Dict[str, Any]:
    """Run full read-only offline rule distillation and return schema JSON."""
    gate = distill_build_gate(
        Path(gate_log),
        days=days,
        include_temp=include_temp,
        min_occurrences=min_occurrences,
        header_lookup=header_lookup,
        auto_load_header_map=auto_load_header_map,
    )
    if top_n > 0:
        gate["candidates"] = gate["candidates"][:top_n]
    kernel = (
        distill_kernel_log(Path(kernel_log), days=days, include_temp=include_temp)
        if kernel_log is not None
        else None
    )
    return {
        "schema": "cade.distilled_rules/1",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "options": {
            "days": days,
            "include_temp": include_temp,
            "min_occurrences": min_occurrences,
            "top_n": top_n,
        },
        "read_only": True,
        "build_gate": gate,
        "kernel": kernel,
    }


def format_markdown(report: Dict[str, Any]) -> str:
    """Render a compact human-readable Markdown distillation report."""
    g = report["build_gate"]
    lines = [
        "# CADE Offline Rule Distillation Report",
        "",
        f"- Schema: `{report['schema']}` (read-only; human review required)",
        f"- Build Gate records: `{g['total_records']}` total, "
        f"`{g['filtered_temp_records']}` temp filtered, "
        f"`{g['real_runs']}` runs, `{g['real_findings']}` findings",
        f"- Decisions: `{g['decisions']}`",
        "",
        "## Top Candidate Rules / Knowledge Gaps",
        "",
    ]
    if not g["candidates"]:
        lines.append("_No recurring patterns met min_occurrences._")
    else:
        lines.append("| Count | Category | Rule | Symbol / Pattern | SDK Fw | Modules | Last Seen |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for c in g["candidates"]:
            last_seen = str(c.get("last_seen") or "-")[:10]
            lines.append(
                f"| {c['count']} | `{c['category']}` | `{c['rule']}` | "
                f"`{c['key_token']}` | `{c.get('sdk_framework', '-')}` | "
                f"{c['distinct_modules']} | `{last_seen}` |"
            )
    if g["bypass_hotspots"]:
        lines.extend(["", "## Gate Bypass Hotspots", ""])
        for h in g["bypass_hotspots"]:
            last_skip = str(h.get("last_skip") or "")[:10]
            last_block = str(h.get("last_block") or "")[:10]
            tail = []
            if last_skip:
                tail.append(f"last SKIP {last_skip}")
            if last_block:
                tail.append(f"last BLOCK {last_block}")
            tail_s = f", {'; '.join(tail)}" if tail else ""
            lines.append(
                f"- `{h['workspace']}`: SKIP={h['skip_runs']}, BLOCK={h['block_runs']} "
                f"(total={h['total_runs']}{tail_s})"
            )
    k = report.get("kernel")
    if k and k.get("exists"):
        lines.extend([
            "",
            "## Kernel Telemetry Summary",
            "",
            f"- Runs analyzed: `{k['runs']}` (filtered temp: `{k['filtered_temp_records']}`)",
        ])
        for mode, stats in k["latency_by_mode"].items():
            lines.append(
                f"- `{mode}`: n={stats['count']}, p50={stats['p50_ms']}ms, "
                f"p95={stats['p95_ms']}ms, max={stats['max_ms']}ms"
            )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read-only offline telemetry rule distiller for CADE"
    )
    parser.add_argument("--gate-log", default=str(DEFAULT_GATE_LOG), help="Path to build_gate_log.jsonl")
    parser.add_argument("--kernel-log", default=str(DEFAULT_KERNEL_LOG), help="Path to kernel_log.jsonl")
    parser.add_argument("--no-kernel", action="store_true", help="Skip kernel_log.jsonl")
    parser.add_argument("--days", type=int, default=None, help="Only include records from last N days")
    parser.add_argument("--include-temp", action="store_true", help="Include temp/test-fixture workspaces")
    parser.add_argument("--min-occurrences", type=int, default=3, help="Minimum pattern frequency (default: 3)")
    parser.add_argument("--top", type=int, default=20, help="Max candidate patterns (default: 20)")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    parser.add_argument("--out", default=None, help="Write report to file path")
    args = parser.parse_args()

    report = distill_telemetry(
        gate_log=Path(args.gate_log),
        kernel_log=None if args.no_kernel else Path(args.kernel_log),
        days=args.days,
        include_temp=args.include_temp,
        min_occurrences=args.min_occurrences,
        top_n=args.top,
    )
    text = json.dumps(report, indent=2, ensure_ascii=False) if args.json else format_markdown(report)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"Wrote distillation report to {out_path}")
    else:
        print(text)


if __name__ == "__main__":
    main()
