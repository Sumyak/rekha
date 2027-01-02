"""The ask-gate check (R-ASK, and the owner's "never do X without the owner"): what waits for the owner's yes comes with
a decision, in the same change, that quotes the owner and names the file.

Each [[instance]] in tools/checks/ask_gate.toml has `message`, `fix` and one of:
    globs        files of the repo no change may touch without the decision
    migrations   globs of migrations: a new one waits only when it can change or delete what is stored
                 (READERS says what reads it)

A command the owner named ("never run X without me") is refused by the guard (.claude/guard/guard.json). Written by
Rekha; standard library only."""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
from typing import Any

import against_main
import checklib
import sql_changes
from report import Violation

CAPABILITY = "ask-gate"
AGAINST_MAIN = True
# What reads a migration, by its file's ending: the first of them this repo has. One that Rekha can't read waits.
READERS = {
    ".py": ("stored_data", "alembic_changes"),
    ".sql": ("sql_changes",),
    **dict.fromkeys((".js", ".ts", ".mjs", ".cjs", ".mts", ".cts"), ("script_changes",)),
}


def _lists(instance: dict[str, Any]) -> tuple[list[str], list[str]]:
    where = f"{instance['rule']} in {checklib.data_path(CAPABILITY)}"
    got = [checklib.strings(instance.get(k), f"{where}: {k}") for k in ("globs", "migrations")]
    if not got[0] and not got[1]:
        raise checklib.DataError(f"{where}: no `globs` and no `migrations`. Fix: add one.")
    return got[0], got[1]


def _reader(path: str) -> Any:
    names = READERS.get(Path(path).suffix, ())
    return next((importlib.import_module(n) for n in names if importlib.util.find_spec(n)), None)


def _alters(change: against_main.Change, path: str) -> str | None:
    """Why a new migration waits for the owner, or None when it leaves what is stored alone. A reader has `changes`
    of a file's text, or reads a file with the ones before it (`needs_nothing` and `why_ask`)."""
    data, reader = change.now(path), _reader(path)
    if reader is None:
        return "Rekha can't read this kind of migration"
    if hasattr(reader, "changes"):
        return next((f"{why}, line {n}" for n, why in reader.changes((data or b"").decode("utf-8", "replace"))), None)
    if reader.needs_nothing(path, data):
        return None
    return reader.why_ask(data, against_main.before_it(change.root, path))


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        globs, migrations = _lists(i)
        waiting = dict.fromkeys(change.touched(globs), "") if globs else {}
        new = change.touched(migrations, "A") if migrations else []
        merged = against_main.merged(change, migrations) if new else []
        for path in new:
            why = _alters(change, path)
            why = why or sql_changes.made_anew(change.now(path).decode("utf-8", "replace"), merged)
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
    globs, migrations = _lists(instance)
    tag = against_main.tag(instance, n)
    found: dict[str, tuple[str | None, str | None]] = {}
    for glob in globs:
        found[against_main.example_path(glob, tag, root)] = (None, "planted\n")
    for glob in migrations:
        path = against_main.example_path(glob, tag, root)
        found[path] = (None, getattr(_reader(path), "PLANTED", "planted\n"))  # one its reader must stop
    return found
