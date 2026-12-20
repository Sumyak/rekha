#!/usr/bin/env python3
"""make new-migration MODULE=orders: write the migration for a module's model changes.

Runs Django's makemigrations for the module, then formats the new file so `make verify` passes.
A migration is never edited once it is committed: make a new one.

`make new-migration MODULE=orders DRY=1` writes nothing: it prints the exact file the scaffold would write, and
whether it is "add-only" (it only adds tables or columns, so nobody asks the owner) or "needs a yes", with the
reason. From Medium up, the owner's yes must name the file it covers. Change no model between the preview and
the scaffold, or the name may change. The reading is the guard's own (tools/guard/migrations.py, with
tools/guard/stack.toml's settings): the hook and CI read the file the same way, and CI's reading decides.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import MODULES, ROOT, ScaffoldError, fail, module_names  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1]))
import worktree_env  # noqa: E402

MIGRATION_PATH = re.compile(r"\S*migrations/[0-9]{4}_\w+\.py")
# A dry run at verbosity 3 prints each file's name, what it does, then its text under this heading.
FULL_TEXT = re.compile(r"^Full migrations file '([^'\n]+)':\n", re.MULTILINE)
NEXT_FILE = re.compile(r"^(?:Migrations for '[^'\n]+':|  \S*migrations/[0-9]{4}_\w+\.py)$", re.MULTILINE)
GUARD = "tools/guard"


def migration_files(root: Path) -> set[Path]:
    """Every module's migration files: makemigrations for one module also writes a migration another module
    needs first, and the preview names that one too."""
    return set((root / MODULES).glob("*/migrations/0*.py"))


def check_module(root: Path, module: str) -> None:
    if module not in [*module_names(root), "accounts"] or not (root / MODULES / module).is_dir():
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")


def preview(root: Path, module: str) -> list[str]:
    """The files `create` would write, from makemigrations' dry run, as paths from the repo's top."""
    return [rel for rel, _ in previews(root, module)]


def previews(root: Path, module: str) -> list[tuple[str, str | None]]:
    """(path, text) of each file `create` would write; the text is None when the dry run didn't print it."""
    check_module(root, module)
    env = {**os.environ, **worktree_env.current(), "PYTHONDONTWRITEBYTECODE": "1"}  # no __pycache__ either
    done = subprocess.run(
        ["uv", "run", "python", "backend/manage.py", "makemigrations", module]
        + ["--dry-run", "--no-color", "--verbosity", "3"],
        cwd=root,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        sys.stderr.write(done.stdout + done.stderr)
        raise ScaffoldError("makemigrations failed (see above). Fix that, then run the preview again.")
    found: dict[str, str | None] = {}
    at = 0
    while (named := NEXT_FILE.search(done.stdout, at)) is not None:
        at = named.end()
        match = MIGRATION_PATH.search(named.group())
        if match is None:
            continue  # the heading of a module
        path = (root / match.group()).resolve()
        rel = path.relative_to(root.resolve()).as_posix() if path.is_relative_to(root.resolve()) else match.group()
        after = NEXT_FILE.search(done.stdout, at)
        part = done.stdout[at : after.start() if after else None]
        heads = list(FULL_TEXT.finditer(part))
        ours = len(heads) == 1 and heads[0].group(1) == path.name and rel not in found
        found[rel] = part[heads[0].end() :] if ours else None
    return list(found.items())


def _settings(root: Path, name: str, table: str) -> dict[str, Any]:
    try:
        found = tomllib.loads((root / GUARD / name).read_text(encoding="utf-8")).get(table, {})
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return found if isinstance(found, dict) else {}


def new_ones_ask(root: Path) -> bool:
    """Whether a new migration is on this repo's ask-first list (Medium and up); yes when that can't be read."""
    return _settings(root, "config.toml", "ask").get("new_migrations") is not False


def why_not_add_only(root: Path, rel: str, text: str | None) -> str | None:
    """Why the migration at `rel` holding `text` needs the owner's yes, or None when it only adds tables or
    columns: the guard's own reader, loaded from its file, with the other migrations in its folder."""
    path = root / GUARD / "migrations.py"
    if text is None:
        return "makemigrations didn't print it"
    spec = importlib.util.spec_from_file_location("rekha_guard_migrations", path) if path.is_file() else None
    if spec is None or spec.loader is None:
        return f"{GUARD}/migrations.py, which reads migrations, is missing"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    given = _settings(root, "stack.toml", "migrations")
    beside = [p.read_bytes() for p in sorted((root / rel).parent.glob("*.py")) if p.name != Path(rel).name]
    return module.why_not_add_only(
        given.get("add_only", ""), text.encode("utf-8"), tuple(given.get("new_table_defaults", [])), beside
    )


def report(root: Path, verb: str, files: list[tuple[str, str | None]]) -> list[str]:
    """One line per file, with "add-only" or "needs a yes" and why, then what to do about them."""
    asks = new_ones_ask(root)
    reasons = {rel: why_not_add_only(root, rel, text) for rel, text in files}
    out: list[str] = []
    for rel, why in reasons.items():
        verdict = "add-only" if why is None else f"needs a yes ({why})" if asks else f"more than add-only ({why})"
        out.append(f"{verb} {rel}: {verdict}")
    if asks and any(why is not None for why in reasons.values()):
        out.append(
            "Name each path that needs a yes, exactly, in your question to the owner and on the decision's"
            " `- What changed:` line."
        )
    if asks and None in reasons.values():
        out.append(
            "An add-only one needs no yes: once the migration-reviewer passes it, write `migration-reviewer: PASS`"
            " in the pull request's Reviews section."
        )
    return out


def create(root: Path, module: str) -> list[Path]:
    check_module(root, module)
    env = {**os.environ, **worktree_env.current()}
    before = migration_files(root)
    done = subprocess.run(
        ["uv", "run", "python", "backend/manage.py", "makemigrations", module], cwd=root, env=env, check=False
    )
    if done.returncode != 0:
        raise ScaffoldError("makemigrations failed (see above). Fix that, then run `make new-migration` again.")
    new = sorted(migration_files(root) - before)
    if new:
        subprocess.run(["uv", "run", "ruff", "format", *map(str, new)], cwd=root, env=env, check=False)
    return new


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the migration for a module's model changes.")
    parser.add_argument("module")
    parser.add_argument("--dry-run", action="store_true", help="print the file it would write; write nothing")
    args = parser.parse_args(argv)
    if args.dry_run:
        try:
            files = previews(ROOT, args.module)
        except ScaffoldError as e:
            return fail(e)
        if not files:
            print(f"No migration to write: the models of `{args.module}` match its migrations.")
        for line in report(ROOT, "would write", files):
            print(line)
        return 0
    try:
        new = create(ROOT, args.module)
    except ScaffoldError as e:
        return fail(e)
    for line in report(ROOT, "wrote", [(p.relative_to(ROOT).as_posix(), p.read_text("utf-8")) for p in new]):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
