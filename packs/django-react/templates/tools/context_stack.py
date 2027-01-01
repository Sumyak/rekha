"""What the stack knows about a module, read from the code (plan 08 T0 and T4). Written by Rekha; standard
library only, and it writes nothing: the same input gives the same output, in a fixed order.

`ways_in(root, module)` is the one resolver for a module's entry points, by name:
- `endpoint:<METHOD> <path>`: a route the API serves from a file of the module. The API's routers are read
  from `backend/config/api.py`'s `api.add_router(...)` lines, under the API's own path in
  `backend/config/urls.py`, and followed into every router a router adds (`router.add_router(...)`). A
  router may be given as the import path the scaffold writes, as an object the file imports or defines,
  and every argument by position or by name; a route may be a decorator (`@router.post`,
  `@router.api_operation`) or a call (`router.add_api_operation(path, methods, view)`);
- `job:<module>.<name>`: a background job. In the module's `tasks.py` it is named by the function
  (`job:orders.expire_unpaid`); in any other file of the module, by that file's dotted path too
  (`job:orders.cancel_order.jobs.expire`). The job helper is found under any name it is imported as
  (`from modules.core.api import job as background`, `core.job`), as a decorator or as a call
  (`send = job()(_send)` is named `send`; an unbound `job()(_send)` is named `_send`, the name the worker
  registers it under). `@periodic(...)`, core's helper for a job the worker queues itself, declares one too;
- `later:<name>`: a `@later("<module>.<feature>.<handler>", …)` handler in the module's `workflow.py` files;
- `event:<event>`: an event handler, `@subscribe("payment.failed")` (or `subscribe("…")(handler)`): another
  module's `notify` runs it. A name that isn't written out (nor a constant of the same file) is
  `event:?<module>.<function>`;
- `command:<name>`: a management command, `management/commands/<name>.py` that binds the name `Command` (a
  class, an import or an assignment: Django runs whatever the file calls `Command`): a person or a schedule
  runs it.
Event handlers and commands count because each runs the module's code from outside it, like a job: a
behaviour rule can be broken through either. A job, a later action or a handler counts wherever in the file
it is registered: at the top, under an `if` or a `try`, in a class, or inside a function (an app's `ready()`).
Tests and migrations hold no way in.

Still not read: a router, a path or an event name built at run time (a variable from elsewhere, a loop);
Django's own signals (`@receiver(post_save, ...)`) and admin actions, which the pack doesn't use (events are
`subscribe`, and there is no admin site).
`tests/pack/test_context_stack.py` compares these names with what an installed sample really registers.

T9's rule check and `run_job` call `ways_in`; `tools/context.py` (`make context`) calls the rest of this file.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BACKEND = "backend"
MODULES = "backend/modules"
API = "backend/config/api.py"
URLS = "backend/config/urls.py"
PUBLIC, SCHEMAS, WORKFLOW = "api.py", "schemas.py", "workflow.py"  # a module's and a feature's own files
METHODS = ("get", "post", "put", "patch", "delete")
JOB_HELPERS = (
    "modules.core.api.job",
    "modules.core.jobs.job",
    "modules.core.jobs.periodic",  # core's own: a job the worker queues on a schedule
    "procrastinate.contrib.django.app.task",
)
LATER_HELPERS = ("modules.core.api.later", "modules.core.later.later")
SUBSCRIBE_HELPERS = ("modules.core.api.subscribe", "modules.core.events.subscribe")
SKIPPED_FOLDERS = ("tests", "migrations", "__pycache__")


# --- reading files ---------------------------------------------------------------------------------------------------

_PARSED: dict[tuple[str, int, int], ast.Module | None] = {}


def _parse(path: Path) -> ast.Module | None:
    """The file's syntax tree, or None when it is missing or doesn't parse (it then has no ways in). Kept for the
    length of the process by the file's size and time, so a file edited between two calls is read again."""
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _PARSED:
        try:
            _PARSED[key] = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            _PARSED[key] = None
    return _PARSED[key]


def _text(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _argument(call: ast.Call, position: int, name: str) -> ast.expr | None:
    """The argument given at `position`, or by `name`."""
    if len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == name), None)


def _package(root: Path, path: Path) -> str:
    """`backend/modules/orders/cancel_order/endpoint.py` -> `modules.orders.cancel_order` (the file's package)."""
    try:
        parts = path.relative_to(root / BACKEND).with_suffix("").parts
    except ValueError:
        return ""
    return ".".join(parts[:-1])


def _imported(tree: ast.Module, package: str = "", everywhere: bool = False) -> dict[str, str]:
    """The dotted path each top-level import binds: `from a.b import c as d` gives `d: a.b.c`; a relative
    import is read from `package` (the file's own). `everywhere` reads the imports inside functions and
    classes too (a helper imported in `ready()`), the file's top-level ones winning a name."""
    names: dict[str, str] = {}
    top = {id(node) for node in tree.body}
    nodes = [*(n for n in ast.walk(tree) if id(n) not in top), *tree.body] if everywhere else tree.body
    for node in nodes:
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".") if package else []
                parts = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
                base = ".".join([*parts, *([node.module] if node.module else [])])
            for alias in node.names:
                if alias.name != "*":
                    names[alias.asname or alias.name] = f"{base}.{alias.name}" if base else alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
                else:  # `import a.b.c` binds `a`
                    names[alias.name.split(".")[0]] = alias.name.split(".")[0]
    return names


