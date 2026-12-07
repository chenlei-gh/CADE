# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""C2 persistence driver: save -> close -> reopen, then process restart.

Phase A (one process) copies the C1 creation, saves the CATPart, closes it,
opens the same file again, and lets the observer write ``C2_observe.json``.
That is ``C2_document_restore`` evidence.

Phase B (a new process) opens the file Phase A saved and runs the observer
only. A Phase B session id different from Phase A's is what makes
``C2_process_restart`` true; the evaluator refuses to promote otherwise.

This driver only orchestrates ``run.py --macro``. It never creates, saves,
closes, or deletes anything itself, and it never writes a verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SKILLS_DIR = Path(__file__).resolve().parent
if str(SKILLS_DIR) not in sys.path:
    sys.path.insert(0, str(SKILLS_DIR))

from package_c2_evidence import (  # noqa: E402
    DOCUMENT_RESTORE,
    PROCESS_RESTART,
    evaluate_c2,
    read_observation_process_id,
)

# mkrun splits `-c` on plain spaces, so every path used by the macro must be
# space-free. These defaults live under the workspace root for that reason.
PHASE_A_DIRNAME = "C2_phase_document"
PHASE_B_DIRNAME = "C2_phase_restart"
SAVED_PART_NAME = "C2CoexistBase.CATPart"

_PHASE_A_MACRO = """Language="VBSCRIPT"
Sub CATMain()
    Dim fso, ts, dirPath, partPath, partDoc, reopened
    dirPath = "{evidence_dir}"
    partPath = "{part_path}"

    Set fso = CreateObject("Scripting.FileSystemObject")
    If Not fso.FolderExists(dirPath) Then fso.CreateFolder dirPath
    Log fso, "{trace_path}", "STAGE=PROCESS_START phase=document_restore"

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

    partDoc.Close
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_close " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE=DOC_CLOSED"
    End If

    Set reopened = CATIA.Documents.Open(partPath)
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_reopen " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE=DOC_REOPENED " & partPath
    End If

    CATIA.StartCommand "{observe_command}"
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_observe_cmd " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE=OBSERVE_CMD_STARTED"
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

_PHASE_B_MACRO = """Language="VBSCRIPT"
Sub CATMain()
    Dim fso, dirPath, partPath, reopened
    dirPath = "{evidence_dir}"
    partPath = "{part_path}"

    Set fso = CreateObject("Scripting.FileSystemObject")
    If Not fso.FolderExists(dirPath) Then fso.CreateFolder dirPath
    Log fso, "{trace_path}", "STAGE=PROCESS_START phase=process_restart"

    On Error Resume Next
    If Not fso.FileExists(partPath) Then
        Log fso, "{trace_path}", "STAGE=FATAL_saved_part_missing " & partPath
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

    CATIA.StartCommand "{observe_command}"
    If Err.Number <> 0 Then
        Log fso, "{trace_path}", "STAGE=FATAL_observe_cmd " & Err.Number
        Err.Clear
    Else
        Log fso, "{trace_path}", "STAGE=OBSERVE_CMD_STARTED"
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
    # CATScript is read by CATIA as ANSI; keep the file ASCII and CRLF-free.
    path.write_text(text, encoding="ascii", newline="\n")


def run_phase(
    workspace_root: str,
    package_name: str,
    *,
    phase_dir: Path,
    macro_text: str,
    timeout: int,
    runner: Any,
) -> Dict[str, Any]:
    """Write one phase macro and run it through ``run.py --macro``."""
    macro_path = phase_dir / "RunC2.CATScript"
    _write_macro(macro_path, macro_text)

    previous = os.environ.get("CADE_EVIDENCE_DIR")
    os.environ["CADE_EVIDENCE_DIR"] = str(phase_dir)
    try:
        result = runner(
            macro_path=str(macro_path),
            workspace_path=workspace_root,
            timeout=timeout,
        )
    finally:
        if previous is None:
            os.environ.pop("CADE_EVIDENCE_DIR", None)
        else:
            os.environ["CADE_EVIDENCE_DIR"] = previous
    return result


