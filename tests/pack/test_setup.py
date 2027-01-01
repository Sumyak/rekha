import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.pack.conftest import TEMPLATES


def fake_bin(tmp: Path, **scripts: str) -> dict[str, str]:
    bindir = tmp / "bin"
    bindir.mkdir(exist_ok=True)
    for name, body in scripts.items():
        path = bindir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(tmp)}


def setup_repo(tmp: Path) -> Path:
    (tmp / "tools").mkdir(parents=True)
    for name in ("setup.py", "worktree_env.py", "stack.py", "stack.toml"):
        (tmp / "tools" / name).write_bytes((TEMPLATES / "tools" / name).read_bytes())
    (tmp / "docker-compose.yml").write_text("services: {}\n")
    return tmp


def run_setup(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/setup.py", *args], cwd=repo, env=env, text=True, capture_output=True, timeout=60
    )


def test_setup_explains_docker_down(tmp_path):
    repo = setup_repo(tmp_path)
    env = fake_bin(tmp_path, docker="echo 'Cannot connect to the Docker daemon' >&2; exit 1", uv="exit 0")
    done = run_setup(repo, env, "--db-only")
    assert done.returncode == 1
    assert "Start Docker" in done.stderr
    assert "Traceback" not in done.stderr and "Cannot connect" not in done.stderr


def test_setup_without_docker_installed_says_install(tmp_path):
    repo = setup_repo(tmp_path)
    env = {"PATH": str(tmp_path / "empty"), "HOME": str(tmp_path)}
    done = run_setup(repo, env, "--db-only")
    assert done.returncode == 1 and "Install Docker" in done.stderr and "Traceback" not in done.stderr


def test_setup_names_the_variable_when_the_port_is_taken(tmp_path):
    import socket

    repo = setup_repo(tmp_path)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    port = sock.getsockname()[1]
    try:
        env = fake_bin(tmp_path, docker='case "$1" in info) exit 0;; compose) exit 0;; *) exit 0;; esac', uv="exit 0")
        env["APP_DB_PORT"] = str(port)
        done = run_setup(repo, env, "--db-only")
    finally:
        sock.close()
    assert done.returncode == 1
    assert "APP_DB_PORT" in done.stderr and str(port) in done.stderr and "Traceback" not in done.stderr


def test_setup_locks_only_when_no_lockfile(tmp_path):
    repo = setup_repo(tmp_path)
    log = tmp_path / "calls.log"
    docker = 'case "$1" in info) exit 0;; esac; exit 0'
    uv = f'echo "uv $*" >> {log}; exit 0'
    pnpm = f'echo "pnpm $*" >> {log}; exit 0'
    env = fake_bin(tmp_path, docker=docker, uv=uv, pnpm=pnpm, git="exit 0", node="echo v24.11.0")
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text("{}")
    (repo / "pyproject.toml").write_text("")
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stderr
    calls = log.read_text()
    assert "uv lock" in calls and "pnpm install --lockfile-only" in calls  # none existed: created once
    assert "uv sync --locked" in calls and "pnpm install --frozen-lockfile" in calls  # then installed locked
    log.write_text("")
    (repo / "uv.lock").write_text("")
    (repo / "pnpm-lock.yaml").write_text(FRONTEND_LOCK)
    assert run_setup(repo, env, "--no-db").returncode == 0
    calls = log.read_text()
    assert "uv lock" not in calls and "lockfile-only" not in calls
    assert "uv sync --locked" in calls and "pnpm install --frozen-lockfile" in calls


def test_setup_installs_git_hooks_only_if_pre_commit_config_exists(tmp_path):
    repo = setup_repo(tmp_path)
    log = tmp_path / "calls.log"
    # the stand-in git answers as git does in a repo: `rev-parse --show-toplevel` prints the repo's folder
    env = fake_bin(tmp_path, docker="exit 0", uv=f'echo "uv $*" >> {log}', git=f'echo "{repo}"')
    (repo / "pyproject.toml").write_text("")
    (repo / "uv.lock").write_text("")
    run_setup(repo, env, "--no-db")
    assert "pre-commit" not in log.read_text()
    log.write_text("")
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    run_setup(repo, env, "--no-db")
    assert "pre-commit install" in log.read_text()


