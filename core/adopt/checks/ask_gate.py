"""The ask-gate check in an app that already existed: what waits for the owner's yes comes with a decision, in the same
change, that quotes the owner and names the file.

Each instance has `message`, `fix` and one of:
    globs        files no change may touch without the decision
    migrations   globs of migrations: a new one waits only when it can change or delete what is stored

Written by Rekha; standard library only."""

from __future__ import annotations

import re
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


def why_ask(path: str, data: bytes, earlier: list[bytes]) -> str | None:
    """Why this new migration waits for the owner, or None when it leaves what is stored alone. `earlier`: the
    folder's migrations before it (Django's are read to see how a column was)."""
    suffix = PurePosixPath(path).suffix.lower()
    if DOWN.search(path):  # the way back, in a file of its own: it takes away what its pair made
        return None
    text = data.decode("utf-8", errors="replace")
    if suffix == ".py" and "def upgrade(" not in text:
        return None if stored_data.needs_nothing(path, data) else stored_data.why_ask(data, earlier)
    readers = {".py": alembic_changes.changes, ".sql": sql_changes.changes}
    reader = script_changes.changes if suffix in SCRIPTS else readers.get(suffix)
    if reader is None:
        return "nobody can tell from here what it does"
    found = reader(text)
    return f"line {found[0][0]}: {found[0][1]}" if found else None


def _earlier(change: against_main.Change, path: str) -> list[bytes]:
    folder = (change.root / path).parent
    return [f.read_bytes() for f in sorted(folder.glob("*.py")) if f.name < PurePosixPath(path).name]


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        waiting = dict.fromkeys(change.touched(checklib.strings(i.get("globs"), "globs")), "")
        for path in change.touched(checklib.strings(i.get("migrations"), "migrations"), "A"):
            if why := why_ask(path, change.now(path), _earlier(change, path)):
                waiting[path] = f" ({why})"
        found += [
            Violation(i["rule"], path, None, i["message"] + why, i["fix"])
            for path, why in waiting.items()
            if not change.asked(path)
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