def run_c2(
    workspace_root: str,
    package_name: str,
    *,
    timeout: int = 420,
    runner: Optional[Any] = None,
) -> Dict[str, Any]:
    """Run both C2 phases and evaluate them independently.

    ``runner`` defaults to ``run.run_catia_macro``. Tests inject a fake so no
    CATIA process is started.
    """
    if runner is None:
        from run import run_catia_macro as runner  # noqa: F811

    root = Path(workspace_root).resolve()
    if not root.is_dir():
        raise ValueError(f"Workspace root does not exist: {root}")

    create_command = f"{package_name}HostMod.{package_name}CreateCmd"
    observe_command = f"{package_name}HostMod.{package_name}ObserveCmd"

    phase_a = root / PHASE_A_DIRNAME
    phase_b = root / PHASE_B_DIRNAME
    saved_part = root / SAVED_PART_NAME

    # Phase A must start from a clean directory: a stale observation would be
    # read as if it came from this run.
    if phase_a.exists():
        shutil.rmtree(phase_a)
    phase_a.mkdir(parents=True)

    trace_a = phase_a / "c2_macro_trace.txt"
    if trace_a.exists():
        trace_a.unlink()

    macro_a = _PHASE_A_MACRO.format(
        evidence_dir=str(phase_a),
        trace_path=str(trace_a),
        part_path=str(saved_part),
        create_command=create_command,
        observe_command=observe_command,
    )

    result_a = run_phase(
        str(root),
        package_name,
        phase_dir=phase_a,
        macro_text=macro_a,
        timeout=timeout,
        runner=runner,
    )

    # The creation identity comes from phase A's own observation, so the
    # restart comparison is same-source and does not depend on a log.
    creation_process = read_observation_process_id(str(phase_a))
    check_doc = evaluate_c2(
        str(phase_a),
        phase=DOCUMENT_RESTORE,
        expected_path=str(saved_part),
    )

    # Phase B is a separate process. It never creates anything, so it is only
    # meaningful if Phase A really wrote the CATPart.
    result_b: Dict[str, Any] = {"status": "skipped"}
    check_restart: Dict[str, Any] = {
        "schema_version": "2.0",
        "schema_kind": "ab_coexistence_check",
        "check_id": PROCESS_RESTART,
        "status": "NOT_EVALUATED",
        "required_for_framework_e5": True,
        "reasons": ["phase A did not save a CATPart"],
    }
    if saved_part.is_file():
        if phase_b.exists():
            shutil.rmtree(phase_b)
        phase_b.mkdir(parents=True)
        trace_b = phase_b / "c2_macro_trace.txt"
        if trace_b.exists():
            trace_b.unlink()

        macro_b = _PHASE_B_MACRO.format(
            evidence_dir=str(phase_b),
            trace_path=str(trace_b),
            part_path=str(saved_part),
            observe_command=observe_command,
        )
        result_b = run_phase(
            str(root),
            package_name,
            phase_dir=phase_b,
            macro_text=macro_b,
            timeout=timeout,
            runner=runner,
        )
        check_restart = evaluate_c2(
            str(phase_b),
            phase=PROCESS_RESTART,
            expected_path=str(saved_part),
            creation_process_id=creation_process,
        )

    return {
        "ok": True,
        "saved_part": str(saved_part),
        "creation_process_id": creation_process,
        "phase_a_run": result_a,
        "phase_b_run": result_b,
        "checks": {
            DOCUMENT_RESTORE: check_doc,
            PROCESS_RESTART: check_restart,
        },
        # Independent checks only. No combined verdict: Framework E5 needs all
        # eleven, and this driver covers two.
        "proves_framework_e5": False,
    }


def _main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the C2 persistence phases")
    parser.add_argument("workspace_root")
    parser.add_argument("package_name")
    parser.add_argument("--timeout", type=int, default=420)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = run_c2(
            args.workspace_root, args.package_name, timeout=args.timeout
        )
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
