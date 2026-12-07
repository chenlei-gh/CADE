# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""Framework E5 driver: run C2 and C3, then score the eleven checks.

This is the only place that chains the two phase drivers and hands their
records to ``evaluate_framework_e5``. It does three things and nothing else:

1. Reads the two generation flags from a generation record (the return value
   of ``generate_custom_tool``), never from caller-supplied booleans.
2. Runs ``run_c2`` and ``run_c3`` against an already generated and compiled
   package, then re-judges C1 from the C2 phase A directory.
3. Writes one JSON file per check plus ``manifest.json`` under
   ``<workspace>/<Package>Evidence``, and scores the eleven records.

Two modes:

``run`` (default)
    Launches CATIA through ``run.py --macro`` eight times (two for C2, six
    for C3). ``runner`` exists so tests can inject a fake.

``reevaluate``
    Starts nothing. It re-judges the phase directories a previous run left
    behind, so an earlier real run can be scored without launching CATIA
    again. A re-evaluated score says nothing about whether CATIA ran today.

The driver never writes a PASS itself. Every verdict comes from the evidence
modules, and ``framework_e5`` comes from ``evaluate_framework_e5``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SKILLS_DIR = Path(__file__).resolve().parent
if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

from package_c2_driver import (  # noqa: E402
    PHASE_A_DIRNAME,
    PHASE_B_DIRNAME,
    SAVED_PART_NAME as C2_SAVED_PART_NAME,
    run_c2,
)
from package_c2_evidence import (  # noqa: E402
    C1_COEXIST,
    DOCUMENT_RESTORE,
    PROCESS_RESTART,
    evaluate_c1,
    evaluate_c2,
    read_observation_process_id,
)
from package_c3_driver import (  # noqa: E402
    COPY_A_NAME,
    COPY_B_NAME,
    DELETE_A_DIRNAME,
    DELETE_B_DIRNAME,
    INSPECT_DIRNAME,
    MODIFY_A_DIRNAME,
    MODIFY_B_DIRNAME,
    SAVED_PART_NAME as C3_SAVED_PART_NAME,
    run_c3,
)
from package_c3_evidence import (  # noqa: E402
    DELETE_A,
    DELETE_B,
    IDENTIFY_A,
    IDENTIFY_B,
    MODIFY_A,
    MODIFY_B,
    PATH_A,
    PATH_B,
    evaluate_c3,
)
from form_feature_verifier import (  # noqa: E402
    FRAMEWORK_E5_CHECKS,
    evaluate_framework_e5,
)

Runner = Callable[..., Dict[str, Any]]

MANIFEST_FILE = "manifest.json"
SCORE_FILE = "framework_e5.json"

_CHECK_FILE = {check_id: f"{check_id}.json" for check_id in FRAMEWORK_E5_CHECKS}


def evidence_root(workspace_root: str, package_name: str) -> Path:
    """Directory the driver writes ``manifest.json`` and the check files to."""
    return Path(workspace_root).resolve() / f"{package_name}Evidence"


def generation_flags(
    generation_record: Optional[Dict[str, Any]],
    package_name: str,
) -> Tuple[bool, bool, List[str]]:
    """Read the two generation flags from a generator return value.

    The record is what ``generate_custom_tool`` returned when the package was
    written. Anything that cannot be a registered, written package of this
    name yields both flags false, so ``evaluate_framework_e5`` cannot promote
    it:

    - no record at all, or not a dict;
    - ``ok`` is not true, or the record names another package;
    - ``mount_mode`` is not ``"package"`` (a ``partbody`` / ``part`` record);
    - ``dry_run`` is true: a dry run writes no framework, so no runtime
      evidence can come from code CADE generated;
    - the record itself reports either flag false (a direct ``write_package``
      result keeps ``mount_mode_registered`` false).

    Returns ``(generated_by_cade, mount_mode_registered, problems)``.
    """
    if not isinstance(generation_record, dict):
        return False, False, [
            "no generation record supplied: the flags cannot be read, and a "
            "caller's word is not accepted in their place"
        ]

    problems: List[str] = []
    if generation_record.get("ok") is not True:
        problems.append("generation record is not ok")
    if generation_record.get("mount_mode") != "package":
        problems.append(
            f"generation record mount_mode is {generation_record.get('mount_mode')!r}, "
            "expected 'package'"
        )
    if generation_record.get("package_name") != package_name:
        problems.append(
            f"generation record is for package {generation_record.get('package_name')!r}, "
            f"not {package_name!r}"
        )
    if generation_record.get("dry_run") is True:
        problems.append("generation record is a dry run; no framework was written")

    generated = generation_record.get("generated_by_cade") is True
    registered = generation_record.get("mount_mode_registered") is True
    if not generated:
        problems.append("generation record does not report generated_by_cade")
    if not registered:
        problems.append(
            "generation record does not report mount_mode_registered "
            "(a direct write_package result cannot grant Framework E5)"
        )

    if problems:
        return False, False, problems
    return generated, registered, problems