def _dotted(node: ast.expr | None, names: dict[str, str]) -> str | None:
    """The dotted path an expression names: the string itself, or an imported name with its attributes."""
    if node is None:
        return None
    if (text := _text(node)) is not None:
        return text
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value, names)
        return f"{base}.{node.attr}" if base else None
    return None


def _helper(node: ast.expr, names: dict[str, str], helpers: tuple[str, ...]) -> bool:
    """Whether `node` (a decorator, or the function of a call) is one of `helpers`, under any name it is imported
    as. A bare name that no import binds counts when it is the helper's own name (a star import, say)."""
    target = node.func if isinstance(node, ast.Call) else node
    dotted = _dotted(target, names)
    if dotted is not None:
        return dotted in helpers
    own = {h.rsplit(".", 1)[1] for h in helpers}
    return isinstance(target, ast.Name) and target.id in own and target.id not in names


def _constants(tree: ast.Module) -> dict[str, str]:
    """The file's top-level `NAME = "text"` lines."""
    found: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and (value := _text(node.value)) is not None:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found[target.id] = value
    return found


def module_files(root: Path, module: str) -> list[Path]:
    """The module's Python files that can hold a way in or a public name: not its tests or its migrations."""
    folder = Path(root) / MODULES / module
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.rglob("*.py")
        if not any(part in SKIPPED_FOLDERS for part in p.relative_to(folder).parts[:-1])
        and not p.name.startswith("test_")
        and p.name != "conftest.py"
    )


# --- endpoints -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str  # the whole path: /api/orders/cancel_order/{id}/cancel
    file: str  # the file the route is declared in, from the repo's top
    line: int

    @property
    def name(self) -> str:
        return f"endpoint:{self.method} {self.path}"


def _api_prefix(root: Path) -> str:
    """Where the API is mounted: `path("api/", api.urls)` gives `/api`."""
    tree = _parse(root / URLS)
    if tree is not None:
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Attribute)
                and node.args[1].attr == "urls"
                and (mount := _text(node.args[0])) is not None
            ):
                return "/" + mount.strip("/") if mount.strip("/") else ""
    return "/api"


def _router_at(root: Path, dotted: str) -> tuple[Path, str] | None:
    """`modules.orders.cancel_order.endpoint.router` -> (its file, `router`); None when no such file is there."""
    parts = dotted.split(".")
    if len(parts) < 2:
        return None
    path = root / BACKEND / Path(*parts[:-1]).with_suffix(".py")
    if not path.is_file():
        path = root / BACKEND / Path(*parts[:-1]) / "__init__.py"
        if not path.is_file():
            return None
    return path, parts[-1]


def _join(*parts: str) -> str:
    out = ""
    for part in parts:
        out = out.rstrip("/") + part if part.startswith("/") else out + part
    return out


def _routes_of(
    root: Path, path: Path, router: str, prefix: str, chain: frozenset[tuple[str, str]] = frozenset()
) -> Iterator[Endpoint]:
    """Each route of the router named `router` in `path`, under `prefix`, and of every router it adds (a router
    that adds itself, or one that adds it, is read once)."""
    if (str(path), router) in chain:
        return
    chain = chain | {(str(path), router)}
    tree = _parse(path)
    if tree is None:
        return
    rel = path.relative_to(root).as_posix()
    names = _imported(tree, _package(root, path))

    def own(node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id == router

    def each(methods: ast.expr | None, route: str | None, line: int) -> Iterator[Endpoint]:
        if route is not None and isinstance(methods, ast.List | ast.Tuple):
            for element in methods.elts:
                if (method := _text(element)) is not None:
                    yield Endpoint(method.upper(), _join(prefix, route), rel, line)

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for deco in node.decorator_list:
                if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and own(deco.func.value)):
                    continue
                if deco.func.attr in METHODS and (route := _text(_argument(deco, 0, "path"))) is not None:
                    yield Endpoint(deco.func.attr.upper(), _join(prefix, route), rel, node.lineno)
                elif deco.func.attr == "api_operation":
                    yield from each(_argument(deco, 0, "methods"), _text(_argument(deco, 1, "path")), node.lineno)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and own(node.func.value):
            if node.func.attr == "add_api_operation":
                yield from each(_argument(node, 1, "methods"), _text(_argument(node, 0, "path")), node.lineno)
            elif node.func.attr == "add_router":
                sub_prefix, sub = _text(_argument(node, 0, "prefix")), _argument(node, 1, "router")
                if sub_prefix is None or sub is None:
                    continue
                if isinstance(sub, ast.Name) and sub.id not in names:  # a router this file defines
                    yield from _routes_of(root, path, sub.id, _join(prefix, sub_prefix), chain)
                elif (dotted := _dotted(sub, names)) is not None and (at := _router_at(root, dotted)):
                    yield from _routes_of(root, at[0], at[1], _join(prefix, sub_prefix), chain)


