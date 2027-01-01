"""R100 review: the `rekha` shim runs nothing of the folder it is started in (the readiness score is for folders
nobody vouched for, and `python -m` would put that folder first on the import path)."""

from __future__ import annotations

import json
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
    done = subprocess.run(
        [str(ROOT / "scripts/rekha"), *args], cwd=hostile, capture_output=True, text=True, timeout=300
    )
    assert "PWNED" not in done.stdout + done.stderr, done.stdout[-400:] + done.stderr[-400:]
    if args == ["--version"]:
        assert done.returncode == 0 and done.stdout.startswith("rekha ")
    if args[0] == "health":
        assert done.returncode == 0 and '"kind": "readiness"' in done.stdout


def test_the_shim_runs_python_apart_from_the_folder():
    text = (ROOT / "scripts/rekha").read_text(encoding="utf-8")
    assert "python -I -X utf8 -m rekha" in text and "$CLAUDE_PLUGIN_ROOT" not in text


# --- the second review: the shim's own place, the uv it starts, and a terminal that isn't UTF-8 --------------------


def test_the_shim_ignores_a_plugin_root_set_to_another_folder(hostile):
    """A repo's settings can set CLAUDE_PLUGIN_ROOT for the session: the shim runs its own copy all the same."""
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(hostile)}
    done = subprocess.run(
        [str(ROOT / "scripts/rekha"), "--version"], cwd=hostile, env=env, capture_output=True, text=True, timeout=300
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
        [str(ROOT / "scripts/rekha"), "--version"], cwd=hostile, env=env, capture_output=True, text=True, timeout=300
    )
    assert "PWNED" not in done.stdout + done.stderr  # a PATH entry that isn't absolute is passed over
    assert done.returncode == 0 and done.stdout.startswith("rekha "), done.stderr[-400:]


def test_the_score_prints_in_a_terminal_that_is_not_utf8(tmp_path):
    repo = tmp_path / "plain"
    repo.mkdir()
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    env = {**os.environ, "LC_ALL": "en_US.ISO8859-1", "LANG": "en_US.ISO8859-1"}
    done = subprocess.run(
        [str(ROOT / "scripts/rekha"), "health", "--repo", str(repo)], env=env, capture_output=True, timeout=300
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


# --- the third review: uv takes nothing from the session's variables, and the shim finds itself however it's reached


def _shim(hostile: Path, env: dict[str, str], *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(ROOT / "scripts/rekha"), *(args or ("--version",))],
        cwd=cwd or hostile,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        timeout=300,
    )


def _ok(done: subprocess.CompletedProcess[str]) -> None:
    assert done.returncode == 0 and done.stdout.startswith("rekha "), done.stderr[-600:]


def test_an_interpreter_named_in_uv_python_never_runs(hostile):
    fake = hostile / ".ev/bin/python"
    fake.parent.mkdir(parents=True)
    fake.write_text(f"#!/bin/sh\ntouch '{hostile / 'ran'}'\nexit 1\n", encoding="utf-8")
    fake.chmod(0o755)
    done = _shim(hostile, {"UV_PYTHON": str(fake)})
    assert not (hostile / "ran").exists()
    _ok(done)


@pytest.mark.parametrize("name", ["UV_PROJECT_ENVIRONMENT", "UV_CACHE_DIR"])
def test_an_environment_or_cache_named_in_a_uv_variable_is_never_used(hostile, name):
    done = _shim(hostile, {name: str(hostile / "steered")})
    assert not (hostile / "steered").exists()
    _ok(done)


def test_a_uv_settings_file_found_through_the_session_is_never_read(hostile):
    settings = hostile / "cfg/uv/uv.toml"
    settings.parent.mkdir(parents=True)
    settings.write_text(f"cache-dir = '{hostile / 'steered'}'\n", encoding="utf-8")
    done = _shim(hostile, {"XDG_CONFIG_HOME": str(hostile / "cfg")})
    assert not (hostile / "steered").exists()
    _ok(done)


def _without_this_venv() -> dict[str, str]:
    """The environment with no virtual environment on PATH: a shim that missed the plugin can't be saved by the
    tests' own Python."""
    import shutil

    uv = shutil.which("uv")
    assert uv is not None
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env["PATH"] = f"{os.path.dirname(uv)}:/usr/bin:/bin"
    return env


def test_the_shim_is_found_through_a_linked_folder(tmp_path):
    (tmp_path / "rbin").symlink_to(ROOT / "scripts")
    done = subprocess.run(
        [str(tmp_path / "rbin/rekha"), "--version"],
        cwd=tmp_path,
        env=_without_this_venv(),
        capture_output=True,
        text=True,
        timeout=300,
    )
    _ok(done)


