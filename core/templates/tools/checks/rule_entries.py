"""The stack-neutral half of the rule-test check (section 05: R-RULES and the owner's behaviour rules): what
docs/rules.md says of each behaviour rule against the tests there are. A pack's tools/checks/rule_test.py reads its own
stack's tests (`Tests`), says at its top what a table test and a wiring test are there, and hands them to `check` here.
Written by Rekha; standard library only."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import checklib
import registry
import stack
from report import Violation

CAPABILITY = "rule-test"
RULES_MD = "docs/rules.md"
MODULES = stack.MODULES
ORPHAN = "docs/rules.md has no behaviour rule for"
CASES = ("blocked", "allowed", "boundary")  # R050's three, for every entry point
EXTRA_CASES = ("retried",)
Report = Callable[..., None]


@dataclass(frozen=True)
class Wired:
    """A wiring test: the rule, the way in and the case a test says it is for, and what keeps it from
    being one that runs the real way in ([] when nothing does)."""

    rule: str
    entry: str
    case: str
    path: str
    line: int
    problems: tuple[str, ...]


@dataclass(frozen=True)
class Tests:
    """How a stack's tests are read, and how one is written there, for the messages."""

    runner: str  # what runs them: pytest
    tables: Callable[[Path, list[str]], dict[str, list[tuple[str, int, list[str]]]]]  # rule slug -> (path, line, wrong)
    wired: Callable[[Path, list[str]], list[Wired]]
    row_ids: Callable[[Path, str, int], list[str]]  # the cases of the table at that place
    is_module: Callable[[Path, str], bool]
    mark: Callable[[str, str, str], str]  # (rule, way in, case) -> the mark a wiring test carries
    goes_through: str  # how a wiring test goes through its way in
    ids_fix: str  # how a table's rows are named


