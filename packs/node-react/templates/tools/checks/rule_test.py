"""The rule-test check: every behaviour rule in docs/rules.md has its table test, in its module, and the test is a real
table that Vitest runs (section 05: R-RULES and the owner's behaviour rules).

A behaviour rule's entry says `- Capability: rule-test (module `orders`)`. Its table test is in a .test.ts file of
backend/modules/<module>/, and its title starts with `test_<rule slug>_table` (R-NEVER-3 is r_never_3):

    test.each([
      ["blocked at 10 pm", "22:00", false],
      ["allowed at noon", "12:00", true],
      ["boundary at 9 pm", "21:00", true],
    ])("test_r_never_3_table: %s", (_, time, allowed) => {
      expect(mayText(time)).toBe(allowed);
    });

It has at least one row, it calls `expect`, and nothing skips it. A pending rule whose test isn't written yet stays
pending, until its module has a way in (`make context MODULE=...` lists them): then the rule is switched on
(`make rule-activate`), or its entry says it was looked at: `- Entry points: none apply yet (checked: job
orders.expire_unpaid, ...)`, naming every way in there is.

With `every_way_in` (where something is at stake), an active rule is also tested through each real way in. Its entry has
an `- Entry points:` line, and every way in of its module is on it or on `- Not applicable:` with a reason. Each has a
wiring test for each case, `blocked`, `allowed` and `boundary` (`retried` may be added), whose title says `wired`, the
rule, the way in and the case:

    test("wired R-NEVER-9 job:reminders.send_due blocked", async () => { ... await runJob("reminders.send_due") ... });

It goes through that way in, in the test itself: `runJob("reminders.send_due")` for a job, `runLater("<name>")` for a
later action, `notify(db, "payment.failed", ...)` for an event, and for an endpoint the route's method on `client()` or
`clientAs(...)` with its path written out (`.post(`/api/reminders/${reminder.id}/send`)`). It asserts something, has no
bare `return`, and its file doesn't import the module's logic.ts. The table test has a row whose first text starts with
each case. `- Boundary: none (<reason>)` lifts the boundary case in both places.

Each [[instance]] in tools/checks/rule_test.toml is the registry (`kind = "registry"`, R-RULES) or one behaviour rule
(`module`), with `message`, `fix` and `every_way_in`. The registry and the tests are read whole on every run. Written by
Rekha; standard library only, plus the repo's own TypeScript."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import checklib
import rule_entries
import tsfacts
from report import Violation
from rule_entries import CASES, EXTRA_CASES, MODULES, Wired, pending_rules, shown, slug, targets, validate, ways_in

__all__ = [
    "CAPABILITY",
    "check",
    "pending_rules",
    "planted",
    "table_tests",
    "targets",
    "unwritten",
    "validate",
    "ways_in",
]

CAPABILITY = rule_entries.CAPABILITY
SETUP = f"{tsfacts.BACKEND}/tests/setup.ts"
TABLE = re.compile(r"test_(r_[a-z0-9_]+)_table\b")
WIRED = re.compile(r"wired (\S+) (.+) (\S+)")
TEST = re.compile(r"(?:test|it)(?:\.(?!each|for)\w+)*(?:\.(?:each|for)\(.*\))?", re.DOTALL)
OFF = re.compile(r"\.(?:skip|skipIf|runIf|todo|fails|only)\b")
Call = dict[str, Any]


def _tests(root: Path, files: list[str], word: str) -> list[tuple[str, tsfacts.Facts, Call, str]]:
    """(file, its facts, the call, its title) for each `test(...)` of the backend whose title has `word`."""
    wanted = []
    for rel in files:
        if rel.startswith(f"{tsfacts.BACKEND}/") and rel.endswith(".ts"):
            if word in (root / rel).read_text(encoding="utf-8", errors="replace"):
                wanted.append(rel)
    return [
        (rel, facts, call, title)
        for rel, facts in tsfacts.read(root, wanted).items()
        for call in facts["calls"]
        if TEST.fullmatch(call["callee"]) and call["args"] and (title := tsfacts.text_of(call["args"][0], facts))
    ]


def _body(call: Call) -> dict[str, Any]:
    return next((arg for arg in call["args"] if arg.get("function")), {})


def _within(facts: tsfacts.Facts, call: Call) -> list[Call]:
    """The calls inside a test."""
    return [
        c
        for c in facts["calls"]
        if call["line"] <= c["line"] and c["end"] <= call["end"] and len(c["inside"]) > len(call["inside"])
    ]


def _problems(rel: str, facts: tsfacts.Facts, call: Call) -> list[str]:
    """What keeps a test from being one that Vitest runs, and that checks something."""
    out = []
    if not rel.endswith(".test.ts"):
        out.append("Vitest never collects it (it has to be in a .test.ts file)")
    around = [
        c for c in facts["calls"]
        if re.match(r"(?:describe|suite)\b", c["callee"]) and c["line"] <= call["line"] and call["end"] <= c["end"] and c is not call  # noqa: E501
    ]  # fmt: skip
    if not call["top"] and not any(c["top"] for c in around):
        out.append("it is inside something else than a `describe`, so it may never run")
    options = [a["object"] for c in [call, *around] for a in c["args"] if "object" in a]
    inside = _within(facts, call)
    if (
        any(OFF.search(c["callee"].partition("(")[0]) for c in [call, *around])
        or any({"skip", "todo", "fails", "only"} & set(given) for given in options)
        or any(c["method"] == "skip" for c in inside)
    ):
        out.append("it is skipped or marked to fail")
    if _body(call).get("stops"):
        out.append("it has a bare `return`, so what follows may never run")
    if not any(re.match(r"expect\b", c["callee"]) for c in inside):
        out.append("it never calls `expect`")
    return out


def _table(facts: tsfacts.Facts, call: Call) -> list[dict[str, Any]] | None:
    """The rows of `test.each(rows)(...)`; None when it isn't a table, [] when it has no rows."""
    for c in facts["calls"]:
        if (
            c["line"] == call["line"]
            and re.fullmatch(r"(?:test|it)(?:\.\w+)*\.(?:each|for)", c["callee"])
            and c["args"]
        ):
            given = c["args"][0]
            if "name" in given:
                given = facts["defines"].get(given["name"], {}).get("value", given)
            return given["list"] if "list" in given else [given]
    return None


