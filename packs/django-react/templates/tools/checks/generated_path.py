"""The generated-path check (R-GEN, and the owner's "never edit certain files (generated)"): a generated file changes
only together with what it is made from. That `make api` and the route tree would write the same is checked by the
drift steps of `make verify`; this one catches the hand edit they can't see.

Each [[instance]] in tools/checks/generated_path.toml has `globs`, `message`, `fix` and `sources`, the globs it is made
from. A generated file is no source. An instance without `sources` (an owner's never) passes once a decision in the
change names the file. Written by Rekha; standard library only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import against_main
import checklib
from report import Violation

CAPABILITY = "generated-path"
AGAINST_MAIN = True


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    generated = {p for i in instances if i.get("sources") for p in change.touched(against_main.globs(i, CAPABILITY))}
    found = []
    for i in instances:
        sources = checklib.strings(i.get("sources"), f"{i['rule']} in {checklib.data_path(CAPABILITY)}: sources")
        if sources and set(change.touched(sources)) - generated:
            continue
        for path in change.touched(against_main.globs(i, CAPABILITY), "MD"):
            if sources or not change.asked(path):
                found.append(Violation(i["rule"], path, None, i["message"], i["fix"]))
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    return []


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    tag = against_main.tag(instance, n)
    found = [against_main.example_path(g, tag, root) for g in against_main.globs(instance, CAPABILITY)]
    return dict.fromkeys(found, ("made\n", "made by hand\n"))