def slug(rule_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", rule_id.lower()).strip("_")


def validate(instance: dict[str, Any]) -> None:
    if not isinstance(instance.get("every_way_in", False), bool):
        raise checklib.DataError(
            f"{checklib.data_path(CAPABILITY)}: {instance['rule']}: `every_way_in` is true or false. "
            "Fix: true where something is at stake (docs/facts.md)."
        )
    if instance.get("kind") == "registry":
        return
    module = instance.get("module")
    if not isinstance(module, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", module):
        raise checklib.DataError(
            f"{checklib.data_path(CAPABILITY)}: {instance['rule']}: a behaviour rule names its `module`. "
            'Fix: module = "orders".'
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    if instance.get("kind") == "registry":
        return [RULES_MD]
    return [f"{MODULES}/{instance['module']}/**"]


def ways_in(root: Path, module: str) -> list[str]:
    """The module's entry points, as tools/context_stack.py names them (the one resolver, plan 08 T0)."""
    tools = str(Path(__file__).resolve().parents[1])
    if tools not in sys.path:
        sys.path.append(tools)
    import context_stack  # tools/context_stack.py  # pyright: ignore[reportMissingImports]

    return context_stack.ways_in(root, module)


def shown(way: str) -> str:
    """`job:orders.send_due` as a message names it: `job orders.send_due`."""
    return way.replace(":", " ", 1)


def unwritten(rule_id: str, target: str, root: Path, tests_of: Tests) -> str | None:
    """Why `make rule-activate` can't switch the behaviour rule on for the module `target` yet: its table test
    isn't written, or isn't a table test that runs. None when it is (plan 08 T9, step 1)."""
    rule_slug = slug(rule_id)
    name = f"test_{rule_slug}_table"
    places = [
        (path, problems)
        for path, _, problems in tests_of.tables(root, checklib.checked(checklib.all_files(root))).get(rule_slug, [])
        if path.startswith(f"{MODULES}/{target}/")
    ]
    if not places:
        return f"there's no `{name}` in {MODULES}/{target} yet"
    if any(not problems for _, problems in places):
        return None
    path, problems = places[0]
    return f"`{name}` in {path} isn't a table test {tests_of.runner} runs: {'; '.join(problems)}"


# --- checking --------------------------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], root: Path, tests_of: Tests) -> list[Violation]:
    """Every run reads the whole registry and every table test (they are few)."""
    for instance in instances:
        validate(instance)
    entries: list[registry.Entry] = []
    error: registry.RegistryError | None = None
    if (root / RULES_MD).is_file():
        try:
            entries = registry.parse((root / RULES_MD).read_text(encoding="utf-8"))
        except registry.RegistryError as e:
            error = e
    states = {r["id"]: r["state"] for r in checklib.load_rules(root)}
    behaviour = {e.id: e for e in entries if any(cap == CAPABILITY and "module" in p for cap, p in e.checks)}
    own_running = {i["rule"] for i in instances if i.get("kind") != "registry"}
    # Each behaviour rule's module, as the data file has it (the profile wrote it; a pending rule's instance is
    # there too). docs/rules.md is the team's file: an entry can't point a rule at another module.
    declared = {
        i["rule"]: i["module"]
        for i in [*checklib.load_instances(CAPABILITY, root), *instances]
        if i.get("kind") != "registry" and isinstance(i.get("module"), str)
    }
    by_id = {e.id: e for e in entries}
    universe = checklib.checked(checklib.all_files(root))
    tests = tests_of.tables(root, universe)
    every = any(i.get("every_way_in") for i in instances)
    wired = tests_of.wired(root, universe) if every else []
    found: list[Violation] = []
    for instance in instances:
        every_way = bool(instance.get("every_way_in"))

        def broken(
            path: str,
            line: int | None,
            what: str,
            fix: str | None = None,
            rule: str = instance["rule"],
            default: str = instance["fix"],
        ) -> None:
            found.append(Violation(rule, path, line, what, fix or default))

        if error is not None:  # nothing else can be judged until the registry reads: say that alone
            if instance.get("kind") == "registry" or not any(i.get("kind") == "registry" for i in instances):
                broken(RULES_MD, error.line, error.message.split(" Fix: ")[0], error.message.split(" Fix: ")[-1])
            continue
        if instance.get("kind") == "registry":
            for rid, entry in sorted(behaviour.items()):
                if rid not in own_running and _module(entry) == declared.get(rid, _module(entry)):
                    _one(entry, states.get(rid), tests, root, broken, tests_of, every_way, wired)
            for rid, module in sorted(declared.items()):
                if rid not in own_running and (rid not in behaviour or _module(behaviour[rid]) != module):
                    _moved(rid, module, by_id.get(rid), broken)
            for test in wired:
                if test.rule not in behaviour:
                    broken(
                        test.path,
                        test.line,
                        f"this wiring test names {test.rule or 'no rule'}, which {ORPHAN}",
                        "name the rule the test is for, as docs/rules.md has it (the add-check skill says how)",
                    )
            known = {slug(rid) for rid in behaviour}
            for rule_slug, places in sorted(tests.items()):
                if rule_slug in known:
                    continue
                for path, line, _ in places:
                    broken(
                        path,
                        line,
                        f"`test_{rule_slug}_table` is a table test for a rule {ORPHAN}",
                        "name the test after its rule (test_<rule slug>_table), or add the rule (add-check skill)",
                    )
        elif (entry := behaviour.get(instance["rule"])) is None:
            broken(
                RULES_MD,
                None,
                f"docs/rules.md has no entry for {instance['rule']} with `rule-test (module ...)`",
                "write the rule's entry in docs/rules.md, like the entries around it",
            )
        elif _module(entry) != instance["module"]:
            _moved(instance["rule"], instance["module"], entry, broken)
        else:
            _one(
                entry,
                states.get(instance["rule"]),
                tests,
                root,
                broken,
                tests_of,
                every_way,
                wired,
            )
    return found


def _module(entry: registry.Entry) -> str:
    """The module a behaviour rule's entry names."""
    params = next(p for cap, p in entry.checks if cap == CAPABILITY and "module" in p)
    return params["module"] if isinstance(params["module"], str) else params["module"][0]


def _moved(rule_id: str, module: str, entry: registry.Entry | None, broken: Report) -> None:
    """A behaviour rule whose entry in docs/rules.md doesn't name the rule's module: the ways in it is asked about
    are that module's, so the entry can't say another (or say the rule has no test at all)."""
    broken(
        RULES_MD,
        entry.line if entry is not None else None,
        f"{rule_id}'s entry doesn't say `rule-test (module `{module}`)`, and {checklib.data_path(CAPABILITY)} has "
        f"{rule_id} as a behaviour rule of the module `{module}`",
        f"write its line as `- Capability: rule-test (module `{module}`)`. To move or retire the rule, change it "
        "in the profile, with the owner's decision (the add-check skill says how)",
        rule=rule_id,
    )


def _one(
    entry: registry.Entry,
    state: str | None,
    tests: dict[str, Any],
    root: Path,
    broken: Report,
    tests_of: Tests,
    every_way_in: bool = False,
    wired: list[Wired] | None = None,
) -> None:
    """One behaviour rule: its module exists; every table test of it is a real one, in its module;
    an active rule has one; a pending one whose module has a way in says why it is still pending; and
    with `every_way_in`, an active one is tested through each way in."""
    module = _module(entry)
    rule_slug = slug(entry.id)
    name = f"`test_{rule_slug}_table`"
    if not tests_of.is_module(root, module):
        broken(
            RULES_MD,
            entry.line,
            f"{entry.id} is a behaviour rule of the module `{module}`, which isn't in {MODULES}",
            "name the module the rule belongs to, as architecture/layers.toml names it",
        )
        return
    good = False
    for path, line, problems in tests.get(rule_slug, []):
        if not path.startswith(f"{MODULES}/{module}/"):
            problems = [*problems, f"it is outside its module, {MODULES}/{module}"]
        if problems:
            broken(path, line, f"{name} ({entry.id}) isn't a table test {tests_of.runner} runs: {'; '.join(problems)}")
        good = good or not problems
    if state == "active" and not good:
        broken(RULES_MD, entry.line, f"{entry.id} is a rule without a test: no {name} in {MODULES}/{module}")
    if state == "pending":
        _pending(entry, module, root, broken)
    elif state == "active" and every_way_in:
        _every_way_in(
            entry,
            module,
            root,
            broken,
            tests_of,
            wired or [],
            [(p, n) for p, n, problems in tests.get(rule_slug, []) if not problems],
        )


def pending_rules(root: Path, module: str) -> list[str]:
    """The module's behaviour rules that aren't switched on yet: a new way in is checked against each."""
    states = {rule["id"]: rule["state"] for rule in checklib.load_rules(root)}
    ours = [
        e.id
        for e in registry.parse((root / RULES_MD).read_text(encoding="utf-8"))
        if any(cap == CAPABILITY and "module" in params for cap, params in e.checks) and _module(e) == module
    ]
    return [rule for rule in ours if states.get(rule) == "pending"]


def _pending(entry: registry.Entry, module: str, root: Path, broken: Report) -> None:
    """A pending rule whose module has a way in it wasn't checked against (plan 08 T9)."""
    ways = ways_in(root, module)
    new = [w for w in ways if w not in (entry.checked or [])]
    if not new:
        return
    line = entry.lines.get("Entry points", entry.line)
    every = ", ".join(shown(w) for w in sorted(set(ways) | set(entry.checked or [])))
    broken(
        RULES_MD,
        line,
        f"{entry.id} is pending, and its module `{module}` has a way in it wasn't checked against: "
        f"{', '.join(shown(w) for w in new)}",
        f"if the rule applies to it, write its table test and switch the rule on: `make rule-activate "
        f"RULE={entry.id} TARGET={module}`. If it applies to none of "
        f"them, say that you looked: `- Entry points: none apply yet (checked: {every})` in its entry",
        rule=entry.id,
    )


def _every_way_in(
    entry: registry.Entry,
    module: str,
    root: Path,
    broken: Report,
    tests_of: Tests,
    wired: list[Wired],
    tables: list[tuple[str, int]],
) -> None:
    """An active behaviour rule where something is at stake: every way in accounted for, three wiring
    tests per entry point, and a table with blocked, allowed and boundary rows (R050)."""
    cases = CASES[:2] if entry.no_boundary else CASES
    named = entry.entry_points
    if named is None:
        broken(
            RULES_MD,
            entry.line,
            f"{entry.id} has no `- Entry points:` line, so nothing says which ways in it is tested through",
            "write it after `- Why:`: the module's ways in the rule applies to (job `orders.send_due`; endpoint "
            "`POST /api/orders`), or `none yet` while the module has none",
        )
    ways = ways_in(root, module)
    at = entry.lines.get("Entry points", entry.line)
    has = ", ".join(shown(w) for w in ways) or "none yet"
    for way in named or []:
        if way not in ways:
            broken(
                RULES_MD,
                at,
                f"{entry.id}'s `- Entry points:` line names {shown(way)}, which isn't a way in of `{module}` "
                f"(it has: {has})",
                "name it as it is now (a job or a route may have been renamed), or take it off the line",
            )
    na_at = entry.lines.get("Not applicable", at)
    for way in entry.not_applicable:
        if way not in ways:
            broken(
                RULES_MD,
                na_at,
                f"{entry.id}'s `- Not applicable:` names {shown(way)}, which isn't a way in of `{module}` "
                f"(it has: {has})",
                "take it off the line (the way in is gone), or name it as it is now",
            )
    for way in ways:
        if named is not None and way not in named and way not in entry.not_applicable:
            broken(
                RULES_MD,
                at,
                f"the module `{module}` has a way in {entry.id} doesn't account for: {shown(way)}",
                f"if the rule applies to it, add it to `- Entry points:` with its {', '.join(cases)} wiring tests; "
                f"if not, add it to `- Not applicable:` with why: {shown(way)} (<why it can't break the rule>)",
            )
    mine = [t for t in wired if t.rule == entry.id]
    for test in mine:
        if test.entry not in (named or []):
            broken(
                test.path,
                test.line,
                f"this wiring test names the entry {shown(test.entry) or 'nothing'}, which {entry.id}'s "
                "`- Entry points:` line doesn't have",
                "name an entry point the line has, or add the way in to the line",
            )
        elif test.problems:
            broken(
                test.path,
                test.line,
                f"this wiring test of {entry.id} isn't one that runs the real way in: {'; '.join(test.problems)}",
                f"{tests_of.goes_through}, assert what the rule says, and don't skip it",
            )
    for way in named or []:
        if way not in ways:
            continue
        have = {t.case for t in mine if t.entry == way and not t.problems}
        for case in cases:
            if case not in have:
                broken(
                    RULES_MD,
                    at,
                    f"no `{case}` case for {shown(way)}",
                    f"write it: {tests_of.mark(entry.id, way, case)} on a test that goes through the way in"
                    + (", or, for a rule with no edge, `- Boundary: none (<why>)`" if case == "boundary" else ""),
                )
    for path, line in tables:
        ids = tests_of.row_ids(root, path, line)
        missing = [case for case in cases if not any(i.startswith(case) for i in ids)]
        if missing:
            listed = (
                ", ".join(f"`{c}`" for c in missing[:-1]) + (" or " if len(missing) > 1 else "") + f"`{missing[-1]}`"
            )
            broken(
                path,
                line,
                f"`test_{slug(entry.id)}_table` ({entry.id}) has no row whose id starts with {listed}",
                tests_of.ids_fix
                + ("; a rule with no edge says `- Boundary: none (<why>)`" if "boundary" in missing else ""),
            )
