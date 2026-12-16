"""What a bot's standing grant covers (R052, R058): whether a file changed only in that one kind of way.

One function per kind, each returning None ("only this moved") or what else changed, in a few words, for
the message, and each wanting the same number of lines before and after (a line added or removed is more):

- action pins (R052, stack.toml [action_pins]): each changed line is a `uses:` line,
  `uses: owner/repo[/path]@<commit> # <version>`, for the same action, now pinned to a full commit; the
  version in its comment may change too (other_change);
- Python versions ([dependency_pins.python]): each changed line is a requirement inside a dependency list of
  pyproject.toml, for the same package, extras and markers, and only its version differs
  (other_python_change);
- npm versions ([dependency_pins.node]): each changed line is a `"name": "version"` pair inside a
  dependencies table of a package.json, same name, only the version differs (other_node_change);
- an image digest ([image_digest]): each changed line is the `image:` line of the named image, same name and
  tag, and only its `@sha256:` digest differs (other_image_change).

A new, renamed or removed package, a new image tag and any other edit are the owner's own decision. The owner's
standing decisions let these through (accept_edit.py records a move, ci.py checks the pull request); both read
the change here, so they agree. Standard library only.
"""

from __future__ import annotations

import hashlib
import re

USES = re.compile(
    r"(?P<lead>[ \t]*(?:-[ \t]+)?uses:[ \t]*)"
    r"(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)"
    r"@(?P<ref>[^\s#]+)"
    r"(?P<comment>(?:[ \t]+#[^\r\n]*)?)"
    r"(?P<end>\r?\n?)"
)
DIGEST = re.compile(r"[0-9a-f]{40}")  # a full commit, as Renovate pins it (pinDigests)


def other_change(before: str, after: str) -> str | None:
    """None when `after` is `before` with only action pins moved: each changed line is a `uses:` line in the
    same place, for the same action, now pinned to a full commit; its version comment may change too.
    Otherwise what else changed, in a few words, for the message."""
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if len(old) != len(new):
        return f"lines were added or removed ({len(old)} lines before, {len(new)} after)"
    for number, (a, b) in enumerate(zip(old, new, strict=True), start=1):
        if a == b:
            continue
        was, now = USES.fullmatch(a), USES.fullmatch(b)
        if was is None or now is None:
            return f"line {number} isn't an action pin: {b.strip()[:80]}"
        if was["lead"] != now["lead"] or was["end"] != now["end"]:
            return f"line {number} changes more than the pin"
        if was["action"] != now["action"]:
            return f"line {number} changes which action runs ({was['action']} to {now['action']})"
        if DIGEST.fullmatch(now["ref"]) is None:
            return f"line {number} pins {now['action']} to `{now['ref'][:60]}`, not a full commit digest"
    return None


# --- Python versions (pyproject.toml) -----------------------------------------------------------------------

TABLE = re.compile(r"[ \t]*\[(?P<name>[A-Za-z0-9_.\"' -]+)\][ \t]*(?:#[^\r\n]*)?\r?\n?")
ARRAY_START = re.compile(r"[ \t]*(?P<key>[A-Za-z0-9_-]+|\"[^\"]+\")[ \t]*=[ \t]*\[[ \t]*(?:#[^\r\n]*)?\r?\n?")
ARRAY_END = re.compile(r"[ \t]*\][ \t]*(?:#[^\r\n]*)?\r?\n?")
REQUIREMENT = re.compile(
    r"(?P<lead>[ \t]*\")"
    r"(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)"
    r"(?P<extras>\[[A-Za-z0-9._, -]*\])?"
    r"(?P<op>[ \t]*(?:===|==|~=|>=|<=|!=|>|<)[ \t]*)"
    r"(?P<version>[A-Za-z0-9][A-Za-z0-9.+!_-]*)"
    r"(?P<marker>[ \t]*;[^\"]*)?"
    r"(?P<end>\",?[ \t]*(?:#[^\r\n]*)?\r?\n?)"
)
FIX_NEW_PACKAGE = (
    "a new, renamed or removed package isn't a version bump: it goes through make add-dep ECO=… NAME=… with "
    "the owner's decision"
)


def _dependency_lines(lines: list[str]) -> set[int]:
    """The indexes of the lines inside a dependency list of pyproject.toml: [project] dependencies, and every
    list in [project.optional-dependencies] and [dependency-groups], written one requirement per line."""
    inside: set[int] = set()
    table, listing = "", False
    for i, line in enumerate(lines):
        if listing:
            if ARRAY_END.fullmatch(line):
                listing = False
            else:
                inside.add(i)
            continue
        if m := TABLE.fullmatch(line):
            table = m["name"].replace(" ", "").replace('"', "").replace("'", "")
            continue
        if m := ARRAY_START.fullmatch(line):
            key = m["key"].strip('"')
            listing = (table == "project" and key == "dependencies") or table in (
                "project.optional-dependencies",
                "dependency-groups",
            )
    return inside


