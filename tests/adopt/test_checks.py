"""The checks an app that already existed gets (`sh .rekha/check`), written there by `rekha adopt write`: a new
violation of each rule is caught, and an old one never said."""

from __future__ import annotations

import importlib.util
import os
import subprocess
from pathlib import Path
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
        self.write(files)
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
    assert repo.places("R-TESTS") == ["b.test.ts"] and "switched off" in repo.run()


def test_a_test_that_moves_takes_its_old_skip_along(repo: Repo) -> None:
    body = "".join(f"it('{n}', f)\n" for n in range(9)) + "it.skip('b', f)\n"
    repo.main({"a.test.ts": body})
    repo.write({"a.test.ts": None, "new/a.test.ts": body + "it('more', f)\n"})
    repo.git("add", "-A")
    assert "switched off" not in repo.run()


def test_without_the_main_branch_nothing_passes_quietly(repo: Repo) -> None:
    repo.main({})
    repo.git("branch", "-D", "trunk")
    done = subprocess.run(["sh", ".rekha/check"], cwd=repo.root, capture_output=True, text=True, check=False)
    assert done.returncode == 2 and "Fix: git fetch origin trunk" in done.stderr


def test_every_check_catches_its_own_example(repo: Repo) -> None:
    repo.main({"src/a.ts": USE})
    said = repo.run("prove")
    assert said.startswith("Each check caught its example: ") and said.count("R-NEVER-") == 4


def test_the_kinds_of_key_are_the_readiness_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    from rekha.readiness import checks

    for folder in (adopt.HERE / "checks", *adopt.SHARED_FROM):
        monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location("adopt_secret_scan", adopt.HERE / "checks/secret_scan.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert [(k, p.pattern) for k, p in module.SECRETS] == [(k, p.pattern) for k, p in checks.SECRETS]
