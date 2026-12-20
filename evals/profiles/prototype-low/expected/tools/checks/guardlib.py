"""What the three hook capabilities share: `generated-path` (R-GEN), `immutable-path` (R-MIGR) and `ask-gate`
(R-ASK), and the owner's "nevers" of those kinds. Plan 04's hook (tools/guard/hook.py pre-tool-use) enforces
them, so nothing here checks files: these runners only build the planted examples, and the planted tests
send each one through the hook (backend/tests/rules/harness.py: run_guard, expect_guarded).

The examples are read from what the hook reads, so they follow the rules when those change:
- tools/guard/config.toml: the rules in force (`rules`), the owner's nevers (`[[generated.never]]`,
  `[[immutable.never]]`, `[[ask.never]]`) and what R-ASK asks about (`[ask]`);
- tools/guard/stack.toml: the stack's generated files, migrations and production settings.

A runner here has `instances(rule_id, root) -> list[dict]` and `planted(instance, n, root) -> {label: tool call}`.
A label is the repo-relative path (or the command) the call touches; the call is the tool call as Claude Code
sends it (`{"tool_name": ..., "tool_input": {...}}`, the path relative to the repo). Nothing is written
to disk. Written by Rekha; standard
library only."""

from __future__ import annotations

import importlib.util
import os
import re
import tomllib
from pathlib import Path
from typing import Any

import checklib

GUARD = "tools/guard"
CONFIG = f"{GUARD}/config.toml"
STACK = f"{GUARD}/stack.toml"


def _read(root: Path, rel: str) -> dict[str, Any]:
    path = root / rel
    if not path.is_file():
        raise checklib.GuardMissing(
            f"{rel} is missing, so the guard's rules can't be planted, and the hook can't enforce them. "
            f"Fix: restore it with `git checkout -- {rel}`."
        )
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise checklib.DataError(f"{rel} isn't valid TOML ({e}). Fix: restore it from git.") from None


def settings(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """(config.toml, stack.toml) as the guard reads them."""
    return _read(root, CONFIG), _read(root, STACK)


def why_not_add_only(root: Path, stack: dict[str, Any], text: str) -> str | None:
    """Why a new migration holding `text` waits for the owner's yes, or None when it only adds tables or
    columns: the guard's own reader (tools/guard/migrations.py), which the hook and CI use, loaded from its
    file, so what a check or a preview says can't differ from what they do. One it can't load is a reason."""
    path = root / GUARD / "migrations.py"
    name = "rekha_guard_migrations"
    spec = importlib.util.spec_from_file_location(name, path) if path.is_file() else None
    if spec is None or spec.loader is None:
        return f"{GUARD}/migrations.py, which reads migrations, is missing"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    given = stack.get("migrations", {})
    return module.why_not_add_only(
        given.get("add_only", ""), text.encode("utf-8"), tuple(given.get("new_table_defaults", []))
    )


def in_force(config: dict[str, Any], rule: str) -> bool:
    return rule in config.get("rules", [])


def nevers(config: dict[str, Any], section: str, rule: str) -> list[dict[str, Any]]:
    """The owner's `[[<section>.never]]` tables for this rule."""
    return [n for n in config.get(section, {}).get("never", []) if n.get("rule") == rule]


# --- an example path for a glob -----------------------------------------------------------------------------------


def _regex(glob: str) -> re.Pattern[str]:
    """The glob as the guard reads it: `**` crosses folders, `*` and `?` stay in one, `[0-9]` is a class."""
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif glob.startswith("**", i):
            out += ".*"
            i += 2
        elif glob[i] == "*":
            out += "[^/]*"
            i += 1
        elif glob[i] == "?":
            out += "[^/]"
            i += 1
        elif glob[i] == "[" and "]" in glob[i:]:
            end = glob.index("]", i)
            out += "[" + glob[i + 1 : end].replace("\\", "\\\\") + "]"
            i = end + 1
        else:
            out += re.escape(glob[i])
            i += 1
    return re.compile(out + r"\Z")


def _segment(part: str) -> str:
    part = re.sub(r"\[\^?(.)[^\]]*\]", r"\1", part)  # a class: its first character
    return part.replace("*", "planted").replace("?", "x")


def example_path(glob: str, tag: str) -> str:
    """A path the glob matches: a glob with no wildcard is that file; a `**` is a folder `_<tag>`, so
    planted examples can be told from real files; a name's `*` is `planted`."""
    parts = glob.split("/")
    out: list[str] = []
    for i, part in enumerate(parts):
        if part == "**":
            out.append(f"_{tag}")
            if i == len(parts) - 1:
                out.append("planted.txt")
        else:
            out.append(_segment(part))
    path = "/".join(out)
    if not _regex(glob).match(path):
        raise checklib.DataError(
            f"can't name a file that `{glob}` matches (made `{path}`). Fix: write the glob with plain `*` and `**`."
        )
    return path


def example_in(glob: str, tag: str, root: Path) -> str:
    """What to plant for a glob: a file it names, or a file inside it when it names a folder of the repo: an owner
    who names a folder means what is in it (R080)."""
    if not re.search(r"[*?\[]", glob) and (root / glob).is_dir():
        return f"{glob.rstrip('/')}/{tag}.txt"
    return example_path(glob, tag)


def tag_for(instance: dict[str, Any], n: int) -> str:
    return f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"


# --- tool calls -------------------------------------------------------------------------------------------------------
# Paths are repo-relative here; the harness makes them absolute in the folder the hook runs in (this repo, or
# a scratch repo for R-MIGR), as Claude Code sends them.


def write_call(rel: str, content: str = "planted\n") -> dict[str, Any]:
    return {"tool_name": "Write", "tool_input": {"file_path": rel, "content": content}}


def edit_call(rel: str) -> dict[str, Any]:
    return {"tool_name": "Edit", "tool_input": {"file_path": rel, "old_string": "a", "new_string": "b"}}


def bash_call(command: str) -> dict[str, Any]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


# --- git, for the planted tests -----------------------------------------------------------------------------------


def git_free_env() -> dict[str, str]:
    """This process's environment without git's GIT_* variables. In a linked worktree git exports GIT_DIR to
    its hooks (and GIT_INDEX_FILE to pre-commit), and pre-push runs make verify-fast, which can run the planted
    tests: left in, git in R-MIGR's scratch repo would commit to this repo's branch, and the hook would read
    this repo instead of the folder it is sent."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def scratch_git(home: Path) -> tuple[dict[str, str], list[str]]:
    """(environment, `-c` settings) for git in a scratch repo: none of git's own variables, and none of the
    person's git settings (commit signing, their hooks, templates), which would fail or stall the commit:
    no system or global config, and `home` (a scratch folder) as HOME for a git too old to read
    GIT_CONFIG_GLOBAL."""
    env = {
        **git_free_env(),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home),
    }
    return env, ["-c", "user.name=planted", "-c", "user.email=planted@example.test", "-c", "commit.gpgsign=false"]
