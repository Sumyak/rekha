"""The rule-test check: every behaviour rule in docs/rules.md has its table test, in its module, and
the test is a real table that pytest runs (section 05: R-RULES and the owner's behaviour rules).

A behaviour rule's entry says `- Capability: rule-test (module `orders`)`. Its table test is a test
function named `test_<rule slug>_table` (R-NEVER-3 -> `test_r_never_3_table`) under
backend/modules/<module>/ that:
- is in a file pytest collects (test_*.py), at the top of it or in a Test* class;
- is parametrized with `pytest.mark.parametrize` over at least one row, written out or named;
- asserts something (an `assert` of more than a fixed value, or `pytest.raises`);
- isn't skipped or marked to fail (by a mark, `unittest.skip`, or `pytest.skip()` in its body), and
  neither is its class, its file, or every row of its table.

Each [[instance]] in tools/checks/rule_test.toml is one of:
    kind = "registry"  (R-RULES) docs/rules.md reads cleanly; every behaviour rule names a module
                       that exists; an active one has its table test; every table test of a rule is
                       a real one; and every `test_r_..._table` belongs to a behaviour rule. A rule
                       whose own instance runs in the same check is left to that instance.
    module = "<m>"     one behaviour rule (the owner's): its table test in backend/modules/<m>/.
and its `message`, `fix` and `every_way_in` (true where something is at stake). A pending rule whose test isn't written
yet isn't broken: it stays pending until the test lands (SQ7).

What forces a rule's first activation (plan 08 T9): once a pending rule's module has a
way in (`tools/context_stack.py`'s ways_in: a route, a job, a later action, an event handler, a management
command), the rule fails until it is switched on (`make rule-activate`) or its entry says it was looked at
and applies to none of them:
`- Entry points: none apply yet (checked: job orders.expire_unpaid, ...)`, naming every way in there is.

With `every_way_in`, an active behaviour rule is also tested through each real way in (R050). Its entry has an
`- Entry points:` line, and every way in of its module is on it or on `- Not applicable:` with a reason
(a name either line gives must be a way in that exists). Each entry point has a wiring test for each
case, `blocked`, `allowed` and `boundary` (`retried` may be added):

    @harness.wired("R-NEVER-9", entry="job:reminders.send_due", case="blocked")
    def test_r_never_9_wired_job_blocked(run_job, fake_sms, clock): ...

which runs: pytest collects it, nothing skips it (a mark, a mark kept under another name, a table of no
rows, a later test of the same name, a `return` before its end), and it asserts something. It goes through
the way in it names, in the test itself: `run_job("reminders.send_due")` for a job or a later action, and
for an endpoint the route's method on `client` or `client_as(role)` with the route's path written out
(`.post(f"/api/reminders/{reminder.id}/send")`), for an event handler `notify("payment.failed", ...)` and for a
management command `call_command("send_due_reminders")`, the name written out. The mark alone proves nothing:
a test that carries a way in's name and never calls it covers no case. It has one mark (one case per test),
and it doesn't reach the module's `logic` (its `adapters`, for the fakes, are fine). The table test has a row
whose id starts with each case. `- Boundary: none (<reason>)` lifts the boundary case in both places.

A behaviour rule's module is the one its instance in tools/checks/rule_test.toml names (the profile wrote
it). docs/rules.md is the team's file, so an entry that names another module, or no `rule-test` at all,
fails: it can't point the rule away from the ways in it is asked about.

The registry and the tests are read whole on every run (they are small), so a deleted test shows
even when only docs/rules.md changed. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import checklib
import registry
from report import Violation

CAPABILITY = "rule-test"
RULES_MD = "docs/rules.md"
MODULES = "backend/modules"
TABLE = re.compile(r"test_(r_[a-z0-9_]+)_table")
COLLECTED = re.compile(r"test_[^/]*\.py")  # the repo's pytest `python_files` (planted tests aside)
SKIPS = {"skip", "skipif", "xfail"}
UNITTEST_SKIPS = {"skip", "skipIf", "skipUnless", "expectedFailure"}
ORPHAN = "docs/rules.md has no behaviour rule for"
CASES = ("blocked", "allowed", "boundary")  # R050's three, for every entry point
EXTRA_CASES = ("retried",)
ENTRY_FIXTURES = ("client", "client_as", "run_job")
# The ways in a test goes through by calling them by name, with no fixture (plan 08 T4): an event handler runs
# when the test calls `notify("<event>", ...)`, a management command when it calls `call_command("<name>")`.
CALLED_WAYS = {"event": "notify", "command": "call_command"}

Report = Callable[..., None]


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


# --- the table tests ---------------------------------------------------------------------------------------------


def _marks(decorators: list[ast.expr]) -> list[tuple[str, ast.expr]]:
    """(mark name, the decorator) for each `@pytest.mark.<name>`, `@mark.<name>` or bare `@<name>`."""
    out = []
    for deco in decorators:
        target = deco.func if isinstance(deco, ast.Call) else deco
        if isinstance(target, ast.Attribute) and (
            (isinstance(target.value, ast.Attribute) and target.value.attr == "mark")
            or (isinstance(target.value, ast.Name) and target.value.id == "mark")
        ):
            out.append((target.attr, deco))
        elif isinstance(target, ast.Name) and target.id in SKIPS | {"parametrize"}:
            out.append((target.id, deco))
        elif isinstance(target, ast.Attribute) and target.attr in UNITTEST_SKIPS:
            out.append(("skip", deco))  # @unittest.skip("later")
    return out


def _skips_itself(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """`pytest.skip(...)`, `pytest.xfail(...)` or `self.skipTest(...)` called in the test's own body."""
    for statement in fn.body:  # the body only: a mark on one row of the table is not the test skipping
        for node in ast.walk(statement):
            func = node.func if isinstance(node, ast.Call) else None
            if isinstance(func, ast.Attribute) and func.attr in ("skip", "xfail", "skipTest"):
                return True
    return False


