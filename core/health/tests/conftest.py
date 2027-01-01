"""Fixtures for health's own tests.

- `repo`: a fresh render of a fixture profile that tests only read. Every file and folder in it is read-only, so a
  test that writes into it fails at once instead of spoiling the tests after it.
- `copy`: a fresh, writable copy of `repo` in the test's own folder, for any test that changes, adds or
  removes a file.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import stat
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

_PARENT = Path(__file__).resolve().parents[2]  # core/
for folder in (_PARENT, _PARENT.parent):  # and Rekha's own, for tests/layers.py
    if str(folder) not in sys.path:
        sys.path.append(str(folder))

PROFILE = "full-high"  # every area has something to check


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
    render(out)
    _chmod_tree(out, writable=False)
    yield out
    _chmod_tree(out, writable=True)  # so pytest can remove it


@pytest.fixture
def copy(repo: Path, tmp_path: Path) -> Path:
    out = tmp_path / "repo"
    shutil.copytree(repo, out, symlinks=True)
    _chmod_tree(out, writable=True)
    return out


@pytest.fixture(autouse=True)
def _no_cloud_session(monkeypatch):
    """As in tests/conftest.py: a cloud session's own variable never decides what a test sees."""
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
