#!/usr/bin/env python3
"""make new-migration MODULE=orders: write the migration for a module's model changes.

Runs Django's makemigrations for the module, then formats the new file so `make verify` passes.
A migration is never edited once it is committed: make a new one.

`make new-migration MODULE=orders DRY=1` writes nothing: it prints the exact file the scaffold would write, and
whether it is "needs no yes" (it leaves what is stored alone) or "needs a yes", with the reason. Change no model
between the preview and the scaffold, or the name may change. `make verify` reads the file the same way
(tools/checks/stored_data.py).

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import MODULES, ROOT, ScaffoldError, fail, module_names  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parents[1]))
import worktree_env  # noqa: E402

MIGRATION_PATH = re.compile(r"\S*migrations/[0-9]{4}_\w+\.py")
# A dry run at verbosity 3 prints each file's name, what it does, then its text under this heading.
FULL_TEXT = re.compile(r"^Full migrations file '([^'\n]+)':\n", re.MULTILINE)
NEXT_FILE = re.compile(r"^(?:Migrations for '[^'\n]+':|  \S*migrations/[0-9]{4}_\w+\.py)$", re.MULTILINE)
QUIT = 3  # Django's exit code for the answer "Quit and manually define a default value in models.py"
ANSWER = re.compile(r"(?:'[^']*'|\"[^\"]*\"|\([^()]*\)|\S)+")
CHECKS = "tools/checks"
# `manage.py` whose dry run asks what the real run asks. Django's own leaves its questions out of a dry run, and then
# prints a file without the answer: a preview that isn't the file.
ASKING = """
import runpy, sys
from django.db.migrations.questioner import InteractiveMigrationQuestioner as Asks
begin = Asks.__init__
def ask(self, *args, **kwargs):
    begin(self, *args, **kwargs)
    self.dry_run = False
Asks.__init__ = ask
sys.path[:] = ["backend", *(p for p in sys.path if p)]  # as the real run has it, without the repo's top
sys.argv[0] = "backend/manage.py"
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def migration_files(root: Path) -> set[Path]:
    """Every module's migration files: makemigrations for one module also writes a migration another module
    needs first, and the preview names that one too."""
    return set((root / MODULES).glob("*/migrations/0*.py"))


def check_module(root: Path, module: str) -> None:
    if module not in [*module_names(root), "accounts"] or not (root / MODULES / module).is_dir():
        raise ScaffoldError(f"There's no module `{module}`. Fix: use one of the modules in architecture/layers.toml.")


def answered(answers: str) -> str:
    """What Django's questions are given to read: one answer a line. An answer may hold spaces inside quotes or
    brackets: `1 'to do'`, `1 datetime.date(2026, 1, 1)`."""
    return "".join(f"{answer}\n" for answer in ANSWER.findall(answers))


def nobody_answered(module: str, dry: str = "") -> ScaffoldError:
    who = "a preview can't wait for an answer" if dry else "nobody is at the keyboard"
    return ScaffoldError(
        f"Django asks the question above, and {who}. Fix: choose, and run it again with the "
        f"answer, like `make new-migration MODULE={module}{dry} ANSWER=2`"
        ' (a choice that asks on: ANSWER="1 0"; more questions: ANSWER="2 y").'
    )


def told_to_stop() -> ScaffoldError:
    return ScaffoldError(
        "Django stopped, as that answer says. Fix: change the field in the model (a default, or "
        "`null=True`; `default=timezone.now` in place of `auto_now_add`), and run it again."
    )


def preview(root: Path, module: str) -> list[str]:
    """The files `create` would write, from makemigrations' dry run, as paths from the repo's top."""
    return [rel for rel, _ in previews(root, module)]


