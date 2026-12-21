"""R100 review: the `rekha` shim runs nothing of the folder it is started in (the readiness score is for folders
nobody vouched for, and `python -m` would put that folder first on the import path)."""

from __future__ import annotations

import subprocess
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
    assert "python -I -m rekha" in text
