"""What the stack knows about a module, read from the code (plan 08 T0 and T4). Written by Rekha; standard
library only, and it writes nothing: the same input gives the same output, in a fixed order.

`ways_in(root, module)` is the one resolver for a module's entry points, by name:
- `endpoint:<METHOD> <path>`: a route of a feature router that `backend/config/api.py` adds with
  `api.add_router("<prefix>", "modules.<module>.<feature>.endpoint.router")`, under the API's own path in
  `backend/config/urls.py`;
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


def _routers(root: Path, module: str) -> list[tuple[str, Path, str]]:
    """(prefix, endpoint file, router name) for each `api.add_router` line naming one of the module's routers."""
    tree = _parse(root / API)
    found: list[tuple[str, Path, str]] = []
    if tree is None:
        return found
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "add_router" or len(node.args) < 2:
            continue
        prefix, dotted = _text(node.args[0]), _text(node.args[1])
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
            if deco.func.attr in METHODS and deco.args and (route := _text(deco.args[0])) is not None:
                found.append((deco.func.attr.upper(), route))
            elif deco.func.attr == "api_operation" and len(deco.args) >= 2:
                methods, route = deco.args[0], _text(deco.args[1])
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