def _row_skipped(row: ast.expr) -> bool:
    """`pytest.param(..., marks=pytest.mark.skip)` (one mark or a list of them)."""
    if not (isinstance(row, ast.Call) and isinstance(row.func, ast.Attribute | ast.Name)):
        return False
    if (row.func.attr if isinstance(row.func, ast.Attribute) else row.func.id) != "param":
        return False
    for keyword in row.keywords:
        if keyword.arg == "marks":
            marks = keyword.value.elts if isinstance(keyword.value, ast.List | ast.Tuple) else [keyword.value]
            return any(name in SKIPS for name, _ in _marks(marks))
    return False


def _assigned(node: ast.stmt) -> tuple[list[str], ast.expr] | None:
    """(the names, the value) of `a = value` or `a: T = value`; None for any other statement."""
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)], node.value
    if isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
        return [node.target.id], node.value
    return None


def _file_skips(tree: ast.Module) -> bool:
    """`pytestmark = pytest.mark.skip(...)` (alone or in a list, annotated or not), `pytest.skip(...)` at the top
    of the file, or `pytest.importorskip(...)` there (its result kept or not)."""
    for node in tree.body:
        called = ("skip", "importorskip")
        value = node.value if isinstance(node, ast.Expr) else None
        if (assigned := _assigned(node)) is not None:
            names, value = assigned
            called = ("importorskip",)  # `later = pytest.mark.skip(...)` skips only what carries `@later`
            if "pytestmark" in names:
                values = value.elts if isinstance(value, ast.List | ast.Tuple) else [value]
                if any(name in SKIPS for name, _ in _marks(values)):
                    return True
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute) and value.func.attr in called:
            return True
    return False


def _skip_names(tree: ast.Module) -> set[str]:
    """The names the file gives a skipping mark: `later = pytest.mark.skip(reason="later")`."""
    found: set[str] = set()
    for node in tree.body:
        if (assigned := _assigned(node)) is not None and any(name in SKIPS for name, _ in _marks([assigned[1]])):
            found |= set(assigned[0])
    return found


def _skipped_by_name(decorators: list[ast.expr], names: set[str]) -> bool:
    """`@later` (or `@later(...)`), where the file says `later = pytest.mark.skip(...)`."""
    for deco in decorators:
        target = deco.func if isinstance(deco, ast.Call) else deco
        if isinstance(target, ast.Name) and target.id in names:
            return True
    return False


