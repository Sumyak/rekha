"""The owner's yes in the app's own page or folder of decisions (`decisions` in .rekha/setup.json): what a change adds
there, each decision by itself, so that the words of one never stand for another.

    added(change) -> the new decisions that quote the one who decides

A decision is a row of a table, a bullet, a paragraph, or a new heading with all that stands under it. One that was
there before is no new yes, also when it was edited, laid out again or moved to another page of the folder. Written by
Rekha; standard library only."""

from __future__ import annotations

import difflib
import re
from collections import Counter

import against_main

HEADING = re.compile(r"(#{1,6})\s+\S")
BULLET = re.compile(r"(?:[-*+]|\d+[.)])\s+\S")
QUOTED = re.compile(r"\"[^\"]*\w[^\"]*\"|“[^”]*\w[^”]*”|‘[^’]*\w[^’]*’|(?<!\w)'[^']*\w[^']*'(?!\w)")
SAME = 0.6  # how alike an entry that went and a new one are when the one is the other, edited


def plain(text: str) -> str:
    """The words without how they are laid out: line ends, quote marks at a line's start, a table's padding."""
    text = re.sub(r"(?m)^[ \t]*>[ \t]?", "", text)
    return " ".join(re.sub(r"\s*\|\s*", " | ", re.sub(r"\\([_*|])", r"\1", text)).split())


def entries(text: str, known: set[str]) -> list[str]:
    """The decisions on a page. `known`: the headings that stood there before, under which each row, bullet and
    paragraph is one; a new heading and what is under it are one together."""
    out: list[str] = []
    lines = text.splitlines()
    at, table = 0, ""
    while at < len(lines):
        line, start = lines[at], at
        at += 1
        if not line.strip():
            table = ""
            continue
        if heading := HEADING.match(line):
            if plain(line) in known:
                continue
            while at < len(lines) and not ((h := HEADING.match(lines[at])) and len(h[1]) <= len(heading[1])):
                at += 1
            out += _section(lines[start:at])
        elif "|" in line:  # a row, read with the names of its columns
            table = table or line
            if set(line) - set("|-: \t"):
                out.append(line if table is line else f"{line}\n\0{table}")
        else:
            while at < len(lines) and lines[at].strip() and not _begins(lines[at]):
                at += 1
            out.append("\n".join(lines[start:at]))
    return [e for e in out if plain(e)]


def _begins(line: str) -> bool:
    return bool(HEADING.match(line) or BULLET.match(line) or "|" in line)


def _section(lines: list[str]) -> list[str]:
    """A new heading with what is under it: one decision, unless it holds several that each quote somebody, or a
    table."""
    inner = entries("\n".join(lines[1:]), set())
    parts = [n for n, line in enumerate(lines[1:], 1) if HEADING.match(line)]
    several = len(parts) > 1 and sum(bool(QUOTED.search(plain(e))) for e in inner) > 1
    return inner if several or any("\0" in e for e in inner) else ["\n".join(lines)]


def added(change: against_main.Change, place: str, who: str) -> list[str]:
    pages = change.touched([place], "AMD")
    texts = {p: [(b or b"").decode("utf-8", "replace") for b in (change.was(p), change.now(p))] for p in pages}
    before = "\n\n".join(was for was, _ in texts.values())
    known = {plain(line) for line in before.splitlines() if HEADING.match(line)}
    old, new = Counter[str](), list[str]()
    for was, now in texts.values():
        old.update(map(_key, entries(was, known)))
        whole = not was and not any("|" in line for line in now.splitlines()) and not HEADING.search(now)
        new += [now] if whole else entries(now, known)
    left = []
    for entry in new:
        if old[_key(entry)]:
            old[_key(entry)] -= 1
        else:
            left.append(entry)
    for gone in old.elements():  # what was edited: the new one most like it
        alike = [(difflib.SequenceMatcher(None, gone, _key(e), autojunk=False).ratio(), e) for e in left]
        if alike and max(alike)[0] >= SAME:
            left.remove(max(alike)[1])
    return [
        t for t in (e.replace("\0", "") for e in left) if who.lower() in plain(t).lower() and QUOTED.search(plain(t))
    ]


def _key(entry: str) -> str:
    return plain(entry.split("\0")[0])
