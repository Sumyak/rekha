"""A package this change adds, whose very first release is younger than 90 days, is refused (R-COOLDOWN): a name nobody
used until lately is how a made-up or lookalike package gets in. The cooldown looks at a release; this at the name.

    problems(root) -> list[Violation]     asks pypi.org and registry.npmjs.org, so it needs the network: the audit
                                          (dep_audit.py) runs it, on each pull request
Only names written in pyproject.toml and the package.json files count, and only those main doesn't have. An exception
for R-COOLDOWN that names the package excuses it. Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import json
import re
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import against_main
import checklib
import exceptions
from report import Violation

RULE, DAYS, TIMEOUT_S = "R-COOLDOWN", 90, 30
NPM_PARTS = ("dependencies", "devDependencies", "optionalDependencies")
OWN = ("workspace:", "file:", "link:")  # this repo's own code


class RegistryError(Exception):
    """A registry gave no answer. The message says which and what to do."""


def names(path: str, data: bytes) -> set[str]:
    """The packages a pyproject.toml or a package.json asks for. A file that doesn't read asks for none."""
    try:
        if path.endswith("pyproject.toml"):
            found = tomllib.loads(data.decode("utf-8"))
            project = found.get("project") or {}
            groups = [project.get("dependencies"), *(project.get("optional-dependencies") or {}).values()]
            groups += (found.get("dependency-groups") or {}).values()
            asked = [str(entry) for group in groups for entry in group or [] if isinstance(entry, str)]
            matched = (re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", entry.strip()) for entry in asked)
            return {re.sub(r"[-_.]+", "-", m.group()).lower() for m in matched if m}
        found = json.loads(data)
        parts = [found.get(part) or {} for part in NPM_PARTS]
        return {name for part in parts for name, asked in part.items() if not str(asked).startswith(OWN)}
    except (ValueError, AttributeError, TypeError):
        return set()


def added(root: Path) -> list[tuple[str, str]]:
    """(file, package) for each package this change adds. A repo with no main yet has only what Rekha pinned."""
    change = against_main.of(root)
    files = [p for p in change.paths if p.rsplit("/", 1)[-1] in ("pyproject.toml", "package.json")]
    out = []
    for path in checklib.checked(files) if change.base else []:
        before = names(path, change.before(path) or b"")
        out += [(path, name) for name in sorted(names(path, change.now(path)) - before)]
    return out


def first_release(path: str, name: str) -> datetime.date | None:
    """The day the package's first release was published; None when the registry doesn't know the name."""
    if path.endswith("pyproject.toml"):
        data = _asked(f"https://pypi.org/pypi/{urllib.parse.quote(name)}/json")
        files = [f for release in (data or {}).get("releases", {}).values() for f in release]
        days = [str(f.get("upload_time_iso_8601"))[:10] for f in files if f.get("upload_time_iso_8601")]
    else:
        data = _asked(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")
        days = [str((data or {}).get("time", {}).get("created"))[:10]] if data else []
    return datetime.date.fromisoformat(min(days)) if days else None


def _asked(url: str) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as answer:
            found = json.load(answer)
            return found if isinstance(found, dict) else None
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        said = f"HTTP {e.code}"
    except (OSError, ValueError) as e:
        said = str(e)
    raise RegistryError(
        f"{url.split('/')[2]} couldn't be asked how old a new package is ({said}). Fix: connect and run it again."
    )


def problems(
    root: Path,
    day: datetime.date | None = None,
    ask: Callable[[str, str], datetime.date | None] = first_release,
) -> list[Violation]:
    day = day or datetime.date.today()
    excused = exceptions.excused(RULE, root, day)
    new = [(path, name) for path, name in added(root) if name not in excused]
    if RULE in checklib.inactive_rules(root) or not new:
        return []
    with ThreadPoolExecutor(8) as pool:
        released = list(pool.map(lambda one: ask(*one), new))
    out = []
    for (path, name), first in zip(new, released, strict=True):
        if first is None:
            what = f"`{name}` is new here, and its registry has no such package"
        elif (day - first).days < DAYS:
            what = f"`{name}` is new here, and its first release is from {first.isoformat()}, under {DAYS} days ago"
        else:
            continue
        fix = "use the package you meant (check its name and its source repository), or one that is in use"
        fix += f"; if it has to be this one, an exception in {exceptions.PATH} with a decision"
        out.append(Violation(RULE, path, None, what, fix))
    return out
