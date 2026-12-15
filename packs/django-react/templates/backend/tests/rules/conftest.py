"""A planted test never skips or expects to fail: a rule whose proof doesn't run is a rule that's
off. Every render writes the guard (tools/guard/), so the hook rules' planted tests have no reason to
skip either. Written by Rekha."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Generator[None, Any, Any]:
    report = yield
    if "planted" in item.path.parts and (report.skipped or hasattr(report, "wasxfail")):
        report.outcome = "failed"
        if hasattr(report, "wasxfail"):
            del report.wasxfail  # otherwise pytest still counts it as an expected failure
        report.longrepr = (
            f"{item.nodeid} was skipped or marked to fail, so its rule isn't proven. "
            "Fix: remove the skip or xfail; a planted test always runs."
        )
    return report
