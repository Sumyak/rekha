"""The immutable-record check: named records are never changed or deleted (section 05: R-APPEND and the
owner's "never change or delete a record" rules).

The guard is the database's: `AppendOnly("orders.Receipt")` (modules.core.api) in the model's
migrations puts triggers on the table that refuse UPDATE, DELETE and TRUNCATE, whatever the code does;
backend/tests/rules/test_append_only.py checks the triggers are there. This check says so earlier, in
the code under backend/:
- the model has its `AppendOnly(...)` in its module's migrations, and no migration deletes the model
  or drops one of its columns;
- nothing turns the trigger off: `DISABLE TRIGGER`, `ENABLE [REPLICA] TRIGGER`, `DROP TRIGGER`,
  `ALTER TRIGGER`, `session_replication_role`, the trigger function's name or the tests' TRUNCATE
  switch (the last three are allowed in tests), or core's own `uninstall()` and
  `AppendOnly(...).database_backwards(...)` called by hand;
- the model's own foreign keys don't cascade into it (`on_delete=CASCADE`, `SET_NULL`, `SET_DEFAULT`,
  `SET(...)` would change or delete its rows when the row they point to goes): PROTECT or RESTRICT;
- no raw SQL updates, deletes, truncates, merges into or drops the table (`INSERT ... ON CONFLICT DO
  UPDATE` included), or changes the table under its trigger: `ALTER TABLE` (a column retyped with
  `USING`, a rename, a dropped column), a table that `INHERITS` it or is a `PARTITION OF` it, a
  `CREATE RULE` on it. Postgres fires no row trigger for those, and the role that owns the table
  (the app's own, here) may run them;
- no ORM call on the model changes or deletes rows: `.update()`, `.delete()`, `bulk_update()`,
  `update_or_create()`, `bulk_create(update_conflicts=True)`, `.save()` or `.delete()` on a row read
  from the table, `self.save()` or `self.delete()` in the model's own methods, or the same through a
  related manager (`order.receipt_set.update(...)`).
A new row (`Receipt.objects.create(...)`, `Receipt(...).save()`, `bulk_create`) is fine.

What this check is: text and syntax read from the code, so an honest mistake is caught at commit. It is
not what stops a determined change: SQL built at run time isn't seen, and the table's owner can always
drop its triggers. The rule test reads the database's catalog on every `make verify`, so a migration
that takes the guard away fails before it merges.

The [[instance]] in tools/checks/immutable_record.toml: `table` (module.Model), `message`, `fix`.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "immutable-record"
MODULES = "backend/modules"
LABEL = re.compile(r"([a-z][a-z0-9_]*)\.([A-Z][A-Za-z0-9]*)")
# Where the guard itself is written, and the one place the tests switch TRUNCATE on.
GUARD_FILES = ("backend/modules/core/append_only.py", "backend/config/settings/test.py")
TESTS = ("**/tests/**", "**/test_*.py", "**/conftest.py")
SWITCH_OFF = re.compile(
    r"(?i)\b(?:(?:disable|enable(?:\s+replica)?|drop|alter)\s+trigger|session_replication_role|rekha_append_only|"
    r"truncate_ok)\b"
)
# What a test may name: it proves the trigger holds (a replica session, the switch off).
TESTS_MAY = ("session_replication_role", "rekha_append_only", "truncate_ok")
# Calls on the table's manager or a query of it that change or delete rows.
WRITES = {"update", "delete", "bulk_update", "update_or_create", "_raw_delete", "_update"}
ROW_WRITES = {"save", "delete", "save_base"}
# On a related manager: a reverse foreign key's add/remove/clear/set change the rows' key too.
RELATED_WRITES = WRITES | {"add", "remove", "clear", "set"}
# A key's on_delete that changes or deletes the row holding the key.
CASCADES = {"CASCADE", "SET_NULL", "SET_DEFAULT", "SET", "DB_CASCADE", "DB_SET_NULL", "DB_SET_DEFAULT"}
# Core's own ways to take the trigger off (a migration's reverse uses them; nothing else may).
GUARD_MODULE = "append_only"


def validate(instance: dict[str, Any]) -> None:
    table = instance.get("table")
    if not isinstance(table, str) or not LABEL.fullmatch(table):
        raise checklib.DataError(
            f"{checklib.data_path(CAPABILITY)}: {instance['rule']}: `table` names the model as module.Model. "
            'Fix: table = "orders.Receipt".'
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [f"{MODULES}/{instance['table'].split('.')[0]}/**"]


# --- the model and its migrations ---------------------------------------------------------------------------


def _parsed(root: Path, rel: str) -> ast.Module | None:
    path = root / rel
    return checklib.parse(path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else None


def _text_arg(call: ast.Call, n: int, name: str) -> str | None:
    value = call.args[n] if len(call.args) > n else next((k.value for k in call.keywords if k.arg == name), None)
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


def _final(node: ast.expr) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _callee(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


class Model:
    """Where `module.Model` is defined: file, line, table name, and the related managers that reach its
    rows (`receipt_set` and each related_name of its own keys; `many` for its many-to-many keys)."""

    def __init__(self, rel: str, node: ast.ClassDef, app: str):
        self.rel, self.line, self.name, self.table = rel, node.lineno, node.name, f"{app}_{node.name.lower()}"
        self.related = {f"{node.name.lower()}_set"}
        self.many: set[str] = set()
        self.cascades: list[tuple[int, str]] = []  # (line, on_delete) of its keys that change its rows
        for item in node.body:
            if isinstance(item, ast.ClassDef) and item.name == "Meta":
                for stmt in item.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == "db_table" for t in stmt.targets)
                        and isinstance(stmt.value, ast.Constant)
                        and isinstance(stmt.value.value, str)
                    ):
                        self.table = stmt.value.value
        for call in ast.walk(node):
            if isinstance(call, ast.Call) and _callee(call) in ("ForeignKey", "OneToOneField", "ManyToManyField"):
                name = _text_arg(call, 99, "related_name")
                if name and not name.endswith("+"):
                    (self.many if _callee(call) == "ManyToManyField" else self.related).add(name)
                on_delete = (
                    call.args[1]
                    if len(call.args) > 1
                    else next((k.value for k in call.keywords if k.arg == "on_delete"), None)
                )
                rule = on_delete.func if isinstance(on_delete, ast.Call) else on_delete
                if rule is not None and _final(rule) in CASCADES:
                    self.cascades.append((call.lineno, _final(rule)))


def find_model(root: Path, files: list[str], app: str, name: str) -> Model | None:
    for rel in files:
        if not rel.startswith(f"{MODULES}/{app}/") or not rel.endswith(".py") or "/migrations/" in rel:
            continue
        if checklib.matches(rel, TESTS) or f"class {name}" not in (root / rel).read_text(errors="replace"):
            continue
        tree = _parsed(root, rel)
        for node in tree.body if tree else []:
            if isinstance(node, ast.ClassDef) and node.name == name:
                return Model(rel, node, app)
    return None


def migration_problems(root: Path, files: list[str], app: str, name: str, label: str) -> tuple[bool, list]:
    """(whether AppendOnly(label) is in the module's migrations, [(path, line, what)])."""
    guarded = False
    found = []
    for rel in files:
        if not rel.startswith(f"{MODULES}/{app}/migrations/") or not rel.endswith(".py"):
            continue
        tree = _parsed(root, rel)
        for node in ast.walk(tree) if tree else []:
            if not isinstance(node, ast.Call):
                continue
            callee = _callee(node)
            if callee == "AppendOnly" and _text_arg(node, 0, "model_label") == label:
                guarded = True
            elif callee == "DeleteModel" and (_text_arg(node, 0, "name") or "").lower() == name.lower():
                found.append((rel, node.lineno, f"a migration deletes {label}, whose rows are never deleted"))
            elif callee == "RemoveField" and (_text_arg(node, 0, "model_name") or "").lower() == name.lower():
                found.append((rel, node.lineno, f"a migration drops a column of {label}, whose rows never change"))
    return guarded, found


# --- the code -------------------------------------------------------------------------------------------------------


def _root_name(node: ast.expr) -> str | None:
    while isinstance(node, ast.Attribute | ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _chain_has(node: ast.expr, attrs: set[str]) -> bool:
    while isinstance(node, ast.Attribute | ast.Call | ast.Subscript):
        if isinstance(node, ast.Attribute) and node.attr in attrs:
            return True
        node = node.func if isinstance(node, ast.Call) else node.value
    return False


def model_names(tree: ast.Module, app: str, name: str, here: bool) -> set[str]:
    """Names the model goes by in a file: imported from its module, fetched with apps.get_model, or
    defined in this file."""
    names = {name} if here else set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = node.module or ""
            if node.level > 0 or source == f"modules.{app}" or source.startswith(f"modules.{app}."):
                names |= {a.asname or a.name for a in node.names if a.name == name}
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and _callee(node.value) == "get_model":
            parts = [a.value for a in node.value.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if parts in ([app, name], [f"{app}.{name}"]):
                names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    return names


def _rows(tree: ast.Module, names: set[str], name: str) -> set[str]:
    """Names holding rows or queries read from the table (not a new row made with `Model(...)`), and
    arguments annotated with the model."""
    rows: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.annotation is not None:
            hint = node.annotation
            text = hint.value if isinstance(hint, ast.Constant) and isinstance(hint.value, str) else None
            if _root_name(hint) in names or text in names:
                rows.add(node.arg)
            continue
        if isinstance(node, ast.Assign):
            value, targets = node.value, node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            value, targets = node.value, [node.target]
        elif isinstance(node, ast.For | ast.comprehension):
            value, targets = node.iter, [node.target]
        else:
            continue
        made = isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
        # Receipt(pk=1, ...) names a row that exists: saving it is an UPDATE.
        existing = made and any(k.arg in ("pk", "id") for k in value.keywords)  # type: ignore[union-attr]
        if (existing or not made) and (_root_name(value) in names or _chain_has(value, {name})):
            rows |= {t.id for t in targets if isinstance(t, ast.Name)}
    return rows


def own_methods(tree: ast.Module, model: Model, label: str) -> list[tuple[int, str]]:
    """In the model's own class: a method (not a save or delete override) that saves or deletes `self`."""
    out: list[tuple[int, str]] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != model.name:
            continue
        for method in node.body:
            if not isinstance(method, ast.FunctionDef | ast.AsyncFunctionDef) or method.name in ROW_WRITES:
                continue
            for call in ast.walk(method):
                if not isinstance(call, ast.Call):
                    continue
                func = call.func
                if isinstance(func, ast.Attribute) and func.attr in ROW_WRITES and _final(func.value) == "self":
                    out.append(
                        (call.lineno, f"`self.{func.attr}()` in {method.name}() changes or deletes a row of {label}")
                    )
    return out


def code_problems(tree: ast.Module, names: set[str], model: Model, label: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    rows = _rows(tree, names, model.name)
    holders = rows | names
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        method, base = node.func.attr, node.func.value
        conflicts = method == "bulk_create" and any(
            k.arg in ("update_conflicts", "update_fields")
            and not (isinstance(k.value, ast.Constant) and not k.value.value)
            for k in node.keywords
        )
        if (method in WRITES or conflicts) and (_root_name(base) in holders or _chain_has(base, {model.name})):
            out.append((node.lineno, f"`{method}()` changes or deletes {label} rows"))
        elif method in ROW_WRITES and isinstance(base, ast.Name) and base.id in holders:
            out.append((node.lineno, f"`{base.id}.{method}()` changes or deletes a row of {label} read from the table"))
        elif (method in RELATED_WRITES and _chain_has(base, model.related)) or (
            method in WRITES and _chain_has(base, model.many)
        ):
            out.append((node.lineno, f"`{method}()` through a related manager changes or deletes {label} rows"))
    return out


def raw_sql(table: str, name: str) -> re.Pattern[str]:
    """SQL that changes or deletes the table's rows, or the table under its trigger: the table by name
    (schema-qualified or quoted), or an f-string's `{Model._meta.db_table}`."""
    target = rf"(?:[\"'`]?\w+[\"'`]?\.)?[\"'`]?{re.escape(table)}\b|\{{\s*{re.escape(name)}\._meta\.db_table\s*\}}"
    verbs = (
        r"update(?:\s+only)?|delete\s+from(?:\s+only)?|truncate(?:\s+table)?(?:\s+only)?|merge\s+into"
        r"|drop\s+table(?:\s+if\s+exists)?|alter\s+table(?:\s+if\s+exists)?(?:\s+only)?"
        r"|inherits\s*\(|partition\s+of|create\s+(?:or\s+replace\s+)?rule\s+\S+\s+as\s+on\s+\w+\s+to"
    )
    upsert = rf"insert\s+into\s+(?:{target})[^;]*?on\s+conflict[^;]*?do\s+update"
    return re.compile(rf"(?is)\b(?:(?:{verbs})\s*(?:{target})|{upsert})")


def guard_removed(tree: ast.Module) -> list[tuple[int, str]]:
    """(line, what) where code takes the trigger off by core's own means: `uninstall` of
    modules.core.append_only (imported, or reached through the module), or an AppendOnly step's
    `database_backwards` called by hand."""
    out: list[tuple[int, str]] = []
    modules = {GUARD_MODULE}  # the names the guard's module goes by in this file
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            modules |= {a.asname or a.name for a in node.names if a.name == GUARD_MODULE}
        elif isinstance(node, ast.Import):
            modules |= {a.asname for a in node.names if a.asname and a.name.endswith("." + GUARD_MODULE)}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith(GUARD_MODULE):
            if any(a.name == "uninstall" for a in node.names):
                out.append((node.lineno, "`uninstall` (modules.core.append_only) takes the append-only trigger off"))
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "uninstall"
            and (_root_name(node.value) in modules or _chain_has(node.value, {GUARD_MODULE}))
        ):
            out.append((node.lineno, "`append_only.uninstall` takes the append-only trigger off"))
        elif (
            isinstance(node, ast.Attribute)
            and node.attr in ("database_backwards", "uninstall")
            and isinstance(node.value, ast.Call)
            and _callee(node.value) == "AppendOnly"
        ):
            out.append((node.lineno, f"`AppendOnly(...).{node.attr}` takes the append-only trigger off"))
    return out


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _scope(files: list[str], root: Path) -> list[str]:
    """The backend Python files to read: migrations too (a RunSQL is SQL like any other), the guard aside."""
    return [
        f
        for f in files
        if f.startswith("backend/")
        and f.endswith(".py")
        and f not in GUARD_FILES
        and (not checklib.matches(f, checklib.NOT_CHECKED) or "/migrations/" in f)
        and (root / f).is_file()
    ]


# --- the check --------------------------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """The model and its migrations are read on every run; the code only in `files` (all, by default)."""
    every = checklib.all_files(root)
    scope = _scope(files if files is not None else every, root)
    found: list[Violation] = []
    for instance in instances:
        validate(instance)
        label, rule = instance["table"], instance["rule"]
        app, name = label.split(".")

        def broken(path: str, line: int | None, what: str, fix: str | None = None, at: dict = instance) -> None:
            found.append(Violation(at["rule"], path, line, f"{at['message']}: {what}", fix or at["fix"]))

        model = find_model(root, every, app, name)
        if model is None:
            broken(
                checklib.data_path(CAPABILITY),
                None,
                f"{label} isn't a model in {MODULES}/{app}, so nothing guards it",
                "name the model as it is now (it may have been renamed), or take the rule out with a decision",
            )
            continue
        guarded, migration_issues = migration_problems(root, every, app, name, label)
        if not guarded:
            step = f'AppendOnly("{label}")' if rule == "R-APPEND" else f'AppendOnly("{label}", rule="{rule}")'
            broken(
                model.rel,
                model.line,
                f"{label} has no {step} in its migrations, so its rows can be changed",
                f"add `{step}` (from modules.core.api) to a migration of {app}, after the table is made",
            )
        for path, line, what in migration_issues:
            broken(path, line, what)
        for line, on_delete in model.cascades:
            broken(
                model.rel,
                line,
                f"`on_delete={on_delete}` would change or delete {label} rows when the row it points to goes",
                "use `on_delete=models.PROTECT` (the row it points to then can't be deleted while this one exists)",
            )
        raw = raw_sql(model.table, name)
        for rel in scope:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            test = checklib.matches(rel, TESTS)
            for m in SWITCH_OFF.finditer(text):
                if not (test and m.group(0).lower() in TESTS_MAY):
                    broken(rel, _line(text, m.start()), f"`{m.group(0)}` can switch the append-only trigger off")
            for m in raw.finditer(text) if not test else ():  # a test may try it, to prove the trigger
                broken(
                    rel,
                    _line(text, m.start()),
                    f"raw SQL changes or deletes {label} rows, or changes the table under its trigger",
                )
            switches_off = not test and ("uninstall" in text or "database_backwards" in text)
            if test or not (switches_off or name in text or any(r in text for r in model.related | model.many)):
                continue
            tree = checklib.parse(text)
            if tree is None:
                continue
            for line, what in guard_removed(tree) if switches_off else ():
                broken(rel, line, what)
            names = model_names(tree, app, name, here=rel == model.rel)
            mine = own_methods(tree, model, label) if rel == model.rel else []
            for line, what in code_problems(tree, names, model, label) + mine:
                broken(rel, line, what)
    return found


# --- the planted example ---------------------------------------------------------------------------------------------


def unwritten(rule_id: str, target: str, root: Path = checklib.ROOT) -> str | None:
    """Why `make rule-activate` can't switch `rule_id` on for the model `target` yet: the model isn't written.
    None when it is (plan 08 T9, step 1)."""
    if checklib.model_at(target, root) is None:
        return f"{target} isn't a model in {MODULES}/{target.split('.')[0]} yet"
    return None


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """An ORM update, a row saved again, raw SQL, and the trigger switched off, in the model's module."""
    validate(instance)
    app, name = instance["table"].split(".")
    model = find_model(root, checklib.all_files(root), app, name)
    table = model.table if model else f"{app}_{name.lower()}"
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    folder = f"{MODULES}/{app}"
    return {
        f"{folder}/{tag}_orm.py": (
            f"from modules.{app}.models import {name}\n\n\ndef planted():\n"
            f"    {name}.objects.filter(pk=1).update(pk=2)\n"
        ),
        f"{folder}/{tag}_row.py": (
            f"from modules.{app}.models import {name}\n\n\ndef planted():\n"
            f"    row = {name}.objects.get(pk=1)\n    row.save()\n"
        ),
        f"{folder}/{tag}_sql.py": f'def planted(cursor):\n    cursor.execute("DELETE FROM {table} WHERE id = 1")\n',
        f"{folder}/{tag}_off.py": (
            f'def planted(cursor):\n    cursor.execute("ALTER TABLE {table} DISABLE TRIGGER ALL")\n'
        ),
    }
