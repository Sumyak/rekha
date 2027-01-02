"""The server's half of R-ROLES for Django Ninja, which nav_map.py asks: the roles the code knows, and every route or
router that isn't closed by them. Written by Rekha; standard library only."""

from __future__ import annotations

import ast
import re
from collections.abc import Container
from pathlib import Path
from typing import Any

import checklib

ROLES = "backend/modules/accounts/roles.py"
CODE = ("backend/**/*.py",)
KEYS = ("public_api", "django_urls")  # what the rule's instance says for this half
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "api_operation"}
APIS, ROUTERS = ("NinjaAPI", "NinjaExtraAPI"), ("Router",)
GUARDS = ("require_screen", "require_role")


def roles(root: Path) -> list[str] | None:
    path = root / ROLES
    if not path.is_file():
        return None
    tree = checklib.parse(path.read_text(encoding="utf-8"))
    if tree is None:
        return None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Role":
            return [
                n.value.value
                for n in node.body
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)
            ]
    return None


def is_code(rel: str) -> bool:
    return rel.startswith("backend/") and rel.endswith(".py") and "/tests/" not in rel and "/migrations/" not in rel


def hits(
    instance: dict[str, Any],
    rel: str,
    text: str,
    screen_ids: set[str],
    opened: Container[str],
    across: Container[str],
    root: Path,
) -> list[tuple[int, str, str]]:
    """(line, what, fix) for each way into the API in this file that the roles don't guard."""
    if rel.endswith("urls.py"):
        return scan_urls(text, checklib.strings(instance.get("django_urls"), "django_urls"))
    if not re.search(r"\bninja\b|\badd_router\b|\badd_api_operation\b", text):
        return []
    public = set(checklib.strings(instance.get("public_api"), "public_api"))
    return [
        *scan_api(text, rel, screen_ids, public, rel == "backend/config/api.py", opened),
        *scan_across(text, across),
    ]


def _name(node: ast.expr) -> str | None:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None


def _kw(call: ast.Call, name: str) -> ast.keyword | None:
    return next((k for k in call.keywords if k.arg == name), None)


def auth_problem(value: ast.expr, bound: dict[str, ast.expr], screen_ids: set[str], depth: int = 0) -> str | None:
    """Why `auth=` isn't `require_screen(...)` or `require_role(...)` (or a list of them), or None."""
    if isinstance(value, ast.Call) and _name(value.func) in GUARDS:
        if _name(value.func) == "require_screen":
            arg = value.args[0] if value.args else None
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                return "`require_screen` needs the screen id written out as text"
            if arg.value not in screen_ids:
                return f"`require_screen({arg.value!r})` names a screen that isn't in nav.ts"
        elif not value.args and not value.keywords:
            return "`require_role()` names no role"
        return None
    if isinstance(value, ast.List | ast.Tuple) and value.elts:
        for item in value.elts:
            problem = auth_problem(item, bound, screen_ids, depth + 1)
            if problem:
                return problem
        return None
    if isinstance(value, ast.Name) and value.id in bound and depth < 5:
        return auth_problem(bound[value.id], bound, screen_ids, depth + 1)
    if isinstance(value, ast.Constant) and value.value is None:
        return "`auth=None` opens it to anyone, signed in or not"
    return "its `auth=` isn't `require_screen(...)` or `require_role(...)`, so the roles aren't the app's"


def ninja_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """The names this file gives `NinjaAPI` and `Router`, with `from ninja import Router as R`."""
    apis, routers = set(APIS), set(ROUTERS)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "ninja":
            for alias in node.names:
                if alias.name in APIS:
                    apis.add(alias.asname or alias.name)
                elif alias.name in ROUTERS:
                    routers.add(alias.asname or alias.name)
    return apis, routers


def _operation_id(route: ast.Call) -> str | None:
    """The route's operation id, when it is written out."""
    given = _kw(route, "operation_id")
    value = given.value if given is not None else None
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


