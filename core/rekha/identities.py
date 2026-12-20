"""`rekha identities`: write the profile's identity fields and nothing else (plan 08 T0; SQ18, R054).

The four are the owner's GitHub login and numeric id, the agent account's login, and the project's
repository as `<host>/<owner>/<name>`. All four are given every time and the block is replaced whole.
The guard reads them from there: push.py pushes only to `identities.repository` (rendered to
tools/guard/config.toml as `repository` on the next `rekha render`), protect.py and make agent read the
owner's and the agent's logins, the approvals check the owner's id. `--from-origin` takes the repository
from the folder's `origin` remote, reduced to `<host>/<owner>/<name>`: a user or token in the URL is never
written or shown.

One more fact about the repository lives beside them (R086): `github_checks: false`, when GitHub's automatic
checks don't run there (`--no-github-checks`). `make merge` then checks and merges, on the owner's typed yes or,
where the owner chose that agents merge, without one; no approval is given on GitHub, so the agent's own account
may be left out, there and nowhere else. The profile never says `github_checks: true`: without the flag it is
written exactly as before.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from rekha.fsutil import atomic_write_text
from rekha.profile import KEY_ORDER, ProfileError, read_json_object, validate_profile

FIELDS = ("owner_github_login", "owner_github_id", "agent_github_login", "repository")
AGENT = "agent_github_login"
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


def write(profile: Path, identities: dict[str, Any]) -> dict[str, Any]:
    """Set the identity fields in `profile` and write it, only if the whole profile stays valid (the schema
    refuses a repository that isn't `<host>/<owner>/<name>`, naming the field). `github_checks` is only ever
    False, and only then may the agent's login be left out (R086)."""
    off = identities.get(CHECKS) is False
    wanted = {*FIELDS, CHECKS} - ({AGENT} - set(identities)) if off else set(FIELDS)
    if set(identities) != wanted:
        raise ValueError(f"identities takes exactly {', '.join(FIELDS)} (and {CHECKS}: False, R086)")
    found = {key: identities[key] for key in (*FIELDS, CHECKS) if key in identities}
    data = read_json_object(profile, what="profile")
    changed = _with_identities(data, found)
    problems = validate_profile(changed)
    if problems:
        raise ProfileError(problems)
    atomic_write_text(profile, json.dumps(changed, indent=2, ensure_ascii=False) + "\n")
    return found


__all__ = ["FIELDS", "REPOSITORY", "IdentitiesError", "from_origin", "repository_of", "write"]
