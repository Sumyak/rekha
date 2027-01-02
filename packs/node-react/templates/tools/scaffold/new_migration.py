#!/usr/bin/env python3
"""make new-migration MODULE=orders: write the migration for what changed in the tables.ts files.

The next numbered SQL file in backend/migrations, from the difference between the tables.ts files and
backend/migrations/schema.json, which it brings up to date. Read the file, and add what the tables can't say
(`select app_append_only('receipts');`). A migration is never edited once it is committed: make a new one.

`ANSWER=orders.note=remark` says that a column was renamed, `ANSWER=orders=sales` a table, and `ANSWER="... ..."` two of
them: without it a name that went while another came is a question, and nothing is written.

`EMPTY=1`: an empty one, for SQL you write yourself, such as moving data.

`DRY=1` writes nothing: it prints the file it would write, and whether it is "needs no yes" (it leaves what is stored
alone) or "needs a yes", with the reason. `make verify` reads the file the same way (tools/checks/sql_changes.py).

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import MODULES, ROOT, ScaffoldError, fail, module_names  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1]))
import worktree_env  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1] / "checks"))
import sql_changes  # noqa: E402

MIGRATE = "backend/config/migrate.ts"


def check_module(root: Path, module: str) -> None:
    if module not in [*module_names(root), "accounts"] or not (root / MODULES / module).is_dir():
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")


def migrate(root: Path, what: str, module: str, answers: str = "") -> str:
    """What `node backend/config/migrate.ts <what> <module>` prints."""
    done = subprocess.run(
        ["node", MIGRATE, what, module, *answers.split()],
        cwd=root,
        env={**os.environ, **worktree_env.current()},
        check=False,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0 or (what != "--new" and not done.stdout.strip()):
        sys.stderr.write(done.stdout + done.stderr)
        unasked = " It needs a terminal to ask something, so make the change in two migrations: what goes away first."
        raise ScaffoldError(
            "The migration couldn't be written (see above). Fix that, then run `make new-migration` again."
            + (unasked if "TTY" in done.stderr + done.stdout else "")
        )
    return done.stdout


def why_ask(text: str) -> str | None:
    """Why a migration needs the owner's yes, or None when it leaves what is stored alone: the check's own reader."""
    return next((why for _, why in sql_changes.changes(text)), None)


def report(verb: str, rel: str, text: str) -> list[str]:
    """The file with "needs no yes" or "needs a yes" and why, then what to do about it."""
    why = why_ask(text)
    out = [f"{verb} {rel}: {'needs no yes' if why is None else f'needs a yes ({why})'}"]
    if why is not None:
        out.append(
            "Ask the owner what may happen to the data already stored. On a yes, `make decision` quotes them and names "
            "the path above."
        )
    return out


def preview(root: Path, module: str, answers: str = "") -> tuple[str, str] | None:
    """(path, SQL) of the file `create` would write, or None when no table changed."""
    check_module(root, module)
    found = json.loads(migrate(root, "--dry", module, answers).strip().splitlines()[-1])
    return (found["file"], found["text"]) if found else None


def create(root: Path, module: str, answers: str = "", *, empty: bool = False) -> Path | None:
    """Write it; None when no table changed."""
    check_module(root, module)
    said = migrate(root, "--empty" if empty else "--new", module, answers).split()
    return root / said[-1] if said else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the migration for what changed in the tables.ts files.")
    parser.add_argument("module")
    parser.add_argument("--dry-run", action="store_true", help="print the file it would write; write nothing")
    parser.add_argument("--empty", action="store_true", help="an empty one, for SQL you write yourself")
    parser.add_argument("--answer", default="", help="what was renamed, like orders.note=remark")
    args = parser.parse_args(argv)
    try:
        if args.dry_run:
            if (found := preview(ROOT, args.module, args.answer)) is None:
                print("No migration to write: the tables.ts files match the migrations.")
                return 0
            print(found[1])
            lines = report("would write", *found)
            if args.answer:
                again = f'make new-migration MODULE={args.module} ANSWER="{args.answer}"'
                lines.append(f"To write it, with the same answer: {again}")
        elif (path := create(ROOT, args.module, args.answer, empty=args.empty)) is None:
            print("No migration to write: the tables.ts files match the migrations. schema.json is up to date.")
            return 0
        elif args.empty:
            lines = [
                f"wrote {path.relative_to(ROOT).as_posix()}: write its SQL, and test it with `migrated` (#tests/setup.ts)"  # noqa: E501
            ]
        else:
            lines = report("wrote", path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8"))
    except ScaffoldError as e:
        return fail(e)
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
