#!/usr/bin/env python3
"""
CLI Driver: Mechanical Form Feature & Tool Object Runtime Verifier
==================================================================
Command line entry for Phase 4 runtime deep verification.
"""

import argparse
import json
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from form_feature_verifier import generate_probe_source, verify_form_feature


def main():
    parser = argparse.ArgumentParser(description="Verify CATIA Mechanical Form Feature or Tool Object")
    parser.add_argument("--workspace", type=str, default=None, help="Path to workspace")
    parser.add_argument("--module", type=str, default=None, help="Module name")
    parser.add_argument("--probe-file", type=str, default=None, help="Path to probe JSON output")
    parser.add_argument("--probe-output", type=str, default=None, help="Raw probe output string")
    parser.add_argument("--mode", type=str, choices=["partbody", "part", "both"], default="both", help="Mount mode")
    parser.add_argument("--build-passed", action="store_true", help="Assert that compilation (E3) passed")
    parser.add_argument("--generate-probe", type=str, default=None, help="Generate C++ probe source for given feature name")
    parser.add_argument("--json", action="store_true", help="Output result as JSON")
    parser.add_argument("--output", type=str, default=None, help="Write output to file")

    args = parser.parse_args()

    if args.generate_probe:
        probe_src = generate_probe_source(args.generate_probe)
        if args.output:
            Path(args.output).write_text(probe_src, encoding="utf-8")
            print(f"Generated probe source written to {args.output}")
        else:
            print(probe_src)
        sys.exit(0)

    result = verify_form_feature(
        workspace_path=args.workspace,
        module_name=args.module,
        probe_output=args.probe_output,
        probe_file=args.probe_file,
        build_passed=args.build_passed,
        mount_mode=args.mode,
    )

    if args.json:
        out_text = json.dumps(result, indent=2, ensure_ascii=False)
    else:
        out_text = result.get("markdown_report", "")

    if args.output:
        Path(args.output).write_text(out_text, encoding="utf-8")
        print(f"Report written to {args.output}")
    else:
        print(out_text)

    sys.exit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()
