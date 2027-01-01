"""The frontend's base (plan 02 T5): the workspace, the pins, the API client tool, the sign-in calls and
the dev server. Static checks on the render; the Vitest tests inside the rendered repo are templates
too (auth.test.ts), and the `sample` tests run them."""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tests.pack.conftest import TEMPLATES, compose_down, load_tool, make_setup, run
from tests.pack.test_versions import PACKAGES

EXACT = re.compile(r"\d+\.\d+\.\d+")


def package(repo: Path) -> dict:
    return json.loads((repo / "frontend/package.json").read_text())


def src_files(repo: Path, *suffixes: str) -> list[Path]:
    return [p for p in sorted((repo / "frontend/src").rglob("*")) if p.is_file() and p.suffix in suffixes]


def test_the_workspace_files_are_at_the_root(repo, pack):
    root = json.loads((repo / "package.json").read_text())
    assert root["private"] is True and root["packageManager"] == f"pnpm@{pack.versions['pnpm']}"
    assert "- frontend" in [line.strip() for line in (repo / "pnpm-workspace.yaml").read_text().splitlines()]


def test_every_frontend_dependency_is_the_packs_exact_pin(repo, pack):
    pkg = package(repo)
    npm = {name: key for key, (registry, name) in PACKAGES.items() if registry == "npm"}
    deps = {**pkg["dependencies"], **pkg["devDependencies"]}
    assert deps, "no dependencies"
    for name, version in deps.items():
        assert name in npm, f"{name} isn't one of the pack's pins (add it to pack.toml [versions])"
        assert EXACT.fullmatch(version), f"{name} is {version!r}, not an exact version"
        assert version == pack.versions[npm[name]], name


def test_openapi_ts_is_an_exact_pin(repo):
    assert EXACT.fullmatch(package(repo)["devDependencies"]["@hey-api/openapi-ts"])


def test_typescript_is_6(repo):
    assert package(repo)["devDependencies"]["typescript"].startswith("6.")


def test_only_config_ts_reads_import_meta_env(repo):
    holders = [
        p.relative_to(repo / "frontend").as_posix()
        for p in src_files(repo, ".ts", ".tsx")
        if "import.meta.env" in p.read_text()
    ]
    assert holders == ["src/lib/config.ts"]
    assert "MetaProperty" in (repo / "frontend/eslint.config.js").read_text()  # and lint bans it elsewhere


def test_no_barrel_files(repo):
    assert not [p for p in (repo / "frontend/src").rglob("index.ts")]
    assert not [p for p in (repo / "frontend/src").rglob("index.tsx") if p.parent.name != "routes"]


def test_theme_css_has_the_token_groups_design_md_names(repo):
    theme = (repo / "frontend/src/styles/theme.css").read_text()
    assert "@theme" in theme
    for group in ("--color-", "--font-", "--text-", "--spacing:", "--radius-"):
        assert group in theme, group
    assert "--color-*: initial" in theme  # the default palette is off, so only named colours exist


def test_the_dev_server_runs_one_port_above_django_and_proxies_to_it(repo):
    vite = (repo / "frontend/vite.config.ts").read_text()
    assert '"/api/"' in vite and '"/_allauth/"' in vite and "strictPort: true" in vite
    assert '"/api":' not in vite  # it would also take a screen like /api-keys (Vite matches the start of the path)
    assert "FRONTEND_PORT_OFFSET = 1000" in (repo / "frontend/worktree.ts").read_text()
    assert "+ 1000" in (repo / "Makefile").read_text()
    assert load_tool("tools/setup.py").FRONTEND_PORT_OFFSET == 1000


def test_django_trusts_the_dev_servers_origin_so_sign_in_passes_csrf(repo):
    assert "CSRF_TRUSTED_ORIGINS" in (repo / "backend/config/settings/local.py").read_text()
    assert "CSRF_TRUSTED_ORIGINS" in (repo / "backend/config/tests/test_settings.py").read_text()


def test_auth_ts_reads_the_csrf_cookie_on_every_request_and_stores_nothing(repo):
    auth = (repo / "frontend/src/shared/auth.ts").read_text()
    assert "document.cookie" in auth and "X-CSRFToken" in auth and "/_allauth/browser/v1" in auth
    assert not re.search(r"^(let|var)\s", auth, re.M), "a module-level variable could cache the token"
    assert not re.search(r"localStorage|sessionStorage", auth)
    tests = (repo / "frontend/src/shared/auth.test.ts").read_text()
    for what in ("CSRF header", "again on every request", "typed", "keeps nothing in the browser's storage"):
        assert what in tests, what


