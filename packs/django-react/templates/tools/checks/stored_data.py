"""Does a new migration change or delete data that is already stored? Those wait for the owner's yes (docs/facts.md,
"Ask first"); adding a table, a column, an index or a protection needs no question.

One answer for `make verify` (ask_gate.py) and for what `make new-migration` prints. The file is read, never run. The
operations in LEAVES_DATA touch no stored value. A changed column passes when only what LEAVES_VALUES lists differs from
the column the folder's earlier migrations made. SQL that stands in the file is read as sql_changes.py reads any.
Everything else is a reason to ask: code can do anything, and so can SQL put together elsewhere or a file this can't
read. Written by Rekha; standard library only."""

from __future__ import annotations

import ast
import warnings
from collections import Counter
from collections.abc import Collection, Iterable

import sql_changes  # pyright: ignore[reportMissingImports]  # beside this file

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
        *("CreateExtension", "TrigramExtension", "UnaccentExtension", "BtreeGinExtension", "BtreeGistExtension"),
        *("CITextExtension", "CryptoExtension", "HStoreExtension", "VectorExtension"),
        "AppendOnly",  # modules/core: rows of the table can't change any more
    }
)
# What a column may gain, lose or change with every value in it staying as it is.
LEAVES_VALUES = frozenset(
    {
        "auto_now",
        "auto_now_add",
        "blank",
        "choices",
        "db_comment",
        "db_default",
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
        "upload_to",
        "validators",
        "verbose_name",
    }
)

# Two classes of field that keep a value the same way: what differs is the limit on it.
SAME_VALUES = {
    ("CharField", "TextField"),
    ("CharField", "EmailField"),
    ("EmailField", "CharField"),
    ("SlugField", "CharField"),
    ("URLField", "CharField"),
    ("OneToOneField", "ForeignKey"),
    ("ForeignKey", "OneToOneField"),
    ("AutoField", "BigAutoField"),
    ("SmallIntegerField", "IntegerField"),
    ("IntegerField", "BigIntegerField"),
}
LENGTHS = {"EmailField": "254", "SlugField": "50", "URLField": "200", "FileField": "100", "ImageField": "100"}
LINKS = ("ForeignKey", "OneToOneField", "ManyToManyField")

Column = tuple[str, dict[str, str]]  # the field's class, and its arguments as written
Columns = dict[tuple[str, str], Column]


def needs_nothing(rel: str, data: bytes | None) -> bool:
    """Whether the file at `rel` is a migrations folder's own `__init__.py` with nothing in it, which every module
    has. One further down isn't: a folder `0001_initial/` with an `__init__.py` is found before `0001_initial.py`."""
    return data is not None and not data.strip() and rel.split("/")[-2:] == ["migrations", "__init__.py"]


def why_ask(data: bytes, before: Iterable[bytes] = (), own: Collection[str] = ()) -> str | None:
    try:
        return _why_ask(data, before, own)
    except RecursionError:
        return "it holds something nested too deep to read, so nobody can tell from the file"


def _why_ask(data: bytes, before: Iterable[bytes], own: Collection[str]) -> str | None:
    """Why the migration in `data` waits for the owner, or None when it changes nothing that is stored. `before`: the
    folder's earlier migrations, in order, for the columns they made. `own`: the app's own operations that the owner
    knows to leave stored data alone."""
    columns: Columns = {}
    before = list(before)
    for other in before:
        for operation, _ in _operations(_tree(other)) or []:
            _remember(columns, operation)
    tree = _tree(data)
    operations = _operations(tree)
    if tree is None or operations is None:
        return "it isn't a plain migration with a written-out list of operations, so nobody can tell from the file"
    names = _Names(tree)
    protected = {_text(o, "model_name", 0) for o, runs in operations if runs and _name(o) == "AddConstraint"}
    written: list[tuple[int, str]] = []  # the SQL it runs, with the operation's line
    for operation, runs in operations:
        name, line = _name(operation), f"line {getattr(operation, 'lineno', 0)}"
        if not runs or (name in own and names.imported(operation)):
            _remember(columns, operation)
            continue
        if name == "RunSQL":
            if (sql := _sql(operation, names)) is None:
                return f"`RunSQL` runs SQL that isn't written out in this file, so nobody can tell what it does, {line}"
            written.append((getattr(operation, "lineno", 0), sql))
            continue
        if name == "RemoveConstraint" and _text(operation, "model_name", 0) not in protected:
            return f"`RemoveConstraint` takes away a protection and puts none in its place, {line}"
        if name == "AlterField":
            if changed := _changes_values(columns, operation):
                return f"`AlterField` {changed}, {line}"
        elif name not in LEAVES_DATA and name != "RemoveConstraint":
            return f"`{name or 'an operation'}` can change or delete stored data, {line}"
        _remember(columns, operation)
    earlier = (other.decode("utf-8", "replace") for other in before)
    return _changed_by(written) or sql_changes.made_anew("\n;\n".join(sql for _, sql in written), earlier)


