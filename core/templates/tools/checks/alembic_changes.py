"""Can an Alembic migration change or delete data that is already stored? The same question sql_changes.py answers for
SQL, for the `upgrade` function of Alembic and Flask-Migrate.

    changes(text) -> [(line, why)]    empty when the way up leaves what is stored alone

The file is read, never run. A call passes only when it is known to leave stored values as they are. Written by Rekha;
standard library only.
"""

from __future__ import annotations

import ast
import warnings

import sql_changes  # pyright: ignore[reportMissingImports]  # beside this file

LEAVES_DATA = frozenset(
    {
        "add_column",
        "batch_alter_table",
        "bulk_insert",
        "create_check_constraint",
        "create_exclude_constraint",
        "create_foreign_key",
        "create_index",
        "create_primary_key",
        "create_table",
        "create_table_comment",
        "create_unique_constraint",
        "drop_index",
        "drop_table_comment",
        "f",
        "get_bind",
        "get_context",
        "rename_table",
    }
)
# What an `alter_column` may set with every value in the column staying as it is.
LEAVES_VALUES = frozenset({"nullable", "server_default", "new_column_name", "comment", "autoincrement", "schema"})
ADDS_PROTECTION = frozenset(n for n in LEAVES_DATA if n.endswith(("_constraint", "_key")))


def changes(text: str) -> list[tuple[int, str]]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return [(1, "it can't be read as Python, so nobody can tell what it does")]
    up = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "upgrade"), None)
    if up is None:
        return [(1, "it has no `upgrade` function, so nobody can tell what it does")]
    batches = {"op"}
    for node in ast.walk(up):
        if isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name):
            batches.add(node.optional_vars.id)
    calls = [n for n in ast.walk(up) if isinstance(n, ast.Call)]
    protects = {c.func.attr for c in calls if isinstance(c.func, ast.Attribute)} & ADDS_PROTECTION
    found: list[tuple[int, str]] = []
    for call in calls:
        if not isinstance(call.func, ast.Attribute):
            if isinstance(call.func, ast.Name) and call.func.id not in BUILT_IN:
                found.append((call.lineno, f"`{call.func.id}` does something this check can't see"))
            continue
        name, on = call.func.attr, call.func.value
        if name in ("execute", "exec_driver_sql", "scalar", "scalars"):
            found += _sql(call)
        elif not (isinstance(on, ast.Name) and on.id in batches) or name in LEAVES_DATA:
            continue
        elif name == "alter_column":
            given = {str(k.arg) for k in call.keywords}
            if more := sorted(g for g in given - LEAVES_VALUES if not g.startswith("existing_")):
                found.append((call.lineno, f"`alter_column` changes the column's `{more[0]}`"))
        elif name == "drop_constraint":
            if not protects:
                found.append((call.lineno, "`drop_constraint` takes away a protection and puts none in its place"))
        else:
            found.append((call.lineno, f"`{name}` can change or delete stored data"))
    return sorted(set(found))


BUILT_IN = frozenset({"print", "len", "range", "str", "int", "list", "dict", "set", "tuple", "enumerate", "zip"})


def _sql(call: ast.Call) -> list[tuple[int, str]]:
    """What the SQL given to `execute` does: written out, or in `text("...")`."""
    given = call.args[0] if call.args else None
    if isinstance(given, ast.Call) and given.args:
        given = given.args[0]
    if isinstance(given, ast.Constant) and isinstance(given.value, str):
        return [(call.lineno, why) for _, why in sql_changes.changes(given.value)]
    if isinstance(given, ast.JoinedStr):
        parts = [str(v.value) if isinstance(v, ast.Constant) else "x" for v in given.values]
        return [(call.lineno, why) for _, why in sql_changes.changes("".join(parts))]
    return [(call.lineno, "it runs SQL that isn't written out, so nobody can tell what it does")]
