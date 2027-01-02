"""The checks an app that already existed gets (`sh .rekha/check`), written there by `rekha adopt write`: a new
violation of each rule is caught, and an old one never said."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from rekha import adopt

SETUP: dict[str, Any] = {
    "schema_version": 1, "date": "2027-02-03", "product": "Shop", "about": "sells things", "main": "trunk",
    "commands": [{"what": "tests", "run": "npm test"}], "migrations": ["db/*.sql", "api/migrations/[0-9]*.py"],
    "tests": ["**/*.test.ts", "**/test_*.py"], "merge": "person", "gaps": "ask", "data": ["payments"],
    "stage": "pilot", "ask_first": ["a change to a price"],
    "nevers": [
        {"text": "Refunds go through payments", "checks": [{"uses": "gateway.refund", "allowed": ["src/payments"]}]},
        {"text": "No refund above what was paid", "checks": [{"test": True}]},
        {"text": "Old invoices stay as they are", "checks": [{"frozen": ["invoices"]}]},
        {"text": "Prices change by my yes", "checks": [{"ask": ["src/prices.ts"]}, {"commands": ["npm run prices"]}]},
    ],
}  # fmt: skip


# A file at each place SETUP names: a place with none stops the setup.
PLACES = dict.fromkeys(
    (
        "old/x.test.ts", "old/test_x.py", "db/0000_x.sql", "api/migrations/0000_x.py", "src/payments/x.ts",
        "invoices/x.json", "src/prices.ts",
    ),
    "\n",
)  # fmt: skip


class Repo:
    def __init__(self, root: Path):
        self.root = root
        self.git("init", "-q", "-b", "trunk")

    def git(self, *args: str) -> None:
        who = ["-c", "user.name=t", "-c", "user.email=t@localhost"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", *who, *args], cwd=self.root, check=True, capture_output=True, env=env)

    def write(self, files: dict[str, str | None]) -> None:
        for path, text in files.items():
            file = self.root / path
            if text is None:
                file.unlink()
                continue
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)

    def main(self, files: dict[str, str | None]) -> None:
        """The files and the setup, on the main branch; the work goes on in a branch."""
        self.write({**PLACES, **files})
        self.git("add", "-A")
        self.git("switch", "-q", "-c", "work")
        adopt.write(self.root, SETUP)
        self.merge()

    def merge(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        self.git("branch", "-f", "trunk")

    def run(self, *args: str) -> str:
        done = subprocess.run(["sh", ".rekha/check", *args], cwd=self.root, capture_output=True, text=True, check=False)
        assert done.returncode in (0, 1), done.stderr
        assert (done.returncode == 0) == (args == ("prove",) or done.stdout.endswith("No rule broken.\n"))
        return done.stdout

    def places(self, rule: str) -> list[str]:
        """Where a rule is broken (what is only said doesn't count)."""
        return [
            line.split(" in ", 1)[1].split(": ")[0]
            for line in self.run().splitlines()
            if line.startswith(f"{rule} in ")
        ]


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


USE = "await gateway.refund(id);\n"


def test_an_old_use_is_silent_and_a_new_one_is_not(repo: Repo) -> None:
    repo.main({"src/a.ts": USE, "src/b.ts": "x();\n", "src/payments/p.ts": USE})
    assert repo.places("R-NEVER-1") == []
    repo.write({"src/a.ts": "// more\n" + USE, "src/payments/p.ts": USE + USE})
    assert repo.places("R-NEVER-1") == []
    repo.write({"src/a.ts": "// more\n" + USE + "y();\n" + "gateway.refund(other);\n", "src/b.ts": "x();\n" + USE})
    assert repo.places("R-NEVER-1") == ["src/a.ts:4", "src/b.ts:2"]


def test_an_old_use_may_be_edited_moved_and_renamed(repo: Repo) -> None:
    body = "".join(f"line{n}();\n" for n in range(20))
    repo.main({"src/a.ts": body + USE, "src/b.ts": USE + "b();\n", "src/c.ts": "c();\n"})
    repo.write({"src/a.ts": None, "src/new/a.ts": body + USE + "more();\n"})
    repo.write({"src/b.ts": "b();\n", "src/c.ts": "c();\n" + USE})
    repo.git("add", "-A")
    assert repo.places("R-NEVER-1") == []
    repo.write({"src/new/a.ts": body + "await gateway.refund(id, 'edited');\n"})
    assert repo.places("R-NEVER-1") == []


def test_a_copy_and_a_move_out_of_the_allowed_place_are_new(repo: Repo) -> None:
    repo.main({"src/payments/p.ts": "a();\n" + USE, "src/a.ts": "a();\nb();\n" + USE})
    repo.write({"src/payments/p.ts": "a();\n", "src/b.ts": USE, "src/a2.ts": "a();\nb();\n" + USE})
    assert repo.places("R-NEVER-1") == ["src/a2.ts:3", "src/b.ts:1"]


def test_a_file_git_moves_out_of_the_allowed_place_is_new_and_a_test_may_name_it(repo: Repo) -> None:
    repo.main({"src/payments/job.ts": "a();\nb();\n" + USE})
    repo.git("mv", "src/payments/job.ts", "src/job.ts")
    repo.write({"src/job.test.ts": USE})
    assert repo.places("R-NEVER-1") == ["src/job.ts:3"]
    repo.write({"docs/decisions/0002-job.md": "- The owner's words: yes, there\n\nsrc/job.ts\n"})
    assert repo.places("R-NEVER-1") == []


def test_a_name_that_is_not_utf8_stops_nothing(repo: Repo) -> None:
    repo.main({})
    with open(os.fsencode(repo.root) + b"/caf\xe9.ts", "w") as f:
        f.write(USE)
    repo.write({"docs/decisions/0002-x.md": "x"})
    (repo.root / "docs/decisions/0002-x.md").write_bytes(b"caf\xe9")
    assert "R-NEVER-1 in caf" in repo.run()


def test_on_main_itself_what_is_not_committed_counts(repo: Repo) -> None:
    repo.main({"src/a.ts": USE})
    repo.git("switch", "-q", "trunk")
    repo.write({"src/b.ts": USE})
    assert repo.places("R-NEVER-1") == ["src/b.ts:1"]


def test_a_rule_no_test_names_is_said_and_one_that_loses_its_test_fails(repo: Repo) -> None:
    repo.main({"src/a.test.ts": "it('pays', f)\n"})
    assert "R-NEVER-2 in .rekha/checks.json" in repo.run()
    repo.write({"src/a.test.ts": "it('r_never_2 pays', f)\n", "src/b.test.ts": "// R-NEVER-20\n"})
    assert repo.run() == "No rule broken.\n"
    repo.merge()
    repo.write({"src/a.test.ts": "it('pays', f)\n"})
    assert repo.run().startswith(
        "R-NEVER-2 in src/a.test.ts: the owner's rule: No refund above what was paid: the test"
    )


KEY = "AKIA" + "Q7" * 8


def test_a_new_key_is_caught_and_never_printed(repo: Repo) -> None:
    repo.main({"env": f"OLD={KEY}\n"})
    repo.write({"env": f"a=1\nOLD={KEY}\n", "docs/x.md": "AKIAIOSFODNN7EXAMPLE\n"})
    assert repo.places("R-SECRETS") == []
    new = KEY.replace("Q", "Z")
    repo.write({"env": f"a=1\nOLD={KEY}\nNEW={new}\n"})
    said = repo.run()
    assert "env:3: a key is written down: what looks like a cloud access key id" in said and new not in said
    repo.write({"docs/decisions/0002-key.md": "- The owner's words: yes, a made-up key\n\nenv\n"})
    assert repo.places("R-SECRETS") == []


@pytest.mark.parametrize(
    ("text", "caught"),
    [
        ("url = 'postgres://app:S3cr3tWord@db.shop-host.io/a'", True),
        ("url = 'postgres://app:S3cr3tWord@localhost/a'", False),
        ("url = 'postgres://app:${PASSWORD}@db.shop.io/a'", False),
        ("url = 'postgres://user:password@db.shop.io/a'", False),
        ("t = 'glpat-" + "a1" * 10 + "'", True),
        ("AWS_SECRET_ACCESS_KEY='" + "aB3/" * 10 + "'", True),
    ],
)
def test_the_shapes_of_keys(repo: Repo, text: str, caught: bool) -> None:
    repo.main({})
    repo.write({"a.py": text + "\n"})
    assert (repo.places("R-SECRETS") == ["a.py:1"]) is caught


def test_a_filled_in_env_file(repo: Repo) -> None:
    repo.main({})
    repo.write({".env": "DEBUG=1\nDB_PASSWORD=hunter22\n", ".env.example": "DB_PASSWORD=change-me\n"})
    repo.write({"web/.env.production": "VITE_NAME=shop\n"})
    assert repo.places("R-SECRETS") == [".env"]


SQL = "CREATE TABLE a (id int);\n"


def test_migrations(repo: Repo) -> None:
    repo.main({"db/1.sql": SQL, "db/2.sql": "DELETE FROM a;\n"})
    repo.write(
        {"db/3.sql": "ALTER TABLE a ADD COLUMN b text;\n", "db/4.sql": "DELETE FROM a;\n", "db/1.sql": "\n" + SQL}
    )
    alembic = "from alembic import op\n\n\ndef upgrade():\n    op.drop_table('a')\n"
    django = "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = [%s]\n"
    repo.write({"api/migrations/3_a.py": alembic, "api/migrations/4_b.py": django % "migrations.DeleteModel('A')"})
    repo.write({"api/migrations/5_c.py": django % "migrations.AddIndex('a', i)"})
    assert repo.places("R-MIGR") == ["db/1.sql"]
    assert repo.places("R-ASK") == ["api/migrations/3_a.py", "api/migrations/4_b.py", "db/4.sql"]


def test_the_way_back_of_a_migration_needs_no_yes_and_a_new_apps_first_one_is_read(repo: Repo) -> None:
    repo.main({})
    repo.write({"db/2.up.sql": SQL, "db/2.down.sql": "DROP TABLE a;\n"})
    repo.write({"api/migrations/0001_x.py": "", "db/3.sql": f"-- +goose Up\n{SQL}-- +goose Down\nDROP TABLE a;\n"})
    assert repo.places("R-ASK") == ["api/migrations/0001_x.py"]


def test_what_is_kept_and_what_waits_for_a_yes(repo: Repo) -> None:
    repo.main({"invoices/1.json": "{}", "src/prices.ts": "1\n"})
    repo.write({"invoices/1.json": "{ }", "invoices/2.json": "{}", "src/prices.ts": "2\n"})
    assert repo.places("R-NEVER-3") == ["invoices/1.json"]
    assert repo.places("R-NEVER-4") == ["src/prices.ts"]


def test_a_skipped_test_fails_and_a_deleted_one_is_said(repo: Repo) -> None:
    skipped = "it.skip('b', f)\n"
    repo.main({"a.test.ts": skipped, "b.test.ts": "it('b', f)\n", "c.test.ts": "it('R-NEVER-2', f)\n"})
    repo.write({"a.test.ts": "\n" + skipped, "b.test.ts": None})
    assert repo.run().endswith("No rule broken.\n") and repo.places("R-TESTS") == ["b.test.ts"]
    repo.write({"b.test.ts": skipped})
    assert repo.places("R-TESTS") == ["b.test.ts:1"] and "switched off" in repo.run()


def test_a_test_that_moves_takes_its_old_skip_along(repo: Repo) -> None:
    body = "".join(f"it('{n}', f)\n" for n in range(9)) + "it.skip('b', f)\n"
    repo.main({"a.test.ts": body})
    repo.write({"a.test.ts": None, "new/a.test.ts": body + "it('more', f)\n"})
    repo.git("add", "-A")
    assert "switched off" not in repo.run()


SWITCHED_OFF = {
    "a.test.ts": [
        "it.skip('a', f)", "it('a', { skip: true }, f)", "describe.only('a', f)",
        "it('a', function () { this.skip() })",
    ],
    "test_a.py": ["@pytest.mark.skip\ndef test_a(): ...", "def test_a():\n    pytest.skip('x')"],
    "a_test.go": ["func TestA(t *testing.T) {\n\tt.Skip()\n}"],
    "a_spec.rb": ["xit 'a' do\nend", "it 'a' do\n  skip 'flaky'\nend", "it 'a', skip: true do\nend"],
    "ATest.java": ["@Disabled\nvoid a() {}"],
    "a.rs": ["#[ignore]\nfn a() {}"],
}  # fmt: skip
STILL_ON = {
    "a.test.ts": [
        "test.skip(isMobile, 'why')", "it.skipIf(win)('a', f)", "const m = fit(x);", "// it.skip('a', f)",
        "context.fail();",
    ],
    "test_a.py": [
        "@pytest.mark.skipif(sys.platform == 'win32', reason='x')\ndef test_a(): ...",
        "x = pytest.importorskip('x')", "def test_a():\n    if not net:\n        pytest.skip('x')",
    ],
    "a_test.go": ["func TestA(t *testing.T) {\n\tif testing.Short() {\n\t\tt.Skip()\n\t}\n}"],
    "a_spec.rb": ["skip_before_action :login", "it 'a' do\n  skip 'x' if windows?\nend"],
}  # fmt: skip


@pytest.mark.parametrize(("cases", "off"), [(SWITCHED_OFF, True), (STILL_ON, False)])
def test_a_switched_off_test_in_each_language(monkeypatch: pytest.MonkeyPatch, cases: dict, off: bool) -> None:
    marks = loaded(monkeypatch, "test_integrity").marks
    assert [(p, t) for p, texts in cases.items() for t in texts if bool(marks(p, t)) is not off] == []


def test_a_skip_that_is_an_old_one_from_a_split_file_or_has_a_yes(repo: Repo) -> None:
    repo.main({"a.test.ts": "it('a', f)\nit.skip('b', f)\n"})
    repo.write({"a.test.ts": "it('a', f)\n", "b.test.ts": "it.skip('b', f)\n"})
    assert repo.places("R-TESTS") == []
    repo.write({"c.test.ts": "it.skip('c', f)\n"})
    assert repo.places("R-TESTS") == ["c.test.ts:1"]
    repo.write({"docs/decisions/0002-c.md": "- The owner's words: later\n\nc.test.ts\n"})
    assert repo.places("R-TESTS") == []


def test_without_the_main_branch_nothing_passes_quietly(repo: Repo) -> None:
    repo.main({})
    repo.git("branch", "-D", "trunk")
    done = subprocess.run(["sh", ".rekha/check"], cwd=repo.root, capture_output=True, text=True, check=False)
    assert done.returncode == 2 and "Fix: git fetch origin trunk" in done.stderr


def test_every_check_catches_its_own_example(repo: Repo) -> None:
    repo.main({"src/a.ts": USE})
    said = repo.run("prove")
    assert said.startswith("Each check caught its example: ") and said.count("R-NEVER-") == 4


def loaded(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    for folder in (*adopt.SHARED_FROM, adopt.HERE / "checks"):
        monkeypatch.syspath_prepend(str(folder))
    before = set(sys.modules)
    spec = importlib.util.spec_from_file_location(f"adopt_{name}", adopt.HERE / f"checks/{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for other in set(sys.modules) - before:  # the repos' own checks have modules of the same names
        del sys.modules[other]
    return module


def test_the_kinds_of_key_are_the_readiness_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    from rekha.readiness import checks

    module = loaded(monkeypatch, "secret_scan")
    assert [(k, p.pattern) for k, p in module.SECRETS] == [(k, p.pattern) for k, p in checks.SECRETS]


def test_the_plan_knows_which_tests_the_check_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    assert set(loaded(monkeypatch, "test_integrity").KINDS) == adopt.READ_TESTS


def test_a_folder_named_in_brackets_and_a_class() -> None:
    from rekha.nevers import _load

    matches = _load(adopt.HERE / "checks/checklib.py").matches
    assert matches("app/[slug]/page.tsx", ["app/[slug]/**"]) and matches("a/0001.py", ["a/[0-9]*.py"])
    assert not matches("a/x.py", ["a/[0-9]*.py"]) and matches("a/[...all]/x.ts", ["a/[...all]/x.ts"])


LOG = "docs/log.md"
TABLE = '# Log\n\n| N | The owner said | Built |\n|---|---|---|\n| N1 | "yes" | `db/0001_a.sql` |\n'


def _with_a_log(repo: Repo) -> None:
    repo.main({LOG: TABLE, "docs/other.md": "x\n"})
    repo.git("switch", "-q", "-C", "work")
    adopt.write(repo.root, {**SETUP, "decisions": {"in": LOG, "who": "owner"}, "operations": ["keep_rows"]})
    repo.merge()
    repo.write({"db/0002_b.sql": "DROP TABLE a;\n"})
    assert repo.places("R-ASK") == ["db/0002_b.sql"] and f"down in {LOG} as the app does" in repo.run()


@pytest.mark.parametrize(
    ("added", "counts"),
    [
        ('| N2 | "drop it" | `db/0002_b.sql` |\n', True),
        ("| N2 | “drop it” | `db/0002_b.sql` |\n", True),
        ("| N2 | the owner agreed | `db/0002_b.sql` |\n", False),
        ('| N2 | "drop it" | another |\n| N3 | | `db/0002_b.sql` |\n', False),
        ('| N2 | "drop it" | `old_db/0002_b.sql.bak` |\n', False),
        ('\n## N2\n\nThe owner:\n> "drop\n> it"\n\n### Built\n\nFile: db/0002\\_b.sql.\n', True),
        ('\n## N2\n\nThe owner: "drop it"\n\n## N3\n\nFile: db/0002_b.sql\n', False),
        ('\n## Jan\n\n### N2\n\nowner: "drop it"\n\n### N3\n\nowner: "no"\nFile: db/0002_b.sql\n', True),
        ('\n## Jan\n\n### N2\n\nowner: "drop"\ndb/0002_b.sql\n\n### N3\n\nowner: "blue"\nsrc/b.ts\n', True),
        ('\n## N2\n\nNot asked: the "status" column goes, db/0002_b.sql\n', False),
        ('\n- 2 Jan: the owner said "blue". src/b.ts\n- 2 Jan: old rows go, my pick. db/0002_b.sql\n', False),
        ("\n- 2 Jan: the owner said 'drop\n  it' of db/0002_b.sql\n- 2 Jan: more\n", True),
    ],
)
def test_a_yes_in_the_apps_own_log_counts(repo: Repo, added: str, counts: bool) -> None:
    _with_a_log(repo)
    repo.write({LOG: TABLE + added})
    assert repo.places("R-ASK") == ([] if counts else ["db/0002_b.sql"])


def test_an_old_row_of_the_log_is_no_new_yes(repo: Repo) -> None:
    _with_a_log(repo)
    repo.write({LOG: TABLE.replace("0001_a.sql`", "0001_a.sql`, `db/0002_b.sql`")})
    assert repo.places("R-ASK") == ["db/0002_b.sql"]
    repo.write({LOG: TABLE, "docs/other.md": 'owner: "yes" db/0002_b.sql\n'})
    assert repo.places("R-ASK") == ["db/0002_b.sql"]
    repo.write({"docs/decisions/0009-drop.md": '- The owner\'s words: "yes"\n\ndb/0002_b.sql\n'})
    assert repo.places("R-ASK") == []


def test_a_page_laid_out_again_and_an_entry_that_moves_are_no_new_yes(repo: Repo) -> None:
    old = '\n- 1 Jan: the owner said "drop it, all of it": db/0002_b.sql\n'
    repo.main({"docs/log/2026.md": TABLE.replace("0001_a", "0002_b") + old, "docs/log/x.md": "# X\n"})
    repo.git("switch", "-q", "-C", "work")
    adopt.write(repo.root, {**SETUP, "decisions": {"in": "docs/log", "who": "owner"}})
    repo.merge()
    text = (repo.root / "docs/log/2026.md").read_text()
    repo.write({"db/0002_b.sql": "DROP TABLE a;\n"})
    for changed in (
        {"docs/log/2026.md": text.replace("| N1 |", "|  N1  |").replace("it, all", "it,\n  all")},
        {"docs/log/2026.md": text.replace("all of it", "all of that")},
        {"docs/log/2026.md": "# Now\n", "docs/log/old.md": text},
    ):
        repo.write(dict(changed))
        assert repo.places("R-ASK") == ["db/0002_b.sql"], changed
    repo.write({"docs/log/0009-drop.md": '# Drop it\n\n## Context\n\ndb/0002_b.sql\n\n## Decision\n\nOwner: "yes"\n'})
    assert repo.places("R-ASK") == []


def test_a_django_migration_with_sql_or_an_operation_the_owner_knows(repo: Repo) -> None:
    _with_a_log(repo)
    head = (
        "from django.db import migrations\nfrom shop.ops import keep_rows\n\n\nclass Migration(migrations.Migration):\n"
    )
    path = "api/migrations/0002_keep.py"
    repo.write(
        {"db/0002_b.sql": None, path: head + "    operations = [keep_rows('a'), migrations.RunSQL('SELECT 1')]\n"}
    )
    assert repo.places("R-ASK") == []
    more = "\n\ndef upgrade(apps, schema_editor): ...\n"  # a name of Alembic's, and no Alembic migration
    repo.write({path: head + "    operations = [keep_rows('a'), migrations.RunSQL('DELETE FROM a')]\n" + more})
    assert repo.places("R-ASK") == [path]


OPS = '''"""The app's own operations."""
from django.db import migrations

_FN = """
CREATE OR REPLACE FUNCTION block_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'kept'; END; $$;
"""


def _on(table):
    return f"CREATE TRIGGER keep BEFORE DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION block_delete();"


def keep_rows(table):
    """No row of it goes."""
    return migrations.RunSQL(_FN + _on(table), migrations.RunSQL.noop)


def other():
    return 1
'''


def _with_operations(repo: Repo, text: str = OPS) -> None:
    repo.main({"shop/db.py": text, "api/migrations/0001_a.py": "x = 1\n"})
    repo.git("switch", "-q", "-C", "work")
    adopt.write(repo.root, {**SETUP, "operations": ["keep_rows"]})
    repo.merge()


def test_the_function_behind_a_known_operation_made_anew_asks(repo: Repo) -> None:
    _with_operations(repo)
    path = "api/migrations/0002_b.py"
    head = "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = "
    sql = OPS.split('"""')[3]
    for text, asks in ((sql.replace("RAISE EXCEPTION 'kept'", "RETURN OLD"), True), (sql, False)):
        repo.write({path: f'{head}[migrations.RunSQL("""{text}""")]\n'})
        assert repo.places("R-ASK") == ([path] if asks else []), text


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("RAISE EXCEPTION 'kept'", "RETURN OLD"),
        ("BEFORE DELETE", "AFTER DELETE"),
        ("_FN + _on(table)", "_FN"),
        ("def keep_rows", "def keep_all_rows"),
        ("def other", "_FN = 'SELECT 1'\n\n\ndef other"),
        ("def other", "def _on(table):\n    return ''\n\n\ndef other"),
        ("def other():", "def other(:"),
    ],
)
def test_a_known_operation_that_does_something_else_asks(repo: Repo, old: str, new: str) -> None:
    _with_operations(repo)
    repo.write({"shop/db.py": OPS.replace(old, new)})
    assert repo.places("R-ASK") == ["shop/db.py"] and "`keep_rows` does something else now" in repo.run()
    repo.write({"docs/decisions/0009-ops.md": '- The owner\'s words: "yes"\n\nshop/db.py\n'})
    assert repo.places("R-ASK") == []


def test_a_migration_that_uses_a_known_operation_asks_nothing(repo: Repo) -> None:
    _with_operations(repo)
    path = "api/migrations/0002_b.py"
    use = "\n\n\nclass Migration(migrations.Migration):\n    operations = [keep_rows('a')]\n"
    head = "from django.db import migrations\n"
    repo.write({path: f"{head}from shop.db import keep_rows{use}", "shop/api.py": "from shop.db import keep_rows\n"})
    assert repo.places("R-ASK") == []
    repo.write({path: f"{head}from shop.db import other as keep_rows{use}"})
    assert repo.places("R-ASK") == [path]
    own = OPS.split("import migrations\n")[1].replace("RAISE EXCEPTION 'kept'", "RETURN OLD")
    repo.write({path: f"{head}{own}{use}"})
    assert repo.places("R-ASK") == [path]


def test_a_change_cant_vouch_for_a_step_of_its_own(repo: Repo) -> None:
    _with_operations(repo)
    step = "\n\ndef backfill():\n    return migrations.RunSQL('DELETE FROM a')\n"
    path = "api/migrations/0002_b.py"
    repo.write(
        {
            "shop/db.py": OPS + step,
            path: "from django.db import migrations\nfrom shop.db import backfill\n\n\n"
            "class Migration(migrations.Migration):\n    operations = [backfill()]\n",
        }
    )
    adopt.write(repo.root, {**SETUP, "operations": ["keep_rows", "backfill"]})
    assert repo.places("R-ASK") == [path]


ITS_OWN = "CREATE FUNCTION may_go() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN OLD; END; $$; "


@pytest.mark.parametrize(
    ("sql", "asks"),
    [
        ("CREATE OR REPLACE TRIGGER a_keep BEFORE DELETE ON a FOR EACH ROW {when}{runs}", True),
        ("DROP TRIGGER a_keep ON a; CREATE TRIGGER a_keep BEFORE DELETE ON a FOR EACH ROW {when}{runs}", True),
        ("DROP TRIGGER IF EXISTS a_keep ON a; CREATE TRIGGER a_keep BEFORE TRUNCATE ON a {runs}", True),
        (ITS_OWN + "CREATE OR REPLACE TRIGGER a_keep BEFORE DELETE ON a EXECUTE FUNCTION may_go();", True),
        (ITS_OWN + "DROP TRIGGER IF EXISTS a_keep ON a; CREATE TRIGGER a_keep BEFORE DELETE ON a {runs}", True),
        (ITS_OWN + "CREATE OR REPLACE TRIGGER a_at BEFORE UPDATE ON a EXECUTE FUNCTION may_go();", False),
        ("CREATE TRIGGER b_keep BEFORE DELETE ON b FOR EACH ROW {runs}", False),
        ("DROP TRIGGER IF EXISTS b_at ON b; CREATE TRIGGER b_at BEFORE UPDATE ON b EXECUTE FUNCTION stamp();", False),
    ],
)
def test_a_known_operations_trigger_made_again_asks(repo: Repo, sql: str, asks: bool) -> None:
    _with_operations(repo, OPS.replace("TRIGGER keep", 'TRIGGER \\"{table}_keep\\"'))
    path = "api/migrations/0002_b.py"
    sql = sql.format(when="WHEN (OLD.state <> 'draft') ", runs="EXECUTE FUNCTION block_delete();")
    head = "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = "
    repo.write({path: f'{head}[migrations.RunSQL("""{sql}""")]\n'})
    assert repo.places("R-ASK") == ([path] if asks else [])


def test_another_operation_under_a_known_name_asks(repo: Repo) -> None:
    _with_operations(repo)
    repo.write({"shop/loose.py": OPS.replace("RAISE EXCEPTION 'kept'", "RETURN OLD")})
    assert repo.places("R-ASK") == ["shop/loose.py"]


def test_a_change_beside_a_known_operation_asks_nothing(repo: Repo) -> None:
    _with_operations(repo)
    for changed in (
        {"shop/db.py": OPS.replace("return 1", "return 2").replace("No row of it goes.", "Rows stay.") + "# more\n"},
        {"shop/db.py": None, "shop/kept/ops.py": OPS},
        {"shop/db.py": "from shop.kept.ops import keep_rows\n\nX = 1\n", "shop/flags.py": "keep_rows = True\n"},
        {"shop/db.py": OPS.replace("import migrations", "import connection, migrations") + "\n\nC = connection\n"},
        {"shop/db.py": OPS, "shop/kept/ops.py": None, "tests/test_ops.py": "def keep_rows(a): ...\n"},
        {"shop/x.py": "def keep(rows):\n    return rows\n"},
    ):
        repo.write(dict(changed))
        assert repo.places("R-ASK") == [], changed


def test_a_triggers_function_made_anew_asks_in_any_language(repo: Repo) -> None:
    keep = "CREATE OR REPLACE FUNCTION keep() RETURNS trigger AS $$ BEGIN RETURN OLD; END $$ LANGUAGE plpgsql"
    other = keep.replace("keep()", "stamp(x numeric(3, 2)) ")
    setup = {**SETUP, "migrations": ["db/*.sql", "ts/*/up.ts", "alembic/*.py"]}
    alembic = 'from alembic import op\n\n\ndef upgrade():\n    op.execute("""{}""")\n'
    places = {"ts/01/up.ts": f"exports.up = (k) => k.raw(`{keep}`);\n", "alembic/b_x.py": alembic.format(keep)}
    repo.main({"db/0001_a.sql": f"{keep};\n", **places})
    repo.git("switch", "-q", "-C", "work")
    adopt.write(repo.root, setup)
    repo.merge()
    new = {"db/0002_b.sql": "{};\n", "ts/02/up.ts": "exports.up = (k) => k.raw(`{}`);\n", "alembic/a_y.py": alembic}
    repo.write({path: text.replace("{}", other) for path, text in new.items()})
    assert repo.places("R-ASK") == []
    repo.write({path: text.replace("{}", keep.replace("OLD", "NULL")) for path, text in new.items()})
    assert repo.places("R-ASK") == sorted(new)
