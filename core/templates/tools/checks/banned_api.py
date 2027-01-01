"""The banned-api check: something may not be used outside the places allowed (section 05: R-CLOCK,
R-ENV, R-TODO, R-LINKS, R-PURE, R-STAGE and the owner's "never call or use X outside Y" rules).

Each [[instance]] in tools/checks/banned_api.toml bans one pattern on one side:
    side     a side of the app, as tools/stack.toml names it (`backend`, `frontend`), with its folder and language
    kind     name      a dotted name, banned as an import and as a use: `datetime.datetime.now`, `stripe`,
                       `Date.now`, `import.meta.env` (the default when the pattern is a dotted name)
             module    a TypeScript import: `launchdarkly-js-client-sdk` (also its sub-paths)
             text      literal text anywhere in the code but comments, exactly as written (the default
                       when the pattern isn't a dotted name; it is never read as a regular expression)
             regex     a regular expression over the code, comments left out
             selector  an ESLint selector (TypeScript)
             todo      a TODO, FIXME or XXX comment without a task id or a date, as TODO(ABC-12) or
                       TODO(2027-01-31)
             owner     what an owner means by the pattern (R080; the default for an owner's never, R-NEVER-n):
                       a package, a function, a class, a web address, a setting, words or text, and both where
                       it can be two; tools/checks/never_patterns.py says how each is read and looked for
    pattern  what is banned, as the kind reads it
    allowed  globs where it is allowed; only_in: globs it applies to (empty: the whole side)
    example  code that breaks it, written by the planted test (needed for regex and selector)
    message  what was found; fix: what to do instead

Backend names go to ruff's banned-api rule, one ruff run per set of instances that share their
places, so one rule's exception never lifts another's; a name imported by its text
(`importlib.import_module("stripe")`) and a use of a Python builtin (`eval`, `print`), which no import
leads to, are read here. Backend text, regex and TODO comments are read with Python's tokenizer. The
TypeScript goes to ESLint, through tools/checks/eslint_banned.mjs. The planted example of an owner's never comes
from tools/checks/never_examples.py, which doesn't share the check's reading of the pattern. Written by Rekha;
standard library only, plus the tools it runs.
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
import never_examples
import never_patterns
import stack
from report import Violation

CAPABILITY = "banned-api"
SIDES = stack.SIDES
# What a side can be asked, by its language.
KINDS = {
    "python": ("name", "text", "regex", "todo", "owner"),
    "typescript": ("name", "module", "text", "regex", "selector", "todo", "owner"),
}
# A dotted name, as each language writes one (JavaScript names may hold `$`).
DOTTED = {
    "python": re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", re.ASCII),
    "typescript": re.compile(r"[A-Za-z_$][\w$]*(\.[A-Za-z_$][\w$]*)*", re.ASCII),
}
# What makes a TODO tracked: `TODO(ABC-12)`, `TODO(#12)` or `TODO(2027-01-31)`.
TRACKED = re.compile(r"\(([^()]*?(#\d+|\b[A-Z][A-Z0-9]*-\d+\b|\b\d{4}-\d{2}-\d{2}\b)[^()]*)\)")
CHUNK = 400  # files per tool run
SAID = " or ".join(f'"{name}"' for name in SIDES)


def python(instance: dict[str, Any]) -> bool:
    """Whether the instance's side is written in Python; the other language is TypeScript."""
    return language(instance) == "python"


def language(instance: dict[str, Any]) -> str:
    return SIDES[instance["side"]]["language"]


def of_owner(instance: dict[str, Any]) -> bool:
    """Whether the rule is one of the owner's nevers: its pattern is theirs, not one Rekha wrote to be read one way."""
    return str(instance.get("rule", "")).startswith("R-NEVER-")