def endpoints(root: Path) -> list[Endpoint]:
    """Every route the API's routers serve (routes declared on the API object itself, like /health, belong to no
    module and are left out), sorted by path and method."""
    root = Path(root)
    tree = _parse(root / API)
    if tree is None:
        return []
    names = _imported(tree, "config")
    api = _api_prefix(root)
    found: set[Endpoint] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)) or node.func.attr != "add_router":
            continue
        prefix = _text(_argument(node, 0, "prefix"))
        dotted = _dotted(_argument(node, 1, "router"), names)
        if prefix is None or dotted is None or (at := _router_at(root, dotted)) is None:
            continue
        found.update(_routes_of(root, at[0], at[1], _join(api, prefix)))
    return sorted(found, key=lambda e: (e.path, e.method, e.file, e.line))


# --- jobs, later actions, event handlers, commands -------------------------------------------------------------------


@dataclass(frozen=True)
class Way:
    """A way in that isn't an endpoint: `kind` is job, later, event or command."""

    kind: str
    name: str
    file: str
    line: int
    function: str  # the function that runs, or the command's file name
    # The file itself binds the way in to its name (False: an unbound `job()(fn)` call, or one registered inside
    # a function or a class, where no name of the file's is the task).
    bound: bool = True

    @property
    def full(self) -> str:
        return f"{self.kind}:{self.name}"

    @property
    def importable(self) -> str:
        """The file's import path: `backend/modules/orders/tasks.py` -> `modules.orders.tasks`."""
        return ".".join(Path(self.file).with_suffix("").parts[1:]).removesuffix(".__init__")

    @property
    def attribute(self) -> str:
        """The name the file binds the way in to: the function, or the name a call's result is bound to."""
        return self.name.rsplit(".", 1)[-1]

    @property
    def registered(self) -> str:
        """The name the job runner registers a job under: its function's module and name."""
        return f"{self.importable}.{self.function}"


def _job_name(root: Path, module: str, path: Path, bound: str) -> str:
    dotted = ".".join(path.relative_to(root / MODULES / module).with_suffix("").parts)
    dotted = "" if dotted == "__init__" else dotted.removesuffix(".__init__")
    return f"{module}.{bound}" if dotted in ("tasks", "") else f"{module}.{dotted}.{bound}"


def _statements(body: list[ast.stmt], top: bool = True) -> Iterator[tuple[ast.stmt, bool]]:
    """Every statement of a file, however deep, with whether a name it binds is the file's own (`top`): True
    at the top and under an `if`, a `try`, a `with` or a loop there; False inside a function or a class."""
    for node in body:
        yield node, top
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yield from _statements(node.body, False)
            continue
        for name in ("body", "orelse", "finalbody"):
            inner = getattr(node, name, None)
            if isinstance(inner, list):
                yield from _statements([n for n in inner if isinstance(n, ast.stmt)], top)
        for handler in getattr(node, "handlers", None) or []:
            yield from _statements(handler.body, top)
        for case in getattr(node, "cases", None) or []:
            yield from _statements(case.body, top)


def _call_of(node: ast.stmt) -> tuple[ast.Call, ast.expr, str | None] | None:
    """(the helper call, the function given, the name bound) for `x = helper(...)(fn)` and `helper(...)(fn)`."""
    value = node.value if isinstance(node, ast.Assign | ast.Expr) else None
    if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Call) and value.args):
        return None
    bound = None
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        bound = node.targets[0].id
    return value.func, value.args[0], bound


def _binds(tree: ast.Module, name: str) -> int | None:
    """The line where the file itself binds `name` (a class, a function, an import or an assignment), or None."""
    for node, top in _statements(tree.body):
        if not top:
            continue
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name:
            return node.lineno
        imports = node.names if isinstance(node, ast.Import | ast.ImportFrom) else []
        if any((alias.asname or alias.name.split(".")[0]) == name for alias in imports):
            return node.lineno
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            return node.lineno
    return None


def _event(node: ast.expr | None, constants: dict[str, str], module: str, function: str) -> str:
    if (text := _text(node)) is not None:
        return text
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    return f"?{module}.{function}"