def _changed_by(written: list[tuple[int, str]]) -> str | None:
    """Why this SQL waits. It is read in one piece, so that a trigger one operation drops and the next makes again is
    seen as such."""
    pieces, starts = "", []
    for line, sql in written:
        starts.append((pieces.count("\n") + 1, line))
        pieces += sql + "\n;\n"
    for at, why in sql_changes.changes(pieces, one_way=True):
        return f"`RunSQL`: {why}, line {next(line for first, line in reversed(starts) if first <= at)}"
    return None


class _Names:
    """What the names in the file stand for."""

    def __init__(self, tree: ast.Module):
        made: Counter[str] = Counter()
        self._from: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                made[node.id] += 1
            elif isinstance(node, ast.alias):
                made[node.asname or node.name.split(".")[0]] += 1
                self._from.add(node.asname or node.name.split(".")[0])
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)):
                made[node.name or ""] += 1
            elif isinstance(node, ast.arg):
                made[node.arg] += 1
        self._once = {name for name, times in made.items() if times == 1 and "*" not in made}
        self._values: dict[str, ast.AST] = {}
        for node in tree.body:
            target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else None
            target = node.target if isinstance(node, ast.AnnAssign) else target
            value = getattr(node, "value", None)
            if isinstance(target, ast.Name) and target.id in self._once and value:
                self._values[target.id] = value
        # A list can be added to wherever it is named, so one counts only when nothing but a `RunSQL` names it.
        runs = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _name(n) == "RunSQL"]
        given = [a for n in runs for a in (*n.args, *(k.value for k in n.keywords))]
        named = Counter(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load))
        self._lists = {
            n for n, times in Counter(a.id for a in given if isinstance(a, ast.Name)).items() if named[n] == times
        }

    def items(self, node: ast.AST | None) -> list[ast.expr] | None:
        """What a list holds, written out there or under a name; None for anything else."""
        if isinstance(node, ast.Name) and node.id in self._lists:
            node = self._values.get(node.id)
        return node.elts if isinstance(node, (ast.List, ast.Tuple)) else None

    def text(self, node: ast.AST | None, deep: int = 0) -> str | None:
        """The text a node is, when all of it is written out in this file: there, under names the file gives once and
        for all, or put together from those."""
        if deep > 20:
            return None
        if isinstance(node, ast.Call) and _name(node) in ("dedent", "strip") and not node.keywords:
            inner = node.args[0] if node.args else getattr(node.func, "value", None)
            return self.text(inner, deep + 1) if len(node.args) == (_name(node) == "dedent") else None
        if isinstance(node, ast.Name):
            return self.text(self._values.get(node.id), deep + 1)
        parts: list[ast.expr] = []
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            parts = [node.left, node.right]
        elif isinstance(node, ast.JoinedStr):
            parts = node.values
        elif isinstance(node, ast.FormattedValue) and node.conversion == -1 and node.format_spec is None:
            parts = [node.value]
        else:
            return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None
        said = [self.text(part, deep + 1) for part in parts]
        return None if None in said else "".join(s for s in said if s is not None)

    def imported(self, call: ast.AST) -> bool:
        """Whether what is called comes from elsewhere in the app, and isn't made or replaced in this file."""
        root = call.func if isinstance(call, ast.Call) else call
        while isinstance(root, ast.Attribute):
            root = root.value
        return isinstance(root, ast.Name) and root.id in self._from and root.id in self._once


