"""What follows from the answers and is shown in the playback, not asked: what is at stake, and what that adds
(core/stakes.toml; section 03)."""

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
    cooldown_days: int
    audit: str  # pr | pr+nightly
    semgrep: bool
    source_builds: bool


@dataclass(frozen=True)
class Derived:
    stakes: list[str]  # ids of core/stakes.toml, in its order
    stakes_said: list[str]  # the same, in words
    adds: str | None  # what the stakes add, in words
    ask_first: list[str]
    dep: DepPolicy


@functools.cache
def load_stakes() -> dict[str, Any]:
    return tomllib.loads((CORE / "stakes.toml").read_text(encoding="utf-8"))


def derive(profile: Profile, *, flags: Mapping[str, bool] | None = None) -> Derived:
    data = load_stakes()
    if flags is None:
        flags = V0_FLAGS | {
            "has_jobs": bool(profile.answers.get("E4", False)),
            "has_ai": bool(profile.answers.get("B4", False)),
        }
    namespace = {"answers": profile.answers, "flags": dict(flags)}
    stakes = [s for s in data["stake"] if truth(s["when"], namespace)]
    return Derived(
        stakes=[s["id"] for s in stakes],
        stakes_said=[s["says"] for s in stakes],
        adds=data["at_stake"]["adds"] if stakes else None,
        ask_first=list(data["always"]["ask_first"]),
        dep=DepPolicy(**data["at_stake" if stakes else "always"]["dep"]),
    )
