"""Comparing a render with its golden tree, file by file and byte for byte (layer 1, plan 07 T2).

    compare_trees(actual, expected) -> TreeDiff(missing, extra, changed)
    update_tree(actual, expected)    # what `make golden` does: expected/ becomes the render
    render_to(out, profile_path)     # a fresh render of one profile

- Paths are POSIX, relative to the tree, sorted: the same on every machine.
- Bytes are compared as they are: a CRLF line is a difference, never normalised away.
- File modes on disk are not compared (a render under umask 077 is the same render). Modes and kinds
  are golden through `.rekha/manifest.json`, which is compared like any other file.
- Operating-system leftovers (`.DS_Store`, `__pycache__/`) are not part of a tree. A render that wrote one
  would still differ: everything the render writes is in its manifest.
- A symlink is compared by its target, never followed, and never equals a file. A folder that can't be
  read is an error, never an empty folder. Empty folders aren't part of a tree: git can't hold one.
- A failure message stays readable when hundreds of files differ: the count, the first ten paths, one
  unified diff, and the command that updates the trees."""

from __future__ import annotations

import difflib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from rekha import unpack
from rekha.manifest import AS_WRITTEN
from rekha.render import render

IGNORED = frozenset({".DS_Store", "__pycache__"})
UPDATE_COMMAND = "make golden"
SHOWN_PATHS = 10
DIFF_LINES = 60


def _unreadable(error: OSError) -> None:
    raise error  # os.walk would skip the folder, and the comparison would pass without seeing it


def _files(root: Path) -> dict[str, Path]:
    """Every file under `root` by POSIX path relative to it, but for Rekha's own tools (a repo doesn't keep their
    unpacked copies, and the archive's hash is in the manifest) and the second copy of its files. A symlink is
    listed, never followed."""
    tools = {AS_WRITTEN, unpack.ARCHIVE, unpack.LISTING, *unpack.listed(root)[1]}
    found: dict[str, Path] = {}
    if not root.is_dir():
        return found
    for dirpath, dirnames, filenames in os.walk(root, onerror=_unreadable):
        links = [d for d in dirnames if (Path(dirpath) / d).is_symlink()]
        dirnames[:] = [d for d in dirnames if d not in IGNORED and d not in links]
        for name in [*filenames, *links]:
            if name in IGNORED:
                continue
            path = Path(dirpath) / name
            if (rel := path.relative_to(root).as_posix()) not in tools:
                found[rel] = path
    return found


def _content(path: Path) -> bytes:
    if path.is_symlink():
        return b"symlink -> " + os.fsencode(os.readlink(path))
    return path.read_bytes()


def _same(a: Path, b: Path) -> bool:
    """Same kind (a symlink or a file) and the same bytes (or the same target)."""
    return a.is_symlink() == b.is_symlink() and _content(a) == _content(b)


@dataclass(frozen=True)
class TreeDiff:
    missing: list[str]  # in the golden tree, not in the render
    extra: list[str]  # in the render, not in the golden tree
    changed: list[str]  # in both, with different bytes
    actual: Path | None = None
    expected: Path | None = None

    def __bool__(self) -> bool:
        return bool(self.missing or self.extra or self.changed)

    def message(self) -> str:
        total = len(self.missing) + len(self.extra) + len(self.changed)
        kind = {p: "missing" for p in self.missing} | {p: "extra" for p in self.extra}
        kind |= {p: "changed" for p in self.changed}
        paths = sorted(kind)
        where = f" from {self.expected}" if self.expected is not None else ""
        lines = [
            f"{total} {'file differs' if total == 1 else 'files differ'}{where} "
            f"({len(self.missing)} missing, {len(self.extra)} extra, {len(self.changed)} changed):"
        ]
        lines += [f"  {kind[p]:<8} {p}" for p in paths[:SHOWN_PATHS]]
        if len(paths) > SHOWN_PATHS:
            lines.append(f"  ... and {len(paths) - SHOWN_PATHS} more")
        if self.expected is not None and not self.expected.is_dir():
            lines.append(f"\nThe golden tree {self.expected} doesn't exist yet.")
        lines += self._first_diff()
        lines.append(
            "\nIf the render is right, update the golden trees, then read the diff of expected/ before committing:"
        )
        lines.append(UPDATE_COMMAND)
        return "\n".join(lines)

    def _first_diff(self) -> list[str]:
        """One unified diff: the first changed file that is text on both sides."""
        if self.actual is None or self.expected is None or not self.changed:
            return []
        for rel in sorted(self.changed):
            try:
                old = _content(self.expected / rel).decode("utf-8")
                new = _content(self.actual / rel).decode("utf-8")
            except UnicodeDecodeError:
                continue
            if "\0" in old or "\0" in new:
                continue
            diff = list(
                difflib.unified_diff(
                    old.splitlines(keepends=True),
                    new.splitlines(keepends=True),
                    fromfile=f"expected/{rel}",
                    tofile=f"render/{rel}",
                )
            )
            body = [line.rstrip("\n").replace("\r", "\\r") for line in diff[:DIFF_LINES]]
            if len(diff) > DIFF_LINES:
                body.append(f"(diff cut at {DIFF_LINES} of {len(diff)} lines)")
            return [f"\nThe first changed file, {rel}:", *body]
        return [f"\nEvery changed file is binary, so no diff is shown (the first is {sorted(self.changed)[0]})."]


def compare_trees(actual: Path, expected: Path) -> TreeDiff:
    """What differs between a render and its golden tree. A golden tree that doesn't exist yet is empty."""
    actual, expected = Path(actual), Path(expected)
    have, want = _files(actual), _files(expected)
    changed = [p for p in sorted(have.keys() & want.keys()) if not _same(have[p], want[p])]
    return TreeDiff(
        missing=sorted(want.keys() - have.keys()),
        extra=sorted(have.keys() - want.keys()),
        changed=changed,
        actual=actual,
        expected=expected,
    )


def update_tree(actual: Path, expected: Path) -> None:
    """Make `expected` a copy of the render (`_files`). Only a folder named `expected` is rewritten, and never
    one that holds the render or sits inside it, and never through a symlink."""
    if Path(expected).is_symlink():
        raise ValueError(f"{expected} is a symlink: a golden tree is a real folder, so nothing was rewritten.")
    actual, expected = Path(actual).resolve(), Path(expected).resolve()
    if expected.name != "expected":
        raise ValueError(f"{expected} isn't a golden tree: only a folder named expected/ is rewritten.")
    if actual == expected or expected in actual.parents or actual in expected.parents:
        raise ValueError(f"The render {actual} and the golden tree {expected} are inside one another.")
    if expected.exists():
        shutil.rmtree(expected)
    expected.mkdir(parents=True)
    for rel, path in _files(actual).items():
        (expected / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, expected / rel, follow_symlinks=False)


def render_to(out: Path, profile_path: Path) -> Path:
    """Render one profile into the new folder `out`, as `interview confirm` then `render` leave it."""
    out = Path(out)
    target = out / ".rekha" / "profile.json"
    target.parent.mkdir(parents=True)
    target.write_bytes(Path(profile_path).read_bytes())
    render(target, out)
    return out
