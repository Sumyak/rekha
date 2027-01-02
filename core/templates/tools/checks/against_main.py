"""What a change does to files that are already on `main`: the part the checks that compare with main share
(`generated-path`, `immutable-path`, `ask-gate`, `test-integrity`).

The change is everything since the branch left main, committed or not, new files too. A repo with no main yet (its
first commit) has no change to look at.

    of(root) -> Change            the change, read once per run
    Change.paths                  {path: "A" added | "M" changed | "D" deleted}
    Change.before(path)           the file's bytes on main (None if it wasn't there)
    Change.was(path)              the same, under the name the file had there when the change renamed it
    Change.asked(path)            whether a decision this change adds quotes the owner and names the path

Written by Rekha; standard library only.
"""

from __future__ import annotations

import functools
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import checklib

MAIN = ("origin/main", "main")
# An app that had its own page or folder of decisions keeps it: what finds the ones a change adds there.
ELSEWHERE: Callable[[Change], list[str]] | None = None
DECISION = re.compile(r"docs/decisions/[0-9]{4,}-[a-z0-9][a-z0-9-]*\.md")
OWNER_WORDS = re.compile(r"^- The owner's words:[ \t]*\S", re.MULTILINE)
ASK_FIX = "ask the owner, then add a decision that quotes their answer and names the file (`make decision`)"


def git(root: Path, *args: str, given: bytes | None = None) -> bytes | None:
    """git's answer in `root`, or None. Its own GIT_* variables stay out: a commit hook sets them for another folder."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(["git", *args], cwd=root, env=env, input=given, capture_output=True, timeout=60, check=False)
    return done.stdout if done.returncode == 0 else None


def spelled_out(glob: str) -> list[str]:
    """The globs an owner's path stands for: a folder's name covers what is in it, and a name with no folder covers
    it anywhere, as in .gitignore."""
    glob = glob.rstrip("/")
    forms = [glob, f"{glob}/**"]
    return forms if "/" in glob else [*forms, *(f"**/{form}" for form in forms)]


@dataclass(frozen=True)
class Change:
    root: Path
    base: str | None
    paths: dict[str, str]
    decisions: list[str] = field(default_factory=list)
    moved: dict[str, str] = field(default_factory=dict)  # new path -> its path on main

    def before(self, path: str) -> bytes | None:
        if path in _blobs(self):
            return _blobs(self)[path]
        return git(self.root, "show", f"{self.base}:{path}") if self.base and self.paths.get(path) != "A" else None

    def was(self, path: str) -> bytes | None:
        return self.before(self.moved.get(path, path))

    def now(self, path: str) -> bytes:
        file = self.root / path
        return file.read_bytes() if file.is_file() else b""

    def asked(self, path: str) -> bool:
        named = re.compile(rf"(?<![\w/-])(?:\./)?{re.escape(path)}(?![\w/-]|\.\w)")  # and no longer path around it
        return any(named.search(text.replace("\\_", "_")) for text in self.decisions)

    def touched(self, globs: list[str], kinds: str = "AMD") -> list[str]:
        wanted = [form for g in globs for form in spelled_out(g)]
        return [p for p, kind in self.paths.items() if kind in kinds and checklib.matches(p, wanted)]


@functools.lru_cache(maxsize=2)
def _blobs_of(root: Path, base: str, paths: tuple[str, ...]) -> dict[str, bytes]:
    """These files as they are in `base`, read by one git: a change of thousands of files is one question."""
    asked = "".join(f"{base}:{p}\n" for p in paths if "\n" not in p).encode("utf-8", "surrogateescape")
    said, found, at = git(root, "cat-file", "--batch", given=asked) or b"", {}, 0
    for path in (p for p in paths if "\n" not in p):
        end = said.find(b"\n", at)
        kind = said[at:end].rsplit(b" ", 2)
        at = end + 1
        if len(kind) == 3 and kind[1] == b"blob":
            found[path] = said[at : at + int(kind[2])]
        if len(kind) == 3 and kind[2].isdigit():
            at += int(kind[2]) + 1
    return found


def _blobs(change: Change) -> dict[str, bytes]:
    wanted = {p for p, kind in change.paths.items() if kind != "A"} | set(change.moved.values())
    return _blobs_of(change.root, change.base, tuple(sorted(wanted))) if change.base and wanted else {}


def _names(said: bytes | None) -> list[str]:
    """git's list of names; one that isn't UTF-8 keeps its bytes."""
    return (said or b"").decode("utf-8", "surrogateescape").split("\0")


def _base(root: Path) -> str | None:
    """The commit this work left main at. On main itself that is the last commit, so what isn't committed counts."""
    for name in MAIN:
        found = git(root, "merge-base", "HEAD", name)
        if found:
            return found.decode().strip()
    return None


