"""Which new migrations need no yes from the owner (R071.2): those that only add tables or columns.

One answer for the three places that gate a new migration (the hook's rules/ask_gate.py, CI's ci.py and the
planted examples in tools/checks/ask_gate.py), and for what `make new-migration DRY=1` prints, so they can't
disagree: why_not_add_only(kind, data, safe, beside) is None when the file is add-only, else the first thing in
it that isn't. `kind` is the stack's (stack.toml `[migrations] add_only`); a stack that names none has no add-only
migrations, and every new one waits for the owner, as before. `beside` is the folder's other migrations.

The file is read, never run or imported, and only what is listed here passes. Anything else is a reason: an
operation, argument, import or statement this doesn't know, a file it can't parse, a list some code builds.
So a mistake here asks the owner once too often, never once too few.

Django (`kind` "django"). The file is imports, then one `class Migration(migrations.Migration)`, whose body is
`initial`, `dependencies` and `operations` (each once, written out) and nothing else. Every operation is one of:

- `migrations.CreateModel` with written-out name, fields and options. Django's own fields only; options and
  arguments are plain values, or Django's indexes, constraints and validators with plain values in them. No
  managers, no bases but `models.Model`, no `managed`, `proxy` or `swappable`. A callable default may be one of
  Django's or the standard library's, or one the stack lists (`new_table_defaults`): a new table has no rows, so
  the migration never calls it.
- `migrations.AddField` whose column is safe on the rows already there:
  - it is nullable, or has a plain default (`default` or `db_default`: a written-out value that isn't None, or
    `dict` or `list`). No other callable, and no `auto_now` or `auto_now_add`: those write a made-up value into
    every old row;
  - a foreign key is nullable and has no default;
  - it isn't unique, a one-to-one key, a primary key or an auto field, and it asks for no index of its own
    (`db_index`, a slug field);
  - or it is a many-to-many field, which is a new table.
  A column added to a table the same file made just above is judged as part of that table, which is empty.
- `migrations.AddIndex`, `AddConstraint` or `AlterUniqueTogether` on a table the same file made just above, with
  what `CreateModel` may have in its options: makemigrations writes them so when a key comes between.

None of it may be a table or column another migration of the module (`beside`) already made or renamed to: with a
`db_table` or `db_column` of its own that "add" goes through, and the app reads the new, empty one from then on.

needs_nothing() is the other file that asks nothing: the folder's own `__init__.py`, empty.

Names that end up in SQL as written (tables, columns, indexes, constraints) are plain identifiers, and sizes are
whole numbers, since Django puts both into the statement unquoted or quoted only once. Standard library only."""

from __future__ import annotations

import ast
import io
import re
import tokenize
import warnings
from collections.abc import Callable, Collection, Iterable
from typing import Any

KINDS = ("django",)
MAX_BYTES = 1_000_000

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
MODEL = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?")

# What a migration may import, exactly so: no other name, no `as`, no `*`.
IMPORTS = frozenset(
    {
        "datetime",
        "uuid",
        "django.core.serializers.json",
        "django.core.validators",
        "django.db.models.deletion",
        "django.utils.timezone",
    }
)
FROM_IMPORTS = {"django.db": {"migrations", "models"}, "django.conf": {"settings"}, "decimal": {"Decimal"}}
TAKEN = frozenset({"django", "datetime", "uuid", "migrations", "models", "settings", "Decimal", "dict", "list"})

FIELDS = frozenset(
    {
        "AutoField",
        "BigAutoField",
        "SmallAutoField",
        "BigIntegerField",
        "BinaryField",
        "BooleanField",
        "CharField",
        "DateField",
        "DateTimeField",
        "DecimalField",
        "DurationField",
        "EmailField",
        "FileField",
        "FloatField",
        "ForeignKey",
        "GenericIPAddressField",
        "ImageField",
        "IntegerField",
        "JSONField",
        "ManyToManyField",
        "OneToOneField",
        "PositiveBigIntegerField",
        "PositiveIntegerField",
        "PositiveSmallIntegerField",
        "SlugField",
        "SmallIntegerField",
        "TextField",
        "TimeField",
        "URLField",
        "UUIDField",
    }
)
AUTO = frozenset({"AutoField", "BigAutoField", "SmallAutoField"})
ON_DELETE = frozenset({"CASCADE", "DO_NOTHING", "PROTECT", "RESTRICT", "SET_DEFAULT", "SET_NULL"})
NEW_TABLE_DEFAULTS = frozenset({"django.utils.timezone.now", "uuid.uuid4"})
PLAIN_OBJECTS = frozenset(
    {"Decimal", "uuid.UUID", "datetime.date", "datetime.datetime", "datetime.time", "datetime.timedelta"}
)
VALIDATOR = re.compile(r"django\.core\.validators\.(?:[A-Z]\w*Validator|validate_\w+)")
JSON_CODERS = frozenset({"django.core.serializers.json.DjangoJSONEncoder"})


