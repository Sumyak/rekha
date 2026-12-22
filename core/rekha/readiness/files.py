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

import bisect
import os
import re
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

MAX_READ = 1024 * 1024  # bytes read from one file
# A hostile index can't make the reader slow or big: past these it is "couldn't be checked".
MAX_INDEX = 256 * 1024 * 1024  # bytes of .git/index
MAX_ENTRIES = 2_000_000
MAX_NAME = 4096  # bytes in one path (git's own PATH_MAX is the same)
MAX_NAMES = 256 * 1024 * 1024  # bytes in all paths together (a version 4 index can repeat a long prefix)
MAX_VARINT = 10  # bytes in one of version 4's numbers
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
    skipped: int = 0  # entries whose path would leave the repo (git never writes one), never read


# Characters macOS's file system leaves out of a name, so `.g\u200cit` is `.git` there (the list git's
# is_hfs_dotgit skips: joiners, direction marks, the byte-order mark).
HFS_IGNORED = dict.fromkeys([0x200C, 0x200D, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x206A, 0x2070), 0xFEFF])
NTFS_SHORT = re.compile(r"git~\d+")  # a Windows short name such as `GIT~1` may be `.git` itself


def is_dot_git(part: str) -> bool:
    """Whether one part of a path is `.git` as git, Windows or macOS may read it: in any case; with dots or spaces
    after it, or a `:stream` (`.git::$INDEX_ALLOCATION`), as Windows reads it; with characters macOS leaves out;
    or a Windows short name `git~N`."""
    name = part.translate(HFS_IGNORED).casefold().split(":", 1)[0]
    return name.rstrip(". ") == ".git" or NTFS_SHORT.fullmatch(name) is not None


def safe_path(rel: str) -> bool:
    """Whether a path from the index stays inside the repo and out of `.git`: not empty, not absolute, no NUL, no
    empty, `.` or `..` part, and no part that is_dot_git. That is what git's verify_path asks, with its Windows and
    macOS forms on everywhere (a stricter reader than git is safe: it only skips a path). A backslash is a folder's
    end on Windows, so there it counts as one too. Not covered: other Unicode forms neither file system folds
    (a full-width g, U+FF47; a dotless i, U+0131), which are other names on disk too."""
    if not rel or rel.startswith("/") or "\0" in rel or (os.sep == "\\" and "\\" in rel):
        return False
    return all(part not in ("", ".", "..") and not is_dot_git(part) for part in rel.split("/"))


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


OBJECT_FORMAT = re.compile(rb"[ \t]*objectformat[ \t]*=[ \t]*sha256[ \t]*", re.IGNORECASE)


def _hash_size(git_dir: Path) -> int:
    config = _read(_common_dir(git_dir) / "config", MAX_READ) or b""
    # Line by line: one pattern over the whole file, with `^\s*`, takes time that grows with the square of its lines.
    if any(OBJECT_FORMAT.fullmatch(line) for line in config.splitlines()):
        return 32
    return 20


def _varint(data: bytes, at: int, end: int) -> tuple[int, int]:
    """git's offset number (varint.c): each byte past the first adds one before the shift. At most MAX_VARINT bytes."""
    value = 0
    for n in range(MAX_VARINT):
        if at >= end:
            break
        c = data[at]
        at += 1
        value = (c & 0x7F) if n == 0 else ((value + 1) << 7) | (c & 0x7F)
        if not c & 0x80:
            return value, at
    raise IndexUnreadable("a number in the index never ends")


def read_index(data: bytes, hash_size: int = 20) -> list[str]:
    """The paths in a git index (Documentation/gitformat-index), in the index's order, each once. Anything it can't
    take whole, or that passes a limit above, is IndexUnreadable: never another exception, never a slow read."""
    try:
        return _read_index(data, hash_size)
    except (ValueError, IndexError, OverflowError, MemoryError):
        raise IndexUnreadable("an entry runs past the end of the index") from None