def kind(instance: dict[str, Any]) -> str:
    if "kind" in instance:
        return str(instance["kind"])
    if of_owner(instance):
        return "owner"
    dotted = DOTTED[language(instance)] if instance.get("side") in SIDES else DOTTED["python"]
    return "name" if dotted.fullmatch(str(instance.get("pattern", ""))) else "text"


def todo_tags(pattern: str) -> re.Pattern[str]:
    """A todo instance's pattern is the comment words it looks for, `|` between them: `TODO|FIXME|XXX`."""
    return re.compile(r"\b(?:" + "|".join(re.escape(w.strip()) for w in pattern.split("|") if w.strip()) + r")\b")


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    side = instance.get("side")
    if side not in SIDES:
        raise checklib.DataError(f"{where}: side must be {SAID}, not {side!r}. Fix: set it.")
    if not isinstance(instance.get("pattern"), str) or not instance["pattern"]:
        raise checklib.DataError(f'{where}: an instance has no pattern. Fix: add pattern = "…".')
    k = kind(instance)
    kinds = KINDS[language(instance)]
    if k not in kinds:
        raise checklib.DataError(f"{where}: kind {k!r} isn't one of {', '.join(kinds)} for the {side}.")
    if k == "name" and not DOTTED[language(instance)].fullmatch(instance["pattern"]):
        raise checklib.DataError(f'{where}: {instance["pattern"]!r} isn\'t a dotted name. Fix: use kind = "text".')
    if k == "todo" and not any(w.strip() for w in instance["pattern"].split("|")):
        raise checklib.DataError(f'{where}: a todo instance names the words it looks for. Fix: pattern = "TODO|FIXME".')
    if k == "regex" and python(instance):  # the other language's regexes are JavaScript's, checked by the helper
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
    return only or list(SIDES[instance["side"]]["code"])


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [*scope(instance), *checklib.strings(instance.get("allowed"), "allowed")]


def files_for(instance: dict[str, Any], universe: list[str]) -> list[str]:
    side, only = SIDES[instance["side"]]["code"], checklib.strings(instance.get("only_in"), "only_in")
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
        if python(instance) and kind(instance) == "owner":
            found += _owner_python(instance, files_for(instance, universe), root)
        elif python(instance) and kind(instance) == "name":
            place = (
                tuple(checklib.strings(instance.get("allowed"), "allowed")),
                tuple(checklib.strings(instance.get("only_in"), "only_in")),
            )
            by_place.setdefault(place, []).append(instance)
        elif python(instance):
            found += _python_text(instance, files_for(instance, universe), root)
    for group in by_place.values():
        found += _ruff(group, files_for(group[0], universe), root)
        found += _named_as_text(group, files_for(group[0], universe), root)
        found += _builtins(group, files_for(group[0], universe), root)
    for side, about in SIDES.items():
        if about["language"] == "typescript":
            work = [(i, files_for(i, universe)) for i in instances if i["side"] == side]
            found += _eslint(side, [(i, f) for i, f in work if f], root)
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


def _owner_python(instance: dict[str, Any], files: list[str], root: Path) -> list[Violation]:
    """An owner's never in Python: what never_patterns.py reads in the pattern, looked for in each way it can be
    meant, and ruff's own look at the name."""
    reading = never_patterns.read(instance["pattern"])
    places: set[tuple[str, int]] = set()
    as_names = [{**instance, "kind": "name", "pattern": n} for n in reading.names if DOTTED["python"].fullmatch(n)]
    for v in [*_ruff(as_names, files, root), *_builtins(as_names, files, root)] if as_names else []:
        places.add((v.path, v.line or 0))
    elsewhere = never_patterns.Elsewhere(root, checklib.strings(instance.get("allowed"), "allowed"))
    for rel in files:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        places.update((rel, line) for line in owner_lines(instance["pattern"], text, rel, elsewhere))
    return [violation(instance, path, line) for path, line in sorted(places)]