def other_ways(root: Path, module: str) -> list[Way]:
    """The module's jobs, later actions, event handlers and commands, sorted by kind and name."""
    root = Path(root)
    found: set[Way] = set()
    for path in module_files(root, module):
        tree = _parse(path)
        if tree is None:
            continue
        rel = path.relative_to(root).as_posix()
        names = _imported(tree, _package(root, path), everywhere=True)
        constants = _constants(tree)
        for node, top in _statements(tree.body):  # wherever it is registered: the top, an if, a class, ready()
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                for deco in node.decorator_list:
                    if _helper(deco, names, JOB_HELPERS):
                        name = _job_name(root, module, path, node.name)
                        found.add(Way("job", name, rel, node.lineno, node.name, top))
                    elif path.name == "workflow.py" and _helper(deco, names, LATER_HELPERS):
                        if isinstance(deco, ast.Call) and (name := _text(_argument(deco, 0, "name"))) is not None:
                            found.add(Way("later", name, rel, node.lineno, node.name))
                    elif isinstance(deco, ast.Call) and _helper(deco, names, SUBSCRIBE_HELPERS):
                        event = _event(_argument(deco, 0, "event"), constants, module, node.name)
                        found.add(Way("event", event, rel, node.lineno, node.name))
                continue
            if (called := _call_of(node)) is None:
                continue
            call, given, bound = called
            function = given.id if isinstance(given, ast.Name) else bound or "?"
            if _helper(call, names, JOB_HELPERS):
                name = _job_name(root, module, path, bound or function)
                found.add(Way("job", name, rel, call.lineno, function, top and bound is not None))
            elif _helper(call, names, SUBSCRIBE_HELPERS):
                event = _event(_argument(call, 0, "event"), constants, module, function)
                found.add(Way("event", event, rel, call.lineno, function))
    commands = root / MODULES / module / "management" / "commands"
    if commands.is_dir():
        for path in sorted(commands.glob("*.py")):
            tree = _parse(path)
            if path.name.startswith("_") or tree is None:
                continue
            if (line := _binds(tree, "Command")) is not None:  # Django runs whatever the file calls `Command`
                found.add(Way("command", path.stem, path.relative_to(root).as_posix(), line, path.stem))
    return sorted(found, key=lambda w: (w.kind, w.name, w.file, w.line))


def way(root: Path, name: str) -> Way | None:
    """The job, later action, event handler or command a way in's name gives (`job:orders.expire_unpaid`), or
    None when the module has no such way in."""
    kind, _, rest = name.partition(":")
    module = rest.split(".", 1)[0] if kind in ("job", "later") else ""
    modules = [module] if module else _all_modules(root)
    return next((w for m in modules for w in other_ways(root, m) if w.full == name), None)


def _all_modules(root: Path) -> list[str]:
    folder = Path(root) / MODULES
    return (
        sorted(p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith(("_", ".")))
        if folder.is_dir()
        else []
    )


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


def ways_in(root: Path, module: str) -> list[str]:
    """Every entry point of `module`, by name, sorted."""
    root = Path(root)
    folder = root / MODULES / module
    names = {e.name for e in endpoints(root) if _inside(root / e.file, folder)}
    names.update(w.full for w in other_ways(root, module))
    return sorted(names)


# --- the module map, the public API and its callers (plan 08 T4) -----------------------------------------------------

LAYERS = "architecture/layers.toml"
PUBLIC = "api.py"
NOT_FEATURES = {"tests", "migrations", "management", "__pycache__", "prompts", "evals", "eval_cases", "answers"}
FEATURES_UI = "frontend/src/features"
NOTIFY_HELPERS = ("modules.core.api.notify", "modules.core.events.notify")


def layers(root: Path) -> dict[str, object]:
    """`architecture/layers.toml`: {"layers": [[...], ...] top to bottom, "critical": [...]}; empty when it is
    missing or doesn't read."""
    import tomllib

    try:
        data = tomllib.loads((Path(root) / LAYERS).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError):
        return {"layers": [], "critical": []}
    rows = [[str(m) for m in row] for row in data.get("layers", []) if isinstance(row, list)]
    return {"layers": rows, "critical": [str(m) for m in data.get("critical", [])]}


def modules(root: Path) -> list[str]:
    """Every module: the layer map's, top to bottom, then any folder under backend/modules/ it doesn't name."""
    named = [m for row in layers(root)["layers"] for m in row]  # type: ignore[union-attr]
    return named + [m for m in _all_modules(root) if m not in named and (Path(root) / MODULES / m / PUBLIC).exists()]


def features(root: Path, module: str) -> list[str]:
    """The module's feature folders (a package folder that isn't tests, migrations or management)."""
    folder = Path(root) / MODULES / module
    if not folder.is_dir():
        return []
    return sorted(
        p.name
        for p in folder.iterdir()
        if p.is_dir() and p.name not in NOT_FEATURES and not p.name.startswith((".", "_")) and any(p.glob("*.py"))
    )


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """`cancel(order_id, by=…, *, reason) -> None`: names, defaults as `…`, and the return annotation."""
    args = node.args
    parts: list[str] = []
    positional = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(positional, defaults, strict=True):
        parts.append(f"{arg.arg}=…" if default is not None else arg.arg)
    if args.vararg:
        parts.append(f"*{args.vararg.arg}")
    elif args.kwonlyargs:
        parts.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        parts.append(f"{arg.arg}=…" if default is not None else arg.arg)
    if args.kwarg:
        parts.append(f"**{args.kwarg.arg}")
    returns = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{node.name}({', '.join(parts)}){returns}"


