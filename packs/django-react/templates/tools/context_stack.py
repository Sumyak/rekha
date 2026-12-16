"""What the stack knows about a module, read from the code (plan 08 T0 and T4). Written by Rekha; standard
library only, and it writes nothing: the same input gives the same output, in a fixed order.

`ways_in(root, module)` is the one resolver for a module's entry points, by name:
- `endpoint:<METHOD> <path>`: a route of a feature router that `backend/config/api.py` adds with
  `api.add_router("<prefix>", "modules.<module>.<feature>.endpoint.router")`, under the API's own path in
  `backend/config/urls.py`. The router may also be given as an object the file imports, and the arguments
  (of `add_router` and of a route's decorator) by name: every form Django Ninja takes is read, so a way in
  can't be hidden by how it is written;
- `job:<module>.<function>`: a `@job()` function in `backend/modules/<module>/tasks.py`;
- `later:<name>`: a `@later("<module>.<feature>.<handler>", …)` handler in the module's `workflow.py` files.

T9's rule check and `run_job` call it; T4 adds the rest of this file (the module and feature views).
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = "backend"
API = "backend/config/api.py"
URLS = "backend/config/urls.py"
METHODS = ("get", "post", "put", "patch", "delete")


def _parse(path: Path) -> ast.Module | None:
    """The file's syntax tree, or None when it is missing or doesn't parse (it then has no ways in)."""
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return None


def _text(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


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


def _argument(call: ast.Call, position: int, name: str) -> ast.expr | None:
    """The argument given at `position`, or by `name`."""
    if len(call.args) > position:
        return call.args[position]
    return next((k.value for k in call.keywords if k.arg == name), None)


def _imported(tree: ast.Module) -> dict[str, str]:
    """The dotted path each top-level import binds: `from a.b import c as d` gives `d: a.b.c`."""
    names: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
                else:  # `import a.b.c` binds `a`
                    names[alias.name.split(".")[0]] = alias.name.split(".")[0]
    return names


def _dotted(node: ast.expr | None, names: dict[str, str]) -> str | None:
    """The router's dotted path: the string itself, or an imported name with its attributes."""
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


def _routers(root: Path, module: str) -> list[tuple[str, Path, str]]:
    """(prefix, endpoint file, router name) for each `api.add_router` line naming one of the module's routers."""
    tree = _parse(root / API)
    found: list[tuple[str, Path, str]] = []
    if tree is None:
        return found
    names = _imported(tree)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "add_router":
            continue
        prefix_node = _argument(node, 0, "prefix")
        prefix = _text(prefix_node) if prefix_node is not None else None
        dotted = _dotted(_argument(node, 1, "router"), names)
        if prefix is None or dotted is None:
            continue
        parts = dotted.split(".")
        if len(parts) < 3 or parts[0] != "modules" or parts[1] != module:
            continue
        found.append((prefix, root / BACKEND / Path(*parts[:-1]).with_suffix(".py"), parts[-1]))
    return found


def _routes(path: Path, router: str) -> list[tuple[str, str]]:
    """(METHOD, path) for each route the router declares with a decorator."""
    tree = _parse(path)
    found: list[tuple[str, str]] = []
    if tree is None:
        return found
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for deco in node.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)):
                continue
            owner = deco.func.value
            if not (isinstance(owner, ast.Name) and owner.id == router):
                continue
            if deco.func.attr in METHODS:
                route_node = _argument(deco, 0, "path")
                if route_node is not None and (route := _text(route_node)) is not None:
                    found.append((deco.func.attr.upper(), route))
            elif deco.func.attr == "api_operation":
                methods, route_node = _argument(deco, 0, "methods"), _argument(deco, 1, "path")
                route = _text(route_node) if route_node is not None else None
                if route is not None and isinstance(methods, ast.List | ast.Tuple):
                    found += [(m.upper(), route) for e in methods.elts if (m := _text(e)) is not None]
    return found


def _decorated(path: Path, name: str) -> list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, ast.expr]]:
    """(function, decorator) for each top-level function decorated with `@name`, `@name(...)` or `@x.name(...)`."""
    tree = _parse(path)
    found: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, ast.expr]] = []
    if tree is None:
        return found
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for deco in node.decorator_list:
            target = deco.func if isinstance(deco, ast.Call) else deco
            called = (
                target.id
                if isinstance(target, ast.Name)
                else target.attr
                if isinstance(target, ast.Attribute)
                else None
            )
            if called == name:
                found.append((node, deco))
    return found


def ways_in(root: Path, module: str) -> list[str]:
    """Every entry point of `module`, by name, sorted: endpoints, then jobs, then later actions."""
    root = Path(root)
    names: set[str] = set()
    api = _api_prefix(root)
    for prefix, path, router in _routers(root, module):
        for method, route in _routes(path, router):
            names.add(f"endpoint:{method} {api}{prefix.rstrip('/')}{route}")
    folder = root / BACKEND / "modules" / module
    for function, _ in _decorated(folder / "tasks.py", "job"):
        names.add(f"job:{module}.{function.name}")
    if folder.is_dir():
        for path in sorted(folder.rglob("workflow.py")):
            for _, deco in _decorated(path, "later"):
                if isinstance(deco, ast.Call) and deco.args and (name := _text(deco.args[0])) is not None:
                    names.add(f"later:{name}")
    return sorted(names)
