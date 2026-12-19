"""The one shape every check's error message has (plan overview, "A check's error message"):

    R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.
    Fix: use core.api.now(). Why: docs/rules.md#r-clock

tools/checks/report.py writes the same shape; the guard keeps its own copy so it runs with nothing
but itself (a guard that can't import its helper must still block)."""

from __future__ import annotations


def broken(rule_id: str, path: str, line: int | None, what: str, fix: str, *, why: str | None = None) -> str:
    where = f"{path}:{line}" if line else path
    what = what.rstrip(".")
    fix = fix.rstrip(".")
    return f"{rule_id} broken in {where}: {what}.\nFix: {fix}. Why: {why or f'docs/rules.md#{rule_id.lower()}'}"