def test_the_night_copy_sets_up_without_touching_the_git_hooks(tmp_path):
    """R099: git's hooks are shared by every folder of a repo, so the night run's copy (schedule.py) leaves them as the
    owner's folder installed them: hooks run by the copy's Python would break once `make nightly-off` removes it."""
    repo = setup_repo(tmp_path)
    log = tmp_path / "calls.log"
    env = fake_bin(tmp_path, docker="exit 0", uv=f'echo "uv $*" >> {log}', git=f'echo "{repo}"')
    (repo / "pyproject.toml").write_text("")
    (repo / "uv.lock").write_text("")
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    done = run_setup(repo, env, "--no-db", "--no-hooks")
    assert done.returncode == 0, done.stderr
    assert "uv sync" in log.read_text() and "pre-commit" not in log.read_text()


def test_setup_is_stdlib_only():
    import ast

    for name in ("setup.py", "verify.py", "worktree_env.py"):
        tree = ast.parse((TEMPLATES / "tools" / name).read_text())
        mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        assert mods <= set(sys.stdlib_module_names) | {"worktree_env", "stack"}, (
            name,
            mods - set(sys.stdlib_module_names),
        )
    assert os.path.exists(TEMPLATES / "tools" / "setup.py")


def bound_port() -> tuple[object, int]:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    return sock, sock.getsockname()[1]


def test_dev_names_the_variable_when_the_web_port_is_taken(tmp_path):
    repo = setup_repo(tmp_path)
    sock, port = bound_port()
    try:
        env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
        env["APP_WEB_PORT"] = str(port)
        done = run_setup(repo, env, "--dev")
    finally:
        sock.close()  # type: ignore[attr-defined]
    assert done.returncode == 1
    assert "APP_WEB_PORT" in done.stderr and str(port) in done.stderr and "Traceback" not in done.stderr


def test_dev_checks_the_frontend_port_too(tmp_path):
    repo = setup_repo(tmp_path)
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text("{}")
    sock, port = bound_port()
    try:
        env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
        env["APP_WEB_PORT"] = str(port - 1000)  # the frontend dev server runs 1000 above Django
        done = run_setup(repo, env, "--dev")
    finally:
        sock.close()  # type: ignore[attr-defined]
    assert done.returncode == 1
    assert "APP_WEB_PORT" in done.stderr and str(port) in done.stderr


def test_dev_passes_when_the_ports_are_free(tmp_path):
    repo = setup_repo(tmp_path)
    env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
    done = run_setup(repo, env, "--dev")
    assert done.returncode == 0, done.stderr


def test_make_dev_checks_the_ports_before_starting(rendered):
    text = (rendered("min-low") / "Makefile").read_text()
    recipe = text.split("\ndev:\n", 1)[1].split("\n\n", 1)[0]
    assert "tools/setup.py --dev" in recipe and "--db-only" not in recipe


# --- a normal Mac: no pnpm, no corepack, Node from Homebrew (the try's findings 2, 3, 7, 8) -----------------

PNPM_PIN = "12.27.0"
ROOT_PACKAGE = json.dumps({"name": "app-workspace", "packageManager": f"pnpm@{PNPM_PIN}", "engines": {"node": ">=24"}})
FRONTEND_LOCK = "lockfileVersion: '9.0'\n\nimporters:\n\n  frontend:\n    dependencies: {}\n"
# What any pnpm 12 command run in a fresh render writes before setup: only its own packageManagerDependencies.
PARTIAL_LOCK = (
    "lockfileVersion: '9.0'\n\nimporters:\n\n  .:\n    configDependencies: {}\n    packageManagerDependencies:\n"
    f"      pnpm:\n        specifier: {PNPM_PIN}\n        version: {PNPM_PIN}\n"
)


def frontend_repo(tmp: Path) -> Path:
    repo = setup_repo(tmp)
    (repo / "package.json").write_text(ROOT_PACKAGE)
    (repo / "frontend").mkdir()
    (repo / "frontend" / "package.json").write_text("{}")
    (repo / "pyproject.toml").write_text("")
    (repo / "uv.lock").write_text("")
    return repo


