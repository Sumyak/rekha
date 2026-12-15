"""The banned-api check: something may not be used outside the places allowed (section 05: R-CLOCK,
R-ENV, R-TODO, R-LINKS, R-PURE, R-STAGE and the owner's "never call or use X outside Y" rules).

Each [[instance]] in tools/checks/banned_api.toml bans one pattern on one side:
    side     backend (Python under backend/) or frontend (TypeScript and JavaScript under frontend/)
    kind     name      a dotted name, banned as an import and as a use: `datetime.datetime.now`, `stripe`,
                       `Date.now`, `import.meta.env` (the default when the pattern is a dotted name)
             module    a frontend import: `launchdarkly-js-client-sdk` (also its sub-paths)
             text      literal text anywhere in the code but comments, exactly as written (the default
                       when the pattern isn't a dotted name; it is never read as a regular expression)
             regex     a regular expression over the code, comments left out
             selector  an ESLint selector (frontend)
             todo      a TODO, FIXME or XXX comment without a task id or a date, as TODO(ABC-12) or
                       TODO(2027-01-31)
    pattern  what is banned, as the kind reads it
    allowed  globs where it is allowed; only_in: globs it applies to (empty: the whole side)
    example  code that breaks it, written by the planted test (needed for regex and selector)
    message  what was found; fix: what to do instead

Backend names go to ruff's banned-api rule, one ruff run per set of instances that share their
places, so one rule's exception never lifts another's; a name imported by its text
(`importlib.import_module("stripe")`) and a use of a Python builtin (`eval`, `print`), which no import
leads to, are read here. Backend text, regex and TODO comments are read
with Python's tokenizer. The frontend goes to ESLint, through tools/checks/eslint_banned.mjs. Written
by Rekha; standard library only, plus the tools it runs.
"""

from __future__ import annotations

import ast
import builtins
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "banned-api"
SIDES = {
    "backend": ("backend/**/*.py",),
    "frontend": tuple(f"frontend/**/*.{ext}" for ext in ("ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs")),
}
# Where a planted example goes when the instance has no only_in (the side's own code).
PLANT_IN = {"backend": "backend/**/*.py", "frontend": "frontend/src/**/*.tsx"}
KINDS = {
    "backend": ("name", "text", "regex", "todo"),
    "frontend": ("name", "module", "text", "regex", "selector", "todo"),
}
# A dotted name, as each side writes one (JavaScript names may hold `$`).
DOTTED = {
    "backend": re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", re.ASCII),
    "frontend": re.compile(r"[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)*", re.ASCII),
}
# What makes a TODO tracked: `TODO(ABC-12)`, `TODO(#12)` or `TODO(2027-01-31)`.
TRACKED = re.compile(r"\(([^()]*?(#\d+|\b[A-Z][A-Z0-9]*-\d+\b|\b\d{4}-\d{2}-\d{2}\b)[^()]*)\)")
CHUNK = 400  # files per tool run


def kind(instance: dict[str, Any]) -> str:
    if "kind" in instance:
        return str(instance["kind"])
    dotted = DOTTED.get(instance.get("side", ""), DOTTED["backend"])
    return "name" if dotted.fullmatch(str(instance.get("pattern", ""))) else "text"


def todo_tags(pattern: str) -> re.Pattern[str]:
    """A todo instance's pattern is the comment words it looks for, `|` between them: `TODO|FIXME|XXX`."""
    return re.compile(r"\b(?:" + "|".join(re.escape(w.strip()) for w in pattern.split("|") if w.strip()) + r")\b")


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    side = instance.get("side")
    if side not in SIDES:
        raise checklib.DataError(f'{where}: side must be "backend" or "frontend", not {side!r}. Fix: set it.')
    if not isinstance(instance.get("pattern"), str) or not instance["pattern"]:
        raise checklib.DataError(f'{where}: an instance has no pattern. Fix: add pattern = "…".')
    k = kind(instance)
    if k not in KINDS[side]:
        raise checklib.DataError(f"{where}: kind {k!r} isn't one of {', '.join(KINDS[side])} for the {side}.")
    if k == "name" and not DOTTED[side].fullmatch(instance["pattern"]):
        raise checklib.DataError(f'{where}: {instance["pattern"]!r} isn\'t a dotted name. Fix: use kind = "text".')
    if k == "todo" and not any(w.strip() for w in instance["pattern"].split("|")):
        raise checklib.DataError(f'{where}: a todo instance names the words it looks for. Fix: pattern = "TODO|FIXME".')
    if k == "regex" and side == "backend":  # the frontend's regexes are JavaScript's, checked by the helper
        try:
            re.compile(instance["pattern"])
        except re.error as e:
            raise checklib.DataError(f"{where}: the regex {instance['pattern']!r} doesn't compile ({e}).") from None
    if k in ("regex", "selector") and not isinstance(instance.get("example"), str):
        raise checklib.DataError(f"{where}: a {k} instance needs an `example` the planted test can write.")
    for key in ("allowed", "only_in"):
        checklib.strings(instance.get(key), f"{where}: {key}")


