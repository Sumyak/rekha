"""What a change adds to the lines of an app that already existed when Rekha came: its checks compare with main, so
what was there before is never reported, and only what a change brings in is.

    changed(change) -> [path]                 the files it adds or changes that a rule looks at
    lines(change, path) -> [(line, text)]     the lines of a file that weren't in it on main

Written by Rekha; standard library only.
"""

from __future__ import annotations

import difflib

import against_main
import checklib

MAX_BYTES = 2_000_000  # a longer file is data or a build's output


def text_of(data: bytes | None) -> str | None:
    """The file as text; None when it is a picture, a build's output or not there."""
    if data is None or len(data) > MAX_BYTES or b"\0" in data[:8000]:
        return None
    return data.decode("utf-8", errors="replace")


def changed(change: against_main.Change) -> list[str]:
    """The files the change adds or changes that a rule looks at."""
    return checklib.checked([p for p, kind in change.paths.items() if kind in "AM"])


def lines(change: against_main.Change, path: str) -> list[tuple[int, str]]:
    now = text_of(change.now(path))
    if now is None:
        return []
    new, old = now.splitlines(), (text_of(change.was(path)) or "").splitlines()
    if not old:
        return list(enumerate(new, 1))
    steps = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes() if len(new) < 5000 else None
    if steps is None:  # too long to line up: a line that wasn't anywhere in the old file
        there = set(old)
        return [(n, line) for n, line in enumerate(new, 1) if line not in there]
    return [
        (n + 1, new[n]) for kind, _, _, start, end in steps if kind in ("insert", "replace") for n in range(start, end)
    ]
