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
  registers it under);
- `later:<name>`: a `@later("<module>.<feature>.<handler>", …)` handler in the module's `workflow.py` files;
- `event:<event>`: an event handler, `@subscribe("payment.failed")` (or `subscribe("…")(handler)`): another
  module's `notify` runs it. A name that isn't written out (nor a constant of the same file) is
  `event:?<module>.<function>`;
- `command:<name>`: a management command, `management/commands/<name>.py` with a `Command` class: a person
  or a schedule runs it.
Event handlers and commands count because each runs the module's code from outside it, like a job: a
behaviour rule can be broken through either. Tests and migrations hold no way in.

Still not read: a router, a path or an event name built at run time (a variable from elsewhere, a loop).
`tests/pack/test_context_stack.py` compares these names with what an installed sample really registers.

T9's rule check and `run_job` call `ways_in`; `tools/context.py` (`make context`) calls the rest of this file.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

BACKEND = "backend"
MODULES = "backend/modules"
API = "backend/config/api.py"
URLS = "backend/config/urls.py"
METHODS = ("get", "post", "put", "patch", "delete")
JOB_HELPERS = ("modules.core.api.job", "modules.core.jobs.job", "procrastinate.contrib.django.app.task")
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


def _imported(tree: ast.Module, package: str = "") -> dict[str, str]:
    """The dotted path each top-level import binds: `from a.b import c as d` gives `d: a.b.c`; a relative
    import is read from `package` (the file's own)."""
    names: dict[str, str] = {}
    for node in tree.body:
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
    bound: bool = True  # the file binds the way in to a name (False: an unbound `job()(fn)` call)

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


def _calls_of(tree: ast.Module) -> Iterator[tuple[ast.Call, ast.expr, str | None]]:
    """(the helper call, the function given, the name bound) for `x = helper(...)(fn)` and `helper(...)(fn)`."""
    for node in tree.body:
        value = node.value if isinstance(node, ast.Assign | ast.Expr) else None
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Call) and value.args:
            bound = None
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                bound = node.targets[0].id
            yield value.func, value.args[0], bound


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
        names = _imported(tree, _package(root, path))
        constants = _constants(tree)
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for deco in node.decorator_list:
                if _helper(deco, names, JOB_HELPERS):
                    found.add(Way("job", _job_name(root, module, path, node.name), rel, node.lineno, node.name))
                elif path.name == "workflow.py" and _helper(deco, names, LATER_HELPERS):
                    if isinstance(deco, ast.Call) and (name := _text(_argument(deco, 0, "name"))) is not None:
                        found.add(Way("later", name, rel, node.lineno, node.name))
                elif isinstance(deco, ast.Call) and _helper(deco, names, SUBSCRIBE_HELPERS):
                    event = _event(_argument(deco, 0, "event"), constants, module, node.name)
                    found.add(Way("event", event, rel, node.lineno, node.name))
        for call, given, bound in _calls_of(tree):
            function = given.id if isinstance(given, ast.Name) else bound or "?"
            if _helper(call, names, JOB_HELPERS):
                name = _job_name(root, module, path, bound or function)
                found.add(Way("job", name, rel, call.lineno, function, bound is not None))
            elif _helper(call, names, SUBSCRIBE_HELPERS):
                event = _event(_argument(call, 0, "event"), constants, module, function)
                found.add(Way("event", event, rel, call.lineno, function))
    commands = root / MODULES / module / "management" / "commands"
    if commands.is_dir():
        for path in sorted(commands.glob("*.py")):
            tree = _parse(path)
            if path.name.startswith("_") or tree is None:
                continue
            for node in tree.body:
                if isinstance(node, ast.ClassDef) and node.name == "Command":
                    found.add(Way("command", path.stem, path.relative_to(root).as_posix(), node.lineno, path.stem))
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
