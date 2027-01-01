#!/usr/bin/env python3
"""Set up this worktree: install the locked dependencies, start Postgres, migrate, install git hooks.

    tools/setup.py             everything
    tools/setup.py --db-only   only make sure the database is running (what `make test` calls)
    tools/setup.py --dev       the database, and the ports `make dev` serves on are free
    tools/setup.py --no-db     everything except the database
    tools/setup.py --no-hooks  everything except the git hooks (the night run's copy: git's hooks are shared by every
                               folder of the repo, and stay as the owner's folder installed them)

A lockfile is created only when there is none yet (so the first setup works from a fresh render);
after that installs are always locked. A folder that isn't a git repo yet becomes one first (`git init -b
main`), so the git hooks go in on the first run. The pnpm that package.json pins is installed with npm into
Rekha's tool folder outside the repo when it isn't on PATH already (Node 25 and later have no corepack).
Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(Path(__file__).resolve().parent))
import stack  # noqa: E402
import worktree_env  # noqa: E402

HOW = {
    "uv": "Install uv: https://docs.astral.sh/uv/getting-started/installation/",
    "pnpm": "Install pnpm: https://pnpm.io/installation",
    "docker": "Install Docker: https://docs.docker.com/get-docker/",
    "npm": "npm comes with Node: install Node again from https://nodejs.org/en/download (or `brew install node`)",
}


class SetupError(Exception):
    """Something to tell the person in plain words (no traceback)."""


def as_started(env: dict[str, str]) -> dict[str, str]:
    """PATH as the person has it. `uv run` puts the folder of the Python it starts first, and until this repo has its
    own .venv that is a shared one, like /usr/local/bin or Homebrew's: an old Node there hid the newer one."""
    first, _, rest = env.get("PATH", "").partition(os.pathsep)
    shared = sys.prefix == sys.base_prefix
    if not (first and rest and shared) or os.path.realpath(first) != os.path.realpath(os.path.dirname(sys.executable)):
        return env
    return {**env, "PATH": rest if first in rest.split(os.pathsep) else f"{rest}{os.pathsep}{first}"}


def need(tool: str) -> None:
    if shutil.which(tool) is None:
        raise SetupError(f"`{tool}` isn't installed. Fix: {HOW[tool]}, then run `make setup` again.")


def run(env: dict[str, str], *argv: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=ROOT, env=env, text=True, capture_output=capture, check=False)


def step(env: dict[str, str], what: str, *argv: str) -> None:
    print(f"setup: {what}", flush=True)
    if run(env, *argv).returncode != 0:
        raise SetupError(f"`{' '.join(argv)}` failed (see above). Fix that, then run `make setup` again.")


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def docker_runs(env: dict[str, str]) -> bool:
    return run(env, "docker", "info", capture=True).returncode == 0


