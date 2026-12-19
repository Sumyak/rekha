"""What health reads from git: a file as a commit has it, where a lost or changed file can be had back from, and
the remotes. Nothing here writes. Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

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


# --- the manifest, through the branch's history ----------------------------------------------------------------------

MANIFEST, PROFILE = ".rekha/manifest.json", ".rekha/profile.json"


@dataclass(frozen=True)
class State:
    """The manifest's files and the profile's bytes at one commit (`rev`), or in the working folder (rev None)."""

    rev: str | None
    files: dict[str, dict[str, Any]]
    profile: bytes | None


def manifest_states(repo: Repo) -> list[State]:
    """The manifest as each commit of this branch left it (the first parent's line), oldest first, then as it is
    now. Commits whose manifest doesn't read are left out."""
    out: list[State] = []
    log = git(repo, "log", "--first-parent", f"--max-count={HISTORY}", "--format=%H", "--", MANIFEST, PROFILE)
    for rev in reversed((log or "").split()):
        files = _files(blob(repo, rev, MANIFEST))
        if files is not None:
            out.append(State(rev, files, blob(repo, rev, PROFILE)))
    now = _files((repo.root / MANIFEST).read_bytes())
    if now is not None:
        out.append(State(None, now, (repo.root / PROFILE).read_bytes()))
    return out


def _files(data: bytes | None) -> dict[str, dict[str, Any]] | None:
    try:
        files = json.loads(data or b"null")["files"]
    except (ValueError, TypeError, KeyError):
        return None
    return {k: v for k, v in files.items() if isinstance(v, dict)} if isinstance(files, dict) else None


def undecided_changes(states: list[State], skip: tuple[str, ...] = ()) -> dict[str, State]:
    """Each owned file whose entry now differs from what Rekha or a decision last wrote there, with the last state
    that held the right entry. Only three things write the manifest: a render and `make rule-activate`, which
    change the profile with it, and accept_edit.py, which names a decision. Anything else was typed in."""
    right: dict[str, tuple[dict[str, Any], State]] = {}
    before: State | None = None
    for state in states:
        rewritten = before is None or before.profile != state.profile
        for rel, entry in state.files.items():
            if entry.get("kind") == "owned" and (rewritten or rel not in right or entry.get("decision")):
                right[rel] = (entry, state)
            elif rel in right and _same(entry, right[rel][0]):
                right[rel] = (right[rel][0], state)  # still right here: the newest commit to take it back from
        if rewritten and before is not None:  # a render may leave a file out
            right = {rel: got for rel, got in right.items() if rel in state.files}
        before = state
    now = states[-1].files if states else {}
    return {
        rel: state for rel, (entry, state) in right.items() if rel not in skip and not _same(now.get(rel, {}), entry)
    }


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(a.get(k) == b.get(k) for k in ("kind", "sha256", "mode", "hash"))
