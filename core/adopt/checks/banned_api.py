"""The banned-api check in an app that already existed: what the owner keeps to some places isn't used anywhere new.

Each instance has:
    pattern   the name: a function, a class, a package, a setting or a web address (uses.py finds it in any language)
    allowed   globs of the places that may use it
    message   what was found; fix: what to do instead

A use that is on main is not reported, nor one that only moved, nor one in a file that the owner's yes, in a decision
of this change, names. Written by Rekha; standard library only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import added
import against_main
import checklib
import uses
from report import Violation

CAPABILITY = "banned-api"


def _name(instance: dict[str, Any]) -> tuple[str, list[str]]:
    where = f"{instance['rule']} in {checklib.data_path(CAPABILITY)}"
    name = instance.get("pattern")
    if not isinstance(name, str) or not name.strip():
        raise checklib.DataError(f'{where}: no `pattern`. Fix: add pattern = "the name it looks for".')
    return name.strip(), checklib.strings(instance.get("allowed"), f"{where}: allowed")


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    found = []
    for i in instances:
        name, allowed = _name(i)
        forms = [form for glob in allowed for form in against_main.spelled_out(glob)]

        def looked_at(path: str, name: str = name, forms: list[str] = forms) -> bool:
            return uses.reads(path, name) and not checklib.matches(path, forms)

        places = added.more(change, looked_at, lambda path, text, name=name: uses.uses(path, text, name))
        found += [Violation(i["rule"], p, n, i["message"], i["fix"]) for p, n in places if not change.asked(p)]
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    """An old use, which stays silent, and a new one beside it."""
    name, _ = _name(instance)
    path = f"{against_main.tag(instance, n)}.ts"
    return {path: (f"{name}\n", f"{name}\nconst a = 1\n{name}\n")}
