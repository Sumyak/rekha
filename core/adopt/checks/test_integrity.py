"""The test-integrity check in an app that already existed: no change switches a test off to get green. A test file that
a change deletes is named, for the owner to see, and fails nothing: what it tested may be gone.

Each instance has `message`, `fix` and:
    globs     where the app's tests are
    deleted   true: it names deleted files instead

Read in the way of each language: skip, only, todo and their like. One that depends on where the test runs
(`skipif(sys.platform ...)`, `if testing.Short() {{ t.Skip() }}`) switches nothing off. Nothing is reported that was
there before, only moved, or that the owner's yes in this change names. Written by Rekha; standard library only."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Any

import added
import against_main
import checklib
import uses
from report import Violation

CAPABILITY = "test-integrity"
ALWAYS = r"(?:true|True|1)\b"
NAME = r"['\"`]"
RUNNER = r"(?<![\w.$])(?:it|test|describe|suite|context|bench)(?:\.(?!skip|only|todo|fixme|fail)\w+)*"
PYTHON = (
    r"(?<![\w.])(?:pytest\.)?mark\.(?:skip|xfail)\b"  # also `from pytest import mark`
    rf"|(?<![\w.])(?:pytest\.)?mark\.skipif\(\s*{ALWAYS}"
    r"|\bpytest\.(?:skip|xfail)\s*\("
    rf"|@(?:unittest\.)?(?:skip|expectedFailure)\b|@(?:unittest\.)?skipIf\(\s*{ALWAYS}"
    r"|\.skipTest\s*\(|\braise\s+(?:unittest\.)?SkipTest\b"
    r"|\b__test__\s*=\s*False\b|\bcollect_ignore(?:_glob)?\b"
)
CALLBACK = r"[\w$.]+\s*,\s*(?:async\b|function\b|\()"  # (name, () => ...)
SCRIPT = (
    rf"{RUNNER}\.(?:only|todo)\b"
    # it.skip('name', ...), it.skip(name, () => ...), describe.skip.each; `test.skip(isMobile, 'why')` depends
    rf"|(?!(?:context|suite|bench)\b[\w.]*fail){RUNNER}\.(?:skip|fixme|fails|failing|fail)(?:\.\w+)*\s*"
    rf"(?:`|\(\s*(?:{NAME}|{ALWAYS}|\[|{CALLBACK}))"
    rf"|(?<![\w.$])test\.(?:skip|fixme|fail)\s*\(\s*\)"
    rf"|{RUNNER}\.skipIf\(\s*{ALWAYS}|{RUNNER}\.runIf\(\s*(?:false|0)\b"
    rf"|(?<![\w.$])(?:xit|xtest|xdescribe|xcontext|fit|fdescribe|fcontext)(?:\.each\b|\s*(?:`|\(\s*(?:{NAME}|[\w$.]+\s*,\s*(?:async\b|function\b|\())))"
    rf"|(?<![\w$])(?:skip|todo|only)\s*:\s*(?:true\b|{NAME})"
    r"|(?<![\w$])(?:this|ctx|context|t)\.skip\s*\("
)
RUBY = (
    r"(?m:^[ \t]*(?:RSpec\.)?(?:x(?:it|describe|context|specify|feature|scenario|example)"
    r"|f(?:it|describe|context|specify|example)"
    r"|pending|skip)\b(?![ \t]*[=.:&)]))"
    r"|[, (](?:skip|pending|focus):[ \t]*(?:true\b|['\"])|,[ \t]*:(?:skip|pending|focus)\b"
)
JVM = r"@(?:Disabled|Ignore)\b(?!If|On)|\bassumeTrue\(\s*false|\.disabled\s*\("
CSHARP = r"\[(?:\w+,\s*)*Ignore\b|\bSkip\s*=\s*\""
PHP = r"\bmarkTest(?:Skipped|Incomplete)\b|->(?:skip|todo|only)\(\s*(?:['\")]|true)"
# For each ending: the marks, and an example, a test and the same one switched off.
KINDS: dict[str, tuple[str, str, str]] = {
    ".py": (PYTHON, "def test_a():\n    pass\n", "@pytest.mark.skip\ndef test_a():\n    pass\n"),
    **dict.fromkeys(uses.SCRIPTS, (SCRIPT, "it('a', f)\n", "it.skip('a', f)\n")),
    ".go": (
        r"\b[tb]\.Skip(?:Now|f)?\(",
        "func TestA(t *testing.T) {\n}\n",
        "func TestA(t *testing.T) {\n\tt.Skip()\n}\n",
    ),
    ".rb": (RUBY, "it 'a' do\nend\n", "xit 'a' do\nend\n"),
    **dict.fromkeys(
        (".java", ".kt", ".groovy", ".scala"), (JVM, "@Test\nvoid a() {}\n", "@Test\n@Disabled\nvoid a() {}\n")
    ),
    ".cs": (CSHARP, "[Fact]\nvoid A() {}\n", '[Fact(Skip = "x")]\nvoid A() {}\n'),
    ".php": (PHP, "test('a', f);\n", "test('a', f)->skip();\n"),
    ".rs": (r"#\[\s*ignore\b", "#[test]\nfn a() {}\n", "#[test]\n#[ignore]\nfn a() {}\n"),
    ".swift": (
        r"\bthrow\s+XCTSkip\b|\.disabled\(\s*[\")]",
        "func testA() {}\n",
        "func testA() {\n  throw XCTSkip()\n}\n",
    ),
    ".exs": (r"@(?:module)?tag\s+:?skip\b", 'test "a" do\nend\n', '@tag :skip\ntest "a" do\nend\n'),
    ".dart": (r"\bskip\s*:\s*(?:true\b|['\"])", "test('a', f);\n", "test('a', f, skip: true);\n"),
}
IF = re.compile(r"[\s})]*(?:if|elif|elsif|else|except|unless|case|when|catch|switch)\b")
IF_ALWAYS = re.compile(rf"[\s}})]*if[\s(]*{ALWAYS}")


def known(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in KINDS


def _depends(rows: list[str], n: int, mark: str) -> bool:
    """Whether the mark on row `n` stands behind an `if`: on its line, or on the line that opens its block."""
    row = rows[n]
    at = row.find(mark.strip().split("\n")[0])
    if IF.match(row[:at]) or (re.match(r"\s*(?:skip|pending)\b", row) and re.search(r"\s(?:if|unless)\s", row)):
        return not IF_ALWAYS.match(row)
    if mark.lstrip().startswith(("@", "#[", "[")):
        return False
    depth = len(row) - len(row.lstrip())
    opens = next((r for r in reversed(rows[:n]) if r.strip() and len(r) - len(r.lstrip()) < depth), "")
    return bool(IF.match(opens)) and not IF_ALWAYS.match(opens)


def marks(path: str, text: str) -> list[int]:
    kind = KINDS.get(PurePosixPath(path).suffix.lower())
    if kind is None:
        return []
    bare = uses.without_comments(path, text)
    rows, found = bare.split("\n"), []
    for m in re.finditer(kind[0], bare):
        first = m.start() + len(m.group()) - len(m.group().lstrip())
        n = bare.count("\n", 0, first)
        if not _depends(rows, n, m.group()):
            found.append(n + 1)
    return found


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        globs = against_main.globs(i, CAPABILITY)
        if i.get("deleted"):
            gone = [p for p in change.touched(globs, "D") if p not in change.moved.values()]
            found += [Violation(i["rule"], p, None, i["message"], i["fix"], warn=True) for p in gone]
            continue
        forms = [form for g in globs for form in against_main.spelled_out(g)]
        places = added.more(change, lambda path, forms=forms: checklib.matches(path, forms), marks)
        found += [Violation(i["rule"], p, n, i["message"], i["fix"]) for p, n in places if not change.asked(p)]
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    """One example for each place tests are, in its own language."""
    found: dict[str, tuple[str | None, str | None]] = {}
    for glob in against_main.globs(instance, CAPABILITY):
        path = against_main.example_path(glob, against_main.tag(instance, n), root)
        if not PurePosixPath(path).suffix or re.search(r"\.planted$", path):
            path = re.sub(r"\.planted$", "", path) + ".js"  # `*.test.*`: any ending
        if known(path) and checklib.matches(path, against_main.spelled_out(glob)):
            _, on, off = KINDS[PurePosixPath(path).suffix]
            found[path] = (on, None if instance.get("deleted") else off)
    return found
