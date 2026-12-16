"""`rekha identities`: write the profile's four identity fields and nothing else (plan 08 T0; SQ18, R054).

The four are the owner's GitHub login and numeric id, the agent account's login, and the project's
repository as `<host>/<owner>/<name>`. The guard-tighten lane (G1) owns the repository's side: the schema's
`identities.repository` and `repository` in tools/guard/config.toml, which push.py checks every push
against. Until that lane is merged here the schema doesn't know `repository`, so this checks it with the
same pattern and checks the rest of the profile without it.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from rekha import CORE
from rekha.fsutil import atomic_write_text
from rekha.profile import KEY_ORDER, Problem, ProfileError, read_json_object, validate_profile

FIELDS = ("owner_github_login", "owner_github_id", "agent_github_login", "repository")
# The same pattern as G1's schema field: <host>/<owner>/<name>, no scheme, no user, no `.git`.
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
REPOSITORY_FIX = "Give it as <host>/<owner>/<name>, like github.com/example/shop."


def _schema_knows_repository() -> bool:
    schema = json.loads((CORE / "profile.schema.json").read_text(encoding="utf-8"))
    return "repository" in schema["properties"]["identities"]["properties"]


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
    """Set the four identity fields in `profile` and write it, only if the whole profile stays valid."""
    if set(identities) != set(FIELDS):
        raise ValueError(f"identities takes exactly {', '.join(FIELDS)}")
    found = {key: identities[key] for key in FIELDS}
    data = read_json_object(profile, what="profile")
    changed = _with_identities(data, found)
    problems: list[Problem] = []
    repository = found["repository"]
    if not isinstance(repository, str) or not REPOSITORY.fullmatch(repository):
        shown = str(repository)[:120]
        problems.append(
            Problem("identities.repository", f"`{shown}` isn't a repository as <host>/<owner>/<name>.", REPOSITORY_FIX)
        )
    checked = changed
    if not _schema_knows_repository():  # G1 not merged yet: check the rest without it
        checked = dict(changed)
        checked["identities"] = {k: v for k, v in found.items() if k != "repository"}
    problems += validate_profile(checked)
    if problems:
        raise ProfileError(problems)
    atomic_write_text(profile, json.dumps(changed, indent=2, ensure_ascii=False) + "\n")
    return found


__all__ = ["FIELDS", "REPOSITORY", "write"]
