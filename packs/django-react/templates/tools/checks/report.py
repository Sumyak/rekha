"""The one place a check's error is written (section 05), so every check, guard and health report says it the same way.

    R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.
    Fix: use core.api.now(). Why: docs/rules.md#r-clock

Written by Rekha; standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Violation:
    rule: str
    path: str
    line: int | None
    what: str
    fix: str
    warn: bool = False  # said, and never a failure

    def sort_key(self) -> tuple[str, str, int, str]:
        return (self.rule, self.path, self.line or 0, self.what)


def _sentence(text: str) -> str:
    text = " ".join(text.split())
    return text if text.endswith((".", "!", "?")) else text + "."


def broken(rule_id: str, path: str, line: int | None, what: str, fix: str) -> str:
    """One violation, as section 05 writes it. `Why` points at the rule's entry in docs/rules.md."""
    where = path if line is None else f"{path}:{line}"
    return f"{rule_id} broken in {where}: {_sentence(what)}\nFix: {_sentence(fix)} Why: docs/rules.md#{rule_id.lower()}"


def format_violation(v: Violation) -> str:
    return broken(v.rule, v.path, v.line, v.what, v.fix)
