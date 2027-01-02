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
        'ok_codes = [0, 5]\ntests = ["backend"]\n'
    )


def repo_with_tests(tmp: Path, *, db: bool = True) -> Path:
    tmp.mkdir(parents=True)
    (tmp / "tools").mkdir()
    for name in ("verify.py", "worktree_env.py", "stack.py", "stack.toml"):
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


E2E_STEP = """
[[step]]
id = "unit-ts"
run = ["pnpm", "exec", "vitest", "run"]
levels = ["fast"]
paths = ["frontend/**"]
cwd = "frontend"
tests = ["frontend/src"]
runner = "vitest"

[[step]]
id = "e2e"
run = ["pnpm", "exec", "playwright", "test"]
levels = ["full"]
paths = ["frontend/**"]
cwd = "frontend"
alone = true
tests = ["frontend/e2e"]
last = "frontend/e2e/rules/"
runner = "playwright"
"""


def test_a_browser_test_that_is_named_runs_in_the_browser_and_alone(tmp_path):
    """Two trial agents asked for one browser test. vitest found none, and Playwright, which reads a name as a pattern
    for the whole path, ran all 148, since `shop` was in the folder's name too."""
    root = repo_with_tests(tmp_path / "shop")
    with (root / "tools/verify_steps.toml").open("a") as steps:
        steps.write(E2E_STEP)
    for name in ("shop.spec.ts", "orders.spec.ts", "rules/roles.spec.ts"):
        (root / "frontend/e2e" / name).parent.mkdir(parents=True, exist_ok=True)
        (root / "frontend/e2e" / name).write_text("")
    (root / "frontend/src").mkdir()
    (root / "frontend/src/shop.test.ts").write_text("")
    fakes = tmp_path / "bin"
    fakes.mkdir()
    (fakes / "pnpm").write_text(
        f"#!{sys.executable}\nimport json, sys\n"
        f"print(json.dumps(sys.argv[1:]), file=open({str(tmp_path / 'argv')!r}, 'a'))\n"
    )
    (fakes / "pnpm").chmod(0o755)

    def asked_all(*names: str) -> list[list[str]]:
        (tmp_path / "argv").unlink(missing_ok=True)
        env = {**os.environ, "PATH": f"{fakes}{os.pathsep}{os.environ['PATH']}"}
        argv = [sys.executable, "tools/verify.py", "--tests", *names]
        done = subprocess.run(argv, cwd=root, env=env, text=True, capture_output=True, timeout=120)
        assert done.returncode == 0, done.stdout + done.stderr
        return [json.loads(line) for line in (tmp_path / "argv").read_text().splitlines()]

    def asked(*names: str) -> list[str]:
        (found,) = asked_all(*names)
        return found

    command, only_these = ["exec", "playwright", "test", "--no-deps"], asked("frontend/e2e/shop.spec.ts")
    assert only_these[:4] == command and len(only_these) == 5
    files = [p.as_posix() for p in (root.resolve() / "frontend/e2e").rglob("*.spec.ts")]
    assert [f.rsplit("/", 1)[1] for f in files if re.search(only_these[4], f)] == ["shop.spec.ts"]
    two = [line[4] for line in asked_all("frontend/e2e/orders.spec.ts:40", "frontend/e2e/rules/")]
    assert two[0].endswith("$:40") and re.search(two[0][:-3], f"{root.resolve()}/frontend/e2e/orders.spec.ts")
    assert [f.rsplit("/", 1)[1] for f in files if re.search(two[1], f)] == ["roles.spec.ts"]

    # The sign-out test ended the session the rules' tests were using, when somebody named files of both (a trial
    # agent in the grown shop). So the rules come after, as in a whole run.
    lines = asked_all("frontend/e2e/rules", "frontend/e2e/shop.spec.ts")
    assert [line[3:4] for line in lines] == [["--no-deps"]] * 2
    assert ["rules" in line[4].rsplit("e2e", 1)[1] for line in lines] == [False, True]
    (fakes / "pnpm").rename(fakes / "kept")
    (fakes / "pnpm").write_text(f"#!{sys.executable}\nimport sys\nsys.exit('shop' in sys.argv[5].split('e2e')[1])\n")
    (fakes / "pnpm").chmod(0o755)
    env = {**os.environ, "PATH": f"{fakes}{os.pathsep}{os.environ['PATH']}"}
    argv = [sys.executable, "tools/verify.py", "--tests", "frontend/e2e/rules", "frontend/e2e/shop.spec.ts"]
    done = subprocess.run(argv, cwd=root, env=env, text=True, capture_output=True, timeout=120)
    last = done.stdout.splitlines()[-1]
    assert done.returncode == 1 and last.startswith("FAILED   e2e: ") and "shop" in last.split("e2e", 2)[2], done.stdout
    (fakes / "kept").replace(fakes / "pnpm")
    (everything,) = asked_all("frontend/e2e", "frontend/e2e/rules/roles.spec.ts")
    assert "--no-deps" not in everything  # a folder that holds both: Playwright's own order
    assert asked("frontend/src/shop.test.ts") == ["exec", "vitest", "run", "src/shop.test.ts"]


