"""What health finds, and what the findings add up to: the level and the score by area.

    Finding(id, area, level, status, what, where, fix)   every finding says what's wrong, where, and the fix
    Report(findings, passed_ids, crashed_ids, ...)       one run's results
    level_of(report) -> int | None                       the level reached (None when one check ran alone)
    area_scores(report) -> {area: (passed, applicable)}

Written by Rekha; standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# `unknown`: health couldn't check it (Docker is off, GitHub didn't answer). Not a failure, and never a pass.
Status = Literal["fail", "unknown", "pending", "info", "na"]
STATUSES: tuple[str, ...] = ("fail", "unknown", "pending", "info", "na")  # worst first
# The areas, in the order the report lists them, with the name it prints.
AREA_NAMES: dict[str, str] = {
    "guards": "Guards",
    "verify": "Verify",
    "rules": "Rules",
    "rulebook": "Rulebook",
    "freshness": "Freshness",
    "dev-env": "Dev environment",
    "security": "Security",
    "containment": "Containment",
    "speed": "Speed",
    "knowledge": "Knowledge",
    "jobs": "Jobs",
}
AREAS: tuple[str, ...] = tuple(AREA_NAMES)
# The runner's own findings (a check file that couldn't load) carry this area; no check may use it.
RUNNER_AREA = "health"
LEVEL_NAMES: dict[int, str] = {0: "not guarded yet", 1: "Guarded", 2: "Verified", 3: "Current"}
TOP_LEVEL = 3  # v0 checks levels 1-3; level 4 is v0.1

Outcome = Literal["passed", "fail", "unknown", "na", "crashed"]
NOT_PASSED = ("fail", "unknown", "crashed")  # any of these at a level, and the level isn't reached


def check_level(level: object) -> None:
    if level is not None and (isinstance(level, bool) or level not in range(1, TOP_LEVEL + 1)):
        raise ValueError(f"level must be 1-{TOP_LEVEL} or None, not {level!r} (level 4 is not checked in v0)")


@dataclass(frozen=True)
class Finding:
    """One thing health found, shaped like a check's error: what's wrong, where, and the fix (all required)."""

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
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"a finding needs its {name}: every finding says what's wrong, where, and the fix")
        if self.status not in STATUSES:
            raise ValueError(f"a finding's status is one of {', '.join(STATUSES)}, not {self.status!r}")
        if self.area not in AREA_NAMES and self.area != RUNNER_AREA:
            raise ValueError(f"unknown area {self.area!r}: one of {', '.join(AREAS)}")
        check_level(self.level)

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "area": self.area,
            "level": self.level,
            "status": self.status,
            "what": self.what,
            "where": self.where,
            "fix": self.fix,
        }


@dataclass(frozen=True)
class CheckResult:
    """How one check ended: `passed` (nothing failed; it may still list pending or info lines), `fail`,
    `unknown` (nothing failed, and part of it couldn't be checked), `na` (every finding it returned was "not
    applicable") or `crashed`."""

    id: str
    area: str
    level: int | None
    outcome: Outcome


def worst_first(findings: list[Finding]) -> list[Finding]:
    """`fail`, then `unknown`, `pending`, `info` and `na`; in each, the lowest level first and a finding with no
    level last. The sort is stable: within one group and level, findings keep the order the checks ran in."""
    return sorted(findings, key=lambda f: (STATUSES.index(f.status), f.level if f.level is not None else 99))


@dataclass(frozen=True)
class Report:
    findings: list[Finding]
    passed_ids: set[str]
    crashed_ids: set[str]
    results: list[CheckResult] = field(default_factory=list)
    only: str | None = None  # the one check asked for with --only, if any
    load_failed: bool = False  # a file in checks/ couldn't load, so its checks never ran

    @property
    def ran_ids(self) -> list[str]:
        return [r.id for r in self.results]

    @property
    def failed(self) -> bool:
        return self.load_failed or any(r.outcome in NOT_PASSED for r in self.results)


def level_of(report: Report) -> int:
    """The highest N (up to 3) such that no check of level N or below failed, crashed or couldn't be done, no
    such finding is marked with a level of N or below, and each level up to N had at least one applicable check.
    `na`, `pending` and `info` never lower it. A level nothing checked isn't claimed: an empty run is level 0, not 3."""
    if report.load_failed:
        return 0  # a check that never loaded can't be known to pass, whatever its level
    # A failure counts at its check's level and at its own: a check with no level may mark one for a level.
    broken = {r.level for r in report.results if r.outcome in NOT_PASSED}
    broken |= {f.level for f in report.findings if f.status in ("fail", "unknown")}
    reached = 0
    for n in range(1, TOP_LEVEL + 1):
        if n in broken:
            break
        if not any(r.level == n and r.outcome == "passed" for r in report.results):
            break
        reached = n
    return reached


def area_scores(report: Report) -> dict[str, tuple[int, int]]:
    """(passed, applicable) per area, in the areas' order. A check that was not applicable doesn't count;
    one that crashed or couldn't be done counts as applicable and not passed."""
    scores: dict[str, tuple[int, int]] = {}
    for area in AREAS:
        mine = [r for r in report.results if r.area == area]
        if mine:
            applicable = [r for r in mine if r.outcome != "na"]
            scores[area] = (sum(r.outcome == "passed" for r in applicable), len(applicable))
    return scores