def _definitions(tree: ast.Module) -> dict[str, tuple[str, int]]:
    """name -> (what it is, line) for the file's top-level functions, classes and assignments."""
    found: dict[str, tuple[str, int]] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            found[node.name] = (_signature(node), node.lineno)
        elif isinstance(node, ast.ClassDef):
            found[node.name] = (f"{node.name} (class)", node.lineno)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, (target.id, node.lineno))
    return found


def _file_for(root: Path, dotted: str) -> Path | None:
    """`modules.core.clock` -> backend/modules/core/clock.py (or its package's __init__.py)."""
    base = Path(root) / BACKEND / Path(*dotted.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def public_api(root: Path, module: str) -> list[dict[str, object]]:
    """The module's public names, from its `api.py`: the names in `__all__` when it has one, otherwise its
    top-level functions, classes and imported names without a leading underscore. A name imported from another
    file is followed one hop to its definition. Each: {name, signature, source, line, sure, home, real}; a name
    that can't be followed has `sure` False and its signature is `name (?)`. `home` is the dotted path a
    re-exported name is imported from ("" for one api.py defines) and `real` its name there."""
    root = Path(root)
    path = root / MODULES / module / PUBLIC
    tree = _parse(path)
    if tree is None:
        return []
    rel = path.relative_to(root).as_posix()
    defined = _definitions(tree)
    imported = _imported(tree, _package(root, path))
    listed: list[str] | None = None
    for node in tree.body:
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        value = getattr(node, "value", None)
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) and isinstance(
            value, ast.List | ast.Tuple
        ):
            listed = [t for e in value.elts if (t := _text(e)) is not None]
    names = listed if listed is not None else [n for n in [*defined, *imported] if not n.startswith("_")]
    out: list[dict[str, object]] = []
    for name in sorted(dict.fromkeys(names)):
        if name in defined and name not in imported:
            signature, line = defined[name]
            out.append(
                {
                    "name": name,
                    "signature": signature,
                    "source": rel,
                    "line": line,
                    "sure": True,
                    "home": "",
                    "real": name,
                }
            )
            continue
        dotted = imported.get(name)
        if dotted is None:
            out.append(
                {
                    "name": name,
                    "signature": f"{name} (?)",
                    "source": rel,
                    "line": 0,
                    "sure": False,
                    "home": "",
                    "real": name,
                }
            )
            continue
        home, _, real = dotted.rpartition(".")
        target = _file_for(root, home)
        found = _definitions(t) if target is not None and (t := _parse(target)) is not None else {}
        if target is not None and real in found:
            signature, line = found[real]
            if real != name:
                signature = f"{name} = {signature}"
            out.append(
                {
                    "name": name,
                    "signature": signature,
                    "source": target.relative_to(root).as_posix(),
                    "line": line,
                    "sure": True,
                    "home": home,
                    "real": real,
                }
            )
        else:
            source = target.relative_to(root).as_posix() if target is not None else home
            out.append(
                {
                    "name": name,
                    "signature": f"{name} (?)",
                    "source": source,
                    "line": 0,
                    "sure": False,
                    "home": home,
                    "real": real,
                }
            )
    return out


def python_files(root: Path) -> list[Path]:
    """Every Python file under backend/, migrations and caches aside."""
    folder = Path(root) / BACKEND
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.rglob("*.py")
        if "migrations" not in p.parts and "__pycache__" not in p.parts and "node_modules" not in p.parts
    )


@dataclass(frozen=True)
class Link:
    """A use of a public name (or a file) of one module from another file: `sure` when read from an import, False
    when only a string names it."""

    name: str  # the public name, or "" for the file as a whole
    path: str
    line: int
    sure: bool


def links_to(root: Path, module: str, files: list[Path] | None = None) -> list[Link]:
    """Every use of `module`'s public API from outside the module: `from modules.orders.api import get_order`
    then `get_order(...)`, `orders_api.get_order(...)`, and a string that is the dotted path itself
    (`"modules.orders.api.cancel"`, a patch target: uncertain). Prose that mentions the path, a docstring or a
    message, is no link."""
    import re

    named = re.compile(rf"{re.escape(f'modules.{module}.api')}(?:\.([A-Za-z_]\w*))?(?:\.\w+)*")
    root = Path(root)
    api = f"modules.{module}.api"
    own = (root / MODULES / module).resolve()
    found: set[Link] = set()
    for path in files if files is not None else python_files(root):
        if _inside(path, own):
            continue
        tree = _parse(path)
        if tree is None:
            continue
        rel = path.relative_to(root).as_posix()
        names: dict[str, str] = {}  # local name -> public name
        aliases: set[str] = set()  # local names bound to the api module
        dotted_alias = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == api and not node.level:
                for alias in node.names:
                    names[alias.asname or alias.name] = alias.name
                    found.add(Link(alias.name, rel, node.lineno, True))
            elif isinstance(node, ast.ImportFrom) and node.module == f"modules.{module}" and not node.level:
                for alias in node.names:
                    if alias.name == "api":
                        aliases.add(alias.asname or "api")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == api:
                        if alias.asname:
                            aliases.add(alias.asname)
                        else:
                            dotted_alias = True
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in names and isinstance(node.ctx, ast.Load):
                found.add(Link(names[node.id], rel, node.lineno, True))
            elif isinstance(node, ast.Attribute):
                base = node.value
                if (isinstance(base, ast.Name) and base.id in aliases) or (dotted_alias and _dotted_text(base) == api):
                    found.add(Link(node.attr, rel, node.lineno, True))
            elif (text := _text(node)) is not None and (m := named.fullmatch(text.strip())):
                found.add(Link(m.group(1) or "", rel, getattr(node, "lineno", 0), False))
    return sorted(found, key=lambda link: (link.name, link.path, link.line, not link.sure))