def _sql(operation: ast.AST, names: _Names) -> str | None:
    """The SQL of a `RunSQL`, or None when a part of it isn't written out in the file. Given as a list, each item is a
    statement, alone or with its values."""
    given = _argument(operation, "sql", 0)
    if (items := names.items(given)) is None:
        return "" if isinstance(given, ast.Attribute) and given.attr == "noop" else names.text(given)
    said = [names.text(i.elts[0] if isinstance(i, ast.Tuple) and len(i.elts) == 2 else i) for i in items]
    return None if None in said else "\n;\n".join(s for s in said if s is not None)


def _tree(data: bytes) -> ast.Module | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(data)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _operations(tree: ast.Module | None) -> list[tuple[ast.expr, bool]] | None:
    """The operations in order, each with whether the database sees it; None when they can't be read."""
    if tree is None:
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
    return _flat(found[0]) if len(found) == 1 == len(named) else None


def _flat(listed: ast.AST | None, runs: bool = True) -> list[tuple[ast.expr, bool]] | None:
    """The list's operations, those inside a `SeparateDatabaseAndState` too: its `state_operations` only tell Django."""
    if not isinstance(listed, ast.List):
        return None
    out: list[tuple[ast.expr, bool]] = []
    for operation in listed.elts:
        if _name(operation) != "SeparateDatabaseAndState":
            out.append((operation, runs))
            if _name(operation) == "RunSQL" and (told := _argument(operation, "state_operations", 2)):
                out += _flat(told, False) or []
            continue
        for place, key in enumerate(("database_operations", "state_operations")):
            given = _argument(operation, key, place)
            inner = _flat(given, runs and not place) if given else []
            if inner is None or any(k.arg is None for k in getattr(operation, "keywords", [])):
                return None
            out += inner
    return out


def _name(node: ast.AST) -> str:
    return _name_of(node.func if isinstance(node, ast.Call) else None)


def _name_of(called: ast.AST | None) -> str:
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
    given = {}
    if isinstance(field, ast.Call):
        given = {k.arg or "**": ast.unparse(k.value) for k in field.keywords}
        places = ("to", "on_delete") if _name(field) in LINKS else ("verbose_name",)
        given |= {places[n] if n < len(places) else str(n): ast.unparse(a) for n, a in enumerate(field.args)}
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
    elif name == "RenameField":
        model = _text(operation, "model_name", 0)
        if was := columns.pop((model, _text(operation, "old_name", 1)), None):
            columns[model, _text(operation, "new_name", 2)] = was
    elif name == "RenameModel":
        old, new = _text(operation, "old_name", 0), _text(operation, "new_name", 1)
        for key in [k for k in columns if k[0] == old]:
            columns[new, key[1]] = columns.pop(key)


def _changes_values(columns: Columns, operation: ast.AST) -> str | None:
    """What makes this change to a column one that can alter its values, or None."""
    was = columns.get((_text(operation, "model_name", 0), _text(operation, "name", 1)))
    kind, now = _column(_argument(operation, "field", 2))
    if was is None or not kind:
        return "changes a column whose earlier form it can't find"
    old_kind, old = was
    if old_kind != kind and (old_kind, kind) not in SAME_VALUES:
        return f"turns a {old_kind} into a {kind}"
    old, now = ({"max_length": LENGTHS[k], **c} if k in LENGTHS else c for k, c in ((old_kind, old), (kind, now)))
    for key in sorted({k for k in {*old, *now} if old.get(k) != now.get(k)} - LEAVES_VALUES):
        if key == "null" and now.get(key) == "True":
            continue
        if key == "max_length" and _longer(old.get(key), now.get(key)):
            continue
        return f"changes the column's `{key}`"
    return None


def _longer(old: str | None, new: str | None) -> bool:
    return new is None or bool(old and old.isdigit() and new.isdigit() and int(new) >= int(old))
