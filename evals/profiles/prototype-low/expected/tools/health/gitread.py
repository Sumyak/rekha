"""What health reads from git: a file as a commit has it, where a lost or changed file can be had back from, and
the remotes. Nothing here writes. Written by Rekha; standard library only.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable

from health.repo import Repo

TIMEOUT_S = 30
HISTORY = 200  # commits of one file looked back through for a version to restore
# Nothing is written, not even the index `git status` would refresh; and a commit is read as it was made, not as
# `git replace` shows it.
READ_ONLY = {"GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1"}


def git(repo: Repo, *args: str) -> str | None:
    """What a git command printed, or None when it failed (no repository, no such commit, no git)."""
    done = repo.run(["git", *args], TIMEOUT_S, env=READ_ONLY)
    return done.stdout if done.returncode == 0 else None


def blob(repo: Repo, rev: str, rel: str) -> bytes | None:
    """The file's bytes at `rev`, or None when it isn't there."""
    return blobs(repo, [f"{rev}:{rel}"])[0]


def blobs(repo: Repo, names: list[str]) -> list[bytes | None]:
    """The bytes of each `<commit>:<path>`, by one git for all of them; None for one that isn't there."""
    try:
        done = subprocess.run(
            ["git", "cat-file", "--batch"],
            input="".join(f"{name}\n" for name in names).encode(),
            cwd=repo.root,
            env={**os.environ, **READ_ONLY},
            capture_output=True,
            timeout=TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [None] * len(names)
    out: list[bytes | None] = []
    data, at = done.stdout, 0
    while at < len(data) and len(out) < len(names):
        end = data.index(b"\n", at)
        head = data[at:end].rsplit(b" ", 2)  # `<id> <type> <size>`, or `<name> missing`
        at = end + 1
        if head[-1].isdigit() and len(head) == 3:
            size = int(head[-1])
            out.append(data[at : at + size] if head[1] == b"blob" else None)
            at += size + 1
        else:
            out.append(None)
    return out + [None] * (len(names) - len(out))


def restore(repo: Repo, rel: str, right: Callable[[bytes], bool] = lambda data: True) -> str | None:
    """The command that puts `rel` back from the newest commit whose version is `right`, or None when this
    branch's history has none (so a fix never names a version that isn't there, or is wrong too)."""
    data = blob(repo, "HEAD", rel)
    if data is not None and right(data):
        return f"git checkout HEAD -- {rel}"
    revs = git(repo, "rev-list", f"--max-count={HISTORY}", "HEAD", "--", rel)
    for rev in (revs or "").split():
        data = blob(repo, rev, rel)
        if data is not None and right(data):
            return f"git checkout {rev[:12]} -- {rel}"
        data = blob(repo, f"{rev}^", rel)  # the commit that deleted it has none; its parent has the last one
        if data is not None and right(data):
            return f"git checkout {rev[:12]}^ -- {rel}"
    return None
