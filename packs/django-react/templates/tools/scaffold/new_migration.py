#!/usr/bin/env python3
"""make new-migration MODULE=orders: write the migration for a module's model changes.

Runs Django's makemigrations for the module, then formats the new file so `make verify` passes.
A migration is never edited once it is committed: make a new one.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from scaffold_common import MODULES, ROOT, ScaffoldError, fail, module_names

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worktree_env  # noqa: E402


def migration_files(root: Path, module: str) -> set[Path]:
    folder = root / MODULES / module / "migrations"
    return set(folder.glob("0*.py")) if folder.is_dir() else set()


def create(root: Path, module: str) -> list[Path]:
    if module not in [*module_names(root), "accounts"] or not (root / MODULES / module).is_dir():
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")
    env = {**os.environ, **worktree_env.current()}
    before = migration_files(root, module)
    done = subprocess.run(
        ["uv", "run", "python", "backend/manage.py", "makemigrations", module], cwd=root, env=env, check=False
    )
    if done.returncode != 0:
        raise ScaffoldError("makemigrations failed (see above). Fix that, then run `make new-migration` again.")
    new = sorted(migration_files(root, module) - before)
    if new:
        subprocess.run(["uv", "run", "ruff", "format", *map(str, new)], cwd=root, env=env, check=False)
    return new


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the migration for a module's model changes.")
    parser.add_argument("module")
    args = parser.parse_args(argv)
    try:
        files = create(ROOT, args.module)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