def scope(instance: dict[str, Any]) -> list[str]:
    """The globs an instance looks at: its only_in, or its whole side."""
    only = checklib.strings(instance.get("only_in"), "only_in")
    return only or list(SIDES[instance["side"]])


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [*scope(instance), *checklib.strings(instance.get("allowed"), "allowed")]


def files_for(instance: dict[str, Any], universe: list[str]) -> list[str]:
    side, only = SIDES[instance["side"]], checklib.strings(instance.get("only_in"), "only_in")
    allowed = checklib.strings(instance.get("allowed"), "allowed")
    return [
        f
        for f in universe
        if checklib.matches(f, side) and (not only or checklib.matches(f, only)) and not checklib.matches(f, allowed)
    ]


# --- checking ------------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    for instance in instances:
        validate(instance)
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    found: list[Violation] = []
    by_place: dict[tuple[tuple[str, ...], tuple[str, ...]], list[dict[str, Any]]] = {}
    for instance in instances:
        if instance["side"] == "backend" and kind(instance) == "name":
            place = (
                tuple(checklib.strings(instance.get("allowed"), "allowed")),
                tuple(checklib.strings(instance.get("only_in"), "only_in")),
            )
            by_place.setdefault(place, []).append(instance)
        elif instance["side"] == "backend":
            found += _python_text(instance, files_for(instance, universe), root)
    for group in by_place.values():
        found += _ruff(group, files_for(group[0], universe), root)
        found += _named_as_text(group, files_for(group[0], universe), root)
        found += _builtins(group, files_for(group[0], universe), root)
    frontend = [(i, files_for(i, universe)) for i in instances if i["side"] == "frontend"]
    found += _eslint([(i, f) for i, f in frontend if f], root)
    return found


def violation(instance: dict[str, Any], path: str, line: int | None) -> Violation:
    return Violation(instance["rule"], path, line, instance["message"], instance["fix"])


def _chunks(items: list[str]) -> Iterable[list[str]]:
    for start in range(0, len(items), CHUNK):
        yield items[start : start + CHUNK]


def _ruff(group: list[dict[str, Any]], files: list[str], root: Path) -> list[Violation]:
    """Ruff's banned-api rule (TID251) for the names of instances that share their places. Ruff
    follows imports and aliases and skips comments and strings; `# noqa` doesn't hide a use."""
    if not files:
        return []
    names: dict[str, list[dict[str, Any]]] = {}
    for instance in group:
        names.setdefault(instance["pattern"], []).append(instance)
    config = ["[lint]", 'select = ["TID251"]', "[lint.flake8-tidy-imports.banned-api]"]
    config += [f'{json.dumps(name)}.msg = "banned"' for name in names]  # a dotted name is a plain JSON/TOML string
    found: list[Violation] = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "ruff.toml"
        path.write_text("\n".join(config) + "\n", encoding="utf-8")
        for part in _chunks(files):
            argv = [sys.executable, "-m", "ruff", "check", "--config", str(path), "--output-format", "json"]
            argv += ["--no-cache", "--ignore-noqa", "--exit-zero", "--", *part]
            done = subprocess.run(argv, cwd=root, text=True, capture_output=True, check=False)
            if done.returncode != 0 or not done.stdout.lstrip().startswith("["):
                if "No module named ruff" in done.stderr:
                    raise checklib.DataError("ruff isn't installed here. Fix: run `make setup`.")
                raise checklib.DataError(f"ruff couldn't check the files: {done.stderr.strip()[:800]}")
            for item in json.loads(done.stdout):
                m = re.match(r"`([^`]+)` is banned", item.get("message") or "")
                if not m or item.get("code") != "TID251":
                    continue
                rel = (checklib.rel_paths([item["filename"]], root) or [item["filename"]])[0]
                found += [violation(i, rel, item["location"]["row"]) for i in names.get(m.group(1), [])]
    return found


