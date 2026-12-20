"""R-GEN and the owner's "never edit certain files (generated)" rules: a generated file is never changed by
hand. The hook blocks it (plan 04); this runner builds the planted example, a write to each generated glob.
See guardlib.py. Written by Rekha; standard library only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import checklib
import guardlib

HOOK_ONLY = "the guard's hook (tools/guard/hook.py) blocks an edit to a generated file"


def instances(rule_id: str, root: Path = checklib.ROOT) -> list[dict[str, Any]]:
    config, stack = guardlib.settings(root)
    if not guardlib.in_force(config, rule_id):
        return []
    if rule_id == "R-GEN":
        globs = stack.get("generated", {}).get("globs", [])
        return [{"rule": rule_id, "globs": globs}] if globs else []
    return [
        {"rule": rule_id, "globs": n["globs"]} for n in guardlib.nevers(config, "generated", rule_id) if n.get("globs")
    ]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, dict[str, Any]]:
    """{path: the tool call that writes it} for each of the instance's globs."""
    tag = guardlib.tag_for(instance, n)
    calls: dict[str, dict[str, Any]] = {}
    for glob in instance["globs"]:
        rel = guardlib.example_in(glob, tag, root)
        calls[rel] = guardlib.write_call(rel)
    return calls
