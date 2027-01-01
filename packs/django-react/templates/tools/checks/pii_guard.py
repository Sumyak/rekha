"""The pii-guard check: no personal data in logs, fixtures or prompts (section 05: R-PII and the owner's
"never log or send personal data" rules).

Two scans, by the instance's `places`:
- `fixtures` and `prompts`: the text of test files, fixtures, seed data, prompts, eval cases and research
  notes is searched for real-looking values of each `kinds` entry: `email`, `phone`, `id-number`, `card`.
  Made-up values pass: email on example.com, .org or .net (or under them), or on a domain ending in
  .test, .example, .invalid or .localhost; phone numbers holding 555 (the US), made of one digit
  repeated after the country code (+91 99999 99999), or in the UK's ranges for drama (07700 900xxx,
  020 7946 0xxx, 01632 960xxx); card numbers on the providers' published test lists. The value found
  is never printed, only its kind and line.
- `logs` and `prompts`: backend code (tests and seed data aside) is read for a personal field (`fields`:
  `user.email`, `phone_number`, `data["address"]`, `rows.values("email")` ...) reaching a log call,
  print, a warning or a write to the screen, an exception's or an assert's message (it ends up in
  the logs), or, for `prompts`, a call into modules.ai.api. A value kept under another name in the
  same function (`who = user.email`) is followed to where it is used. A field passed through a
  function named like mask, redact or hash is taken as masked, and a yes or no about it
  (`user.email is None`) isn't the value.
  For `logs`, two more: a whole record written out (`vars(user)`, `user.__dict__`, `request.POST`,
  `payload.model_dump()`), whatever it holds; and a class whose `__str__` or `__repr__` returns a
  personal field, because that text is in every log line and error that names the row.
What it can't see: a value passed through a function of your own, or a row logged as it is
(`logger.info("%s", row)`) when the row's text is built elsewhere.
`texts` are the owner's own words to keep out (matched literally, case ignored) in the same places.

At run time modules/core/logging.py masks email addresses and phone numbers in every log line; this
check keeps them out of the code and the data in the first place.

The [[instance]] in tools/checks/pii_guard.toml: `places`, `kinds`, `fields`, `texts`, and the globs
`logs`, `fixtures`, `prompts` each place reads; `message`, `fix`. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import checklib
import personal_data
from personal_data import MASKED, is_field, looked_for, targets, validate, values, words
from report import Violation

__all__ = ["CAPABILITY", "check", "code_problems", "looked_for", "never_problem", "planted", "targets", "validate"]

CAPABILITY = personal_data.CAPABILITY
# --- code ----------------------------------------------------------------------------------------------------

LOG_OPTIONS = {"exc_info", "stack_info", "stacklevel"}
BY_NAME = {"get", "pop", "getlist", "values", "values_list", "only"}  # data.get("email"), rows.values("email")
# What gives back the text it was given, so a value kept from it is still the value: f"{x}".lower().
CARRIERS = {
    "str", "repr", "format", "join", "lower", "upper", "strip", "lstrip", "rstrip", "title", "capitalize",
    "casefold", "replace", "split", "splitlines", "encode", "decode", "list", "tuple", "set", "sorted", "dict",
}  # fmt: skip
WHOLE_CALLS = {"vars", "model_to_dict", "asdict"}
WHOLE_METHODS = {"model_dump", "model_dump_json", "dict"}
WHOLE_ATTRS = {"__dict__", "cleaned_data"}
REQUEST_ATTRS = {"POST", "GET", "body", "META", "headers", "COOKIES"}
PRINTS_AS = {"__str__", "__repr__", "__format__"}
SCREEN = {"stdout", "stderr"}

Kept = dict[str, str]  # a name in the function -> the personal field kept under it


def _callee(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def _last(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _dotted(node: ast.AST) -> str | None:
    """`who` or `self.who`: the names a value can be kept under."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return None


def _yes_or_no(node: ast.AST) -> bool:
    """`x is None`, `a == b`, `not x`: a fact about the value, not the value."""
    return isinstance(node, ast.Compare) or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not))