class _No(Exception):
    """The first thing in the file that isn't add-only."""

    def __init__(self, why: str, node: ast.AST | None = None):
        line = getattr(node, "lineno", None)
        super().__init__(f"{why} (line {line})" if line else why)


def needs_nothing(rel: str, data: bytes | None) -> bool:
    """Whether the file at `rel` is a migrations folder's own `__init__.py` with nothing in it, which every module
    has. One further down isn't: a folder `0001_initial/` with an `__init__.py` is found before `0001_initial.py`."""
    return data is not None and not data.strip() and rel.split("/")[-2:] == ["migrations", "__init__.py"]


def why_not_add_only(kind: str, data: bytes, safe: Collection[str] = (), beside: Iterable[bytes] = ()) -> str | None:
    """None when the migration in `data` only adds tables or columns; otherwise why it waits for the owner.
    `safe`: the callables the stack lists as fine defaults in a new table (dotted names). `beside`: the contents of
    the other files in its folder, for the tables and columns the module already had."""
    if kind not in KINDS:
        return "this stack has no add-only migrations"
    if len(data) > MAX_BYTES:
        return "the file is too long to read"
    try:
        if tokenize.detect_encoding(io.BytesIO(data).readline)[0] != "utf-8":
            return "the file isn't written as plain UTF-8"
        data.decode("utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(data)  # the bytes, as Python reads the file
        _Django(safe).file(tree)
        _not_again(tree, beside)
    except _No as e:
        return str(e)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return "the file can't be read as Python"
    return None


# --- what the module already had ----------------------------------------------------------------------


def _made(tree: ast.AST) -> tuple[list[tuple[str, ast.AST]], list[tuple[str, str, ast.AST]], list[tuple[str, str]]]:
    """([(table, node)], [(table, column, node)], [(old table, new table)]) the operations in `tree` make, wherever
    they stand in it, in lower case as Django compares them. Only names written out are seen."""
    tables: list[tuple[str, ast.AST]] = []
    columns: list[tuple[str, str, ast.AST]] = []
    renamed: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        order = {
            "CreateModel": ("name", "fields"),
            "AddField": ("model_name", "name"),
            "RenameModel": ("old_name", "new_name"),
            "RenameField": ("model_name", "old_name", "new_name"),
        }.get(name)
        if order is None:
            continue
        args: dict[str, ast.AST] = dict(zip(order, node.args, strict=False))
        args |= {k.arg: k.value for k in node.keywords if k.arg}
        text = {k: v.value.lower() for k, v in args.items() if isinstance(v, ast.Constant) and isinstance(v.value, str)}
        if name == "RenameModel" and len(text) == 2:
            renamed.append((text["old_name"], text["new_name"]))
            tables.append((text["new_name"], node))
        elif name == "CreateModel" and "name" in text:
            tables.append((text["name"], node))
            fields = args.get("fields")
            for item in fields.elts if isinstance(fields, (ast.List, ast.Tuple)) else []:
                first = item.elts[0] if isinstance(item, ast.Tuple) and item.elts else None
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    columns.append((text["name"], first.value.lower(), item))
        elif "model_name" in text and (column := text.get("new_name" if name == "RenameField" else "name")):
            columns.append((text["model_name"], column, node))
    return tables, columns, renamed


def _not_again(tree: ast.Module, beside: Iterable[bytes]) -> None:
    """Refuses a table or column that another file beside this one makes (or renames to)."""
    tables: set[str] = set()
    columns: set[tuple[str, str]] = set()
    renames: list[tuple[str, str]] = []
    for data in beside:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                found = _made(ast.parse(data))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            continue  # Django can't load it either, so nothing here would run
        tables |= {table for table, _ in found[0]}
        columns |= {(table, column) for table, column, _ in found[1]}
        renames += found[2]
    for _ in renames:  # a renamed table keeps its columns, through every later name
        columns |= {(new, column) for old, new in renames for table, column in columns if table == old}
    made, added, _ = _made(tree)
    for table, node in made:
        if table in tables:
            raise _No(f"a table this module already had (`{table}`), so the new one takes the old one's place", node)
    for table, column, node in added:
        if (table, column) in columns:
            raise _No(f"a column `{table}` already had (`{column}`), so the new one takes the old one's place", node)


# --- the checks an argument can have: each takes the node and raises _No -----------------------------


def _literal(node: ast.AST) -> Any:
    """The value of a written-out literal: text, a number, True, False, None, and lists, tuples, sets and
    dicts of them."""
    if isinstance(node, ast.Constant) and (node.value is None or isinstance(node.value, (str, bytes, int, float))):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = _literal(node.operand)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return -value
    if isinstance(node, (ast.List, ast.Set)):
        return [_literal(item) for item in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_literal(item) for item in node.elts)
    if isinstance(node, ast.Dict):
        return [(_literal(k) if k is not None else _unpacked(node), _literal(v)) for k, v in _pairs(node)]
    raise _No("a value some code works out", node)


def _unpacked(node: ast.AST) -> Any:
    raise _No("arguments unpacked from somewhere else (`**`)", node)


def _pairs(node: ast.Dict) -> list[tuple[ast.expr | None, ast.expr]]:
    return list(zip(node.keys, node.values, strict=True))


def _is(want: Callable[[Any], bool], what: str) -> Callable[[ast.AST], None]:
    def check(node: ast.AST) -> None:
        if not want(_literal(node)):
            raise _No(f"a value that isn't {what}", node)

    return check


def _ident(value: Any) -> bool:
    return isinstance(value, str) and IDENT.fullmatch(value) is not None


def _idents(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and all(_ident(v) for v in value)


def _ordering(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and all(isinstance(v, str) and _ident(v.removeprefix("-")) for v in value)


def _together(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and (_idents(value) or all(_idents(v) for v in value))


TEXT = _is(lambda v: isinstance(v, str), "text")
BOOL = _is(lambda v: isinstance(v, bool), "True or False")
SIZE = _is(lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0, "a whole number")
NAME = _is(_ident, "a plain name")
NAMES = _is(_idents, "a list of plain names")
ORDERING = _is(_ordering, "a list of field names")
TOGETHER = _is(_together, "a list of field names")
PLAIN = _is(lambda v: True, "a plain value")
FALSE = _is(lambda v: v is False, "False")


def _dotted(node: ast.AST) -> str:
    """`a.b.c` as text, or "" when the node isn't a plain dotted name."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([node.id, *reversed(parts)])


def _keywords(call: ast.Call, what: str) -> dict[str, ast.expr]:
    """A call's keyword arguments; refuses `**` and a name given twice."""
    found: dict[str, ast.expr] = {}
    for keyword in call.keywords:
        if keyword.arg is None:
            _unpacked(call)
        elif keyword.arg in found:
            raise _No(f"{what} with `{keyword.arg}` twice", call)
        else:
            found[keyword.arg] = keyword.value
    return found


def _only_keywords(call: ast.Call, what: str) -> dict[str, ast.expr]:
    if call.args:
        raise _No(f"{what} whose arguments aren't named", call)
    return _keywords(call, what)


_Known = dict[str, dict[str, Callable[[ast.AST], None]]]  # a call's name: its arguments' checks


class _Django:
    def __init__(self, safe: Collection[str]):
        # a listed name whose first part the migration uses for something else could stand in for it
        self.safe = {name for name in safe if "." in name and name.split(".")[0] not in TAKEN}
        self.imports = IMPORTS | {name.rpartition(".")[0] for name in self.safe}
        self.imported: set[str] = set()
        self.made: set[str] = set()  # the tables this file made so far, in lower case as Django compares them

    # --- the file ---

    def file(self, tree: ast.Module) -> None:
        body = self._after_docstring(tree.body)
        while body and isinstance(body[0], (ast.Import, ast.ImportFrom)):
            self._import(body.pop(0))
        if len(body) != 1 or not isinstance(body[0], ast.ClassDef) or body[0].name != "Migration":
            extra = next((n for n in body if not (isinstance(n, ast.ClassDef) and n.name == "Migration")), None)
            raise _No(
                "code beside the imports and one `class Migration`" if extra else "no one `class Migration`", extra
            )
        self._migration(body[0])

    @staticmethod
    def _after_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
        first = body[0] if body else None
        text = (
            isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
        )
        return list(body[1:] if text else body)

    def _import(self, node: ast.stmt) -> None:
        if isinstance(node, ast.Import):
            for name in node.names:
                if name.asname is not None or name.name not in self.imports:
                    raise _No(f"an import it doesn't know (`{name.name}`)", node)
                self.imported.add(name.name)
        elif isinstance(node, ast.ImportFrom):
            for name in node.names:
                if node.level or name.asname is not None or name.name not in FROM_IMPORTS.get(node.module or "", ()):
                    raise _No(f"an import it doesn't know (`{name.name}` from `{node.module or '.'}`)", node)
                self.imported.add(name.name)

    def _migration(self, node: ast.ClassDef) -> None:
        plain = not node.keywords and not node.decorator_list and not getattr(node, "type_params", None)
        if not plain or len(node.bases) != 1 or self._name(node.bases[0]) != "migrations.Migration":
            raise _No("a `Migration` that isn't a plain `migrations.Migration`", node)
        found: dict[str, ast.expr] = {}
        for item in self._after_docstring(node.body):
            target = item.targets[0] if isinstance(item, ast.Assign) and len(item.targets) == 1 else None
            if not isinstance(item, ast.Assign) or not isinstance(target, ast.Name):
                raise _No("code in `class Migration`", item)
            if target.id not in ("initial", "dependencies", "operations"):
                raise _No(f"`{target.id}`, which changes how the migration runs", item)
            if target.id in found:
                raise _No(f"`{target.id}` twice", item)
            found[target.id] = item.value
        if "initial" in found:
            BOOL(found["initial"])
        if "dependencies" in found:
            self._dependencies(found["dependencies"])
        operations = found.get("operations")
        if not isinstance(operations, ast.List):
            raise _No("`operations` that isn't a written-out list", operations or node)
        if not operations.elts:
            raise _No("no operations", operations)
        for operation in operations.elts:
            self._operation(operation)

    def _dependencies(self, node: ast.expr) -> None:
        if not isinstance(node, ast.List):
            raise _No("`dependencies` that isn't a written-out list", node)
        for item in node.elts:
            if isinstance(item, ast.Call) and self._name(item.func) == "migrations.swappable_dependency":
                if item.keywords or [self._name(a) for a in item.args] != ["settings.AUTH_USER_MODEL"]:
                    raise _No("a dependency it doesn't know", item)
                continue
            value = _literal(item)
            if not (isinstance(value, tuple) and len(value) == 2 and all(isinstance(v, str) for v in value)):
                raise _No("a dependency it doesn't know", item)

    def _name(self, node: ast.AST) -> str:
        """The dotted name a node is, when the file imported what it starts with; "" otherwise. The imports are
        the only names a file can bind (nothing else passes), so each still means what was imported."""
        name = _dotted(node)
        root = name.split(".")[0]
        if root in ("migrations", "models", "settings", "Decimal"):
            return name if root in self.imported else ""
        return name if name.rpartition(".")[0] in self.imported or name == "datetime.timezone.utc" else ""

    # --- operations ---

    def _operation(self, node: ast.expr) -> None:
        name = self._name(node.func) if isinstance(node, ast.Call) else ""
        if name == "migrations.CreateModel":
            assert isinstance(node, ast.Call)
            self._create_model(node)
        elif name == "migrations.AddField":
            assert isinstance(node, ast.Call)
            self._add_field(node)
        elif name in ("migrations.AddIndex", "migrations.AddConstraint", "migrations.AlterUniqueTogether"):
            assert isinstance(node, ast.Call)
            self._on_new_table(name.removeprefix("migrations."), node)
        else:
            shown = name or (_dotted(node.func) if isinstance(node, ast.Call) else "")
            raise _No(
                f"`{shown}`, which isn't adding a table or a column" if shown else "an operation it can't read", node
            )

    def _create_model(self, call: ast.Call) -> None:
        args = _only_keywords(call, "a new table")
        for key, value in args.items():
            if key == "name":
                NAME(value)
            elif key == "fields":
                self._fields(value)
            elif key == "options":
                self._options(value)
            elif key == "bases":
                if not isinstance(value, ast.Tuple) or [self._name(b) for b in value.elts] != ["models.Model"]:
                    raise _No("a new table with a base that isn't `models.Model`", value)
            else:
                raise _No(f"a new table with `{key}`", value)
        if "name" not in args or "fields" not in args:
            raise _No("a new table with no name or fields", call)
        self.made.add(str(_literal(args["name"])).lower())

    def _fields(self, node: ast.expr) -> None:
        if not isinstance(node, ast.List) or not node.elts:
            raise _No("a new table whose fields aren't a written-out list", node)
        for item in node.elts:
            if not isinstance(item, ast.Tuple) or len(item.elts) != 2:
                raise _No("a field it can't read", item)
            NAME(item.elts[0])
            self._field(item.elts[1], new_table=True)

    def _add_field(self, call: ast.Call) -> None:
        args = _only_keywords(call, "a new column")
        if not {"model_name", "name", "field"} <= set(args) <= {"model_name", "name", "field", "preserve_default"}:
            raise _No("a new column it can't read", call)
        NAME(args["model_name"])
        NAME(args["name"])
        if "preserve_default" in args:
            BOOL(args["preserve_default"])
        self._field(args["field"], new_table=str(_literal(args["model_name"])).lower() in self.made)

    def _on_new_table(self, kind: str, call: ast.Call) -> None:
        """An index or a constraint on a table this file made, so it has no rows to scan or lock."""
        checks: dict[str, dict[str, Callable[[ast.AST], None]]] = {
            "AddIndex": {"model_name": NAME, "index": self._one(self._indexes)},
            "AddConstraint": {"model_name": NAME, "constraint": self._one(self._constraints)},
            "AlterUniqueTogether": {"name": NAME, "unique_together": TOGETHER},
        }
        args = _only_keywords(call, f"`{kind}`")
        if set(args) != set(checks[kind]):
            raise _No(f"`{kind}` it can't read", call)
        for key, value in args.items():
            checks[kind][key](value)
        if str(_literal(args["name" if kind == "AlterUniqueTogether" else "model_name"])).lower() not in self.made:
            raise _No(f"`migrations.{kind}` on a table that was there, which scans or locks its rows", call)

    # --- fields ---

    def _field(self, node: ast.expr, *, new_table: bool) -> None:
        name = self._name(node.func) if isinstance(node, ast.Call) else ""
        kind = name.removeprefix("models.")
        if not isinstance(node, ast.Call) or name != f"models.{kind}" or kind not in FIELDS:
            raise _No("a field it doesn't know", node)
        args = _only_keywords(node, f"a {kind}")
        checks = self._field_arguments(kind, new_table)
        for key, value in args.items():
            if key not in checks:
                raise _No(f"a {kind} with `{key}`", value)
            checks[key](value)
        if kind in ("ForeignKey", "OneToOneField", "ManyToManyField") and "to" not in args:
            raise _No(f"a {kind} to nothing", node)
        if not new_table:
            self._safe_on_old_rows(kind, args, node)

    def _field_arguments(self, kind: str, new_table: bool) -> dict[str, Callable[[ast.AST], None]]:
        checks: dict[str, Callable[[ast.AST], None]] = {
            **dict.fromkeys(("null", "blank", "editable", "serialize", "auto_created"), BOOL),
            **dict.fromkeys(("unique", "db_index", "primary_key"), BOOL),
            **dict.fromkeys(("verbose_name", "help_text", "db_comment"), TEXT),
            **dict.fromkeys(("choices", "error_messages"), PLAIN),
            "db_column": NAME,
            "db_default": self._value,
            "default": self._new_default if new_table else self._old_default,
            "validators": self._validators,
        }
        if kind in ("CharField", "EmailField", "SlugField", "URLField", "TextField", "BinaryField"):
            checks["max_length"] = SIZE
        if kind == "SlugField":
            checks["allow_unicode"] = BOOL
        elif kind == "DecimalField":
            checks |= {"max_digits": SIZE, "decimal_places": SIZE}
        elif kind in ("DateField", "DateTimeField", "TimeField"):
            checks |= {"auto_now": BOOL, "auto_now_add": BOOL}
        elif kind == "GenericIPAddressField":
            checks |= {"protocol": TEXT, "unpack_ipv4": BOOL}
        elif kind == "JSONField":
            checks |= {"encoder": self._coder, "decoder": self._coder}
        elif kind in ("FileField", "ImageField"):
            checks |= {"max_length": SIZE, "upload_to": TEXT, "width_field": NAME, "height_field": NAME}
        elif kind in ("ForeignKey", "OneToOneField", "ManyToManyField"):
            checks |= {"to": self._model, "related_name": TEXT, "related_query_name": TEXT, "limit_choices_to": PLAIN}
            if kind == "ManyToManyField":
                checks |= {"symmetrical": BOOL, "through": self._model, "through_fields": NAMES, "db_table": NAME}
            else:
                checks |= {"on_delete": self._on_delete, "to_field": NAME}
        return checks

    def _safe_on_old_rows(self, kind: str, args: dict[str, ast.expr], node: ast.AST) -> None:
        """The conditions for a column added to a table that may hold rows (the module's docstring)."""
        given = {key: _literal(args[key]) for key in ("null", "unique", "primary_key", "db_index") if key in args}
        if kind in AUTO or kind == "OneToOneField":
            raise _No(f"a new {kind} column, whose values must differ in every row already there", node)
        if given.get("unique") or given.get("primary_key"):
            raise _No(f"a new column that is {'unique' if given.get('unique') else 'the primary_key'}", node)
        if kind == "ManyToManyField":
            return
        if given.get("db_index") or kind == "SlugField":
            raise _No("a new column with an index built over the rows already there", node)
        if any(key in args and _literal(args[key]) for key in ("auto_now", "auto_now_add")):
            raise _No("a new column with auto_now, which writes today into every row already there", node)
        default = [k for k in ("default", "db_default") if k in args and not self._is_none(args[k])]
        if kind == "ForeignKey":
            if not given.get("null"):
                raise _No("a new key that isn't null for the rows already there", node)
            if default:
                raise _No("a new key with a default, which links every row already there", node)
        elif not given.get("null") and not default:
            raise _No("a new column that isn't null and has no default for the rows already there", node)

    @staticmethod
    def _is_none(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and node.value is None

    # --- arguments ---

    def _value(self, node: ast.AST) -> None:
        """A written-out value: a literal, or a Decimal, UUID, date, time or timedelta made from literals."""
        if not isinstance(node, ast.Call):
            PLAIN(node)
            return
        if self._plain_object(node.func) == "":
            raise _No("a value some code works out", node)
        for arg in [*node.args, *_keywords(node, "a value").values()]:
            if self._name(arg) != "datetime.timezone.utc" or "datetime" not in self.imported:
                PLAIN(arg)

    def _plain_object(self, node: ast.AST) -> str:
        name = self._name(node)
        return name if name in PLAIN_OBJECTS else ""

    def _old_default(self, node: ast.AST) -> None:
        """A default that is written into the rows already there: a plain value, or an empty dict or list."""
        if isinstance(node, ast.Name) and node.id in ("dict", "list"):
            return
        if isinstance(node, (ast.Name, ast.Attribute, ast.Lambda)):
            raise _No("a new column whose default some code works out for the rows already there", node)
        self._value(node)

    def _new_default(self, node: ast.AST) -> None:
        """A default in a table with no rows: the migration never calls it."""
        if self._name(node) in NEW_TABLE_DEFAULTS | self.safe:
            return
        self._old_default(node)

    def _model(self, node: ast.AST) -> None:
        if self._name(node) == "settings.AUTH_USER_MODEL":
            return
        _is(lambda v: isinstance(v, str) and MODEL.fullmatch(v) is not None, "a model's name")(node)

    def _on_delete(self, node: ast.AST) -> None:
        name = self._name(node)
        prefix, _, last = name.rpartition(".")
        if prefix not in ("models", "django.db.models.deletion") or last not in ON_DELETE:
            raise _No("an `on_delete` it doesn't know", node)

    def _coder(self, node: ast.AST) -> None:
        if self._name(node) not in JSON_CODERS:
            raise _No("a JSON encoder it doesn't know", node)

    def _validators(self, node: ast.AST) -> None:
        """Django's own validators, with plain values: a migration makes them and never runs them."""
        if not isinstance(node, ast.List):
            raise _No("validators that aren't a written-out list", node)
        for item in node.elts:
            made = item.func if isinstance(item, ast.Call) else item
            if VALIDATOR.fullmatch(self._name(made)) is None:
                raise _No("a validator it doesn't know", item)
            if isinstance(item, ast.Call):
                for arg in [*item.args, *_keywords(item, "a validator").values()]:
                    self._value(arg)

    # --- a new table's options ---

    def _options(self, node: ast.expr) -> None:
        checks: dict[Any, Callable[[ast.AST], None]] = {
            **dict.fromkeys(("verbose_name", "verbose_name_plural", "db_table_comment", "default_related_name"), TEXT),
            **dict.fromkeys(("db_table", "base_manager_name", "default_manager_name", "order_with_respect_to"), NAME),
            **dict.fromkeys(("permissions", "default_permissions", "get_latest_by"), PLAIN),
            "ordering": ORDERING,
            "unique_together": TOGETHER,
            "abstract": FALSE,
            "indexes": self._each(self._indexes),
            "constraints": self._each(self._constraints),
        }
        if not isinstance(node, ast.Dict):
            raise _No("a new table whose options aren't written out", node)
        for key, value in _pairs(node):
            name = _literal(key) if key is not None else _unpacked(node)
            if not isinstance(name, str) or name not in checks:
                raise _No(f"a new table with the option `{name}`", value)
            checks[name](value)

    @property
    def _indexes(self) -> _Known:
        return {"models.Index": {"fields": ORDERING}}

    @property
    def _constraints(self) -> _Known:
        return {
            "models.UniqueConstraint": {"fields": NAMES, "nulls_distinct": BOOL},
            "models.CheckConstraint": {"check": self._q},
        }

    def _each(self, known: _Known) -> Callable[[ast.AST], None]:
        """A written-out list of calls to the `known` names, each with its own named arguments."""

        def check(node: ast.AST) -> None:
            if not isinstance(node, ast.List):
                raise _No("a new table whose indexes or constraints aren't a written-out list", node)
            for item in node.elts:
                self._one(known)(item)

        return check

    def _one(self, known: _Known) -> Callable[[ast.AST], None]:
        def check(item: ast.AST) -> None:
            name = self._name(item.func) if isinstance(item, ast.Call) else ""
            if not isinstance(item, ast.Call) or name not in known:
                raise _No("an index or constraint it doesn't know", item)
            checks = {
                "name": NAME,
                "condition": self._q,
                "violation_error_message": TEXT,
                "violation_error_code": TEXT,
                **known[name],
            }
            for key, value in _only_keywords(item, f"a `{name}`").items():
                if key not in checks:
                    raise _No(f"a `{name}` with `{key}`", value)
                checks[key](value)

        return check

    def _q(self, node: ast.AST) -> None:
        """`models.Q(...)` over plain lookups and values, or `models.F("field")`."""
        if not isinstance(node, ast.Call) or self._name(node.func) != "models.Q":
            raise _No("a condition it can't read", node)
        for arg in node.args:
            if isinstance(arg, ast.Tuple) and len(arg.elts) == 2:
                NAME(arg.elts[0])
                self._q_value(arg.elts[1])
            else:
                self._q(arg)
        for key, value in _keywords(node, "a condition").items():
            if key == "_connector":
                _is(lambda v: v in ("AND", "OR", "XOR"), "AND, OR or XOR")(value)
            elif key == "_negated":
                BOOL(value)
            else:
                self._q_value(value)

    def _q_value(self, node: ast.AST) -> None:
        if isinstance(node, ast.Call) and self._name(node.func) == "models.F":
            if node.keywords or len(node.args) != 1:
                raise _No("a condition it can't read", node)
            NAME(node.args[0])
            return
        self._value(node)