def table_tests(root: Path, files: list[str]) -> dict[str, list[tuple[str, int, list[str]]]]:
    """{rule slug: [(path, line, what is wrong with it)]} for each `test_<slug>_table`."""
    found: dict[str, list[tuple[str, int, list[str]]]] = {}
    for rel, facts, call, title in _tests(root, files, "_table"):
        if not (m := TABLE.match(title)):
            continue
        rows, problems = _table(facts, call), _problems(rel, facts, call)
        if rows is None:
            problems.append("it isn't a table (`test.each([...])(...)`)")
        elif not rows:
            problems.append("its table has no rows")
        found.setdefault(m[1], []).append((rel, call["line"], problems))
    return found


def row_ids(root: Path, path: str, line: int) -> list[str]:
    """The first text of each row of the table test at `path:line`."""
    facts = tsfacts.read(root, [path])[path]
    call = next(
        c
        for c in facts["calls"]
        if c["line"] == line and TABLE.match(tsfacts.text_of((c["args"] or [None])[0], facts) or "")
    )
    ids = []
    for row in _table(facts, call) or []:
        cells = row.get("list") or list(row.get("object", {}).values()) or [row]
        ids.append(next((cell["text"] for cell in cells if "text" in cell), ""))
    return ids


def test_id(root: Path, path: str, line: int) -> str | None:
    """The test at `path:line`, as `tools/verify.py --evidence` takes it; of a table, its title as it is written."""
    facts = tsfacts.read(root, [path])[path]
    called = (c for c in facts["calls"] if c["line"] == line and TEST.fullmatch(c["callee"]) and c["args"])
    title = next((text for c in called if (text := tsfacts.text_of(c["args"][0], facts))), None)
    return f"{path}::{title}" if title else None


