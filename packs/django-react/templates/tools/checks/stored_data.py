"""Does a new migration change or delete data that is already stored? Those wait for the owner's yes (docs/facts.md,
"Ask first"); adding a table, a column, an index or a protection needs no question.

One answer for `make verify` (ask_gate.py) and for what `make new-migration` prints. The file is read, never run. The
operations in LEAVES_DATA touch no stored value. A changed column passes when only what LEAVES_VALUES lists differs from
the column the folder's earlier migrations made. Everything else is a reason to ask: code and SQL can do anything, and a
file this can't read might. Written by Rekha; standard library only."""

from __future__ import annotations

import ast
import warnings
from collections.abc import Iterable

# The migration that a planted test adds: its `why_ask` must name it.
PLANTED = """from django.db import migrations


class Migration(migrations.Migration):
    operations = [migrations.RunPython(migrations.RunPython.noop)]
"""
LEAVES_DATA = frozenset(
    {
        "CreateModel",
        "AddField",
        "AddIndex",
        "AddIndexConcurrently",
        "AddConstraint",
        "AddConstraintNotValid",
        "ValidateConstraint",
        "AlterUniqueTogether",
        "RemoveIndex",
        "RemoveIndexConcurrently",
        "RenameIndex",
        "RenameField",
        "RenameModel",
        "AlterModelOptions",
        "AlterModelManagers",
        "AlterModelTableComment",
        "AppendOnly",  # modules/core: rows of the table can't change any more
    }
)
# What a column may gain, lose or change with every value in it staying as it is.
LEAVES_VALUES = frozenset(
    {
        "blank",
        "choices",
        "db_comment",
        "db_index",
        "default",
        "editable",
        "error_messages",
        "help_text",
        "limit_choices_to",
        "on_delete",
        "related_name",
        "related_query_name",
        "unique",
        "validators",
        "verbose_name",
    }
)

Column = tuple[str, dict[str, str]]  # the field's class, and its arguments as written
Columns = dict[tuple[str, str], Column]


def needs_nothing(rel: str, data: bytes | None) -> bool:
    """Whether the file at `rel` is a migrations folder's own `__init__.py` with nothing in it, which every module
    has. One further down isn't: a folder `0001_initial/` with an `__init__.py` is found before `0001_initial.py`."""
    return data is not None and not data.strip() and rel.split("/")[-2:] == ["migrations", "__init__.py"]


def why_ask(data: bytes, before: Iterable[bytes] = ()) -> str | None:
    """Why the migration in `data` waits for the owner, or None when it changes nothing that is stored. `before`: the
    folder's earlier migrations, in order, for the columns they made."""
    columns: Columns = {}
    for other in before:
        for operation in _operations(other) or []:
            _remember(columns, operation)
    operations = _operations(data)
    if operations is None:
        return "it isn't a plain migration with a written-out list of operations, so nobody can tell from the file"
    protected = {_text(o, "model_name", 0) for o in operations if _name(o) == "AddConstraint"}
    for operation in operations:
        name, line = _name(operation), f"line {getattr(operation, 'lineno', 0)}"
        if name == "RemoveConstraint" and _text(operation, "model_name", 0) not in protected:
            return f"`RemoveConstraint` takes away a protection and puts none in its place, {line}"
        if name == "AlterField":
            if changed := _changes_values(columns, operation):
                return f"`AlterField` {changed}, {line}"
        elif name not in LEAVES_DATA and name != "RemoveConstraint":
            return f"`{name or 'an operation'}` can change or delete stored data, {line}"
        _remember(columns, operation)
    return None


def _operations(data: bytes) -> list[ast.expr] | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(data)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Migration"]
    if len(classes) != 1:
        return None
    found = []
    for node in classes[0].body:
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        if any(isinstance(t, ast.Name) and t.id == "operations" for t in targets):
            found.append(getattr(node, "value", None))
    # `operations.append(...)` further down would add to the list unseen.
    named = [n for n in ast.walk(tree) if "operations" in (getattr(n, "id", ""), getattr(n, "attr", ""))]
    return found[0].elts if len(found) == 1 == len(named) and isinstance(found[0], ast.List) else None


def _name(node: ast.AST) -> str:
    called = node.func if isinstance(node, ast.Call) else None
    return called.attr if isinstance(called, ast.Attribute) else getattr(called, "id", "")


def _argument(call: ast.AST, key: str, place: int) -> ast.AST | None:
    if not isinstance(call, ast.Call):
        return None
    named = {k.arg: k.value for k in call.keywords}
    return named.get(key) or (call.args[place] if place < len(call.args) else None)


def _text(call: ast.AST, key: str, place: int) -> str:
    """An argument that is written-out text, in lower case as Django compares names."""
    node = _argument(call, key, place)
    return node.value.lower() if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _column(field: ast.AST | None) -> Column:
    given = {k.arg or "**": ast.unparse(k.value) for k in field.keywords} if isinstance(field, ast.Call) else {}
    return (_name(field) if field else ""), given


def _remember(columns: Columns, operation: ast.AST) -> None:
    name = _name(operation)
    if name == "CreateModel":
        fields = _argument(operation, "fields", 1)
        for item in fields.elts if isinstance(fields, (ast.List, ast.Tuple)) else []:
            if isinstance(item, ast.Tuple) and len(item.elts) == 2 and isinstance(item.elts[0], ast.Constant):
                columns[_text(operation, "name", 0), str(item.elts[0].value).lower()] = _column(item.elts[1])
    elif name in ("AddField", "AlterField"):
        key = _text(operation, "model_name", 0), _text(operation, "name", 1)
        columns[key] = _column(_argument(operation, "field", 2))


def _changes_values(columns: Columns, operation: ast.AST) -> str | None:
    """What makes this change to a column one that can alter its values, or None."""
    was = columns.get((_text(operation, "model_name", 0), _text(operation, "name", 1)))
    kind, now = _column(_argument(operation, "field", 2))
    if was is None or not kind:
        return "changes a column whose earlier form it can't find"
    old_kind, old = was
    if old_kind != kind and (old_kind, kind) != ("CharField", "TextField"):
        return f"turns a {old_kind} into a {kind}"
    for key in sorted({k for k in {*old, *now} if old.get(k) != now.get(k)} - LEAVES_VALUES):
        if key == "null" and now.get(key) == "True":
            continue
        if key == "max_length" and _longer(old.get(key), now.get(key)):
            continue
        return f"changes the column's `{key}`"
    return None


def _longer(old: str | None, new: str | None) -> bool:
    return new is None or bool(old and old.isdigit() and new.isdigit() and int(new) >= int(old))
