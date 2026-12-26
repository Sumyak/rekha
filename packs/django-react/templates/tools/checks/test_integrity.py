"""The test-integrity check (R-TESTS): no change adds a skip, xfail, only or todo marker to the tests to get green. A
test file that a change deletes is named, for the owner to see, and doesn't fail the check: what it tested may be gone.

Each [[instance]] in tools/checks/test_integrity.toml has `globs` (where tests live), `message` and `fix`; with
`deleted = true` it names deleted files instead. Written by Rekha; standard library only."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import against_main
import checklib
from report import Violation

CAPABILITY = "test-integrity"
AGAINST_MAIN = True
MARKERS = re.compile(
    r"(?<![\w.])(?:pytest\.)?mark\.(?:skip|skipif|xfail)\b"  # also `from pytest import mark`
    r"|\bpytest\.(?:skip|xfail|importorskip)\s*\("
    r"|@(?:unittest\.)?(?:skip|skipIf|skipUnless|expectedFailure)\b"
    r"|\.skipTest\s*\("
    r"|\bSkipTest\b"
    r"|\b__test__\s*=\s*False\b"
    r"|\bcollect_ignore(?:_glob)?\b"
    # it.skip, test.concurrent.skip, test.describe.only; describe.each(...) is not one
    r"|(?<![\w.$])(?:it|test|describe|suite|context|bench)(?:\.\w+)*"
    r"\.(?:skip|only|todo|fixme|fails|failing|fail|skipIf|runIf)\b"
    r"|(?<![\w.$])(?:xit|xtest|xdescribe|xcontext|fit|fdescribe)\s*\("
)


def count(data: bytes | None) -> int:
    return len(MARKERS.findall((data or b"").decode("utf-8", errors="replace")))


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        globs = against_main.globs(i, CAPABILITY)
        if i.get("deleted"):
            gone = change.touched(globs, "D")
            found += [Violation(i["rule"], p, None, i["message"], i["fix"], warn=True) for p in gone]
            continue
        for path in change.touched(globs, "AM"):
            more = count(change.now(path)) - count(change.before(path))
            if more > 0:
                found.append(Violation(i["rule"], path, None, f"{i['message']} ({more} more than on main)", i["fix"]))
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    return against_main.globs(instance, CAPABILITY)[:1]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    path = against_main.example_path(against_main.globs(instance, CAPABILITY)[0], against_main.tag(instance, n), root)
    test = "def test_planted():\n    assert True\n"
    return {path: (test, None if instance.get("deleted") else "import pytest\n\n\n@pytest.mark.skip\n" + test)}
