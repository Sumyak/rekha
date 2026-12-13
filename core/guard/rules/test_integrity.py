"""R-TESTS (section 05): never skip or delete a test to get green. An edit that adds a skip, xfail,
only or todo marker to a test file is blocked, and so is deleting a test file. Markers already there
are fine. CI flags the same on the whole diff (an edited test needs a reason in the PR)."""

from __future__ import annotations

import re
from typing import Any

from guard import paths
from guard.config import Config
from guard.message import broken
from guard.model import Decision, ToolCall

RULE = "R-TESTS"
FIX_MARKER = "make the test pass, or leave it failing and say why in your report; never skip it to get green"
FIX_DELETE = "keep the test; if it is truly obsolete, say why in the PR's Tests section and let the owner delete it"

MARKERS = re.compile(
    r"\bpytest\.mark\.(?:skip|skipif|xfail)\b"
    r"|\bpytest\.(?:skip|xfail|importorskip)\s*\("
    r"|@(?:unittest\.)?(?:skip|skipIf|skipUnless|expectedFailure)\b"
    r"|\.skipTest\s*\("
    r"|\b(?:it|test|describe|suite|context|bench)\.(?:skip|only|todo|fixme|fails|skipIf|runIf)\b"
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


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if not cfg.tests.enabled or not cfg.tests.globs:
        return None
    for target in paths.write_targets(call):
        for file in paths.touched(target, cfg.root):
            if not file.hit(cfg.tests.globs):
                continue
            if target.delete and (file.path.exists() or file.path.is_symlink()):
                return Decision("block", RULE, broken(RULE, file.rel, None, "a test file is deleted", FIX_DELETE))
            if not target.delete and call.tool in paths.WRITE_TOOLS and _added(call) > 0:
                what = "the edit adds a skip, xfail, only or todo marker to a test"
                return Decision("block", RULE, broken(RULE, file.rel, None, what, FIX_MARKER))
    return None
