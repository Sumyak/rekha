"""R-ASK and the owner's "never do X without the owner" rules: what is on the ask-first list waits for the
owner's yes. The yes is spoken (R034): plan 04's hook blocks the item until a decision on the branch quotes the
owner and names it, and CI (tools/guard/ci.py) fails a pull request that changes a listed file without one
(R052). This runner builds the planted examples: a write to each listed path (R-ASK: the production settings
at High), a new migration that does more than add tables or columns (Medium and up; one that only adds needs
no yes, tools/guard/migrations.py says which), and each listed command. See guardlib.py. Written by Rekha;
standard library only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import checklib
import guardlib

# A new migration that fills a column, so it needs the owner's yes.
MIGRATION = """from django.db import migrations


class Migration(migrations.Migration):
    dependencies = []
    operations = [migrations.RunPython(migrations.RunPython.noop)]
"""
HOOK_ONLY = (
    "the guard's hook (tools/guard/hook.py) blocks a change to what is on the ask-first list until a decision names it"
)


def instances(rule_id: str, root: Path = checklib.ROOT) -> list[dict[str, Any]]:
    config, stack = guardlib.settings(root)
    if not guardlib.in_force(config, rule_id):
        return []
    ask = config.get("ask", {})
    if rule_id == "R-ASK":
        item = {
            "rule": rule_id,
            "paths": stack.get("production", {}).get("paths", []) if ask.get("production_settings") else [],
            "new_paths": stack.get("migrations", {}).get("globs", []) if ask.get("new_migrations") else [],
            "commands": ask.get("commands", []),
        }
        return [item] if item["paths"] or item["new_paths"] or item["commands"] else []
    return [
        {"rule": rule_id, "paths": n.get("paths", []), "new_paths": [], "commands": n.get("commands", [])}
        for n in guardlib.nevers(config, "ask", rule_id)
        if n.get("paths") or n.get("commands")
    ]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, dict[str, Any]]:
    """{path or command: the tool call} for every path, new file and command the instance lists."""
    tag = guardlib.tag_for(instance, n)
    calls: dict[str, dict[str, Any]] = {}
    for glob in instance["paths"]:
        rel = guardlib.example_in(glob, tag, root)
        calls[rel] = guardlib.write_call(rel)
    if instance["new_paths"] and guardlib.why_not_add_only(root, guardlib.settings(root)[1], MIGRATION) is None:
        raise checklib.DataError(
            "the planted new migration fills a column, but tools/guard/migrations.py says it only adds tables or "
            "columns, so it would need no yes. Fix: restore that file with `git checkout`, or re-render the repo."
        )
    for glob in instance["new_paths"]:
        rel = guardlib.example_path(glob, tag)
        calls[rel] = guardlib.write_call(rel, MIGRATION)
    for command in instance["commands"]:
        calls[command] = guardlib.bash_call(f"{command} planted")
    return calls
