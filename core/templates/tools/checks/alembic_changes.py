"""Can an Alembic migration change or delete data that is already stored? The same question sql_changes.py answers for
SQL, for the `upgrade` function of Alembic and Flask-Migrate.

    changes(text) -> [(line, why)]    empty when the way up leaves what is stored alone

The file is read, never run. A call passes only when it is known to leave stored values as they are. Written by Rekha;
standard library only.
"""

from __future__ import annotations

import ast
import re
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
    batches, known = {"op"}, _from_sqlalchemy(tree)
    for node in ast.walk(up):
        if isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name):
            batches.add(node.optional_vars.id)
    calls = [n for n in ast.walk(up) if isinstance(n, ast.Call)]
    protects = {c.func.attr for c in calls if isinstance(c.func, ast.Attribute)} & ADDS_PROTECTION
    found: list[tuple[int, str]] = []
    for call in calls:
        if not isinstance(call.func, ast.Attribute):
            if isinstance(call.func, ast.Name) and not (
                call.func.id in BUILT_IN | known or call.func.id[:1].isupper()  # a type, as in `Column(...)`
            ):
                found.append((call.lineno, f"`{call.func.id}` does something this check can't see"))
            continue
        name, on = call.func.attr, call.func.value
        if name in ("execute", "exec_driver_sql", "scalar", "scalars"):
            found += _sql(call)
        elif not (isinstance(on, ast.Name) and on.id in batches):
            root = _root(on)
            fine = name in READS or name[:1].isupper() or isinstance(root, ast.Constant | ast.JoinedStr)
            if not fine and not (isinstance(root, ast.Name) and root.id in known - {"op"}):
                found.append((call.lineno, f"`{ast.unparse(call.func)[:60]}` does something this check can't see"))
        elif name in LEAVES_DATA:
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


BUILT_IN = frozenset(
    "print len range str int float bool list dict set tuple enumerate zip sorted any all isinstance getattr".split()
)
# What a migration calls on a database's description, a type, a text or a list, and that changes nothing stored.
READS = frozenset(
    "append create debug endswith extend format get get_bind get_check_constraints get_columns get_context "
    "get_foreign_keys get_indexes get_pk_constraint get_schema_names get_table_names get_unique_constraints has_index "
    "has_table info items join keys lower replace split startswith strip upper values warning with_variant".split()
)


def _from_sqlalchemy(tree: ast.Module) -> set[str]:
    """The names this file has from SQLAlchemy and Alembic: what they make does nothing until it is executed."""
    return {
        (alias.asname or alias.name).split(".")[0]
        for node in tree.body
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
        if re.match(
            r"(?:sqlalchemy|alembic|geoalchemy2|sqlmodel|pgvector)\b", getattr(node, "module", "") or alias.name
        )
    }


def _root(node: ast.AST) -> ast.AST:
    while isinstance(node, ast.Attribute | ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node


def _sql(call: ast.Call) -> list[tuple[int, str]]:
    """What the SQL given to `execute` does: written out, or in `text("...")`."""
    given = call.args[0] if call.args else None
    if isinstance(given, ast.Call) and given.args:
        given = given.args[0]
    if isinstance(given, ast.Constant) and isinstance(given.value, str):
        return [(call.lineno, why) for _, why in sql_changes.changes(given.value, one_way=True)]
    if isinstance(given, ast.JoinedStr):
        parts = [str(v.value) if isinstance(v, ast.Constant) else "x" for v in given.values]
        return [(call.lineno, why) for _, why in sql_changes.changes("".join(parts), one_way=True)]
    return [(call.lineno, "it runs SQL that isn't written out, so nobody can tell what it does")]