def pnpm_script(log: Path, version: str = PNPM_PIN) -> str:
    """A stand-in pnpm: logs each call (and where it ran), answers --version with `version`."""
    return f'echo "pnpm $* @$(pwd)" >> {log}; [ "$1" = "--version" ] && echo {version}; exit 0'


# pnpm 12's `bin/pnpm` is a shebang-less placeholder until the native binary is linked over it (pnpm's own
# install script does that). A shell runs the placeholder, but a program that starts it itself (Python's
# subprocess, on macOS) gets "Exec format error".
PLACEHOLDER = "# pnpm's native binary replaces this file during installation"


def npm_script(log: Path, *, native: bool = True) -> str:
    """A stand-in npm, laying files out as the real one does for `npm install --global --prefix DIR pnpm@V`:
    the wrapper in DIR/lib/node_modules/pnpm with its four placeholder files, the machine's native binary in
    the wrapper's node_modules/@pnpm/exe.<os>-<arch>/ (unless `native` is off), and DIR/bin/pnpm linked to the
    wrapper's `pnpm`. pnpm's install script, which links the native binary over the placeholders, runs only
    when npm is neither told --ignore-scripts nor blocking install scripts itself (NPM_BLOCKS_SCRIPTS=1, the
    default npm 11.21 announces with its "install scripts not yet covered by allowScripts" warning)."""
    exe = 'mkdir -p "$w/node_modules/@pnpm/exe.test-arch"\n' + (
        f"printf '%s\\n' '#!/bin/sh' '{pnpm_script(log)}' > \"$w/node_modules/@pnpm/exe.test-arch/pnpm\"\n"
        'chmod +x "$w/node_modules/@pnpm/exe.test-arch/pnpm"\n'
    )
    return (
        f'echo "npm $*" >> {log}\n'
        'prefix=""; scripts=1; [ -n "$NPM_BLOCKS_SCRIPTS" ] && scripts=0\n'
        'while [ $# -gt 0 ]; do [ "$1" = "--prefix" ] && prefix="$2"\n'
        '[ "$1" = "--ignore-scripts" ] && scripts=0; shift; done\n'
        'w="$prefix/lib/node_modules/pnpm"; mkdir -p "$prefix/bin" "$w"\n'
        f'for name in pnpm pn pnpx pnx; do rm -f "$w/$name"; echo "{PLACEHOLDER}" > "$w/$name"; '
        'chmod +x "$w/$name"; done\n'
        + (exe if native else "")
        + '[ "$scripts" = 1 ] && [ -f "$w/node_modules/@pnpm/exe.test-arch/pnpm" ] && '
        'for name in pnpm pn pnpx pnx; do ln -f "$w/node_modules/@pnpm/exe.test-arch/pnpm" "$w/$name"; done\n'
        'ln -sf ../lib/node_modules/pnpm/pnpm "$prefix/bin/pnpm"'
    )


def pnpm_home(tmp: Path, version: str) -> Path:
    """tools/worktree_env.py's `pnpm_home` under `mac_env`'s cache folder."""
    import platform

    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(machine, machine)
    return tmp / "cache" / "rekha" / "tools" / f"pnpm-{version}-{sys.platform}-{arch}"


def mac_env(tmp: Path, log: Path, *, node: str = "v26.15.0", pnpm: bool = False, native: bool = True) -> dict[str, str]:
    scripts = {
        "docker": "exit 0",
        "uv": f'echo "uv $*" >> {log}; exit 0',
        "node": f"echo {node}",
        "npm": npm_script(log, native=native),
    }
    if pnpm:
        scripts["pnpm"] = pnpm_script(log)
    env = fake_bin(tmp, **scripts)
    env["XDG_CACHE_HOME"] = str(tmp / "cache")
    return env


