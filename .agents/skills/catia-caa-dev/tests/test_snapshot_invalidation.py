#!/usr/bin/env python3
"""Regression guards for the write-epoch snapshot invalidation.

The defect
----------
`ActionContext` caches the analysed workspace behind a 5-second TTL throttle in
`_is_stale()`. Applying a ChangeSet and then calling the next action on the same
context used to be served the pre-apply snapshot, so a module created
milliseconds earlier was reported as missing:

    ctx = ActionContext(ws)
    create_framework(ctx, ...)   -> apply
    create_module(ctx, ...)      -> apply
    create_command(ctx, ...)     -> ERROR "Module 'X.m' not found"

The module was on disk the whole time; the TTL simply never looked.

The fix
-------
`snapshot_invalidation` keeps a process-wide counter bumped by every CADE writer
(`ChangeSet.apply`, failed-apply rollback, `BackupManager.rollback`).
`_is_stale()` compares the epoch recorded with the snapshot against the current
one and reports stale on any advance, ahead of the TTL. CADE's own writes are
known to be real and must never be throttled; the TTL keeps handling writes made
by other processes, which is what it was for.

What this suite pins
--------------------
1. The epoch branch fires inside the TTL window (the actual defect).
2. An epoch advance does NOT disable the TTL for untouched workspaces — a
   context that never wrote stays cached.
3. The three-action sequence succeeds with plain `refresh()`, no `force=True`.
4. Negative control: with the epoch frozen the same sequence must still fail,
   so the suite cannot pass for the wrong reason.
5. Every writer bumps: apply, failed apply (rollback path), backup rollback.
"""

import shutil
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(SKILL_ROOT / "skills"))

from utils import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

import snapshot_invalidation  # noqa: E402
from actions import (  # noqa: E402
    ActionContext,
    create_command,
    create_framework,
    create_module,
)
from backup import BackupManager  # noqa: E402
from changeset import ChangeSet, Patch  # noqa: E402

FW, MOD, CMD = "SNAP.edu", "SNAPMod.m", "SNAPProbeCmd"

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


def run_sequence(sandbox: Path) -> dict:
    """One context, three actions, plain refresh() between them.

    This is the exact call shape that used to fail: no force=True anywhere.
    """
    if sandbox.exists():
        shutil.rmtree(sandbox)
    sandbox.mkdir(parents=True)

    ctx = ActionContext(str(sandbox))
    statuses = {}
    for label, fn, kw in (
        ("framework", create_framework, {"name": FW}),
        ("module", create_module, {"framework_name": FW, "module_name": MOD}),
        ("command", create_command, {"name": CMD, "module": MOD, "framework": FW}),
    ):
        r = fn(ctx, **kw)
        if r.get("status") == "pending":
            ChangeSet.from_dict(r["changeset"]).apply(workspace_root=ctx.workspace_root)
        statuses[label] = r.get("status")
        ctx.refresh()
    return statuses


print("Snapshot invalidation guards")

# ── 1. Epoch branch fires inside the TTL window ─────────────────────────
ws = Path(tempfile.mkdtemp(prefix="cade_snap_epoch_"))
try:
    ctx = ActionContext(str(ws))
    ctx.snapshot  # take and cache the first snapshot
    # No disk change at all: the TTL alone would report "fresh" right now.
    check("cached snapshot is fresh under TTL", not ctx._is_stale())
    snapshot_invalidation.bump()
    check(
        "epoch advance invalidates inside the TTL window",
        ctx._is_stale(),
        "this is the defect: TTL used to swallow it",
    )
finally:
    shutil.rmtree(ws, ignore_errors=True)

# ── 2. TTL still throttles when this process wrote nothing ──────────────
ws = Path(tempfile.mkdtemp(prefix="cade_snap_ttl_"))
try:
    ctx = ActionContext(str(ws))
    ctx.snapshot
    check(
        "untouched workspace stays cached (TTL not disabled)",
        not ctx._is_stale(),
    )
finally:
    shutil.rmtree(ws, ignore_errors=True)

