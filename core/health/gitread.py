"""What health reads from git: a file as a commit has it, where a lost or changed file can be had back from, and
the remotes. Nothing here writes. Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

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


# --- the manifest, through the branch's history ----------------------------------------------------------------------

MANIFEST, PROFILE = ".rekha/manifest.json", ".rekha/profile.json"


@dataclass(frozen=True)
class State:
    """The manifest and the profile at one commit (`rev`), or in the working folder (rev None)."""

    rev: str | None
    files: dict[str, dict[str, Any]]
    profile: dict[str, Any]
    profile_sha256: str | None  # of the profile the last render read, as the manifest says


def manifest_states(repo: Repo) -> list[State]:
    """The manifest as each commit of this branch left it (the first parent's line), oldest first, then as it is
    now. Every commit is read, however many: a window would take its oldest commit's word for what Rekha wrote.
    Commits whose manifest doesn't read are left out."""
    log = git(repo, "log", "--first-parent", "--format=%H", "--", MANIFEST, PROFILE)
    revs: list[str | None] = [*reversed((log or "").split())]
    data = blobs(repo, [f"{rev}:{rel}" for rev in revs for rel in (MANIFEST, PROFILE)])
    data += [(repo.root / MANIFEST).read_bytes(), (repo.root / PROFILE).read_bytes()]
    out: list[State] = []
    for n, rev in enumerate([*revs, None]):
        manifest, profile = _object(data[2 * n]), _object(data[2 * n + 1])
        files = manifest.get("files")
        if isinstance(files, dict):
            entries = {k: v for k, v in files.items() if isinstance(v, dict)}
            out.append(State(rev, entries, profile, manifest.get("profile_sha256")))
    return out


def shallow(repo: Repo) -> bool:
    """Whether this clone has only the newest part of the history (`git clone --depth`)."""
    return (git(repo, "rev-parse", "--is-shallow-repository") or "").strip() == "true"


def _object(data: bytes | None) -> dict[str, Any]:
    try:
        found = json.loads(data or b"{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def same_everywhere(rel: str) -> bool:
    """Rekha's own programs, the verify steps and the git hooks: the same bytes whatever the answers are, so only
    another version of Rekha, or of a tool it pins, writes them anew (a Rekha test keeps this true)."""
    if rel.startswith("backend/tests/rules/planted/"):
        return False
    return rel in ("tools/verify_steps.toml", ".pre-commit-config.yaml") or rel.endswith((".py", ".sh"))


def _answers(state: State) -> str:
    """What a render reads that the owner decides: the profile as it was last rendered, and the parts of it that
    `make rules` and `make rule-activate` write from. Its spacing is no part of it."""
    parts = [state.profile.get(k) for k in ("nevers", "activated", "modules")]
    return json.dumps([state.profile_sha256 or state.profile, *parts], sort_keys=True)


def _versions(state: State) -> str:
    return json.dumps([state.profile.get("rekha_version"), state.profile.get("versions")], sort_keys=True)


def undecided_changes(
    states: list[State], apart: tuple[str, ...] = (), gone: Callable[[str], bool] = lambda rel: False
) -> dict[str, State]:
    """Each owned file whose entry now differs from what Rekha or a decision last wrote there, with the last state
    that held the right entry. Only three things write the manifest: a render and `make rule-activate`, which
    follow a change to the profile, and accept_edit.py, which names a decision. Anything else was typed in. A
    changed profile explains the files that follow the answers; `same_everywhere` ones need a new version too. It
    explains one rewrite: the next needs a change of its own (`apart`, which `make rules` writes, uses none up). A
    render may leave a file out when it has deleted it too (`gone`)."""
    right: dict[str, tuple[dict[str, Any], State]] = {}
    answers = versions = ""
    for n, state in enumerate(states):
        first = n == 0
        rendered = first or _answers(state) != answers
        renewed = rendered and (first or _versions(state) != versions)
        wrote = first

        def may(rel: str, rendered: bool = rendered, renewed: bool = renewed) -> bool:
            return renewed if same_everywhere(rel) else rendered

        for rel, entry in state.files.items():
            if rel in right and _same(entry, right[rel][0]):
                right[rel] = (right[rel][0], state)  # still right here: the newest commit to take it back from
            elif entry.get("kind") == "owned" and (rel not in right or entry.get("decision") or may(rel)):
                wrote = wrote or (rel not in apart and not entry.get("decision"))
                right[rel] = (entry, state)
        for rel in [r for r in right if r not in state.files and (may(r) or rendered and gone(r))]:
            del right[rel]
            wrote = True
        if wrote:
            answers, versions = _answers(state), _versions(state)
    now = states[-1].files if states else {}
    return {rel: state for rel, (entry, state) in right.items() if not _same(now.get(rel, {}), entry)}


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return all(a.get(k) == b.get(k) for k in ("kind", "sha256", "mode", "hash"))
