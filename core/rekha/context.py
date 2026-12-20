"""The render context: every value a template may use, and no others (overview, "Render context
keys"). Plain data only (dicts, lists, text, numbers), so `tojson` works on any of it."""

from __future__ import annotations

import copy
import dataclasses
import tomllib
from typing import Any

from rekha import CORE
from rekha.derive import derive
from rekha.expr import truth
from rekha.interview import fill_defaults
from rekha.pack import Pack
from rekha.profile import Profile, first_roles_and_source, flow_hints, nevers_by_module
from rekha.rules import RuleInstance, profile_flags, resolve_rules
from rekha.shared import rules_tool
from rekha.templating import make_env

CONTEXT_KEYS = (
    "profile",
    "answers",
    "product_name",
    "strictness",
    "flags",
    "roles",
    "role_tools",
    "modules",
    "rules",
    "checks_by_capability",
    "derived",
    "versions",
    "limits",
    "created",
    "top_nevers",
    "images",
)
# The overview's default: the capability id with `-` written as `_` (banned-api -> banned_api.toml).
DEFAULT_CHECK_DEST = "tools/checks/{{ capability | replace('-', '_') }}.toml"
DEFAULT_PLANTED_DEST = "backend/tests/rules/planted/{{ rule.slug }}.py"


def planted_dest(pack: Pack, capability: str, rule: dict[str, Any], check: dict[str, Any]) -> str | None:
    """Where a rule's planted violation for one capability goes, or None if the pack plants none.
    `planted_dest` may use `rule`, `check` and `capability`."""
    impl = pack.capabilities.get(capability)
    if impl is None or impl.planted is None:
        return None
    source = impl.planted_dest or DEFAULT_PLANTED_DEST
    return make_env().from_string(source).render(rule=rule, check=check, capability=capability)


def check_dest(pack: Pack, capability: str) -> str:
    """Where a capability's check data file goes. `dest` may use `capability`."""
    impl = pack.capabilities[capability]
    return make_env().from_string(impl.dest or DEFAULT_CHECK_DEST).render(capability=capability)


def _rule_dict(rule: RuleInstance, pack: Pack) -> dict[str, Any]:
    out = rule.to_dict()
    planted: list[str] = []
    checks: list[str] = []
    for check in out["checks"]:
        impl = pack.capabilities.get(check["capability"])
        text = (impl.check if impl else None) or f"the pack's {check['capability']} check"
        if text not in checks:
            checks.append(text)
        if rule.state == "active":
            dest = planted_dest(pack, check["capability"], out, check)
            if dest and dest not in planted:
                planted.append(dest)
    out["planted"] = planted  # the planted-violation files this render writes for the rule
    out["check"] = "; ".join(checks) if checks else None  # how the pack checks it, in words
    return out


READ_ONLY = ("Read", "Grep", "Glob")
READ_ONLY_ROLES = ("reviewer", "chat_bot")  # they read and report (section 07)


def _tools_if(name: str, rows: Any, namespace: dict[str, Any]) -> list[str]:
    """A role's `tools_if` rows whose `when` holds, in order. A malformed row is an error, never skipped."""
    out: list[str] = []
    if not isinstance(rows, list):
        raise ValueError(f"core/role_tools.toml: role {name}'s `tools_if` must be a list of {{when, tools}}")
    for row in rows:
        tools = row.get("tools") if isinstance(row, dict) else None
        when = row.get("when") if isinstance(row, dict) else None
        if not isinstance(when, str) or not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
            raise ValueError(f"core/role_tools.toml: role {name}'s `tools_if` rows need `when` (text) and `tools`")
        if truth(when, namespace):
            out += [t for t in tools if t not in out]
    return out


def role_tools(namespace: dict[str, Any]) -> dict[str, list[str]]:
    """The tools of each agent role this profile writes (core/role_tools.toml, section 07). The reviewer
    and the chat bot fail closed: an entry that is missing, malformed or names anything but Read, Grep
    and Glob gives exactly those three. Any other malformed entry is an error, never an empty list."""
    data = tomllib.loads((CORE / "role_tools.toml").read_text(encoding="utf-8"))
    out: dict[str, list[str]] = {}
    for name, role in data.get("role", {}).items():
        if "when" in role and not truth(role["when"], namespace):
            continue
        tools = role.get("tools")
        ok = isinstance(tools, list) and bool(tools) and all(isinstance(t, str) and t.strip() for t in tools)
        if name in READ_ONLY_ROLES:
            out[name] = list(tools) if ok and set(tools) <= set(READ_ONLY) else list(READ_ONLY)
        elif ok:
            out[name] = list(tools) + _tools_if(name, role.get("tools_if", []), namespace)
        else:
            raise ValueError(f"core/role_tools.toml: role {name} needs `tools`, a non-empty list of text")
    out.setdefault("reviewer", list(READ_ONLY))  # every profile writes the reviewers
    return out


def build_context(profile: Profile, pack: Pack) -> dict[str, Any]:
    rules = resolve_rules(profile, pack)
    flags = profile_flags(profile, pack)
    answers = fill_defaults(profile.answers, flags)
    rule_dicts = [_rule_dict(r, pack) for r in rules]
    by_capability: dict[str, list[dict[str, Any]]] = {}
    for rule in rule_dicts:
        if rule["state"] == "prose-only":
            continue
        for check in rule["checks"]:
            by_capability.setdefault(check["capability"], []).append(
                {"rule": rule, "capability": check["capability"], "params": copy.deepcopy(check["params"])}
            )
    derived = dataclasses.asdict(derive(profile, flags=flags))
    return {
        "profile": profile.to_dict(),
        "answers": answers,
        "product_name": answers["A0"],
        "strictness": profile.strictness,
        "flags": flags,
        "roles": list(answers.get("A2", [])),
        "role_tools": role_tools(
            {
                "answers": answers,
                "flags": flags,
                "strictness": profile.strictness,
                "derived": derived,
                "github_checks": (profile.to_dict().get("identities") or {}).get("github_checks") is not False,  # R086
            }
        ),
        "modules": {
            "layers": copy.deepcopy(profile.modules["layers"]),
            "critical": profile.critical,
            "first": profile.modules["first"],
            "first_feature": profile.modules["first_feature"],
            "first_roles": profile.first_roles,  # whose menus show the first feature's screen
            # where that list came from: named (the owner's), flow (A3's words) or all (nothing names a role)
            "first_roles_from": first_roles_and_source(profile.answers, profile.modules)[1],
            # The first flow's part in each module (R070): the owner's confirmed list, and the word hints.
            "first_flow": [m for m in profile.modules.get("first_flow", []) if m != profile.modules["first"]],
            "first_flow_hints": [
                m
                for m in flow_hints(
                    profile.answers.get("A3"), [m for layer in profile.modules["layers"] for m in layer]
                )
                if m != profile.modules["first"] and m not in profile.modules.get("first_flow", [])
            ],
            # Each module's nevers, for its spec page (R067).
            "nevers": nevers_by_module(
                [n.to_dict() for n in profile.nevers], [m for layer in profile.modules["layers"] for m in layer]
            ),
        },
        "rules": rule_dicts,
        "checks_by_capability": dict(sorted(by_capability.items())),
        "derived": derived,
        "versions": dict(profile.versions),
        "limits": dict(profile.limits),
        "created": profile.created,
        "top_nevers": rules_tool().top_nevers(rule_dicts),  # the owner's nevers first (plan 08 T3)
        "images": dict(pack.images),
    }
