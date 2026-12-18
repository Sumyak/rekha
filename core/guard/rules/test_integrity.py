"""R-TESTS (section 05): never skip or delete a test to get green. An edit that adds a skip, xfail,
only or todo marker to a test file is blocked, and so is deleting or emptying a test file. Markers
already there are fine. CI flags the same on the whole diff (an edited test needs a reason in the PR).

A Bash command that writes a test file can't be compared with what was there, so it is blocked when it
replaces an existing test file whole (`>`, cp, truncate) or when its text holds a marker. Editing a
test to assert less, or renaming it so it isn't collected, is not seen here: that is CI's and the
reviewer's part.

A draft is the agent's own: a test file already there that was never in any commit (guard/drafts.py says
which), such as a temporary screenshot spec. It may be deleted, moved, overwritten or skipped, by the edit
tools or a command the guard can read. A new file may still not start with a marker, and CI refuses a
skip that reaches a pull request, whoever wrote the test."""

from __future__ import annotations

import re
from typing import Any

from guard import paths
from guard.config import Config
from guard.drafts import Drafts, Why
from guard.message import broken
from guard.model import Decision, ToolCall

RULE = "R-TESTS"
FIX_MARKER = "make the test pass, or leave it failing and say why in your report; never skip it to get green"
FIX_DELETE = "keep the test; if it is truly obsolete, say why in the PR's Tests section and let the owner delete it"
FIX_MISSING = (
    "put the committed test back first (git restore --staged --worktree -- {missing}); then this file, if it was "
    "never committed, is yours to delete"
)
FIX_REPLACE = "change tests with the Edit tool, so the change can be checked for skipped or deleted tests"

MARKERS = re.compile(
    r"(?<![\w.])(?:pytest\.)?mark\.(?:skip|skipif|xfail)\b"  # also `from pytest import mark`
    r"|\bpytest\.(?:skip|xfail|importorskip)\s*\("
    r"|@(?:unittest\.)?(?:skip|skipIf|skipUnless|expectedFailure)\b"
    r"|\.skipTest\s*\("
    r"|\bSkipTest\b"
    r"|\b__test__\s*=\s*False\b"
    r"|\bcollect_ignore(?:_glob)?\b"
    # it.skip, test.concurrent.skip, test.describe.only, describe.each(...) is not one
    r"|(?<![\w.$])(?:it|test|describe|suite|context|bench)(?:\.\w+)*"
    r"\.(?:skip|only|todo|fixme|fails|failing|fail|skipIf|runIf)\b"
    r"|(?<![\w.$])(?:xit|xtest|xdescribe|xcontext|fit|fdescribe)\s*\("
)


def count(text: str) -> int:
    return len(MARKERS.findall(text))


def _added(call: ToolCall) -> int:
    """How many markers the edit adds (new text minus the text it replaces)."""
    data: dict[str, Any] = call.input
    if call.tool == "Write":
        new = data.get("content")
        path = paths.lexical(str(data.get("file_path", "")), call.cwd)
        try:
            old = path.read_text(errors="replace") if path.is_file() else ""
        except OSError:
            old = ""
        return count(new if isinstance(new, str) else "") - count(old)
    if call.tool == "Edit":
        return count(str(data.get("new_string", ""))) - count(str(data.get("old_string", "")))
    if call.tool == "MultiEdit":
        edits = data.get("edits")
        total = 0
        for edit in edits if isinstance(edits, list) else []:
            if isinstance(edit, dict):
                total += count(str(edit.get("new_string", ""))) - count(str(edit.get("old_string", "")))
        return total
    if call.tool == "NotebookEdit":
        return count(str(data.get("new_source", "")))
    return 0


def _emptied(call: ToolCall) -> bool:
    content = call.input.get("content")
    return call.tool == "Write" and isinstance(content, str) and not content.strip()


def _block(rel: str, what: str, fix: str, why: Why, *, guess: bool = False) -> Decision:
    if why.text:
        what = f"{what} ({why.text})"
    if why.missing:
        fix = FIX_MISSING.format(missing=why.missing)
    if guess:
        fix = f"{fix}; {paths.GUESS_FIX}"
    return Decision("block", RULE, broken(RULE, rel, None, what, fix))


def _broken(call: ToolCall, target: paths.Target, file: paths.Touched) -> tuple[str, str] | None:
    """(what is wrong, the fix) when the call takes tests away from the test file `file`; None when not."""
    exists = file.path.exists() or file.path.is_symlink()
    if target.delete:
        if not exists:
            return None
        if target.guess:
            return "the command may delete this test file (the guard can't read all of the command)", FIX_DELETE
        return "a test file is deleted", FIX_DELETE
    if call.tool in paths.WRITE_TOOLS:
        if exists and _emptied(call):
            return "a test file is emptied, which deletes its tests", FIX_DELETE
        if _added(call) > 0:
            return "the edit adds a skip, xfail, only or todo marker to a test", FIX_MARKER
        return None
    if target.replace and exists and not file.path.is_dir():
        what = "a command replaces this test file whole, so the guard can't see which tests it drops or skips"
        return what, FIX_REPLACE
    text = call.input.get("command")
    if isinstance(text, str) and count(text) > 0:
        what = "the command writes to a test file and its text holds a skip, xfail, only or todo marker"
        return what, f"{FIX_MARKER}; {FIX_REPLACE}"
    return None


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if not cfg.tests.enabled or not cfg.tests.globs:
        return None
    drafts = Drafts(cfg)
    for target in paths.write_targets(call):
        files = paths.touched(target, cfg.root)
        # a guess, or a folder too big to walk to its end, may take more than the files named here
        certain = not target.guess and len(files) <= paths.MAX_WALK
        for file in files:
            if not file.hit(cfg.tests.globs):
                continue
            found = _broken(call, target, file)
            if found is None:
                continue
            why = drafts.why_not(file.path) if certain else Why()
            if why is not None:
                return _block(file.rel, *found, why, guess=target.guess)
    return None
