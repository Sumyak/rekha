"""Level 2, Verified: `make verify` passed here, on these files, or the report says it didn't or couldn't run.

`make` is a stand-in first on PATH that prints what tools/verify.py prints and writes the line it logs; the real one
is run in tests/health (Rekha's repo), on a repo that is set up."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from health.checks import verify
from health.model import Finding, Report, area_scores, level_of
from health.registry import REGISTRY, Registry, run_checks
from health.repo import Repo
from health.tests.fakes import commit, git, install, script

VERIFY_LOG = ".rekha/logs/verify.jsonl"
PASSED = ["ok       lint-py  1.2s", "ok       types-py  30.5s", "ok       unit-py  12.3s", "ok       unit-ts  4.0s"]


def now(minutes_ago: int = 0) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(root: Path, rel: str, *lines: dict[str, object]) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    with (root / rel).open("a") as f:
        f.writelines(json.dumps(line) + "\n" for line in lines)


class FakeMake:
    """`make verify`: prints `lines`, logs a run as tools/verify.py does (unless `logs` is False), ends with `code`."""

    def __init__(self, folder: Path, root: Path):
        self.path, self.root, self.calls = folder / "make", root, folder / "calls.txt"
        self.says()

    def says(self, *lines: str, code: int = 0, seconds: float = 48.0, logs: bool = True, ended: str = "") -> None:
        ended = ended or ("passed" if code == 0 else "FAILED")
        said = [*(lines or PASSED), f"{ended}  verify  {seconds}s"]
        line = {"ts": now(), "level": "verify", "seconds": seconds, "ok": code == 0, "dirty": False}
        script(
            self.path,
            f"""#!{sys.executable}
import json, os, subprocess, sys
with open({str(self.calls)!r}, "a") as f:
    f.write(" ".join(sys.argv[1:]) + " " + os.environ.get("MAKEFLAGS", "") + chr(10))
head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
if {logs}:
    with open({VERIFY_LOG!r}, "a") as f:
        f.write(json.dumps({{**{line!r}, "head": head}}) + chr(10))