def collect_c1_check(workspace_root: str) -> Dict[str, Any]:
    """Re-judge ``C1_coexist`` from the C2 phase A directory.

    CreateCmd writes ``C1_coexist.json`` before the macro saves, so the file
    lives next to the C2 trace. ``run_c2`` does not evaluate it; this driver
    does.
    """
    return evaluate_c1(str(Path(workspace_root).resolve() / PHASE_A_DIRNAME))


def collect_c2_checks(workspace_root: str) -> Dict[str, Dict[str, Any]]:
    """Re-judge both C2 phases from their directories, launching nothing.

    The arguments mirror ``package_c2_driver.run_c2`` exactly. A test asserts
    the two agree on the same directories; keep them in step.
    """
    root = Path(workspace_root).resolve()
    phase_a = root / PHASE_A_DIRNAME
    phase_b = root / PHASE_B_DIRNAME
    saved_part = root / C2_SAVED_PART_NAME

    creation_process = read_observation_process_id(str(phase_a))
    document = evaluate_c2(
        str(phase_a), phase=DOCUMENT_RESTORE, expected_path=str(saved_part)
    )
    if saved_part.is_file():
        restart = evaluate_c2(
            str(phase_b),
            phase=PROCESS_RESTART,
            expected_path=str(saved_part),
            creation_process_id=creation_process,
        )
    else:
        restart = {
            "schema_version": "2.0",
            "schema_kind": "ab_coexistence_check",
            "check_id": PROCESS_RESTART,
            "status": "NOT_EVALUATED",
            "required_for_framework_e5": True,
            "reasons": ["phase A did not save a CATPart"],
        }
    return {DOCUMENT_RESTORE: document, PROCESS_RESTART: restart}


def collect_c3_checks(workspace_root: str) -> Dict[str, Dict[str, Any]]:
    """Re-judge the eight C3 checks from their directories, launching nothing.

    The arguments mirror ``package_c3_driver.run_c3`` exactly, including the
    cross-reference between the two deletion copies.
    """
    root = Path(workspace_root).resolve()
    saved_part = root / C3_SAVED_PART_NAME
    copy_b = root / COPY_B_NAME
    copy_a = root / COPY_A_NAME

    if not saved_part.is_file():
        reason = "creation phase did not save a CATPart"
        return {
            check_id: _not_evaluated(check_id, reason)
            for check_id in (
                IDENTIFY_A, IDENTIFY_B, PATH_A, PATH_B,
                MODIFY_A, MODIFY_B, DELETE_B, DELETE_A,
            )
        }

    checks: Dict[str, Dict[str, Any]] = {}
    inspect_dir = root / INSPECT_DIRNAME
    for check_id in (IDENTIFY_A, IDENTIFY_B, PATH_A, PATH_B):
        checks[check_id] = evaluate_c3(
            str(inspect_dir), check_id=check_id, expected_path=str(saved_part)
        )
    for dirname, check_id in (
        (MODIFY_A_DIRNAME, MODIFY_A),
        (MODIFY_B_DIRNAME, MODIFY_B),
    ):
        checks[check_id] = evaluate_c3(
            str(root / dirname), check_id=check_id, expected_path=str(saved_part)
        )
    for dirname, check_id, own_copy, other_copy in (
        (DELETE_B_DIRNAME, DELETE_B, copy_b, copy_a),
        (DELETE_A_DIRNAME, DELETE_A, copy_a, copy_b),
    ):
        checks[check_id] = evaluate_c3(
            str(root / dirname),
            check_id=check_id,
            expected_path=str(own_copy),
            other_copy_path=str(other_copy),
        )
    return checks


def _not_evaluated(check_id: str, reason: str) -> Dict[str, Any]:
    return {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_check",
        "check_id": check_id,
        "status": "NOT_EVALUATED",
        "required_for_framework_e5": True,
        "reasons": [reason],
    }


def _strip_checks(driver_result: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in driver_result.items() if key != "checks"}