# ── 3 + 4. The three-action sequence, with a negative control ───────────
sandbox = Path(tempfile.mkdtemp(prefix="cade_snap_seq_")) / "ws"
try:
    fixed = run_sequence(sandbox)
    check(
        "three actions on one context all succeed (plain refresh)",
        fixed == {"framework": "pending", "module": "pending", "command": "pending"},
        str(fixed),
    )

    # Freeze the epoch so _is_stale() falls back to TTL only. If the suite
    # passed here too, it would be asserting nothing.
    orig_bump = snapshot_invalidation.bump
    orig_current = snapshot_invalidation.current
    snapshot_invalidation.bump = lambda: 0
    snapshot_invalidation.current = lambda: 0
    try:
        broken = run_sequence(sandbox)
    finally:
        snapshot_invalidation.bump = orig_bump
        snapshot_invalidation.current = orig_current
    check(
        "negative control: freezing the epoch reproduces the defect",
        broken.get("command") == "error",
        str(broken),
    )
finally:
    shutil.rmtree(sandbox.parent, ignore_errors=True)

# ── 5. Every CADE writer bumps the epoch ────────────────────────────────
ws = Path(tempfile.mkdtemp(prefix="cade_snap_writers_"))
try:
    # apply
    before = snapshot_invalidation.current()
    cs = ChangeSet(action="snap", description="write one file")
    cs.add_create(ws / "Written.cpp", "int written = 1;\n")
    result = cs.apply(workspace_root=ws)
    check("ChangeSet.apply bumps the epoch",
          result.get("status") == "applied" and snapshot_invalidation.current() > before,
          f"{before} -> {snapshot_invalidation.current()}")

    # Failed apply that already wrote something: a create lands first, then a
    # patch whose target string is absent raises, so the rollback undoes real
    # writes. The epoch must advance even though the ChangeSet failed.
    patch_target = ws / "PatchMe.cpp"
    patch_target.write_text("void Foo()\n{\n}\n", encoding="utf-8")
    before = snapshot_invalidation.current()
    bad = ChangeSet(action="snap_bad", description="must fail and roll back")
    bad.add_create(ws / "NeverSurvives.cpp", "int doomed = 1;\n")
    bad.add_patch(
        Patch(
            file=patch_target,
            operation="insert_after",
            target="THIS_TARGET_DOES_NOT_EXIST",
            content="// nope",
        )
    )
    bad_result = bad.apply(workspace_root=ws)
    check(
        "failed ChangeSet.apply bumps the epoch (rollback touched disk)",
        bad_result.get("status") == "failed"
        and snapshot_invalidation.current() > before,
        f"status={bad_result.get('status')}, {before} -> {snapshot_invalidation.current()}",
    )
    check(
        "rollback removed the file created before the failure",
        not (ws / "NeverSurvives.cpp").exists(),
    )

    # A pre-validation rejection writes nothing, so it must NOT bump: bumping
    # would throw away a valid snapshot on every rejected request.
    before = snapshot_invalidation.current()
    rejected = ChangeSet(action="snap_reject", description="rejected before any write")
    rejected.add_create(ws / "Written.cpp", "int clobber = 1;\n")  # already exists
    rejected_result = rejected.apply(workspace_root=ws)
    check(
        "rejected ChangeSet.apply does not bump the epoch (nothing written)",
        rejected_result.get("status") == "rejected"
        and snapshot_invalidation.current() == before,
        f"status={rejected_result.get('status')}, {before} -> {snapshot_invalidation.current()}",
    )

    # BackupManager.rollback
    target = ws / "Rolled.cpp"
    target.write_text("int before = 1;\n", encoding="utf-8")
    for_backup = ChangeSet(action="snap_rollback", description="backup before modify")
    for_backup.add_modify(target, "int after = 1;\n")
    backup_id = BackupManager(ws).create_backup(for_backup)
    target.write_text("int after = 1;\n", encoding="utf-8")
    before = snapshot_invalidation.current()
    rolled = BackupManager(ws).rollback(backup_id)
    check(
        "BackupManager.rollback bumps the epoch",
        rolled.get("status") == "success"
        and snapshot_invalidation.current() > before,
        f"status={rolled.get('status')}, {before} -> {snapshot_invalidation.current()}",
    )
    check(
        "rollback restored the pre-change content",
        target.read_text(encoding="utf-8").strip() == "int before = 1;",
        target.read_text(encoding="utf-8").strip(),
    )
finally:
    shutil.rmtree(ws, ignore_errors=True)

print(f"\n  {passed}/{total} checks passed")
if failures:
    print("  FAILED: " + ", ".join(failures))
    sys.exit(1)
print("ALL SNAPSHOT INVALIDATION TESTS PASSED")