def _named_as_text(group: list[dict[str, Any]], files: list[str], root: Path) -> list[Violation]:
    """A banned name imported by its text, which ruff doesn't follow: `importlib.import_module("stripe")`,
    `__import__("stripe")`, Django's `import_string("stripe.Charge")`."""
    found: list[Violation] = []
    for rel in files:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if not any(name in text for name in checklib.IMPORTERS):
            continue
        tree = checklib.parse(text)
        if tree is None:
            continue
        for line, _, args in checklib.named_calls(tree, checklib.IMPORTERS):
            found += [violation(i, rel, line) for i in group if checklib.is_or_under(args[0], i["pattern"])]
    return found


def is_builtin(instance: dict[str, Any]) -> bool:
    return instance["side"] == "backend" and kind(instance) == "name" and hasattr(builtins, instance["pattern"])


def _bound(tree: ast.Module) -> set[str]:
    """The names a file gives a meaning of its own: assigned, defined, imported or taken as an argument."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            names.add(node.id)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names.update(a.asname or a.name.split(".")[0] for a in node.names)
    return names


def _builtins(group: list[dict[str, Any]], files: list[str], root: Path) -> list[Violation]:
    """A banned Python builtin (`eval`, `print`, `open`): nothing imports it, so ruff's rule has nothing
    to follow. Its use is read here: the bare name, or `builtins.eval`. A file that defines its own
    `eval` is left alone."""
    banned = {i["pattern"]: i for i in group if is_builtin(i)}
    found: list[Violation] = []
    for rel in files if banned else []:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if not any(name in text for name in banned):
            continue
        tree = checklib.parse(text)
        if tree is None:
            continue
        own = _bound(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                name = node.id
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "builtins":
                name = node.attr
            else:
                continue
            if name in banned and name not in own:
                found.append(violation(banned[name], rel, node.lineno))
    return sorted(found, key=lambda v: (v.path, v.line or 0))


# --- Python text, regex and TODO comments ------------------------------------------------------------------


def _comments(text: str) -> list[tuple[int, int, str]]:
    """(line, column, text) of each comment; [] if the file doesn't tokenize (ruff reports that)."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError):
        return []
    return [(t.start[0], t.start[1], t.string) for t in tokens if t.type == tokenize.COMMENT]


def _without_comments(text: str) -> str:
    """The text with every comment blanked out, line and column numbers kept."""
    lines = text.splitlines(keepends=True)
    for line_no, col, comment in _comments(text):
        line = lines[line_no - 1]
        lines[line_no - 1] = line[:col] + " " * len(comment) + line[col + len(comment) :]
    return "".join(lines)


def untracked(comment: str, tags: re.Pattern[str]) -> list[int]:
    """Where in a comment a tag (TODO, FIXME, ...) stands with no task id or date right after it."""
    return [m.start() for m in tags.finditer(comment) if not TRACKED.match(comment, m.end())]


def _python_text(instance: dict[str, Any], files: list[str], root: Path) -> list[Violation]:
    k, pattern = kind(instance), instance["pattern"]
    found: list[Violation] = []
    for rel in files:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if k == "todo":
            tags = todo_tags(pattern)
            found += [violation(instance, rel, line) for line, _, c in _comments(text) if untracked(c, tags)]
            continue
        code = _without_comments(text)
        search = re.compile(re.escape(pattern)) if k == "text" else re.compile(pattern, re.M)
        found += [violation(instance, rel, code.count("\n", 0, m.start()) + 1) for m in search.finditer(code)]
    return found


# --- the frontend, through ESLint ----------------------------------------------------------------------------


def _eslint(work: list[tuple[dict[str, Any], list[str]]], root: Path) -> list[Violation]:
    """Every frontend instance in one Node run of eslint_banned.mjs, which parses each file once."""
    if not work:
        return []
    node = shutil.which("node")
    if node is None:
        raise checklib.DataError("Node isn't installed, so the frontend rules can't be checked. Fix: run `make setup`.")
    frontend = root / "frontend"
    request = {
        "frontend": str(frontend),
        "checks": [
            {"id": n, "kind": kind(i), "pattern": i["pattern"], "files": [f.removeprefix("frontend/") for f in files]}
            for n, (i, files) in enumerate(work)
        ],
    }
    helper = Path(__file__).resolve().parent / "eslint_banned.mjs"
    done = subprocess.run(
        [node, str(helper)], input=json.dumps(request), cwd=frontend, text=True, capture_output=True, check=False
    )
    if done.returncode != 0:
        missing = re.search(r"Cannot find (?:module|package) '([^']+)'", done.stderr)
        if missing:
            raise checklib.DataError(
                f"The frontend's packages aren't installed ({missing.group(1)} is missing), so its rules can't be "
                "checked. Fix: run `make setup`."
            )
        raise checklib.DataError(f"ESLint couldn't check the frontend: {done.stderr.strip()[-800:]}")
    found: list[Violation] = []
    for item in json.loads(done.stdout):
        if "error" in item and "file" in item:
            raise checklib.DataError(
                f"frontend/{item['file']} can't be read ({item['error']}). Fix: correct it; `make lint` shows where."
            )
        instance = work[item["id"]][0]
        if "error" in item:
            raise checklib.DataError(
                f"{checklib.data_path(CAPABILITY)}: {instance['rule']}: the pattern {instance['pattern']!r} "
                f"doesn't work ({item['error']}). Fix: correct it."
            )
        found.append(violation(instance, f"frontend/{item['file']}", item["line"]))
    return found


