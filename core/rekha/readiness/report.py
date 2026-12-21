"""The readiness report: findings, the level they add up to, and the text and JSON a person or the skill reads.

The same shapes as `make health` (section 10): every finding says what's wrong, where, and its one fix; the level is
the highest one where nothing at it or below fails or couldn't be checked and at least one check at it passed;
findings are listed worst first. No absolute path and nothing that changes from run to run is printed, so the
report is the same twice and from any folder.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Literal

Status = Literal["fail", "unknown", "info", "na"]
STATUSES: tuple[str, ...] = ("fail", "unknown", "info", "na")  # worst first
AREA_NAMES = {
    "guards": "Guards",
    "security": "Security",
    "verify": "Verify",
    "rulebook": "Rulebook",
    "knowledge": "Knowledge",
}
LEVEL_NAMES = {0: "not guarded yet", 1: "Guarded", 2: "Verified", 3: "Current"}
TOP_LEVEL = 3
HEADINGS = {"fail": "Failing", "unknown": "Couldn't be checked", "info": "For your information"}
SCHEMA_VERSION = 1
NEXT = "Next: `/rekha:adopt` will set this repo up from this score; it is not built yet."

# Always said at the top: a read-only score can't see these.
NOT_COVERED = (
    "whether the tests and checks pass and the hooks stop what they must (nothing in the repo is run)",
    "whether GitHub protects main (no network is used: see the repo's Settings › Branches on GitHub)",
    "whether the lockfiles match the manifests, and known holes in the packages",
    "whether the docs are still true",
    "secrets in older commits, in files git ignores, past the first 1 MiB of a file, or of a shape the scan "
    "doesn't know",
)


@dataclass(frozen=True)
class Finding:
    id: str
    area: str
    level: int | None
    status: Status
    what: str
    where: str
    fix: str

    def __post_init__(self) -> None:
        for name in ("id", "what", "where", "fix"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or (name != "where" and "\n" in value):
                raise ValueError(f"a finding needs its {name}, and one line for what and the one fix")
        if self.status not in STATUSES or self.area not in AREA_NAMES:
            raise ValueError(f"a finding's status or area is wrong: {self.status!r}, {self.area!r}")
        if self.level not in (None, 1, 2, 3):
            raise ValueError(f"a finding's level is 1-3 or none, not {self.level!r}")

    def as_dict(self) -> dict[str, object]:
        return {k: getattr(self, k) for k in ("id", "area", "level", "status", "what", "where", "fix")}


@dataclass(frozen=True)
class Result:
    """How one check ended: `passed` (nothing failed; info lines allowed), `fail`, `unknown` or `na`."""

    id: str
    area: str
    level: int | None
    outcome: str


@dataclass(frozen=True)
class Stack:
    name: str
    found: list[str]  # the files that named it
    pack: str | None  # the pack whose checks cover it, or None
    not_checked: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Report:
    folder: str  # the folder's own name, never its path
    findings: list[Finding]
    results: list[Result]
    stacks: list[Stack]
    notes: list[str] = field(default_factory=list)  # said at the top: a scan cut short, the time run out


def outcome(findings: list[Finding]) -> str:
    if any(f.status == "fail" for f in findings):
        return "fail"
    if any(f.status == "unknown" for f in findings):
        return "unknown"
    if findings and all(f.status == "na" for f in findings):
        return "na"
    return "passed"


def worst_first(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (STATUSES.index(f.status), f.level if f.level is not None else 99))


def level_of(report: Report) -> int:
    broken = {r.level for r in report.results if r.outcome in ("fail", "unknown")}
    broken |= {f.level for f in report.findings if f.status in ("fail", "unknown")}
    reached = 0
    for n in range(1, TOP_LEVEL + 1):
        if n in broken or not any(r.level == n and r.outcome == "passed" for r in report.results):
            break
        reached = n
    return reached


def area_scores(report: Report) -> dict[str, tuple[int, int]]:
    scores: dict[str, tuple[int, int]] = {}
    for area in AREA_NAMES:
        mine = [r for r in report.results if r.area == area and r.outcome != "na"]
        if mine:
            scores[area] = (sum(r.outcome == "passed" for r in mine), len(mine))
    return scores


def next_level(report: Report, level: int) -> str:
    mine = [r for r in report.results if r.level == level]
    failed = [r for r in mine if r.outcome == "fail"]
    unknown = [r for r in mine if r.outcome == "unknown"]
    if failed:
        n = len(failed)
        text = f"not reached, {n} check{' fails' if n == 1 else 's fail'}"
        return text + (f" and {len(unknown)} couldn't be done" if unknown else "")
    if unknown:
        n = len(unknown)
        return f"not reached, {n} check{'' if n == 1 else 's'} couldn't be done. Nothing failed in it"
    return "not reached, none of its checks applies here"


def _stack_line(stack: Stack) -> str:
    found = ", ".join(stack.found)
    if stack.pack:
        return f"{stack.name} ({found}): checked with Rekha's {stack.pack} pack too."
    return f"{stack.name} ({found}): no Rekha pack for it yet, so these weren't checked: {_and(stack.not_checked)}."


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _clause(text: str) -> str:
    return " ".join(text.split()).rstrip(".")


def line(f: Finding) -> str:
    return f"{_clause(f.what)} — {_clause(f.where)}. Fix: {_clause(f.fix)}."


def as_text(report: Report) -> str:
    level = level_of(report)
    lines = [
        f"Readiness of {report.folder}: level {level}, {LEVEL_NAMES[level]}. "
        "Read only: nothing here was changed or run."
    ]
    if level < TOP_LEVEL:
        lines.append(f"Level {level + 1} ({LEVEL_NAMES[level + 1]}): {next_level(report, level + 1)}.")
    lines.append("Level 4 (ready for unattended agents): not checked.")
    lines.append(f"This score doesn't cover: {'; '.join(NOT_COVERED)}.")
    lines += report.notes
    if report.stacks:
        lines += [_stack_line(s) for s in report.stacks]
    else:
        lines.append("No stack was recognised from its files, so only the checks every repo has ran.")
    lines.append("")
    for area, (passed, applicable) in area_scores(report).items():
        lines.append(f"{AREA_NAMES[area]} {passed}/{applicable}")
    status, printed = None, set[str]()
    for f in report.findings:
        if f.status == "na":
            continue
        if f.status != status:
            status = f.status
            lines += ["", HEADINGS[status]]
        if (text := line(f)) not in printed:  # two checks with one reason: said once
            printed.add(text)
            lines.append(text)
    if na := sorted({f.id for f in report.findings if f.status == "na"}):
        lines += ["", f"Not applicable here: {', '.join(na)}."]
    lines += ["", NEXT]
    return "\n".join(plain(text) for text in lines) + "\n"


def as_json(report: Report) -> str:
    data = {
        "schema_version": SCHEMA_VERSION,
        "kind": "readiness",
        "level": level_of(report),
        "areas": {a: {"passed": p, "applicable": n} for a, (p, n) in area_scores(report).items()},
        "not_covered": list(NOT_COVERED),
        "notes": list(report.notes),
        "stacks": [
            {"name": s.name, "found": s.found, "pack": s.pack, "not_checked": s.not_checked} for s in report.stacks
        ],
        "findings": [f.as_dict() for f in report.findings],
    }
    text = json.dumps(data, indent=2, ensure_ascii=False)
    return _UNSAFE_IN_JSON.sub(lambda m: f"\\u{ord(m.group()):04x}", text) + "\n"


# A finding quotes the repo (a file's name): nothing printed may start a line, move the cursor or reorder the text.
# The same set as `make health`'s output (core/health/output.py).
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_UNSAFE_IN_JSON = re.compile("[\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_SHORT = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


def plain(text: str) -> str:
    def written(m: re.Match[str]) -> str:
        char = m.group()
        return _SHORT.get(char) or (f"\\x{ord(char):02x}" if ord(char) < 0x100 else f"\\u{ord(char):04x}")

    return _UNSAFE.sub(written, text)
