#!/usr/bin/env python3
"""
Task Cost Benchmark (Read-Only, Offline)
========================================
Measures cold-start vs warm-cache performance, output bytes, and estimated
tokens (explicitly labeled as heuristic byte estimates, NOT API billing tokens)
across a fixed, side-effect-free task set in a temporary workspace.

Usage:
    python .agents/skills/catia-caa-dev/tools/bench_task_cost.py
    python .agents/skills/catia-caa-dev/tools/bench_task_cost.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

SKILL_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = SKILL_ROOT / "skills"
if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))


def _estimate_tokens(byte_len: int) -> int:
    """Rough heuristic token estimate from UTF-8 bytes (~3.5 bytes/token mixed EN/ZH)."""
    return max(1, round(byte_len / 3.5)) if byte_len > 0 else 0


def _seed_temp_workspace(ws: Path) -> None:
    fw = ws / "BenchFw"
    mod = fw / "BenchCmd.m"
    (fw / "IdentityCard").mkdir(parents=True, exist_ok=True)
    (fw / "IdentityCard" / "IdentityCard.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<codeFramework xmlns="http://www.ds.com/ic">\n'
        '  <prerequisite name="System" access="Public"/>\n'
        '</codeFramework>\n',
        encoding="utf-8",
    )
    (mod / "src").mkdir(parents=True, exist_ok=True)
    (mod / "LocalInterfaces").mkdir(parents=True, exist_ok=True)
    (mod / "Imakefile.mk").write_text(
        "BUILT_OBJECT_TYPE=SHARED LIBRARY\nLINK_WITH=JS0GROUP\n",
        encoding="utf-8",
    )
    (mod / "LocalInterfaces" / "BenchCmd.h").write_text(
        "#ifndef BenchCmd_H\n#define BenchCmd_H\nclass BenchCmd {};\n#endif\n",
        encoding="utf-8",
    )
    (mod / "src" / "BenchCmd.cpp").write_text(
        '#include "BenchCmd.h"\n// bench stub\n',
        encoding="utf-8",
    )


def _run_case(name: str, fn: Callable[[], Any], check_ok: Callable[[Any], bool]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    err = ""
    raw_obj: Any = None
    try:
        raw_obj = fn()
        ok = bool(check_ok(raw_obj))
    except Exception as exc:
        ok = False
        err = f"{type(exc).__name__}: {exc}"
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    payload = json.dumps(raw_obj, ensure_ascii=False, default=str).encode("utf-8")
    n_bytes = len(payload)
    return {
        "task": name,
        "ok": ok,
        "elapsed_ms": round(elapsed_ms, 2),
        "output_bytes": n_bytes,
        "est_tokens_from_bytes": _estimate_tokens(n_bytes),
        "error": err,
    }


def run_benchmark() -> Dict[str, Any]:
    from kernel import Kernel, KernelMode
    from token_optimizer import optimize

    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        _seed_temp_workspace(ws)

        def _make_tasks(k: Kernel) -> List[tuple]:
            return [
                (
                    "knowledge_query",
                    lambda: optimize(k.execute(KernelMode.ANALYZE, "CATDlgDialog 怎么用")),
                    lambda r: isinstance(r, dict) and r.get("ok") is True,
                ),
                (
                    "workspace_diagnose",
                    lambda: optimize(k.execute(KernelMode.ANALYZE, "诊断工作区")),
                    lambda r: isinstance(r, dict) and "ok" in r,
                ),
                (
                    "icon_preview",
                    lambda: optimize(k.execute(KernelMode.DEVELOP, "生成一个名为 BenchTool 的图标", preview=True)),
                    lambda r: isinstance(r, dict) and "ok" in r,
                ),
                (
                    "start_catia_preview",
                    lambda: optimize(k.execute(KernelMode.DEVELOP, "启动CATIA", preview=True)),
                    lambda r: isinstance(r, dict) and r.get("status") == "pending_execution",
                ),
                (
                    "rollback_list",
                    lambda: optimize(k.execute(KernelMode.ANALYZE, "查看回滚历史")),
                    lambda r: isinstance(r, dict) and "ok" in r,
                ),
            ]

        # Cold pass: fresh Kernel instance
        k_cold = Kernel(str(ws))
        cold_results = [_run_case(n, fn, ck) for n, fn, ck in _make_tasks(k_cold)]

        # Warm pass: reuse same Kernel instance & populated lazy caches
        warm_results = [_run_case(n, fn, ck) for n, fn, ck in _make_tasks(k_cold)]

    def _summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "total_tasks": len(rows),
            "passed": sum(1 for r in rows if r["ok"]),
            "total_ms": round(sum(r["elapsed_ms"] for r in rows), 2),
            "total_bytes": sum(r["output_bytes"] for r in rows),
            "total_est_tokens_from_bytes": sum(r["est_tokens_from_bytes"] for r in rows),
        }

    return {
        "schema_version": 1,
        "token_metric_note": "est_tokens_from_bytes is a heuristic UTF-8 byte estimate (~3.5 B/token), NOT measured API billing tokens.",
        "cold": {"summary": _summarize(cold_results), "tasks": cold_results},
        "warm": {"summary": _summarize(warm_results), "tasks": warm_results},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only CADE task cost benchmark")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    report = run_benchmark()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("CADE Task Cost Benchmark (Offline, Read-Only)")
    print(f"Note: {report['token_metric_note']}\n")
    for phase in ("cold", "warm"):
        sec = report[phase]
        s = sec["summary"]
        print(
            f"[{phase.upper()}] {s['passed']}/{s['total_tasks']} ok | "
            f"{s['total_ms']:.2f} ms | {s['total_bytes']} B | ~{s['total_est_tokens_from_bytes']} est_tok"
        )
        for t in sec["tasks"]:
            mark = "OK" if t["ok"] else "FAIL"
            extra = f" err={t['error']}" if t["error"] else ""
            print(
                f"  - {t['task']:22s} {mark:4s} {t['elapsed_ms']:7.2f} ms  "
                f"{t['output_bytes']:6d} B  ~{t['est_tokens_from_bytes']:4d} est_tok{extra}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