def _switched_off(body: list[ast.stmt]) -> bool:
    """`__test__ = False` in a file or a class: pytest collects nothing from it."""
    for node in body:
        named = isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__test__" for t in node.targets
        )
        if named and isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and not node.value.value:
            return True
    return False


def _rows(values: ast.expr, tree: ast.Module) -> int | None:
    """How many rows of a table run: a list, tuple or set written out, or a name the file assigns one
    to, less the rows marked to skip. None when it is built another way (a function call), which
    counts as rows."""
    if isinstance(values, ast.Name):
        wanted = values.id
        for node in tree.body:
            if isinstance(node, ast.Assign):
                names, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                names, value = [node.target], node.value
            else:
                continue
            if any(isinstance(t, ast.Name) and t.id == wanted for t in names):
                values = value
    if isinstance(values, ast.List | ast.Tuple | ast.Set):
        return sum(1 for row in values.elts if not _row_skipped(row))
    return None


def _written_rows(values: ast.expr, tree: ast.Module) -> bool:
    """Whether the table has any row written out (so "no rows run" means "every row is skipped")."""
    if isinstance(values, ast.Name):
        wanted = values.id
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == wanted for t in node.targets):
                values = node.value
    return isinstance(values, ast.List | ast.Tuple | ast.Set) and bool(values.elts)


def _asserts(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert) and not isinstance(node.test, ast.Constant):
            return True  # `assert True` asserts nothing
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "raises":
            return True
    return False


def problems_of(
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
    tree: ast.Module,
    path: str,
    collected: bool,
    cls: ast.ClassDef | None = None,
) -> list[str]:
    """What keeps a `test_<slug>_table` from being a table test pytest runs ([] when it is one)."""
    problems = []
    if not collected:
        problems.append("pytest never collects it (it must be at the top of a test_*.py file, or in a Test* class)")
    marks = _marks(fn.decorator_list)
    around = _marks(cls.decorator_list) if cls is not None else []
    by_name = _skipped_by_name(
        [*fn.decorator_list, *(cls.decorator_list if cls is not None else [])], _skip_names(tree)
    )
    if any(name in SKIPS for name, _ in [*marks, *around]) or by_name or _file_skips(tree) or _skips_itself(fn):
        problems.append("it is skipped or marked to fail")
    tables = [deco for name, deco in marks if name == "parametrize" and isinstance(deco, ast.Call)]
    if not tables:
        problems.append("it isn't a table (no @pytest.mark.parametrize with rows)")
    for deco in tables:
        values = (
            deco.args[1] if len(deco.args) > 1 else next((k.value for k in deco.keywords if k.arg == "argvalues"), None)
        )
        if values is not None and _rows(values, tree) == 0:
            skipped = _written_rows(values, tree)
            problems.append("every row of its table is skipped" if skipped else "its table has no rows")
    if not _asserts(fn):
        problems.append("it asserts nothing")
    return problems