def _read_index(data: bytes, hash_size: int) -> list[str]:
    if len(data) < 12 + hash_size or data[:4] != b"DIRC":
        raise IndexUnreadable("the index doesn't start as git writes one")
    version = int.from_bytes(data[4:8], "big")
    count = int.from_bytes(data[8:12], "big")
    if version not in (2, 3, 4):
        raise IndexUnreadable(f"index version {version} is one this reader doesn't know")
    end_of_entries = len(data) - hash_size
    fixed = 40 + hash_size + 2  # times, ids, mode, sizes, the object's hash, the flags
    if count > MAX_ENTRIES or count * (fixed + 1) > end_of_entries:
        raise IndexUnreadable("the index says it holds more entries than it can")
    at, previous, names, total = 12, b"", list[str](), 0
    for _ in range(count):
        start = at
        if at + fixed > end_of_entries:
            raise IndexUnreadable("an entry runs past the end of the index")
        mode = int.from_bytes(data[at + 24 : at + 28], "big")
        at += fixed
        flags = int.from_bytes(data[at - 2 : at], "big")
        if flags & 0x4000:
            if version < 3:
                raise IndexUnreadable("an extended entry in a version 2 index")
            at += 2
        if version == 4:
            strip, at = _varint(data, at, end_of_entries)
            if strip > len(previous):
                raise IndexUnreadable("an entry's name doesn't follow from the one before")
            end = data.find(b"\0", at, min(end_of_entries, at + MAX_NAME + 1))
            if end < 0:
                raise IndexUnreadable("an entry's name has no end, or is longer than a path can be")
            name = previous[: len(previous) - strip] + data[at:end]
            at = end + 1
        else:
            end = data.find(b"\0", at, min(end_of_entries, at + MAX_NAME + 1))
            if end < 0:
                raise IndexUnreadable("an entry's name has no end, or is longer than a path can be")
            name = data[at:end]
            at = start + ((end - start + 8) & ~7)
        total += len(name)
        if len(name) > MAX_NAME or total > MAX_NAMES:
            raise IndexUnreadable("the index's names are longer than paths can be")
        if at > end_of_entries:
            raise IndexUnreadable("an entry runs past the end of the index")
        if stat.S_IFMT(mode) == stat.S_IFDIR:
            raise IndexUnreadable("a sparse index (folders stand for their files)")
        previous = name
        text = name.decode("utf-8", "surrogateescape")
        if not names or names[-1] != text:  # a conflict has one entry per side
            names.append(text)
    while at < end_of_entries:
        if at + 8 > end_of_entries:
            raise IndexUnreadable("an extension runs past the end of the index")
        signature = data[at : at + 4]
        size = int.from_bytes(data[at + 4 : at + 8], "big")
        if at + 8 + size > end_of_entries:
            raise IndexUnreadable("an extension runs past the end of the index")
        if signature == b"link":
            raise IndexUnreadable("a split index (part of it is in another file)")
        if signature == b"sdir":
            raise IndexUnreadable("a sparse index (folders stand for their files)")
        at += 8 + size
    return names


def tracked_files(root: Path) -> Tracked:
    """The files git holds at `root`, from its index. Not a git repo: `is_git` False and no paths."""
    try:
        git_dir = _git_dir(root)
    except IndexUnreadable as exc:
        return Tracked(True, error=str(exc))
    if git_dir is None:
        return Tracked(False)
    if not os.path.isdir(git_dir):
        return Tracked(True, error="`.git` names a folder that isn't there")
    index = git_dir / "index"
    if not os.path.lexists(index):
        return Tracked(True)  # a new repo: nothing added yet
    data = _read(index, MAX_INDEX + 1)
    if data is None:
        return Tracked(True, error="the index is a link, or can't be read")
    if len(data) > MAX_INDEX:
        return Tracked(True, error=f"the index is too big to read here (over {MAX_INDEX // 2**20} MiB)")
    try:
        names = read_index(data, _hash_size(git_dir))
    except IndexUnreadable as exc:
        return Tracked(True, error=str(exc))
    kept = [n for n in names if safe_path(n)]
    return Tracked(True, kept, skipped=len(names) - len(kept))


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
    """A plain file's bytes (at most `limit`), or None: a link, a FIFO, a device, a folder, a file that can't be read.
    Its kind is asked before it is opened (opening a device or a FIFO can wait or do something), and again after."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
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
        self.notes: list[str] = []  # lines for the top of the report (a scan cut short)
        self.deadline: float | None = None  # time.monotonic() past which the score stops reading

    def out_of_time(self) -> bool:
        return self.deadline is not None and time.monotonic() >= self.deadline

    @property
    def knows_git(self) -> bool:
        """Whether `paths` are exactly the files git holds."""
        return self.tracked.is_git and self.tracked.error is None

    def has(self, rel: str) -> bool:
        return rel in self._set

    def starting(self, prefix: str) -> Iterator[str]:
        """The paths that start with `prefix`, found by halving (`paths` is sorted), not by reading every one."""
        at = bisect.bisect_left(self.paths, prefix)
        while at < len(self.paths) and self.paths[at].startswith(prefix):
            yield self.paths[at]
            at += 1

    def has_folder(self, rel: str) -> bool:
        """Whether a path is a folder of the repo: some file is under it."""
        return next(self.starting(rel.rstrip("/") + "/"), None) is not None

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
        """A file's first `limit` bytes; None for a path that would leave the repo, or pass through a link."""
        if not safe_path(rel) or not self._no_link_above(rel):
            return None
        return _read(self.root / rel, limit)

    def text(self, rel: str) -> str | None:
        """The file as text (its first MAX_READ bytes), kept for the next check, or None when it isn't a plain file
        or is binary."""
        if rel not in self._text:
            self._text[rel] = as_text(self.data(rel))
        return self._text[rel]

    def cached(self) -> int:
        """How many files' text is kept (the secret scan keeps none)."""
        return len(self._text)


def as_text(data: bytes | None) -> str | None:
    return None if data is None or b"\0" in data[:8192] else data.decode("utf-8", "replace")