def test_frontend_verify_steps_do_not_skip_themselves(repo):
    steps = tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]
    for step in steps:
        if step["id"] in {"format-ts", "lint-ts", "types-ts", "api-drift", "unit-ts", "e2e"}:
            assert "needs" not in step, step["id"]
        for needed in step.get("needs", []):
            assert (repo / needed).exists(), (step["id"], needed)
    by_id = {s["id"]: s for s in steps}
    assert "frontend/src/app/nav.ts" in by_id["api-drift"]["paths"]  # role_screens.json is checked with the client


def test_a_verify_step_checks_the_route_tree_against_a_build(repo):
    steps = {s["id"]: s for s in tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]}
    step = steps["routes-drift"]
    assert step["run"][-2:] == ["tools/routes.py", "--check"] and "needs" not in step
    assert "verify" in step["levels"] and "fast" not in step["levels"]  # a build is too slow for the fast run
    assert (repo / "tools/routes.py").is_file()


def test_setup_makes_the_client_and_installs_the_test_browser(repo):
    setup = (repo / "tools/setup.py").read_text()
    assert "tools/api.py" in setup and "playwright" in setup and "chromium" in setup
    assert "--frozen-lockfile" in setup


def test_frontend_files_that_need_names_are_templates_or_static(repo):
    # The generated client isn't in the render: `make setup` writes it, so a fresh render has no drift to hide.
    assert not (repo / "frontend/src/shared/api").exists()
    assert (TEMPLATES / "tools/api.py").is_file() and (repo / "tools/api.py").is_file()


# ---- tools/api.py: the old client stays when anything fails ----------------------------------------------------

SCHEMA = '{"openapi": "3.1.0", "paths": {"/api/health": {}}}'


