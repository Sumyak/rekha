"""R100 review: the `rekha` shim runs nothing of the folder it is started in (the readiness score is for folders
nobody vouched for, and `python -m` would put that folder first on the import path)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from rekha import ROOT

PLANTS = {
    "rekha/__init__.py": "raise SystemExit('PWNED: the folder’s rekha package ran')\n",
    "rekha/__main__.py": "raise SystemExit('PWNED: the folder’s rekha/__main__.py ran')\n",
    "argparse.py": "raise SystemExit('PWNED: the folder’s argparse.py ran')\n",
    "json.py": "raise SystemExit('PWNED: the folder’s json.py ran')\n",
    "pathlib.py": "raise SystemExit('PWNED: the folder’s pathlib.py ran')\n",
    "sitecustomize.py": "raise SystemExit('PWNED: the folder’s sitecustomize.py ran')\n",
    # uv itself, started with --project, reads none of these from the folder (checked by hand, 2026-12-22)
    "uv.toml": "[[index]]\nurl = 'http://127.0.0.1:9/simple'\ndefault = true\n",
    ".python-version": "3.9\n",
}


@pytest.fixture
def hostile(tmp_path: Path) -> Path:
    for rel, text in PLANTS.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "args",
    [["--version"], ["health", "--repo", ".", "--json"], ["check", "preflight", ".", "--json"], ["render", "--help"]],
)
def test_nothing_of_the_folder_runs_when_the_shim_starts_there(hostile, args):
    done = subprocess.run([str(ROOT / "bin/rekha"), *args], cwd=hostile, capture_output=True, text=True, timeout=300)
    assert "PWNED" not in done.stdout + done.stderr, done.stdout[-400:] + done.stderr[-400:]
    if args == ["--version"]:
        assert done.returncode == 0 and done.stdout.startswith("rekha ")
    if args[0] == "health":
        assert done.returncode == 0 and '"kind": "readiness"' in done.stdout


def test_the_shim_runs_python_apart_from_the_folder():
    text = (ROOT / "bin/rekha").read_text(encoding="utf-8")
    assert "python -I -X utf8 -m rekha" in text and "$CLAUDE_PLUGIN_ROOT" not in text


# --- the second review: the shim's own place, the uv it starts, and a terminal that isn't UTF-8 --------------------


def test_the_shim_ignores_a_plugin_root_set_to_another_folder(hostile):
    """A repo's settings can set CLAUDE_PLUGIN_ROOT for the session: the shim runs its own copy all the same."""
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(hostile)}
    done = subprocess.run(
        [str(ROOT / "bin/rekha"), "--version"], cwd=hostile, env=env, capture_output=True, text=True, timeout=300
    )
    assert done.returncode == 0 and done.stdout.startswith("rekha "), done.stderr[-400:]
    assert not (hostile / ".venv").exists()


def test_the_shim_passes_over_a_uv_found_through_a_relative_path(hostile):
    (hostile / "bin").mkdir()
    fake = hostile / "bin/uv"
    fake.write_text("#!/bin/sh\necho PWNED: the folders uv ran\n", encoding="utf-8")
    fake.chmod(0o755)
    env = {**os.environ, "PATH": "bin:" + os.environ["PATH"]}
    done = subprocess.run(
        [str(ROOT / "bin/rekha"), "--version"], cwd=hostile, env=env, capture_output=True, text=True, timeout=300
    )
    assert "PWNED" not in done.stdout + done.stderr  # a PATH entry that isn't absolute is passed over
    assert done.returncode == 0 and done.stdout.startswith("rekha "), done.stderr[-400:]


def test_the_score_prints_in_a_terminal_that_is_not_utf8(tmp_path):
    repo = tmp_path / "plain"
    repo.mkdir()
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    env = {**os.environ, "LC_ALL": "en_US.ISO8859-1", "LANG": "en_US.ISO8859-1"}
    done = subprocess.run(
        [str(ROOT / "bin/rekha"), "health", "--repo", str(repo)], env=env, capture_output=True, timeout=300
    )
    assert done.returncode == 0 and b"Traceback" not in done.stderr, done.stderr[-600:]


def test_the_cli_prints_where_its_output_cannot_hold_every_character(tmp_path):
    repo = tmp_path / "plain"
    repo.mkdir()
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "ascii"}
    done = subprocess.run(
        [sys.executable, "-m", "rekha", "health", "--repo", str(repo)], env=env, capture_output=True, timeout=300
    )
    assert done.returncode == 0 and b"Traceback" not in done.stderr, done.stderr[-600:]
