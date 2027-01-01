"""The rule-test check in an app that already existed: a rule about what the app does has a test that names it.

Each [[instance]] in tools/checks/rule_test.toml has `message`, `fix` and:
    tests     globs of the app's tests

A test names its rule by id, in its name or a comment (`R-NEVER-3`, or `r_never_3`). A rule no test names yet is said at
every run and fails nothing; once a test on main names it, a change that leaves it without one fails. Written by Rekha;
standard library only."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import against_main
import checklib
from report import Violation

CAPABILITY = "rule-test"
AGAINST_MAIN = True


def _tests(instance: dict[str, Any]) -> list[str]:
    found = checklib.strings(instance.get("tests"), f"{instance['rule']} in {checklib.data_path(CAPABILITY)}: tests")
    if not found:
        raise checklib.DataError(f"{instance['rule']} in {checklib.data_path(CAPABILITY)}: no `tests`. Fix: add them.")
    return found


def _named(rule: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9]){rule.replace('-', '[-_]')}(?![0-9])", re.I)


def _holds(root: Path, rule: str, tests: list[str]) -> bool:
    """git reads the files: a large app has thousands of tests, and this runs at every check."""
    words = rule.replace("-", "[-_]")
    found = against_main.git(root, "grep", "--untracked", "-lizE", words) or b""
    files = [f for f in found.decode().split("\0") if f and checklib.matches(f, tests)]
    return any(_named(rule).search((root / f).read_text(encoding="utf-8", errors="replace")) for f in files)


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        rule, tests = i["rule"], _tests(i)
        if _holds(root, rule, tests):
            continue
        gone = [
            p
            for p in change.touched(tests, "MD")
            if _named(rule).search((change.before(p) or b"").decode("utf-8", errors="replace"))
        ]
        if gone:
            found.append(Violation(rule, gone[0], None, f"{i['message']}: the test that names it is gone", i["fix"]))
        else:
            where = checklib.data_path(CAPABILITY)
            found.append(Violation(rule, where, None, f"{i['message']}: no test names it yet", i["fix"], warn=True))
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    return []


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    tag = against_main.tag(instance, n)
    path = against_main.example_path(_tests(instance)[0], tag, root)
    return {path: (f"// {instance['rule']}\n", "// nothing\n")}
