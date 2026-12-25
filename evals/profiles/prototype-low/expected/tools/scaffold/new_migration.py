#!/usr/bin/env python3
"""make new-migration MODULE=orders: write the migration for a module's model changes.

Runs Django's makemigrations for the module, then formats the new file so `make verify` passes.
A migration is never edited once it is committed: make a new one.

`make new-migration MODULE=orders DRY=1` writes nothing: it prints the exact file the scaffold would write, and
whether it is "add-only" (it only adds, so nobody asks the owner) or "needs a yes", with the reason. Change no model
between the preview and the scaffold, or the name may change. `make verify` reads the file the same way
(tools/checks/ask_gate.py, with its settings in tools/checks/ask_gate.toml).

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

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import MODULES, ROOT, ScaffoldError, fail, module_names  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1]))
import worktree_env  # noqa: E402

MIGRATION_PATH = re.compile(r"\S*migrations/[0-9]{4}_\w+\.py")
# A dry run at verbosity 3 prints each file's name, what it does, then its text under this heading.
FULL_TEXT = re.compile(r"^Full migrations file '([^'\n]+)':\n", re.MULTILINE)
NEXT_FILE = re.compile(r"^(?:Migrations for '[^'\n]+':|  \S*migrations/[0-9]{4}_\w+\.py)$", re.MULTILINE)
CHECKS = "tools/checks"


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


def new_table_defaults(root: Path) -> list[str]:
    """The repo's own callables that are fine as a default in a new table, as the ask-gate check has them."""
    try:
        data = tomllib.loads((root / CHECKS / "ask_gate.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    return [str(d) for i in data.get("instance", []) for d in i.get("new_table_defaults", [])]


def why_not_add_only(root: Path, rel: str, text: str | None) -> str | None:
    """Why the migration at `rel` holding `text` needs the owner's yes, or None when it only adds: the check's own
    reader (tools/checks/add_only.py), with the other migrations in its folder."""
    path = root / CHECKS / "add_only.py"
    if text is None:
        return "makemigrations didn't print it"
    spec = importlib.util.spec_from_file_location("rekha_add_only", path) if path.is_file() else None
    if spec is None or spec.loader is None:
        return f"{CHECKS}/add_only.py, which reads migrations, is missing"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    beside = [p.read_bytes() for p in sorted((root / rel).parent.glob("*.py")) if p.name != Path(rel).name]
    return module.why_not_add_only("django", text.encode("utf-8"), tuple(new_table_defaults(root)), beside)


def report(root: Path, verb: str, files: list[tuple[str, str | None]]) -> list[str]:
    """One line per file, with "add-only" or "needs a yes" and why, then what to do about them."""
    reasons = {rel: why_not_add_only(root, rel, text) for rel, text in files}
    out = [f"{verb} {rel}: {'add-only' if why is None else f'needs a yes ({why})'}" for rel, why in reasons.items()]
    if any(why is not None for why in reasons.values()):
        out.append(
            "Ask the owner what may happen to the data already stored. On a yes, `make decision` quotes them and names "
            "each path above that needs it."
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
