#!/usr/bin/env python3
"""Add a package after checking it is real and established (R-DEPS):

    python tools/guard/wrappers/add_dep.py <pypi|npm> <name> [--decision NNNN]
    make add-dep ECO=pypi NAME=<name> [DECISION=NNNN]

The only guard file that uses the network, and only over HTTPS to the hosts in
tools/guard/config.toml [dep] hosts (redirects too). It checks that:
- the name exists on the registry: an unknown name is refused at every level, even with a grant (a
  made-up name is how an invented package gets installed);
- its first release is at least [dep] min_age_days old;
- it had at least [dep] min_downloads downloads last month;
- OSV lists no advisory for the version it would add.

The version it adds is the newest stable release at least [dep] cooldown_days old (R-COOLDOWN), no
newer than the registry's latest: uv's exclude-newer and pnpm's minimumReleaseAge would refuse a newer
one, and the checks must be about the version that is installed. None that old: it refuses.

A package failing a check, or one whose check couldn't be done, is doubtful. By [dep] gate:
- `warn` (Low): warns and adds;
- `block` (Medium): refuses, unless the owner granted it (--decision);
- `ask` (High): a person approves every new package, so --decision is needed even for a good one.

Then it runs the stack's locked add at exactly that version (stack.toml [dep.add], with {name} and
{version}), which updates the lockfile. Every use is logged (section 07).
"""

from __future__ import annotations

import http.client
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

from datetime import UTC, date, datetime, timedelta  # noqa: E402 - UTC is 3.11's own, so after the check above

from guard.config import Config  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    FIX_GRANT,
    Parser,
    Runner,
    Use,
    call,
    config,
    refuse,
    require_decision,
    shorten,
)

TIMEOUT_S = 15.0  # one request
BUDGET_S = 60.0  # all the lookups together
ADD_TIMEOUT_S = 900
MAX_BYTES = 64 * 1024 * 1024
ECOSYSTEMS = {"pypi": "PyPI", "npm": "npm"}
NAMES = {
    "pypi": re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?"),
    "npm": re.compile(r"(?:@[a-z0-9][a-z0-9._~-]{0,100}/)?[a-z0-9][a-z0-9._~-]{0,150}"),
}
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+!_-]{0,63}")
STABLE = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,5}")  # no pre-release, dev, post or local part
FIX_NAME = "pass the package's name only, exactly as the registry lists it (no version, path or URL)"
FIX_DOUBT = "pick an established package that does the job, or ask the owner and pass --decision NNNN with their grant"

Opener = Callable[[str, bytes | None], tuple[int, bytes]]

PARSER = Parser("add_dep.py", "Check a package on its registry and OSV, then add it with the locked add.")
PARSER.add_argument("ecosystem", choices=sorted(ECOSYSTEMS), help="where the package comes from")
PARSER.add_argument("name", help="the package's name")
PARSER.add_argument("--decision", help="the owner's grant (needed at High, or for a doubtful package at Medium)")


class NotAllowed(Exception):
    """A URL outside the allowlist: not HTTPS, or a host not in [dep] hosts."""


