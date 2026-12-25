#!/usr/bin/env python3
"""Run the two second-scale static audits that catch documentation drift,
plus 1-hop change-impact regression test selection (Synapse-style).

These suites are script-style (they call sys.exit themselves). Do not run
them under pytest. They do not start CATIA, compile, or touch a workspace.

  python scripts/static_audit.py
  python scripts/static_audit.py --impact [changed_path ...] [--json]

Exit 0 only when both suites exit 0 (or after printing impacted tests).
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_ROOT = REPO_ROOT / ".agents" / "skills" / "catia-caa-dev"
TESTS_DIR = SKILL_ROOT / "tests"
SUITES = (
    "tests/test_cross_reference.py",
    "tests/test_deep_audit.py",
)

_ALWAYS_CONTRACT_TESTS = (
    "tests/test_cross_reference.py",
    "tests/test_deep_audit.py",
)


def _git_changed_files(repo_root: Path) -> list[str]:
    """Return tracked modified + untracked file paths relative to repo_root."""
    changed: list[str] = []
    for cmd in (
        ["git", "--no-pager", "diff", "--name-only", "HEAD"],
        ["git", "--no-pager", "ls-files", "--others", "--exclude-standard"],
    ):
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    p = line.strip().replace("\\", "/")
                    if p and p not in changed:
                        changed.append(p)
        except Exception:
            continue
    return changed


def _extract_test_references(test_path: Path) -> tuple[set[str], str]:
    """Return (imported_module_names, raw_text) for a test file."""
    try:
        text = test_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set(), ""
    modules: set[str] = set()
    try:
        tree = ast.parse(text, filename=str(test_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules.add(alias.name.split(".")[-1])
                    modules.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module.split(".")[-1])
                modules.add(node.module.split(".")[0])
    except SyntaxError:
        pass
    return modules, text


def find_impacted_tests(
    changed_files: list[str],
    tests_dir: Path = TESTS_DIR,
) -> dict:
    """Map changed repository paths to impacted regression test files (1-hop).

    Deterministic static screening:
      - Directly changed `tests/test_*.py` files are always included.
      - Changed Python modules match tests via AST import names and stem mentions.
      - Changed templates/configs/docs match tests via filename or relative path mentions.
      - Always appends contract audits when `skills/`, `templates/`, `SKILL.md`,
        or `capabilities.yaml` change.
    """
    normalized = []
    for p in changed_files:
        if not p or not p.strip():
            continue
        np = p.replace("\\", "/")
        while np.startswith("./"):
            np = np[2:]
        normalized.append(np)
    if not normalized or not tests_dir.is_dir():
        return {"changed_files": normalized, "impacted_tests": [], "reasons": {}}

    test_files = sorted(tests_dir.glob("test_*.py"))
    test_index: dict[str, tuple[set[str], str]] = {
        f"tests/{tp.name}": _extract_test_references(tp)
        for tp in test_files
    }

    impacted: set[str] = set()
    reasons: dict[str, list[str]] = {}

    def _add(test_rel: str, why: str) -> None:
        impacted.add(test_rel)
        reasons.setdefault(test_rel, [])
        if why not in reasons[test_rel]:
            reasons[test_rel].append(why)

    needs_contract = False
    for path_str in normalized:
        p = Path(path_str)
        name = p.name
        stem = p.stem

        if any(seg in path_str for seg in (
            "skills/", "templates/", "SKILL.md", "capabilities.yaml", "test_master.py"
        )):
            needs_contract = True

        # Direct test edit
        direct_key = f"tests/{name}"
        if name.startswith("test_") and name.endswith(".py") and direct_key in test_index:
            _add(direct_key, f"direct:{path_str}")
            continue

        # 1-hop import + path/name reference scan
        for test_rel, (mods, raw_text) in test_index.items():
            if path_str.endswith(".py") and stem and stem in mods:
                _add(test_rel, f"import:{stem}")
            elif name and len(name) >= 4 and name in raw_text:
                _add(test_rel, f"ref:{name}")
            elif stem and len(stem) >= 6 and path_str.startswith(".agents/skills/catia-caa-dev/templates/") and stem in raw_text:
                _add(test_rel, f"template:{stem}")

    if needs_contract:
        for ct in _ALWAYS_CONTRACT_TESTS:
            if ct in test_index:
                _add(ct, "contract_audit")

    ordered = sorted(impacted)
    return {
        "changed_files": normalized,
        "impacted_tests": ordered,
        "reasons": {k: reasons[k] for k in ordered},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run static audits or 1-hop change-impact test selection."
    )
    parser.add_argument(
        "--impact",
        nargs="*",
        default=None,
        metavar="PATH",
        help="List regression tests impacted by given changed paths (or git status if omitted).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output when using --impact.",
    )
    args = parser.parse_args(argv)

    if args.impact is not None:
        changed = args.impact if args.impact else _git_changed_files(REPO_ROOT)
        report = find_impacted_tests(changed)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print(f"Changed files ({len(report['changed_files'])}):")
            for f in report["changed_files"]:
                print(f"  - {f}")
            print(f"Impacted tests ({len(report['impacted_tests'])}):")
            for t in report["impacted_tests"]:
                why = ", ".join(report["reasons"].get(t, []))
                print(f"  - {t}  [{why}]")
        return 0

    missing = [name for name in SUITES if not (SKILL_ROOT / name).is_file()]
    if missing:
        print("static audit: skill root or suite missing:", file=sys.stderr)
        for name in missing:
            print(f"  {SKILL_ROOT / name}", file=sys.stderr)
        return 2

    failed = 0
    for name in SUITES:
        script = SKILL_ROOT / name
        print(f"\n==> {name}", flush=True)
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(SKILL_ROOT),
            env=env,
        )
        if result.returncode != 0:
            failed += 1
            print(f"FAIL {name} (exit {result.returncode})", file=sys.stderr)
        else:
            print(f"PASS {name}")

    if failed:
        print(f"\nstatic audit: {failed}/{len(SUITES)} suite(s) failed", file=sys.stderr)
        return 1
    print(f"\nstatic audit: {len(SUITES)}/{len(SUITES)} passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