def table_tests(root: Path, files: list[str]) -> dict[str, list[tuple[str, int, list[str]]]]:
    """rule slug -> [(path, line, problems)] for every `test_r_<...>_table` function in backend's Python."""
    found: dict[str, list[tuple[str, int, list[str]]]] = {}
    for rel in files:
        if not rel.startswith("backend/") or not rel.endswith(".py"):
            continue
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if "_table" not in text:
            continue
        tree = checklib.parse(text)
        if tree is None:
            continue
        good_file = bool(COLLECTED.fullmatch(rel.rsplit("/", 1)[-1])) and not _switched_off(tree.body)
        top = set(map(id, tree.body))
        in_class = {
            id(item): cls
            for cls in tree.body
            if isinstance(cls, ast.ClassDef) and cls.name.startswith("Test") and not _switched_off(cls.body)
            for item in cls.body
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and (m := TABLE.fullmatch(node.name)):
                collected = good_file and (id(node) in top or id(node) in in_class)
                problems = problems_of(node, tree, rel, collected, in_class.get(id(node)))
                found.setdefault(m.group(1), []).append((rel, node.lineno, problems))
    return found


def _ids(deco: ast.Call, tree: ast.Module) -> list[str]:
    """The row ids of a parametrize: `pytest.param(..., id="blocked-at-10pm")`, and `ids=[...]` written out."""
    out: list[str] = []
    for keyword in deco.keywords:
        if keyword.arg == "ids" and isinstance(keyword.value, ast.List | ast.Tuple):
            out += [e.value for e in keyword.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    values = (
        deco.args[1] if len(deco.args) > 1 else next((k.value for k in deco.keywords if k.arg == "argvalues"), None)
    )
    if isinstance(values, ast.Name):
        wanted = values.id
        for node in tree.body:
            if isinstance(node, ast.Assign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Name) and t.id == wanted for t in targets):
                    values = node.value
    if isinstance(values, ast.List | ast.Tuple | ast.Set):
        for row in values.elts:
            if isinstance(row, ast.Call) and not _row_skipped(row):
                for keyword in row.keywords:
                    if keyword.arg == "id" and isinstance(keyword.value, ast.Constant):
                        out.append(str(keyword.value.value))
    return out


def row_ids(root: Path, path: str, line: int) -> list[str]:
    """The row ids of the table test whose `def` is at `path:line`."""
    tree = checklib.parse((root / path).read_text(encoding="utf-8", errors="replace"))
    if tree is None:
        return []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.lineno == line:
            return [
                i
                for name, deco in _marks(node.decorator_list)
                if name == "parametrize" and isinstance(deco, ast.Call)
                for i in _ids(deco, tree)
            ]
    return []


@dataclass(frozen=True)
class Wired:
    """A wiring test: `@harness.wired(rule, entry=..., case=...)` on a test function, and what keeps it from
    being one that runs the real way in ([] when nothing does)."""

    rule: str
    entry: str
    case: str
    path: str
    line: int
    problems: tuple[str, ...]


def _wired_args(deco: ast.expr) -> tuple[str, str, str] | None | bool:
    """(rule, entry, case) of a `@wired(...)` / `@harness.wired(...)` decorator; None when it isn't one, False
    when one of the three isn't written out as text."""
    if not isinstance(deco, ast.Call):
        return None
    func = deco.func
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
    if name != "wired":
        return None
    given: dict[str, ast.expr] = dict(zip(("rule", "entry", "case"), deco.args, strict=False))
    given |= {k.arg: k.value for k in deco.keywords if k.arg in ("rule", "entry", "case")}
    texts = [
        v.value
        for v in (given.get(k) for k in ("rule", "entry", "case"))
        if isinstance(v, ast.Constant) and isinstance(v.value, str)
    ]
    if len(texts) != 3:
        return False
    return texts[0], texts[1], texts[2]


def _imports_logic(nodes: list[ast.stmt]) -> str | None:
    """The first import of a module's `logic` (absolute or relative) in these statements, as written."""
    for statement in nodes:
        for node in ast.walk(statement):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "logic" in alias.name.split("."):
                        return f"import {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                parts = (node.module or "").split(".")
                names = [a.name for a in node.names]
                if "logic" in parts or "logic" in names:
                    return f"from {'.' * node.level}{node.module or ''} import {', '.join(names)}"
    return None


HOLE = "\x00"  # where a test puts a value into a path it writes out


def _written(node: ast.expr | None, fn: ast.AST, follow: bool = True) -> list[str]:
    """The text a test passes, as far as the test writes it out, with HOLE where a value goes in: a string, an
    f-string, `"..." % x`, `"...".format(x)`, or a name the test gives one of those. [] when it is built another
    way."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts = [v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else HOLE for v in node.values]
        return ["".join(parts)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return [re.sub(r"%[a-z]", HOLE, text) for text in _written(node.left, fn, False)]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return [re.sub(r"\{[^{}]*\}", HOLE, text) for text in _written(node.func.value, fn, False)]
    if isinstance(node, ast.Name) and follow:
        return [
            text
            for statement in ast.walk(fn)
            if (assigned := _assigned(statement) if isinstance(statement, ast.stmt) else None) is not None
            and node.id in assigned[0]
            for text in _written(assigned[1], fn, False)
        ]
    return []


def _route(path: str) -> re.Pattern[str]:
    """A route's path as the text of a call matches it: `/api/orders/{order_id}/pay` takes one value (written
    out, or put in) where the route has a parameter, and may carry a query."""
    parts = re.split(r"\{[^{}]*\}", path)
    return re.compile("[^/?#]+".join(re.escape(part) for part in parts) + r"(?:\?.*)?", re.DOTALL)


def _not_through(fn: ast.FunctionDef | ast.AsyncFunctionDef, entry: str, given: set[str]) -> str | None:
    """Why the test doesn't go through the way in `entry` (`job:orders.send_due`, `endpoint:POST /api/orders`);
    None when the test itself calls it. The mark names a way in; only the call goes through it."""
    kind, _, name = entry.partition(":")
    calls = [node for node in ast.walk(fn) if isinstance(node, ast.Call)]
    if kind in ("job", "later"):
        said = name if kind == "job" else entry
        wanted = {entry, name} if kind == "job" else {entry}
        for call in calls if "run_job" in given else []:
            named = isinstance(call.func, ast.Name) and call.func.id == "run_job" and call.args
            if named and any(text in wanted for text in _written(call.args[0], fn)):
                return None
        return (
            f'it never runs {shown(entry)}: it takes the `run_job` fixture and calls run_job("{said}") in the '
            "test itself, with the name written out"
        )
    if kind in CALLED_WAYS:
        helper = CALLED_WAYS[kind]
        for call in calls:
            func = call.func
            named = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
            first = call.args[0] if call.args else None
            if named == helper and any(text == name for text in _written(first, fn)):
                return None
        if kind == "event":
            return (
                f'it never notifies {name}: it calls notify("{name}", ...) in the test itself, with the name written '
                "out"
            )
        return (
            f'it never runs the command {name}: it calls call_command("{name}") in the test itself, with the name '
            "written out"
        )
    if kind != "endpoint":
        return None  # not a way in's name: said where the entry is looked up
    method, _, path = name.partition(" ")
    route = _route(path)
    for call in calls:
        if not (isinstance(call.func, ast.Attribute) and call.func.attr == method.lower()):
            continue
        first = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "path"), None)
        if given & {"client", "client_as"} and any(route.fullmatch(text) for text in _written(first, fn)):
            return None
    return (
        f'it never calls {shown(entry)}: it calls .{method.lower()}("{path}") on client or client_as(role) in the '
        "test itself, with the path written out (an f-string for its parameters)"
    )


def _reaches_logic(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """The module's `logic` reached without an import that names it: `place_order.logic.decide(...)`, or
    `import_module("modules.orders.place_order.logic")`."""
    for node in ast.walk(fn):
        if isinstance(node, ast.Attribute) and node.attr == "logic":
            return f"{ast.unparse(node)}"
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
            text = node.args[0].value if isinstance(node.args[0], ast.Constant) else None
            if called in checklib.IMPORTERS and isinstance(text, str) and "logic" in text.split("."):
                return f'{called}("{text}")'
    return None


def _returns_early(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """A `return` of the test's own (not of a function written inside it): what follows never runs."""
    todo: list[ast.AST] = list(fn.body)
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Return):
            return True
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            todo += ast.iter_child_nodes(node)
    return False


