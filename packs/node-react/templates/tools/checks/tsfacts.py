"""What the backend's TypeScript files say, for Rekha's checks and for `make context`: read by the repo's own TypeScript
(tsfacts.mjs), so nothing here guesses at the text. Each file's facts:

- `imports`: [{from, names: [[its name there, its name here], ...], line, type (types only), again (an `export ...
  from`), dynamic}]
- `exports`: {name: {real, from?, line}}
- `defines`: {name: {signature, line, text, value?, params? [{name, type, optional}]}} for what is at the top of the
  file
- `calls`: [{callee, method, on, args, line, end, bound (the constant it makes), top, caught (the error's name, inside a
  `catch`), thrown, made (with `new`), inside (the numbers of the functions around it)}]
- `templates`: [{tag, parts, holes, line}], for sql`...`
- `binds`: [{name, value, line, inside (the function it is in, 0 for none)}] for every constant or variable that is
  given a value

An argument is data as far as it is written out: {text}, {number}, {bool}, {name}, {list}, {object, spreads},
{template, holes}, {path} (`user.email`), {parts} (`a + b`, `a ?? b`, `ok ? a : b`), {test} (a yes or no), {function,
start, end, params, gives, stops (it has a bare `return`)}, {call, args} or {source}. Written by Rekha; standard
library only."""

from __future__ import annotations

import json
import posixpath
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
BACKEND, MODULES = "backend", "backend/modules"
Facts = dict[str, Any]
NOTHING: Facts = {"imports": [], "exports": {}, "defines": {}, "calls": [], "templates": [], "binds": []}
_KEPT: dict[tuple[str, int, int], Facts] = {}


class NoTypeScript(Exception):
    pass


def _ask(root: Path, files: list[str], texts: dict[str, str]) -> dict[str, Facts | None]:
    node = shutil.which("node")
    if node is None or not (root / "node_modules" / "typescript").exists():
        raise NoTypeScript("The installed packages are needed to read TypeScript. Fix: run make setup.")
    done = subprocess.run(
        [node, str(HERE / "tsfacts.mjs"), str(root)],
        input=json.dumps({"files": files, "texts": texts}),
        capture_output=True, text=True, timeout=120, check=False, cwd=root,
    )  # fmt: skip
    if done.returncode != 0:
        raise NoTypeScript(f"TypeScript couldn't read the code: {done.stderr.strip()[-400:]}. Fix: run make setup.")
    return json.loads(done.stdout)


def read(root: Path, files: list[str]) -> dict[str, Facts]:
    """{path: its facts}, for each of `files` that is there. Kept for the length of the process, by size and time. The
    first file not read yet brings the rest of the backend's code along: starting Node takes longer than reading it."""
    root = Path(root).resolve()
    keys = _keys(root, files)
    if any(key not in _KEPT for key in keys.values()):
        new = {rel: key for rel, key in (_keys(root, code(root)) | keys).items() if key not in _KEPT}
        for rel, found in _ask(root, list(new), {}).items():
            _KEPT[new[rel]] = found or NOTHING
    return {rel: _KEPT[key] for rel, key in keys.items()}


def _keys(root: Path, files: list[str]) -> dict[str, tuple[str, int, int]]:
    """What each file that is there is kept under."""
    keys = {}
    for rel in dict.fromkeys(files):
        try:
            stat = (root / rel).stat()
        except OSError:
            continue
        keys[rel] = (str(root / rel), stat.st_mtime_ns, stat.st_size)
    return keys


def read_text(root: Path, text: str) -> Facts:
    return _ask(Path(root).resolve(), [], {"text": text})["text"] or NOTHING


def is_test(rel: str) -> bool:
    return ".test." in rel or "/tests/" in rel


def code(root: Path, folder: str = BACKEND, tests: bool = False) -> list[str]:
    """The TypeScript files under `folder`, by their path from the repo's top."""
    top = Path(root) / folder
    found = (p.relative_to(root).as_posix() for p in top.rglob("*.ts") if "node_modules" not in p.parts)
    return sorted(rel for rel in found if (tests or not is_test(rel)) and not rel.endswith(".d.ts"))


def target(rel: str, source: str) -> str | None:
    """The repo's file that an import in the file `rel` names, or None for a package."""
    if source.startswith("."):
        return posixpath.normpath(posixpath.join(posixpath.dirname(rel), source))
    if source.startswith(("#modules/", "#config/", "#tests/")):
        return f"{BACKEND}/{source[1:]}"
    return None


def origin(rel: str, facts: Facts, name: str) -> tuple[str, str]:
    """(the file or package a name comes from, its name there): a helper under any name it was imported as."""
    head, _, rest = name.partition(".")
    for each in facts["imports"]:
        for real, here in each["names"]:
            if here == head:
                home = target(rel, each["from"]) or each["from"]
                if real == "*" and rest:
                    return home, rest
                return home, real
    return rel, name


def table_of(root: Path, rel: str, facts: Facts, name: str) -> tuple[str, str]:
    """(the file that defines what `name` is in `rel`, its name there), through constants and api.ts files."""
    for _ in range(5):
        kept = next(
            (b["value"] for b in facts["binds"] if b["name"] == name.partition(".")[0] and "name" in b["value"]), None
        )
        if kept is not None:
            name = kept["name"]
        home, real = origin(rel, facts, name)
        if home == rel and (given := facts["exports"].get(real)) and given.get("from"):
            home, real = target(rel, given["from"]) or given["from"], given["real"]
        if (home, real) == (rel, name) or not home.endswith(".ts"):
            return home, real
        rel, name = home, real
        facts = read(root, [rel]).get(rel, NOTHING)
    return rel, name


def walk(value: Any) -> Iterator[dict[str, Any]]:
    """A value and every value inside it."""
    if isinstance(value, list):
        for each in value:
            yield from walk(each)
    elif isinstance(value, dict):
        yield value
        for key in ("list", "spread", "spreads", "args", "holes", "parts", "gives"):
            if key in value:
                yield from walk(value[key])
        if isinstance(value.get("object"), dict):
            for each in value["object"].values():
                yield from walk(each)


CORE = f"{MODULES}/core"


def from_core(rel: str, facts: Facts, call: dict[str, Any], *names: str) -> str | None:
    """Which of core's functions `names` this call calls, or None."""
    home, real = origin(rel, facts, call["callee"])
    return real if real in names and home.startswith(f"{CORE}/") else None


def module_of(rel: str) -> str | None:
    parts = rel.split("/")
    return parts[2] if len(parts) > 3 and rel.startswith(f"{MODULES}/") else None


def text_of(value: dict[str, Any] | None, facts: Facts) -> str | None:
    """The text a value is: written out, or a constant of the same file."""
    if value is None:
        return None
    if "text" in value:
        return value["text"]
    if "name" in value:
        made = facts["defines"].get(value["name"], {}).get("value")
        return made.get("text") if made else None
    return None
