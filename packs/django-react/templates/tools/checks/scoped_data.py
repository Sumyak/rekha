"""The scoped-data check: every query is scoped to one organisation (section 05: R-TENANT and the owner's
"never show one organisation's data to another" rules).

The guard runs with the code: a `ScopedModel` (modules.core.api) refuses to be read or written outside
`scoped(organisation)`, and backend/tests/rules/test_tenant_leak.py checks every model and manager
against the database. This check says so earlier, in backend/modules (accounts and core, tests and
migrations aside):
- every model is a ScopedModel, or listed in the instance's `exempt` (module.Model, by decision);
- no manager that isn't scoped on a model: `models.Manager()`, `QuerySet.as_manager()`,
  `Manager.from_queryset(...)()`, or a manager class of the file that doesn't subclass ScopedManager;
- no way round the managers: raw SQL (`django.db.connection`, `connections`,
  `transaction.get_connection()`, a database driver, `RawSQL`, `.raw()`, `.extra()`), the base manager
  (`_base_manager`, `_meta.base_manager`), a plain `Manager.get_queryset(...)`, a QuerySet built by
  hand, or a many-to-many's link table (`.through`, whose manager is plain);
- no way in from a table every organisation shares: a scoped model's key to one (users, an
  organisation, an exempt model) is hidden, `related_name="+"`, so no query on the shared table can
  join to an organisation's rows; and no lookup is written through a hidden key's own name (`"+__..."`);
- no `unscoped(...)` outside tasks.py and management commands: what answers a person sees one organisation. Work
  that is meant to cross them is in the instance's `across` (orders/totals/service.py:this_month, by decision);
- no `yield` inside `with scoped(...)` or `with unscoped(...)`: while the generator is paused, its scope
  is its caller's too, and one that is dropped half way leaves the scope behind.
An owner's rule names its `models` instead: each definition of each must be a ScopedModel.

The [[instance]] in tools/checks/scoped_data.toml: `exempt` and `across` (R-TENANT) or `models` (an owner's rule),
`message`, `fix`. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "scoped-data"
MODULES = "backend/modules"
CODE = (f"{MODULES}/**/*.py",)
OUTSIDE = (
    f"{MODULES}/accounts/**",
    f"{MODULES}/core/**",
    "**/migrations/**",
    "**/tests/**",
    "**/test_*.py",
    "**/conftest.py",
)
LABEL = re.compile(r"([a-z][a-z0-9_]*)\.([A-Z][A-Za-z0-9]*)")
PLACE = re.compile(r"[a-z][\w/]*\.py:\w+")
NO_ONE_WAITS = ("**/tasks.py", "**/management/commands/**")  # jobs and commands: nobody is shown what they read
ORM = "use the ORM inside scoped(organisation) (from modules.core.api)"


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    for key in ("exempt", "models"):
        for label in checklib.strings(instance.get(key), f"{where}: {key}"):
            if not LABEL.fullmatch(label):
                raise checklib.DataError(
                    f"{where}: `{label}` in {key} isn't module.Model. Fix: write it like orders.Receipt."
                )
    for place in checklib.strings(instance.get("across"), f"{where}: across"):
        if not PLACE.fullmatch(place):
            raise checklib.DataError(
                f"{where}: `{place}` in across isn't a file and its function. Fix: write it like orders/totals/service.py:this_month."
            )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    models = checklib.strings(instance.get("models"), "models")
    return sorted({f"{MODULES}/{m.split('.')[0]}/**" for m in models}) or [f"{MODULES}/**"]


CROSSES = "`{name}` reads every organisation's rows (`unscoped`)"
ASK = (
    "work inside scoped(the signed-in user's organisation). Is it meant to cross organisations, like a head office's "
    "totals? Ask the owner; on a yes add `{}` to `across` in tools/checks/scoped_data.toml, with a decision that "
    "quotes them, and test that only those people get it"
)


# --- reading a file -------------------------------------------------------------------------------------------------


def _name(node: ast.expr) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _root(node: ast.expr) -> str:
    while isinstance(node, ast.Attribute | ast.Call | ast.Subscript):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else ""


def _abstract(node: ast.ClassDef) -> bool:
    for item in node.body:
        if isinstance(item, ast.ClassDef) and item.name == "Meta":
            for stmt in item.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "abstract" for t in stmt.targets)
                    and isinstance(stmt.value, ast.Constant)
                    and stmt.value.value is True
                ):
                    return True
    return False


def models_in(tree: ast.Module) -> dict[str, tuple[int, bool, bool]]:
    """Model classes in a file: name -> (line, scoped, abstract). A class is a model when a base is
    `Model` or a model class of the same file; it is scoped when a base is `ScopedModel` or a scoped
    class of the same file. Bases from elsewhere are left to the leak test."""
    found: dict[str, tuple[int, bool, bool]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        bases = [_name(b) for b in node.bases]
        scoped = "ScopedModel" in bases or any(found.get(b, (0, False, False))[1] for b in bases)
        if scoped or "Model" in bases or any(b in found for b in bases):
            found[node.name] = (node.lineno, scoped, _abstract(node))
    return found


def managers_in(tree: ast.Module) -> tuple[set[str], set[str]]:
    """Manager classes of the file: (scoped ones, the others). Scoped: subclasses of ScopedManager."""
    scoped, loose = {"ScopedManager"}, set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = [_name(b) for b in node.bases]
            if any(b in scoped for b in bases):
                scoped.add(node.name)
            elif any(b.endswith("Manager") or b in loose for b in bases):
                loose.add(node.name)
    return scoped, loose


def _loose_manager(value: ast.expr, scoped: set[str], loose: set[str]) -> bool:
    """Whether a class attribute's value makes a manager that isn't scoped."""
    if not isinstance(value, ast.Call):
        return False
    func = value.func
    if isinstance(func, ast.Call) and isinstance(func.func, ast.Attribute) and func.func.attr == "from_queryset":
        return _name(func.func.value) not in scoped  # X.from_queryset(Q)(): scoped only when X is
    name = _name(func)
    if name == "as_manager":
        return True  # QuerySet.as_manager() makes a plain Manager, whatever the QuerySet
    return name not in scoped and (name in loose or name.endswith("Manager"))


KEYS = ("ForeignKey", "OneToOneField", "ManyToManyField")
# A lookup written through a hidden key's own name: "+__cents", "orders__+__cents__gt".
HIDDEN_LOOKUP = re.compile(r"(?:\w+__)*\+(?:__\w+)+|(?:\w+__)+\+")
HIDE = (
    'give the key related_name="+", and find the rows from this side, inside scoped(organisation) '
    "(like Order.objects.filter(buyer=user))"
)


def _shared_target(call: ast.Call, app: str, exempt: set[str]) -> bool:
    """Whether a key's target is, as written, a table every organisation shares: the user model, a model
    of accounts or core, or an exempt model. (A target that can't be told here is left to the leak test.)"""
    target = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "to"), None)
    if isinstance(target, ast.Attribute):
        return target.attr == "AUTH_USER_MODEL"
    if isinstance(target, ast.Call):
        return _name(target.func) == "get_user_model"
    if isinstance(target, ast.Name):
        return target.id in ("Organisation", "User") or f"{app}.{target.id}" in exempt
    if isinstance(target, ast.Constant) and isinstance(target.value, str):
        label = target.value if "." in target.value else f"{app}.{target.value}"
        return label.split(".")[0] in ("accounts", "core", "auth") or label in exempt
    return False