def owner_lines(
    pattern: str, text: str, path: str = "", elsewhere: never_patterns.Elsewhere | None = None
) -> list[int]:
    """The lines of a Python file that break an owner's never, but for what only ruff sees. A Python builtin
    (`eval`) is left to `_builtins`, which tells a use of it from a method of that name. `elsewhere`: the repo's
    other files, for an address taken from one."""
    reading = never_patterns.read(pattern)
    if reading.names and hasattr(builtins, reading.names[0]):
        return _builtin_lines({reading.names[0]}, text)
    lines = set(never_patterns.python_lines(reading, text, path, elsewhere))
    if reading.text is not None:
        code = _without_comments(text)
        lines.update(code.count("\n", 0, m.start()) + 1 for m in re.finditer(re.escape(reading.text), code))
    return sorted(lines)


def is_builtin(instance: dict[str, Any]) -> bool:
    return python(instance) and kind(instance) == "name" and hasattr(builtins, instance["pattern"])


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
    found: list[Violation] = []
    for instance in group:
        for rel in files if is_builtin(instance) else []:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            found += [violation(instance, rel, line) for line in _builtin_lines({instance["pattern"]}, text)]
    return sorted(found, key=lambda v: (v.path, v.line or 0))


def _builtin_lines(names: set[str], text: str) -> list[int]:
    """The lines of a file that use one of the Python builtins `names`."""
    if not any(name in text for name in names) or (tree := checklib.parse(text)) is None:
        return []
    own = _bound(tree)
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name = node.id
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "builtins":
            name = node.attr
        else:
            continue
        if name in names and name not in own:
            found.add(node.lineno)
    return sorted(found)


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


# --- TypeScript, through ESLint ------------------------------------------------------------------------------


def _for_eslint(instance: dict[str, Any], homes: list[str]) -> dict[str, Any]:
    """What eslint_banned.mjs is asked: the kind and the pattern, and for an owner's never what the pattern can be."""
    asked: dict[str, Any] = {"kind": kind(instance), "pattern": instance["pattern"]}
    if asked["kind"] == "owner":
        r = never_patterns.read(instance["pattern"])
        asked["reading"] = {
            "names": [n for n in r.names if not r.modules],
            "modules": list(r.modules),
            "setting": r.setting,
            "address": r.address,
            "words": r.words,
            "text": r.text,
            "homes": homes,
        }
    return asked


def ask_eslint(side: str, checks: list[dict[str, Any]], root: Path) -> list[tuple[int, str, int]]:
    """(which check, path, line) for each use found in a TypeScript side, in one Node run of eslint_banned.mjs, which
    parses each file once. A check is {"kind", "pattern", "files", "named"}: `named` is whose it is, for a message."""
    if not checks:
        return []
    node = shutil.which("node")
    if node is None:
        raise checklib.DataError(
            f"Node isn't installed, so the {side}'s rules can't be checked. Fix: run `make setup`."
        )
    under = SIDES[side]["folder"] + "/"
    folder = root / under
    request = {
        "folder": str(folder),
        "checks": [
            {"id": n, **check, "files": [f.removeprefix(under) for f in check["files"]]}
            for n, check in enumerate(checks)
        ],
    }
    helper = Path(__file__).resolve().parent / "eslint_banned.mjs"
    done = subprocess.run(
        [node, str(helper)], input=json.dumps(request), cwd=folder, text=True, capture_output=True, check=False
    )
    if done.returncode != 0:
        missing = re.search(r"Cannot find (?:module|package) '([^']+)'", done.stderr)
        if missing:
            raise checklib.DataError(
                f"The {side}'s packages aren't installed ({missing.group(1)} is missing), so its rules can't be "
                "checked. Fix: run `make setup`."
            )
        raise checklib.DataError(f"ESLint couldn't check the {side}: {done.stderr.strip()[-800:]}")
    found: list[tuple[int, str, int]] = []
    for item in json.loads(done.stdout):
        if "error" in item and "file" in item:
            raise checklib.DataError(
                f"{under}{item['file']} can't be read ({item['error']}). Fix: correct it; `make lint` shows where."
            )
        if "error" in item:
            check = checks[item["id"]]
            raise checklib.DataError(
                f"{check['named']}: the pattern {check['pattern']!r} doesn't work ({item['error']}). Fix: correct it."
            )
        found.append((item["id"], f"{under}{item['file']}", item["line"]))
    return found


