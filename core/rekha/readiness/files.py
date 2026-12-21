"""What the readiness score reads, and how: only reads, no program started, no link followed.

    find_root(start) -> Path           the folder with `.git` at or above start (start itself without one)
    tracked_files(root) -> Tracked     the paths git holds, read from `.git/index` by this file, never by git
    Folder(root)                       .paths (git's, or the folder's own without git), .text(rel), .has(rel)

Git itself is never run: a repo's own `.git/config` can make git run a program (`core.fsmonitor`, a filter), and
this score runs nothing of the repo's. The index is read here instead (versions 2 to 4). One this reader can't take
whole (a split or sparse index, another hash) is `Tracked.error`, and the checks that need it say "couldn't be
checked".

A file is read only when it is a plain file reached through no link: a link may point anywhere on the computer,
and opening a FIFO would wait for ever. Nothing is written, not even git's index refresh.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

MAX_READ = 1024 * 1024  # bytes read from one file
MAX_WALK = 50_000  # files listed in a folder that isn't a git repo
# Folders never walked into without git: what installs and builds leave, not the team's files.
NOT_WALKED = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target", ".tox"}


class IndexUnreadable(Exception):
    """The index can't be read whole: why, in plain words."""


@dataclass(frozen=True)
class Tracked:
    is_git: bool
    paths: list[str] = field(default_factory=list)
    error: str | None = None  # the index is there and couldn't be read: the files git holds are unknown


def find_root(start: Path) -> Path:
    start = Path(os.path.abspath(start))
    for folder in (start, *start.parents):
        if os.path.lexists(folder / ".git"):
            return folder
    return start


def _git_dir(root: Path) -> Path | None:
    dot = root / ".git"
    try:
        st = os.lstat(dot)
    except OSError:
        return None
    if stat.S_ISDIR(st.st_mode):
        return dot
    if not stat.S_ISREG(st.st_mode):
        raise IndexUnreadable("`.git` is a link or not a plain file")
    text = _read(dot, 4096)
    if text is None:
        raise IndexUnreadable("`.git` can't be read")
    m = re.match(rb"gitdir:\s*(.+?)\s*$", text)
    if not m:
        raise IndexUnreadable("`.git` names no folder")
    named = Path(os.fsdecode(m.group(1)))
    return named if named.is_absolute() else (root / named)


def _common_dir(git_dir: Path) -> Path:
    text = _read(git_dir / "commondir", 4096)
    if text is None:
        return git_dir
    named = Path(os.fsdecode(text.strip()))
    return named if named.is_absolute() else git_dir / named


def _hash_size(git_dir: Path) -> int:
    config = _read(_common_dir(git_dir) / "config", MAX_READ) or b""
    if re.search(rb"(?im)^\s*objectformat\s*=\s*sha256\s*$", config):
        return 32
    return 20


def _varint(data: bytes, at: int) -> tuple[int, int]:
    """git's offset number (varint.c): each byte past the first adds one before the shift."""
    c = data[at]
    at += 1
    value = c & 0x7F
    while c & 0x80:
        c = data[at]
        at += 1
        value = ((value + 1) << 7) | (c & 0x7F)
    return value, at