def _open_keys(node: ast.ClassDef, app: str, exempt: set[str]) -> list[tuple[int, str]]:
    """(line, field name) for each key of a scoped model to a shared table that isn't hidden."""
    found = []
    for stmt in node.body:
        value = stmt.value if isinstance(stmt, ast.Assign | ast.AnnAssign) else None
        if not isinstance(value, ast.Call) or _name(value.func) not in KEYS or not _shared_target(value, app, exempt):
            continue
        name = next((k.value for k in value.keywords if k.arg == "related_name"), None)
        hidden = isinstance(name, ast.Constant) and isinstance(name.value, str) and name.value.endswith("+")
        if not hidden:
            targets = (
                stmt.targets
                if isinstance(stmt, ast.Assign)
                else [stmt.target]
                if isinstance(stmt, ast.AnnAssign)
                else []
            )
            found.append((stmt.lineno, next((t.id for t in targets if isinstance(t, ast.Name)), "a key")))
    return found


def _yields_in_scope(tree: ast.Module) -> list[tuple[int, str]]:
    """(line, `scoped` or `unscoped`) for each `yield` inside a `with scoped(...)` or `with unscoped(...)`
    block (a function defined inside the block runs later, so it isn't inside)."""
    found: list[tuple[int, str]] = []

    def visit(node: ast.AST, scope: str | None) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            scope = None
        if isinstance(node, ast.Yield | ast.YieldFrom) and scope:
            found.append((node.lineno, scope))
        if isinstance(node, ast.With | ast.AsyncWith):
            opened = [
                _name(item.context_expr.func)
                for item in node.items
                if isinstance(item.context_expr, ast.Call) and _name(item.context_expr.func) in ("scoped", "unscoped")
            ]
            for item in node.items:
                visit(item, scope)
            for child in node.body:
                visit(child, opened[0] if opened else scope)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, None)
    return found


