"""Values derived from B1 and shown in the playback, not asked (section 03; reviewers: section 09)."""

from __future__ import annotations

import functools
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from rekha import CORE
from rekha.expr import truth
from rekha.profile import Profile

# When the pack isn't known, assume it has what the v0 pack has.
V0_FLAGS = {"has_ui": True, "has_db": True, "has_api_contract": True}


@dataclass(frozen=True)
class DepPolicy:
    gate: str  # warn | block | ask
    cooldown_days: int
    audit: str  # weekly | pr | pr+nightly
    semgrep: bool
    source_builds: bool


@dataclass(frozen=True)
class Derived:
    ask_first: list[str]
    dep: DepPolicy
    prod_access: str  # none at every level until plan 09 Task 2 (R057)
    qa_agent: str  # off | opt-in | on
    reviewers: list[str]
    unattended: str
    reviewer_runs: dict[str, str]


@functools.cache
def load_levels() -> dict[str, Any]:
    return tomllib.loads((CORE / "levels.toml").read_text(encoding="utf-8"))


def always_asked(level: str, ask_first: list[str]) -> list[str]:
    """What the owner is always asked for, as docs/facts.md › Ask first writes it: section 03's list for the
    level, after "a new migration" at Medium and High, which the guard asks for there (R-ASK). The playback
    shows the owner this same list."""
    return (["a new migration"] if level in ("medium", "high") else []) + list(ask_first)


def derive(profile: Profile, *, flags: Mapping[str, bool] | None = None) -> Derived:
    data = load_levels()
    order: list[str] = data["order"]
    level = profile.strictness
    ask_first: list[str] = []
    for name in order[: order.index(level) + 1]:
        ask_first += data["level"][name]["ask_first_adds"]
    row = data["level"][level]
    if flags is None:
        flags = V0_FLAGS | {
            "has_jobs": bool(profile.answers.get("E4", False)),
            "has_ai": bool(profile.answers.get("B4", False)),
        }
    namespace = {"answers": profile.answers, "flags": dict(flags), "strictness": level}
    reviewers = [r for r in data["reviewer"] if truth(r["when"], namespace)]
    return Derived(
        ask_first=ask_first,
        dep=DepPolicy(**row["dep"]),
        prod_access=row["prod_access"],
        qa_agent=row["qa_agent"],
        reviewers=[r["name"] for r in reviewers],
        unattended=row["unattended"],
        reviewer_runs={r["name"]: r["runs"][level] for r in reviewers},
    )