def previews(root: Path, module: str, answers: str = "") -> list[tuple[str, str | None]]:
    """(path, text) of each file `create` would write; the text is None when the dry run didn't print it."""
    check_module(root, module)
    env = {**os.environ, **worktree_env.current(), "PYTHONDONTWRITEBYTECODE": "1"}  # no __pycache__ either
    done = subprocess.run(
        ["uv", "run", "python", "-c", ASKING, "makemigrations", module]
        + ["--dry-run", "--no-color", "--verbosity", "3"],
        cwd=root,
        env=env,
        check=False,
        input=answered(answers),
        capture_output=True,
        text=True,
    )
    if "EOFError" in done.stderr:
        print(done.stdout, flush=True)
        raise nobody_answered(module, " DRY=1")
    if done.returncode == QUIT:
        raise told_to_stop()
    if done.returncode != 0:
        sys.stderr.write(done.stdout + done.stderr)
        raise ScaffoldError("makemigrations failed (see above). Fix that, then run the preview again.")
    if answers:  # what each answer went to, a fault in one, and the file they make
        print(done.stdout, flush=True)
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


def why_ask(root: Path, rel: str, text: str | None) -> str | None:
    """Why the migration at `rel` holding `text` needs the owner's yes, or None when it leaves what is stored alone:
    the check's own reader (tools/checks/stored_data.py), with the earlier migrations in its folder."""
    path = root / CHECKS / "stored_data.py"
    if text is None:
        return "makemigrations didn't print it"
    spec = importlib.util.spec_from_file_location("rekha_stored_data", path) if path.is_file() else None
    if spec is None or spec.loader is None:
        return f"{CHECKS}/stored_data.py, which reads migrations, is missing"
    module = importlib.util.module_from_spec(spec)
    sys.path.append(str(path.parent))  # it asks sql_changes.py, beside it
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    before = [p.read_bytes() for p in sorted((root / rel).parent.glob("*.py")) if p.name < Path(rel).name]
    return module.why_ask(text.encode("utf-8"), before)


def report(root: Path, verb: str, files: list[tuple[str, str | None]]) -> list[str]:
    """One line per file, with "needs no yes" or "needs a yes" and why, then what to do about them."""
    reasons = {rel: why_ask(root, rel, text) for rel, text in files}
    out = [f"{verb} {rel}: {'needs no yes' if why is None else f'needs a yes ({why})'}" for rel, why in reasons.items()]
    if any(why is not None for why in reasons.values()):
        out.append(
            "Ask the owner what may happen to the data already stored. On a yes, `make decision` quotes them and names "
            "each path above that needs it."
        )
    return out


def create(root: Path, module: str, answers: str = "") -> list[Path]:
    check_module(root, module)
    env = {**os.environ, **worktree_env.current()}
    before = migration_files(root)
    command = ["uv", "run", "python", "backend/manage.py", "makemigrations", module]
    if answers or not sys.stdin.isatty():  # nobody at the keyboard: Django's questions get ANSWER's answers
        done = subprocess.run(
            command, cwd=root, env=env, check=False, input=answered(answers), capture_output=True, text=True
        )
        print(done.stdout, flush=True)
        if "EOFError" in done.stderr:
            raise nobody_answered(module)
        sys.stderr.write(done.stderr)
    else:
        done = subprocess.run(command, cwd=root, env=env, check=False)
    if done.returncode == QUIT:
        raise told_to_stop()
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
    parser.add_argument("--answer", default="", help="what to answer when Django asks, in order, like 2")
    args = parser.parse_args(argv)
    if args.dry_run:
        try:
            files = previews(ROOT, args.module, args.answer)
        except ScaffoldError as e:
            return fail(e)
        if not files:
            print(f"No migration to write: the models of `{args.module}` match its migrations.")
        for line in report(ROOT, "would write", files):
            print(line)
        if files and args.answer:
            print(f'To write it, with the same answers: make new-migration MODULE={args.module} ANSWER="{args.answer}"')
        return 0
    try:
        new = create(ROOT, args.module, args.answer)
    except ScaffoldError as e:
        return fail(e)
    for line in report(ROOT, "wrote", [(p.relative_to(ROOT).as_posix(), p.read_text("utf-8")) for p in new]):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
