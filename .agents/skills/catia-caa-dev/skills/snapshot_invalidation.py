"""Process-wide write epoch for workspace snapshots.

Why this exists
---------------
`ActionContext` caches the analysed workspace snapshot behind a 5-second TTL
throttle (`_is_stale`). That throttle exists to avoid re-walking a large
workspace 3-5 times inside one request. But it also swallows changes this
process itself just wrote: applying a ChangeSet and then calling
`create_command` on the same `ActionContext` returned the pre-apply snapshot,
so a module created milliseconds earlier was reported as "not found" even
though it existed on disk.

The TTL can only observe changes that happen *after* its last signature check.
It is therefore the wrong tool for changes made by the very process that owns
the cache — those are known to be real and must never be throttled.

Design
------
A monotonic counter, bumped by every writer that goes through CADE
(`ChangeSet.apply`, `ChangeSet._rollback_operations`, `BackupManager.rollback`).
`ActionContext._is_stale()` compares the epoch it last saw against the current
one and reports "stale" on any advance, bypassing the TTL.

Effect: CADE's own writes invalidate immediately; the TTL keeps throttling only
writes made by other processes (an external editor, a concurrent tool), which
is what it was for.

Deliberately module-level and dependency-free: both `actions.py` and
`changeset.py` import it, and `changeset` must not import `actions` (that
would be a cycle). A plain module global is enough — the epoch only has to be
consistent within one process, which is the scope of the cache it protects.
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_epoch = 0


def bump() -> int:
    """Record that this process wrote to a workspace. Returns the new epoch."""
    global _epoch
    with _lock:
        _epoch += 1
        return _epoch


def current() -> int:
    """Current write epoch. Any advance since a snapshot was taken means stale."""
    return _epoch
