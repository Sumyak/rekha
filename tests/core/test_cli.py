import subprocess
from pathlib import Path

from rekha.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_version(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == "rekha 0.1.0"


def test_unknown_command_is_usage_error():
    assert main(["nope"]) == 2


def test_no_command_is_usage_error():
    assert main([]) == 2


def test_shim_says_how_to_install_uv(tmp_path):
    r = subprocess.run(
        ["/bin/sh", str(ROOT / "bin/rekha"), "--version"],
        env={"PATH": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0
    assert "uv" in r.stderr and "https://docs.astral.sh/uv/" in r.stderr


def test_shim_runs_the_cli():
    r = subprocess.run(["/bin/sh", str(ROOT / "bin/rekha"), "--version"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "rekha 0.1.0"


def test_shim_is_executable():
    assert (ROOT / "bin/rekha").stat().st_mode & 0o111
