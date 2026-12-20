"""Every hook rule has a planted case in the rendered repo (plan 04 T9; section 05, "Every check must
prove itself"): tools/guard/planted.py sends tool calls that break each rule in force through the
hook scripts the Claude adapter writes (.claude/hooks), and the guard must block them (or ask the
owner) with that rule's message, for both fixture profiles.

The quick tests run on a committed copy of the render with no install, so they leave out R-DONE
(its Stop hook runs the stack's fast check, which needs `make setup`). The `sample` tests install
the repo and run every case, R-DONE included, through tests/samples/run_sample.py."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tests.helpers import fixture
from tests.samples.run_sample import run_sample

PROFILES = ("min-low", "full-high")
HOOK_RULES = (
    "R-SECRETS",
    "R-GIT",
    "R-MERGE",
    "R-TESTS",
    "R-GEN",
    "R-MIGR",
    "R-DONE",
    "R-ASK",
    "R-DEPS",
    "R-GUARDS",
    "R-ROLESPLIT",
)


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Agent", "-c", "user.email=agent@example.org", *args],
        capture_output=True,
        text=True,
        check=True,
    )


def committed(rendered, tmp_path: Path, name: str) -> Path:
    """A copy of the render, committed on main (so R-MIGR has a migration on main to plant)."""
    repo = tmp_path / name
    shutil.copytree(rendered(name), repo, ignore=shutil.ignore_patterns("__pycache__", ".venv", "node_modules"))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "render")
    return repo


def in_force(repo: Path) -> list[str]:
    config = tomllib.loads((repo / "tools/guard/config.toml").read_text())
    return [r for r in HOOK_RULES if r in config["rules"]]


def planted(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "tools/guard/planted.py", "--via", ".claude/hooks", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


@pytest.mark.parametrize("name", PROFILES)
def test_every_hook_rule_in_force_is_caught_through_the_shims(rendered, tmp_path, name):
    repo = committed(rendered, tmp_path, name)
    rules = in_force(repo)
    assert {"R-SECRETS", "R-GIT", "R-TESTS", "R-GEN", "R-MIGR"} <= set(rules), rules
    done = planted(repo, "--skip", "R-DONE")
    assert done.returncode == 0, done.stdout + done.stderr
    for rule in rules:
        if rule != "R-DONE":
            assert f"{rule} caught all " in done.stdout, (rule, done.stdout)
    assert "missed" not in done.stdout and "skipped" not in done.stdout.replace("skipped R-DONE", "")
    assert median_ms(done.stdout) < 1000  # section 05's hook budget, through the shim


def median_ms(out: str) -> float:
    found = re.search(r"tool calls through \S+: median (\d+) ms", out)
    assert found, out
    return float(found.group(1))


def test_the_levels_plant_what_they_hold(rendered, tmp_path):
    """High holds the merge, ask, dependency and guard-file rules; Low leaves the asks out."""
    high = in_force(committed(rendered, tmp_path, "full-high"))
    low = in_force(committed(rendered, tmp_path, "min-low"))
    assert {"R-MERGE", "R-ASK", "R-DEPS", "R-GUARDS", "R-ROLESPLIT", "R-DONE"} <= set(high), high
    assert "R-GUARDS" not in low, low


@pytest.mark.sample
@pytest.mark.parametrize("name", PROFILES)
def test_every_hook_rule_is_caught_in_an_installed_repo(name, tmp_path):
    """Rendered, installed (make setup), then every planted case through .claude/hooks, R-DONE too."""
    r = run_sample(fixture(f"{name}.json"), tmp_path, steps=("render", "setup", "guard-planted"))
    assert r.ok, f"{r.failed_step}: see {r.log_path}\n{r.detail}"
    log = r.log_path.read_text(errors="replace").split("===== step guard-planted =====")[-1]
    for rule in in_force(tmp_path / r.project):
        assert f"{rule} caught all " in log, (rule, log[-3000:])
    assert "missed" not in log
    assert median_ms(log) < 1000


def test_planted_cases_are_a_verify_step_and_a_sample_step(rendered):
    from tests.samples.run_sample import EXTRA_STEPS

    for name in PROFILES:
        steps = tomllib.loads((rendered(name) / "tools/verify_steps.toml").read_text())["step"]
        (step,) = [s for s in steps if s["id"] == "guard-planted"]
        assert step["run"] == ["uv", "run", "python", "-P", "tools/guard/planted.py"]
        assert set(step["levels"]) == {"verify", "full"}  # not fast: it runs the Stop hook's own check
        stack = tomllib.loads((rendered(name) / "tools/guard/stack.toml").read_text())
        assert stack["planted"]["failing_file"].startswith("backend/")
    assert "guard-planted" in EXTRA_STEPS  # a step a test names; the sample run's `planted` runs these cases too


def test_a_render_not_yet_in_git_is_planted_too(rendered, tmp_path):
    """The pack's own tests run `make verify` in a render with no git history: the cases come from the
    files there, and R-DONE, which only checks a repo's changes, says it was skipped."""
    repo = tmp_path / "no-git"
    shutil.copytree(rendered("full-high"), repo, ignore=shutil.ignore_patterns("__pycache__", ".venv", "node_modules"))
    done = planted(repo)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "skipped R-DONE: this folder isn't a git repo" in done.stdout
    for rule in ("R-SECRETS", "R-GIT", "R-TESTS", "R-GEN", "R-GUARDS", "R-DEPS"):
        assert f"{rule} caught all " in done.stdout, rule
