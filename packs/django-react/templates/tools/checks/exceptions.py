"""The owner's recorded exceptions to a rule: .rekha/exceptions.toml (section 05: R-COOLDOWN, R-CVE).

    [[exception]]
    rule = "R-CVE"
    target = "GHSA-xxxx-xxxx-xxxx"
    reason = "the vulnerable function is never called"
    written = 2026-12-15
    expires = 2027-03-01
    decision = "0007"

Each entry excuses one finding of one rule until it expires. `target` names the finding, as each
rule's message says: a package name (R-COOLDOWN), an advisory id or any of its aliases (R-CVE),
`<path>:<code>` (R-SAST) or `<path>:<scanner rule>` (R-SECRETS). An entry expires at most 90 days
after the day it was `written` (the owner's decision): then the check is red again until the finding
is fixed or the exception is renewed on purpose, with a fresh reason, written date and decision.
An entry without a reason, a written date, an expiry or a decision that exists in docs/decisions/,
one written on a day still to come, or one that reaches past the 90 days excuses nothing and is
itself a violation of its rule; an expired one stops excusing on the day after `expires`.

    load(root, day) -> list[Exception_]                  every well-formed entry
    active(rule, target, today, root) -> bool            an unexpired entry excuses this finding
    problems(rule, root, fix, day) -> list[Violation]    the rule's entries that can't excuse anything

Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import checklib
from report import Violation

PATH = ".rekha/exceptions.toml"
DECISIONS = "docs/decisions"
RULE_ID = re.compile(r"R-[A-Z0-9]+(?:-[A-Z0-9]+)*")
MAX_DAYS = 90  # an exception expires at most this many days after it is written
FIX = (
    "give it rule, target, reason, expires (a date such as 2027-03-01), written (the day it is written; "
    f"expires is at most {MAX_DAYS} days later) and decision (the id of its file in docs/decisions/, made "
    "with `make decision`)"
)
RENEW = (
    "when it runs out, fix the finding, or renew the exception on purpose: a fresh reason, written date and decision"
)


@dataclass(frozen=True)
class Exception_:
    rule: str
    target: str
    reason: str
    written: datetime.date
    expires: datetime.date
    decision: str
    line: int

    def excuses(self, rule: str, target: str, today: datetime.date) -> bool:
        return self.rule == rule and self.target == target and today <= self.expires


def _entries(root: Path) -> list[tuple[int, Any]]:
    """(line of its `[[exception]]` header, the table) for each entry; [] if there is no file."""
    path = root / PATH
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise checklib.DataError(f"{PATH} isn't valid TOML ({e}). Fix: correct it.") from None
    entries = data.get("exception", [])
    if not isinstance(entries, list):
        raise checklib.DataError(f"{PATH}: `exception` must be a list of [[exception]] tables. Fix: write each so.")
    lines = [n for n, line in enumerate(text.splitlines(), 1) if re.match(r"\s*\[\[\s*exception\s*\]\]", line)]
    return [(lines[i] if i < len(lines) else 1, entry) for i, entry in enumerate(entries)]


def _decision_exists(decision: str, root: Path) -> bool:
    m = re.fullmatch(r"0*(\d+)(?:-[a-z0-9-]+)?", decision.strip())
    if m is None:
        return False
    folder = root / DECISIONS
    if not folder.is_dir():
        return False
    for path in folder.iterdir():
        found = re.match(r"(\d{4,})-[a-z0-9][a-z0-9-]*\.md$", path.name)
        if found and int(found.group(1)) == int(m.group(1)):
            return True
    return False


def _date(value: Any) -> datetime.date | None:
    """A TOML date (or an ISO date written as text) as a date; None for anything else."""
    if isinstance(value, str):
        try:
            value = datetime.date.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, datetime.datetime):
        return value.date()
    return value if isinstance(value, datetime.date) else None


@dataclass(frozen=True)
class _Parsed:
    """An entry as read: `entry` when it is well formed, else `what` is wrong (and `fix`, when the general
    fix doesn't say it); `rule` is its rule when it names one."""

    entry: Exception_ | None
    what: str | None
    rule: str | None
    fix: str | None = None


def _parse(line: int, entry: Any, root: Path, day: datetime.date) -> _Parsed:
    if not isinstance(entry, dict):
        return _Parsed(None, "isn't a table", None)
    rule = entry.get("rule")
    rule = rule if isinstance(rule, str) and RULE_ID.fullmatch(rule) else None
    if rule is None:
        return _Parsed(None, "has no rule (an id such as R-CVE)", None)
    for key in ("target", "reason", "decision"):
        value = entry.get(key)
        if key == "decision" and isinstance(value, int) and not isinstance(value, bool):
            value = f"{value:04d}"  # decision = 7 is decision 0007; `true` is no decision
        if not isinstance(value, str) or not value.strip():
            return _Parsed(None, f"has no {key}", rule)
    expires = _date(entry.get("expires"))
    if expires is None:
        return _Parsed(None, "has no expiry date (expires = 2027-03-01)", rule)
    written = _date(entry.get("written"))
    if written is None:
        return _Parsed(None, "has no written date (written = the day it is written, such as 2026-12-15)", rule)
    if written > day:
        return _Parsed(
            None,
            f"was written on {written.isoformat()}, a day still to come",
            rule,
            f"write the day the exception was written, {day.isoformat()} or earlier",
        )
    latest = written + datetime.timedelta(days=MAX_DAYS)
    if expires > latest:
        return _Parsed(
            None,
            f"expires on {expires.isoformat()}, {(expires - written).days} days after it was written on "
            f"{written.isoformat()}; an exception lasts at most {MAX_DAYS} days",
            rule,
            f"set expires to {latest.isoformat()} or earlier; {RENEW}",
        )
    decision = entry["decision"] if isinstance(entry["decision"], str) else f"{entry['decision']:04d}"
    if not _decision_exists(decision, root):
        return _Parsed(None, f"names decision {decision}, which isn't in {DECISIONS}/", rule)
    made = Exception_(rule, entry["target"].strip(), entry["reason"].strip(), written, expires, decision, line)
    return _Parsed(made, None, rule)


def load(root: Path = checklib.ROOT, day: datetime.date | None = None) -> list[Exception_]:
    """Every well-formed entry (one that can excuse a finding until it expires)."""
    day = day or datetime.date.today()
    return [p.entry for line, entry in _entries(root) if (p := _parse(line, entry, root, day)).entry is not None]


def active(rule: str, target: str, today: datetime.date | None = None, root: Path = checklib.ROOT) -> bool:
    """Whether an unexpired, well-formed entry excuses `rule`'s finding named `target`."""
    day = today or datetime.date.today()
    return any(e.excuses(rule, target, day) for e in load(root, day))


def excused(rule: str, root: Path, day: datetime.date | None = None) -> set[str]:
    """The targets of `rule` that an entry excuses today."""
    day = day or datetime.date.today()
    return {e.target for e in load(root, day) if e.rule == rule and day <= e.expires}


def expired(rule: str, root: Path, day: datetime.date | None = None) -> dict[str, Exception_]:
    """`rule`'s well-formed entries that have expired, by target (the message says so)."""
    day = day or datetime.date.today()
    return {e.target: e for e in load(root, day) if e.rule == rule and day > e.expires}


def problems(
    rule: str, root: Path = checklib.ROOT, fix: str = FIX, day: datetime.date | None = None
) -> list[Violation]:
    """`rule`'s entries that can't excuse anything, each a violation of the rule at its line."""
    day = day or datetime.date.today()
    found = []
    for line, entry in _entries(root):
        parsed = _parse(line, entry, root, day)
        if parsed.what is not None and parsed.rule == rule:
            what = f"an exception {parsed.what}, so it excuses nothing"
            found.append(Violation(rule, PATH, line, what, parsed.fix or fix))
    return found


def orphans(rules: set[str], root: Path = checklib.ROOT) -> list[tuple[int, str]]:
    """(line, what) for entries whose rule is missing or is none of `rules`: nothing reads them."""
    day = datetime.date.today()
    found = []
    for line, entry in _entries(root):
        parsed = _parse(line, entry, root, day)
        if parsed.rule is None:
            found.append((line, f"an exception {parsed.what or 'has no rule'}"))
        elif parsed.rule not in rules:
            found.append((line, f"an exception names {parsed.rule}, which takes no exceptions"))
    return found