def personal(node: ast.AST, fields: list[str], kept: Kept | None = None, text_only: bool = False) -> str | None:
    """The first personal field named inside `node`, or None. Calls to a masking function, and the names
    of called functions, don't count. `kept`: names the function keeps a personal value under.
    `text_only`: a call counts only when it gives back the text it was given (`.lower()`, `str()`), so
    `user = find(email=email)` doesn't make `user` personal."""
    kept = kept or {}
    if _yes_or_no(node):
        return None
    if (name := _dotted(node)) is not None and name in kept:
        return kept[name]
    if isinstance(node, ast.Call):
        callee = _callee(node)
        if MASKED.search(callee):
            return None
        if callee.startswith("get_") and (found := is_field(callee.removeprefix("get_"), fields)):
            return found  # user.get_full_name()
        named = node.args[1:2] if callee == "getattr" else node.args if callee in BY_NAME else []
        for arg in named:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and (found := is_field(arg.value, fields)):
                return found  # getattr(user, "email"), data.get("email"), rows.values_list("email")
        if text_only and callee not in CARRIERS:
            return None
        parts: list[ast.AST] = [*node.args, *(k.value for k in node.keywords)]
        if isinstance(node.func, ast.Attribute):
            parts.append(node.func.value)  # user.email.lower(): the email is still there
        for k in node.keywords:
            if k.arg and (found := is_field(k.arg, fields)):
                return found  # "{email}".format(email=...)
        for part in parts:
            if found := personal(part, fields, kept, text_only):
                return found
        return None
    if isinstance(node, ast.Name) and (found := is_field(node.id, fields)):
        return found
    if isinstance(node, ast.Attribute) and (found := is_field(node.attr, fields)):
        return found
    if isinstance(node, ast.Attribute) and (found := is_field(f"{_last(node.value)}.{node.attr}", fields)):
        return found  # patient.name, where the rule is about a patient's name
    key = node.slice if isinstance(node, ast.Subscript) else None
    if isinstance(key, ast.Constant) and isinstance(key.value, str) and (found := is_field(key.value, fields)):
        return found
    if isinstance(node, ast.Dict):
        for key in node.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and (found := is_field(key.value, fields)):
                return found
    for child in ast.iter_child_nodes(node):
        if found := personal(child, fields, kept, text_only):
            return found
    return None


def whole(node: ast.AST) -> str | None:
    """How `node` writes out a whole record (`vars(user)`, `request.POST`), or None."""
    if _yes_or_no(node):
        return None
    if isinstance(node, ast.Call):
        callee = _callee(node)
        if MASKED.search(callee):
            return None
        if isinstance(node.func, ast.Name) and callee in WHOLE_CALLS and node.args:
            return f"{callee}(...)"
        narrowed = node.args or any(k.arg == "include" for k in node.keywords)
        if isinstance(node.func, ast.Attribute) and callee in WHOLE_METHODS and not narrowed:
            return f".{callee}()"
    if isinstance(node, ast.Attribute):
        if node.attr in WHOLE_ATTRS:
            return f".{node.attr}"
        base = node.value
        base_name = base.id if isinstance(base, ast.Name) else base.attr if isinstance(base, ast.Attribute) else ""
        if node.attr in REQUEST_ATTRS and base_name == "request":
            return f"request.{node.attr}"
    for child in ast.iter_child_nodes(node):
        if found := whole(child):
            return found
    return None


SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _own(scope: ast.AST) -> Iterator[ast.AST]:
    """The nodes of one function (or of the file outside every function), not those of functions inside it."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _pairs(target: ast.expr, value: ast.expr) -> list[tuple[ast.expr, ast.expr]]:
    """`a, b = x, y` is a = x and b = y."""
    both = isinstance(target, ast.Tuple | ast.List) and isinstance(value, ast.Tuple | ast.List)
    if both and len(target.elts) == len(value.elts):  # pyright: ignore[reportAttributeAccessIssue]
        return [p for t, v in zip(target.elts, value.elts, strict=True) for p in _pairs(t, v)]  # pyright: ignore[reportAttributeAccessIssue]
    return [(target, value)]


def _assigned(node: ast.AST) -> list[tuple[ast.expr, ast.expr]]:
    """(name, value) for what `node` assigns: `a = x`, `a: str = x`, `(a := x)`, `for a in xs`."""
    if isinstance(node, ast.Assign):
        return [p for target in node.targets for p in _pairs(target, node.value)]
    if isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr) and node.value is not None:
        return [(node.target, node.value)]
    if isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
        return [(node.target, node.iter)]
    return []


def kept_in(scope: ast.AST, fields: list[str], outer: Kept) -> Kept:
    """The names `scope` keeps a personal value under: `who = user.email`, then `line = f"to {who}"`."""
    kept = dict(outer)
    pairs = [pair for node in _own(scope) for pair in _assigned(node)]
    for _ in range(4):  # a value passed from name to name
        before = len(kept)
        for target, value in pairs:
            name = _dotted(target)
            if name is not None and name not in kept and (found := personal(value, fields, kept, text_only=True)):
                kept[name] = found
        if len(kept) == before:
            break
    return kept


def _strings(node: ast.AST) -> Iterator[str]:
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            yield child.value


def _ai_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """(names bound to modules.ai.api, names bound to its functions)."""
    modules: set[str] = set()
    functions: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                if node.module == "modules.ai" and alias.name == "api":
                    modules.add(alias.asname or "api")
                elif node.module == "modules.ai.api":
                    functions.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "modules.ai.api":
                    modules.add(alias.asname or "modules")
    return modules, functions


def _calls_ai(call: ast.Call, modules: set[str], functions: set[str]) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in functions
    if isinstance(func, ast.Attribute):
        base = func.value
        while isinstance(base, ast.Attribute):
            base = base.value
        return isinstance(base, ast.Name) and base.id in modules
    return False


def _writes_out(call: ast.Call, finder: Any, warn_names: set[str]) -> bool:
    """print(...), sys.stderr.write(...), warnings.warn(...), and structlog's `log.bind(...)`."""
    func = call.func
    callee = _callee(call)
    if isinstance(func, ast.Name):
        return callee == "print" or callee in warn_names or callee == "bind_contextvars"
    if not isinstance(func, ast.Attribute):
        return False
    base = func.value
    base_name = base.id if isinstance(base, ast.Name) else base.attr if isinstance(base, ast.Attribute) else ""
    if callee == "write":
        return base_name in SCREEN
    if callee == "warn":
        return base_name == "warnings"
    return callee in ("bind", "new", "msg", "bind_contextvars") and (
        finder.is_logger(base) or base_name in ("structlog", "contextvars")
    )


