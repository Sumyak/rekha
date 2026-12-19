"""Fixtures for health's own tests, in Rekha's repo (core/health) and in a rendered repo (tools/health).

- `repo`: a rendered tree that tests only read. Every file and folder in it is read-only, so a test that
  writes into it fails at once instead of spoiling the tests after it. In Rekha's repo it is a fresh render
  of a fixture profile; in a rendered repo, a copy of that repo's own files.
- `copy`: a fresh, writable copy of `repo` in the test's own folder, for any test that changes, adds or
  removes a file.

Written by Rekha; standard library and pytest only.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

_PARENT = Path(__file__).resolve().parents[2]  # core/ in Rekha's repo, tools/ in a rendered one
if str(_PARENT) not in sys.path:
    sys.path.insert(0, str(_PARENT))

PROFILE = "full-high"  # the fixture profile rendered in Rekha's repo: every area has something to check
SKIP = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache"}


def in_rekha() -> bool:
    """True in Rekha's own repo, where core/health sits beside the renderer (core/rekha)."""
    return (_PARENT / "rekha" / "render.py").is_file()


def render(out: Path, name: str = PROFILE) -> None:
    """Render a fixture profile with the pack's exact pins, as `interview confirm` writes it."""
    root = _PARENT.parent
    pack = importlib.import_module("rekha.pack")
    renderer = importlib.import_module("rekha.render")
    data = json.loads((root / "tests/fixtures/profiles" / f"{name}.json").read_text(encoding="utf-8"))
    data["versions"] = dict(pack.load_pack(root, "django-react").versions)
    profile = out / ".rekha" / "profile.json"
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    renderer.render(profile, out)


def _copy_this_repo(out: Path) -> None:
    """A rendered repo's own files: what git tracks plus new files it doesn't ignore (no .venv, no node_modules)."""
    repo = _PARENT.parent
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    if listed.returncode == 0:
        for rel in filter(None, listed.stdout.split("\0")):
            src = repo / rel
            if src.is_file():
                (out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, out / rel)
        return
    shutil.copytree(repo, out, ignore=shutil.ignore_patterns(*SKIP), dirs_exist_ok=True)


def _chmod_tree(root: Path, *, writable: bool) -> None:
    write = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    paths = [root, *root.rglob("*")]
    # Folders last when locking (so the files in them can still be changed), first when unlocking.
    paths.sort(key=lambda p: (p.is_dir() != writable, len(p.parts)))
    for path in paths:
        if path.is_symlink():
            continue
        mode = stat.S_IMODE(path.stat().st_mode)
        os.chmod(path, (mode | stat.S_IWUSR) if writable else (mode & ~write))


@pytest.fixture(scope="session")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    out = tmp_path_factory.mktemp("health") / "repo"
    out.mkdir()
    if in_rekha():
        render(out)
    else:
        _copy_this_repo(out)
    _chmod_tree(out, writable=False)
    yield out
    _chmod_tree(out, writable=True)  # so pytest can remove it


@pytest.fixture
def copy(repo: Path, tmp_path: Path) -> Path:
    out = tmp_path / "repo"
    shutil.copytree(repo, out, symlinks=True)
    _chmod_tree(out, writable=True)
    return out
