"""The rule list as health reads it, and what each rule in force needs as its proof.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, NoReturn

from health import gitread
from health.model import Finding, Status
from health.proof import Triple
from health.repo import Repo, RepoFileError

RULES_JSON = "tools/checks/rules.json"
CHECKLIB = "tools/checks/checklib.py"
BEHAVIOUR = "rule-test"
TOOL_S = 300


@dataclass(frozen=True)
class Kinds:
    """Which capabilities this repo's checks run, and which the guard holds (tools/checks/checklib.py)."""

    checked: frozenset[str]
    elsewhere: frozenset[str]


def unreadable(exc: Exception, rel: str) -> NoReturn:
    """A checker's own complaint about its data (its message ends with `Fix: …`), as a finding."""
    what, _, fix = str(exc).partition(" Fix: ")
    raise RepoFileError(rel, what.rstrip("."), fix.rstrip(".") or f"put {rel} back from git") from None


def is_data_error(exc: Exception) -> bool:
    return type(exc).__name__ in ("DataError", "RulesError", "RegistryError", "ConfigError")


def kinds(repo: Repo) -> Kinds:
    lib = repo.tool(CHECKLIB)
    return Kinds(frozenset(lib.CHECKED), frozenset(lib.ELSEWHERE))


def rows(repo: Repo) -> list[dict[str, Any]]:
    """tools/checks/rules.json, read by the checks' own reader."""

    def work() -> list[dict[str, Any]]:
        lib = repo.tool(CHECKLIB)
        try:
            return lib.load_rules(repo.root)
        except Exception as exc:
            if not is_data_error(exc) and not isinstance(exc, OSError | ValueError):
                raise
            return unreadable(exc, RULES_JSON)

    return repo.once("rules.json", work)


def every_way_in(repo: Repo) -> bool:
    """Whether something is at stake here, so each behaviour rule is also tested through every way in."""

    def work() -> bool:
        found = repo.tool(CHECKLIB).load_instances(BEHAVIOUR, repo.root)
        return any(i.get("every_way_in") for i in found)

    try:
        return bool(repo.once("every-way-in", work))
    except Exception as exc:
        if not is_data_error(exc):
            raise
        return unreadable(exc, repo.tool(CHECKLIB).data_path(BEHAVIOUR))


def active(repo: Repo) -> list[dict[str, Any]]:
    return [r for r in rows(repo) if r["state"] == "active"]


def is_behaviour(row: dict[str, Any], capability: str) -> bool:
    """The owner's own behaviour rule; R-RULES, with the same capability, checks the others and has no table."""
    return capability == BEHAVIOUR and row.get("source") == "never"


def required(rules: Iterable[dict[str, Any]], every_way: bool, kinds: Kinds) -> set[Triple]:
    """Every proof the rules in force need: (rule id, capability, proof type). A capability in neither of the
    checks' lists still needs its planted test, which nothing runs, so the rule is reported, never left out."""
    need: set[Triple] = set()
    for row in rules:
        if row["state"] != "active":
            continue
        for capability in row["capabilities"]:
            if capability in kinds.checked or capability not in kinds.elsewhere:
                need.add((row["id"], capability, "planted"))
            if is_behaviour(row, capability):
                need.add((row["id"], capability, "table"))
                if every_way:
                    need.add((row["id"], capability, "wiring"))
    return need


def put_back(repo: Repo, rel: str) -> str:
    command = gitread.restore(repo, rel)
    return f"put it back: `{command}`" if command else "re-render the repo (`rekha render`), which writes it again"


def decided(repo: Repo, rel: str) -> bool:
    """Whether a current decision that quotes the owner names this file."""

    def work() -> list[str]:
        tool = repo.tool("tools/decision.py")
        found = tool.load_all(repo.root)
        gone = tool.replaced_by(found)
        return [d.changed for d in found if d.words and d.id not in gone]

    return any(rel in changed for changed in repo.once("decided", work))


_BROKEN = re.compile(r"^(R-[A-Z0-9-]+) broken in (.+?): (.*)$")


def tool_findings(repo: Repo, id_: str, area: str, level: int, *argv: str, stopped: Status = "fail") -> list[Finding]:
    """One of the repo's checkers, run: each problem it prints (section 05's shape) as a finding with its own fix.
    One that ended without naming a problem is `stopped`: the checkers of level 3 use programs that may not be
    installed here, which is "couldn't be checked", not a failure."""
    done, where = repo.script(*argv, timeout=TOOL_S), argv[0]
    if done.returncode == 0:
        return []
    out = read_findings(done.stdout, id_, area, level)
    if out:
        return out
    said = " ".join((done.stderr.strip() or done.stdout.strip()).split())
    what, _, fix = said.partition(" Fix: ")
    why = "it didn't finish in time" if done.timed_out else what[:300].rstrip(".") or f"exit code {done.returncode}"
    return [
        Finding(
            id_,
            area,
            level,
            stopped,
            f"the check itself stopped: {why}",
            where,
            fix.rstrip(".") or put_back(repo, where),
        )
    ]


def read_findings(text: str, id_: str, area: str, level: int) -> list[Finding]:
    """The problems a checker printed, each in section 05's shape, as findings."""
    out: list[Finding] = []
    for block in re.split(r"\n(?=R-[A-Z0-9-]+ broken in )", text.strip()):
        head, _, fix = " ".join(block.split()).partition(" Fix: ")
        if m := _BROKEN.match(head):
            fix = fix.split(" Why: docs/rules.md")[0].rstrip(".")
            what = f"{m.group(1)}: {m.group(3).rstrip('.')}"
            out.append(Finding(id_, area, level, "fail", what, m.group(2), fix or "undo the change"))
    return out