def _replaced(tree: ast.Module) -> set[int]:
    """The functions a later `def` of the same name, in the same file or class, replaces: pytest runs the last."""
    found: set[int] = set()
    for body in [tree.body, *(cls.body for cls in tree.body if isinstance(cls, ast.ClassDef))]:
        last: dict[str, int] = {}
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                if node.name in last:
                    found.add(last[node.name])
                last[node.name] = id(node)
    return found


def wiring_tests(root: Path, files: list[str]) -> list[Wired]:
    """Every function marked `@harness.wired(...)` in backend's Python."""
    found: list[Wired] = []
    for rel in files:
        if not rel.startswith("backend/") or not rel.endswith(".py"):
            continue
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if "wired(" not in text:
            continue
        tree = checklib.parse(text)
        if tree is None:
            continue
        good_file = bool(COLLECTED.fullmatch(rel.rsplit("/", 1)[-1])) and not _switched_off(tree.body)
        top = set(map(id, tree.body))
        in_class = {
            id(item): cls
            for cls in tree.body
            if isinstance(cls, ast.ClassDef) and cls.name.startswith("Test") and not _switched_off(cls.body)
            for item in cls.body
        }
        file_logic = _imports_logic([n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)])
        replaced, skip_names = _replaced(tree), _skip_names(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            marked = sum(1 for deco in node.decorator_list if _wired_args(deco) is not None)
            for deco in node.decorator_list:
                args = _wired_args(deco)
                if args is None:
                    continue
                problems = []
                if marked > 1:
                    problems.append("it has more than one wired mark (one case per test: each case is its own test)")
                if args is False:
                    problems.append("its rule, entry and case aren't written out as text")
                    args = ("", "", "")
                rule, entry, case = args  # type: ignore[misc]
                if case and case not in CASES + EXTRA_CASES:
                    problems.append(f"`{case}` isn't a case (they are {', '.join(CASES + EXTRA_CASES)})")
                collected = good_file and (id(node) in top or id(node) in in_class) and node.name.startswith("test")
                if not collected:
                    problems.append("pytest never collects it (a test_ function in a test_*.py file, or a Test* class)")
                if id(node) in replaced:
                    problems.append(f"a later `def {node.name}` replaces it, so pytest never runs it")
                cls = in_class.get(id(node))
                around = cls.decorator_list if cls is not None else []
                marks = [*_marks(node.decorator_list), *_marks(around)]
                by_name = _skipped_by_name([*node.decorator_list, *around], skip_names)
                if any(n in SKIPS for n, _ in marks) or by_name or _file_skips(tree) or _skips_itself(node):
                    problems.append("it is skipped or marked to fail")
                for name, table in marks:
                    if name == "parametrize" and isinstance(table, ast.Call):
                        rows = table.args[1] if len(table.args) > 1 else None
                        rows = rows or next((k.value for k in table.keywords if k.arg == "argvalues"), None)
                        if rows is not None and _rows(rows, tree) == 0:
                            problems.append("it is parametrized over no rows, so it never runs")
                if _returns_early(node):
                    problems.append("it returns before its end (a test never needs `return`)")
                if not _asserts(node):
                    problems.append("it asserts nothing")
                given = {a.arg for a in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]}
                called = entry.partition(":")[0] in CALLED_WAYS  # an event or a command: the call itself is read
                if not called and not given & set(ENTRY_FIXTURES):
                    problems.append(
                        "it uses none of client, client_as and run_job, so it doesn't go through the way in"
                    )
                elif entry and (missed := _not_through(node, entry, given)):
                    problems.append(missed)
                logic = file_logic or _imports_logic(node.body)
                if logic:
                    problems.append(f"it imports the module's logic (`{logic}`): it must go through the way in")
                elif reached := _reaches_logic(node):
                    problems.append(f"it reaches the module's logic (`{reached}`): it must go through the way in")
                found.append(Wired(rule, entry, case, rel, node.lineno, tuple(problems)))
    return found