def test_setup_installs_the_pinned_pnpm_itself_when_there_is_none(tmp_path):
    """Homebrew's Node 26 has no corepack, so `packageManager` alone gives no pnpm: setup installs the pin with
    npm into Rekha's tool folder (outside the repo, shared by worktrees) and runs it from there."""
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    done = run_setup(repo, mac_env(tmp_path, log), "--no-db")
    assert done.returncode == 0, done.stderr
    calls = log.read_text()
    home = tmp_path / "cache" / "rekha" / "tools"
    [npm] = [line for line in calls.splitlines() if line.startswith("npm ")]
    assert f"pnpm@{PNPM_PIN}" in npm and "--global" in npm and f"--prefix {home}/pnpm-{PNPM_PIN}-" in npm
    # Review: no install script runs. Setup links pnpm's native binary over the placeholder itself.
    assert "--ignore-scripts" in npm
    assert "pnpm install --frozen-lockfile" in calls  # and the installed pnpm is the one setup then runs
    assert "isn't installed" not in done.stderr


def test_setup_gets_a_pnpm_that_starts_from_an_npm_that_runs_no_install_scripts(tmp_path):
    """Review: npm 11.21 warns that pnpm's install script is "not yet covered by allowScripts", the default it
    is moving to. With the script not run, `bin/pnpm` stays a placeholder a program can't start; setup must not
    depend on it."""
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    done = run_setup(repo, mac_env(tmp_path, log) | {"NPM_BLOCKS_SCRIPTS": "1"}, "--no-db")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "pnpm install --frozen-lockfile" in log.read_text()
    home = pnpm_home(tmp_path, PNPM_PIN)
    started = subprocess.run([str(home / "bin" / "pnpm"), "--version"], text=True, capture_output=True, cwd=tmp_path)
    assert started.stdout.strip() == PNPM_PIN  # a program can start it: the native binary, not the placeholder


def test_setup_says_so_when_npm_brought_no_native_pnpm_for_this_machine(tmp_path):
    """Review: when npm's install holds no native binary where pnpm puts it, setup says what to do, and doesn't
    blame the network."""
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    done = run_setup(repo, mac_env(tmp_path, log, native=False), "--no-db")
    assert done.returncode == 1 and "Traceback" not in done.stderr
    assert "no native pnpm" in done.stderr and "https://pnpm.io/installation" in done.stderr
    assert "network" not in done.stderr


def test_setup_installs_again_over_a_pnpm_that_cant_start(tmp_path):
    """A pnpm left as its placeholder (an install with its script skipped) is installed again, not used."""
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    env = mac_env(tmp_path, log)
    home = pnpm_home(tmp_path, PNPM_PIN)
    (home / "bin").mkdir(parents=True)
    (home / "bin" / "pnpm").write_text(f"{PLACEHOLDER}\n{pnpm_script(log)}\n")
    (home / "bin" / "pnpm").chmod(0o755)
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stdout + done.stderr
    assert len([line for line in log.read_text().splitlines() if line.startswith("npm ")]) == 1


def test_setup_uses_the_installed_pnpm_again_without_installing_it_twice(tmp_path):
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    env = mac_env(tmp_path, log)
    assert run_setup(repo, env, "--no-db").returncode == 0
    log.write_text("")
    assert run_setup(repo, env, "--no-db").returncode == 0
    calls = log.read_text()
    assert not [c for c in calls.splitlines() if c.startswith("npm ")] and "pnpm install --frozen-lockfile" in calls


def test_setup_keeps_a_pnpm_on_the_path_when_it_is_the_pinned_version(tmp_path):
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    done = run_setup(repo, mac_env(tmp_path, log, pnpm=True), "--no-db")
    assert done.returncode == 0, done.stderr
    calls = log.read_text().splitlines()
    assert not [c for c in calls if c.startswith("npm ")]
    # its version is asked outside the repo: pnpm 12 run in the repo writes a partial lockfile (finding 7)
    [version] = [c for c in calls if c.startswith("pnpm --version")]
    assert f"@{repo}" not in version


