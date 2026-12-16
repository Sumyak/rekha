"""Running a rendered repo's own checks and tests from Rekha's tests.

Static tests (no Docker) run the repo's stdlib-only check scripts and its rule tests with Rekha's own
Python, which has pytest and ruff; `--confcutdir` keeps backend/conftest.py (and so Django) out.
Sample tests run them inside the installed repo (`uv run`), where import-linter and ESLint exist too."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from tests.pack.conftest import sample_folder_name

# `venvs`: .rekha/venvs, Semgrep's own environment (plan 03 T7), hundreds of megabytes.
IGNORE = shutil.ignore_patterns(".venv", "venvs", "node_modules", "__pycache__", "dist", ".ruff_cache")


def copy_of(repo: Path, tmp: Path, name: str = "repo") -> Path:
    """A copy of a rendered repo, to change without touching the session's shared one."""
    # Its own folder name, so its own database and ports; the session's token keeps it apart from
    # another worktree's run too (tests/pack/conftest.py).
    dest = tmp / sample_folder_name(f"{name}-{uuid.uuid4().hex[:4]}")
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


@contextmanager
def planting(repo: Path, files: dict[str, str]) -> Iterator[list[str]]:
    """Write files into a repo for one test and remove them (and the folders made for them) after."""
    made: list[Path] = []
    folders: list[Path] = []
    try:
        for rel, text in files.items():
            path = repo / rel
            assert not path.exists(), f"{rel} exists already"
            for folder in reversed(path.parents):
                if not folder.exists():
                    folder.mkdir()
                    folders.append(folder)
            path.write_text(text)
            made.append(path)
        yield list(files)
    finally:
        for path in made:
            path.unlink(missing_ok=True)
        for folder in reversed(folders):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()


def worktree_env(repo: Path) -> dict[str, str]:
    """The variables `make` sets in a rendered repo (its database name and ports)."""
    out = subprocess.run(
        [sys.executable, "tools/worktree_env.py"], cwd=repo, text=True, capture_output=True, check=True
    ).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def in_repo(repo: Path, *cmd: str, timeout: int = 900) -> subprocess.CompletedProcess[str]:
    """A command inside an installed rendered repo, with the variables `make` would set."""
    from tests.pack.conftest import run

    return run(repo, *cmd, env=worktree_env(repo), timeout=timeout)


def activate(repo: Path, rule: str, target: str, decision: str = "0001") -> None:
    """What `make rule-activate RULE=… TARGET=… DECISION=…` does (plan 08 T9), as far as the checks see it: the
    `activated` row in .rekha/profile.json (a rule's state lives there, plan 08 T0), a re-render (so
    tools/checks/rules.json, the data files and the planted test follow from the profile), and the entry's
    `- Planted violation:` line in docs/rules.md, which is the team's file, so the render leaves it."""
    import re

    from rekha.render import render

    profile = repo / ".rekha" / "profile.json"
    data = json.loads(profile.read_text(encoding="utf-8"))
    data.setdefault("activated", []).append({"rule": rule, "target": target, "decision": decision})
    profile.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    render(profile, repo)
    planted = f"backend/tests/rules/planted/{rule.lower().replace('-', '_')}.py"
    rules_md = repo / "docs/rules.md"
    text = re.sub(
        rf"(### {rule}: .*\n(?:- .*\n)*?)- Planted violation: pending \(.*\)\n",
        rf"\1- Planted violation: {planted}\n",
        rules_md.read_text(encoding="utf-8"),
    )
    rules_md.write_text(text, encoding="utf-8")
