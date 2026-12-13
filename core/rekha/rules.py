"""Rule resolution: the default rules (section 05) plus the profile's "nevers", for one pack."""

from __future__ import annotations

import dataclasses
import functools
from dataclasses import dataclass, field
from typing import Any

from rekha import CORE
from rekha.derive import derive
from rekha.expr import ExprError, evaluate, truth
from rekha.pack import Pack, PackError, read_toml
from rekha.profile import Profile
from rekha.templating import slug

LEVEL_RANK = {"L": 0, "M": 1, "H": 2}
STRICTNESS_RANK = {"low": 0, "medium": 1, "high": 2}
STATES = ("active", "pending", "prose-only")


@dataclass(frozen=True)
class Capability:
    id: str
    never_menu: bool
    params: tuple[str, ...] = ()
    moments: tuple[int, ...] = ()
    kind: str | None = None
    pending: str | None = None


@dataclass(frozen=True)
class CheckSpec:
    capability: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CheckDef:
    capability: str
    params: dict[str, Any] = field(default_factory=dict)
    params_expr: dict[str, str] = field(default_factory=dict)
    for_each: str | None = None


@dataclass(frozen=True)
class RuleDef:
    """One row of core/rules.toml."""

    id: str
    text: str
    level: str
    checks: tuple[CheckDef, ...]
    moments: tuple[int, ...]
    when: str = "true"
    because: tuple[str, ...] = ()

    @property
    def capabilities(self) -> list[str]:
        return [c.capability for c in self.checks]


@dataclass(frozen=True)
class RuleInstance:
    id: str
    slug: str
    text: str
    level: str
    source: str  # default | never
    checks: tuple[CheckSpec, ...]
    moments: tuple[int, ...]
    state: str  # active | pending | prose-only
    reason: str | None = None  # why a prose-only rule has no check
    missing: str | None = None  # what a pending rule waits for
    because: tuple[str, ...] = ()  # the interview answers it follows

    def to_dict(self) -> dict[str, Any]:
        out = dataclasses.asdict(self)
        out["checks"] = [dataclasses.asdict(c) for c in self.checks]
        out["moments"] = list(self.moments)
        out["because"] = list(self.because)
        return out


class RulesDataError(Exception):
    pass


@functools.cache
def load_capabilities() -> dict[str, Capability]:
    data = read_toml(CORE / "capabilities.toml", "capabilities")
    return {
        cap_id: Capability(
            id=cap_id,
            never_menu=bool(spec["never_menu"]),
            params=tuple(spec.get("params", ())),
            moments=tuple(spec.get("moments", ())),
            kind=spec.get("kind"),
            pending=spec.get("pending"),
        )
        for cap_id, spec in data["capability"].items()
    }


@functools.cache
def load_default_rules() -> tuple[RuleDef, ...]:
    data = read_toml(CORE / "rules.toml", "rules")
    rules = []
    for row in data["rule"]:
        checks = tuple(
            CheckDef(
                capability=c["capability"],
                params=dict(c.get("params", {})),
                params_expr=dict(c.get("params_expr", {})),
                for_each=c.get("for_each"),
            )
            for c in row["checks"]
        )
        rules.append(
            RuleDef(
                id=row["id"],
                text=row["text"],
                level=row["level"],
                checks=checks,
                moments=tuple(row["moments"]),
                when=row.get("when", "true"),
                because=tuple(row.get("because", ())),
            )
        )
    return tuple(rules)


def profile_flags(profile: Profile, pack: Pack) -> dict[str, bool]:
    """The pack's flags, plus has_jobs and has_ai from the answers E4 and B4."""
    return dict(pack.flags) | {
        "has_jobs": bool(profile.answers.get("E4", False)),
        "has_ai": bool(profile.answers.get("B4", False)),
    }


def _pending(cap: Capability, params: dict[str, Any], rule_id: str) -> str | None:
    if not cap.pending:
        return None
    values = {k: ", ".join(map(str, v)) if isinstance(v, list) else v for k, v in params.items()}
    try:
        return cap.pending.format_map(values | {"rule": rule_id})
    except KeyError:  # the params name no target, so nothing waits to be written
        return None


def resolve_rules(profile: Profile, pack: Pack) -> list[RuleInstance]:
    """Every rule this profile gets with this pack: default rules in table order, then nevers.

    Raises PackError if a rule needs a capability the pack has no check for."""
    caps = load_capabilities()
    flags = profile_flags(profile, pack)
    derived = dataclasses.asdict(derive(profile, flags=flags))
    namespace = {
        "answers": profile.answers,
        "flags": flags,
        "strictness": profile.strictness,
        "derived": derived,
    }
    rank = STRICTNESS_RANK[profile.strictness]
    out: list[RuleInstance] = []

    for rule in load_default_rules():
        if LEVEL_RANK[rule.level] > rank:
            continue
        try:
            if not truth(rule.when, namespace):
                continue
            checks = tuple(_checks(rule, namespace))
        except ExprError as e:
            raise RulesDataError(f"core/rules.toml {rule.id}: {e}") from None
        missing = [m for c in checks if (m := _pending(caps[c.capability], c.params, rule.id))]
        out.append(
            RuleInstance(
                id=rule.id,
                slug=slug(rule.id),
                text=rule.text,
                level=rule.level,
                source="default",
                checks=checks,
                moments=rule.moments,
                state="pending" if missing else "active",
                missing="; ".join(missing) or None,
                because=rule.because,
            )
        )

    for never in profile.nevers:
        if never.capability == "prose-only":
            out.append(
                RuleInstance(
                    id=never.id,
                    slug=slug(never.id),
                    text=never.text,
                    level="L",
                    source="never",
                    checks=(),
                    moments=(9,),
                    state="prose-only",
                    reason=never.reason,
                    because=("B3",),
                )
            )
            continue
        cap = caps[never.capability]
        missing = _pending(cap, never.params, never.id)
        out.append(
            RuleInstance(
                id=never.id,
                slug=slug(never.id),
                text=never.text,
                level="L",
                source="never",
                checks=(CheckSpec(never.capability, dict(never.params)),),
                moments=cap.moments,
                state="pending" if missing else "active",
                reason=never.reason,
                missing=missing,
                because=("B3",),
            )
        )

    lacking = [
        f"{pack.name} has no check for {c.capability} ({r.id})"
        for r in out
        for c in r.checks
        if c.capability not in pack.capabilities
    ]
    if lacking:
        raise PackError(
            "; ".join(dict.fromkeys(lacking))
            + f". Fix: add a [capabilities.<id>] table for each to {pack.root / 'pack.toml'}."
        )
    return out


def _checks(rule: RuleDef, namespace: dict[str, Any]) -> list[CheckSpec]:
    out = []
    for check in rule.checks:
        items = evaluate(check.for_each, namespace) if check.for_each else [None]
        for item in items:
            scope = namespace | {"item": item} if check.for_each else namespace
            params = dict(check.params) | {k: evaluate(v, scope) for k, v in check.params_expr.items()}
            out.append(CheckSpec(check.capability, params))
    return out
