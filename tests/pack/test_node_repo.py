"""A Node repo, installed: every form of the pack is clean code, the scaffolds write clean code, the first migrations
are the ones the tables ask for, and each check finds its mistake where it is made and nowhere else. Needs Docker and
pnpm."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

import rekha
from rekha import change
from rekha.profile import CODE_NAME_MAX
from tests.pack.conftest import compose_down, make_setup, run, sample_folder_name
from tests.pack.growth import with_rekha
from tests.pack.node_cases import BROKEN, FINE
from tests.pack.node_start import FORMS, MIGRATIONS, made
from tests.pack.test_long_names import NAMES, edit_names
from tests.pack.test_node_pack import rendered_to

pytestmark = pytest.mark.sample
FILLED = rekha.ROOT / "tests/fixtures/node-flows"
LONG = "name_" + "n" * (CODE_NAME_MAX - 5)  # the longest the interview takes


def git(repo: Path, *args: str) -> None:
    who = ("-c", "user.name=Test", "-c", "user.email=test@example.test", "-c", "commit.gpgsign=false")
    done = run(repo, "git", *who, *args)
    assert done.returncode == 0, done.stdout + done.stderr


def todays(data: dict[str, Any]) -> None:
    data["rekha_version"] = rekha.__version__  # `rekha change` takes no other


@pytest.fixture(scope="module")
def installed(tmp_path_factory) -> Iterator[Path]:
    """The High sample with everything a product can have, set up, on `main`."""
    repo = rendered_to(tmp_path_factory.mktemp("node") / sample_folder_name("node"), "regulated-high", todays)
    git(repo, "init", "-q", "-b", "main")
    try:
        make_setup(repo)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "Set up", "--no-verify")
        yield repo
    finally:
        compose_down(repo)


@pytest.fixture
def repo(installed) -> Iterator[Path]:
    yield installed
    git(installed, "reset", "-q", "--hard", "main")
    git(installed, "clean", "-fdq")


def unclean(repo: Path) -> str:
    """What the formatter, ESLint and TypeScript say against the backend; "" for nothing."""
    out = []
    for tool in (["prettier", "--check", "."], ["eslint", "."], ["tsc", "--noEmit"]):
        done = subprocess.run(
            [str(repo / "node_modules/.bin" / tool[0]), *tool[1:]], cwd=repo / "backend", capture_output=True, text=True
        )
        if done.returncode:
            out.append(done.stdout + done.stderr)
    return "\n".join(out)


def make(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    done = run(repo, "make", "--no-print-directory", *args, env=env)
    assert done.returncode == 0, (args, done.stdout[-4000:] + done.stderr[-4000:])
    return done.stdout


@pytest.mark.parametrize("form", FORMS)
def test_every_form_is_clean_and_starts_from_its_own_tables(form, installed, tmp_path):
    repo = rendered_to(tmp_path / "clean", "prototype-low", None, **FORMS[form])
    (repo / "node_modules").symlink_to(installed / "node_modules")
    assert unclean(repo) == ""
    for name, text in made(form, installed / "node_modules", tmp_path / "start").items():
        kept = (MIGRATIONS / "start" / form / name).read_text()
        assert text == kept, f"{name}: run `uv run python -m tests.pack.node_start <node_modules>`"


@pytest.mark.parametrize("case", NAMES)
def test_names_of_every_length_are_laid_out(case, installed, tmp_path):
    repo = rendered_to(tmp_path / "app", edit=lambda data: edit_names(data, *NAMES[case]), E3=True, E4=True)
    (repo / "node_modules").symlink_to(installed / "node_modules")
    assert unclean(repo) == ""


def test_what_the_scaffolds_write_is_clean_and_only_the_jobs_tests_start_red(repo):
    for name in ("payouts", LONG):
        make(repo, "new-module", f"NAME={name}")
        make(repo, "new-adapter", f"MODULE={name}", "NAME=bank")
        make(repo, "new-adapter", f"MODULE={name}", f"NAME={LONG}")
        make(repo, "new-job", f"MODULE={name}", "NAME=send_receipts")
        make(repo, "new-job", f"MODULE={name}", f"NAME={LONG}", "CRON=0 6 * * *")
        make(repo, "new-feature", f"MODULE={name}", "NAME=pay_out")
        make(repo, "new-feature", f"MODULE={name}", f"NAME={LONG}", "ENDPOINT=no")
    make(repo, "new-ai-job", f"NAME={LONG}")
    assert unclean(repo) == ""
    done = run(
        repo,
        "make",
        "--no-print-directory",
        "test",
        f"ONLY=backend/modules/payouts backend/modules/{LONG} backend/modules/ai",
    )
    red = set(re.findall(r"^ FAIL  (\S+)", done.stdout + done.stderr, re.M))
    jobs = {f"modules/{m}/tests/job_{j}.test.ts" for m in ("payouts", LONG) for j in ("send_receipts", LONG)}
    assert red == jobs, done.stdout[-6000:]  # a job's test starts red, until what it must do is written


def test_a_migration_asks_when_something_may_have_been_renamed(repo):
    """drizzle-kit would ask in the terminal, which an agent hasn't got."""
    shutil.copy(FILLED / "signed/tables.ts", repo / "backend/modules/orders/tables.ts")
    assert "0002_" in make(repo, "new-migration", "MODULE=orders")
    tables = repo / "backend/modules/orders/tables.ts"
    tables.write_text(tables.read_text().replace("text: text()", "words: text()"))
    asked = run(repo, "make", "--no-print-directory", "new-migration", "MODULE=orders")
    assert asked.returncode != 0 and "ANSWER=signed_agreements.text=words" in asked.stderr, asked.stderr
    wrong = run(repo, "make", "--no-print-directory", "new-migration", "MODULE=orders", "ANSWER=signed_agreements.a=b")
    assert wrong.returncode != 0 and "names nothing that was renamed" in wrong.stderr
    make(repo, "new-migration", "MODULE=orders", "ANSWER=signed_agreements.text=words")
    [third] = (repo / "backend/migrations").glob("0003_*.sql")
    assert third.read_text() == 'ALTER TABLE "signed_agreements" RENAME COLUMN "text" TO "words";\n'
    tables.write_text(tables.read_text().replace('"signed_agreements"', '"agreements"'))
    make(repo, "new-migration", "MODULE=orders", "ANSWER=signed_agreements=agreements")
    [fourth] = (repo / "backend/migrations").glob("0004_*.sql")
    assert fourth.read_text().startswith('ALTER TABLE "signed_agreements" RENAME TO "agreements";\n')
    assert "DROP TABLE" not in fourth.read_text()
    # a required column needs something for the rows that are there
    now = tables.read_text()
    tables.write_text(now.replace("words: text()", "place: text().notNull(), words: text()"))
    asked = run(repo, "make", "--no-print-directory", "new-migration", "MODULE=orders")
    assert asked.returncode != 0 and "agreements.place is required" in asked.stderr, asked.stderr
    tables.write_text(now)
    make(repo, "test", "ONLY=backend/tests/database.test.ts")  # a fresh database takes all of them
    assert "No migration to write" in make(repo, "new-migration", "MODULE=orders")


