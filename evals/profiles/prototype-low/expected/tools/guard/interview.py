"""Which rules the owner already said yes to in the interview (R071.1): switching one on (`make rule-activate`)
needs no new yes and cites the setup decision, 0001.

Covered: a "never" the owner gave in the interview, while it still is what it was then. 0001, which Rekha writes
once and nobody edits, has a line for each one that waits for code:

    - Fingerprint of R-NEVER-3: `<sha256 of its id, text, kind of check, parameters and reason>`

Not covered, so each still needs the owner's yes as a decision of its own: Rekha's default rules; nevers the
agent proposed and the owner skipped (the profile's `sources.B3` isn't "owner", and 0001 has no lines); a never
added later, or whose text, check or parameters changed (its fingerprint differs); one in a repo whose 0001 has no
such lines (set up before this) or was replaced (`- Supersedes: 0001`).

`make rule-activate` (tools/rules.py) and CI (ci.py) both ask why_not_covered(). CI gives it the base branch's
profile and 0001, never a file the pull request can change. Standard library only."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any

SETUP = "0001"
OWNER = "owner"
LINE = re.compile(r"- Fingerprint of (R-NEVER-[1-9][0-9]*): `([0-9a-f]{64})`")
NEVER = re.compile(r"R-NEVER-[1-9][0-9]*")
# The kinds of check that wait for code, and the parameter that names what they wait for: tools/rules.py has the
# same map and the same fingerprint (a Rekha test keeps them equal). The guard imports nothing outside its folder.
WAITS_FOR = {"rule-test": "module", "immutable-record": "table", "scoped-data": "models"}
ROW_KEYS = {"rule", "target", "decision"}


class Unreadable(ValueError):
    """JSON this can't take at face value."""


def fingerprint(never: dict[str, Any]) -> str:
    """tools/rules.py's fingerprint(): the SHA-256 of a never's id, text, capability, params and reason."""
    data = {
        "id": never["id"],
        "text": never["text"],
        "capability": never["capability"],
        "params": never.get("params") or {},
        "reason": never.get("reason"),
    }
    return hashlib.sha256(canonical(data).encode()).hexdigest()


def canonical(value: Any) -> str:
    """One text per value, so 1, 1.0 and true differ."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def strict_json(data: bytes | None) -> Any:
    """The JSON in `data`. A key written twice, or a number JSON has no word for (NaN), is refused: two readers
    could take such a file differently. Raises Unreadable."""

    def once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        found = dict(pairs)
        if len(found) != len(pairs):
            raise Unreadable("a key is written twice")
        return found

    def no_constant(name: str) -> Any:
        raise Unreadable(f"{name} isn't JSON")

    if data is None:
        raise Unreadable("it isn't a plain file")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=once, parse_constant=no_constant)
    except Unreadable:
        raise
    except (ValueError, RecursionError):
        raise Unreadable("it isn't valid JSON") from None


def given(setup: str) -> dict[str, str]:
    """{never: its fingerprint at setup} from 0001's text. An id with two lines has none."""
    found = [m.groups() for line in setup.splitlines() if (m := LINE.fullmatch(line))]
    times = Counter(rule for rule, _ in found)
    return {rule: mark for rule, mark in found if times[rule] == 1}


def targets(never: dict[str, Any]) -> list[str]:
    """What the never's check waits for: its module, its table or each of its models."""
    params = never.get("params")
    key = WAITS_FOR.get(str(never.get("capability")))
    if key is None or not isinstance(params, dict) or key not in params:
        return []
    value = params[key]
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def why_not_covered(profile: Any, setup: str | None, rule: str, target: str) -> str | None:
    """Why decision 0001 isn't the yes for switching `rule` on for `target`, or None when it is. `profile`: the
    parsed .rekha/profile.json; `setup`: the text of 0001, None when there is no such file or another decision
    replaces it."""
    if not NEVER.fullmatch(rule):
        return f"{rule} isn't one of the owner's nevers"
    if setup is None:
        return f"there's no decision {SETUP} in force here"
    if not isinstance(profile, dict):
        return "the profile can't be read"
    sources, nevers = profile.get("sources"), profile.get("nevers")
    if not isinstance(sources, dict) or sources.get("B3") != OWNER:
        return "the agent proposed the nevers and the owner skipped that question, so the owner never gave it"
    found = [n for n in nevers if isinstance(n, dict) and n.get("id") == rule] if isinstance(nevers, list) else []
    mark = given(setup).get(rule)
    if len(found) != 1 or mark is None:
        return f"decision {SETUP} has no fingerprint for {rule}, so it isn't on record as given in the interview"
    try:
        now = fingerprint(found[0])
    except (KeyError, TypeError, ValueError):
        return f"{rule} can't be read in the profile"
    if now != mark:
        return f"{rule}'s text, check or parameters changed since the interview"
    if target not in targets(found[0]):
        return f"{rule} doesn't wait for {target}"
    return None


def added_rows(before: Any, after: Any) -> list[dict[str, str]] | None:
    """The `activated` rows `after` adds, when adding rows at the end is all that differs between the two
    profiles and each row is the one `make rule-activate` writes under 0001. None otherwise."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    old, new = before.get("activated", []), after.get("activated", [])
    if not isinstance(old, list) or not isinstance(new, list) or len(new) <= len(old):
        return None
    rest = [{k: v for k, v in p.items() if k != "activated"} for p in (before, after)]
    if canonical(rest[0]) != canonical(rest[1]) or canonical(old) != canonical(new[: len(old)]):
        return None
    rows = new[len(old) :]
    for row in rows:
        if not isinstance(row, dict) or set(row) != ROW_KEYS or not all(isinstance(v, str) for v in row.values()):
            return None
        if row["decision"] != SETUP:
            return None
    pairs = [(r.get("rule"), r.get("target")) for r in new if isinstance(r, dict)]
    return rows if len(pairs) == len(new) == len({canonical(p) for p in pairs}) else None


def claims(before: Any, after: Any) -> list[dict[str, Any]]:
    """The rows in `after` that cite 0001 and aren't in `before`, whatever else changed."""

    def rows(profile: Any) -> list[Any]:
        found = profile.get("activated") if isinstance(profile, dict) else None
        return found if isinstance(found, list) else []

    had = {canonical(row) for row in rows(before)}
    return [r for r in rows(after) if isinstance(r, dict) and r.get("decision") == SETUP and canonical(r) not in had]
