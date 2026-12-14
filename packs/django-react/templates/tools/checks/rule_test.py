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
and its `message` and `fix`. A pending rule whose test isn't written yet isn't broken: `make health`
lists it until the test lands (SQ7).

The registry and the tests are read whole on every run (they are small), so a deleted test shows
even when only docs/rules.md changed. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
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

Report = Callable[..., None]


def slug(rule_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", rule_id.lower()).strip("_")


def validate(instance: dict[str, Any]) -> None:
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


def _file_skips(tree: ast.Module) -> bool:
    """`pytestmark = pytest.mark.skip(...)` (alone or in a list), or `pytest.skip(...)` at the top of the file."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets):
            values = node.value.elts if isinstance(node.value, ast.List | ast.Tuple) else [node.value]
            if any(name in SKIPS for name, _ in _marks(values)):
                return True
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            func = node.value.func
            if isinstance(func, ast.Attribute) and func.attr in ("skip", "importorskip"):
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
    if any(name in SKIPS for name, _ in [*marks, *around]) or _file_skips(tree) or _skips_itself(fn):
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
    tests = table_tests(root, checklib.checked(checklib.all_files(root)))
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

        if instance.get("kind") == "registry":
            if error is not None:
                broken(RULES_MD, error.line, error.message.split(" Fix: ")[0], error.message.split(" Fix: ")[-1])
            for rid, entry in sorted(behaviour.items()):
                if rid not in own_running:
                    _one(entry, states.get(rid), tests, root, broken)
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
        else:
            _one(entry, states.get(instance["rule"]), tests, root, broken)
    return found


def _one(entry: registry.Entry, state: str | None, tests: dict[str, Any], root: Path, broken: Report) -> None:
    """One behaviour rule: its module exists; every table test of it is a real one, in its module;
    and an active rule has one."""
    params = next(p for cap, p in entry.checks if cap == CAPABILITY and "module" in p)
    module = params["module"] if isinstance(params["module"], str) else params["module"][0]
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
    return {
        # no rows, no assert, and in a file pytest skips
        f"{MODULES}/{module}/tests/{tag}.py": f"def test_{rule_slug}_table():\n    pass\n",
        # skipped, with an empty table
        f"{MODULES}/{module}/tests/{tag}_skipped.py": (
            'import pytest\n\nCASES = []\n\n\n@pytest.mark.skip(reason="later")\n'
            f'@pytest.mark.parametrize("row", CASES)\ndef test_{rule_slug}_table(row):\n    assert row\n'
        ),
    }