def test_two_branches_that_change_the_tables_settle_their_record(repo):
    """Both SQL files stay, and only schema.json is written again; a migration that got lost is noticed."""
    tables, folder = repo / "backend/modules/orders/tables.ts", repo / "backend/migrations"
    shutil.copy(FILLED / "signed/tables.ts", tables)
    make(repo, "new-migration", "MODULE=orders")
    start, schema = tables.read_text(), (folder / "schema.json").read_text()
    for name in ("aaa", "bbb"):
        (folder / "schema.json").write_text(schema)
        tables.write_text(start.replace("text: text()", f"{name}: text(), text: text()"))
        make(repo, "new-migration", "MODULE=orders")
    tables.write_text(start.replace("text: text()", "aaa: text(), bbb: text(), text: text()"))
    for left in ("<<<<<<< HEAD\n" + schema, schema):
        (folder / "schema.json").write_text(left)
        said = run(repo, "node", "backend/config/migrate.ts", "--check")
        assert said.returncode == 1 and "ANSWER=merged" in said.stderr, said.stderr
    files = sorted(folder.glob("*.sql"))
    make(repo, "new-migration", "MODULE=orders", "ANSWER=merged")
    assert sorted(folder.glob("*.sql")) == files
    assert run(repo, "node", "backend/config/migrate.ts", "--check").returncode == 0
    make(repo, "test", "ONLY=backend/tests/database.test.ts")
    next(folder.glob("*_bbb.sql")).unlink()
    done = run(repo, "make", "--no-print-directory", "test", "ONLY=backend/tests/database.test.ts")
    assert done.returncode != 0 and "signed_agreements.bbb or null" in done.stdout + done.stderr


