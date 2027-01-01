"""The same helper written again: a function that is somewhere else too, whatever its name and its variables are called,
or a private one that another module has under the same name and nearly the same. A change then reaches one of them.
Listed and never part of a level: two functions may be alike and still not be one.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import difflib
import re
from collections import defaultdict

from health.model import Finding
from health.registry import check
from health.repo import Repo
from health.rulelist import CHECKLIB

ID = "rules.copied-helpers"
INSIDE = re.compile(r"([a-z0-9_]+)/(?!(?:.+/)?(?:tests|migrations)/)(?:.+/)?(?!test_|conftest)\w+\.py")
SCRIPT = re.compile(r"(?!.*\.(?:test|spec|gen)\.).+\.(?:tsx?|m?js)")
FUNCTION = re.compile(
    r"^(?:export )?(?:async )?(?:function (\w+)|const (\w+) = (?:async )?\([^)\n]*\)[^=\n]*=>) ?.*\{$", re.M
)
OWN_MODULES = ("accounts", "core", "ai")  # Rekha's
WORTH_SHARING = 25  # parts of a Python function (its syntax tree's nodes): fewer is a line or two
LINES = 4  # of a function of the screens
ALIKE = 0.8  # of two private functions of one name: in a real large app, most below this only shared the name
SHOWN = 5  # with every place; the rest by name and one place
NAMED = 20
FIX = (
    "ask your agent to keep one, in the module that owns the subject or in `core` (`src/shared` for a "
    "screen's), and to use it from the others"
)


@check(ID, "rules", None)
def copied(repo: Repo) -> list[Finding]:
    bodies: dict[str, list[tuple[str, str]]] = defaultdict(list)  # what it does -> (its name, where)
    names: dict[str, list[tuple[str, str, str]]] = defaultdict(list)  # a private name -> (module, where, what it does)
    lib, stack = repo.tool(CHECKLIB), repo.stack
    own = tuple(f"{stack.MODULES}/{m}/" for m in OWN_MODULES)
    typed = tuple(f"{s['folder']}/src/" for s in stack.SIDES.values() if s["language"] == "typescript")
    for rel in lib.all_files(repo.root):
        inside = rel.removeprefix(f"{stack.MODULES}/")
        module = INSIDE.fullmatch(inside) if inside != rel else None
        screen = (rel.startswith(typed) or inside != rel and not rel.startswith(own)) and SCRIPT.fullmatch(rel)
        if screen and lib.matches(rel, stack.STACK["generated"]):
            continue
        if not screen and (not module or module.group(1) in OWN_MODULES):
            continue
        text = (repo.root / rel).read_text(encoding="utf-8", errors="replace")
        if screen:
            for name, body, line in _screen_functions(text):
                bodies[body].append((name, f"{rel}:{line}"))
        elif module:
            for node in _functions(text):
                where = f"{rel}:{node.lineno}"
                if len(list(ast.walk(node))) >= WORTH_SHARING:
                    does = _what_it_does(node)
                    bodies[does].append((node.name, where))
                    if node.name.startswith("_"):
                        names[node.name].append((module.group(1), where, does))
    groups = [(found[0][0], [where for _, where in found], "is written") for found in bodies.values() if len(found) > 1]
    told = [set(places) for _, places, _ in groups]
    for name, found in names.items():
        places = _alike(found)
        if places and not any(set(places) <= t for t in told):
            groups.append((name, places, "is written, with small differences,"))
    groups.sort(key=lambda g: (-len(g[1]), g[1]))
    out = [_finding(*group) for group in groups[:SHOWN]]
    if len(groups) > SHOWN:
        rest = groups[SHOWN:]
        named = ", ".join(f"`{name}` ({places[0]})" for name, places, _ in rest[:NAMED])
        more = f", and {len(rest) - NAMED} others" if len(rest) > NAMED else ""
        what = f"{len(rest)} more helpers are copied" if len(rest) > 1 else "one more helper is copied"
        out.append(Finding(ID, "rules", None, "info", what, named + more, FIX))
    return out


def _finding(name: str, places: list[str], how: str) -> Finding:
    return Finding(ID, "rules", None, "info", f"the helper `{name}` {how} {len(places)} times", ", ".join(places), FIX)


def _alike(found: list[tuple[str, str, str]]) -> list[str]:
    """Where the functions are that are nearly the same as one of another module."""
    said = [(module, where, re.findall(r"\w+|'[^']*'", does)) for module, where, does in found]
    return [
        where
        for module, where, words in said
        if any(
            m != module and difflib.SequenceMatcher(None, words, w, autojunk=False).ratio() >= ALIKE for m, _, w in said
        )
    ]


def _functions(text: str) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []  # the checks say so
    return [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and not n.decorator_list]


def _what_it_does(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """The function without its name, its docstring, its types and what it calls its own variables."""
    own: dict[str, str] = {}
    for part in ast.walk(node):
        if isinstance(part, ast.arg):
            own.setdefault(part.arg, f"v{len(own)}")
        elif isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store):
            own.setdefault(part.id, f"v{len(own)}")
    body = node.body[1:] if ast.get_docstring(node) is not None else node.body
    said = ", ".join(own.get(a.arg, a.arg) for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs))
    return f"{said}: " + re.sub(
        r"Name\(id='(\w+)'", lambda m: f"Name(id='{own.get(m[1], m[1])}'", "".join(ast.dump(part) for part in body)
    )


def _screen_functions(text: str) -> list[tuple[str, str, int]]:
    """The top-level functions of a TypeScript file: name, body with the spaces evened out, line."""
    out = []
    for start in FUNCTION.finditer(text):
        end = re.compile(r"^\};?$", re.M).search(text, start.end())  # as the formatter leaves it
        if end is None:
            continue
        name = start.group(1) or start.group(2)
        body = text[start.start() : end.end()]
        if body.count("\n") >= LINES:
            shape = re.sub(r"\s+", " ", re.sub(rf"\b{name}\b", "_", body)).removeprefix("export ").rstrip(";")
            out.append((name, shape, text.count("\n", 0, start.start()) + 1))
    return out