def fake_tool(folder: Path, name: str, body: str) -> None:
    path = folder / name
    path.write_text("#!/usr/bin/env python3\nimport json, sys\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def api_repo(tmp_path):
    """A tiny repo with the pack's tools, a committed client, and `uv` and `pnpm` that are fakes."""
    repo = tmp_path / "shop"
    (repo / "tools").mkdir(parents=True)
    for name in ("api.py", "routes.py", "screens.py", "worktree_env.py", "stack.py", "stack.toml"):
        shutil.copy(TEMPLATES / "tools" / name, repo / "tools" / name)
    (repo / "frontend/src/shared/api").mkdir(parents=True)
    (repo / "frontend/src/shared/api/old.gen.ts").write_text("// the old client\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    return repo, bin_dir


def install_fakes(
    bin_dir: Path, *, schema: str = SCHEMA, uv_exit: int = 0, pnpm_exit: int = 0, pnpm_writes: bool = True
):
    fake_tool(bin_dir, "uv", f"sys.stdout.write({schema!r}); sys.exit({uv_exit})\n")
    writes = (
        "out = sys.argv[sys.argv.index('-o') + 1]\n"
        "import pathlib; pathlib.Path(out, 'sdk.gen.ts').write_text('// the new client\\n')\n"
        if pnpm_writes
        else ""
    )
    fake_tool(bin_dir, "pnpm", writes + f"sys.exit({pnpm_exit})\n")


def run_api(repo: Path, bin_dir: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        [sys.executable, "tools/api.py", *args], cwd=repo, env=env, text=True, capture_output=True, check=False
    )


def client_files(repo: Path) -> dict[str, str]:
    root = repo / "frontend/src/shared/api"
    return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.mark.parametrize(
    "fakes",
    [
        {"uv_exit": 1},  # the backend can't export its schema
        {"schema": ""},  # it prints nothing
        {"schema": "not json"},
        {"schema": '{"openapi": "3.1.0", "paths": {}}'},  # a schema with no routes
        {"pnpm_exit": 1},  # the generator fails
        {"pnpm_writes": False},  # it exits 0 but writes no client
    ],
    ids=["export-fails", "empty-output", "not-json", "no-paths", "generator-fails", "generator-writes-nothing"],
)
def test_api_failure_keeps_old_client(api_repo, fakes):
    repo, bin_dir = api_repo
    install_fakes(bin_dir, **fakes)
    before = client_files(repo)
    done = run_api(repo, bin_dir)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "left as it was" in done.stderr and "Fix:" in done.stderr
    assert client_files(repo) == before == {"old.gen.ts": "// the old client\n"}
    assert not list((repo / "frontend/src/shared").glob("api.*"))  # no half-written leftovers


def test_api_replaces_the_client_only_when_everything_worked(api_repo):
    repo, bin_dir = api_repo
    install_fakes(bin_dir)
    done = run_api(repo, bin_dir)
    assert done.returncode == 0, done.stderr
    assert client_files(repo) == {"sdk.gen.ts": "// the new client\n"}
    assert not list((repo / "frontend/src/shared").glob("api.*"))


def test_api_check_changes_nothing_and_says_when_the_client_is_stale(api_repo):
    repo, bin_dir = api_repo
    install_fakes(bin_dir)
    before = client_files(repo)
    stale = run_api(repo, bin_dir, "--check")
    assert stale.returncode == 1 and "make api" in stale.stderr
    assert client_files(repo) == before
    assert run_api(repo, bin_dir).returncode == 0
    assert run_api(repo, bin_dir, "--check").returncode == 0  # in step now


# ---- tools/routes.py: the committed route tree against what a build writes (the build is a fake here) ------------

TREE = "frontend/src/app/routeTree.gen.ts"
COMMITTED = "// routes\nconst IndexRoute = '/'\n"
WITH_A_NEW_ROUTE = COMMITTED + "const ExtraRoute = '/extra'\n"


@pytest.fixture
def routes_repo(tmp_path):
    """A tiny repo with the pack's route check, a committed route tree, and a `pnpm` that is a fake."""
    repo = tmp_path / "shop"
    (repo / "tools").mkdir(parents=True)
    shutil.copy(TEMPLATES / "tools/routes.py", repo / "tools/routes.py")
    (repo / "frontend/node_modules").mkdir(parents=True)
    (repo / "frontend/src/app").mkdir(parents=True)
    (repo / TREE).write_text(COMMITTED)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    return repo, bin_dir


def fake_build(bin_dir: Path, body: str, exit_code: int = 0) -> None:
    """A `pnpm` whose "build" does `body` to the route tree (the check runs it from the repo's root)."""
    fake_tool(bin_dir, "pnpm", f"import pathlib\ntree = pathlib.Path({TREE!r})\n{body}\nsys.exit({exit_code})\n")


def run_routes(repo: Path, bin_dir: Path, *args: str, only_fakes: bool = False) -> subprocess.CompletedProcess[str]:
    path = str(bin_dir) if only_fakes else f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(
        [sys.executable, "tools/routes.py", *(args or ("--check",))],
        cwd=repo,
        env={**os.environ, "PATH": path},
        text=True,
        capture_output=True,
        check=False,
    )


def test_routes_check_passes_when_the_build_writes_the_same_tree(routes_repo):
    repo, bin_dir = routes_repo
    fake_build(bin_dir, f"tree.write_text({COMMITTED!r})")
    done = run_routes(repo, bin_dir)
    assert done.returncode == 0, done.stderr
    assert (repo / TREE).read_text() == COMMITTED


def test_routes_check_leaves_a_fresh_tree_alone_for_the_steps_that_read_it_meanwhile(routes_repo):
    repo, bin_dir = routes_repo
    fake_build(bin_dir, "pass")
    os.utime(repo / TREE, (1, 1))
    assert run_routes(repo, bin_dir).returncode == 0
    assert (repo / TREE).stat().st_mtime == 1


def test_routes_check_fails_on_a_route_the_committed_tree_does_not_have(routes_repo):
    repo, bin_dir = routes_repo
    fake_build(bin_dir, f"tree.write_text({WITH_A_NEW_ROUTE!r})")
    done = run_routes(repo, bin_dir)
    assert done.returncode == 1
    assert "out of date" in done.stderr and "+const ExtraRoute = '/extra'" in done.stderr and "Fix:" in done.stderr
    assert (repo / TREE).read_text() == COMMITTED  # a check never changes the committed file


@pytest.mark.parametrize(
    "body",
    [f"tree.write_text({WITH_A_NEW_ROUTE!r})", "tree.unlink()", "pass"],
    ids=["rewrote-the-tree", "removed-the-tree", "touched-nothing"],
)
def test_routes_check_fails_and_puts_the_tree_back_when_the_build_fails(routes_repo, body):
    repo, bin_dir = routes_repo
    fake_build(bin_dir, f"print('vite: could not resolve ./missing', file=sys.stderr)\n{body}", exit_code=1)
    done = run_routes(repo, bin_dir)
    assert done.returncode == 1
    assert "build failed" in done.stderr and "could not resolve ./missing" in done.stderr
    assert (repo / TREE).read_text() == COMMITTED


def test_routes_check_fails_when_the_build_removes_the_tree(routes_repo):
    repo, bin_dir = routes_repo
    fake_build(bin_dir, "tree.unlink()")
    done = run_routes(repo, bin_dir)
    assert done.returncode == 1 and "out of date" in done.stderr
    assert (repo / TREE).read_text() == COMMITTED


def test_routes_check_says_so_when_pnpm_is_missing_or_the_frontend_is_not_installed(routes_repo):
    repo, bin_dir = routes_repo
    done = run_routes(repo, bin_dir, only_fakes=True)  # no pnpm anywhere on PATH
    assert done.returncode != 0 and "Traceback" not in done.stderr
    assert "pnpm" in done.stderr and "Fix:" in done.stderr
    assert (repo / TREE).read_text() == COMMITTED
    (repo / "frontend/node_modules").rmdir()
    done = run_routes(repo, bin_dir)
    assert done.returncode == 2 and "make setup" in done.stderr


def test_routes_check_says_so_when_there_is_no_committed_tree(routes_repo):
    repo, bin_dir = routes_repo
    (repo / TREE).unlink()
    fake_build(bin_dir, f"tree.write_text({COMMITTED!r})")
    done = run_routes(repo, bin_dir)
    assert done.returncode == 1 and "Traceback" not in done.stderr and "Fix:" in done.stderr
    assert not (repo / TREE).exists()  # still a check: it doesn't write the file for you


def write_routes(routes_repo) -> subprocess.CompletedProcess[str]:
    """`tools/routes.py` without --check, called as `make api` calls it."""
    repo, bin_dir = routes_repo
    code = "import sys; sys.path.insert(0, 'tools'); import routes; sys.exit(routes.main([]))"
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run([sys.executable, "-c", code], cwd=repo, env=env, text=True, capture_output=True, check=False)


def test_the_route_tree_is_written_again_whatever_is_in_it(routes_repo):
    repo, bin_dir = routes_repo
    fake_build(bin_dir, f"tree.write_text({WITH_A_NEW_ROUTE!r})")
    (repo / TREE).write_text("<<<<<<< HEAD\n=======\n>>>>>>> other\n")  # as a merge leaves it
    done = write_routes(routes_repo)
    assert done.returncode == 0 and "written" in done.stdout, done.stdout + done.stderr
    assert (repo / TREE).read_text() == WITH_A_NEW_ROUTE
    assert "already up to date" in write_routes(routes_repo).stdout


@pytest.mark.parametrize("exit_code", [0, 1])
def test_writing_the_route_tree_says_what_the_plugin_only_prints(routes_repo, exit_code):
    """Two files for one address: the plugin prints the error, leaves the tree and ends well."""
    repo, bin_dir = routes_repo
    fake_build(
        bin_dir, "print('Error: Conflicting paths: a.tsx, b.tsx\\n    at generate (x.js)', file=sys.stderr)", exit_code
    )
    done = write_routes(routes_repo)
    assert done.returncode == 1 and "Conflicting paths: a.tsx, b.tsx\nFix:" in done.stderr, done.stderr
    assert (repo / TREE).read_text() == COMMITTED


# ---- sample runs: install, then the repo's own checks -----------------------------------------------------------


@pytest.mark.sample
@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_api_check_is_clean_after_render_and_setup(rendered, name):
    repo = rendered(name)
    try:
        make_setup(repo)
        done = run(repo, "uv", "run", "python", "tools/api.py", "--check")
        assert done.returncode == 0, done.stdout + done.stderr
        assert (repo / "frontend/src/shared/api/sdk.gen.ts").is_file()
    finally:
        compose_down(repo)


@pytest.mark.sample
@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_frontend_lint_types_and_unit_tests_pass(rendered, name):
    repo = rendered(name)
    try:
        make_setup(repo)
        for target in ("lint", "typecheck", "test"):
            done = run(repo, "make", target, timeout=900)
            assert done.returncode == 0, (target, done.stdout[-3000:], done.stderr[-2000:])
        ts = run(repo, "pnpm", "--dir", "frontend", "exec", "vitest", "run")
        assert "Test Files" in ts.stdout and ts.returncode == 0, ts.stdout[-2000:]
    finally:
        compose_down(repo)


@pytest.mark.sample
def test_the_route_tree_check_passes_on_a_fresh_render_and_catches_a_stale_file(rendered):
    repo = rendered("min-low")
    tree = repo / "frontend/src/app/routeTree.gen.ts"
    original = tree.read_text()
    try:
        make_setup(repo)
        clean = run(repo, "uv", "run", "python", "tools/routes.py", "--check")
        assert clean.returncode == 0, clean.stdout + clean.stderr
        tree.write_text(original + "\n// stale\n")
        stale = run(repo, "uv", "run", "python", "tools/routes.py", "--check")
        assert stale.returncode == 1 and "out of date" in stale.stderr and "make api" in stale.stderr
        assert (
            tree.read_text() == original + "\n// stale\n"
        )  # the check puts the committed file back, it doesn't fix it
        fixed = run(repo, "make", "api")
        assert fixed.returncode == 0 and tree.read_text() == original, fixed.stdout + fixed.stderr
    finally:
        tree.write_text(original)  # the sample repo is shared by the session's other tests
        compose_down(repo)


@pytest.mark.sample
def test_the_routes_drift_step_fails_when_a_route_is_added_without_a_build(rendered):
    """Real drift, through the verify ladder's own step: a route file the committed tree doesn't know."""
    repo = rendered("min-low")
    tree = repo / "frontend/src/app/routeTree.gen.ts"
    extra = repo / "frontend/src/app/routes/extra.tsx"
    original = tree.read_text()
    step = (sys.executable, "tools/verify.py", "--only", "routes-drift")
    try:
        make_setup(repo)
        clean = run(repo, *step)
        assert clean.returncode == 0, clean.stdout + clean.stderr
        extra.write_text(
            'import { createFileRoute } from "@tanstack/react-router";\n\n'
            'export const Route = createFileRoute("/extra")({ component: () => null });\n'
        )
        drift = run(repo, *step)
        said = drift.stdout + drift.stderr
        assert drift.returncode == 1, said
        assert "routes-drift" in said and "FAILED" in said and "out of date" in said
        assert "'/extra'" in said and "Fix:" in said
        assert tree.read_text() == original  # the step checks; it doesn't rewrite the committed file
        extra.unlink()
        again = run(repo, *step)
        assert again.returncode == 0, again.stdout + again.stderr
        # The other way round: a route's file is gone but the tree still lists it.
        home = next((repo / "frontend/src/app/routes").glob("*.home.tsx"))
        kept = home.read_text()
        home.unlink()
        try:
            gone = run(repo, *step)
            assert gone.returncode == 1 and "out of date" in gone.stdout + gone.stderr
            assert tree.read_text() == original
        finally:
            home.write_text(kept)
    finally:
        extra.unlink(missing_ok=True)
        tree.write_text(original)  # the sample repo is shared by the session's other tests
        compose_down(repo)


@pytest.mark.sample
def test_the_frontend_import_rules_catch_a_plant(rendered):
    repo = rendered("min-low")
    planted = {
        "src/shared/plant.ts": 'import { screens } from "../app/nav";\nexport const p: unknown = screens;\n',
        "src/features/other/plant.ts": (
            'import { countLabel } from "../count_item/logic";\nexport const q = countLabel(1);\n'
        ),
        "src/shared/env.ts": "export const e = import.meta.env.MODE;\n",
    }
    try:
        make_setup(repo)
        for rel, text in planted.items():
            path = repo / "frontend" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        done = run(repo, "pnpm", "--dir", "frontend", "exec", "eslint", *planted)
        assert done.returncode == 1
        for rel in planted:
            assert Path(rel).name in done.stdout, rel
    finally:
        for rel in planted:
            (repo / "frontend" / rel).unlink(missing_ok=True)
        compose_down(repo)


def test_every_tappable_inline_element_is_at_least_44px_in_both_directions(repo):
    """A short label ("Home") made a 41px-wide link; a height rule alone doesn't make a touch target."""
    for path in src_files(repo, ".tsx"):
        for classes in re.findall(r'className="([^"]*\bmin-h-11\b[^"]*)"', path.read_text()):
            is_block = "flex-col" in classes or re.search(r"\bflex\b", classes) and "inline-flex" not in classes
            if not is_block:
                assert "min-w-11" in classes, f"{path.name}: `{classes}` is 44px tall but can be narrower"
