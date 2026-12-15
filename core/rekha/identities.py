"""`rekha identities`: write the project's repository and GitHub identities into .rekha/profile.json (R054).

The guard reads them from there: push.py pushes only to `identities.repository` (rendered to
tools/guard/config.toml as `repository` on the next `rekha render`), protect.py and make agent read the
owner's and the agent's logins. `--from-origin` takes the repository from the folder's `origin` remote,
reduced to `<host>/<owner>/<name>`: a user or token in the URL is never written or shown.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from rekha.fsutil import atomic_write_text
from rekha.profile import ProfileError, read_json_object, validate_profile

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


def write(profile: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """Set `changes` in the profile's identities, keep the rest, and write it only if it stays valid."""
    repository = changes.get("repository")
    if repository is not None and not REPOSITORY.fullmatch(repository):
        raise IdentitiesError(f"`{repository[:120]}` isn't a repository as <host>/<owner>/<name>. {FIX}")
    data = read_json_object(profile, what="profile")
    found = dict(data.get("identities") or {})
    found.update(changes)
    data["identities"] = found
    problems = validate_profile(data)
    if problems:
        raise ProfileError(problems)
    atomic_write_text(profile, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return found


__all__ = ["IdentitiesError", "from_origin", "repository_of", "write"]