def crossings(tree: ast.Module) -> list[tuple[int, str]]:
    """(line, the function or class at the top of the file) for each use of `unscoped`, under any name."""
    names = {
        a.asname or a.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for a in node.names
        if a.name == "unscoped"
    }
    found = []
    for top in tree.body:
        for node in ast.walk(top):
            if (isinstance(node, ast.Name) and node.id in names) or (
                isinstance(node, ast.Attribute) and node.attr == "unscoped"
            ):
                found.append((node.lineno, getattr(top, "name", "") or "module"))
    return sorted(set(found))


# Database drivers and toolkits: a connection of their own runs SQL no scope sees.
DRIVERS = ("psycopg", "psycopg2", "psycopg_pool", "asyncpg", "pg8000", "sqlalchemy", "sqlite3")


def _imports_raw_sql(node: ast.Import | ast.ImportFrom) -> str | None:
    if isinstance(node, ast.Import):
        found = [a.name for a in node.names if a.name.split(".")[0] in DRIVERS]
        return f"the {found[0]} driver" if found else None
    source, names = node.module or "", {a.name for a in node.names}
    if source.split(".")[0] in DRIVERS and node.level == 0:
        return f"the {source.split('.')[0]} driver"
    if source == "django.db" and names & {"connection", "connections"}:
        return "django.db.connection"
    if source.startswith("django.db") and "RawSQL" in names:
        return "RawSQL"
    return None


def _django_db_names(tree: ast.Module) -> set[str]:
    """The names django.db goes by in a file (`django`, `db`, or an alias)."""
    names = {"django", "db"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.asname for a in node.names if a.asname and a.name in ("django", "django.db")}
        elif isinstance(node, ast.ImportFrom) and node.module == "django":
            names |= {a.asname or a.name for a in node.names if a.name == "db"}
    return names


