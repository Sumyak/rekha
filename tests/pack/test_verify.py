"""`tools/verify.py --evidence` (plan 08 T10, R050): the runner `make plan-resume` asks whether a plan's claimed
tests pass. It runs exactly the pytest ids it is given, with the unit step's database and settings, and reports
each as passed, failed or not found: a test that wasn't collected, wasn't run or was skipped is never a pass, and
pytest's "no tests were collected" (exit 5, a pass for the unit step) is a failure here."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.pack.conftest import TEMPLATES, compose_down, load_tool, make_setup, run, sample_folder_name

TESTS = "backend/modules/orders/tests/test_cancel.py"
TEST_FILE = """\
import json
import os
from pathlib import Path

import pytest


def test_passes():
    Path("ran.txt").open("a").write("test_passes\\n")


def test_fails():
    Path("ran.txt").open("a").write("test_fails\\n")
    assert False


def test_db_name():
    Path("db.json").write_text(json.dumps(os.environ.get("APP_DB_NAME")))


@pytest.mark.skip(reason="not yet")
def test_skipped():
    pass


@pytest.mark.xfail(reason="known")
def test_xfail():
    assert False


@pytest.mark.slow
def test_slow():
    pass


@pytest.mark.parametrize("n", [1, 2])
def test_both(n):
    pass


@pytest.mark.parametrize("n", [1, 2])
def test_one_of_two(n):
    assert n == 1


class TestCancel:
    def test_method(self):
        pass