# --- the planted example ---------------------------------------------------------------------------------------


def _quoted(text: str, quotes: tuple[str, ...]) -> str | None:
    """`text` as one string literal, or None if no quote fits (the instance must give an example)."""
    if "\n" in text or "\r" in text or "\\" in text:
        return None
    for quote in quotes:
        if quote not in text:
            return f"{quote}{text}{quote}"
    return None


def example(instance: dict[str, Any]) -> str:
    """Code that breaks the instance: its own `example`, or one made from its pattern."""
    if isinstance(instance.get("example"), str):
        return instance["example"].rstrip("\n") + "\n"
    k, pattern, backend = kind(instance), instance["pattern"], instance["side"] == "backend"
    if k == "todo":
        word = next(w.strip() for w in pattern.split("|") if w.strip())
        return f"# {word}: tidy this up\n" if backend else f"// {word}: tidy this up\nexport {{}};\n"
    if is_builtin(instance):
        return f"PLANTED = {pattern}\n"
    if k == "name" and backend:
        first = pattern.split(".")[0]
        return f"import {pattern}\n" if "." not in pattern else f"import {first}\n\nPLANTED = {pattern}\n"
    if k == "module" or (k == "name" and "." not in pattern):
        return f'import planted from "{pattern}";\n\nexport {{ planted }};\n'
    if k == "name":
        return f"export const planted: unknown = {pattern};\n"
    quoted = _quoted(pattern, ("'", '"') if backend else ("'", '"', "`"))
    if quoted is None or (not backend and "${" in pattern):
        raise checklib.DataError(
            f"{instance['rule']}: the pattern {pattern!r} can't be written as one string in an example. "
            "Fix: give the instance an `example` that uses it."
        )
    return f"PLANTED = {quoted}\n" if backend else f"export const planted = {quoted};\n"


def example_path(instance: dict[str, Any], tag: str) -> str:
    """A new file inside the instance's places and outside its allowed ones, made from its first
    only_in glob (or the side's code): `**` becomes the folder `_<tag>`, a `*` in a name becomes `planted`."""
    if isinstance(instance.get("example_path"), str):
        return instance["example_path"]
    only = checklib.strings(instance.get("only_in"), "only_in")
    pattern = only[0] if only else PLANT_IN[instance["side"]]
    if not any(c in pattern for c in "*?"):
        raise checklib.DataError(
            f"{instance['rule']}: only_in names one file ({pattern}), so the planted example has nowhere new to go. "
            "Fix: give the instance an `example_path`."
        )
    pieces = pattern.split("/")
    parts: list[str] = []
    folder = False  # whether the planted folder `_<tag>` is in the path yet
    for i, part in enumerate(pieces):
        last = i == len(pieces) - 1
        if part == "**":
            if not folder:
                parts.append(f"_{tag}")
                folder = True
            if last:
                parts.append("planted.py" if instance["side"] == "backend" else "planted.tsx")
        elif "*" in part or "?" in part:
            stem = "planted" if folder else (tag if last else f"_{tag}")
            parts.append(part.replace("*", stem).replace("?", "x"))
            folder = True
        else:
            parts.append(part)
    return "/".join(parts)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """The planted test's example for this instance: {path: text}."""
    validate(instance)
    tag = f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    path = example_path(instance, tag)
    if not files_for(instance, [path]) or checklib.matches(path, checklib.NOT_CHECKED):
        raise checklib.DataError(
            f"{instance['rule']}: the planted example's path {path} isn't one the rule looks at. "
            "Fix: give the instance an `example_path` inside its only_in and outside its allowed globs."
        )
    return {path: example(instance)}
