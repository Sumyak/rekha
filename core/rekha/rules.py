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
from rekha.shared import rules_tool
from rekha.templating import slug

STATES = ("active", "pending", "prose-only")


@dataclass(frozen=True)
class Capability:
    id: str
    never_menu: bool
    params: tuple[str, ...] = ()
    moments: tuple[int, ...] = ()
    kind: str | None = None
    pending: str | None = None
    target: str | None = None  # the param naming what a rule waits for (plan 08 T0)
    derived: tuple[str, ...] | None = None  # check-data keys that follow from a never's params (plan 08 T3)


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
    checks: tuple[CheckDef, ...]
    moments: tuple[int, ...]
    when: str = "true"
    because: tuple[str, ...] = ()
    warn: bool = False  # house style: what its check finds is printed and passes

    @property
    def capabilities(self) -> list[str]:
        return [c.capability for c in self.checks]


@dataclass(frozen=True)
class RuleInstance:
    id: str
    slug: str
    text: str
    source: str  # default | never
    checks: tuple[CheckSpec, ...]
    moments: tuple[int, ...]
    state: str  # active | pending | prose-only
    reason: str | None = None  # why a prose-only rule has no check
    missing: str | None = None  # what a pending rule waits for
    because: tuple[str, ...] = ()  # the interview answers it follows
    waiting: tuple[str, ...] = ()  # targets not written yet: no `activated` row in the profile (plan 08 T0)
    warn: bool = False  # house style: printed, never a failure; always False for a never
    fingerprint: str | None = None  # a never's fingerprint (tools/rules.py); None for a default rule

    def to_dict(self) -> dict[str, Any]:
        out = dataclasses.asdict(self)
        out["checks"] = [dataclasses.asdict(c) for c in self.checks]
        out["moments"] = list(self.moments)
        out["because"] = list(self.because)
        out["waiting"] = list(self.waiting)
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
            target=spec.get("target"),
            derived=tuple(spec["derived"]) if "derived" in spec else None,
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
                checks=checks,
                moments=tuple(row["moments"]),
                when=row.get("when", "true"),
                because=tuple(row.get("because", ())),
                warn=bool(row.get("warn", False)),
            )
        )
    return tuple(rules)


def profile_flags(profile: Profile, pack: Pack) -> dict[str, bool]:
    """The pack's flags, plus has_jobs, has_ai and has_sensitive_data from the answers E4, B4 and B2."""
    return dict(pack.flags) | {
        "has_jobs": bool(profile.answers.get("E4", False)),
        "has_ai": bool(profile.answers.get("B4", False)),
        "has_sensitive_data": bool(profile.answers.get("B2")),
    }


def _pending(cap: Capability, params: dict[str, Any], rule_id: str) -> str | None:
    if not cap.pending:
        return None
    values = {k: ", ".join(map(str, v)) if isinstance(v, list) else v for k, v in params.items()}
    try:
        return cap.pending.format_map(values | {"rule": rule_id})
    except KeyError:  # the params name no target, so nothing waits to be written
        return None


def _wanted(namespace: dict[str, Any]) -> list[tuple[RuleDef, list[CheckSpec]]]:
    """The default rules these answers ask for, each with its checks, whatever the pack has."""
    out = []
    for rule in load_default_rules():
        try:
            if truth(rule.when, namespace):
                out.append((rule, _checks(rule, namespace)))
        except ExprError as e:
            raise RulesDataError(f"core/rules.toml {rule.id}: {e}") from None
    return out


def _namespace(profile: Profile, pack: Pack) -> dict[str, Any]:
    flags = profile_flags(profile, pack)
    return {"answers": profile.answers, "flags": flags, "derived": dataclasses.asdict(derive(profile, flags=flags))}


@dataclass(frozen=True)
class Unchecked:
    """A default rule these answers ask for that this stack can't check, or only in part (spec 06)."""

    id: str
    text: str
    missing: tuple[str, ...]  # the capabilities it asks for that the pack doesn't have
    whole: bool  # none is left: the repo doesn't get the rule


