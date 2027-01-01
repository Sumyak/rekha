"""Where a file uses a name: a function, a class, a package, a setting or a web address, in any language.

    uses(path, text, name) -> [line]

A dotted name (`payments.refund`) is found with its parts written one after the other, also over several lines, and
after `?.`. Comments don't count. In Python the imports are followed, so `from payments import refund as back` and
`back()` are uses of `payments.refund`. In other languages a name given another one on import is found at its import.

What it can't see: a name put together while the program runs, and a method reached under another name. Written by
Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
from pathlib import PurePosixPath

C_LIKE = (
    ".js .jsx .mjs .cjs .ts .tsx .mts .cts .vue .svelte .astro .go .java .kt .kts .scala .swift .rs .c .h .cc .cpp "
    ".hpp .cs .dart .php .groovy .m .mm"
).split()
HASHED = ".py .rb .rake .sh .bash .zsh .ex .exs .pl .r .jl .nim".split()
OTHER = ".sql .lua .hs .clj .cljs .erl .erb .ejs .hbs .html .htm .jinja .j2".split()
CODE = frozenset([*C_LIKE, *HASHED, *OTHER])
STRING = r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'"
COMMENTS = {
    **dict.fromkeys(C_LIKE, rf"(?P<string>{STRING}|`(?:[^`\\]|\\.)*`)|//[^\n]*|/\*.*?(?:\*/|\Z)|<!--.*?-->"),
    **dict.fromkeys(HASHED, rf"(?P<string>{STRING})|(?:(?<=\s)|^)#[^\n]*"),
    ".sql": rf"(?P<string>{STRING})|--[^\n]*|/\*.*?(?:\*/|\Z)",
}


def is_code(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in CODE


def without_comments(path: str, text: str) -> str:
    """The text with its comments blanked, every line still at its place."""
    pattern = COMMENTS.get(PurePosixPath(path).suffix.lower(), r"<!--.*?-->")
    return re.sub(
        pattern,
        lambda m: m.group() if m.groupdict().get("string") is not None else re.sub(r"[^\n]", " ", m.group()),
        text,
        flags=re.DOTALL | re.MULTILINE,
    )


def _spelled(name: str) -> re.Pattern[str]:
    """The name as its own word. A dot may have spaces, a new line or a `?` around it."""
    name = name.strip()
    called = name.endswith("()")
    parts = [re.escape(part) for part in name.removesuffix("()").split(".")]
    body = r"\s*[?!]?\.\s*".join(parts)
    start = r"(?<![\w$])" if re.match(r"[\w$]", name) else ""
    end = r"(?![\w$]|-[a-z])" if re.search(r"[\w$]$", name.removesuffix("()")) else ""
    return re.compile(start + body + end + (r"\s*(?:<[^<>()]*>)?\s*\(" if called else ""))


def _python(text: str, name: str) -> list[int] | None:
    """The lines where the code reaches `name` through its imports; None when the file can't be read as Python."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None
    wanted = name.removesuffix("()").split(".")
    names: dict[str, list[str]] = {}
    found = []

    def has(parts: list[str]) -> bool:
        return any(parts[i : i + len(wanted)] == wanted for i in range(len(parts) - len(wanted) + 1))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                names[alias.asname or parts[0]] = parts if alias.asname else parts[:1]
                if has(parts):
                    found.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                parts = [*(node.module or "").split("."), alias.name]
                names[alias.asname or alias.name] = parts
                if has(parts):
                    found.append(alias.lineno)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name | ast.Attribute):
            parts, at = [], node
            while isinstance(at, ast.Attribute):
                parts.insert(0, at.attr)
                at = at.value
            if isinstance(at, ast.Name):
                parts = [*names.get(at.id, [at.id]), *parts]
            if parts[-len(wanted) :] == wanted:
                found.append(node.end_lineno or node.lineno)
    return found


def _documentation(text: str) -> set[int]:
    """The lines of Python's docstrings."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return set()
    return {
        line
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        for line in range(node.lineno, (node.end_lineno or node.lineno) + 1)
    }


def uses(path: str, text: str, name: str) -> list[int]:
    bare = without_comments(path, text)
    found = {bare.count("\n", 0, m.end() - 1) + 1 for m in _spelled(name).finditer(bare)}
    if path.endswith((".py", ".pyi")):
        found -= _documentation(text)
        if not name.endswith("()") or "." in name:
            found |= set(_python(text, name) or [])
    return sorted(found)
