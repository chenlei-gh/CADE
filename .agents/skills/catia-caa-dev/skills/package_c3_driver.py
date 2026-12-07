# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""C3 driver: identify, path, modify, and isolated delete.

The phases, each one a fresh ``run.py --macro``:

================  =====================================================
create            builds A and B, saves the CATPart (reuses the C2 macro)
inspect           opens that file, runs the inspect command
modify_a          opens that file, changes A's attribute
modify_b          opens that file, changes B's attribute
delete_b          opens copy 1, removes B, re-counts
delete_a          opens copy 2, removes A, re-counts
================  =====================================================

The two deletions never share a document. The driver copies the saved
CATPart once per deletion before launching the macro, and each deletion
command only removes the object its environment variable names. The command
does not copy anything itself.

Modify and delete select their target through an environment variable
(``CADE_C3_MODIFY_TARGET`` / ``CADE_C3_DELETE_TARGET``) rather than a macro
argument, so one command header covers both objects.

This driver only orchestrates ``run.py --macro``. It never writes a verdict;
``package_c3_evidence`` does that from the trace and the command's record.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

SKILLS_DIR = Path(__file__).resolve().parent
if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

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

# Space-free on purpose: mkrun splits ``-c`` on plain spaces.
CREATE_DIRNAME = "C3_phase_create"
INSPECT_DIRNAME = "C3_phase_inspect"
MODIFY_A_DIRNAME = "C3_phase_modify_a"
MODIFY_B_DIRNAME = "C3_phase_modify_b"
DELETE_B_DIRNAME = "C3_phase_delete_b"
DELETE_A_DIRNAME = "C3_phase_delete_a"
SAVED_PART_NAME = "C3CoexistBase.CATPart"
COPY_B_NAME = "C3CopyDeleteB.CATPart"
COPY_A_NAME = "C3CopyDeleteA.CATPart"

_ENV_MODIFY = "CADE_C3_MODIFY_TARGET"
_ENV_DELETE = "CADE_C3_DELETE_TARGET"

# The creation phase is exactly the C2 phase A macro: it creates A and B,
# saves, and closes. C3 does not need the reopen, so the trace only has to
# reach SAVE_AS_OK.
_CREATE_MACRO = """Language="VBSCRIPT"
Sub CATMain()
    Dim fso, dirPath, partPath, partDoc
    dirPath = "{evidence_dir}"
    partPath = "{part_path}"

    Set fso = CreateObject("Scripting.FileSystemObject")
    If Not fso.FolderExists(dirPath) Then fso.CreateFolder dirPath
    Log fso, "{trace_path}", "STAGE=PROCESS_START phase=create"

    On Error Resume Next
    If fso.FileExists(partPath) Then fso.DeleteFile partPath, True

    Set partDoc = CATIA.Documents.Add("Part")
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_new_part " & Err.Number
        Err.Clear
        CATIA.Quit
        Exit Sub
    End If
    Log fso, "{trace_path}", "STAGE=PART_CREATED"

    CATIA.StartCommand "{create_command}"
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_create_cmd " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE=CREATE_CMD_STARTED"
    End If

    partDoc.SaveAs partPath
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_save_as " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE=SAVE_AS_OK " & partPath
    End If

    Err.Clear
    CATIA.Quit
End Sub

Sub Log(fso, path, line)
    Dim f
    On Error Resume Next
    Set f = fso.OpenTextFile(path, 8, True)
    If Err.Number = 0 Then
        f.WriteLine line
        f.Close
    End If
    Err.Clear
End Sub
"""