def check_url(url: str, hosts: Sequence[str]) -> None:
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise NotAllowed(f"{shorten(url)} isn't a URL add_dep may open") from None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or port not in (None, 443) or parts.username or parts.password:
        raise NotAllowed(f"{shorten(url)} isn't plain HTTPS")
    if host not in {h.lower() for h in hosts}:
        raise NotAllowed(f"{host or shorten(url)} isn't in tools/guard/config.toml [dep] hosts")


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an allowed host."""

    def __init__(self, hosts: Sequence[str]):
        super().__init__()
        self.hosts = hosts

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        check_url(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_opener(hosts: Sequence[str], deadline: float) -> Opener:
    opener = urllib.request.build_opener(_Redirects(hosts))

    def open_url(url: str, body: bytes | None) -> tuple[int, bytes]:
        headers = {"Accept": "application/json", "User-Agent": "rekha-add-dep"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=body, headers=headers, method="GET" if body is None else "POST")
        timeout = max(1.0, min(TIMEOUT_S, deadline - time.monotonic()))
        try:
            with opener.open(request, timeout=timeout) as response:
                return response.status, response.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            return e.code, b""

    return open_url


@dataclass
class Lookup:
    """Every request add_dep makes: allowlisted first, then within the time budget."""

    opener: Opener
    hosts: Sequence[str]
    deadline: float

    def get(self, url: str, body: bytes | None = None) -> tuple[int, Any]:
        check_url(url, self.hosts)
        if time.monotonic() > self.deadline:
            raise TimeoutError(f"the {BUDGET_S:g} s budget for lookups ran out")
        status, raw = self.opener(url, body)
        if len(raw) > MAX_BYTES:
            raise ValueError("the answer was too big")
        try:
            return status, json.loads(raw) if raw else None
        except (json.JSONDecodeError, UnicodeDecodeError):
            return status, None


@dataclass
class Facts:
    registry: str
    version: str
    first_release: datetime | None = None
    downloads: int | None = None
    advisories: list[str] | None = None
    notes: list[str] = field(default_factory=list)  # checks that couldn't be done, and why
    released: dict[str, datetime] = field(default_factory=dict)  # each version's release time
    latest: str = ""  # the registry's latest, when the cooldown picked an older one


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def cool_down(facts: Facts, name: str, days: int, today: date) -> None:
    """Make facts.version the newest stable release at least `days` old, no newer than the latest."""
    if days <= 0 or not facts.released:
        return
    cutoff = today - timedelta(days=days)

    def old_enough(version: str) -> bool:
        moment = facts.released.get(version)
        return moment is not None and moment.astimezone(UTC).date() <= cutoff

    if old_enough(facts.version):
        return
    ceiling = _key(facts.version) if STABLE.fullmatch(facts.version) else None
    found = [
        v for v in facts.released if STABLE.fullmatch(v) and old_enough(v) and (ceiling is None or _key(v) <= ceiling)
    ]
    if not found:
        refuse(
            f"no stable release of {name} is {days} days old yet, and newer ones wait out the cooldown (R-COOLDOWN)",
            f"wait until {facts.version} is {days} days old, or tell the owner why it can't wait",
        )
    facts.latest, facts.version = facts.version, max(found, key=_key)


def _host(url: str) -> str:
    return urllib.parse.urlsplit(url).hostname or url


def _registry(lookup: Lookup, url: str, name: str, registry: str) -> dict[str, Any]:
    """The registry's page for the package; refuses when it can't be read or the name is unknown."""
    fix = "check the network and that the host is in tools/guard/config.toml [dep] hosts, then run this again"
    try:
        status, data = lookup.get(url)
    except NotAllowed as e:
        refuse(f"{registry} can't be checked: {e}", fix)
    except (OSError, ValueError, http.client.HTTPException) as e:
        refuse(f"{_host(url)} couldn't be reached ({type(e).__name__}), so {name} wasn't checked", fix)
    if status == 404:
        refuse(
            f"there's no package named {name} on {registry}. An unknown name is never added: "
            "it may be one an AI made up",
            "check the exact name on the registry's website; never guess a package name",
        )
    if status != 200 or not isinstance(data, dict):
        refuse(f"{_host(url)} answered {status} for {name}", fix)
    return data


def _optional(lookup: Lookup, facts: Facts, what: str, url: str, body: bytes | None = None) -> Any:
    """A lookup a doubt can stand in for: None (with a note) when it can't be done."""
    try:
        status, data = lookup.get(url, body)
    except NotAllowed as e:
        facts.notes.append(f"{e}, so its {what} couldn't be checked")
        return None
    except (OSError, ValueError, http.client.HTTPException) as e:
        facts.notes.append(f"{_host(url)} couldn't be reached ({type(e).__name__}), so its {what} couldn't be checked")
        return None
    if status != 200:
        facts.notes.append(f"{_host(url)} answered {status}, so its {what} couldn't be checked")
        return None
    return data