def _ordered(checks: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Return the eleven records in ``FRAMEWORK_E5_CHECKS`` order."""
    return {check_id: checks[check_id] for check_id in FRAMEWORK_E5_CHECKS}


# Phase directory each check is judged from, relative to the workspace root.
_SOURCE_DIR = {
        C1_COEXIST: PHASE_A_DIRNAME,
        DOCUMENT_RESTORE: PHASE_A_DIRNAME,
        PROCESS_RESTART: PHASE_B_DIRNAME,
        IDENTIFY_A: INSPECT_DIRNAME,
        IDENTIFY_B: INSPECT_DIRNAME,
        PATH_A: INSPECT_DIRNAME,
        PATH_B: INSPECT_DIRNAME,
        MODIFY_A: MODIFY_A_DIRNAME,
        MODIFY_B: MODIFY_B_DIRNAME,
        DELETE_B: DELETE_B_DIRNAME,
        DELETE_A: DELETE_A_DIRNAME,
    }


def read_catia_version() -> Optional[str]:
    """Return ``CATIA_VERSION`` from the CADE config, or None.

    The file is read directly instead of through ``CAAEnvironment.load_config``,
    which writes an auto-detected config when the file is missing. This driver
    must not create configuration as a side effect of writing a manifest.
    """
    path = SKILLS_DIR.parent / "config" / "caa_env_config.txt"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for raw in lines:
        line = raw.strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == "CATIA_VERSION":
            return value.strip() or None
    return None


def write_evidence(
    root: Path,
    *,
    package_name: str,
    checks: Dict[str, Dict[str, Any]],
    generated_by_cade: bool,
    mount_mode_registered: bool,
    mode: str,
    runner_injected: bool,
    score: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Write the check files and ``manifest.json``; return the manifest.

    The manifest registers file names, document copies and sessions only.
    It holds no status and no verdict, as ``docs/architecture/
    ab_coexistence_evidence_schema.md`` section 4 requires. The score, when
    given, goes to its own file so the manifest stays free of conclusions.
    """
    root.mkdir(parents=True, exist_ok=True)

    entries: List[Dict[str, Any]] = []
    for check_id, check in checks.items():
        file_name = _CHECK_FILE[check_id]
        (root / file_name).write_text(
            json.dumps(check, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        entries.append({
            "check_id": check_id,
            "file": file_name,
            "source_dir": _SOURCE_DIR[check_id],
            "document_copy": check.get("document_copy"),
            "session_id": check.get("session_id"),
            "process_id": check.get("process_id"),
        })

    manifest = {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_manifest",
        "certification_scope": "framework_e5",
        "package_name": package_name,
        "generated_by_cade": bool(generated_by_cade),
        "mount_mode_registered": bool(mount_mode_registered),
        # Read from the CADE config. It is what this machine is set up for,
        # not a measurement of the CATIA that produced the evidence.
        "catia_version": read_catia_version(),
        "mode": mode,
        "runner_injected": bool(runner_injected),
        "checks": entries,
    }
    (root / MANIFEST_FILE).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    if score is not None:
        (root / SCORE_FILE).write_text(
            json.dumps(score, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    return manifest


def _finish(
    workspace_root: Path,
    package_name: str,
    *,
    checks: Dict[str, Dict[str, Any]],
    generated_by_cade: bool,
    mount_mode_registered: bool,
    flag_problems: List[str],
    mode: str,
    runner_injected: bool,
    runs: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    ordered = _ordered(checks)
    score = evaluate_framework_e5(
        ordered,
        generated_by_cade=generated_by_cade,
        mount_mode_registered=mount_mode_registered,
    )
    root = evidence_root(str(workspace_root), package_name)
    manifest = write_evidence(
        root,
        package_name=package_name,
        checks=ordered,
        generated_by_cade=generated_by_cade,
        mount_mode_registered=mount_mode_registered,
        mode=mode,
        runner_injected=runner_injected,
        score=score,
    )

    result: Dict[str, Any] = {
        "ok": True,
        "mode": mode,
        "package_name": package_name,
        "workspace_root": str(workspace_root),
        "evidence_root": str(root),
        "manifest_path": str(root / MANIFEST_FILE),
        "generated_by_cade": generated_by_cade,
        "mount_mode_registered": mount_mode_registered,
        "generation_record_problems": flag_problems,
        # True when a caller supplied its own runner. Tests do; a real
        # acceptance run does not. The score below never depends on this.
        "runner_injected": runner_injected,
        "checks": ordered,
        "framework_e5": score,
        # This driver launches CATIA, but a Python return value is still not
        # proof of what ran. The proof is the evidence on disk, reviewed.
        "proves_runtime": False,
    }
    if runs is not None:
        result["runs"] = runs
    result["manifest"] = manifest
    return result


def run_framework_e5(
    workspace_root: str,
    package_name: str,
    *,
    generation_record: Optional[Dict[str, Any]] = None,
    timeout: int = 420,
    runner: Optional[Runner] = None,
) -> Dict[str, Any]:
    """Run C2 and C3, write the evidence, and score Framework E5.

    Args:
        workspace_root: Workspace holding the generated, compiled package.
        package_name: Package the phase commands are named after.
        generation_record: Return value of ``generate_custom_tool`` for this
            package. Omitting it leaves both generation flags false.
        timeout: Per CATIA launch, in seconds. Eight launches in total.
        runner: Defaults to ``run.run_catia_macro``. Tests inject a fake.

    ``run_c2`` and ``run_c3`` each start from a clean phase directory, so a
    stale record from an earlier run cannot be read as this run's evidence.
    """
    root = Path(workspace_root)
    if not root.is_dir():
        raise ValueError(f"Workspace root does not exist: {root.resolve()}")

    generated, registered, problems = generation_flags(generation_record, package_name)

    # Both drivers run whatever the flags are: the records are worth having
    # even when the score cannot be promoted.
    c2 = run_c2(str(root), package_name, timeout=timeout, runner=runner)
    c3 = run_c3(str(root), package_name, timeout=timeout, runner=runner)

    checks: Dict[str, Dict[str, Any]] = {
        C1_COEXIST: collect_c1_check(str(root)),
        **c2["checks"],
        **c3["checks"],
    }

    return _finish(
        root,
        package_name,
        checks=checks,
        generated_by_cade=generated,
        mount_mode_registered=registered,
        flag_problems=problems,
        mode="run",
        runner_injected=runner is not None,
        runs={"c2": _strip_checks(c2), "c3": _strip_checks(c3)},
    )


def reevaluate_framework_e5(
    workspace_root: str,
    package_name: str,
    *,
    generation_record: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Score the phase directories already on disk, launching nothing.

    Use this to re-judge a real run that finished before the score was
    written, or to check that the files still say what they said. The
    ``mode`` field is ``reevaluate`` and ``runner_injected`` is true, so a
    reader can tell this result from one produced by ``run_framework_e5``.
    """
    root = Path(workspace_root)
    if not root.is_dir():
        raise ValueError(f"Workspace root does not exist: {root.resolve()}")

    generated, registered, problems = generation_flags(generation_record, package_name)

    checks: Dict[str, Dict[str, Any]] = {
        C1_COEXIST: collect_c1_check(str(root)),
        **collect_c2_checks(str(root)),
        **collect_c3_checks(str(root)),
    }

    return _finish(
        root,
        package_name,
        checks=checks,
        generated_by_cade=generated,
        mount_mode_registered=registered,
        flag_problems=problems,
        mode="reevaluate",
        # Nothing was launched, so this is not the default runner's work.
        runner_injected=True,
        runs=None,
    )


def _main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run C2 and C3 for a package and score Framework E5"
    )
    parser.add_argument("workspace_root")
    parser.add_argument("package_name")
    parser.add_argument(
        "--generation-record",
        default=None,
        help="JSON file holding the return value of generate_custom_tool "
             "for this package. Without it both generation flags stay false.",
    )
    parser.add_argument("--timeout", type=int, default=420)
    parser.add_argument(
        "--reevaluate",
        action="store_true",
        help="Score the phase directories already on disk; do not start CATIA",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    record: Optional[Dict[str, Any]] = None
    if args.generation_record:
        try:
            record = json.loads(
                Path(args.generation_record).read_text(encoding="utf-8")
            )
        except (OSError, ValueError) as exc:
            print(f"ERROR: generation record unreadable: {exc}", file=sys.stderr)
            return 2

    try:
        if args.reevaluate:
            result = reevaluate_framework_e5(
                args.workspace_root, args.package_name, generation_record=record
            )
        else:
            result = run_framework_e5(
                args.workspace_root,
                args.package_name,
                generation_record=record,
                timeout=args.timeout,
            )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for check_id, check in result["checks"].items():
            print(f"{check_id}: {check['status']}")
            for reason in check.get("reasons", []):
                print(f"  - {reason}")
        print(f"framework_e5: {result['framework_e5']['framework_e5']}")
        for reason in result["framework_e5"]["reasons"]:
            print(f"  - {reason}")
        print(f"evidence: {result['evidence_root']}")

    return 0 if result["framework_e5"]["framework_e5"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(_main())