def other_python_change(before: str, after: str) -> str | None:
    """None when `after` is `before` with only the versions of packages already listed moved."""
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if len(old) != len(new):
        return f"lines were added or removed ({len(old)} lines before, {len(new)} after)"
    listed = _dependency_lines(old)
    for number, (a, b) in enumerate(zip(old, new, strict=True), start=1):
        if a == b:
            continue
        was, now = REQUIREMENT.fullmatch(a), REQUIREMENT.fullmatch(b)
        if number - 1 not in listed or was is None or now is None:
            return f"line {number} isn't a package's version in a dependency list: {b.strip()[:80]}"
        if was["name"] != now["name"]:
            return f"line {number} changes which package it names ({was['name']} to {now['name']})"
        for part in ("lead", "extras", "op", "marker", "end"):
            if was[part] != now[part]:
                return f"line {number} changes more than {now['name']}'s version"
    return None


# --- npm versions (package.json) ----------------------------------------------------------------------------

DEPENDENCY_TABLES = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
OBJECT_START = re.compile(r"[ \t]*(?:\"(?P<key>[^\"]*)\"[ \t]*:[ \t]*)?\{[ \t]*\r?\n?")
OBJECT_END = re.compile(r"[ \t]*\}[ \t]*,?[ \t]*\r?\n?")
PAIR = re.compile(
    r"(?P<lead>[ \t]*\")"
    r"(?P<name>(?:@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*)"
    r"(?P<colon>\"[ \t]*:[ \t]*\")"
    r"(?P<range>[~^]?)"
    r"(?P<version>[0-9][A-Za-z0-9.+-]*)"
    r"(?P<end>\",?[ \t]*\r?\n?)"
)


def _table_lines(lines: list[str]) -> set[int]:
    """The indexes of the lines directly inside a top-level dependencies table of a package.json written one
    entry per line (as npm, pnpm and Renovate write it)."""
    inside: set[int] = set()
    keys: list[str] = []
    for i, line in enumerate(lines):
        if m := OBJECT_START.fullmatch(line):
            keys.append(m["key"] or "")
        elif OBJECT_END.fullmatch(line):
            if keys:
                keys.pop()
        elif len(keys) == 2 and keys[0] == "" and keys[1] in DEPENDENCY_TABLES:
            inside.add(i)
    return inside


def other_node_change(before: str, after: str) -> str | None:
    """None when `after` is `before` with only the versions of packages already listed moved."""
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if len(old) != len(new):
        return f"lines were added or removed ({len(old)} lines before, {len(new)} after)"
    listed = _table_lines(old)
    for number, (a, b) in enumerate(zip(old, new, strict=True), start=1):
        if a == b:
            continue
        was, now = PAIR.fullmatch(a), PAIR.fullmatch(b)
        if number - 1 not in listed or was is None or now is None:
            return f"line {number} isn't a package's version in a dependencies table: {b.strip()[:80]}"
        if was["name"] != now["name"]:
            return f"line {number} changes which package it names ({was['name']} to {now['name']})"
        for part in ("lead", "colon", "range", "end"):
            if was[part] != now[part]:
                return f"line {number} changes more than {now['name']}'s version"
    return None


# --- an image digest (docker-compose.yml) -------------------------------------------------------------------

IMAGE = re.compile(
    r"(?P<lead>[ \t]*image:[ \t]*)"
    r"(?P<name>[A-Za-z0-9][A-Za-z0-9._/-]*)"
    r":(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})"
    r"@sha256:(?P<digest>[0-9a-f]{64})"
    r"(?P<end>[ \t]*(?:#[^\r\n]*)?\r?\n?)"
)


def other_image_change(before: str, after: str, image: str) -> str | None:
    """None when `after` is `before` with only the digest of `image` moved, its name and tag unchanged."""
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if len(old) != len(new):
        return f"lines were added or removed ({len(old)} lines before, {len(new)} after)"
    for number, (a, b) in enumerate(zip(old, new, strict=True), start=1):
        if a == b:
            continue
        was, now = IMAGE.fullmatch(a), IMAGE.fullmatch(b)
        if was is None or now is None:
            return f"line {number} isn't the {image} image pinned to a digest: {b.strip()[:80]}"
        if was["name"] != image or now["name"] != image:
            return f"line {number} changes which image runs ({was['name']} to {now['name']})"
        if was["tag"] != now["tag"]:
            return f"line {number} changes the {image} tag ({was['tag']} to {now['tag']}), not only its digest"
        if was["lead"] != now["lead"] or was["end"] != now["end"]:
            return f"line {number} changes more than the {image} digest"
    return None


