"""What a change adds to the lines of an app that already existed when Rekha came: its checks compare with main, so
what was there before is never reported, and only what a change brings in is.

    changed(change) -> [path]                     the files it adds or changes that a rule looks at
    lines(change, path) -> [(line, text)]         the lines of a file that weren't in it on main
    more(change, looked_at, find) -> [(path, line)]   what `find` sees in a file now and didn't on main

Written by Rekha; standard library only.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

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
    there = set((text_of(change.was(path)) or "").splitlines())
    return [(n, line) for n, line in enumerate(now.splitlines(), 1) if line not in there]


Find = Callable[[str, str], list[int]]  # (path, text) -> the lines where it is


def _rows(path: str, data: bytes | None, find: Find) -> list[tuple[int, str]]:
    text = text_of(data)
    if text is None:
        return []
    rows = text.splitlines()
    return [(n, rows[n - 1].strip() if n <= len(rows) else "") for n in find(path, text)]


def more(change: against_main.Change, looked_at: Callable[[str], bool], find: Find) -> list[tuple[str, int]]:
    """Each place where there is more of it than before. What left another file this looks at, and turns up here word
    for word, only moved. A file that comes from a place nobody looks at (`git mv`) is new here."""
    here = [p for p in changed(change) if looked_at(p)]
    now = {p: _rows(p, change.now(p), find) for p in here}
    before = {p: _rows(p, change.was(p), find) if looked_at(change.moved.get(p, p)) else [] for p in here}
    gone = Counter[str]()
    for path, kind in change.paths.items():
        if kind in "MD" and looked_at(path) and path not in change.moved.values():
            left = Counter(text for _, text in _rows(path, change.before(path), find))
            gone += left - Counter(text for _, text in now.get(path, []))
    found = []
    for path in here:
        extra = len(now[path]) - len(before[path])
        old = Counter(text for _, text in before[path])
        for line, text in now[path]:
            if extra <= 0:
                break
            if old[text] > 0:
                old[text] -= 1
            elif gone[text] > 0:
                gone[text] -= 1
                extra -= 1
            else:
                extra -= 1
                found.append((path, line))
    return found