# Opens one file and starts one command. The command decides what to do from
# an environment variable; the macro only names the command.
_OPEN_MACRO = """Language="VBSCRIPT"
Sub CATMain()
    Dim fso, dirPath, partPath, reopened
    dirPath = "{evidence_dir}"
    partPath = "{part_path}"

    Set fso = CreateObject("Scripting.FileSystemObject")
    If Not fso.FolderExists(dirPath) Then fso.CreateFolder dirPath
    Log fso, "{trace_path}", "STAGE=PROCESS_START phase={phase}"

    On Error Resume Next
    If Not fso.FileExists(partPath) Then
        Log fso, "{trace_path}", "STAGE=FATAL_part_missing " & partPath
        Err.Clear
        CATIA.Quit
        Exit Sub
    End If

    Set reopened = CATIA.Documents.Open(partPath)
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_open " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE=DOC_OPENED " & partPath
    End If

    CATIA.StartCommand "{command}"
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_cmd " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE={started_event}"
    End If

    Err.Clear
    CATIA.Quit
End Sub

Sub Log(fso, path, line)
    Dim f
    On Error Resume Next
    Set f = fso.OpenTextFile(path, 8, True)
    If Err.Number = 0 Then
        f.WriteLine line
        f.Close
    End If
    Err.Clear
End Sub
"""


def _write_macro(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="ascii", newline="\n")


