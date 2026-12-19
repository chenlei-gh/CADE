"""Shared fixture: keep the host's real CATIA process out of unit tests.

Why
---
`build.build_workspace()` refuses to build while a CATIA process exists, because
a running CNEXT locks the DLLs and mkmk then fails with LNK1104. That guard is
correct in production.

It is wrong inside a unit test that has already mocked mkmk. The guard calls
`from run import check_catia_running` and reads the *live* Win32 process table,
so a CATIA session the developer happens to have open leaks into the test and
makes it fail with `stage="catia_lock"` — an assertion about build behaviour
failing for a reason that has nothing to do with the code under test.

That made `test_master.py --quick` non-reproducible: the same commit passed or
failed depending on whether CATIA was running on the machine.

Scope
-----
`assume_catia_not_running()` patches `run.check_catia_running` to report
"not running" for the lifetime of the process. Apply it only in suites whose
subject is build/plan logic and which therefore already stub the build itself.

Do NOT use it in suites that verify CATIA lifecycle detection
(`test_catia_detection`, `test_runtime_verification`, `test_build_and_run`) —
there the live process table is the thing under test.

The patch targets `run.check_catia_running`, not `build.check_catia_running`:
build.py imports the symbol inside the function body, so it resolves the
attribute on the `run` module at call time and picks the patched one up.
"""

from __future__ import annotations

from unittest import mock

_NOT_RUNNING = {
    "status": "not_running",
    "message": "isolated for test: host CATIA process ignored",
    "processes": [],
}

_patcher = None


def assume_catia_not_running() -> None:
    """Patch `run.check_catia_running` to report no CATIA, for this process.

    Idempotent. The real process is never inspected, signalled, or stopped —
    this only changes what the tests believe about it.
    """
    global _patcher
    if _patcher is not None:
        return
    import run as run_module

    _patcher = mock.patch.object(
        run_module, "check_catia_running", return_value=dict(_NOT_RUNNING)
    )
    _patcher.start()
