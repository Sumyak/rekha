"""The test-integrity check (R-TESTS): no change adds a skip, xfail, only or todo marker to the tests to get green. A
test file that a change deletes is named, for the owner to see, and doesn't fail the check: what it tested may be gone.

Each [[instance]] in tools/checks/test_integrity.toml has `globs` (where tests live), `message` and `fix`; with
`deleted = true` it names deleted files instead. Written by Rekha; standard library only."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import against_main
import checklib
import stack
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
    # test("x", { skip: true }, ...), and a test that skips itself: ({ skip }) => skip(), ctx.skip()
    r"|(?<![\w.$])(?:it|test|describe)(?:\.\w+)*\(\s*(?:\"[^\"\n]*\"|'[^'\n]*'|`[^`]*`)\s*,\s*\{[^{}]*\b(?:skip|only|todo|fails)\s*:"
    r"|\{[^{}()]*\bskip\b[^{}()]*\}\s*\)\s*=>|\b(?:ctx|context|t)\.skip\s*\("
)


def count(data: bytes | None) -> int:
    return len(MARKERS.findall((data or b"").decode("utf-8", errors="replace")))


MANIFEST, PROFILE = ".rekha/manifest.json", ".rekha/profile.json"
RULE_TESTS = f"{stack.RULE_TESTS}/"


def entry(manifest: bytes | None, path: str) -> dict[str, Any]:
    """What a manifest of Rekha's renders says of a file: empty when it doesn't list it, or can't be read."""
    try:
        found = json.loads(manifest or b"{}")["files"][path]
    except (ValueError, LookupError, TypeError):
        return {}
    return found if isinstance(found, dict) else {}


def rendered(change: against_main.Change, path: str) -> bool:
    """Whether Rekha's own render wrote this new test of a rule just so, with an answer or a never that changed: it
    waits, with a skip, for code that isn't written yet."""
    listed = entry(change.now(MANIFEST), path)
    ours = listed.get("kind") == "owned" and listed.get("sha256") == hashlib.sha256(change.now(path)).hexdigest()
    return ours and path.startswith(RULE_TESTS) and answers(change.now(PROFILE)) != answers(change.before(PROFILE))


def answers(profile: bytes | None) -> tuple[Any, Any]:
    try:
        data = json.loads(profile or b"{}")
        return data.get("answers"), data.get("nevers")
    except (ValueError, AttributeError):
        return None, None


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
            now, before = change.now(path), change.was(path)
            more = count(now) - count(before)
            if more > 0 and not (before is None and rendered(change, path)):
                found.append(Violation(i["rule"], path, None, f"{i['message']} ({more} more than on main)", i["fix"]))
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    return against_main.globs(instance, CAPABILITY)[:1]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    path = against_main.example_path(against_main.globs(instance, CAPABILITY)[0], against_main.tag(instance, n), root)
    if path.endswith(".py"):
        test = "def test_planted():\n    assert True\n"
        skipped = "import pytest\n\n\n@pytest.mark.skip\n" + test
    else:
        test = 'test("planted", () => {});\n'
        skipped = test.replace("test(", "test.skip(")
    return {path: (test, None if instance.get("deleted") else skipped)}