def test_setup_refuses_a_tool_folder_make_cant_carry_before_installing_there(tmp_path):
    """Review: with a space (or `$`, `#`, `:`) in the tool folder's path `make` can't put the installed pnpm on
    PATH, so `make dev` would fail later with "pnpm: command not found". Setup says so first."""
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    env = mac_env(tmp_path, log) | {"REKHA_TOOLS_DIR": str(tmp_path / "my tools")}
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 1 and "Traceback" not in done.stderr
    assert "REKHA_TOOLS_DIR" in done.stderr and "my tools" in done.stderr
    assert not [line for line in log.read_text().splitlines() if line.startswith("npm ")]


def test_setup_says_which_node_it_found_and_which_it_needs(tmp_path):
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    done = run_setup(repo, mac_env(tmp_path, log, node="v22.11.0"), "--no-db")
    assert done.returncode == 1
    assert "Node 22.11.0" in done.stderr and "Node 24 or newer" in done.stderr and "Traceback" not in done.stderr
    assert "LTS" not in done.stderr  # the rendered engines (>=24) are the rule: Node 26 is fine


def test_setup_without_node_says_how_to_get_it_and_never_sends_you_back_to_setup(tmp_path):
    repo = frontend_repo(tmp_path)
    env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 1 and "Install Node 24 or newer" in done.stderr, done.stderr
    assert "pnpm" not in done.stderr.split("Fix:")[-1]  # the fix is Node; setup gets pnpm itself after that


CHROME = 'case "$*" in *"playwright install"*) echo "blocked" >&2; exit 1;; esac; exit 0'


def test_a_browser_that_cant_be_downloaded_is_no_failure_where_a_chrome_is_there(tmp_path):
    repo = frontend_repo(tmp_path)
    (repo / "package.json").write_text("{}")
    (repo / "frontend/playwright.config.ts").write_text("")
    env = fake_bin(tmp_path, docker="exit 0", uv="exit 0", pnpm=CHROME, git="exit 0", node="echo v24.11.0")
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 1 and "playwright install chromium` failed" in done.stderr
    chrome = tmp_path / "bin" / "docker"  # any file there
    assert run_setup(repo, env | {"CHROME_PATH": str(chrome)}, "--no-db").returncode == 1  # not on a person's own
    done = run_setup(repo, env | {"CHROME_PATH": str(chrome), "CLAUDE_CODE_REMOTE": "true"}, "--no-db")
    assert done.returncode == 0 and f"use {chrome}" in done.stdout, done.stderr


def test_the_git_hooks_are_in_before_a_later_step_can_fail(tmp_path):
    """Work goes on after a failed setup: in a cloud session the browser's download is refused, for one."""
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    env = fake_bin(tmp_path, docker="exit 0", uv=f'echo "uv $*" >> {log}', git=f'echo "{repo}"', node="echo v22.1.0")
    assert run_setup(repo, env, "--no-db").returncode == 1
    assert "pre-commit install" in log.read_text()


def test_git_hooks_set_to_another_folder_are_said_after_everything_else_is_in(tmp_path):
    repo = frontend_repo(tmp_path)
    log = tmp_path / "calls.log"
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    uv = f'echo "uv $*" >> {log}; case "$*" in *"pre-commit install"*) exit 1;; esac'
    env = mac_env(tmp_path, log) | fake_bin(tmp_path, uv=uv, git=f'echo "{repo}"')
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 1 and "pre-commit install" in done.stderr
    assert "pnpm install --frozen-lockfile" in log.read_text()


def test_the_push_hook_goes_in_and_a_persons_own_stays(tmp_path):
    repo = setup_repo(tmp_path)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    env = fake_bin(tmp_path, docker="exit 0", uv="exit 0")
    hook = repo / ".git/hooks/pre-push.legacy"
    for _ in range(2):  # again over its own
        assert run_setup(repo, env, "--no-db").returncode == 0
        assert "tools/ask_guard.py --push" in hook.read_text() and os.access(hook, os.X_OK)
    hook.write_text("#!/bin/sh\ngit lfs pre-push\n")
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0 and "hook of your own" in done.stdout and "lfs" in hook.read_text()


