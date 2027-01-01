"""Where a file uses a name: a function, a class, a package, a setting or a web address, in any language.

    uses(path, text, name) -> [line]
    reads(path, name) -> bool            whether such a file is looked at for this name

A dotted name (`payments.refund`) is found with its parts written one after the other, also over several lines, and
after `?.`, `&.`, `->` or `::`. Comments don't count. Imports are followed: `from payments import refund as back` and
`back()` in Python, and `import { refund } from '../payments'`, `import * as pay from` and `require` in JavaScript and
TypeScript, by the last part of the path. So is a Go import under another name.

What it can't see: a name put together while the program runs, and a method reached under another name. Written by
Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
from pathlib import PurePosixPath

SCRIPTS = ".js .jsx .mjs .cjs .ts .tsx .mts .cts .vue .svelte .astro .mdx".split()
C_LIKE = [
    *SCRIPTS,
    *(".go .java .kt .kts .scala .swift .rs .c .h .cc .cpp .hpp .cs .dart .php .groovy .m .mm .proto .tf").split(),
]
HASHED = ".py .pyi .rb .rake .sh .bash .zsh .ex .exs .pl .r .jl .nim".split()
OTHER = ".sql .lua .hs .clj .cljs .erl .erb .ejs .hbs .html .htm .jinja .j2 .ipynb .graphql".split()
CODE = frozenset([*C_LIKE, *HASHED, *OTHER])
# Words about the code, lists a tool keeps, and data: a name in them is no use of it.
NOT_READ = frozenset(
    ".md .rst .txt .adoc .lock .svg .csv .tsv .po .pot .snap .map .patch .diff .log .pem .key .crt .geojson".split()
)
LOCKS = frozenset("package-lock.json npm-shrinkwrap.json pnpm-lock.yaml go.sum CODEOWNERS LICENSE".split())
STRING = r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'"
# A pattern between slashes stands where a value begins. `/*` right after a word is a comment only when it ends on its
# line (`image/*` in a page's text is none), and `//` after a `:` is an address.
REGEX = r"(?:[=(,:;!&|?{}\[+%~^]|\breturn\b)[ \t]*/(?![*/])(?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/"
BLOCK = r"(?<!\w)/\*.*?(?:\*/|\Z)|(?<=\w)/\*[^\n]*?\*/"
COMMENTS = {
    **dict.fromkeys(C_LIKE, rf"(?P<string>{STRING}|`(?:[^`\\]|\\.)*`|{REGEX})|(?<!:)//[^\n]*|{BLOCK}|<!--.*?-->"),
    **dict.fromkeys(HASHED, rf"(?P<string>{STRING})|(?:(?<=\s)|^)#[^\n]*"),
    **dict.fromkeys((".html", ".htm", ".erb", ".ejs", ".hbs", ".jinja", ".j2", ".xml"), r"<!--.*?-->"),
    **dict.fromkeys((".json", ".ipynb"), r"(?!)"),
    ".sql": rf"(?P<string>{STRING})|--[^\n]*|/\*.*?(?:\*/|\Z)",
}


def is_code(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in CODE


def reads(path: str, name: str) -> bool:
    """Code is looked at for every name; a settings file only for one that looks like a setting, a path or an address,
    since a plain word (`refund`) is a label there."""
    file = PurePosixPath(path)
    if is_code(path):
        return True
    if file.suffix.lower() in NOT_READ or file.name in LOCKS:
        return False
    return bool(re.search(r"[./_\-A-Z]", name)) and not name.endswith("()")


def without_comments(path: str, text: str) -> str:
    """The text with its comments blanked, every line still at its place."""
    pattern = COMMENTS.get(PurePosixPath(path).suffix.lower(), COMMENTS[".sh"])
    return re.sub(
        pattern,
        lambda m: m.group() if m.groupdict().get("string") is not None else re.sub(r"[^\n]", " ", m.group()),
        text,
        flags=re.DOTALL | re.MULTILINE,
    )


def _spelled(name: str) -> re.Pattern[str]:
    """The name as its own word. What joins two parts may have spaces or a new line around it."""
    name = name.strip()
    called = name.endswith("()")
    parts = [re.escape(part) for part in name.removesuffix("()").split(".")]
    body = r"\s*(?:[?!&]?\.|\?{0,1}->|::)\s*".join(parts)
    start = r"(?<![\w$])" if re.match(r"[\w$]", name) else ""
    end = r"(?![\w$]|-[a-z])" if re.search(r"[\w$]$", name.removesuffix("()")) else ""
    return re.compile(start + body + end + (r"\s*(?:<[^<>()]*>)?\s*\(" if called else ""))


def _imported(path: str, text: str, name: str) -> list[int]:
    """The lines where a script or a Go file reaches a dotted name through an import that gives it another look."""
    *_, home, last = name.removesuffix("()").split(".")
    h, x = re.escape(home), re.escape(last)
    at = rf"""["'`](?:[^"'`\n]*/)?{h}(?:\.\w+)?(?:/index(?:\.\w+)?)?["'`]"""
    found, known = [], set[str]()
    if path.endswith(".go"):
        known = {m.group(1) for m in re.finditer(rf'(?m)^\s*(?:import\s+)?(\w+)\s+"(?:[^"\n]*/)?{h}"', text)}
    else:
        loaded = rf"(?:await\s+)?(?:require|import)\s*\(\s*{at}\s*\)"
        for m in re.finditer(rf"\b(?:import|export)\s+(?:type\s+)?([^;'\"`]*?)\s*\bfrom\s*{at}", text):
            said = m.group(1)
            if inner := re.search(rf"\{{[^}}]*?(?<![\w$])({x})(?![\w$])", said):
                found.append(text.count("\n", 0, m.start(1) + inner.start(1)) + 1)
            known |= set(re.findall(r"[\w$]+", said.split("{")[0]))
        for m in re.finditer(rf"\{{([^{{}}]*)\}}\s*=\s*(?:{loaded}|(?:[\w$]+\.)*{h}(?![\w$.(]))", text):
            if inner := re.search(rf"(?<![\w$])({x})(?![\w$])", m.group(1)):
                found.append(text.count("\n", 0, m.start(1) + inner.start(1)) + 1)
        known |= {m.group(1) for m in re.finditer(rf"([\w$]+)\s*=\s*{loaded}", text)}
        found += [text.count("\n", 0, m.end()) + 1 for m in re.finditer(rf"{loaded}\)?\s*\.\s*{x}(?![\w$])", text)]
    for alias in known - {home, "as", "type", "default"}:
        found += [text.count("\n", 0, m.end() - 1) + 1 for m in _spelled(f"{alias}.{last}").finditer(text)]
    return found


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
    elif "." in name.strip(".") and PurePosixPath(path).suffix.lower() in (*SCRIPTS, ".go"):
        found |= set(_imported(path, bare, name.strip()))
    return sorted(found)