def _eslint(side: str, work: list[tuple[dict[str, Any], list[str]]], root: Path) -> list[Violation]:
    """Every instance of a TypeScript side."""
    homes = [p.removeprefix(SIDES[side]["folder"] + "/") for p in SIDES[side]["settings"]]
    checks = [
        {**_for_eslint(i, homes), "files": files, "named": f"{checklib.data_path(CAPABILITY)}: {i['rule']}"}
        for i, files in work
    ]
    found: list[Violation] = []
    for n, path, line in ask_eslint(side, checks, root):
        instance = work[n][0]
        hit = violation(instance, path, line)
        if kind(instance) != "owner" or hit not in found:  # one line can break a never in two ways
            found.append(hit)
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
    k, pattern, py = kind(instance), instance["pattern"], python(instance)
    if k == "todo":
        word = next(w.strip() for w in pattern.split("|") if w.strip())
        return f"# {word}: tidy this up\n" if py else f"// {word}: tidy this up\nexport {{}};\n"
    if is_builtin(instance):
        return f"PLANTED = {pattern}\n"
    if k == "name" and py:
        first = pattern.split(".")[0]
        return f"import {pattern}\n" if "." not in pattern else f"import {first}\n\nPLANTED = {pattern}\n"
    if k == "module" or (k == "name" and "." not in pattern):
        return f'import planted from "{pattern}";\n\nexport {{ planted }};\n'
    if k == "name":
        return f"export const planted: unknown = {pattern};\n"
    quoted = _quoted(pattern, ("'", '"') if py else ("'", '"', "`"))
    if quoted is None or (not py and "${" in pattern):
        raise checklib.DataError(
            f"{instance['rule']}: the pattern {pattern!r} can't be written as one string in an example. "
            "Fix: give the instance an `example` that uses it."
        )
    return f"PLANTED = {quoted}\n" if py else f"export const planted = {quoted};\n"


def owner_examples(instance: dict[str, Any]) -> dict[str, str]:
    """{label: code} that breaks an owner's never, from what its pattern means (never_examples.py). A `kind` set by
    hand reads the pattern in one way only, so it is held to the first example, not to every way."""
    pattern = instance["pattern"]
    if python(instance) and hasattr(builtins, pattern):
        return {"use": f"PLANTED = {pattern}\n"}
    found = getattr(never_examples, language(instance))(pattern)
    if "kind" in instance and instance["kind"] != "owner":
        found = dict(list(found.items())[:1])
    if not found:
        raise checklib.DataError(
            f"{instance['rule']}: no code can be written that uses {pattern!r} in the {instance['side']}, so nothing "
            "shows that the check would catch it. Fix: give the rule the web address, the package as code imports "
            "it, or the function."
        )
    return found