def ways_in(root: Path, module: str) -> list[str]:
    """The module's entry points, as tools/context_stack.py names them (the one resolver, plan 08 T0)."""
    tools = str(Path(__file__).resolve().parents[1])
    if tools not in sys.path:
        sys.path.append(tools)
    import context_stack  # tools/context_stack.py

    return context_stack.ways_in(root, module)


def shown(way: str) -> str:
    """`job:orders.send_due` as a message names it: `job orders.send_due`."""
    return way.replace(":", " ", 1)


def unwritten(rule_id: str, target: str, root: Path = checklib.ROOT) -> str | None:
    """Why `make rule-activate` can't switch the behaviour rule on for the module `target` yet: its table test
    isn't written, or isn't a table test pytest runs. None when it is (plan 08 T9, step 1)."""
    rule_slug = slug(rule_id)
    name = f"test_{rule_slug}_table"
    places = [
        (path, problems)
        for path, _, problems in table_tests(root, checklib.checked(checklib.all_files(root))).get(rule_slug, [])
        if path.startswith(f"{MODULES}/{target}/")
    ]
    if not places:
        return f"there's no `{name}` in {MODULES}/{target} yet"
    if any(not problems for _, problems in places):
        return None
    path, problems = places[0]
    return f"`{name}` in {path} isn't a table test pytest runs: {'; '.join(problems)}"


