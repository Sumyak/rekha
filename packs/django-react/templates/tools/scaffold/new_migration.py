#!/usr/bin/env python3
"""make new-migration MODULE=orders: write the migration for a module's model changes.

Runs Django's makemigrations for the module, then formats the new file so `make verify` passes.
A migration is never edited once it is committed: make a new one.

`make new-migration MODULE=orders DRY=1` writes nothing: it prints the exact file the scaffold would write,
for the owner's yes to name (a new migration is an ask-first item from Medium up, and the yes must name the
file it covers). Change no model between the preview and the scaffold, or the name may change.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from scaffold_common import MODULES, ROOT, ScaffoldError, fail, module_names

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worktree_env  # noqa: E402

MIGRATION_PATH = re.compile(r"\S*migrations/[0-9]{4}_\w+\.py")


def migration_files(root: Path) -> set[Path]:
    """Every module's migration files: makemigrations for one module also writes a migration another module
    needs first, and the preview names that one too."""
    return set((root / MODULES).glob("*/migrations/0*.py"))


def check_module(root: Path, module: str) -> None:
    if module not in [*module_names(root), "accounts"] or not (root / MODULES / module).is_dir():
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")


def preview(root: Path, module: str) -> list[str]:
    """The files `create` would write, from makemigrations' dry run, as paths from the repo's top."""
    check_module(root, module)
    env = {**os.environ, **worktree_env.current(), "PYTHONDONTWRITEBYTECODE": "1"}  # no __pycache__ either
    done = subprocess.run(
        ["uv", "run", "python", "backend/manage.py", "makemigrations", module, "--dry-run", "--no-color"],
        cwd=root,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        sys.stderr.write(done.stdout + done.stderr)
        raise ScaffoldError("makemigrations failed (see above). Fix that, then run the preview again.")
    found = []
    for match in MIGRATION_PATH.findall(done.stdout):
        path = (root / match).resolve()
        rel = path.relative_to(root.resolve()).as_posix() if path.is_relative_to(root.resolve()) else match
        if rel not in found:
            found.append(rel)
    return found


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
            paths = preview(ROOT, args.module)
        except ScaffoldError as e:
            return fail(e)
        if not paths:
            print(f"No migration to write: the models of `{args.module}` match its migrations.")
        for rel in paths:
            print(f"would write {rel}")
        if paths:
            print(
                "Name each path above, exactly, in your question to the owner and on the decision's"
                " `- What changed:` line."
            )
        return 0
    try:
        files = create(ROOT, args.module)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