"""
SETUP = """\
import sys
from pathlib import Path
Path("setup-called.txt").write_text(" ".join(sys.argv[1:]))
raise SystemExit(0)
"""


def unit_step(db: bool) -> str:
    run_ = json.dumps([sys.executable, "-m", "pytest", "-q", "-m", "not slow"])
    return (
        f'[[step]]\nid = "unit-py"\ngroup = "unit"\nrun = {run_}\nlevels = ["fast", "verify", "full"]\n'
        f'paths = ["backend/**"]\nscope = "modules"\ndb = {"true" if db else "false"}\nshard = true\n'
        "ok_codes = [0, 5]\n"
    )


def repo_with_tests(tmp: Path, *, db: bool = True) -> Path:
    tmp.mkdir(parents=True)
    (tmp / "tools").mkdir()
    for name in ("verify.py", "worktree_env.py"):
        shutil.copy(TEMPLATES / "tools" / name, tmp / "tools" / name)
    (tmp / "tools/verify_steps.toml").write_text(unit_step(db))
    (tmp / "tools/setup.py").write_text(SETUP)
    (tmp / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = ["backend"]\ntestpaths = ["backend"]\n'
        'addopts = "-p no:cacheprovider --strict-markers"\nmarkers = ["slow: slow tests"]\n'
    )
    path = tmp / TESTS
    path.parent.mkdir(parents=True)
    path.write_text(TEST_FILE)
    (tmp / "backend/modules/orders/tests/test_empty.py").write_text("# no tests yet\n")
    return tmp


def evidence(root: Path, *ids: str) -> tuple[int, dict[str, str], str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_")}
    done = subprocess.run(
        [sys.executable, "tools/verify.py", "--evidence", *ids],
        cwd=root,
        text=True,
        capture_output=True,
        env=env,
        timeout=120,
    )
    found = dict(
        (m.group(2), m.group(1)) for m in re.finditer(r"^(passed|failed|not found) +(\S+)$", done.stdout, re.M)
    )
    return done.returncode, found, done.stdout + done.stderr


def test_evidence_mode_runs_exactly_the_ids_with_the_unit_steps_database(tmp_path):
    root = repo_with_tests(tmp_path / "shop")
    code, found, out = evidence(root, f"{TESTS}::test_passes", f"{TESTS}::test_db_name", f"{TESTS}::test_slow")
    assert code == 0, out
    assert found == {
        f"{TESTS}::test_passes": "passed",
        f"{TESTS}::test_db_name": "passed",
        f"{TESTS}::test_slow": "passed",  # exactly the ids: the unit step's `-m "not slow"` doesn't hide one
    }
    assert (root / "ran.txt").read_text() == "test_passes\n"  # test_fails, in the same file, never ran
    assert (root / "setup-called.txt").read_text() == "--db-only"  # the unit step's database is started
    # and its name is the one the unit step uses for this worktree
    expected = load_tool("tools/worktree_env.py").current(root.name)["APP_DB_NAME"]
    assert json.loads((root / "db.json").read_text()) == expected
    assert not list(root.rglob("*.xml"))  # the JUnit file is written to a temporary folder


def test_a_failing_evidence_test_is_failed(tmp_path):
    root = repo_with_tests(tmp_path / "shop", db=False)
    code, found, out = evidence(root, f"{TESTS}::test_passes", f"{TESTS}::test_fails")
    assert code == 1 and found == {f"{TESTS}::test_passes": "passed", f"{TESTS}::test_fails": "failed"}, out
    assert "test_fails" in out.split("failed", 1)[1]  # pytest's own words, so the agent sees why
    assert not (root / "setup-called.txt").exists()  # a unit step without a database starts none


def test_zero_collected_never_counts_as_evidence(tmp_path):
    root = repo_with_tests(tmp_path / "shop", db=False)
    empty = "backend/modules/orders/tests/test_empty.py"
    code, found, out = evidence(root, empty)  # pytest exits 5 here: the unit step would call it a pass
    assert code == 1 and found == {empty: "not found"}, out


def test_a_skipped_or_uncollected_evidence_test_is_not_found(tmp_path):
    root = repo_with_tests(tmp_path / "shop", db=False)
    ids = {
        f"{TESTS}::test_skipped": "not found",
        f"{TESTS}::test_xfail": "not found",
        f"{TESTS}::test_gone": "not found",  # pytest stops the whole run for this one: the rest still count
        "backend/modules/orders/tests/test_gone.py::test_x": "not found",
        f"{TESTS}::test_passes": "passed",
        f"{TESTS}::TestCancel::test_method": "passed",
        f"{TESTS}::test_both": "passed",
        f"{TESTS}::test_both[2]": "passed",
        f"{TESTS}::test_one_of_two": "failed",
        f"{TESTS}::test_one_of_two[1]": "passed",
    }
    code, found, out = evidence(root, *ids)
    assert code == 1 and found == ids, out


def test_evidence_takes_ids_only_and_needs_some(tmp_path):
    root = repo_with_tests(tmp_path / "shop", db=False)
    done = subprocess.run([sys.executable, "tools/verify.py", "--evidence"], cwd=root, text=True, capture_output=True)
    assert done.returncode == 2 and "test id" in done.stderr
    done = subprocess.run(
        [sys.executable, "tools/verify.py", "--fast", "--evidence", f"{TESTS}::test_passes"],
        cwd=root,
        text=True,
        capture_output=True,
    )
    assert done.returncode == 2
    assert not (root / ".rekha/logs/verify.jsonl").exists()  # evidence isn't a verify run: nothing is logged


def only(root: Path, *paths: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "APP_DB_NAME"}
    argv = [sys.executable, "tools/verify.py", "--tests", *paths]
    return subprocess.run(argv, cwd=root, env=env, text=True, capture_output=True, timeout=120)


def test_only_the_tests_that_are_named_run(tmp_path):
    """`make test ONLY=...`: what the page asks for while building, "only the tests of what you touch"."""
    root = repo_with_tests(tmp_path / "shop")
    done = only(root, f"{TESTS}::test_passes", f"{TESTS}::test_db_name")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (root / "ran.txt").read_text() == "test_passes\n"
    assert json.loads((root / "db.json").read_text())  # with the unit step's database
    assert only(root, f"{TESTS}::test_slow").returncode == 0  # named by its id, so it runs
    whole = only(root, "backend/modules/orders")
    assert whole.returncode == 1 and "2 failed" in whole.stdout and "1 deselected" in whole.stdout  # not the slow one


def test_only_the_tests_that_are_named_needs_tests_that_exist(tmp_path):
    root = repo_with_tests(tmp_path / "shop")
    (root / "docs").mkdir(exist_ok=True)
    for paths, words in (
        ([f"{TESTS}::test_nothing_of_that_name"], ""),
        (["backend/modules/nope"], "there is no backend/modules/nope. Fix:"),
        (["docs"], "docs holds no unit tests. Fix:"),
        ([TESTS, "--fast"], "Fix: drop the other options"),
    ):
        done = only(root, *paths)
        assert done.returncode != 0 and words in done.stderr, (paths, done.stdout + done.stderr)
    assert not (root / "ran.txt").exists()


@pytest.mark.sample
def test_resume_lists_a_passing_item_whose_test_now_fails_and_exits_1(rendered, tmp_path):
    """The whole path in a rendered repo, with its real database: a plan claims a test passes; resume runs it
    through `tools/verify.py --evidence` and says verified; the test breaks; resume says failed and exits 1."""
    repo = tmp_path / sample_folder_name("plan-resume")
    shutil.copytree(
        rendered("min-low"), repo, ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules", "dist")
    )
    module = next(p.name for p in sorted((repo / "backend/modules").iterdir()) if (p / "api.py").exists()
                  and p.name not in ("core", "accounts"))  # fmt: skip
    test = f"backend/modules/{module}/tests/test_plan_evidence.py"
    try:
        make_setup(repo)
        (repo / test).parent.mkdir(parents=True, exist_ok=True)
        (repo / test).write_text(
            "import pytest\nfrom django.db import connection\n\n\n@pytest.mark.django_db\n"
            "def test_a_user_is_saved():\n    with connection.cursor() as cursor:\n"
            "        cursor.execute('select 1')\n        assert cursor.fetchone()[0] == 1\n"
        )
        done = run(repo, "make", "--no-print-directory", "plan", "NAME=evidence", f"MODULES={module}")
        assert done.returncode == 0, done.stdout + done.stderr
        plan = repo / "docs/plans/active/evidence.md"
        text = plan.read_text()
        text = re.sub(r"\(to write[^)]*\)", "Written", text)
        text = re.sub(r"^\| A1 \|.*$", f"| A1 | A user is saved | passing | test: {test}::test_a_user_is_saved |",
                      text, flags=re.M)  # fmt: skip
        text = re.sub(r"^\| 1 \|.*$", "| 1 | Users | A1 | merged | 1 |", text, flags=re.M)
        plan.write_text(text)
        done = run(repo, "make", "--no-print-directory", "plan-resume", "NAME=evidence")
        assert done.returncode == 0, done.stdout + done.stderr
        assert "Verified automatically: A1" in done.stdout
        (repo / test).write_text((repo / test).read_text().replace("== 1", "== 2"))
        done = run(repo, "make", "--no-print-directory", "plan-resume", "NAME=evidence")
        assert done.returncode != 0, done.stdout + done.stderr
        assert "Failed: A1 (test_a_user_is_saved: failed)" in done.stdout and "claimed passing" in done.stdout
        assert "Verified automatically: none" in done.stdout
    finally:
        compose_down(repo)