# --- checking --------------------------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """Every run reads the whole registry and every table test, whatever `files` says (they are few)."""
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
    tests = table_tests(root, universe)
    every = any(i.get("every_way_in") for i in instances)
    wired = wiring_tests(root, universe) if every else []
    found: list[Violation] = []
    for instance in instances:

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
                    _one(entry, states.get(rid), tests, root, broken, bool(instance.get("every_way_in")), wired)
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
            _one(entry, states.get(instance["rule"]), tests, root, broken, bool(instance.get("every_way_in")), wired)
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
    every_way_in: bool = False,
    wired: list[Wired] | None = None,
) -> None:
    """One behaviour rule: its module exists; every table test of it is a real one, in its module;
    an active rule has one; a pending one whose module has a way in says why it is still pending; and
    with `every_way_in`, an active one is tested through each way in."""
    module = _module(entry)
    rule_slug = slug(entry.id)
    name = f"`test_{rule_slug}_table`"
    if not (root / MODULES / module / "__init__.py").is_file():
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
            broken(path, line, f"{name} ({entry.id}) isn't a table test pytest runs: {'; '.join(problems)}")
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
    entry: registry.Entry, module: str, root: Path, broken: Report, wired: list[Wired], tables: list[tuple[str, int]]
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
                'go through client_as(role) for an endpoint or run_job("<job>") for a job, assert what the rule '
                "says, and don't skip it",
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
                    f'write it: @harness.wired("{entry.id}", entry="{way}", case="{case}") on a test that goes '
                    "through the way in"
                    + (", or, for a rule with no edge, `- Boundary: none (<why>)`" if case == "boundary" else ""),
                )
    for path, line in tables:
        ids = row_ids(root, path, line)
        missing = [case for case in cases if not any(i.startswith(case) for i in ids)]
        if missing:
            listed = (
                ", ".join(f"`{c}`" for c in missing[:-1]) + (" or " if len(missing) > 1 else "") + f"`{missing[-1]}`"
            )
            broken(
                path,
                line,
                f"`test_{slug(entry.id)}_table` ({entry.id}) has no row whose id starts with {listed}",
                'give its rows ids: pytest.param(..., id="blocked-at-10pm"), or ids=[...] on the parametrize'
                + ("; a rule with no edge says `- Boundary: none (<why>)`" if "boundary" in missing else ""),
            )


# --- the planted example -------------------------------------------------------------------------------------------


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """Table tests pytest would never run as tables. They go in files pytest doesn't collect, so a
    test run at the same time never picks them up."""
    validate(instance)
    tag = f"_planted_{slug(instance['rule'])}_{n}"
    if instance.get("kind") == "registry":  # a table test for no rule
        return {
            f"{MODULES}/core/tests/{tag}.py": (
                f'import pytest\n\n\n@pytest.mark.parametrize("row", [1])\ndef test_r_planted_{n}_table(row):\n'
                "    assert row\n"
            )
        }
    module, rule_slug = instance["module"], slug(instance["rule"])
    wired = {}
    if instance.get("every_way_in"):  # a wiring test that proves nothing: a way in that isn't there, no fixture
        wired[f"{MODULES}/{module}/tests/{tag}_wired.py"] = (
            "from tests.rules import harness\n\n\n"
            f'@harness.wired("{instance["rule"]}", entry="job:{module}.planted_{n}", case="blocked")\n'
            f"def test_{rule_slug}_wired_planted_{n}():\n    pass\n"
        )
    return wired | {
        # no rows, no assert, and in a file pytest skips
        f"{MODULES}/{module}/tests/{tag}.py": f"def test_{rule_slug}_table():\n    pass\n",
        # skipped, with an empty table
        f"{MODULES}/{module}/tests/{tag}_skipped.py": (
            'import pytest\n\nCASES = []\n\n\n@pytest.mark.skip(reason="later")\n'
            f'@pytest.mark.parametrize("row", CASES)\ndef test_{rule_slug}_table(row):\n    assert row\n'
        ),
    }
