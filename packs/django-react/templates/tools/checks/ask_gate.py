"""The ask-gate check (R-ASK, and the owner's "never do X without the owner"): what waits for the owner's yes comes with
a decision, in the same change, that quotes the owner and names the file.

Each [[instance]] in tools/checks/ask_gate.toml has `message`, `fix` and one of:
    globs        files of the repo no change may touch without the decision
    migrations   globs of migrations: a new one waits only when it changes or deletes what is stored. One that adds
                 tables or columns needs no question (add_only.py reads it); `new_table_defaults` lists the repo's own
                 callables that are fine as a default there

A command the owner named ("never run X without me") is refused by the guard (.claude/guard/guard.json). Written by
Rekha; standard library only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import add_only
import against_main
import checklib
from report import Violation

CAPABILITY = "ask-gate"
AGAINST_MAIN = True
FILLS = """from django.db import migrations


class Migration(migrations.Migration):
    dependencies = []
    operations = [migrations.RunPython(migrations.RunPython.noop)]
"""


def _lists(instance: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    where = f"{instance['rule']} in {checklib.data_path(CAPABILITY)}"
    got = [checklib.strings(instance.get(k), f"{where}: {k}") for k in ("globs", "migrations", "new_table_defaults")]
    if not got[0] and not got[1]:
        raise checklib.DataError(f"{where}: no `globs` and no `migrations`. Fix: add one.")
    return got[0], got[1], got[2]


def _alters(change: against_main.Change, path: str, safe: list[str]) -> str | None:
    """Why a new migration waits for the owner, or None when it only adds."""
    data = change.now(path)
    if add_only.needs_nothing(path, data):
        return None
    folder = (change.root / path).parent
    beside = [f.read_bytes() for f in sorted(folder.glob("*.py")) if f.name != Path(path).name]
    return add_only.why_not_add_only("django", data, safe, beside)


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        globs, migrations, safe = _lists(i)
        waiting = {path: "" for path in change.touched(globs)} if globs else {}
        for path in change.touched(migrations, "A") if migrations else []:
            why = _alters(change, path, safe)
            if why:
                waiting[path] = f" ({why})"
        found += [
            Violation(i["rule"], path, None, i["message"] + why, i["fix"])
            for path, why in waiting.items()
            if not change.asked(path)
        ]
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    return []


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    globs, migrations, _ = _lists(instance)
    tag = against_main.tag(instance, n)
    found: dict[str, tuple[str | None, str | None]] = {}
    for glob in globs:
        found[against_main.example_path(glob, tag, root)] = (None, "planted\n")
    for glob in migrations:
        found[against_main.example_path(glob, tag, root)] = (None, FILLS)
    return found