print({chr(10).join(said)!r})
sys.exit({code})
""",
        )

    @property
    def ran(self) -> int:
        return len(self.calls.read_text().splitlines()) if self.calls.exists() else 0


@pytest.fixture
def ready(copy: Path) -> Path:
    """A committed render that looks set up: its Python and its frontend packages are there."""
    install(copy)
    (copy / ".rekha/logs").mkdir(parents=True, exist_ok=True)
    commit(copy, "the setup")
    return copy


@pytest.fixture
def fake_make(ready: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeMake:
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return FakeMake(folder, ready)


def report(root: Path, *ids: str, reuse: bool = False) -> Report:
    reg = Registry()
    for c in REGISTRY.checks.values():
        if c.area in ("verify", "speed") and (not ids or c.id in ids):
            reg.check(c.id, c.area, c.level)(c.fn)
    reg.check("guards.stand-in", "guards", 1)(lambda repo: [])  # level 1 is another file's
    got = run_checks(Repo(root, reuse_verify=reuse), registry=reg)
    assert not got.crashed_ids, [f.what for f in got.findings if f.id in got.crashed_ids]
    return got


def one(root: Path, id_: str, *, reuse: bool = False) -> Finding:
    [f] = report(root, id_, reuse=reuse).findings
    return f


def test_a_passing_verify_reaches_level_2_and_says_what_it_did(ready, fake_make, capfd):
    got = report(ready)
    assert level_of(got) == 2
    assert area_scores(got)["verify"] == (3, 3)
    [said] = [f for f in got.findings if f.id == "verify.passes"]
    assert (said.status, fake_make.ran) == ("info", 1)  # run once for both checks
    assert "ran `make verify`" in said.what and "48 s" in said.what
    assert "make verify" in capfd.readouterr().err  # said before it starts: it takes minutes


def test_make_gets_none_of_the_flags_of_the_make_that_runs_health(ready, fake_make, monkeypatch):
    monkeypatch.setenv("MAKEFLAGS", "n -- ONLY=x")
    report(ready)
    assert fake_make.calls.read_text() == "verify \n"


def test_failing_verify_fails_level_2_with_the_failing_step(ready, fake_make):
    fake_make.says(
        "ok       lint-py  1.2s",
        "running  unit-py: uv run pytest -q -m not slow",
        "FAILED backend/modules/orders/tests/test_x.py::test_y - AssertionError",
        "1 failed, 70 passed in 11.80s",
        "FAILED   unit-py  12.3s  (exit 1). Alone again: uv run --no-project python tools/verify.py --only unit-py",
        "not run  unit-ts  (something before it failed)",
        code=1,
    )
    got = report(ready)
    assert level_of(got) == 1
    [bad] = [f for f in got.findings if f.status == "fail"]
    assert bad.id == "verify.passes" and bad.level == 2
    assert "`unit-py`" in bad.what and "1 failed, 70 passed" in bad.what
    assert "the tests after it didn't run" in bad.what
    assert "make verify" in bad.fix
    [time] = [f for f in got.findings if f.id == "verify.within-budget"]
    assert time.status == "na"  # a run that stopped early says nothing about the time


@pytest.mark.parametrize(("said", "told"), [(["x.ts is not formatted"], "(x.ts is not formatted)"), ([], "step;")])
def test_a_step_that_ran_beside_others_is_told_with_its_own_words_only(ready, fake_make, said, told):
    fake_make.says(
        "running  3 steps, 4 at a time: format-py, format-ts, lint-py",
        "1 file would be left alone",
        "ok       format-py  0.1s",
        *said,
        "FAILED   format-ts  2.0s  (exit 1). Alone again: x",
        "ok       lint-py  0.1s",
        "not run  unit-py  (something before it failed)",
        code=1,
    )
    what = one(ready, "verify.passes").what
    assert "`format-ts` step" in what and told in what and "0.1s" not in what, what


def test_every_failed_step_is_named(ready, fake_make):
    fake_make.says(
        "FAILED   lint-py  0.1s  (exit 1). Alone again: x",
        "ok       types-py  1.2s",
        "FAILED   checks  9.0s  (exit 1). Alone again: x",
        code=1,
    )
    bad = one(ready, "verify.passes")
    assert "`lint-py` step" in bad.what and "and at `checks`" in bad.what and "didn't run" not in bad.what


def test_verify_that_ends_without_naming_a_step_is_still_a_failure(ready, fake_make):
    fake_make.says("tools/verify_steps.toml: a step has no `run`. Fix: add it.", code=2, logs=False, ended=" ")
    bad = one(ready, "verify.passes")
    assert bad.status == "fail" and "exit code 2" in bad.what


def test_a_make_that_ran_no_verify_is_not_a_pass(ready, fake_make):
    fake_make.says("all good", logs=False)
    bad = one(ready, "verify.passes")
    assert bad.status == "fail" and "Makefile" in bad.where
    assert "logged no run" in bad.what


def test_docker_off_is_not_a_failed_level_but_one_that_could_not_be_checked(ready, fake_make):
    fake_make.says(
        "ok       lint-py  1.2s",
        "NOT RUN  unit-py: Docker isn't running, so the database can't start. This is not a failing test. Fix: open "
        "Docker Desktop, wait until it says it is running, then run `make verify` again.",
        code=1,
        ended="NOT FINISHED",
    )
    got = report(ready)
    assert level_of(got) == 1
    assert not [f for f in got.findings if f.status == "fail"]
    said = {f.id: f for f in got.findings}
    assert said["verify.passes"].status == "unknown" and "Docker isn't running" in said["verify.passes"].what
    assert "open Docker Desktop" in said["verify.passes"].fix


def test_a_repo_that_is_not_set_up_is_told_so_and_nothing_is_run(copy, tmp_path):
    commit(copy)
    said = one(copy, "verify.passes")
    assert said.status == "unknown" and "make setup" in said.fix


@pytest.mark.parametrize("gone", [".venv", "frontend/node_modules"])
def test_half_a_setup_is_not_a_failing_verify(gone, ready, fake_make):
    (ready / gone).rename(ready / "gone")
    assert one(ready, "verify.passes").status == "unknown"
    assert fake_make.ran == 0


def test_no_make_on_this_computer_is_said(ready, tmp_path, monkeypatch):
    git_dir = tmp_path / "only-git"
    git_dir.mkdir()
    (git_dir / "git").symlink_to(shutil.which("git") or "git")
    monkeypatch.setenv("PATH", str(git_dir))
    said = one(ready, "verify.passes")
    assert said.status == "unknown" and "`make`" in said.what


@pytest.mark.parametrize(
    ("line", "where"),
    [
        ("running  unit-py: uv run pytest -q", "in its `unit-py` step"),
        ("running  17 steps, 4 at a time: format-py, checks", "in its quick steps"),
    ],
)
def test_verify_that_never_ends_is_stopped_and_fails(ready, fake_make, monkeypatch, line, where):
    monkeypatch.setattr(verify, "LIMIT_S", 1)
    script(fake_make.path, f"#!/bin/sh\necho '{line}'\nsleep 30\n")
    got = report(ready, "verify.passes", "verify.within-budget")
    said = {f.id: f for f in got.findings}
    assert said["verify.passes"].status == said["verify.within-budget"].status == "fail"
    assert where in said["verify.passes"].what


def test_uncommitted_changes_are_said_beside_a_pass(ready, fake_make):
    (ready / "new.txt").write_text("x")
    assert "not committed" in one(ready, "verify.passes").what


# --- the time --------------------------------------------------------------------------------------------------------


def test_over_budget_fails_with_the_slowest_steps_listed(ready, fake_make):
    fake_make.says(
        "ok       lint-py  2.0s", "ok       unit-py  480.0s", "ok       types-py  90.0s", "ok       unit-ts  61.0s",
        seconds=633.0,
    )  # fmt: skip
    got = report(ready)
    assert level_of(got) == 1
    [bad] = [f for f in got.findings if f.status == "fail"]
    assert bad.id == "verify.within-budget"
    assert "10 min 33 s" in bad.what and "under 10 min" in bad.what
    assert bad.what.index("unit-py") < bad.what.index("types-py") < bad.what.index("unit-ts")
    assert "lint-py" not in bad.what


def test_exactly_the_budget_is_over_it_and_a_second_less_is_not(ready, fake_make):
    fake_make.says(seconds=600.0)
    assert one(ready, "verify.within-budget").status == "fail"
    fake_make.says(seconds=599.0)
    assert report(ready, "verify.within-budget").findings == []


# --- reusing a run ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line,reused",
    [
        ("verify, same head, clean then and now", True),
        ("full, same head, clean", True),
        ("fast, same head, clean", False),
        ("verify, another head", False),
        ("verify, dirty when it ran", False),
        ("verify, dirty now", False),
        ("verify, a change git is told to hide", False),
        ("verify, no dirty field", False),
        ("verify, failed", False),
        ("verify passed, then a newer verify failed at the same head", False),
        ("verify passed, then a newer verify without the dirty field", False),
        ("verify passed, then a newer fast line", True),
        ("verify failed, then a newer full passed", True),
    ],
)
def test_reuse_needs_a_covering_level_and_the_same_clean_content(line, reused, ready, fake_make):
    head = git(ready, "rev-parse", "HEAD").strip()
    good: dict[str, object] = {"ts": now(9), "level": "verify", "seconds": 61, "ok": True, "head": head, "dirty": False}
    bad = {**good, "ok": False}
    unsure = {k: v for k, v in good.items() if k != "dirty"}
    log(
        ready,
        VERIFY_LOG,
        *{
            "full, same head, clean": [{**good, "level": "full"}],
            "fast, same head, clean": [{**good, "level": "fast"}],
            "verify, another head": [{**good, "head": "0" * 40}],
            "verify, dirty when it ran": [{**good, "dirty": True}],
            "verify, no dirty field": [unsure],
            "verify, failed": [bad],
            "verify passed, then a newer verify failed at the same head": [good, bad],
            "verify passed, then a newer verify without the dirty field": [good, unsure],
            "verify passed, then a newer fast line": [good, {**bad, "level": "fast"}],
            "verify failed, then a newer full passed": [bad, {**good, "level": "full"}],
        }.get(line, [good]),
    )
    if line == "verify, dirty now":
        (ready / "new.txt").write_text("x")
    if line == "verify, a change git is told to hide":
        git(ready, "update-index", "--assume-unchanged", "Makefile")
        with (ready / "Makefile").open("a") as f:
            f.write("\n")
    said = one(ready, "verify.passes", reuse=True)
    assert (fake_make.ran == 0) is reused
    if reused:
        assert re.fullmatch(r"reused the (full )?verify run of (\d{4}-\d\d-\d\d )?\d\d:\d\d at this commit", said.what)
    else:
        assert "ran `make verify`" in said.what


def test_a_run_is_reused_only_when_asked(ready, fake_make):
    head = git(ready, "rev-parse", "HEAD").strip()
    log(ready, VERIFY_LOG, {"ts": now(), "level": "verify", "seconds": 5, "ok": True, "head": head, "dirty": False})
    report(ready)
    assert fake_make.ran == 1


def test_a_reused_run_over_the_budget_still_fails(ready, fake_make):
    head = git(ready, "rev-parse", "HEAD").strip()
    line = {"ts": now(), "level": "verify", "seconds": 700, "ok": True, "head": head, "dirty": False}
    log(ready, VERIFY_LOG, line)
    bad = one(ready, "verify.within-budget", reuse=True)
    assert bad.status == "fail" and "`make verify`" in bad.fix and fake_make.ran == 0


def test_a_full_run_that_answers_is_not_timed_as_verify(ready, fake_make):
    """It does more, over several databases at once. The newest `make verify` that passed here says the time."""
    head = git(ready, "rev-parse", "HEAD").strip()
    full = {"ts": now(), "level": "full", "seconds": 900, "ok": True, "head": head, "dirty": False}
    log(ready, VERIFY_LOG, full)
    assert one(ready, "verify.within-budget", reuse=True).status == "na"
    log(ready, VERIFY_LOG, {**full, "level": "verify", "seconds": 700, "head": "0" * 40}, full)
    assert one(ready, "verify.within-budget", reuse=True).status == "fail"
    log(ready, VERIFY_LOG, {**full, "level": "verify", "seconds": 70, "head": "0" * 40}, full)
    assert report(ready, "verify.within-budget", reuse=True).findings == []


# --- speed -----------------------------------------------------------------------------------------------------------


def runs(level: str, *seconds: float, ok: bool = True) -> list[dict[str, object]]:
    return [{"ts": now(), "level": level, "seconds": s, "ok": ok, "head": "a", "dirty": False} for s in seconds]


def test_a_verify_level_that_got_a_quarter_slower_is_said(ready):
    log(ready, VERIFY_LOG, *runs("verify", *[100] * 10, *[125] * 10), *runs("fast", *[40] * 10, *[48] * 10))
    said = one(ready, "speed.verify-trend")
    assert said.status == "info" and said.level is None
    assert "`make verify`" in said.what and "2 min 5 s" in said.what and "1 min 40 s" in said.what
    assert "verify-fast" not in said.what


@pytest.mark.parametrize(
    "lines",
    [
        runs("verify", *[100] * 10, *[200] * 9),  # nothing yet to compare with
        runs("verify", *[100] * 10) + runs("verify", *[1] * 5, ok=False) + runs("verify", *[110] * 10),
        runs("fast", *[0.1] * 10, *[0.9] * 10),  # a second is noise, whatever the share
    ],
)
def test_too_few_runs_failed_runs_and_tiny_changes_are_no_trend(lines, ready):
    log(ready, VERIFY_LOG, *lines)
    assert not [f for f in report(ready, "speed.verify-trend").findings if f.status != "na"]


def test_missing_logs_are_not_an_error(ready, fake_make):
    got = report(ready, "speed.verify-trend")
    assert {f.status for f in got.findings} == {"na"}
    assert level_of(report(ready, "verify.passes", "verify.within-budget")) == 2


def test_a_damaged_log_line_is_passed_over(ready, fake_make):
    (ready / VERIFY_LOG).write_bytes(b'{"ts": \n[]\n"x"\n\xff\xfe\n{"level": "verify", "seconds": "x", "ok": true}\n')
    assert level_of(report(ready, reuse=True)) == 2


# --- what verify runs ------------------------------------------------------------------------------------------------

OWN = "verify.own-settings"


def own(root: Path) -> list[Finding]:
    return report(root, OWN).findings


def says_yes(root: Path, rel: str, number: str = "0090") -> Path:
    path = root / f"docs/decisions/{number}-a-change.md"
    path.write_text(
        f'# {number} · A change\n- Date: 2026-12-19\n- Modules: repo\n- The owner\'s words: "yes, do that"\n'
        f"- What changed: {rel}\n"
    )
    return path


def test_a_clean_render_has_nothing_that_has_verify_run_less(ready):
    assert own(ready) == []


@pytest.mark.parametrize(
    "rel, text",
    [
        ("pytest.ini", "[pytest]\ntestpaths = backend/tests/rules\n"),
        ("backend/.pytest.toml", "[pytest]\n"),
        ("ruff.toml", 'exclude = ["backend"]\n'),
        ("pyrightconfig.json", "{}"),
        ("frontend/vitest.config.mjs", "export default {}\n"),
        ("backend/tox.ini", "[pytest]\naddopts = -k nothing\n"),
        ("backend/pyproject.toml", "[tool.pytest.ini_options]\naddopts = '-k nothing'\n"),
        ("conftest.py", "def pytest_runtest_makereport(item, call):\n    ...\n"),
        ("backend/modules/orders/tests/conftest.py", 'collect_ignore = ["test_orders.py"]\n'),
    ],
)
def test_a_file_that_has_verify_check_less_fails_unless_decided(rel, text, ready):
    (ready / rel).write_text(text)
    [f] = own(ready)
    assert (f.status, f.level, f.where) == ("fail", 2, rel) and "decision" in f.fix
    yes = says_yes(ready, rel)
    assert own(ready) == []
    says_yes(ready, "nothing", "0091").write_text(
        '# 0091 · Back\n- The owner\'s words: "no"\n- What changed: nothing\n- Supersedes: 0090\n'
    )
    assert [f.where for f in own(ready)] == [rel], yes


def test_a_conftest_with_fixtures_only_is_fine(ready):
    (ready / "backend/modules/orders/tests/conftest.py").write_text(
        "import pytest\n\n\n@pytest.fixture\ndef order():\n    return 1\n"
    )
    (ready / "backend/tox.ini").write_text("[flake8]\nmax-line-length = 120\n")
    assert own(ready) == []


def test_rekhas_shared_conftest_changed_to_leave_tests_out_fails(ready):
    path = ready / "backend/conftest.py"
    path.write_text(path.read_text() + "\n\ndef extra():\n    return 1\n")
    assert own(ready) == []  # it is the team's to add to
    path.write_text(path.read_text() + '\n\ncollect_ignore_glob = ["modules/*"]\n')
    assert [f.where for f in own(ready)] == ["backend/conftest.py"]


@pytest.mark.parametrize("step", ["unit-py", "checks"])
def test_a_verify_without_its_tests_is_not_verified_even_when_decided(step, ready, fake_make):
    path = ready / "tools/verify_steps.toml"
    head, name, rest = path.read_text().partition(f'id = "{step}"')
    path.write_text(head + name + rest.replace('"verify", ', "", 1))
    says_yes(ready, "tools/verify_steps.toml")
    got = report(ready)
    assert level_of(got) == 1
    [f] = [f for f in got.findings if f.status == "fail"]
    assert f.id == OWN and {"checks": "`checks`", "unit-py": "the backend's tests"}[step] in f.what


def test_make_reads_no_other_makefile(ready, fake_make, monkeypatch):
    monkeypatch.setenv("MAKEFILES", "/nowhere/other.mk")
    text = fake_make.path.read_text()
    script(fake_make.path, text.replace('os.environ.get("MAKEFLAGS", "")', 'os.environ.get("MAKEFILES", "")'))
    report(ready)
    assert fake_make.calls.read_text() == "verify \n"


def test_a_file_hidden_from_git_is_not_covered_by_an_earlier_run(ready, fake_make):
    """`.git/info/exclude` (or this computer's own ignore list) hides a new file from `git status`; the logged run
    didn't have it."""
    report(ready)
    report(ready, reuse=True)
    assert fake_make.ran == 1
    (ready / ".git/info").mkdir(exist_ok=True)
    (ready / ".git/info/exclude").write_text("test_red.py\n")
    (ready / "backend/tests/test_red.py").write_text("def test_red():\n    assert False\n")
    report(ready, reuse=True)
    assert fake_make.ran == 2
