"""A planted test never skips or expects to fail: a rule whose proof doesn't run is a rule that's
off. The one skip let through is the harness's GUARD_SKIP: the render wrote no guard (tools/guard/) for the
hook rules to be planted against, which test_registry.py fails for when the render did write it and it has
gone. Written by Rekha."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Generator[None, Any, Any]:
    report = yield
    no_guard = report.skipped and "tools/guard isn't in this render" in str(report.longrepr)
    if "planted" in item.path.parts and not no_guard and (report.skipped or hasattr(report, "wasxfail")):
        report.outcome = "failed"
        if hasattr(report, "wasxfail"):
            del report.wasxfail  # otherwise pytest still counts it as an expected failure
        report.longrepr = (
            f"{item.nodeid} was skipped or marked to fail, so its rule isn't proven. "
            "Fix: remove the skip or xfail; a planted test always runs."
        )
    return report
