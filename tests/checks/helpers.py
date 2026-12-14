"""Running a rendered repo's own checks and tests from Rekha's tests.

Static tests (no Docker) run the repo's stdlib-only check scripts and its rule tests with Rekha's own
Python, which has pytest and ruff; `--confcutdir` keeps backend/conftest.py (and so Django) out.
Sample tests run them inside the installed repo (`uv run`), where import-linter and ESLint exist too."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from tests.pack.conftest import unique

IGNORE = shutil.ignore_patterns(".venv", "node_modules", "__pycache__", "dist", ".ruff_cache")


def copy_of(repo: Path, tmp: Path, name: str = "repo") -> Path:
    """A copy of a rendered repo, to change without touching the session's shared one."""
    dest = tmp / unique(name)
    shutil.copytree(repo, dest, ignore=IGNORE, symlinks=True)
    return dest


def run_checks(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """`tools/checks/run.py ARGS` with Rekha's Python (static tests)."""
    return subprocess.run(
        [sys.executable, "tools/checks/run.py", *args], cwd=repo, text=True, capture_output=True, timeout=300
    )


def pytest_in(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """The repo's own pytest settings, run with Rekha's Python; only backend/tests/rules' conftest loads."""
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--confcutdir=backend/tests/rules",
            "-q",
            "-p",
            "no:cacheprovider",
            "-W",
            "ignore::pytest.PytestConfigWarning",
            *args,
        ],
        cwd=repo,
        text=True,
        capture_output=True,
        timeout=600,
    )


def registry(repo: Path) -> subprocess.CompletedProcess[str]:
    return pytest_in(repo, "backend/tests/rules/test_registry.py")


def edit_json(path: Path, edit) -> None:
    data: Any = json.loads(path.read_text())
    edit(data)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def planted_test(capability: str, rule: str) -> str:
    """The three lines the render and the add-check skill write for a planted test."""
    slug = rule.lower().replace("-", "_")
    return (
        "from tests.rules import harness\n"
        f"def test_{slug}_is_caught():\n"
        f'    harness.expect_broken("{capability}", "{rule}", '
        f'harness.planted_{capability.replace("-", "_")}("{rule}"))\n'
    )