def test_in_a_cloud_session_setup_starts_docker_and_nowhere_else(tmp_path):
    repo = setup_repo(tmp_path)
    up = tmp_path / "up"
    docker = f'[ "$1" != info ] || [ -e {up} ]'
    env = fake_bin(tmp_path, docker=docker, dockerd=f"touch {up}", uv="exit 0")
    done = run_setup(repo, env, "--db-only")
    assert done.returncode == 1 and "Start Docker" in done.stderr and not up.exists()  # theirs to start
    done = run_setup(repo, env | {"CLAUDE_CODE_REMOTE": "true"}, "--db-only")
    assert done.returncode == 0 and up.exists() and "starting Docker" in done.stdout, done.stderr


def test_a_partial_lockfile_from_an_early_pnpm_command_is_resolved_not_trusted(tmp_path):
    repo = frontend_repo(tmp_path)
    (repo / "pnpm-lock.yaml").write_text(PARTIAL_LOCK)
    log = tmp_path / "calls.log"
    done = run_setup(repo, mac_env(tmp_path, log, pnpm=True), "--no-db")
    assert done.returncode == 0, done.stderr
    calls = log.read_text()
    assert "pnpm install --lockfile-only" in calls and "pnpm install --frozen-lockfile" in calls
    log.write_text("")
    (repo / "pnpm-lock.yaml").write_text(FRONTEND_LOCK)  # a real one: the frontend's importer is in it
    assert run_setup(repo, mac_env(tmp_path, log, pnpm=True), "--no-db").returncode == 0
    assert "lockfile-only" not in log.read_text()


def test_in_ci_setup_resolves_nothing_so_a_stripped_lockfile_fails_the_pull_request(tmp_path):
    """Review (R-LOCK): CI checks out what is committed. A pull request that commits pnpm-lock.yaml without
    the frontend's entry (or drops a lockfile) must not get a fresh, unlocked resolution and a green check."""
    repo = frontend_repo(tmp_path)
    (repo / "pnpm-lock.yaml").write_text(PARTIAL_LOCK)
    log = tmp_path / "calls.log"
    done = run_setup(repo, mac_env(tmp_path, log, pnpm=True) | {"CI": "true"}, "--no-db")
    assert done.returncode == 1 and "Traceback" not in done.stderr
    assert "pnpm-lock.yaml" in done.stderr and "commit" in done.stderr
    assert "lockfile-only" not in log.read_text() and "frozen-lockfile" not in log.read_text()
    (repo / "pnpm-lock.yaml").write_text(FRONTEND_LOCK)
    (repo / "uv.lock").unlink()
    log.write_text("")
    done = run_setup(repo, mac_env(tmp_path, log, pnpm=True) | {"CI": "true"}, "--no-db")
    assert done.returncode == 1 and "uv.lock" in done.stderr and "commit" in done.stderr
    assert "uv lock" not in log.read_text() and "uv sync" not in log.read_text()
    # with both committed, CI installs locked as before
    (repo / "uv.lock").write_text("")
    log.write_text("")
    done = run_setup(repo, mac_env(tmp_path, log, pnpm=True) | {"CI": "true"}, "--no-db")
    assert done.returncode == 0, done.stderr
    assert "uv sync --locked" in log.read_text() and "pnpm install --frozen-lockfile" in log.read_text()


