"""The ask-gate check in an app that already existed: what waits for the owner's yes comes with a decision, in the same
change, that quotes the owner and names the file.

Each instance has `message`, `fix` and one of:
    globs        files no change may touch without the decision
    migrations   globs of migrations: a new one waits only when it can change or delete what is stored
                 (`operations`: Django operations of the app's own that the owner knows to leave it alone. A
                 change to what one of them does waits too)

Written by Rekha; standard library only."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

import against_main
import alembic_changes
import checklib
import script_changes
import sql_changes
import stored_data
from report import Violation

CAPABILITY = "ask-gate"
SCRIPTS = (".js", ".ts", ".mjs", ".cjs", ".mts", ".cts")
DJANGO = "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = [x]\n"
EXAMPLES = {".sql": "DELETE FROM a;\n", ".py": DJANGO}
DOWN = re.compile(r"(?:^|[/._-])(?:down|undo)\.sql$|/U\d[\d._]*__[^/]*\.sql$", re.I)
SCRIPT = "export async function up(db) {\n  await db.dropTable('a');\n}\n"


def why_ask(path: str, data: bytes, earlier: list[bytes], own: list[str]) -> str | None:
    """Why this new migration waits for the owner, or None when it leaves what is stored alone. `earlier`: the
    folder's migrations before it (Django's are read to see how a column was). `own`: the instance's `operations`."""
    suffix = PurePosixPath(path).suffix.lower()
    if DOWN.search(path):  # the way back, in a file of its own: it takes away what its pair made
        return None
    text = data.decode("utf-8", errors="replace")
    if suffix == ".py" and ("def upgrade(" not in text or re.search(r"^class Migration\b", text, re.M)):
        return None if stored_data.needs_nothing(path, data) else stored_data.why_ask(data, earlier, own)
    readers = {".py": alembic_changes.changes, ".sql": sql_changes.changes}
    reader = script_changes.changes if suffix in SCRIPTS else readers.get(suffix)
    if reader is None:
        return "nobody can tell from here what it does"
    found = reader(text)
    return f"line {found[0][0]}: {found[0][1]}" if found else None


def defining(root: Path, base: str | None, own: list[str]) -> dict[str, str]:
    """{path: its text in `base`} of the Python files that define one of these operations."""
    if not own or base is None:
        return {}
    names = "|".join(map(re.escape, own))
    said = against_main.git(
        root, "grep", "-lzE", rf"^(async def|def|class) ({names})\b|^({names}) *[:=]", base, "--", "*.py"
    )
    paths = [p.partition(":")[2] for p in (said or b"").decode("utf-8", "surrogateescape").split("\0") if p]
    return {p: (against_main.git(root, "show", f"{base}:{p}") or b"").decode("utf-8", "replace") for p in paths}


IN_TESTS = re.compile(r"(?:^|/)(?:tests?/|test_|conftest\.py$)|_test\.py$")
Import = (ast.Import, ast.ImportFrom)
Def = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _plain(value: ast.expr | None) -> bool:  # `append_only = True` is no operation
    return isinstance(value, ast.Constant) and not isinstance(value.value, str)


def _names(node: ast.stmt) -> Iterator[str]:
    """What a statement at the top of a file gives a name, imports aside."""
    if isinstance(node, Def):
        yield node.name
    elif not (isinstance(node, (ast.Assign, ast.AnnAssign)) and _plain(node.value)):
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                yield n.id
            elif isinstance(n, Def):
                yield n.name


def _imports(body: list[ast.stmt]) -> dict[str, str]:
    """{name: what it stands for} of a file's imports."""
    found = {}
    for n in [n for top in body for n in ast.walk(top) if isinstance(n, Import)]:
        home = "." * n.level + f"{n.module or ''}:" if isinstance(n, ast.ImportFrom) else ""
        found |= {a.asname or a.name.partition(".")[0]: home + a.name for a in n.names}
    return found


