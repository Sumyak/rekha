"""R-MIGR and the owner's "never edit certain files" rules: a file under the glob never changes once it is on
the protected branch (until then it may). The hook blocks it (plan 04); this runner builds the planted
example, an edit to a file the glob matches. See guardlib.py. Written by Rekha; standard library only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import checklib
import guardlib

HOOK_ONLY = "the guard's hook (tools/guard/hook.py) blocks an edit to a file that is on the protected branch"


def instances(rule_id: str, root: Path = checklib.ROOT) -> list[dict[str, Any]]:
    config, stack = guardlib.settings(root)
    if not guardlib.in_force(config, rule_id):
        return []
    if rule_id == "R-MIGR":
        globs = stack.get("migrations", {}).get("globs", [])
        return [{"rule": rule_id, "globs": globs}] if globs else []
    return [
        {"rule": rule_id, "globs": n["globs"]} for n in guardlib.nevers(config, "immutable", rule_id) if n.get("globs")
    ]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, dict[str, Any]]:
    """{path: the tool call that edits it} for each of the instance's globs. The guard blocks only a file that is
    committed to the protected branch, so the planted test commits each path in a scratch repo first
    (harness.expect_guarded); this repo's own history doesn't matter."""
    tag = guardlib.tag_for(instance, n)
    calls: dict[str, dict[str, Any]] = {}
    for glob in instance["globs"]:
        rel = guardlib.example_in(glob, tag, root)
        calls[rel] = guardlib.edit_call(rel)
    return calls