@functools.cache
def of(root: Path) -> Change:
    base = _base(root)
    if base is None:
        return Change(root, None, {})
    listed = _names(git(root, "diff", "--name-status", "--no-renames", "-z", base))
    paths = {path: kind[0] if kind[0] in "AD" else "M" for kind, path in zip(listed[::2], listed[1::2], strict=False)}
    new = _names(git(root, "ls-files", "--others", "--exclude-standard", "-z"))
    paths |= {path: "A" for path in new if path}
    texts = [
        (root / p).read_text(encoding="utf-8", errors="replace")
        for p, kind in paths.items()
        if kind == "A" and DECISION.fullmatch(p)
    ]
    asked = [t for t in texts if OWNER_WORDS.search(t)]
    change = Change(root, base, dict(sorted(paths.items())), asked, _moved(root, base, paths))
    asked += ELSEWHERE(change) if ELSEWHERE else []
    return change


def merged(change: Change, globs: list[str]) -> list[str]:
    """The text, as it is on main, of the files these globs match."""
    if change.base is None:
        return []
    wanted = [form for g in globs for form in spelled_out(g)]
    names = _names(git(change.root, "ls-tree", "-r", "--name-only", "-z", change.base))
    paths = tuple(p for p in names if p and checklib.matches(p, wanted))
    return [data.decode("utf-8", "replace") for data in _blobs_of(change.root, change.base, paths).values()]


def before_it(root: Path, path: str) -> list[bytes]:
    """The migrations beside this one that come before it, in order."""

    def order(file: Path) -> list[tuple[int, str]]:  # 9 before 10
        return [(int(part or 0), other) for part, other in re.findall(r"(\d*)(\D*)", file.name)]

    file = root / path
    beside = [f for f in file.parent.glob(f"*{file.suffix}") if f != file and f.is_file()]
    return [f.read_bytes() for f in sorted(beside, key=order) if order(f) < order(file)]


def _moved(root: Path, base: str, paths: dict[str, str]) -> dict[str, str]:
    """The files the change renamed. git sees that for files it holds; one not added yet only counts as moved when the
    same bytes left another name."""
    if "D" not in paths.values():
        return {}
    said = _names(git(root, "diff", "--name-status", "-M", "--diff-filter=R", "-z", base))
    found = dict(zip(said[2::3], said[1::3], strict=False))
    left = tuple(p for p, kind in paths.items() if kind == "D" and p not in found.values())
    gone = {data: p for p, data in _blobs_of(root, base, left).items()}
    for path in [p for p, kind in paths.items() if kind == "A" and p not in found] if gone else []:
        if (root / path).is_file() and (old := gone.get((root / path).read_bytes())):
            found[path] = old
    return found


# --- planted examples -----------------------------------------------------------------------------------------------
# An example is {path: (the text on main or None, the text in the change or None)}. The planted test commits the first
# to main in a scratch repo and makes the change there (the rule tests' harness.py, expect_change_broken).


def example_path(glob: str, tag: str, root: Path) -> str:
    """A path the glob matches: a folder of the repo gives a file inside it; `**` is a folder `_<tag>`, `*` is
    `planted`, and a class is its first character."""
    if not re.search(r"[*?\[]", glob):
        return f"{glob.rstrip('/')}/{tag}.txt" if (root / glob).is_dir() else glob
    parts: list[str] = []
    for i, part in enumerate(glob.split("/")):
        if part == "**":
            parts.append(f"_{tag}")
            if i == glob.count("/"):
                parts.append("planted.txt")
        else:
            part = re.sub(r"\[\^?(.)[^\]]*\]", r"\1", part)
            parts.append(part.replace("*", "planted").replace("?", "x"))
    path = "/".join(parts)
    if not checklib.matches(path, spelled_out(glob)):
        raise checklib.DataError(f"can't name a file that `{glob}` matches. Fix: write it with plain `*` and `**`.")
    return path


def tag(instance: dict[str, Any], n: int) -> str:
    return f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"


def globs(instance: dict[str, Any], capability: str) -> list[str]:
    found = checklib.strings(instance.get("globs"), f"{instance['rule']} in {checklib.data_path(capability)}: globs")
    if not found:
        raise checklib.DataError(f"{instance['rule']} in {checklib.data_path(capability)}: no `globs`. Fix: add them.")
    return found
