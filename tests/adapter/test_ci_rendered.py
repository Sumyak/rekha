"""tools/guard/ci.py in a rendered repo (plan 04 T8): a fresh render passes, each CI rule catches its
change with the rule's message, and R-GUARDS follows the level. The repo is copied from the rendered
fixture, committed on `main`, and changed on a branch."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

MIGRATION = "backend/modules/accounts/migrations/0001_initial.py"
GENERATED = "frontend/src/app/routeTree.gen.ts"
TESTS_BODY = "## Decision\nNone\n\n## Tests\n{tests}\n"


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Agent", "-c", "user.email=agent@example.org", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def branch(rendered, tmp_path) -> Callable[[str], Path]:
    """A copy of a rendered repo, committed on `main`, with a branch `work` checked out."""

    def make(name: str) -> Path:
        repo = tmp_path / name
        shutil.copytree(rendered(name), repo, ignore=shutil.ignore_patterns("__pycache__", ".venv", "node_modules"))
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "render")
        git(repo, "switch", "-q", "-c", "work")
        return repo

    return make


def commit(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "change")


def ci(repo: Path, body: str) -> subprocess.CompletedProcess[str]:
    (repo.parent / "body.md").write_text(body)
    return subprocess.run(
        [sys.executable, "tools/guard/ci.py", "--base", "main", "--pr-body", str(repo.parent / "body.md")],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(repo.parent)},
    )


def append(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.write_text(path.read_text() + text)


def a_test_file(repo: Path) -> str:
    found = sorted(p for p in (repo / "backend").rglob("test_*.py") if "tests" in p.parts)
    assert found, "the render has no backend tests"
    return found[0].relative_to(repo).as_posix()


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_a_plain_change_passes(branch, name):
    repo = branch(name)
    append(repo, "backend/config/urls.py", "\n# a comment\n")
    commit(repo)
    done = ci(repo, "")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "nothing found" in done.stdout


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_each_ci_rule_catches_its_change(branch, name):
    repo = branch(name)
    test_file = a_test_file(repo)
    append(repo, test_file, "\n\n@pytest.mark.skip\ndef test_later():\n    pass\n")
    append(repo, MIGRATION, "\n# tidy\n")
    append(repo, GENERATED, "\n// by hand\n")
    commit(repo)
    done = ci(repo, TESTS_BODY.format(tests=f"{test_file}: one more case"))
    assert done.returncode == 1, done.stdout + done.stderr
    for rule, where in (("R-TESTS", test_file), ("R-MIGR", MIGRATION), ("R-GEN", GENERATED)):
        assert f"{rule} broken in {where}" in done.stdout, rule
        assert f"Why: docs/rules.md#{rule.lower()}" in done.stdout


@pytest.mark.parametrize("rel", ["backend/pytest.toml", "backend/modules/accounts/.pytest.toml", "pytest.toml"])
def test_a_new_pytest_settings_file_must_be_named(branch, rel):
    """pytest 9 reads pytest.toml and .pytest.toml before every other settings file, nearest first."""
    repo = branch("full-high")
    (repo / rel).write_text('[pytest]\naddopts = ["-k", "nothing"]\n')
    commit(repo)
    done = ci(repo, "")
    assert done.returncode == 1 and f"R-TESTS broken in {rel}" in done.stdout, done.stdout + done.stderr
    done = ci(repo, TESTS_BODY.format(tests=f"{rel}: new settings"))
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_generated_file_changed_with_its_source_passes(branch):
    repo = branch("full-high")
    routes = sorted((repo / "frontend/src/app/routes").rglob("*.tsx"))
    assert routes, "the render has no route files"
    append(repo, routes[0].relative_to(repo).as_posix(), "\n// a new route\n")
    append(repo, GENERATED, "\n// regenerated\n")
    commit(repo)
    done = ci(repo, "")
    assert done.returncode == 0, done.stdout + done.stderr


def test_r_guards_follows_the_level(branch):
    for name, caught in (("min-low", False), ("full-high", True)):
        repo = branch(name)
        append(repo, "Makefile", "\nextra:\n\t@true\n")
        append(repo, ".claude/settings.json", "\n")
        commit(repo)
        done = ci(repo, "")
        assert ("R-GUARDS broken in Makefile" in done.stdout) is caught, name
        assert ("R-GUARDS broken in .claude/settings.json" in done.stdout) is caught, name
        assert done.returncode == (1 if caught else 0), done.stdout + done.stderr


def test_an_accepted_edit_with_its_decision_passes(branch):
    repo = branch("full-high")
    append(repo, "Makefile", "\nextra:\n\t@true\n")
    # 0006: every render starts with 0001 (the setup), 0002 (Renovate's action pins, R052) and 0003-0005
    # (Renovate's library versions and the Postgres digest, R058, R063)
    (repo / "docs/decisions/0006-extra-make-target.md").write_text(
        "# 0006 · Extra make target\n- Modules: repo\n"
        '- The owner\'s words: "add the extra target"\n- What changed: Makefile\n'
    )
    accepted = subprocess.run(
        [sys.executable, "tools/guard/wrappers/accept_edit.py", "Makefile", "--decision", "0006"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert accepted.returncode == 0, accepted.stderr
    commit(repo)
    done = ci(repo, "## Decision\n0006\n")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_every_generated_path_says_what_it_is_made_from(rendered, name):
    """ci.py's R-GEN reads these; a source glob that names nothing would let any change through."""
    from guard import paths
    from guard.config import load_config

    repo = rendered(name)
    files = [p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file()]
    rules = [r for r in load_config(repo).generated if r.rule == "R-GEN"]
    # live.toml has no sources: only the go-live wrapper writes it, so CI wants a decision for it
    assert rules and all(r.sources or "wrappers/" in r.fix for r in rules), rules
    for r in rules:
        for source in r.sources:
            if source in ("uv.lock", "pnpm-lock.yaml"):  # written by make setup
                continue
            assert any(paths.matching_rel(f, (source,), ignore_case=False) for f in files), (r.globs, source)
