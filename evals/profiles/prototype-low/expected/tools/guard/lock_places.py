"""Where a lockfile takes its packages from (R086): an index, a file host, a git repository, a folder.

A hash in a lockfile shows that what is installed is what the lockfile says, and a pull request writes both. So
ci.py refuses a place the base branch's lockfile doesn't use, before anything installs it (`make merge` runs main's
ci.py before any of the pull request's code).

uv.lock is TOML. pnpm-lock.yaml isn't read as YAML (the standard library can't): pnpm writes one form for a package
of its registry, a `resolution:` with nothing but its hash, and every line that isn't of the forms known here counts
as a place of its own. Standard library only."""

from __future__ import annotations

import re
import tomllib
from typing import Any

UV, PNPM = "uv.lock", "pnpm-lock.yaml"
USUAL = {"https://pypi.org/simple", "https://files.pythonhosted.org", "."}  # uv's own index, and the project itself
KEYS = frozenset({"registry", "url", "git", "path", "directory", "editable", "virtual"})
HOST = re.compile(r"(https?://[A-Za-z0-9.-]+(?::[0-9]+)?)/[^\\\s]*")
HOSTS = re.compile(r"https?://[^\s/\\'\",{}]+")
RESOLUTION = re.compile(r"    resolution: \{integrity: sha\d+-[A-Za-z0-9+/=]+(?:, tarball: ([^\s,'\"{}]+))?\}")
NOTE = re.compile(r"    deprecated: (?![&*!{\[])(.+)")  # the maker's own words: any text, on this line or below it
QUOTED = re.compile(r"(?:(?<=[\s\[{])|^)'[^'\\]*'(?=$|[\s:,\]}])")
PLAIN = re.compile(r"[^'\"\\{}\[\]]*(?:[{\[][^'\"\\{}\[\]]*[}\]])?")
ELSEWHERE = re.compile(r"://|<<|(?<![\w-])resolution(?![\w@-])|: *'?(?:link|file|portal):")


def added(name: str, before: bytes | None, after: bytes | None) -> set[str]:
    """The places the lockfile `name` (UV or PNPM) uses after and not before. One that can't be read is one."""
    places = _uv if name == UV else _pnpm
    try:
        now = places((after or b"\xff").decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {"a place that can't be read"}
    try:
        return now - USUAL - places((before or b"").decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return now - USUAL


def _host(url: str) -> str:
    return m.group(1) if (m := HOST.fullmatch(url)) else url


def _uv(text: str) -> set[str]:
    found: set[str] = set()

    def walk(key: str, value: Any) -> None:
        if isinstance(value, dict):
            for inner, item in value.items():
                walk(inner, item)
        elif isinstance(value, list):
            for item in value:
                walk(key, item)
        elif isinstance(value, str) and (key in KEYS or "://" in value):
            found.add(value if key == "registry" else _host(value))

    walk("", tomllib.loads(text))
    return found


def _pnpm(text: str) -> set[str]:
    found: set[str] = set()
    note = False  # inside a `deprecated: |-` text, which ends where the lines stop being deeper than its key
    for line in re.split(r"[\r\n]", text):
        if note and (not line.strip() or line.startswith("     ")):
            continue
        said = NOTE.fullmatch(line)
        note = bool(said and said.group(1)[0] in "|>")
        if said and line.isprintable():
            continue
        if m := RESOLUTION.fullmatch(line):
            found |= {_host(m.group(1))} if m.group(1) else set()
        elif ELSEWHERE.search(line) or not line.isprintable() or not PLAIN.fullmatch(QUOTED.sub("", line)):
            found |= set(HOSTS.findall(line)) or {" ".join(line.split())}
    return found
