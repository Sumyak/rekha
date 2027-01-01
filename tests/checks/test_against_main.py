"""The rules about a change, compared with `main` (R-TESTS, R-GEN, R-MIGR, R-ASK): what the old hooks refused while an
agent worked is refused here, on the finished change, whoever made it and with whatever tool."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from tests.checks.helpers import copy_of, run_checks

MIGRATIONS = "backend/modules/accounts/migrations"
REMOVES = """from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]
    operations = [migrations.RemoveField(model_name="user", name="role")]
"""
NEW = f"{MIGRATIONS}/0099_remove_role.py"
YES = f"""# 0002 · Remove the role
- Date: 2026-12-26
- Modules: accounts
- The owner's words: "yes, remove it"
- What changed: {NEW} removes the column
"""


def git(repo: Path, *args: str) -> None:
    who = ("-c", "user.name=a", "-c", "user.email=a@example.test", "-c", "commit.gpgsign=false")
    subprocess.run(["git", *who, *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(rendered, tmp_path) -> Path:
    """A rendered repo on `main`, and a branch from it."""
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/tests/test_kept.py").write_text("def test_kept():\n    assert True\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "switch", "-qc", "work")
    return repo


def test_a_new_skip_fails_committed_or_not(repo):
    test = repo / "backend/tests/test_kept.py"
    test.write_text("import pytest\n\n\n@pytest.mark.skip\n" + test.read_text())
    done = run_checks(repo, "test-integrity")
    assert done.returncode == 1 and "R-TESTS broken in backend/tests/test_kept.py" in done.stdout, done.stdout
    git(repo, "commit", "-qam", "skip it")
    assert run_checks(repo, "test-integrity").returncode == 1


def test_a_typescript_test_that_skips_itself_counts(repo):
    (repo / "frontend/src/kept.test.ts").write_text(
        'test("x", { skip: true }, () => {});\n'
        "it('x', { timeout: 5, todo: true }, () => {});\n"
        'test("x", ({ skip }) => {\n  skip();\n});\n'
        'test("x", (ctx) => ctx.skip());\n'
        # and these are no skips
        'test("skip: a page", () => {\n  const page = { skip: 10, only: 1 };\n});\n'
        'test("x", { timeout: 5 }, () => {});\nconst options = { skip: 10 };\nreader.skip(2);\n'
    )
    done = run_checks(repo, "test-integrity")
    assert done.returncode == 1 and "(4 more than on main)" in done.stdout, done.stdout


def test_a_test_file_that_moves_takes_its_old_skip_along(repo):
    old = repo / "backend/tests/test_kept.py"
    text = "import pytest\n\n\n@pytest.mark.skip\ndef test_kept():\n    assert True\n"
    old.write_text(text)
    git(repo, "commit", "-qam", "skipped on main")
    git(repo, "branch", "-f", "main")
    old.rename(repo / "backend/tests/test_moved.py")
    done = run_checks(repo, "test-integrity")
    assert done.returncode == 0 and "marker" not in done.stdout, done.stdout


def test_a_deleted_test_file_is_named_and_does_not_fail(repo):
    """What it tested may be gone: a failure here could never be put right."""
    (repo / "backend/tests/test_kept.py").unlink()
    done = run_checks(repo, "test-integrity")
    assert done.returncode == 0 and "Worth fixing, and not a failure" in done.stdout, done.stdout + done.stderr
    assert "R-TESTS broken in backend/tests/test_kept.py: a test file is deleted" in done.stdout


def listed(repo: Path, path: str, entry: dict[str, str] | None) -> None:
    """Writes what the manifest says of a file: as a render would leave it, or nothing."""
    manifest = repo / ".rekha/manifest.json"
    data = json.loads(manifest.read_text())
    data["files"].pop(path, None)
    if entry:
        data["files"][path] = entry
    manifest.write_text(json.dumps(data))


def test_a_rule_test_rekha_writes_with_a_changed_answer_may_wait_with_a_skip(repo):
    text = "import pytest\n\n\n@pytest.mark.skip\ndef test_later():\n    assert True\n"
    entry = {"kind": "owned", "sha256": hashlib.sha256(text.encode()).hexdigest()}
    rule, other = "backend/tests/rules/test_waits.py", "backend/modules/orders/tests/test_waits.py"

    def passes() -> bool:
        return run_checks(repo, "test-integrity").returncode == 0

    (repo / rule).write_text(text)
    assert not passes()
    listed(repo, rule, entry)
    assert not passes()  # the manifest alone says nothing: anybody can write in it
    profile = repo / ".rekha/profile.json"
    data = json.loads(profile.read_text())
    data["answers"]["A1"] = "Something else."
    profile.write_text(json.dumps(data))
    assert passes()
    (repo / rule).write_text(text + "\n\ndef test_more():\n    assert True\n")
    assert not passes()
    (repo / rule).unlink()
    (repo / other).parent.mkdir(parents=True, exist_ok=True)
    (repo / other).write_text(text)
    listed(repo, other, entry)
    assert not passes()


def test_a_migration_on_main_never_changes(repo):
    old = next((repo / MIGRATIONS).glob("0001_*.py"))
    old.write_text(old.read_text() + "# a later thought\n")
    done = run_checks(repo, "immutable-path")
    assert done.returncode == 1 and f"R-MIGR broken in {MIGRATIONS}/{old.name}" in done.stdout, done.stdout


def test_a_migration_that_removes_data_waits_for_a_decision_that_names_it(repo):
    (repo / NEW).write_text(REMOVES)
    done = run_checks(repo, "ask-gate")
    assert done.returncode == 1 and f"R-ASK broken in {NEW}" in done.stdout, done.stdout + done.stderr
    assert (
        "`RemoveField` can change or delete stored data, line 6" in done.stdout and "Fix: ask the owner" in done.stdout
    )
    decision = repo / "docs/decisions/0002-remove-role.md"
    decision.write_text(YES.replace(NEW, "a column"))
    assert run_checks(repo, "ask-gate").returncode == 1  # a yes that doesn't say to what
    decision.write_text(YES)
    done = run_checks(repo, "ask-gate")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_yes_already_on_main_does_not_cover_a_later_change(repo):
    git(repo, "switch", "-q", "main")
    (repo / "docs/decisions/0002-remove-role.md").write_text(YES)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "an older yes")
    git(repo, "switch", "-qc", "later")
    (repo / NEW).write_text(REMOVES)
    assert run_checks(repo, "ask-gate").returncode == 1


def test_a_change_that_touches_none_of_this_passes(repo):
    (repo / "docs/product.md").write_text((repo / "docs/product.md").read_text() + "\nMore.\n")
    for capability in ("test-integrity", "immutable-path", "generated-path", "ask-gate"):
        done = run_checks(repo, capability)
        assert done.returncode == 0, (capability, done.stdout, done.stderr)
