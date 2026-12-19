#!/usr/bin/env python3
"""Regression guards for template include completeness.

Two generator templates used to emit code that mkmk rejects:

  command/CommandClass.cpp
      GetOkTransition()/GetApplyTransition() return CATCustomizableTransition*.
      CATPanelState.h only forward-declares that type, so calling SetAction on the
      result fails with C2027 (undefined type) unless CATCustomizableTransition.h
      is included.

  dialog/DialogClass.cpp
      CATGRID_LEFT / CATGRID_RIGHT are #define macros in CATDlgGridConstraints.h.
      Without that include, SetGridConstraints() calls fail with C2065
      (undeclared identifier).

Both were verified against real mkmk: with the includes 0 errors / DLL refreshed;
without them 9 errors (C2027 at Cmd L80/L84, C2065 at Dlg L67/L71).

These checks are static on purpose: they pin the templates themselves, so a later
template edit cannot silently drop an include that the generated code still needs.
"""

import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from utils import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

from actions import ActionContext, create_command, create_framework, create_module  # noqa: E402
from changeset import ChangeSet  # noqa: E402

TEMPLATES = SKILL_ROOT / "templates"

# symbol used in the template body -> header that must be included for it
REQUIRED_INCLUDES = [
    (
        TEMPLATES / "command" / "CommandClass.cpp",
        "GetOkTransition",
        '#include "CATCustomizableTransition.h"',
    ),
    (
        TEMPLATES / "command" / "CommandClass.cpp",
        "GetApplyTransition",
        '#include "CATCustomizableTransition.h"',
    ),
    (
        TEMPLATES / "dialog" / "DialogClass.cpp",
        "CATGRID_RIGHT",
        '#include "CATDlgGridConstraints.h"',
    ),
    (
        TEMPLATES / "dialog" / "DialogClass.cpp",
        "CATGRID_LEFT",
        '#include "CATDlgGridConstraints.h"',
    ),
]

total = passed = 0
failures = []


def check(label, ok, detail=""):
    global total, passed
    total += 1
    if ok:
        passed += 1
    else:
        failures.append(label)
    trailer = f" — {detail}" if detail else ""
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}{trailer}")


def _strip_comments(text):
    """Drop // and /* */ comments so a mention inside a comment is not a use."""
    out, i, n = [], 0, len(text)
    while i < n:
        two = text[i:i + 2]
        if two == "//":
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif two == "/*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


print("Template include guards")

# ── 1. Static: every symbol that needs a header has it, in the template ──
for tpl, symbol, include in REQUIRED_INCLUDES:
    name = tpl.name
    text = tpl.read_text(encoding="utf-8", errors="replace")
    code = _strip_comments(text)
    check(f"{name}: {symbol} is used in code", symbol in code)
    check(f"{name}: {include} present", include in code)

# ── 2. Dynamic: the generated command + dialog carry both includes ──
workspace = Path(tempfile.mkdtemp(prefix="cade_template_include_"))
FW, MOD, CMD = "TIG.edu", "TIGMod.m", "TIGProbeCmd"

try:
    ctx = ActionContext(str(workspace))

    def create_and_apply(label, fn, **kw):
        r = fn(ctx, **kw)
        if r.get("status") == "pending":
            ChangeSet.from_dict(r["changeset"]).apply(workspace_root=ctx.workspace_root)
        # force=True: ActionContext._is_stale() has a 5s TTL throttle that would
        # otherwise serve a pre-apply snapshot to the next action in this process.
        ctx.refresh(force=True)
        return r

    create_and_apply("framework", create_framework, name=FW)
    create_and_apply("module", create_module, framework_name=FW, module_name=MOD)
    cmd_result = create_and_apply(
        "command", create_command, name=CMD, module=MOD, framework=FW
    )
    check("create_command succeeded", cmd_result.get("status") in ("pending", "ok"),
          str(cmd_result.get("message")))

    generated = {p.name: p for p in workspace.glob("*.edu/*.m/src/*.cpp")}
    cmd_cpp = generated.get(f"{CMD}.cpp")
    dlg_cpp = next((p for n, p in generated.items() if n.endswith("Dlg.cpp")), None)
    check("command source generated", cmd_cpp is not None)
    check("dialog source generated", dlg_cpp is not None)

    if cmd_cpp is not None:
        t = cmd_cpp.read_text(encoding="utf-8", errors="replace")
        check("generated command includes CATCustomizableTransition.h",
              '#include "CATCustomizableTransition.h"' in t)
    if dlg_cpp is not None:
        t = dlg_cpp.read_text(encoding="utf-8", errors="replace")
        check("generated dialog includes CATDlgGridConstraints.h",
              '#include "CATDlgGridConstraints.h"' in t)
finally:
    import shutil
    shutil.rmtree(workspace, ignore_errors=True)

print(f"\n  {passed}/{total} checks passed")
if failures:
    print("  FAILED: " + ", ".join(failures))
    sys.exit(1)
print("ALL TESTS PASSED")
