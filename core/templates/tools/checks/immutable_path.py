"""The immutable-path check (R-MIGR, a merged decision, and the owner's "never edit certain files"): a file under the
globs that is on main never changes and is never deleted. Until it is on main it may change.

Each [[instance]] in tools/checks/immutable_path.toml has `globs`, `message` and `fix`. Written by Rekha; standard
library only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import against_main
import checklib
from report import Violation

CAPABILITY = "immutable-path"
AGAINST_MAIN = True


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    return [
        Violation(
            i["rule"], path, None, f"{i['message']}: {'deleted' if change.paths[path] == 'D' else 'changed'}", i["fix"]
        )
        for i in instances
        for path in change.touched(against_main.globs(i, CAPABILITY), "MD")
    ]


def targets(instance: dict[str, Any]) -> list[str]:
    return []  # what it protects may not be written yet


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    tag = against_main.tag(instance, n)
    found = [against_main.example_path(g, tag, root) for g in against_main.globs(instance, CAPABILITY)]
    return dict.fromkeys(found, ("a = 1\n", "a = 2\n"))
