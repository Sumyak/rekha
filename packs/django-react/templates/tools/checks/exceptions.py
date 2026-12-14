"""The owner's recorded exceptions to a rule: .rekha/exceptions.toml (section 05: R-COOLDOWN, R-CVE).

    [[exception]]
    rule = "R-CVE"
    target = "GHSA-xxxx-xxxx-xxxx"
    reason = "the vulnerable function is never called"
    expires = 2027-03-01
    decision = "0007"

Each entry excuses one finding of one rule until it expires. `target` names the finding, as each
rule's message says: a package name (R-COOLDOWN), an advisory id or any of its aliases (R-CVE),
`<path>:<code>` (R-SAST) or `<path>:<scanner rule>` (R-SECRETS). An entry without a reason, an
expiry or a decision that exists in docs/decisions/ excuses nothing and is itself a violation of
its rule; an expired one stops excusing on the day after `expires`.

    load(root) -> list[Exception_]                 every well-formed entry
    active(rule, target, today, root) -> bool      an unexpired entry excuses this finding
    problems(rule, root, today) -> list[Violation] the rule's entries that can't excuse anything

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
FIX = (
    "give it rule, target, reason, expires (a date such as 2027-03-01) and decision (the id of its file in "
    "docs/decisions/, made with `make decision`)"
)


@dataclass(frozen=True)
class Exception_:
    rule: str
    target: str
    reason: str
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


def _parse(line: int, entry: Any, root: Path) -> tuple[Exception_ | None, str | None, str | None]:
    """(the entry, None, its rule) when it is well formed, else (None, what is wrong, its rule if known)."""
    if not isinstance(entry, dict):
        return None, "isn't a table", None
    rule = entry.get("rule")
    rule = rule if isinstance(rule, str) and RULE_ID.fullmatch(rule) else None
    if rule is None:
        return None, "has no rule (an id such as R-CVE)", None
    for key in ("target", "reason", "decision"):
        value = entry.get(key)
        if key == "decision" and isinstance(value, int) and not isinstance(value, bool):
            value = f"{value:04d}"  # decision = 7 is decision 0007; `true` is no decision
        if not isinstance(value, str) or not value.strip():
            return None, f"has no {key}", rule
    expires = entry.get("expires")
    if isinstance(expires, str):
        try:
            expires = datetime.date.fromisoformat(expires)
        except ValueError:
            expires = None
    if isinstance(expires, datetime.datetime):
        expires = expires.date()
    if not isinstance(expires, datetime.date):
        return None, "has no expiry date (expires = 2027-03-01)", rule
    decision = entry["decision"] if isinstance(entry["decision"], str) else f"{entry['decision']:04d}"
    if not _decision_exists(decision, root):
        return None, f"names decision {decision}, which isn't in {DECISIONS}/", rule
    return Exception_(rule, entry["target"].strip(), entry["reason"].strip(), expires, decision, line), None, rule


def load(root: Path = checklib.ROOT) -> list[Exception_]:
    """Every well-formed entry (one that can excuse a finding until it expires)."""
    out = []
    for line, entry in _entries(root):
        parsed, _, _ = _parse(line, entry, root)
        if parsed is not None:
            out.append(parsed)
    return out


def active(rule: str, target: str, today: datetime.date | None = None, root: Path = checklib.ROOT) -> bool:
    """Whether an unexpired, well-formed entry excuses `rule`'s finding named `target`."""
    day = today or datetime.date.today()
    return any(e.excuses(rule, target, day) for e in load(root))


def excused(rule: str, root: Path, day: datetime.date | None = None) -> set[str]:
    """The targets of `rule` that an entry excuses today."""
    day = day or datetime.date.today()
    return {e.target for e in load(root) if e.rule == rule and day <= e.expires}


def expired(rule: str, root: Path, day: datetime.date | None = None) -> dict[str, Exception_]:
    """`rule`'s well-formed entries that have expired, by target (the message says so)."""
    day = day or datetime.date.today()
    return {e.target: e for e in load(root) if e.rule == rule and day > e.expires}


def problems(rule: str, root: Path = checklib.ROOT, fix: str = FIX) -> list[Violation]:
    """`rule`'s entries that can't excuse anything, each a violation of the rule at its line."""
    found = []
    for line, entry in _entries(root):
        _, what, owner = _parse(line, entry, root)
        if what is not None and owner == rule:
            found.append(Violation(rule, PATH, line, f"an exception {what}, so it excuses nothing", fix))
    return found


def orphans(rules: set[str], root: Path = checklib.ROOT) -> list[tuple[int, str]]:
    """(line, what) for entries whose rule is missing or is none of `rules`: nothing reads them."""
    found = []
    for line, entry in _entries(root):
        _, what, owner = _parse(line, entry, root)
        if owner is None:
            found.append((line, f"an exception {what or 'has no rule'}"))
        elif owner not in rules:
            found.append((line, f"an exception names {owner}, which takes no exceptions"))
    return found
