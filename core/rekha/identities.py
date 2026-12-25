"""`rekha identities`: write which repository the project lives in, and nothing else (R054, R086).

The block holds the project's repository as `<host>/<owner>/<name>` and is replaced whole. `--from-origin` takes
it from the folder's `origin` remote, reduced to that form: a user or token in the URL is never written or shown.
`make health` reads it to say when `origin` has come to point somewhere else.

One more fact lives beside it: `github_checks: false`, when GitHub's automatic checks don't run there
(`--no-github-checks`). `make merge` then runs them on this computer before it merges. The profile never says
`github_checks: true`.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from rekha.fsutil import atomic_write_text
from rekha.profile import KEY_ORDER, ProfileError, read_json_object, validate_profile

REPO = "repository"
CHECKS = "github_checks"
# The schema's pattern for `identities.repository`: <host>/<owner>/<name>, no scheme, no user, no `.git`.
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
# https://[user[:token]@]host[:port]/owner/name[.git], ssh://[user@]host[:port]/owner/name[.git],
# [user@]host:owner/name[.git]
URL_FORMS = (
    re.compile(r"(?:https?|ssh|git)://(?:[^@/]*@)?(?P<host>[^/:@]+)(?::\d+)?/(?P<owner>[^/]+)/(?P<name>[^/]+?)/?"),
    re.compile(r"(?:[^@/:]+@)?(?P<host>[^/:@]+):(?P<owner>[^/]+)/(?P<name>[^/]+?)/?"),
)
FIX = "Fix: give it as <host>/<owner>/<name>, like github.com/example/shop"


class IdentitiesError(Exception):
    pass


def repository_of(url: str) -> str | None:
    """`<host>/<owner>/<name>` of a git remote URL, or None when it isn't one of GitHub's forms."""
    for form in URL_FORMS:
        m = form.fullmatch(url.strip())
        if m:
            name = m["name"].removesuffix(".git")
            found = f"{m['host'].casefold()}/{m['owner']}/{name}"
            return found if REPOSITORY.fullmatch(found) else None
    return None


def from_origin(folder: Path) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), "remote", "get-url", "origin"], capture_output=True, text=True, timeout=20
    )
    if done.returncode != 0 or not done.stdout.strip():
        raise IdentitiesError(
            f"{folder} has no `origin` remote. Fix: add it (git remote add origin <url>), or pass --repository"
        )
    found = repository_of(done.stdout.strip())
    if found is None:
        raise IdentitiesError(f"origin's URL isn't a <host>/<owner>/<name> repository. {FIX} with --repository")
    return found


def _with_identities(data: dict[str, Any], identities: dict[str, Any]) -> dict[str, Any]:
    """`data` with `identities` replaced where it is, or added at its place in the profile's key order;
    every other key keeps its value and its place."""
    if "identities" in data:
        return {k: (identities if k == "identities" else v) for k, v in data.items()}
    after = KEY_ORDER[KEY_ORDER.index("identities") + 1 :]
    out: dict[str, Any] = {}
    for key, value in data.items():
        if key in after and "identities" not in out:
            out["identities"] = identities
        out[key] = value
    out.setdefault("identities", identities)
    return out


def write(profile: Path, repository: str, *, github_checks: bool = True) -> dict[str, Any]:
    """Set the block in `profile` and write it, only if the whole profile stays valid (the schema refuses a
    repository that isn't `<host>/<owner>/<name>`, naming the field). The checks are named only when they're off."""
    found: dict[str, Any] = {REPO: repository} | ({} if github_checks else {CHECKS: False})
    data = read_json_object(profile, what="profile")
    changed = _with_identities(data, found)
    problems = validate_profile(changed)
    if problems:
        raise ProfileError(problems)
    atomic_write_text(profile, json.dumps(changed, indent=2, ensure_ascii=False) + "\n")
    return found


__all__ = ["REPOSITORY", "IdentitiesError", "from_origin", "repository_of", "write"]