def scan_api(
    text: str, rel: str, screen_ids: set[str], public: set[str], in_config: bool, opened: Container[str] = ()
) -> list[tuple[int, str, str]]:
    """(line, what, fix) for each route or router of this file that isn't closed by the roles."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    apis, routers = ninja_names(tree)
    out: list[tuple[int, str, str]] = []
    fix_auth = (
        "leave `auth=` off (the API's default is a signed-in role) "
        'or narrow it with auth=require_screen("<screen id>")'
    )
    bound: dict[str, ast.expr] = {}
    makers: dict[str, ast.Call] = {}  # name -> the Router(...) or NinjaAPI(...) it holds
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            value = node.value
            if isinstance(value, ast.Call) and _name(value.func) in (*apis, *routers):
                makers[node.targets[0].id] = value
            elif isinstance(value, ast.Call) and _name(value.func) in GUARDS:
                bound[node.targets[0].id] = value
    for name, call in makers.items():
        kind = "NinjaAPI" if _name(call.func) in apis else "Router"
        auth = _kw(call, "auth")
        for k in call.keywords:
            if k.arg == "csrf" and isinstance(k.value, ast.Constant) and k.value.value is False:
                out.append(
                    (
                        call.lineno,
                        f"`{name} = {kind}(csrf=False)` turns off CSRF checks for the session cookie",
                        "remove csrf=False",
                    )
                )
        if kind == "NinjaAPI" and (
            auth is None or not (isinstance(auth.value, ast.Call) and _name(auth.value.func) == "require_role")
        ):
            out.append(
                (
                    call.lineno,
                    f"`{name} = {kind}(...)` isn't closed by default (no `auth=require_role(*Role)`)",
                    "set auth=require_role(*Role) on the API, so a route that forgets `auth=` is still closed",
                )
            )
        elif kind == "Router" and auth is not None:
            problem = auth_problem(auth.value, bound, screen_ids)
            if problem:
                out.append((call.lineno, f"`{name} = Router(auth=...)`: {problem}", fix_auth))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for deco in node.decorator_list:
                if (
                    isinstance(deco, ast.Call)
                    and isinstance(deco.func, ast.Attribute)
                    and deco.func.attr in ROUTE_METHODS
                ):
                    auth = _kw(deco, "auth")
                    if auth is None:
                        continue
                    if isinstance(auth.value, ast.Constant) and auth.value.value is None:
                        if (in_config and node.name in public) or (_operation_id(deco) or "") in opened:
                            continue
                        out.append(
                            (
                                node.lineno,
                                f"the route `{node.name}` has `auth=None`, so anyone can call it, signed in or not",
                                f"{fix_auth}. If it has to be open (an outside service calls it), the owner decides: "
                                "give the route an `operation_id`, then `make decision`, with their words and a "
                                "`- What changed:` that starts with "
                                f"open to anyone: `{_operation_id(deco) or '<operation id>'}`",
                            )
                        )
                        continue
                    problem = auth_problem(auth.value, bound, screen_ids)
                    if problem:
                        out.append((node.lineno, f"the route `{node.name}`: {problem}", fix_auth))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("add_router", "add_api_operation")
        ):
            auth = _kw(node, "auth")
            if auth is not None:
                problem = auth_problem(auth.value, bound, screen_ids)
                if problem:
                    out.append((node.lineno, f"`{node.func.attr}(...)`: {problem}", fix_auth))
    return out


def scan_across(text: str, across: Container[str]) -> list[tuple[int, str, str]]:
    """Each `across=` of a guard that isn't on a route of its own which the owner's decision names."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    said: dict[int, str] = {}  # the guard -> the operation id of the route it stands on
    for node in ast.walk(tree):
        for deco in node.decorator_list if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) else ():
            if isinstance(deco, ast.Call) and (auth := _kw(deco, "auth")) is not None:
                said[id(auth.value)] = _operation_id(deco) or ""
    return [
        (
            node.lineno,
            f"{f'the route `{said[id(node)]}`' if said.get(id(node)) else '`across`'} reads every organisation's rows "
            "for who is signed in",
            "leave `across` off and work inside scoped(the signed-in user's organisation). Is it meant to, like a head "
            "office's totals? The owner decides: write `auth=require_screen(..., across=True)` on the route itself, "
            "give it an `operation_id`, then `make decision`, with their words and a `- What changed:` that starts "
            f"with reads across organisations: `{said.get(id(node)) or '<operation id>'}`",
        )
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _name(node.func) in GUARDS
        and _kw(node, "across") is not None
        and said.get(id(node), "") not in across
    ]


def scan_urls(text: str, allowed: list[str]) -> list[tuple[int, str, str]]:
    """Django URLs outside the API. Each `path(...)` and `re_path(...)` must be one the owner listed."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    out: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _name(node.func) in ("path", "re_path", "url") and node.args:
            first = node.args[0]
            route = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else None
            seen = ast.unparse(node)
            if not any(a in seen for a in allowed):
                out.append(
                    (
                        node.lineno,
                        f"a Django URL `{route or seen[:40]}` that is not the API: the roles don't guard it",
                        "make it a route of the API with `auth=require_screen(...)`, "
                        "or ask the owner to list it in tools/checks/nav_map.toml",
                    )
                )
    return out


OPEN_ROUTE = (
    "from ninja import Router\n\nrouter = Router()\n\n\n"
    '@router.get("/planted", auth=None)\ndef planted(request):\n    return {"planted": True}\n'
)
OTHER_AUTH = (
    "from ninja import Router\nfrom ninja.security import HttpBearer\n\nrouter = Router()\n\n\n"
    '@router.get("/planted", auth=HttpBearer())\ndef planted(request):\n    return {"planted": True}\n'
)
UNKNOWN_SCREEN = (
    "from ninja import Router\n\nfrom modules.accounts.api import require_screen\n\nrouter = Router()\n\n\n"
    '@router.get("/planted", auth=require_screen("no-such-screen"))\n'
    'def planted(request):\n    return {"planted": True}\n'
)


ACROSS = (
    "from ninja import Router\n\nfrom modules.accounts.api import Role, require_role\n\nrouter = Router()\n\n\n"
    '@router.get("/planted", auth=require_role(*Role, across=True))\n'
    'def planted(request):\n    return {"planted": True}\n'
)


def planted(tag: str) -> dict[str, str]:
    """API routes that anyone, a foreign check, or a screen that doesn't exist lets in."""
    return {
        f"backend/modules/core/_{tag}_open.py": OPEN_ROUTE,
        f"backend/modules/core/_{tag}_other.py": OTHER_AUTH,
        f"backend/modules/core/_{tag}_screen.py": UNKNOWN_SCREEN,
        f"backend/modules/core/_{tag}_across.py": ACROSS,
    }
