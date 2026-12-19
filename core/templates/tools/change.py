"""The current change, as git sees it: every path that differs from where the branch left main, with what was
removed and renamed, and a fingerprint of the change's content (plan 08 T5).

    changes(root) -> list[Change(status, path, old_path)]
    fingerprint(root, changes) -> "sha256:<hex>"
    base(root) -> Base(sha, label, problem)    the merge base with origin/main; with no origin/main (a repo without
                                               GitHub) the merge base with the local main, or HEAD on main itself
                                               and when there is no main at all. `problem` says when git can't find
                                               where the branch left main (a shallow clone, no main), so only
                                               uncommitted work is seen

Everything that differs from that base is a change: committed, staged, unstaged and
untracked (ignored files aside). Deleted and renamed paths are kept, so a removed public function can still be
looked up in the old version. The fingerprint hashes each changed path with its status, its old path and the
content on disk now (or "deleted"), so an edit made after a report, with the same HEAD, gives a new value.
`make context CHANGED=1` binds its report to the three values. Written by Rekha; standard library only.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import NamedTuple

OWN_LOGS = ".rekha/logs/"  # git-ignored, and where the report itself is written: never part of the change


class Change(NamedTuple):
    status: str  # A added, M modified, D deleted, R renamed (old_path is set), T type changed
    path: str
    old_path: str | None = None


class Base(NamedTuple):
    sha: str  # "" when there is no commit to compare with
    # "origin/main", "main, no origin/main", "HEAD (no origin/main)", "HEAD (no commit shared with origin/main)" (or
    # "with main") or "nothing committed"
    label: str
    problem: str = ""  # why the committed part of the change can't be seen, with the fix; "" when it can


def _git(root: Path, *args: str) -> bytes | None:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def is_repo(root: Path) -> bool:
    return _git(root, "rev-parse", "--is-inside-work-tree") is not None


def head(root: Path) -> str:
    out = _git(root, "rev-parse", "-q", "--verify", "HEAD^{commit}")
    return out.decode().strip() if out else ""


def branch(root: Path) -> str:
    out = _git(root, "symbolic-ref", "-q", "--short", "HEAD")
    return out.decode().strip() if out else "detached"


def base(root: Path) -> Base:
    """Where the change starts: the merge base with origin/main, else with the local main (a repo without GitHub
    has no origin/main, and its branch's commits are the change all the same), else HEAD, else nothing. On the
    local main itself there is no branch to compare, so it is HEAD. With no main at all (a clone of one branch), or
    one that shares no commit with the branch (a shallow clone, or another history), it is HEAD too, and `problem`
    says that the branch's own commits aren't counted: "nothing changed" would be a guess."""
    now = head(root)
    if not now:
        return Base("", "nothing committed")

    def there(ref: str) -> bool:
        return _git(root, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}") is not None

    if there("refs/remotes/origin/main"):
        ref, main, label = "refs/remotes/origin/main", "origin/main", "origin/main"
    elif not there("refs/heads/main"):
        return Base(
            now,
            "HEAD (no origin/main)",
            "Only uncommitted changes can be seen: there is no main here to compare with. The branch's own commits "
            "aren't counted. Fix: git fetch origin main:refs/remotes/origin/main (or, without GitHub, git branch main "
            "<the commit the branch was cut from>), then run this again.",
        )
    elif branch(root) != "main":
        ref, main, label = "refs/heads/main", "main", "main, no origin/main"
    else:
        return Base(now, "HEAD (no origin/main)")
    out = _git(root, "merge-base", ref, "HEAD")
    if out and out.strip():
        return Base(out.decode().strip(), label)
    if (_git(root, "rev-parse", "--is-shallow-repository") or b"").strip() == b"true":
        why = f"this clone is shallow, so git can't find where the branch left {main}"
        fix = "git fetch --unshallow origin"
    else:
        why = f"git finds no commit this branch shares with {main}"
        fix = ("git fetch origin, and " if main == "origin/main" else "") + "check the branch was cut from main"
    return Base(
        now,
        f"HEAD (no commit shared with {main})",
        f"Only uncommitted changes can be seen: {why}. The branch's own commits aren't counted. "
        f"Fix: {fix}, then run this again.",
    )


def changes(root: Path, since: Base | None = None) -> list[Change]:
    """Every path that differs from the base, in the working tree as it is now, sorted by path."""
    root = Path(root)
    if not is_repo(root):
        return []
    since = since or base(root)
    found: dict[str, Change] = {}
    if since.sha:
        out = _git(root, "diff", "--name-status", "-M", "-z", "--no-ext-diff", since.sha) or b""
        fields = out.decode("utf-8", errors="surrogateescape").split("\0")
        i = 0
        while i < len(fields) and fields[i]:
            status = fields[i][0]
            if status in "RC":
                old, new = fields[i + 1], fields[i + 2]
                found[new] = Change("R", new, old) if status == "R" else Change("A", new)
                i += 3
            else:
                found[fields[i + 1]] = Change(status, fields[i + 1])
                i += 2
    else:  # nothing committed: every tracked file is new
        out = _git(root, "ls-files", "-z") or b""
        for path in out.decode("utf-8", errors="surrogateescape").split("\0"):
            if path:
                found[path] = Change("A", path)
    out = _git(root, "ls-files", "--others", "--exclude-standard", "-z") or b""
    for path in out.decode("utf-8", errors="surrogateescape").split("\0"):
        if path:
            found[path] = Change("A", path)
    return sorted((c for c in found.values() if not c.path.startswith(OWN_LOGS)), key=lambda c: c.path)


def content_hash(root: Path, change: Change) -> str:
    """The SHA-256 of the file as it is on disk now, or "deleted"."""
    path = Path(root) / change.path
    if change.status == "D" or not path.exists():
        return "deleted"
    if path.is_symlink():
        return "link:" + hashlib.sha256(str(path.readlink()).encode()).hexdigest()
    if path.is_dir():  # a submodule or a nested repository
        return "folder"
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:  # a file this user can't read: it is still a change, with no content to hash
        return "unreadable"


def entries(root: Path, found: list[Change]) -> list[str]:
    """One line per changed path, as the fingerprint hashes it: status, path, old path, content hash."""
    return [f"{c.status}\t{c.path}\t{c.old_path or ''}\t{content_hash(root, c)}" for c in found]


def fingerprint(root: Path, found: list[Change] | None = None) -> str:
    """`sha256:<hex>` over every changed path, in order, with its status, old path and content now."""
    found = changes(root) if found is None else found
    digest = hashlib.sha256()
    for line in entries(root, found):
        digest.update(line.encode("utf-8", errors="surrogateescape") + b"\n")
    return f"sha256:{digest.hexdigest()}"


def old_text(root: Path, sha: str, path: str) -> str | None:
    """The file at `path` as it was at `sha`, or None when it wasn't there."""
    if not sha:
        return None
    out = _git(root, "show", f"{sha}:{path}")
    return out.decode("utf-8", errors="replace") if out is not None else None


def lines_changed(root: Path, since: Base, found: list[Change], skip: set[str]) -> int:
    """Lines added and removed since the base, untracked files counted whole, the paths in `skip` left out."""
    total = 0
    tracked: set[str] = set()
    if since.sha:
        out = _git(root, "diff", "--numstat", "-M", "-z", "--no-ext-diff", since.sha) or b""
        fields = out.decode("utf-8", errors="surrogateescape").split("\0")
        i = 0
        while i < len(fields) and fields[i]:
            added, removed, path = (fields[i].split("\t") + ["", "", ""])[:3]
            if not path:  # a rename: the two paths follow
                path = fields[i + 2]
                i += 3
            else:
                i += 1
            tracked.add(path)
            if path not in skip and added.isdigit() and removed.isdigit():
                total += int(added) + int(removed)
    for change in found:
        if change.path in tracked or change.path in skip or change.status == "D":
            continue
        try:
            total += len((Path(root) / change.path).read_bytes().splitlines())
        except OSError:
            continue
    return total
