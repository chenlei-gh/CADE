#!/usr/bin/env python3
"""
Capability Contract Suite
==========================
Thin wrapper that runs tools/check_capabilities.py as a master-test suite.

A capability is a PHANTOM when it has a file but no entry point and no
runtime path; a STALE DOC is the reverse (SKILL.md documents a name the
code no longer defines).  Either one means the capability contract has
drifted, so the suite fails.  Prints CAPABILITY CONTRACT OK when clean.

Pure stdlib.
"""

import importlib.util
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
CHECKER = SKILL_ROOT / "tools" / "check_capabilities.py"
SKILLS_DIR = SKILL_ROOT / "skills"


def _run_phase2_unit_checks(check_mod) -> list[str]:
    """Verify P2-1 kernel re-export identity and P2-2 metadata validation."""
    failures: list[str] = []

    if str(SKILLS_DIR) not in sys.path:
        sys.path.insert(0, str(SKILLS_DIR))
    import kernel
    import kernel_build_run
    import kernel_policy

    reexported = (
        "KernelMode",
        "KernelState",
        "ModePolicy",
        "POLICIES",
        "KernelResult",
        "compute_plan_digest",
        "ALLOWED_BUILD_OPTIONS",
        "_FAILED_ACTION_STATUSES",
        "_OK_EXECUTION_STATUSES",
        "_normalize_action_outcome",
        "_action_kernel_dict",
    )
    for name in reexported:
        if getattr(kernel, name) is not getattr(kernel_policy, name):
            failures.append(f"P2-1 re-export mismatch: kernel.{name} is not kernel_policy.{name}")
    if not callable(getattr(kernel_build_run, "handle_build_run", None)):
        failures.append("P2-1 missing callable kernel_build_run.handle_build_run")

    def _entry(name: str, **extra) -> dict:
        base = {
            "name": name,
            "triggers": ["t"],
            "bindings": {"cli": "cade status"},
            "_unknown": [],
            "_dup_list": [],
            "_dup_bindings": [],
        }
        base.update(extra)
        return base

    bad_cases = [
        ("bad_se", {"side_effect": "bogus"}, "invalid side_effect"),
        ("bad_ps", {"preview_supported": "yes"}, "invalid preview_supported"),
        ("bad_rb", {"rollback": "magic"}, "invalid rollback"),
        ("ro_backup", {"side_effect": "read_only", "rollback": "backup"}, "conflicting contract"),
        ("ro_cs", {"side_effect": "read_only", "rollback": "changeset"}, "conflicting contract"),
        ("sync_cs", {"side_effect": "external_sync", "rollback": "changeset"}, "conflicting contract"),
    ]
    for name, extra, needle in bad_cases:
        errs, _ = check_mod.check_contract_schema([_entry(name, **extra)])
        if not any(needle in e for e in errs):
            failures.append(f"P2-2 expected '{needle}' for {name}, got {errs}")

    ok_entries = [
        _entry("ok_ro", side_effect="read_only", preview_supported="false", rollback="none"),
        _entry("ok_fs", side_effect="write_fs", preview_supported="false", rollback="changeset"),
        _entry("ok_exec", side_effect="exec_process", preview_supported="true", rollback="none"),
        _entry("ok_sync", side_effect="external_sync", preview_supported="true", rollback="backup"),
    ]
    ok_errs, _ = check_mod.check_contract_schema(ok_entries)
    if ok_errs:
        failures.append(f"P2-2 valid entries unexpectedly failed: {ok_errs}")

    return failures


def main() -> int:
    spec = importlib.util.spec_from_file_location("check_capabilities", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rc = mod.main()
    unit_failures = _run_phase2_unit_checks(mod)
    if unit_failures:
        for msg in unit_failures:
            print(f"FAIL: {msg}")
        return 1
    print("PHASE2 CONTRACT CHECKS OK (P2-1 re-exports + P2-2 metadata schema)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