def code_problems(text: str, places: list[str], fields: list[str], kinds: list[str], texts: list[str]):
    """(line, what) for personal data reaching a log line, an error message or a prompt."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    out: list[tuple[int, str]] = []
    modules, functions = _ai_names(tree) if "prompts" in places else (set(), set())
    logged = {id(c.node) for c in checklib.log_calls(tree)}
    finder = checklib.LogFinder(tree)
    warn_names = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "warnings"
        for alias in node.names
        if alias.name == "warn"
    }

    def scan(scope: ast.AST, outer: Kept) -> None:
        kept = kept_in(scope, fields, outer) if fields else {}
        # (line, the values written, the names they are given by, where they go)
        sinks: list[tuple[int, list[ast.expr], list[str], str]] = []

        def sink(call: ast.Call, where: str, line: int | None = None) -> None:
            options = LOG_OPTIONS if where == "a log line" else set()
            parts = [*call.args, *(k.value for k in call.keywords if k.arg not in options)]
            named = [k.arg for k in call.keywords if k.arg and k.arg not in options]
            sinks.append((line or call.lineno, parts, named, where))

        for node in _own(scope):
            if isinstance(node, SCOPES):
                scan(node, kept)
            if "logs" in places:
                if isinstance(node, ast.Call) and (id(node) in logged or _writes_out(node, finder, warn_names)):
                    sink(node, "a log line")
                elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                    sink(node.exc, "an error message")
                elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Name):
                    for made in _own(scope):  # problem = ValueError(...); raise problem
                        for target, value in _assigned(made):
                            if _dotted(target) == node.exc.id and isinstance(value, ast.Call):
                                sink(value, "an error message", node.lineno)
                elif isinstance(node, ast.Assert) and node.msg is not None:
                    sinks.append((node.lineno, [node.msg], [], "an error message"))
            if (modules or functions) and isinstance(node, ast.Call) and _calls_ai(node, modules, functions):
                sink(node, "a prompt (modules.ai.api)")
        for line, parts, named, where in sinks:
            found = next((f for name in named if (f := is_field(name, fields))), None)
            found = found or next((f for part in parts if (f := personal(part, fields, kept))), None)
            if found:
                out.append((line, f"the personal field `{found}` goes into {where}"))
                continue
            dumped = next((w for part in parts if (w := whole(part))), None) if fields else None
            if dumped and where != "a prompt (modules.ai.api)":
                out.append((line, f"a whole record (`{dumped}`) goes into {where}, with every personal field it holds"))
                continue
            for part in parts:
                hit = next((h for value in _strings(part) for h in [*values(value, kinds), *words(value, texts)]), None)
                if hit:
                    out.append((line, f"{hit[1]} is written into {where}"))
                    break

    scan(tree, {})
    if "logs" in places and fields:
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            for fn in cls.body:
                if not isinstance(fn, ast.FunctionDef) or fn.name not in PRINTS_AS:
                    continue
                kept = kept_in(fn, fields, {})
                for node in _own(fn):
                    if not isinstance(node, ast.Return) or node.value is None:
                        continue
                    if found := personal(node.value, fields, kept):
                        out.append(
                            (
                                node.lineno,
                                f"the personal field `{found}` is what a {cls.name} prints as (`{fn.name}`), so it "
                                "goes into every log line and error that names one; return its pk there instead",
                            )
                        )
    return out


# --- the check -----------------------------------------------------------------------------------------------


def _problems(
    root: Path, files: list[str], places: list[str], fields: list[str], kinds: list[str], texts: list[str]
) -> dict[str, list[tuple[int, str]]]:
    def text(rel: str) -> str:
        return (root / rel).read_text(encoding="utf-8", errors="replace")

    return {rel: code_problems(text(rel), places, fields, kinds, texts) for rel in files}


def _logs(who: str, use: str | None, value: str | None) -> str:
    return (
        "import logging\n\nlogger = logging.getLogger(__name__)\n\n\n"
        f'def planted({who}):\n    logger.info("planted %s", {use or repr(f"sent to {value}")})\n'
    )


def _raises(who: str, use: str | None, value: str | None) -> str:
    said = f'f"... {{{use}}}"' if use else repr(f"sent to {value}")
    return f"def planted({who}):\n    raise ValueError({said})\n"


def _asks_ai(who: str, use: str) -> str:
    return f'from modules.ai import api\n\n\ndef planted({who}):\n    return api.run("planted", {use})\n'


CODE = personal_data.Code(
    endings=(".py",),
    not_code=("**/tests/**", "**/test_*.py", "**/conftest.py", "backend/seed.py"),
    ai_module="backend/modules/ai/api.py",
    problems=_problems,
    text_problems=code_problems,
    logs=_logs,
    raises=_raises,
    asks_ai=_asks_ai,
    fixture=lambda value: f"PLANTED = {value!r}\n",
)


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    return personal_data.check(instances, files, root, CODE)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    return personal_data.planted(instance, n, root, CODE)


def never_problem(never: dict[str, Any], entries: list[dict[str, Any]]) -> tuple[str, str] | None:
    """At the interview (Rekha runs this; R080)."""
    return personal_data.never_problem(never, CODE)