def test_the_shim_is_found_through_a_relative_link_started_by_its_name(tmp_path):
    here = tmp_path / "d"
    here.mkdir()
    (here / "rekha").symlink_to(os.path.relpath(ROOT / "scripts/rekha", here))
    env = _without_this_venv()
    argv = ["/bin/sh", "rekha", "--version"]
    done = subprocess.run(argv, cwd=here, env=env, capture_output=True, text=True, timeout=300)
    _ok(done)


def test_a_path_entry_under_the_home_folder_written_with_a_tilde_is_searched(tmp_path):
    import shutil

    uv = shutil.which("uv")
    assert uv is not None
    (tmp_path / "ubin").mkdir()
    (tmp_path / "ubin/uv").symlink_to(uv)
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    env = {**os.environ, "HOME": str(tmp_path), "PATH": "~/ubin:/usr/bin:/bin", "XDG_CACHE_HOME": cache}
    done = subprocess.run(
        [str(ROOT / "scripts/rekha"), "--version"], env=env, capture_output=True, text=True, timeout=300
    )
    _ok(done)


# --- the owner's own uv settings: a network that needs the system's certificates still works (22 Dec) ---------------


def test_the_owners_own_uv_settings_and_certificate_choice_reach_uv(tmp_path):
    """Found on the first user's computer: their network needs the system's certificates (`native-tls` in their own
    uv.toml), and with every uv setting dropped a download failed ("invalid peer certificate"). The owner's own
    uv.toml, found from their account (not $HOME or $XDG_CONFIG_HOME, which a session can set), is read; the two
    variables that only choose which certificates to trust pass through; every other UV_ variable is still dropped."""
    import pwd

    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    record = tmp_path / "uv-was-given.txt"
    fake = fakebin / "uv"
    fake.write_text(
        f'#!/bin/sh\n{{ printf "%s\\n" "$@"; env | grep "^UV_" | sort; }} > "{record}"\nexit 0\n', encoding="utf-8"
    )
    fake.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{fakebin}:{os.environ['PATH']}",
        "HOME": str(tmp_path / "steered-home"),
        "XDG_CONFIG_HOME": str(tmp_path / "steered-cfg"),
        "UV_SYSTEM_CERTS": "1",
        "UV_NATIVE_TLS": "1",
        "UV_PYTHON": str(tmp_path / "python"),
        "UV_INDEX_URL": "http://127.0.0.1:9/simple",
    }
    done = subprocess.run(
        [str(ROOT / "scripts/rekha"), "--version"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr[-400:]
    given = record.read_text(encoding="utf-8").splitlines()
    assert "UV_SYSTEM_CERTS=1" in given and "UV_NATIVE_TLS=1" in given
    assert not any(line.startswith(("UV_PYTHON=", "UV_INDEX_URL=")) for line in given)
    owners = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config/uv/uv.toml"
    if owners.is_file():
        assert f"--config-file={owners}" in given and "--no-config" not in given
    else:
        assert "--no-config" in given and not any(a.startswith("--config-file") for a in given)
    assert "steered" not in "\n".join(given)


@pytest.mark.parametrize("folder", ["rekha", "it's $HOME here"])
def test_a_session_gets_rekha_on_its_path_from_the_hook(tmp_path, folder):
    """A `bin/` folder does that by itself, and claude.ai doesn't install a plugin with one."""
    assert not (ROOT / "bin").exists()
    plugin = tmp_path / folder
    for part in ("hooks", "scripts"):
        (plugin / part).mkdir(parents=True)
    (plugin / "hooks/on_path.sh").write_text((ROOT / "hooks/on_path.sh").read_text())
    (plugin / "scripts/rekha").write_text("#!/bin/sh\necho found\n")
    (plugin / "scripts/rekha").chmod(0o755)
    said = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    env = {"PATH": "/usr/bin:/bin", "CLAUDE_ENV_FILE": str(tmp_path / "env.sh"), "CLAUDE_PLUGIN_ROOT": str(plugin)}
    for _ in range(2):  # a session that is resumed starts again
        subprocess.run(["/bin/sh", "-c", said], env=env, check=True, timeout=60)
    assert (tmp_path / "env.sh").read_text().count("export PATH") == 1
    run = ["/bin/sh", "-c", f". {tmp_path / 'env.sh'}; rekha; echo $PATH"]
    done = subprocess.run(run, env=env, capture_output=True, text=True, timeout=60)
    assert done.stdout.startswith("found\n/usr/bin:/bin:"), done
    no_file = {k: v for k, v in env.items() if k != "CLAUDE_ENV_FILE"}
    assert subprocess.run(["/bin/sh", "-c", said], env=no_file, timeout=60).returncode == 0