def example_path(instance: dict[str, Any], tag: str) -> str:
    """A new file inside the instance's places and outside its allowed ones, made from its first
    only_in glob (or the side's code): `**` becomes the folder `_<tag>`, a `*` in a name becomes `planted`."""
    if isinstance(instance.get("example_path"), str):
        return instance["example_path"]
    only = checklib.strings(instance.get("only_in"), "only_in")
    pattern = only[0] if only else SIDES[instance["side"]]["plant"]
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
                parts.append("planted.py" if python(instance) else "planted.tsx")
        elif "*" in part or "?" in part:
            stem = "planted" if folder else (tag if last else f"_{tag}")
            parts.append(part.replace("*", stem).replace("?", "x"))
            folder = True
        else:
            parts.append(part)
    return "/".join(parts)


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """The planted test's examples for this instance: {path: text}. One, or for an owner's never one for each thing
    its pattern means."""
    validate(instance)
    tag = f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    if of_owner(instance) and not isinstance(instance.get("example"), str):
        examples = owner_examples(instance)
        texts = {f"{tag}_{label}" if at else tag: text for at, (label, text) in enumerate(examples.items())}
    else:
        texts = {tag: example(instance)}
    if isinstance(instance.get("example_path"), str):
        texts = dict(list(texts.items())[:1])
    found: dict[str, str] = {}
    for name, text in texts.items():
        path = example_path(instance, name)
        if not files_for(instance, [path]) or checklib.matches(path, checklib.NOT_CHECKED):
            raise checklib.DataError(
                f"{instance['rule']}: the planted example's path {path} isn't one the rule looks at. "
                "Fix: give the instance an `example_path` inside its only_in and outside its allowed globs."
            )
        found[path] = text
    return found


# --- at the interview (Rekha runs these two; R080) --------------------------------------------------------------


def never_problem(never: dict[str, Any], entries: list[dict[str, Any]]) -> tuple[str, str] | None:
    """(what, fix) when the check can't keep an owner's never, so the interview never saves one as on that checks
    nothing. `entries`: the side, pattern and allowed places the render would give it. Each example of what the
    pattern means must be caught outside the allowed places and left alone inside them. The TypeScript half of
    that needs ESLint, so it is proved by the planted test in the repo."""
    pattern, allowed = str(never["params"]["pattern"]), checklib.strings(never["params"].get("allowed"), "allowed")
    for glob in allowed:
        if stack.side_of(glob) is None:
            return (
                f"the allowed place `{glob}` isn't in {never_patterns.FOLDERS}",
                f"write it like `{stack.MODULES}/<module>/**`",
            )
        if not re.search(r"[*?]|\.\w+$", glob):
            return f"the allowed place `{glob}` names a folder, not what is in it", f"write `{glob.rstrip('/')}/**`"
    if found := never_patterns.problem(pattern, [language(e) for e in entries], str(never.get("text", ""))):
        return found[0], found[1]
    for entry in entries:
        instance = {"rule": str(never.get("id", "R-NEVER-0")), "message": "-", "fix": "-", **entry}
        try:
            examples = planted(instance, 1)
        except checklib.DataError as e:
            if "isn't one the rule looks at" in str(e):
                return "every place it looks at is allowed, so it checks nothing", "allow only the one place"
            return (
                f"no code can be written that uses it in the {entry['side']}, so nothing shows the check works",
                "give the web address, the package as code imports it, or the function",
            )
        for path, text in examples.items() if python(entry) else []:
            if not owner_lines(pattern, text, path):
                return (
                    f"the check doesn't catch code that does it, like `{text.strip().splitlines()[-1].strip()}`",
                    "give the web address, the package as code imports it, or the function",
                )
    return None


def cant_see(never: dict[str, Any], same: list[dict[str, Any]]) -> str:
    """What the check misses, for the same playback. `same`: the nevers with the same sentence, this one too."""
    allowed = checklib.strings(never["params"].get("allowed"), "allowed")
    patterns = [str(n["params"]["pattern"]) for n in same if n.get("capability") == CAPABILITY]
    return never_patterns.cant_see(str(never["params"]["pattern"]), patterns, bool(allowed))


def looks_for(never: dict[str, Any], entries: list[dict[str, Any]]) -> str:
    """What the check looks for and where, in plain words, for the interview's playback."""
    sides = " and ".join(f"the {side}" for side in SIDES if any(e["side"] == side for e in entries))
    allowed = checklib.strings(never["params"].get("allowed"), "allowed")
    where = f", allowed in {', '.join(allowed)}" if allowed else ""
    return f"looks in {sides} for {never_patterns.looks_for(str(never['params']['pattern']))}{where}"
