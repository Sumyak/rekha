"""What health reads from git: a file as a commit has it, where a lost or changed file can be had back from, and
the remotes. Nothing here writes. Written by Rekha; standard library only.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from health.repo import Repo

TIMEOUT_S = 30
HISTORY = 200  # commits of one file looked back through


def git(repo: Repo, *args: str) -> str | None:
    """What a git command printed, or None when it failed (no repository, no such commit, no git)."""
    done = repo.run(["git", *args], TIMEOUT_S)
    return done.stdout if done.returncode == 0 else None


def blob(repo: Repo, rev: str, rel: str) -> bytes | None:
    """The file's bytes at `rev`, or None when it isn't there."""
    try:
        done = subprocess.run(
            ["git", "cat-file", "blob", f"{rev}:{rel}"], cwd=repo.root, capture_output=True, timeout=TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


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