def test_setup_makes_the_folder_a_git_repo_first_so_the_hooks_go_in_the_first_time(tmp_path):
    repo = setup_repo(tmp_path / "app")
    (repo / "pyproject.toml").write_text("")
    (repo / "uv.lock").write_text("")
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    log = tmp_path / "calls.log"
    env = fake_bin(tmp_path, docker="exit 0", uv=f'echo "uv $*" >> {log}')
    env |= {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stderr
    assert (repo / ".git").is_dir() and "pre-commit install" in log.read_text()
    head = subprocess.run(["git", "symbolic-ref", "HEAD"], cwd=repo, text=True, capture_output=True, env=env)
    assert head.stdout.strip() == "refs/heads/main"  # grants and R-MIGR read `main`
    assert "Run `make setup` again" not in done.stdout + done.stderr


def test_setup_ends_by_saying_to_trust_the_folder_in_claude_code(tmp_path):
    """Claude Code ignores the repo's settings, the guard with them, until the folder is trusted."""
    repo = setup_repo(tmp_path)
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text("{}")
    env = fake_bin(tmp_path, docker="exit 0", uv="exit 0", git="exit 1")
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stderr
    last = done.stdout.strip().splitlines()[-2:]
    assert "`claude`" in last[-1] and "trust" in last[-1] and "guard" in last[-1], last
    cloud = run_setup(repo, env | {"CLAUDE_CODE_REMOTE": "true"}, "--no-db").stdout.strip().splitlines()[-1]
    assert "the guard may be off here" in cloud and "--here" in cloud  # nobody is asked to trust a folder there


def test_setup_says_that_each_other_agent_program_needs_trust(tmp_path):
    repo = setup_repo(tmp_path)
    env = fake_bin(tmp_path, docker="exit 0", uv="exit 0", git=f'echo "{repo}"')
    assert "Codex" not in run_setup(repo, env, "--no-db").stdout  # a repo without that adapter
    (repo / ".codex").mkdir()
    (repo / ".codex/hooks.json").write_text("{}")
    assert "`/hooks`" in run_setup(repo, env, "--no-db").stdout
    assert "Codex" not in run_setup(repo, env | {"CLAUDE_CODE_REMOTE": "true"}, "--no-db").stdout


# --- a database of this folder's own, whatever else is on the computer ---------------------------------------------


def worktree_env(repo: Path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("_this_repos_env", repo / "tools/worktree_env.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses looks its own module up
    spec.loader.exec_module(module)
    return module


def test_a_taken_port_moves_this_folders_database_for_good(tmp_path):
    """The fix used to be `APP_DB_PORT=... make dev`: the next command went back to the taken port, and took the
    running database down on the way."""
    import socket

    repo = setup_repo(tmp_path / "shop")
    tool = worktree_env(repo)
    taken = tool.derive("shop").db_port
    log = tmp_path / "calls.log"
    env = fake_bin(tmp_path, docker=f'echo "$APP_DB_PORT $*" >> {log}; exit 0', uv="exit 0")
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", taken))
        sock.listen()
        first = run_setup(repo, env, "--db-only")
        again = run_setup(repo, env, "--db-only")
    assert first.returncode == 1 and f"Port {taken}" in first.stderr and "same command again" in first.stderr
    assert again.returncode == 0, again.stderr
    now = tool.of(repo).db_port
    assert now != taken and f"{now} compose up" in log.read_text() and f"{taken} compose up" not in log.read_text()
    assert tool.of(repo).db_name == tool.derive("shop").db_name  # the data stays where it is
    assert run_setup(repo, env, "--db-only").returncode == 0 and tool.of(repo).db_port == now  # kept once it is free


@pytest.mark.parametrize("other_is_there", [True, False])
def test_another_projects_folder_of_the_same_name_keeps_its_database(tmp_path, other_is_there):
    """`~/crm/fix-login` and `~/shop/fix-login` had one database: each migrated, and filled, the other's."""
    repo, other = setup_repo(tmp_path / "shop/fix-login"), tmp_path / "crm/fix-login"
    if other_is_there:
        other.mkdir(parents=True)
    tool = worktree_env(repo)
    plain = tool.derive("fix-login")
    log = tmp_path / "calls.log"
    docker = f'echo "$COMPOSE_PROJECT_NAME $*" >> {log}\n'
    docker += f'case "$*" in "ps --all"*={plain.compose_project}\\ *) echo {other};; esac'
    env = fake_bin(tmp_path, docker=docker, uv="exit 0")
    first = run_setup(repo, env, "--db-only")
    if not other_is_there:  # this folder itself, moved here since: its data comes along
        assert first.returncode == 0 and tool.of(repo) == plain
        return
    assert first.returncode == 1 and str(other) in first.stderr and "same command again" in first.stderr
    assert run_setup(repo, env, "--db-only").returncode == 0
    mine = tool.of(repo)
    assert mine.db_name != plain.db_name and f"{mine.compose_project} compose up" in log.read_text()
    assert f"{plain.compose_project} compose up" not in log.read_text()


def test_the_whole_setup_goes_on_with_the_database_it_settled_on(tmp_path):
    repo, other = setup_repo(tmp_path / "shop/fix-login"), tmp_path / "crm/fix-login"
    other.mkdir(parents=True)
    (repo / "uv.lock").write_text("")
    (repo / "backend").mkdir()
    (repo / "backend/manage.py").write_text("")
    tool = worktree_env(repo)
    plain = tool.derive("fix-login")
    log = tmp_path / "calls.log"
    docker = f'case "$*" in "ps --all"*={plain.compose_project}\\ *) echo {other};; esac'
    env = fake_bin(tmp_path, docker=docker, uv=f'echo "$APP_DB_NAME $*" >> {log}', git=f'echo "{repo}"')
    made = {  # as `make` hands them over
        "APP_DB_NAME": plain.db_name,
        "APP_DB_PORT": str(plain.db_port),
        "APP_WEB_PORT": str(plain.web_port),
        "COMPOSE_PROJECT_NAME": plain.compose_project,
    }
    done = run_setup(repo, env | made)
    assert done.returncode == 0, done.stderr
    assert f"{tool.of(repo).db_name} run python backend/manage.py migrate" in log.read_text()
    assert f"{plain.db_name} run python backend/manage.py migrate" not in log.read_text()


def test_a_folder_keeps_its_database_when_docker_forgot_who_made_it(tmp_path):
    """After `docker compose down` another folder of the same name started it: the first one was told it never was
    its own, and got an empty one."""
    repo, other = setup_repo(tmp_path / "shop/fix-login"), tmp_path / "crm/fix-login"
    other.mkdir(parents=True)
    tool = worktree_env(repo)
    assert run_setup(repo, fake_bin(tmp_path, docker="exit 0", uv="exit 0"), "--db-only").returncode == 0
    env = fake_bin(tmp_path, docker=f'case "$*" in "ps --all"*) echo {other};; esac', uv="exit 0")
    done = run_setup(repo, env, "--db-only")
    assert done.returncode == 0, done.stderr
    assert tool.of(repo) == tool.derive("fix-login")


def test_a_taken_port_never_changes_a_name_set_in_the_shell(tmp_path):
    import socket

    repo = setup_repo(tmp_path / "shop")
    (repo / "backend").mkdir()
    (repo / "backend/manage.py").write_text("")
    (repo / "uv.lock").write_text("")
    log = tmp_path / "calls.log"
    env = fake_bin(
        tmp_path,
        docker=f'echo "$COMPOSE_PROJECT_NAME $*" >> {log}',
        uv=f'echo "$APP_DB_NAME $*" >> {log}',
        git=f'echo "{repo}"',
    )
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", worktree_env(repo).derive("shop").db_port))
        sock.listen()
        done = run_setup(repo, env | {"COMPOSE_PROJECT_NAME": "myproj", "APP_DB_NAME": "mydb"})
    assert done.returncode == 0, done.stderr
    assert "myproj compose up" in log.read_text() and "mydb run python backend/manage.py migrate" in log.read_text()


def test_setup_finds_the_node_the_person_has(tmp_path):
    """`uv run` puts its Python's folder first on PATH. Before the repo has a .venv that was /usr/local/bin, where an
    old Node sat, and the first `make setup` asked for a Node that was there."""
    repo = frontend_repo(tmp_path)
    code = """
import os, sys
sys.path.insert(0, "tools")
import setup
python = os.path.dirname(sys.executable)
def first(path): return setup.as_started({"PATH": path.replace("PY", python)})["PATH"].replace(python, "PY")
sys.prefix = sys.base_prefix
print(first("PY:/new:PY"), first("PY:/new"), first("/new:/usr/bin"), first("PY"))
sys.prefix = "/repo/.venv"
print(first("PY:/new"))
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=repo, capture_output=True, text=True, timeout=60)
    assert done.stdout.split() == ["/new:PY", "/new:PY", "/new:/usr/bin", "PY", "PY:/new"], done.stderr