def _when(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _version(value: object, name: str, registry: str) -> str:
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        refuse(f"{registry} didn't give a usable latest version for {name}", "check the package on the registry")
    return value


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def pypi_facts(lookup: Lookup, name: str, cooldown_days: int = 0, today: date | None = None) -> Facts:
    norm = re.sub(r"[-_.]+", "-", name).lower()
    data = _registry(lookup, f"https://pypi.org/pypi/{norm}/json", name, "PyPI")
    info = _dict(data.get("info"))
    facts = Facts("PyPI", _version(info.get("version"), name, "PyPI"))
    releases = _dict(data.get("releases"))
    times = [
        moment
        for files in releases.values()
        if isinstance(files, list)
        for f in files
        if isinstance(f, dict) and (moment := _when(f.get("upload_time_iso_8601"))) is not None
    ]
    facts.first_release = min(times, default=None)
    for version, files in releases.items():
        kept = (
            [f for f in files if isinstance(f, dict) and f.get("yanked") is not True] if isinstance(files, list) else []
        )
        moments = [m for f in kept if (m := _when(f.get("upload_time_iso_8601"))) is not None]
        if moments:  # a version whose files were all yanked is withdrawn
            facts.released[version] = min(moments)
    cool_down(facts, name, cooldown_days, today or datetime.now(UTC).date())
    stats = _optional(lookup, facts, "downloads", f"https://pypistats.org/api/packages/{norm}/recent")
    if isinstance(stats, dict):
        month = _dict(stats.get("data")).get("last_month")
        facts.downloads = month if isinstance(month, int) and not isinstance(month, bool) else None
    facts.advisories = _osv(lookup, facts, "PyPI", norm)
    return facts


def npm_facts(lookup: Lookup, name: str, cooldown_days: int = 0, today: date | None = None) -> Facts:
    data = _registry(lookup, f"https://registry.npmjs.org/{name.replace('/', '%2f')}", name, "npm")
    tags = _dict(data.get("dist-tags"))
    facts = Facts("npm", _version(tags.get("latest"), name, "npm"))
    times = _dict(data.get("time"))
    facts.first_release = _when(times.get("created"))
    for version, value in times.items():
        if version not in ("created", "modified") and (moment := _when(value)) is not None:
            facts.released[version] = moment
    cool_down(facts, name, cooldown_days, today or datetime.now(UTC).date())
    stats = _optional(lookup, facts, "downloads", f"https://api.npmjs.org/downloads/point/last-month/{name}")
    if isinstance(stats, dict):
        count = stats.get("downloads")
        facts.downloads = count if isinstance(count, int) and not isinstance(count, bool) else None
    facts.advisories = _osv(lookup, facts, "npm", name)
    return facts


def _osv(lookup: Lookup, facts: Facts, ecosystem: str, name: str) -> list[str] | None:
    body = json.dumps({"version": facts.version, "package": {"name": name, "ecosystem": ecosystem}}).encode()
    found = _optional(lookup, facts, "advisories", "https://api.osv.dev/v1/query", body)
    if not isinstance(found, dict):
        return None
    vulns = found.get("vulns", [])
    if not isinstance(vulns, list):
        return None
    return [shorten(v.get("id", "?")) for v in vulns if isinstance(v, dict)]


def doubts(facts: Facts, cfg: Config, today: date) -> list[str]:
    out = list(facts.notes)
    if facts.first_release is None:
        out.append("its first release date couldn't be read")
    else:
        age = (today - facts.first_release.astimezone(UTC).date()).days
        if age < cfg.dep.min_age_days:
            out.append(f"its first release was {age} days ago (under {cfg.dep.min_age_days} days)")
    if facts.downloads is not None and facts.downloads < cfg.dep.min_downloads:
        out.append(f"it had {facts.downloads:,} downloads last month (under {cfg.dep.min_downloads:,})")
    elif facts.downloads is None and not any("downloads" in note for note in facts.notes):
        out.append("its downloads last month couldn't be read")
    if facts.advisories:
        out.append(f"OSV lists {', '.join(facts.advisories[:5])} for version {facts.version}")
    return out


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    run: Runner = subprocess.run,
    opener: Opener | None = None,
    today: date | None = None,
) -> int:
    with Use("add_dep", argv, root) as use:
        args = PARSER.parse_args(use.argv)
        use.decision_id = args.decision
        eco, name = args.ecosystem, args.name
        if not NAMES[eco].fullmatch(name):
            refuse(f"`{shorten(name)}` isn't a plain {ECOSYSTEMS[eco]} package name", FIX_NAME)
        cfg = config(use.root)
        gate = cfg.dep.gate
        if gate == "ask" and not args.decision:
            refuse(f"here a person approves every new package, so adding {name} needs the owner's grant", FIX_GRANT)
        if args.decision:
            require_decision(use.root, args.decision, (name,))
        template = cfg.dep.add.get(eco)
        if not template:
            refuse(
                f"tools/guard/stack.toml has no [dep.add] {eco} command, so there's no locked way to add it",
                "re-render the repo (rekha render), then run this again",
            )

        deadline = time.monotonic() + BUDGET_S
        lookup = Lookup(opener or http_opener(cfg.dep.hosts, deadline), cfg.dep.hosts, deadline)
        today = today or datetime.now(UTC).date()
        get_facts = pypi_facts if eco == "pypi" else npm_facts
        facts = get_facts(lookup, name, cfg.dep.cooldown_days, today)
        found = doubts(facts, cfg, today)
        first = facts.first_release.date().isoformat() if facts.first_release else "unknown"
        downloads = f"{facts.downloads:,}" if facts.downloads is not None else "unknown"
        print(f"{name} {facts.version} on {facts.registry}: first release {first}, {downloads} downloads last month.")
        if facts.latest:
            print(
                f"({facts.latest} is newer but not {cfg.dep.cooldown_days} days old yet, so {facts.version} is added.)"
            )
        if found:
            doubt = f"{name} {facts.version} is doubtful: " + "; ".join(found)
            if gate == "block" and not args.decision:
                refuse(doubt, FIX_DOUBT)
            print(f"warning: {doubt}. Adding it anyway; say so in the pull request.", file=sys.stderr)

        cmd = [part.replace("{name}", name).replace("{version}", facts.version) for part in template]
        done = call(run, cmd, cwd=use.root, timeout=ADD_TIMEOUT_S, interactive=True)
        if done.returncode != 0:
            refuse(
                f"`{' '.join(cmd)}` failed (exit {done.returncode}); its output is above",
                "fix what it says (often a version conflict or the cooldown on new releases), then run this again",
            )
        use.result = "added-with-warning" if found else "added"
        print(f"added {name}=={facts.version}; the lockfile is updated. Commit both files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