def _fresh_dir(path: Path) -> Path:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def run_phase(
    workspace_root: str,
    *,
    phase_dir: Path,
    macro_text: str,
    timeout: int,
    runner: Callable[..., Dict[str, Any]],
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Write one phase macro and run it through ``run.py --macro``."""
    macro_path = phase_dir / "RunC3.CATScript"
    _write_macro(macro_path, macro_text)

    previous_evidence = os.environ.get("CADE_EVIDENCE_DIR")
    previous_env = {name: os.environ.get(name) for name in (env or {})}

    os.environ["CADE_EVIDENCE_DIR"] = str(phase_dir)
    for name, value in (env or {}).items():
        os.environ[name] = value
    try:
        return runner(
            macro_path=str(macro_path),
            workspace_path=workspace_root,
            timeout=timeout,
        )
    finally:
        if previous_evidence is None:
            os.environ.pop("CADE_EVIDENCE_DIR", None)
        else:
            os.environ["CADE_EVIDENCE_DIR"] = previous_evidence
        for name, value in previous_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _not_evaluated(check_id: str, reason: str) -> Dict[str, Any]:
    return {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_check",
        "check_id": check_id,
        "status": "NOT_EVALUATED",
        "required_for_framework_e5": True,
        "reasons": [reason],
    }


def run_c3(
    workspace_root: str,
    package_name: str,
    *,
    timeout: int = 420,
    runner: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run the C3 phases and evaluate each check independently.

    ``runner`` defaults to ``run.run_catia_macro``. Tests inject a fake so no
    CATIA process is started.
    """
    if runner is None:
        from run import run_catia_macro as runner  # noqa: F811

    root = Path(workspace_root).resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace root does not exist: {root}")

    create_command = f"{package_name}HostMod.{package_name}CreateCmd"
    inspect_command = f"{package_name}HostMod.{package_name}InspectCmd"
    modify_command = f"{package_name}HostMod.{package_name}ModifyCmd"
    delete_command = f"{package_name}HostMod.{package_name}DeleteCmd"

    saved_part = root / SAVED_PART_NAME
    copy_b = root / COPY_B_NAME
    copy_a = root / COPY_A_NAME

    # --- create -----------------------------------------------------------
    phase_create = _fresh_dir(root / CREATE_DIRNAME)
    trace_create = phase_create / "c3_macro_trace.txt"
    create_result = run_phase(
        str(root),
        phase_dir=phase_create,
        macro_text=_CREATE_MACRO.format(
            evidence_dir=str(phase_create),
            trace_path=str(trace_create),
            part_path=str(saved_part),
            create_command=create_command,
        ),
        timeout=timeout,
        runner=runner,
    )

    checks: Dict[str, Dict[str, Any]] = {}
    runs: Dict[str, Dict[str, Any]] = {"create": create_result}

    if not saved_part.is_file():
        reason = "creation phase did not save a CATPart"
        for check_id in (IDENTIFY_A, IDENTIFY_B, PATH_A, PATH_B,
                         MODIFY_A, MODIFY_B, DELETE_B, DELETE_A):
            checks[check_id] = _not_evaluated(check_id, reason)
        return _result(str(saved_part), runs, checks)

    # --- inspect: four checks from one record -----------------------------
    phase_inspect = _fresh_dir(root / INSPECT_DIRNAME)
    inspect_result = run_phase(
        str(root),
        phase_dir=phase_inspect,
        macro_text=_OPEN_MACRO.format(
            evidence_dir=str(phase_inspect),
            trace_path=str(phase_inspect / "c3_macro_trace.txt"),
            part_path=str(saved_part),
            phase="inspect",
            command=inspect_command,
            started_event="INSPECT_CMD_STARTED",
        ),
        timeout=timeout,
        runner=runner,
    )
    runs["inspect"] = inspect_result
    for check_id in (IDENTIFY_A, IDENTIFY_B, PATH_A, PATH_B):
        checks[check_id] = evaluate_c3(
            str(phase_inspect), check_id=check_id, expected_path=str(saved_part)
        )

    # --- modify: one run per object, both against the original ------------
    for dirname, target, check_id, key in (
        (MODIFY_A_DIRNAME, "A", MODIFY_A, "modify_a"),
        (MODIFY_B_DIRNAME, "B", MODIFY_B, "modify_b"),
    ):
        phase = _fresh_dir(root / dirname)
        result = run_phase(
            str(root),
            phase_dir=phase,
            macro_text=_OPEN_MACRO.format(
                evidence_dir=str(phase),
                trace_path=str(phase / "c3_macro_trace.txt"),
                part_path=str(saved_part),
                phase=key,
                command=modify_command,
                started_event="MODIFY_CMD_STARTED",
            ),
            timeout=timeout,
            runner=runner,
            env={_ENV_MODIFY: target},
        )
        runs[key] = result
        checks[check_id] = evaluate_c3(
            str(phase), check_id=check_id, expected_path=str(saved_part)
        )

    # --- delete: one fresh copy per object --------------------------------
    shutil.copyfile(saved_part, copy_b)
    shutil.copyfile(saved_part, copy_a)

    for dirname, target, check_id, key, own_copy, other_copy in (
        (DELETE_B_DIRNAME, "B", DELETE_B, "delete_b", copy_b, copy_a),
        (DELETE_A_DIRNAME, "A", DELETE_A, "delete_a", copy_a, copy_b),
    ):
        phase = _fresh_dir(root / dirname)
        result = run_phase(
            str(root),
            phase_dir=phase,
            macro_text=_OPEN_MACRO.format(
                evidence_dir=str(phase),
                trace_path=str(phase / "c3_macro_trace.txt"),
                part_path=str(own_copy),
                phase=key,
                command=delete_command,
                started_event="DELETE_CMD_STARTED",
            ),
            timeout=timeout,
            runner=runner,
            env={_ENV_DELETE: target},
        )
        runs[key] = result
        checks[check_id] = evaluate_c3(
            str(phase),
            check_id=check_id,
            expected_path=str(own_copy),
            other_copy_path=str(other_copy),
        )

    return _result(str(saved_part), runs, checks)


def _result(saved_part: str, runs: Dict[str, Any],
            checks: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "ok": True,
        "saved_part": saved_part,
        "runs": runs,
        "checks": checks,
        # Eight independent checks. Framework E5 needs all eleven, and this
        # driver covers the eight C3 checks only.
        "proves_framework_e5": False,
    }


def _main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the C3 evidence phases")
    parser.add_argument("workspace_root")
    parser.add_argument("package_name")
    parser.add_argument("--timeout", type=int, default=420)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = run_c3(args.workspace_root, args.package_name, timeout=args.timeout)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for name, check in result["checks"].items():
            print(f"{name}: {check['status']}")
            for reason in check.get("reasons", []):
                print(f"  - {reason}")
    return 0 if all(c["status"] == "PASS" for c in result["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(_main())