def start_docker(env: dict[str, str]) -> bool:
    """A cloud session has Docker, stopped, and nobody there to open it: setup starts it. Never on a person's own
    computer, where Docker is theirs to start."""
    if not worktree_env.in_cloud() or shutil.which("dockerd", path=env.get("PATH")) is None:
        return False
    print("setup: starting Docker (a cloud session doesn't start it by itself)", flush=True)
    log = Path(tempfile.gettempdir()) / "rekha-dockerd.log"
    with log.open("ab") as out:
        subprocess.Popen(["dockerd"], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
    for _ in range(60):
        if docker_runs(env):
            return True
        time.sleep(0.5)
    print(f"setup: Docker didn't start within 30 seconds; it says why in {log}", flush=True)
    return False


PROJECT = "com.docker.compose.project"


def made_by(env: dict[str, str]) -> Path | None:
    """Another folder on this computer whose database has this one's name, or None."""
    argv = ("docker", "ps", "--all", "--filter", f"label={PROJECT}={env['COMPOSE_PROJECT_NAME']}", "--format")
    said = run(env, *argv, f'{{{{.Label "{PROJECT}.working_dir"}}}}', capture=True).stdout
    folders = [Path(line.strip()) for line in said.splitlines() if line.strip()]
    return next((f for f in folders if f.is_dir() and not f.samefile(ROOT)), None)


def settle_database(env: dict[str, str]) -> str | None:
    """Give this folder a database name or a port of its own where the ones from its name are another's. What was
    settled, in words, or None. What somebody set in their shell is never changed."""
    own, plain = worktree_env.of(ROOT), worktree_env.derive(ROOT.name)
    if (
        env["COMPOSE_PROJECT_NAME"] == own.compose_project == plain.compose_project
        and not worktree_env.owns_database(ROOT)
        and (other := made_by(env)) is not None
    ):
        name = f"{ROOT.name}-{hashlib.sha256(str(ROOT).encode()).hexdigest()[:6]}"
        worktree_env.settle(ROOT, name=name, db_port=worktree_env.derive(name).db_port)
        return f"The database this folder's name gives belongs to {other}, so this folder now has one of its own"
    port = int(env["APP_DB_PORT"])
    at = run(env, "docker", "compose", "port", "db", "5432", capture=True).stdout.strip()
    if at.endswith(f":{port}") or not port_in_use(port):
        return None
    if port != own.db_port:
        raise SetupError(
            f"Port {port} is already used by something else, so the database can't start. Fix: APP_DB_PORT is set in "
            "this shell; `unset APP_DB_PORT`, or set it to a free port."
        )
    taken = {port}
    while port_in_use(free := worktree_env.derive(ROOT.name, taken).db_port):
        taken.add(free)
    worktree_env.settle(ROOT, db_port=free)
    return f"Port {port} is already used by something else, so this folder's database is on port {free} from now on"


def ensure_database(env: dict[str, str], *, alone: bool = True) -> dict[str, str]:
    """Postgres runs. Returns the environment to reach it with. `alone`: only the database was asked for, by a command
    that already holds the old name and port, so after a change that command has to start again."""
    need("docker")
    if not docker_runs(env) and not start_docker(env):
        raise SetupError(
            "Docker isn't running. Fix: Start Docker (open Docker Desktop), wait until it says it is running, "
            "then run `make setup` again."
        )
    before = worktree_env.of(ROOT)
    while settled := settle_database(env):
        if alone:
            raise SetupError(f"{settled}. Fix: run the same command again.")
        print(f"setup: {settled}", flush=True)
        now = worktree_env.of(ROOT)
        for name, old, new in (
            ("APP_DB_NAME", before.db_name, now.db_name),
            ("APP_DB_PORT", before.db_port, now.db_port),
            ("APP_WEB_PORT", before.web_port, now.web_port),
            ("COMPOSE_PROJECT_NAME", before.compose_project, now.compose_project),
        ):
            if env[name] == str(old):  # not one somebody set in their shell
                env = {**env, name: str(new)}
        before = now
    step(env, f"starting Postgres on port {env['APP_DB_PORT']}", "docker", "compose", "up", "-d", "--wait", "db")
    if env["COMPOSE_PROJECT_NAME"] == before.compose_project:
        with contextlib.suppress(OSError):  # a full disk: the database runs all the same
            worktree_env.settle(ROOT, project=before.compose_project)
    return env


FRONTEND_PORT_OFFSET = 1000  # the Makefile runs the frontend dev server this far above the API's server


def ensure_dev_ports_free(env: dict[str, str]) -> None:
    web = int(env["APP_WEB_PORT"])
    ports = [("the API's server", web)]
    if (ROOT / "frontend" / "package.json").exists():
        ports.append(("the frontend dev server", web + FRONTEND_PORT_OFFSET))
    for what, port in ports:
        if port_in_use(port):
            raise SetupError(
                f"Port {port} (for {what}) is already in use, perhaps by another `make dev`. "
                f"Fix: stop that, or set APP_WEB_PORT to a free port, for example `APP_WEB_PORT={web + 1} make dev`."
            )


def ensure_node(env: dict[str, str]) -> None:
    """Node is there and new enough for the app; setup installs pnpm itself after that."""
    major = worktree_env.node_needed(ROOT) or 0
    wanted = f"Node {major} or newer" if major else "Node"
    if shutil.which("node", path=env.get("PATH")) is None:
        raise SetupError(
            f"Node isn't installed, and the app needs it. Fix: Install {wanted} "
            "(https://nodejs.org/en/download, or `brew install node` on a Mac), then run `make setup` again."
        )
    done = run(env, "node", "--version", capture=True)
    found = done.stdout.strip().removeprefix("v")
    match = re.match(r"(\d+)\.", found)
    if done.returncode != 0 or match is None:
        raise SetupError(
            f"`node --version` didn't say a version ({done.stderr.strip() or found!r}). Fix: reinstall Node."
        )
    if int(match.group(1)) < major:
        raise SetupError(
            f"Node {found} found, but this repo needs {wanted} (package.json `engines`). "
            "Fix: install a newer Node (https://nodejs.org/en/download, or `brew upgrade node`), then run "
            "`make setup` again."
        )


def pnpm_version(env: dict[str, str], pnpm: str) -> str | None:
    """What a pnpm says it is. Asked outside the repo: pnpm 12 run here would act on `packageManager` and
    write a pnpm-lock.yaml holding only itself."""
    with tempfile.TemporaryDirectory() as away:
        try:
            done = subprocess.run([pnpm, "--version"], cwd=away, env=env, text=True, capture_output=True, check=False)
        except OSError:
            return None
    return done.stdout.strip() if done.returncode == 0 else None


PNPM_BINS = ("pnpm", "pn", "pnpx", "pnx")


def link_native_pnpm(home: Path) -> bool:
    """Put pnpm's native binary in place of the wrapper's placeholder files, as pnpm's own install script
    does on macOS and Linux, so that no install script has to run. npm has already chosen the binary for this
    machine: the one `@pnpm/exe.<os>-<arch>` package beside the wrapper. False when it isn't there."""
    wrapper = home / "lib" / "node_modules" / "pnpm"
    found = [
        binary
        for modules in (wrapper / "node_modules", wrapper.parent)
        for binary in sorted(modules.glob("@pnpm/exe.*/pnpm"))
        if binary.is_file()
    ]
    if len(found) != 1 or not wrapper.is_dir():
        return False
    for name in PNPM_BINS:
        place = wrapper / name
        if not place.exists() and name != "pnpm":
            continue
        fresh = wrapper / f"{name}.rekha-tmp"
        fresh.unlink(missing_ok=True)
        try:
            os.link(found[0], fresh)
        except OSError:  # another filesystem: a copy
            shutil.copyfile(found[0], fresh)
            fresh.chmod(0o755)
        fresh.replace(place)
    return True


def ensure_pnpm(env: dict[str, str]) -> dict[str, str]:
    """The pinned pnpm, first on PATH: the one setup installed before, the same version already on PATH, or
    installed now with npm into Rekha's tool folder (a user folder: no sudo, nothing global changes). Returns
    the environment to run it with."""
    version = worktree_env.pinned_pnpm(ROOT)
    if version is None:  # nothing pinned: any pnpm will do
        need("pnpm")
        return env
    home = worktree_env.pnpm_home(version)
    installed = home / "bin" / "pnpm"
    usable = worktree_env.usable_tools_home()
    if usable and installed.exists() and pnpm_version(env, str(installed)) == version:
        return worktree_env.with_tools(env, ROOT)
    found = shutil.which("pnpm", path=env.get("PATH"))
    if found and pnpm_version(env, found) == version:
        return env
    if not usable:
        raise SetupError(
            f"Setup installs pnpm {version} into Rekha's tool folder, {worktree_env.tools_home()}, but that path "
            "has a space, `$`, `#` or `:` in it, which `make` and PATH can't carry. Fix: set REKHA_TOOLS_DIR to a "
            "folder without them (for example `export REKHA_TOOLS_DIR=$HOME/.rekha-tools` in your shell's "
            "profile), then run `make setup` again."
        )
    if shutil.which("npm", path=env.get("PATH")) is None:
        raise SetupError(f"`npm` isn't installed, so setup can't install pnpm {version}. Fix: {HOW['npm']}.")
    print(f"setup: installing pnpm {version} (the version package.json pins) into {home}", flush=True)
    # No install script runs (--ignore-scripts): npm only downloads the exact version and its native binary,
    # each checked against the registry's sha512. pnpm's own script would link that binary over `bin/pnpm`, a
    # shebang-less placeholder a shell runs but a program can't start ("Exec format error"); setup does that
    # itself below, so it works whatever npm's rule for install scripts is.
    with tempfile.TemporaryDirectory() as away:  # npm reads no project settings from here
        done = subprocess.run(
            [
                *("npm", "install", "--global", "--prefix", str(home)),
                *("--ignore-scripts", "--no-fund", "--no-audit", f"pnpm@{version}"),
            ],
            cwd=away,
            env=env,
            text=True,
            check=False,
        )
    yourself = f"install pnpm {version} yourself (https://pnpm.io/installation), then run `make setup` again"
    if done.returncode != 0:
        raise SetupError(
            f"npm couldn't install pnpm {version} into {home} (see above). Fix: check your network, then run "
            f"`make setup` again; or {yourself}."
        )
    if not link_native_pnpm(home) or pnpm_version(env, str(installed)) != version:
        raise SetupError(
            f"npm installed pnpm {version} into {home}, but with no native pnpm for this machine that runs "
            f"(setup looks for one `@pnpm/exe.<os>-<arch>` package beside it). Fix: {yourself}."
        )
    return worktree_env.with_tools(env, ROOT)


def node_folders() -> list[str]:
    """The app's folders with npm packages of their own, as pnpm names them (`.` is the top one)."""
    found = [side["folder"] for side in stack.SIDES.values() if (ROOT / side["folder"] / "package.json").exists()]
    listed = json.loads((ROOT / "package.json").read_text(encoding="utf-8")) if (ROOT / "package.json").exists() else {}
    return found + (["."] if listed.get("dependencies") or listed.get("devDependencies") else [])


def unlocked(folders: list[str]) -> list[str]:
    """The folders pnpm-lock.yaml doesn't resolve. Any pnpm command run before the first setup leaves one holding
    only pnpm's own entry (`importers: .: packageManagerDependencies`), which a locked install refuses."""
    try:
        text = (ROOT / "pnpm-lock.yaml").read_text(encoding="utf-8")
    except OSError:
        return folders
    own = r"(?:\n    .*)*?\n    (?:devD|d)ependencies:"
    return [f for f in folders if not re.search(rf"^  '?{re.escape(f)}'?:{own if f == '.' else ''}", text, flags=re.M)]


def in_ci() -> bool:
    return os.environ.get("CI", "").lower() not in ("", "0", "false", "no")


def never_resolve_in_ci(lock: str, what: str, make: str) -> None:
    """R-LOCK: CI installs what the commit locks. A lockfile that is missing there, or holds no entry for
    {what}, was never committed, and resolving one now would pass versions nobody locked or reviewed."""
    if in_ci():
        raise SetupError(
            f"{lock} doesn't lock {what} in this commit, and CI resolves nothing itself. "
            f"Fix: run `{make}` on your machine and commit {lock}."
        )


def browser(env: dict[str, str]) -> None:
    """The browser the end-to-end tests use. Where its download is blocked (a cloud session's network lets only some
    addresses through) a Chrome that is already there does: CHROME_PATH, which frontend/playwright.config.ts reads."""
    print("setup: installing the browser the end-to-end tests use (Chromium; quick if it is already there)", flush=True)
    argv = ("pnpm", "--dir", "frontend", "exec", "playwright", "install", "chromium")
    chrome = env.get("CHROME_PATH", "")
    if not worktree_env.in_cloud() or not os.path.isfile(chrome):
        step(env, "downloading it", *argv)
    elif run(env, *argv, capture=True).returncode != 0:
        print(f"setup: it can't be downloaded here, so the end-to-end tests use {chrome}", flush=True)


def install_python(env: dict[str, str]) -> None:
    need("uv")
    if not (ROOT / "uv.lock").exists():
        never_resolve_in_ci("uv.lock", "the Python dependencies", "uv lock")
        step(env, "no uv.lock yet: resolving the Python dependencies once", "uv", "lock")
    step(env, "installing Python dependencies (locked)", "uv", "sync", "--locked")


def install_node(env: dict[str, str]) -> dict[str, str]:
    if folders := node_folders():
        ensure_node(env)
        env = ensure_pnpm(env)
        if missing := unlocked(folders):
            never_resolve_in_ci("pnpm-lock.yaml", f"the npm packages of {', '.join(missing)}", "make setup")
            step(env, "no pnpm-lock.yaml yet: resolving the npm packages once", "pnpm", "install", "--lockfile-only")
        step(env, "installing npm packages (locked)", "pnpm", "install", "--frozen-lockfile")
        if (ROOT / "frontend" / "playwright.config.ts").exists():
            browser(env)
    return env


SEMGREP = "tools/checks/scanners/semgrep"  # its own project, so none of its packages is in the app's


def scanners(env: dict[str, str]) -> None:
    """The secret scan's gitleaks (a pinned, sha256-checked download, kept outside the repo) and, where
    something is at stake, Semgrep in its own locked environment, .rekha/venvs/semgrep (R-SAST)."""
    if (ROOT / "tools" / "checks" / "secret_scan.toml").exists():
        step(
            env,
            "installing gitleaks for the secret scan (pinned; quick if it is already there)",
            "uv",
            "run",
            "python",
            "tools/checks/scanners.py",
            "install",
            "gitleaks",
        )
    if (ROOT / SEMGREP / "pyproject.toml").exists():
        own = {**env, "UV_PROJECT_ENVIRONMENT": str(ROOT / ".rekha" / "venvs" / "semgrep")}
        if not (ROOT / SEMGREP / "uv.lock").exists():
            step(own, "no uv.lock for Semgrep yet: resolving it once", "uv", "lock", "--project", SEMGREP)
        step(own, "installing Semgrep in its own environment (locked)", "uv", "sync", "--locked", "--project", SEMGREP)


def ensure_client(env: dict[str, str]) -> None:
    """The generated API client is committed once it exists; a fresh render has none, so make it now."""
    client = ROOT / "frontend" / "src" / "shared" / "api"
    if (ROOT / "frontend" / "package.json").exists() and not (client / "sdk.gen.ts").exists():
        step(env, "generating the API client from the API's schema", "uv", "run", "python", "-P", "tools/api.py")


# pre-commit's own hook runs this one first, with git's whole list of what is pushed.
PUSH_HOOK = """\
#!/bin/sh
# Written by `make setup`: an agent doesn't push to main, also where the guard doesn't run (tools/ask_guard.py).
exec uv run --no-project python -P .rekha/tools.pyz tools/ask_guard.py --push "$@"
"""


def push_hook(env: dict[str, str]) -> None:
    said = run(env, "git", "rev-parse", "--git-path", "hooks", capture=True).stdout.strip()
    path = ROOT / said / "pre-push.legacy"
    if (
        said
        and path.parent.is_dir()
        and (not path.exists() or "# Written by `make setup`" in path.read_text(errors="replace"))
    ):
        path.write_text(PUSH_HOOK, encoding="utf-8")
        path.chmod(0o755)
    elif said and path.exists():
        print(
            f"setup: you have a pre-push hook of your own ({path}), and it stays as it is. An agent's push to main is "
            "refused only by the guard then; to have both, let yours start tools/ask_guard.py --push too.",
            flush=True,
        )


def git_top(env: dict[str, str]) -> str | None:
    """The top folder of the git repo this folder is in, or None (not in one, or no git)."""
    if shutil.which("git", path=env.get("PATH")) is None:
        return None
    top = run(env, "git", "rev-parse", "--show-toplevel", capture=True)
    return top.stdout.strip() if top.returncode == 0 and top.stdout.strip() else None


def ensure_git_repo(env: dict[str, str]) -> None:
    """A folder in no git repo becomes one, on `main`, before anything is installed: the git hooks live in
    the repo, and the checks compare with `main`. A folder inside another repo is left alone."""
    if git_top(env) is not None or shutil.which("git", path=env.get("PATH")) is None:
        return
    print("setup: this folder isn't a git repo yet: making it one (git init -b main)", flush=True)
    if run(env, "git", "init", "-q", "-b", "main", capture=True).returncode != 0:
        print("setup: `git init` failed, so the git hooks can't go in. Fix: run `git init -b main` here.", flush=True)


def hooks(env: dict[str, str]) -> None:
    """The pre-commit and pre-push hooks (.pre-commit-config.yaml). They live in the git repo, which
    `ensure_git_repo` made at the start. A folder inside another repo gets none: `pre-commit install`
    would put them in that repo, for all of its commits."""
    if not (ROOT / ".pre-commit-config.yaml").exists():
        return
    top = git_top(env)
    if top is None:
        print("setup: not a git repo, so the git hooks aren't installed. Fix: run `git init -b main` here.", flush=True)
        return
    try:
        own_repo = os.path.samefile(top, ROOT)
    except OSError:
        own_repo = False
    if not own_repo:
        print(
            f"setup: this folder is inside another git repo ({top}), so the git hooks aren't "
            "installed: they would run for that whole repo. If this folder is meant to be its own repo, run "
            "`git init -b main` here, then `make setup` again.",
            flush=True,
        )
        return
    if run(env, "git", "rev-parse", "--verify", "-q", "refs/heads/main", capture=True).returncode != 0:
        branch = run(env, "git", "symbolic-ref", "--short", "-q", "HEAD", capture=True).stdout.strip()
        if branch != "main":
            print(
                "setup: there's no `main` branch yet, so the checks have nothing to compare "
                "with. Fix: commit on `main` first (`git switch -c main`), then branch from it.",
                flush=True,
            )
    step(
        env,
        "installing git hooks (pre-commit, pre-push)",
        "uv",
        "run",
        "pre-commit",
        "install",
        "--hook-type",
        "pre-commit",
        "--hook-type",
        "pre-push",
    )
    push_hook(env)


TRUST = (
    'setup: one more step, once: open `claude` in this folder. It asks whether you trust the folder, with "No, exit" '
    'marked: press the down arrow to "Yes, I trust this folder", then Enter (Enter alone closes it). Until then '
    "Claude Code ignores this repo's settings (.claude/settings.json), so its guard is off."
)
OTHERS = (
    "setup: Codex, Cursor, Gemini CLI and Antigravity run the same guard, each once you trust this folder in it. Codex "
    "also asks you to trust the guard itself: open `codex` here, then `/hooks`."
)
CLOUD = (
    "setup: this is a cloud session. A project's threads, and sessions with several repositories, don't run a repo's "
    "hooks, so the guard may be off here: `python3 .claude/guard/guard.py --here` says. What docs/facts.md keeps for "
    "the owner is theirs either way. Git's hooks and `make verify` work as anywhere."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up this worktree.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--db-only", action="store_true", help="only start the database")
    group.add_argument("--dev", action="store_true", help="start the database and check the dev ports are free")
    group.add_argument("--no-db", action="store_true", help="skip the database")
    parser.add_argument("--no-hooks", action="store_true", help="leave git's hooks as they are (the night run's copy)")
    args = parser.parse_args(argv)
    try:
        env = worktree_env.with_tools(as_started({**os.environ, **worktree_env.current()}))
    except (ValueError, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        has_db = (ROOT / "docker-compose.yml").exists()
        if args.db_only or args.dev:
            if has_db:
                ensure_database(env)
            if args.dev:
                ensure_dev_ports_free(env)
            return 0
        ensure_git_repo(env)
        install_python(env)
        no_hooks = None
        if not args.no_hooks:
            try:
                hooks(env)  # before anything that can fail: work goes on after a failed setup, and the hooks check it
            except SetupError as e:  # git's hooks are set to another folder: said at the end
                no_hooks = e
        env = install_node(env)
        scanners(env)
        if has_db and not args.no_db:
            env = ensure_database(env, alone=False)
            if migrate := stack.STACK["run"].get("migrate"):
                step(env, "applying migrations", *migrate)
        ensure_client(env)
        if no_hooks:
            raise no_hooks
    except SetupError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"setup: done. Next: `make {'dev' if stack.STACK['run'].get('serve') else 'verify'}`.")
    if (ROOT / ".claude" / "settings.json").exists():
        print(CLOUD if worktree_env.in_cloud() else TRUST)
    if not worktree_env.in_cloud() and (ROOT / ".codex" / "hooks.json").exists():
        print(OTHERS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