def _dotted_text(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and (base := _dotted_text(node.value)) is not None:
        return f"{base}.{node.attr}"
    return None


_NAMED: dict[tuple[str, int, int], dict[str, set[tuple[int, bool]]]] = {}


def _named_in(root: Path, path: Path) -> dict[str, set[tuple[int, bool]]]:
    """Every dotted path the file imports or spells as a string: the lines it is on, and whether an import says so.
    Kept as `_parse` keeps the tree: `make context CHANGED=1` asks `importers_of` once for each changed file."""
    try:
        stat = path.stat()
    except OSError:
        return {}
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key in _NAMED:
        return _NAMED[key]
    named: dict[str, set[tuple[int, bool]]] = {}
    package = _package(root, path)
    tree = _parse(path)
    for node in ast.walk(tree) if tree is not None else ():
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".") if package else []
                parts = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
                base = ".".join([*parts, *([node.module] if node.module else [])])
            for dotted in (base, *(f"{base}.{a.name}" for a in node.names)):
                named.setdefault(dotted, set()).add((node.lineno, True))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                named.setdefault(alias.name, set()).add((node.lineno, True))
        elif (text := _text(node)) is not None:
            named.setdefault(text, set()).add((getattr(node, "lineno", 0), False))
    _NAMED[key] = named
    return named


def importers_of(root: Path, dotted: str, files: list[Path] | None = None) -> list[Link]:
    """Files that import the module `dotted` (`modules.orders.place_order.service`) or a name from it."""
    root = Path(root)
    found = [
        Link("", path.relative_to(root).as_posix(), line, sure)
        for path in (files if files is not None else python_files(root))
        for line, sure in _named_in(root, path).get(dotted, ())
    ]
    return sorted(found, key=lambda link: (link.path, link.line, not link.sure))


# --- events, tests, screens -------------------------------------------------------------------------------------------