def read_index(data: bytes, hash_size: int = 20) -> list[str]:
    """The paths in a git index (Documentation/gitformat-index), in the index's order, each once."""
    if len(data) < 12 + hash_size or data[:4] != b"DIRC":
        raise IndexUnreadable("the index doesn't start as git writes one")
    version = int.from_bytes(data[4:8], "big")
    count = int.from_bytes(data[8:12], "big")
    if version not in (2, 3, 4):
        raise IndexUnreadable(f"index version {version} is one this reader doesn't know")
    end_of_entries = len(data) - hash_size
    at, previous, names = 12, b"", list[str]()
    try:
        for _ in range(count):
            start = at
            mode = int.from_bytes(data[at + 24 : at + 28], "big")
            at += 40 + hash_size
            flags = int.from_bytes(data[at : at + 2], "big")
            at += 2
            if flags & 0x4000:
                if version < 3:
                    raise IndexUnreadable("an extended entry in a version 2 index")
                at += 2
            if version == 4:
                strip, at = _varint(data, at)
                if strip > len(previous):
                    raise IndexUnreadable("an entry's name doesn't follow from the one before")
                end = data.index(b"\0", at, end_of_entries)
                name = previous[: len(previous) - strip] + data[at:end]
                at = end + 1
            else:
                end = data.index(b"\0", at, end_of_entries)
                name = data[at:end]
                at = start + ((end - start + 8) & ~7)
            if at > end_of_entries:
                raise IndexUnreadable("an entry runs past the end of the index")
            if stat.S_IFMT(mode) == stat.S_IFDIR:
                raise IndexUnreadable("a sparse index (folders stand for their files)")
            previous = name
            text = name.decode("utf-8", "surrogateescape")
            if not names or names[-1] != text:  # a conflict has one entry per side
                names.append(text)
        while at + 8 <= end_of_entries:
            signature = data[at : at + 4]
            size = int.from_bytes(data[at + 4 : at + 8], "big")
            if signature == b"link":
                raise IndexUnreadable("a split index (part of it is in another file)")
            at += 8 + size
    except ValueError:
        raise IndexUnreadable("an entry's name has no end") from None
    return names


def tracked_files(root: Path) -> Tracked:
    """The files git holds at `root`, from its index. Not a git repo: `is_git` False and no paths."""
    try:
        git_dir = _git_dir(root)
    except IndexUnreadable as exc:
        return Tracked(True, error=str(exc))
    if git_dir is None:
        return Tracked(False)
    index = git_dir / "index"
    if not os.path.lexists(index):
        return Tracked(True)  # a new repo: nothing added yet
    data = _read(index, None)
    if data is None:
        return Tracked(True, error="the index is a link, or can't be read")
    try:
        return Tracked(True, read_index(data, _hash_size(git_dir)))
    except IndexUnreadable as exc:
        return Tracked(True, error=str(exc))


def walk(root: Path) -> tuple[list[str], bool]:
    """The folder's own files, without git: plain files only, no link followed. True when it stopped at MAX_WALK."""
    out: list[str] = []
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in NOT_WALKED and not os.path.islink(os.path.join(folder, d)))
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
            out.append(rel)
            if len(out) >= MAX_WALK:
                return sorted(out), True
    return sorted(out), False


def _read(path: Path, limit: int | None) -> bytes | None:
    """A plain file's bytes (at most `limit`), or None: a link, a FIFO, a folder, a file that can't be read."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return fh.read() if limit is None else fh.read(limit)
    except OSError:
        return None
    finally:
        os.close(fd)


class Folder:
    """The repo being scored: its files (git's, or the folder's own) and their text, each read once."""

    def __init__(self, root: Path):
        self.root = root
        self.tracked = tracked_files(root)
        self.walked_short = False
        if self.tracked.is_git and self.tracked.error is None:
            self.paths = sorted(self.tracked.paths)
        else:
            self.paths, self.walked_short = walk(root)
        self._set = set(self.paths)
        self._text: dict[str, str | None] = {}
        self._safe_dirs: dict[str, bool] = {}

    @property
    def knows_git(self) -> bool:
        """Whether `paths` are exactly the files git holds."""
        return self.tracked.is_git and self.tracked.error is None

    def has(self, rel: str) -> bool:
        return rel in self._set

    def _no_link_above(self, rel: str) -> bool:
        parts = rel.split("/")[:-1]
        for n in range(1, len(parts) + 1):
            key = "/".join(parts[:n])
            if key not in self._safe_dirs:
                try:
                    self._safe_dirs[key] = stat.S_ISDIR(os.lstat(self.root / key).st_mode)
                except OSError:
                    self._safe_dirs[key] = False
            if not self._safe_dirs[key]:
                return False
        return True

    def data(self, rel: str, limit: int = MAX_READ) -> bytes | None:
        if not self._no_link_above(rel):
            return None
        return _read(self.root / rel, limit)

    def text(self, rel: str) -> str | None:
        """The file as text (at most MAX_READ bytes), or None when it isn't a plain file or is binary."""
        if rel not in self._text:
            data = self.data(rel)
            self._text[rel] = None if data is None or b"\0" in data[:8192] else data.decode("utf-8", "replace")
        return self._text[rel]