def test_a_second_browser_run_of_one_command_keeps_what_the_first_left(tmp_path):
    """Playwright empties test-results when it starts, so the screenshots of the flow were gone once the screens'
    tests had run: every one of five builders ran it again to see them."""
    root = repo_with_tests(tmp_path / "shop")
    with (root / "tools/verify_steps.toml").open("a") as steps:
        steps.write(E2E_STEP)
    (root / "frontend/e2e/rules").mkdir(parents=True)
    for name in ("shop.spec.ts", "rules/roles.spec.ts"):
        (root / "frontend/e2e" / name).write_text("")
    fakes = tmp_path / "bin"
    fakes.mkdir()
    (fakes / "pnpm").write_text(
        f"#!{sys.executable}\nimport shutil, sys\nfrom pathlib import Path\n"
        "name = 'rules' if 'rules' in sys.argv[5] else 'shop'\n"
        "shutil.rmtree('test-results', ignore_errors=True)\n"
        "for file in (f'screenshots/{name}.png', 'screenshots/both.png', f'.sessions/{name}.json'):\n"
        "    Path('test-results', file).parent.mkdir(parents=True, exist_ok=True)\n"
        "    Path('test-results', file).write_text(name)\n"
    )
    (fakes / "pnpm").chmod(0o755)
    env = {**os.environ, "PATH": f"{fakes}{os.pathsep}{os.environ['PATH']}"}
    stale = root / "frontend/test-results/screenshots/last-week.png"
    stale.parent.mkdir(parents=True)
    stale.write_text("old")
    argv = [sys.executable, "tools/verify.py", "--tests", "frontend/e2e/rules", "frontend/e2e/shop.spec.ts"]
    subprocess.run(argv, cwd=root, env=env, check=True, capture_output=True, timeout=120)
    left = {f.relative_to(root / "frontend").as_posix(): f.read_text() for f in (root / "frontend").rglob("*.[pj]*")}
    assert left == {
        "test-results/screenshots/shop.png": "shop",
        "test-results/screenshots/rules.png": "rules",
        "test-results/screenshots/both.png": "rules",
        "test-results/.sessions/rules.json": "rules",
    }


def test_only_the_tests_that_are_named_needs_tests_that_exist(tmp_path):
    root = repo_with_tests(tmp_path / "shop")
    (root / "docs").mkdir(exist_ok=True)
    for paths, words in (
        ([f"{TESTS}::test_nothing_of_that_name"], ""),
        (["backend/modules/nope"], "there is no backend/modules/nope. Fix:"),
        (["frontend/e2e/nope.spec.ts:4"], "there is no frontend/e2e/nope.spec.ts:4. Fix:"),
        (["docs"], "docs holds no tests. Fix:"),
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
        rendered("min-low"),
        repo,
        symlinks=True,
        ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules", "dist"),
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


def test_a_test_named_by_its_words_is_found_by_them_and_a_table_by_its_title(tmp_path):
    """Vitest and Node write a name as the title comes out for each row: `late: 10 pm` of `late: %s`."""
    verify = load_tool("tools/verify.py")
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite name="a.test.ts"><testcase name="orders &gt; late: 10 pm"/>'
        '<testcase name="orders &gt; late: 9 pm"><failure/></testcase><testcase name="early: 8 am"/>'
        '<testcase name="costs (1)"/><testcase name="off: 1"><skipped/></testcase></testsuite></testsuites>'
    )
    ids = [
        f"a.test.ts::{t}" for t in ("late: %s", "orders > late: 10 pm", "early: $hour", "costs (1)", "off: %i", "%s?")
    ]
    found = verify._named_results(junit, ids)
    assert list(found.values()) == ["failed", "passed", "passed", "passed", "not found", "not found"]