def unchecked_rules(profile: Profile, pack: Pack) -> list[Unchecked]:
    out = []
    for rule, checks in _wanted(_namespace(profile, pack)):
        asked = dict.fromkeys(c.capability for c in checks)
        if missing := tuple(c for c in asked if c not in pack.capabilities):
            out.append(Unchecked(rule.id, rule.text, missing, len(missing) == len(asked)))
    return out


def resolve_rules(profile: Profile, pack: Pack) -> list[RuleInstance]:
    """Every rule this profile gets with this pack: default rules in table order, then nevers.

    A default rule keeps the checks the pack has; one with none left is dropped (`unchecked_rules`, which the playback
    and the repo's own health say). Raises PackError if an owner's never needs a check the pack doesn't have."""
    caps = load_capabilities()
    namespace = _namespace(profile, pack)
    tool = rules_tool()  # the repo's tools/rules.py: one rule for what waits and what is active
    activated = [dict(a) for a in profile.activated]
    out: list[RuleInstance] = []

    for rule, every in _wanted(namespace):
        checks = tuple(c for c in every if c.capability in pack.capabilities)
        if not checks:
            continue
        targets = [t for c in checks for t in tool.targets_of(c.capability, c.params)]
        waiting, state = tool.waiting_and_state(targets, tool.activated_targets(activated, rule.id))
        missing = [m for c in checks if (m := _pending(caps[c.capability], c.params, rule.id))]
        out.append(
            RuleInstance(
                id=rule.id,
                slug=slug(rule.id),
                text=rule.text,
                source="default",
                checks=checks,
                moments=rule.moments,
                state=state,
                missing="; ".join(missing) if state == "pending" else None,
                because=rule.because,
                waiting=tuple(waiting),
                warn=rule.warn,
            )
        )

    for never in profile.nevers:
        if never.capability == "prose-only":
            out.append(
                RuleInstance(
                    id=never.id,
                    slug=slug(never.id),
                    text=never.text,
                    source="never",
                    checks=(),
                    moments=(9,),
                    state="prose-only",
                    reason=never.reason,
                    because=("B3",),
                    fingerprint=tool.fingerprint(never.to_dict()),
                )
            )
            continue
        cap = caps[never.capability]
        row = tool.never_row(never.to_dict(), activated)
        out.append(
            RuleInstance(
                id=never.id,
                slug=slug(never.id),
                text=never.text,
                source="never",
                checks=(CheckSpec(never.capability, dict(never.params)),),
                moments=cap.moments,
                state=row["state"],
                reason=never.reason,
                missing=_pending(cap, never.params, never.id) if row["state"] == "pending" else None,
                because=("B3",),
                waiting=tuple(row["waiting"]),
                fingerprint=row["fingerprint"],
            )
        )

    _check_activated(profile, out, tool)
    lacking = [
        f"{pack.name} has no check for {c.capability} ({r.id})"
        for r in out
        for c in r.checks
        if c.capability not in pack.capabilities
    ]
    if lacking:
        raise PackError(
            "; ".join(dict.fromkeys(lacking))
            + f". Fix: make each of them prose-only with a reason, or add a [capabilities.<id>] table for it to "
            f"{pack.root / 'pack.toml'}."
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


def _check_activated(profile: Profile, rules: list[RuleInstance], tool: Any) -> None:
    """Every `activated` row names a rule this profile has and one of the targets it waits for. The profile's
    own check covers the nevers; a default rule's targets are known only here (they follow the answers)."""
    targets = {r.id: [t for c in r.checks for t in tool.targets_of(c.capability, c.params)] for r in rules}
    for n, row in enumerate(profile.activated):
        rule, target = row["rule"], row["target"]
        if rule not in targets:
            raise RulesDataError(
                f".rekha/profile.json activated[{n}]: {rule} isn't a rule of this profile. Fix: remove the row, "
                "or correct the rule id."
            )
        if target not in targets[rule]:
            have = ", ".join(targets[rule]) or "nothing (it waits for no code)"
            raise RulesDataError(
                f".rekha/profile.json activated[{n}]: {rule} has no target {target}; it waits for {have}. "
                "Fix: correct the target, or remove the row."
            )