def _not_through(rel: str, facts: tsfacts.Facts, call: Call, entry: str) -> str | None:
    """Why the test doesn't go through the way in `entry`; None when the test itself calls it."""
    kind, _, name = entry.partition(":")
    inside = _within(facts, call)
    helper, at = {"job": ("runJob", 0), "later": ("runLater", 0), "event": ("notify", 1)}.get(kind, (None, 0))
    if helper:
        for c in inside:
            named = tsfacts.origin(rel, facts, c["callee"])[1].split(".")[-1] == helper
            if named and len(c["args"]) > at and tsfacts.text_of(c["args"][at], facts) == name:
                return None
        said = f'notify(db, "{name}", ...)' if kind == "event" else f'{helper}("{name}")'
        return f"it never runs {shown(entry)}: it calls {said} in the test itself, with the name written out"
    if kind != "endpoint":
        return None  # not a way in's name: said where the entry is looked up
    method, _, path = name.partition(" ")
    route = re.compile("[^/?#]+".join(re.escape(part) for part in re.split(r":\w+", path)) + r"(?:\?.*)?", re.DOTALL)
    clients = any(
        tsfacts.target(rel, e["from"]) == SETUP and {"client", "clientAs"} & {r for r, _ in e["names"]}
        for e in facts["imports"]
    )
    for c in inside if clients else ():
        first = c["args"][0] if c["args"] else {}
        text = "1".join(first["template"]) if "template" in first else tsfacts.text_of(first, facts)
        if c["method"] == method.lower() and text is not None and route.fullmatch(text):
            return None
    return (
        f'it never calls {shown(entry)}: it calls .{method.lower()}("{path}") on client() or clientAs(...) in the test '
        "itself, with the path written out (a template for its parameters)"
    )


def wiring_tests(root: Path, files: list[str]) -> list[Wired]:
    """Every test whose title starts with `wired `."""
    found = []
    for rel, facts, call, title in _tests(root, files, "wired "):
        if not title.startswith("wired "):
            continue
        problems = _problems(rel, facts, call)
        m = WIRED.fullmatch(title)
        if m is None:
            problems.append("its title isn't `wired <rule> <way in> <case>`")
        rule, entry, case = m.groups() if m else ("", "", "")
        entry = re.sub(r"^(?:endpoint )?(?=[A-Z]+ /)", "endpoint:", entry)  # however its title writes it
        if case and case not in CASES + EXTRA_CASES:
            problems.append(f"`{case}` isn't a case (they are {', '.join(CASES + EXTRA_CASES)})")
        if _table(facts, call) == []:
            problems.append("it is a table of no rows, so it never runs")
        if entry and (missed := _not_through(rel, facts, call, entry)):
            problems.append(missed)
        if logic := next(
            (e["from"] for e in facts["imports"] if e["from"].endswith("/logic.ts") and not e["type"]), None
        ):
            problems.append(f"its file imports the module's logic (`{logic}`): it must go through the way in")
        found.append(Wired(rule, entry, case, rel, call["line"], tuple(problems)))
    return found


TESTS = rule_entries.Tests(
    runner="Vitest",
    tables=table_tests,
    wired=wiring_tests,
    row_ids=row_ids,
    is_module=lambda root, module: (root / MODULES / module / "api.ts").is_file(),
    mark=lambda rule, way, case: f'the title "wired {rule} {way} {case}"',
    goes_through='go through clientAs(...) for an endpoint, runJob("<job>") for a job or runLater("<name>") for a later action',  # noqa: E501
    ids_fix='start each row with its case as text: ["blocked at 10 pm", ...]',
)


def unwritten(rule_id: str, target: str, root: Path = checklib.ROOT) -> str | None:
    return rule_entries.unwritten(rule_id, target, root, TESTS)


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    return rule_entries.check(instances, root, TESTS)


HEAD = 'import { expect, test } from "vitest";\n\n'


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """Table tests that prove nothing. They go in files Vitest doesn't collect where that is enough to break the
    rule."""
    validate(instance)
    tag = f"_planted_{slug(instance['rule'])}_{n}"
    if instance.get("kind") == "registry":  # a table test for no rule
        text = f'test.each([["blocked", 1]])("test_r_planted_{n}_table: %s", (_, row) => {{\n  expect(row).toBe(1);\n}});\n'  # noqa: E501
        return {f"{MODULES}/core/tests/{tag}.ts": HEAD + text}
    at, name = f"{MODULES}/{instance['module']}/tests/{tag}", f"test_{slug(instance['rule'])}_table"
    files = {
        f"{at}.ts": f'import {{ test }} from "vitest";\n\ntest("{name}", () => undefined);\n',
        f"{at}_skipped.test.ts": f'{HEAD}test.skip.each([])("{name}: %s", (row) => {{\n  expect(row).toBe(1);\n}});\n',
    }
    if instance.get("every_way_in"):  # a wiring test that proves nothing: a way in that isn't there
        entry = f"job:{instance['module']}.planted_{n}"
        files[f"{at}_wired.test.ts"] = (
            f'import {{ test }} from "vitest";\n\ntest("wired {instance["rule"]} {entry} blocked", () => undefined);\n'
        )
    return files
