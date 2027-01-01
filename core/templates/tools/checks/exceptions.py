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
after the day it was `written`, and after the day its decision was made (the decision file's
`- Date:` line, which `make decision` writes): the owner's decision, R037. Then the check is red
again until the finding is fixed or the exception is renewed on purpose, with a fresh decision,
reason and written date; moving the dates on under the old decision renews nothing.
An entry without a reason, a written date, an expiry or a decision that exists in docs/decisions/
with its date, one written on a day still to come, or one that reaches past the 90 days excuses
nothing and is itself a violation of its rule; an expired one stops excusing on the day after
`expires`. So does one whose decision a newer decision replaced (its `- Supersedes:` line, R041): the
owner took that yes back, and a replaced decision excuses nothing.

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
from registry import RULE_ID
from report import Violation

PATH = ".rekha/exceptions.toml"
TAKES_EXCEPTIONS = {"R-COOLDOWN", "R-CVE", "R-SAST", "R-SECRETS"}  # the rules that read the list
DECISIONS = "docs/decisions"
DECISION_FILE = re.compile(rf"({checklib.DECISION_ID.pattern})-[a-z0-9][a-z0-9-]*\.md$")
DECIDED = re.compile(r"^[ \t]*[-*][ \t]+Date:[ \t]*(\d{4}-\d{2}-\d{2})[ \t]*$", re.M)  # as `make decision` writes it
SUPERSEDES = "- Supersedes:"  # at the start of a line, as tools/decision.py reads it
ID_IN_TEXT = re.compile(rf"(?<![0-9])({checklib.DECISION_ID.pattern})(?![0-9])")
MAX_DAYS = 90  # an exception expires at most this many days after it is written, and after its decision
FIX = (
    "give it rule, target, reason, expires (a date such as 2027-03-01), written (the day it is written; "
    f"expires is at most {MAX_DAYS} days later) and decision (the id of its file in docs/decisions/, made "
    "with `make decision`)"
)
RENEW = (
    "when it runs out, fix the finding, or renew the exception on purpose: a fresh reason, written date and decision"
)
RENEW_DECIDED = (
    "renew it on purpose: a fresh decision (`make decision`, the owner's words quoted), reason and written date"
)
DATED = (
    "name a decision made with `make decision` (it writes the day it was made); a merged decision is never edited, "
    "so record a fresh one"
)
REPLACED = (
    "fix the finding, or ask the owner and record a fresh decision for the exception (`make decision`, the owner's "
    "words quoted), with a fresh reason and written date"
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


def _decision_files(decision: str, root: Path) -> list[Path]:
    """The files in docs/decisions/ with this decision's id (one, unless two branches took the same id)."""
    m = re.fullmatch(r"0*([0-9]+)(?:-[a-z0-9-]+)?", decision.strip())
    folder = root / DECISIONS
    if m is None or not folder.is_dir():
        return []
    return [
        path
        for path in sorted(folder.iterdir())
        if (found := DECISION_FILE.match(path.name)) and int(found.group(1)) == int(m.group(1)) and path.is_file()
    ]


def replaced(root: Path) -> dict[str, list[str]]:
    """{a decision's id: the ids of the decisions that replace it}, as tools/decision.py reads it: every
    line that starts `- Supersedes:` in every decision file in docs/decisions/ (a plain
    file with a decision's name, not a link), and each run of four or more digits on it, as written."""
    folder = root / DECISIONS
    if not folder.is_dir() or folder.is_symlink():
        return {}
    found: dict[str, set[str]] = {}
    for path in sorted(folder.iterdir()):
        m = DECISION_FILE.fullmatch(path.name)
        if m is None or path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith(SUPERSEDES):
                for old in ID_IN_TEXT.findall(line[len(SUPERSEDES) :]):
                    found.setdefault(old, set()).add(m.group(1))
    return {old: sorted(new, key=int) for old, new in found.items()}


def _decided(files: list[Path]) -> datetime.date | None:
    """The day the decision was made: the earliest `- Date:` line of its files; None when none has one."""
    days = []
    for path in files:
        try:
            text = path.read_bytes()[:8192].decode("utf-8", "replace")
        except OSError:
            continue
        found = DECIDED.search(text)
        try:
            days += [datetime.date.fromisoformat(found.group(1))] if found else []
        except ValueError:
            continue
    return min(days, default=None)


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


def _parse(line: int, entry: Any, root: Path, day: datetime.date, taken_back: dict[str, list[str]]) -> _Parsed:
    """`taken_back`: replaced(root), read once for all the entries."""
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
    decision = entry["decision"] if isinstance(entry["decision"], str) else f"{entry['decision']:04d}"
    files = _decision_files(decision, root)
    if not files:
        return _Parsed(None, f"names decision {decision}, which isn't in {DECISIONS}/", rule)
    for path in files:  # a replaced decision grants nothing: the owner took that yes back (R041)
        found = DECISION_FILE.match(path.name)
        newer = taken_back.get(found.group(1)) if found else None
        if newer:
            what = f"names decision {decision}, which was replaced by {', '.join(newer)}"
            return _Parsed(None, what, rule, REPLACED)
    decided = _decided(files)
    if decided is None:
        what = f"names decision {decision}, whose file has no date (a line `- Date: {day.isoformat()}`)"
        return _Parsed(None, what, rule, DATED)
    # The 90 days run from whichever came first, the day it was written or the day its decision was made,
    # so moving the dates on under the old decision (a renewal no one decided) gains nothing.
    if written <= decided:
        start, since = written, f"it was written on {written.isoformat()}"
    else:
        start, since = decided, f"decision {decision} was made on {decided.isoformat()}"
    latest = start + datetime.timedelta(days=MAX_DAYS)
    if expires > latest:
        what = (
            f"expires on {expires.isoformat()}, {(expires - start).days} days after {since}; an exception lasts at "
            f"most {MAX_DAYS} days"
        )
        if start == written:
            return _Parsed(None, what, rule, f"set expires to {latest.isoformat()} or earlier; {RENEW}")
        return _Parsed(None, what, rule, f"{RENEW_DECIDED}; or set expires to {latest.isoformat()} or earlier")
    made = Exception_(rule, entry["target"].strip(), entry["reason"].strip(), written, expires, decision, line)
    return _Parsed(made, None, rule)


def _parsed(root: Path, day: datetime.date) -> list[tuple[int, _Parsed]]:
    """(line, the entry as read) for every entry; the decisions' `- Supersedes:` lines are read once."""
    entries = _entries(root)
    taken_back = replaced(root) if entries else {}
    return [(line, _parse(line, entry, root, day, taken_back)) for line, entry in entries]


def load(root: Path = checklib.ROOT, day: datetime.date | None = None) -> list[Exception_]:
    """Every well-formed entry (one that can excuse a finding until it expires)."""
    day = day or datetime.date.today()
    return [p.entry for _, p in _parsed(root, day) if p.entry is not None]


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
    for line, parsed in _parsed(root, day):
        if parsed.what is not None and parsed.rule == rule:
            what = f"an exception {parsed.what}, so it excuses nothing"
            found.append(Violation(rule, PATH, line, what, parsed.fix or fix))
    return found


def orphans(rules: set[str], root: Path = checklib.ROOT) -> list[tuple[int, str]]:
    """(line, what) for entries whose rule is missing or is none of `rules`: nothing reads them."""
    day = datetime.date.today()
    found = []
    for line, parsed in _parsed(root, day):
        if parsed.rule is None:
            found.append((line, f"an exception {parsed.what or 'has no rule'}"))
        elif parsed.rule not in rules:
            found.append((line, f"an exception names {parsed.rule}, which takes no exceptions"))
    return found