def made_of(text: str, name: str) -> list[str] | None:
    """What a file's operation does: its code and all that it uses in that file, without comments and docstrings. None
    when the file doesn't make it; one that the file only imports counts where it had another name there."""
    try:
        body = ast.parse(text).body
    except (SyntaxError, ValueError):
        return None
    imports = _imports(body)
    if not any(name in _names(node) for node in body):
        other = imports.get(name, name).rpartition(":")[2] != name
        return [imports[name]] if other else None
    for node in [n for top in body for n in ast.walk(top)]:
        if isinstance(node, Def) and ast.get_docstring(node):
            del node.body[0]
    used, grew, mine = {name}, True, []
    while grew:
        mine = [node for node in body if used & set(_names(node))]
        more = {n.id for node in mine for n in ast.walk(node) if isinstance(n, ast.Name)} - used
        used, grew = used | more, bool(more)
    return [*sorted(f"{n}={imports[n]}" for n in used & set(imports)), *map(ast.dump, mine)]


def remade(files: dict[str, str], now: dict[str, str | None], own: list[str]) -> Iterator[tuple[str, str]]:
    """(path, operation) where a change makes an operation that the owner knows do something else: in its own file, or
    in another one that a migration could take it from. `files`: what defines them on main; `now`: what the change
    touched, as it is now (None: gone)."""
    for name in own if files else []:
        was = {path: made for path, text in files.items() if (made := made_of(text, name))}
        made = {p: made_of(text, name) for p, text in now.items() if text and name in text and not IN_TESTS.search(p)}
        moved = any(m in was.values() for m in made.values())
        yield from ((p, name) for p in was if p in now and not made.get(p) and not moved)
        yield from ((p, name) for p, m in made.items() if was and m and m not in was.values())


def _known(change: against_main.Change, own: list[str]) -> list[str]:
    """The operations that main's settings name too: a change can't vouch for a step of its own."""
    said = against_main.git(change.root, "show", f"{change.base}:{checklib.SETTINGS}") if change.base else None
    try:
        was = json.loads(said) if said else None
    except ValueError:
        was = None
    if not isinstance(was, dict):
        return own  # Rekha is being added
    there = {name for c in was.get("checks", []) for name in c.get("operations", [])}
    return [name for name in own if name in there]


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        waiting = dict.fromkeys(change.touched(checklib.strings(i.get("globs"), "globs")), "")
        own = _known(change, checklib.strings(i.get("operations"), "operations"))
        migrations = checklib.strings(i.get("migrations"), "migrations")
        new = change.touched(migrations, "A")
        helpers = defining(change.root, change.base, own) if change.paths else {}
        python = change.touched(["**/*.py", "*.py"]) if helpers else []
        now = {p: change.now(p).decode("utf-8", "replace") if change.paths[p] != "D" else None for p in python}
        merged = against_main.merged(change, migrations) if new else []
        for path in new:
            why = why_ask(path, change.now(path), against_main.before_it(change.root, path), own)
            if why := why or sql_changes.made_anew(
                change.now(path).decode("utf-8", "replace"), merged, helpers.values()
            ):
                waiting[path] = f" ({why})"
        found += [
            Violation(i["rule"], path, None, i["message"] + why, i["fix"])
            for path, why in waiting.items()
            if not change.asked(path)
        ]
        found += [
            Violation(
                i["rule"], path, None, f"`{name}` does something else now, and no migration asks for it", i["fix"]
            )
            for path, name in remade(helpers, now, own)
            if path not in waiting and not change.asked(path)
        ]
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    tag = against_main.tag(instance, n)
    found: dict[str, tuple[str | None, str | None]] = {}
    for glob in checklib.strings(instance.get("globs"), "globs"):
        found[against_main.example_path(glob, tag, root)] = (None, "planted\n")
    for glob in checklib.strings(instance.get("migrations"), "migrations"):
        path = against_main.example_path(glob, tag, root)
        found[path] = (None, EXAMPLES.get(PurePosixPath(path).suffix, SCRIPT))
    return found