def problems(text: str, exempt: set[str], app: str) -> list[tuple[int, str, str | None]]:
    """(line, what, fix) for one file of a module; fix None means the instance's own."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    out: list[tuple[int, str, str | None]] = []
    models = models_in(tree)
    scoped_managers, loose_managers = managers_in(tree)
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name not in models:
            continue
        line, scoped, abstract = models[node.name]
        if not scoped and not abstract and f"{app}.{node.name}" not in exempt:
            out.append((line, f"the model {app}.{node.name} isn't scoped to an organisation", None))
        if f"{app}.{node.name}" in exempt:
            continue
        for stmt in node.body:
            value = stmt.value if isinstance(stmt, ast.Assign | ast.AnnAssign) else None
            if value is not None and _loose_manager(value, scoped_managers, loose_managers):
                out.append(
                    (
                        stmt.lineno,
                        f"{app}.{node.name} has a manager that isn't scoped",
                        "make it a ScopedManager (from modules.core.api), or a subclass of it",
                    )
                )
        for key_line, key in _open_keys(node, app, exempt) if scoped else ():
            what = (
                f"{app}.{node.name}: `{key}` links to a table every organisation shares, "
                f"so a query on that table could join to every organisation's {app}.{node.name} rows"
            )
            out.append((key_line, what, HIDE))
    for yield_line, scope in _yields_in_scope(tree):
        out.append(
            (
                yield_line,
                f"`yield` inside `with {scope}(...)`: while the generator is paused its scope is its caller's too, "
                "and one dropped half way leaves the scope behind",
                "read the rows inside the scope (`rows = list(...)`), and yield them after the block",
            )
        )
    django_db = _django_db_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom) and (what := _imports_raw_sql(node)):
            out.append((node.lineno, f"raw SQL through {what} can't be scoped", ORM))
        elif isinstance(node, ast.Attribute) and node.attr == "RawSQL":
            out.append((node.lineno, "raw SQL through RawSQL can't be scoped", ORM))
        elif isinstance(node, ast.Attribute) and node.attr in ("connection", "connections"):
            if _root(node.value) in django_db:
                out.append((node.lineno, "raw SQL through django.db.connection can't be scoped", ORM))
        elif isinstance(node, ast.Attribute) and node.attr == "get_connection":
            if _root(node.value) in django_db | {"transaction"}:  # not django.core.mail's
                out.append((node.lineno, "raw SQL through a database connection can't be scoped", ORM))
        elif isinstance(node, ast.Attribute) and node.attr in ("_base_manager", "base_manager"):
            what = f"`{node.attr}` is the manager Django itself follows keys with, not one for the product's queries"
            out.append((node.lineno, what, "query through `objects`"))
        elif isinstance(node, ast.Attribute) and node.attr == "through":
            what = "`.through` is a many-to-many's link table, and its plain manager sees every organisation's links"
            fix = (
                "change the links through the related manager (`box.shelves.add(...)`) inside scoped(organisation); "
                "a link table with columns of its own is a ScopedModel, named in `through=`"
            )
            out.append((node.lineno, what, fix))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and HIDDEN_LOOKUP.fullmatch(node.value):
            what = f"a lookup through a hidden key (`{node.value}`) joins a shared table to every organisation's rows"
            out.append((node.lineno, what, "query the scoped model itself, inside scoped(organisation)"))
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "get_queryset"
            and _name(node.value) in ("Manager", "BaseManager")
        ):
            out.append((node.lineno, "a plain Manager's get_queryset() isn't scoped", "query through `objects`"))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("raw", "extra"):
            out.append((node.lineno, f"`.{node.func.attr}()` runs SQL the organisation scope can't see", ORM))
        elif isinstance(node, ast.Call) and _name(node.func).endswith("QuerySet"):
            out.append((node.lineno, "a QuerySet built by hand isn't scoped", "query through the model's own manager"))
    return out


def definitions(root: Path, label: str) -> list[tuple[str, int, bool]]:
    """Every definition of `module.Model` in its module: (path, line, scoped)."""
    app, name = label.split(".")
    folder = root / MODULES / app
    found = []
    for path in sorted(folder.rglob("*.py")) if folder.is_dir() else []:
        rel = path.relative_to(root).as_posix()
        if checklib.matches(rel, ("**/migrations/**", "**/tests/**", "**/test_*.py")):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if f"class {name}" not in text:
            continue
        tree = checklib.parse(text)
        model = models_in(tree).get(name) if tree else None
        if model is not None:
            found.append((rel, model[0], model[1]))
    return found


# --- the check --------------------------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """An owner's rule reads its models' modules on every run; R-TENANT reads `files` (all, by default)."""
    found: list[Violation] = []
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    for instance in instances:
        validate(instance)
        rule, message, fix = instance["rule"], instance["message"], instance["fix"]
        named = checklib.strings(instance.get("models"), "models")
        for label in named:  # an owner's rule: these models are scoped
            places = definitions(root, label)
            if not places:
                found.append(
                    Violation(
                        rule,
                        checklib.data_path(CAPABILITY),
                        None,
                        f"{message}: {label} isn't a model in {MODULES}/{label.split('.')[0]}",
                        "name the model as it is now (it may have been renamed), or take the rule out with a decision",
                    )
                )
            for rel, line, scoped in places:
                if not scoped:
                    found.append(Violation(rule, rel, line, f"{message}: {label} isn't scoped to an organisation", fix))
        if named:
            continue
        exempt = set(checklib.strings(instance.get("exempt"), "exempt"))
        across = set(checklib.strings(instance.get("across"), "across"))
        for rel in universe:
            if not checklib.matches(rel, CODE) or checklib.matches(rel, OUTSIDE) or not (root / rel).is_file():
                continue
            app = rel.split("/")[2]
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            for line, what, how in problems(text, exempt, app):
                found.append(Violation(rule, rel, line, f"{message}: {what}", how or fix))
            tree = None if checklib.matches(rel, NO_ONE_WAITS) else checklib.parse(text)
            for line, name in crossings(tree) if tree else ():
                place = f"{rel.removeprefix(MODULES + '/')}:{name}"
                if place not in across:
                    found.append(Violation(rule, rel, line, f"{message}: {CROSSES.format(name=name)}", ASK.format(place)))
    return found


def unwritten(rule_id: str, target: str, root: Path = checklib.ROOT) -> str | None:
    """Why `make rule-activate` can't switch `rule_id` on for the model `target` yet: the model isn't written.
    None when it is (plan 08 T9, step 1)."""
    if checklib.model_at(target, root) is None:
        return f"{target} isn't a model in {MODULES}/{target.split('.')[0]} yet"
    return None


# --- the planted example ---------------------------------------------------------------------------------------------


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """R-TENANT: a model that isn't scoped, a second manager that isn't, raw SQL, and a read of every
    organisation's rows, in the first module that isn't accounts or core. An owner's rule: each of its models, written again without the scope."""
    validate(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    named = checklib.strings(instance.get("models"), "models")
    if named:
        return {
            f"{MODULES}/{app}/{tag}{f'_{at}' if at else ''}.py": (
                f"from django.db import models\n\n\nclass {name}(models.Model):\n"
                f'    class Meta:\n        app_label = "{app}"\n'
            )
            for at, (app, name) in enumerate(ref.split(".") for ref in named)
        }
    folder = root / MODULES
    modules = sorted(
        p.name
        for p in (folder.iterdir() if folder.is_dir() else [])
        if p.is_dir() and (p / "__init__.py").is_file() and p.name not in ("accounts", "core")
    )
    if not modules:
        raise checklib.DataError(
            f"{instance['rule']}: there's no module outside accounts and core to plant in. "
            "Fix: add one with `make new-module`."
        )
    at = f"{MODULES}/{modules[0]}"
    return {
        f"{at}/{tag}_model.py": "from django.db import models\n\n\nclass PlantedRow(models.Model):\n    pass\n",
        f"{at}/{tag}_manager.py": (
            "from django.db import models\n\nfrom modules.core.api import ScopedModel\n\n\n"
            "class PlantedRow(ScopedModel):\n    everything = models.Manager()\n"
        ),
        f"{at}/{tag}_sql.py": (
            "from django.db import connection\n\n\ndef planted():\n    with connection.cursor() as cursor:\n"
            '        cursor.execute("SELECT 1")\n'
        ),
        f"{at}/{tag}_across.py": (
            'from modules.core.api import unscoped\n\n\ndef planted():\n    with unscoped("a list"):\n        pass\n'
        ),
    }