def events_sent(root: Path, module: str) -> list[tuple[str, str, int]]:
    """(event, file, line) for each `notify("<event>", ...)` in the module's files."""
    root = Path(root)
    found: set[tuple[str, str, int]] = set()
    for path in module_files(root, module):
        tree = _parse(path)
        if tree is None:
            continue
        names = _imported(tree, _package(root, path))
        constants = _constants(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _helper(node, names, NOTIFY_HELPERS) and node.args:
                first = node.args[0]
                event = _text(first) or (constants.get(first.id) if isinstance(first, ast.Name) else None)
                if event is not None:
                    found.add((event, path.relative_to(root).as_posix(), node.lineno))
    return sorted(found)


def tests_of(root: Path, module: str) -> list[tuple[str, int]]:
    """(test folder, how many test files) for the module's own test folders, its own first."""
    folder = Path(root) / MODULES / module
    if not folder.is_dir():
        return []
    found: list[tuple[str, int]] = []
    for tests in sorted(folder.rglob("tests")):
        if tests.is_dir() and "__pycache__" not in tests.parts:
            count = len(list(tests.rglob("test_*.py")))
            found.append((tests.relative_to(Path(root)).as_posix() + "/", count))
    return sorted(found, key=lambda t: (t[0].count("/"), t[0]))


def screens_of(root: Path, module: str) -> list[str]:
    """The frontend feature folders of the module's features (`frontend/src/features/<feature>`)."""
    root = Path(root)
    return [f"{FEATURES_UI}/{f}" for f in features(root, module) if (root / FEATURES_UI / f).is_dir()]


def module_of(root: Path, path: str) -> str | None:
    """The module a path belongs to: backend/modules/<m>/..., or a frontend feature folder of one of its
    features."""
    parts = path.split("/")
    if len(parts) > 3 and parts[:2] == ["backend", "modules"]:
        return parts[2]
    if len(parts) > 3 and "/".join(parts[:3]) == FEATURES_UI:
        feature = parts[3]
        return next((m for m in modules(root) if feature in features(root, m)), None)
    return None


# --- rules, exceptions, kinds of change ------------------------------------------------------------------------------

TOOLS = Path(__file__).resolve().parent
KINDS = "tools/context_kinds.toml"
RULES_MD = "docs/rules.md"
RULES_JSON = "tools/checks/rules.json"
LONG_RULE = 300  # past this many characters, a rule is shown by its id and a link (OQ6)


def _checks(name: str) -> Any:
    """A module of tools/checks/ (the registry parser and the rule checks), with that folder on the import path,
    as the checks import each other. By name, so a type checker needn't resolve the folder."""
    import importlib
    import sys

    folder = str(TOOLS / "checks")
    if folder not in sys.path:
        sys.path.append(folder)
    return importlib.import_module(name)


def _named(value: object, module: str, feats: list[str]) -> bool:
    """Whether a rule's parameter names the module or a path in it."""
    if isinstance(value, list | tuple):
        return any(_named(v, module, feats) for v in value)
    if not isinstance(value, str):
        return False
    text = value.strip("`")
    prefixes = (f"backend/modules/{module}/", f"backend/modules/{module}/**", f"{module}.")
    ui = tuple(f"{FEATURES_UI}/{f}" for f in feats)
    return text == module or text.startswith(prefixes) or text == f"backend/modules/{module}" or text.startswith(ui)


def rules(root: Path) -> dict[str, object]:
    """The repo's rules, each joined from `tools/checks/rules.json` (its text and state) and `docs/rules.md`
    (its capabilities, parameters and optional lines). {"rules": [...], "problem": None or why docs/rules.md
    didn't read}. Each rule: id, text, state, waiting, source, checks [(capability, params)], module (a
    behaviour rule's), entry_points, not_applicable, checked, no_boundary, anchor."""
    import json

    root = Path(root)
    try:
        listed = json.loads((root / RULES_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        listed = []
    problem = None
    entries: dict[str, object] = {}
    try:
        registry = _checks("registry")

        for entry in registry.parse((root / RULES_MD).read_text(encoding="utf-8")):
            entries[entry.id] = entry
    except OSError:
        problem = f"{RULES_MD} is missing"
    except Exception as error:  # registry.RegistryError, and anything a broken file raises  # noqa: BLE001
        problem = str(error)
    out: list[dict[str, object]] = []
    seen: set[str] = set()
    for row in listed if isinstance(listed, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        seen.add(row["id"])
        out.append(_rule(row, entries.get(row["id"])))
    for rule_id, entry in entries.items():  # in docs/rules.md and not in rules.json (make verify fails on it)
        if rule_id not in seen:
            out.append(_rule({"id": rule_id, "text": getattr(entry, "text", ""), "state": "active"}, entry))
    return {"rules": out, "problem": problem}


def _rule(row: dict, entry: object | None) -> dict[str, object]:
    checks = list(getattr(entry, "checks", []) or [])
    module = next((str(p.get("module")) for c, p in checks if c == "rule-test" and p.get("module")), None)
    return {
        "id": row["id"],
        "text": str(row.get("text") or getattr(entry, "text", "")),
        "state": str(row.get("state", "active")),
        "waiting": list(row.get("waiting") or []),
        "source": str(row.get("source", "")),
        "checks": checks,
        "module": module,
        "entry_points": getattr(entry, "entry_points", None),
        "not_applicable": dict(getattr(entry, "not_applicable", {}) or {}),
        "checked": list(getattr(entry, "checked", None) or []),
        "no_boundary": bool(getattr(entry, "no_boundary", False)),
        "planted": list(getattr(entry, "planted", []) or []),
        "anchor": f"{RULES_MD}#{row['id'].lower()}",
        "in_registry": entry is not None,
    }


def rules_for(root: Path, module: str, every: list[dict[str, object]]) -> list[dict[str, object]]:
    """The rules whose parameters name the module or a path in it, or whose waiting target is in it."""
    feats = features(root, module)
    found = []
    for rule in every:
        named = rule["module"] == module or any(_named(p, module, feats) for _, p in rule["checks"] for p in p.values())  # type: ignore[union-attr]
        waits = any(_named(w, module, feats) for w in rule["waiting"])  # type: ignore[union-attr]
        if named or waits:
            found.append(rule)
    return found


def rule_tests(root: Path) -> dict[str, object]:
    """What the rule check sees of the behaviour rules' tests: {"tables": {slug: [(path, problems)]}, "wired":
    [(rule, entry, case, path, problems)]}; empty when the check can't be loaded."""
    try:
        checklib = _checks("checklib")
        rule_test = _checks("rule_test")

        files = checklib.checked(checklib.all_files(Path(root)))
        tables = {
            slug: [(path, list(problems)) for path, _, problems in found]
            for slug, found in rule_test.table_tests(Path(root), files).items()
        }
        wired = [(w.rule, w.entry, w.case, w.path, list(w.problems)) for w in rule_test.wiring_tests(Path(root), files)]
    except Exception:  # noqa: BLE001  (a repo without the rule check: nothing to say about its tests)
        return {"tables": {}, "wired": []}
    return {"tables": tables, "wired": wired}


def exceptions(root: Path, today: object) -> list[dict[str, object]]:
    """The recorded exceptions (`.rekha/exceptions.toml`, as the checks read them), each with `expired` by
    `today` and `path` (the file its target names, for R-SAST and R-SECRETS)."""
    try:
        recorded = _checks("exceptions")

        entries = recorded.load(Path(root), today)
    except Exception:  # noqa: BLE001  (no exceptions file, or none that reads)
        return []
    out = []
    for e in entries:
        path = e.target.split(":", 1)[0] if ":" in e.target and "/" in e.target else None
        out.append(
            {
                "rule": e.rule,
                "target": e.target,
                "reason": e.reason,
                "expires": e.expires.isoformat(),
                "decision": e.decision,
                "expired": e.expires < today,  # type: ignore[operator]
                "path": path,
            }
        )
    return sorted(out, key=lambda x: (x["rule"], x["target"]))


def kinds(root: Path, present: set[str]) -> list[dict[str, object]]:
    """`tools/context_kinds.toml`'s kinds of change, each with only the rules this repo has (`present`); a kind
    left with no rule and no `nevers` is dropped."""
    import tomllib

    try:
        data = tomllib.loads((TOOLS / "context_kinds.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    out = []
    for kind in data.get("kind", []):
        kept = [r for r in kind.get("rules", []) if r in present]
        if kept or kind.get("nevers"):
            out.append({**kind, "rules": kept})
    return out


def kind_seen(root: Path, kind: dict[str, object], path: str) -> bool:
    """Whether the file `path` shows the kind of change: its path matches one of the kind's globs, or (for a
    Python file that is there) its text matches the kind's `content`."""
    import fnmatch
    import re

    if any(fnmatch.fnmatchcase(path, glob) for glob in kind.get("files", [])):  # type: ignore[union-attr]
        return True
    content = kind.get("content")
    if isinstance(content, str) and path.endswith(".py") and "/tests/" not in path:
        try:
            text = (Path(root) / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return re.search(content, text, re.MULTILINE) is not None
    return False


def nevers_naming(rules_: list[dict[str, object]], path: str, root: Path) -> list[str]:
    """The owner's banned-api nevers whose parameters name the module `path` is in: a call allowed only there
    (the provider an adapter wraps)."""
    module = module_of(root, path)
    if module is None:
        return []
    feats = features(root, module)
    return [
        str(r["id"])
        for r in rules_
        if r["source"] == "never"
        and any(c == "banned-api" and any(_named(v, module, feats) for v in p.values()) for c, p in r["checks"])  # type: ignore[union-attr]
    ]


def generated(root: Path) -> list[str]:
    """R-GEN's globs: the generated files (tools/checks/generated_path.toml)."""
    import tomllib

    try:
        data = tomllib.loads((Path(root) / "tools/checks/generated_path.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [str(g) for i in data.get("instance", []) if i.get("rule") == "R-GEN" for g in i.get("globs", [])]


# --- a file by its path, and an old version of one (`make context CHANGED=1`) ------------------------------------------


def is_code(path: str) -> bool:
    return path.startswith(f"{BACKEND}/") and path.endswith(".py")


def is_public(path: str) -> bool:
    """A module's public api file."""
    return re.fullmatch(rf"{MODULES}/[^/]+/{re.escape(PUBLIC)}", path) is not None


def is_migration(path: str) -> bool:
    return re.fullmatch(rf"{MODULES}/[^/]+/migrations/(?!__init__)[^/]+\.py", path) is not None


def shapes_api(path: str) -> bool:
    """Whether a change here changes the API's contract, so `make api` has work."""
    return path.endswith((f"/{SCHEMAS}", "/endpoint.py")) or path == API


def dotted(path: str) -> str:
    """`backend/modules/orders/queries.py` -> `modules.orders.queries` (a package's `__init__.py`: the package)."""
    return ".".join(Path(path).with_suffix("").parts[1:]).removesuffix(".__init__")


def files_of(name: str) -> tuple[str, ...]:
    """The files that may hold `modules.orders.queries`."""
    stem = f"{BACKEND}/{name.replace('.', '/')}"
    return f"{stem}.py", f"{stem}/__init__.py"


def public_names(text: str | None) -> dict[str, str]:
    """{name: signature} of an api.py's public names, read from its text (an old version); a name imported from
    another file has no signature here."""
    if text is None:
        return {}
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    names: dict[str, str] = {}
    listed = None
    for node in tree.body:
        targets = (
            node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        value = getattr(node, "value", None)
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) and isinstance(
            value, ast.List | ast.Tuple
        ):
            listed = [e.value for e in value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            names[node.name] = _signature(node)
        elif isinstance(node, ast.ClassDef):
            names[node.name] = f"{node.name} (class)"
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names[alias.asname or alias.name] = ""  # defined elsewhere: its own file's change is listed
    if listed is not None:
        return {n: names.get(n, n) for n in listed}
    return {n: s for n, s in names.items() if not n.startswith("_")}


def source_of(text: str | None, name: str) -> str | None:
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and node.name == name:
            return ast.get_source_segment(text, node)
    return None