@pytest.mark.parametrize("question", ["E3", "E4", "B4"])
def test_an_answer_taken_back_leaves_clean_code_and_a_migration_that_runs(repo, question):
    """Over the tables the older answer made: what goes with a dropped table isn't dropped again after it."""
    git(repo, "switch", "-q", "-C", "changed")
    try:
        change.apply(repo / ".rekha/profile.json", question, "No", words="another plan", today=date(2026, 12, 20))
        assert "needs a yes" in make(repo, "new-migration", "MODULE=accounts")
        make(repo, "test", "ONLY=backend/tests/database.test.ts")
        make(repo, "fix")
        assert unclean(repo) == ""
    finally:  # pnpm took away the packages this answer needs no more
        git(repo, "reset", "-q", "--hard", "main")
        make(repo, "setup")


def test_organisations_that_come_later_bring_what_keeps_them_apart(installed, tmp_path):
    repo = rendered_to(tmp_path / "app", "prototype-low", todays, **FORMS["one"])
    git(repo, "init", "-q", "-b", "changed")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "Set up", "--no-verify")
    change.apply(repo / ".rekha/profile.json", "E3", "Yes", words="more shops", today=date(2026, 12, 20))
    (repo / "node_modules").symlink_to(installed / "node_modules")
    done = run(repo, "node", "backend/config/migrate.ts", "--dry", "accounts")
    assert done.returncode == 0, done.stderr
    text = json.loads(done.stdout)["text"]
    assert text.index("create function app_organisation()") < text.index('CREATE TABLE "organisations"')
    assert "grant select, insert, update, delete on all tables" in text
    # a row that is there has no organisation in scope: somebody has to say which one it is
    assert 'UPDATE "stored_files" SET "organisation_id" = null;' in text and "To write: the organisation" in text
    assert "DEFAULT app_organisation() NOT NULL" not in text


@pytest.fixture
def checked(repo, tmp_path) -> Callable[[dict[str, str]], dict[str, set[str]]]:
    """The repo with an append-only table and its two rules in force, and the checks over files written into it:
    which rules each file breaks."""
    shutil.copy(FILLED / "signed/tables.ts", repo / "backend/modules/orders/tables.ts")
    make(repo, "new-migration", "MODULE=orders")
    [migration] = (repo / "backend/migrations").glob("0002_*.sql")
    migration.write_text(migration.read_text() + "select app_append_only('signed_agreements');\n")
    for rule in ("R-APPEND", "R-NEVER-2"):
        make(repo, "rule-activate", f"RULE={rule}", "TARGET=orders.SignedAgreement", env=with_rekha(tmp_path / "bin"))

    def breaks(files: dict[str, str]) -> dict[str, set[str]]:
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        done = run(repo, "uv", "run", "python", "-P", "tools/checks/run.py", "all", *files)
        assert done.returncode in (0, 1), done.stdout + done.stderr
        found: dict[str, set[str]] = {}
        for rule, where in re.findall(r"^(R-[\w-]+) broken in ([^\s:]+)", done.stdout, re.M):
            found.setdefault(where, set()).add(rule)
        return found

    return breaks


def test_each_check_finds_its_mistakes(checked):
    """All of them at once, each in a file of its own: the check runs once."""
    found = checked({path: text for _, path, text in BROKEN.values()})
    missed = [name for name, (rule, path, _) in BROKEN.items() if rule not in found.get(path, set())]
    assert missed == []


def test_and_nothing_where_there_is_none(checked):
    found = checked(dict(FINE.values()))
    assert found == {}