# --- one place that says what each kind covers ----------------------------------------------------------------


def covers(kind: str, image: str = "") -> str:
    """What a grant of `kind` covers, for a message: "covers only <this>"."""
    if kind == "image_digest":
        return f"the {image.capitalize()} image's digest"
    return {
        "action_pins": "the action pins",
        "python": "versions of the Python packages already listed",
        "node": "versions of the npm packages already listed",
    }[kind]


def noun(kind: str, image: str = "") -> str:
    """The kind in two words: "Renovate's <noun>"."""
    if kind == "image_digest":
        return f"{image.capitalize()} digest"
    return {"action_pins": "action pins", "python": "Python versions", "node": "npm versions"}[kind]


def moved(kind: str, image: str = "") -> str:
    """What moved, for "the change does more than move <this>" (R052's words kept for the action pins)."""
    return "action pins" if kind == "action_pins" else covers(kind, image)


def other_for(kind: str, before: str, after: str, image: str = "") -> str | None:
    """The kind's own function: None when only what a grant of `kind` covers moved."""
    if kind == "action_pins":
        return other_change(before, after)
    if kind == "python":
        return other_python_change(before, after)
    if kind == "node":
        return other_node_change(before, after)
    if kind == "image_digest":
        return other_image_change(before, after, image)
    return f"the guard doesn't know the kind {kind!r}"


def fix_for(kind: str) -> str:
    """What the owner's own route is, for the kinds where a package can be new."""
    return FIX_NEW_PACKAGE if kind in ("python", "node") else ""


# --- the normalised hash (R063): what an owned file's hash is taken over ----------------------------------------
# The manifest's entry for a dependency file or the Compose file names its form (`"hash": "<form>"`), and its
# sha256 is taken over the file with the versions of the packages already listed, or the images' digests, left
# out. A version or digest bump never changes it, so nothing goes stale after Renovate's unattended pull
# request; a new, renamed or removed package, a new image or tag, and any other edit still do. Rekha's render
# (core/rekha) and the guard (ci.py, accept_edit.py) both hash through `digest`, so they agree.

HASH_FORMS = ("python-versions", "npm-versions", "image-digests")
# What stands where a version or a digest was. Neither is a version or a digest any tool takes, so a line
# with its pin taken off (`"django"`, `image: postgres:17.6`) never hashes like a pinned one.
NO_VERSION, NO_DIGEST = "<version>", "<digest>"


def _python_normalised(lines: list[str]) -> list[str]:
    listed = _dependency_lines(lines)
    out = []
    for i, line in enumerate(lines):
        m = REQUIREMENT.fullmatch(line) if i in listed else None
        if m:  # how the version is held (the operator) stays: `==` loosened to `>=` is not a bump
            line = f"{m['lead']}{m['name']}{m['extras'] or ''}{m['op']}{NO_VERSION}{m['marker'] or ''}{m['end']}"
        out.append(line)
    return out


def _node_normalised(lines: list[str]) -> list[str]:
    listed = _table_lines(lines)
    out = []
    for i, line in enumerate(lines):
        m = PAIR.fullmatch(line) if i in listed else None
        out.append(f"{m['lead']}{m['name']}{m['colon']}{m['range']}{NO_VERSION}{m['end']}" if m else line)
    return out


def _image_normalised(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        m = IMAGE.fullmatch(line)
        out.append(f"{m['lead']}{m['name']}:{m['tag']}@sha256:{NO_DIGEST}{m['end']}" if m else line)
    return out


def normalised(form: str, text: str) -> str:
    """`text` in the hash's form: the versions (or digests) out, everything else as it is."""
    lines = text.splitlines(keepends=True)
    if form == "python-versions":
        return "".join(_python_normalised(lines))
    if form == "npm-versions":
        return "".join(_node_normalised(lines))
    if form == "image-digests":
        return "".join(_image_normalised(lines))
    raise ValueError(f"no hash form {form!r} (the forms are {', '.join(HASH_FORMS)})")


def digest(data: bytes, form: str | None = None) -> str:
    """The sha256 the manifest holds for a file: of its bytes, or of its normalised form when it names one."""
    if form:
        data = normalised(form, data.decode("utf-8", errors="surrogateescape")).encode(
            "utf-8", errors="surrogateescape"
        )
    return hashlib.sha256(data).hexdigest()
