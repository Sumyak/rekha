"""Seed data, browser tests and the screenshot helper (plan 02 T7). Static checks on the render; the
Playwright specs themselves are templates, run by the `sample` tests (which need Docker)."""

import json
import re
import sys

import pytest

from tests.pack.conftest import SIX_ROLES, compose_down, load_tool, make_setup, render_variant, run


@pytest.fixture(params=["min-low", "full-high", "odd"])
def any_repo(request, rendered, odd):
    return odd if request.param == "odd" else rendered(request.param)


def roles_of(repo) -> list[str]:
    return json.loads((repo / ".rekha/profile.json").read_text())["answers"]["A2"]


def test_seed_is_a_script_with_a_test_that_checks_one_login_per_role(any_repo):
    seed = (any_repo / "backend/seed.py").read_text()
    assert 'settings.ENVIRONMENT == "production"' in seed and "for role in Role" in seed
    assert 'DEMO_DOMAIN = "example.test"' in seed
    tests = (any_repo / "backend/tests/test_seed.py").read_text()
    for name in (
        "test_seed_one_login_per_role",
        "test_seed_refuses_production",
        "test_seed_twice_changes_nothing",
        "test_restore_brings_back_a_changed_or_removed_login",
    ):
        assert f"def {name}" in tests, name


def test_seed_makes_an_organisation_only_when_the_product_has_them(rendered):
    assert "Organisation" not in (rendered("min-low") / "backend/seed.py").read_text()
    assert "Organisation" in (rendered("full-high") / "backend/seed.py").read_text()


def test_seed_holds_no_real_looking_data(any_repo):
    seed = (any_repo / "backend/seed.py").read_text()
    emails = re.findall(r"[\w.+-]+@[\w.-]+", seed)
    assert all(e.endswith("example.test") or e.startswith("{") for e in emails), emails
    assert "demo-password-not-a-secret" in seed


def test_one_flow_spec_per_role(any_repo):
    e2e = any_repo / "frontend/e2e"
    specs = sorted(p.name for p in e2e.glob("first-flow.*.spec.ts"))
    assert specs == sorted(f"first-flow.{role}.spec.ts" for role in roles_of(any_repo))
    for role in roles_of(any_repo):
        text = (e2e / f"first-flow.{role}.spec.ts").read_text()
        assert f'"{role}"' in text and "AxeBuilder" in text and "screenshot(" in text and "toMatchAriaSnapshot" in text


def test_every_spec_file_restores_the_seed(any_repo):
    for spec in (any_repo / "frontend/e2e").glob("*.spec.ts"):
        text = spec.read_text()
        assert "useSeedRestore()" in text or "sign-in" in spec.name, spec.name


@pytest.mark.parametrize(
    ("answer", "widths"), [("desktop", "[1280, 390]"), ("phone", "[390, 1280]"), ("both", "[390, 1280]")]
)
def test_screenshots_take_both_widths_the_designed_for_one_first(tmp_path, answer, widths):
    def edit(data):
        data["answers"]["F2"] = answer

    repo = render_variant(tmp_path, f"shot-{answer}", edit)
    text = (repo / "frontend/e2e/screenshot.ts").read_text()
    assert f"WIDTHS = {widths} as const" in text
    assert "fullPage: true" in text and "test-results/screenshots" in text


def test_the_rule_specs_run_several_at_once_after_the_others_and_change_nothing(any_repo):
    """At forty screens one test that opened every page ran out of time, and one page after the other took minutes."""
    config = (any_repo / "frontend/playwright.config.ts").read_text()
    rules = config[config.index('name: "rules"') :]
    assert 'dependencies: ["flows"]' in rules and "fullyParallel: true" in rules and "workers: 1" not in rules
    for spec in (any_repo / "frontend/e2e/rules").glob("*.spec.ts"):
        assert "useSeedRestore" not in spec.read_text(), spec.name  # it would end another test's session
    roles = (any_repo / "frontend/e2e/rules/roles.spec.ts").read_text()
    for loop in re.findall(r"for \(const screen of .*\n(.*)", roles):
        assert loop.strip().startswith("test("), loop


def test_playwright_runs_one_worker_with_both_servers_and_a_seeded_database(any_repo):
    config = (any_repo / "frontend/playwright.config.ts").read_text()
    assert "workers: 1" in config and "webServer" in config and "globalSetup" in config
    setup = (any_repo / "frontend/e2e/global-setup.ts").read_text()
    assert "migrate" in setup and "seed.py" in setup
    package = json.loads((any_repo / "frontend/package.json").read_text())
    assert "@axe-core/playwright" in package["devDependencies"] and "@playwright/test" in package["devDependencies"]


def test_the_browser_tests_never_use_the_database_or_the_servers_of_make_dev(any_repo):
    """Try 4: a patient a browser test made up stayed in the list the owner opens with `make dev`."""
    e2e = any_repo / "frontend/e2e"
    config = (any_repo / "frontend/playwright.config.ts").read_text()
    for file in (config, (e2e / "fixtures.ts").read_text(), (e2e / "global-setup.ts").read_text()):
        assert "browserTests()" in file and "worktree()" not in file
    # its own servers, never a `make dev` that is running, and an empty database before Django starts
    assert "reuseExistingServer: true" not in config and config.count("reuseExistingServer: false") == 2
    assert config.index("config.browser_database") < config.index("manage.py runserver")
    assert (any_repo / "backend/config/browser_database.py").is_file()
    # an interrupted run leaves neither server on its port
    assert (
        config.count("${whileThisRuns} ") == 2
        and "../tools/run_while.py ${process.pid}`" in config
        and (any_repo / "tools/run_while.py").is_file()
    )
    # what a lint tells the writer of a browser test to use is the tests' own, never `make dev`'s
    for check in (any_repo / "tools/checks").glob("*.toml"):
        assert "the browser tests use worktree()" not in check.read_text(), check.name
    # `make dev` and Vite keep the folder's own values
    assert "browser" not in (any_repo / "Makefile").read_text().split("\ndev:", 1)[1].split("\n\n", 1)[0]
    assert "worktree()" in (any_repo / "frontend/vite.config.ts").read_text()


def test_e2e_verify_step_runs_only_in_full_and_needs_the_database(any_repo):
    steps = (any_repo / "tools/verify_steps.toml").read_text()
    block = steps[steps.index('id = "e2e"') :]
    block = block[: block.find("[[step]]")] if "[[step]]" in block else block
    assert 'levels = ["full"]' in block and "db = true" in block and "needs" not in block


def test_make_e2e_is_a_target(any_repo):
    makefile = (any_repo / "Makefile").read_text()
    assert re.search(r"^e2e:", makefile, re.M)


def test_the_stdlib_tool_loads():
    assert load_tool("tools/screens.py") is not None


ADD_USER = """
import seed
from modules.accounts.api import Role, create_user
create_user({email!r}, list(Role)[0], password="made-up-not-a-secret")
"""
COUNT_USERS = """
import seed
from modules.accounts.models import User
print("emails:", ",".join(sorted(User.objects.values_list("email", flat=True))))
"""
# A browser test that leaves a row behind, as one that adds a patient does.
LEAVES_A_ROW = """import { execFileSync } from "node:child_process";
import { browserTests } from "../worktree.ts";
import { expect, test } from "./fixtures";

const ADD = `%s`;

test("a row this test makes up", () => {
  execFileSync("uv", ["run", "python", "-c", ADD], {
    cwd: "../backend",
    env: browserTests().childEnv,
    stdio: "pipe",
  });
  expect(true).toBe(true);
});
"""


def in_dev_database(repo, code: str) -> str:
    """Run `code` on the database `make dev` uses, as a person's own work in the app would."""
    env = dict(
        line.split("=", 1)
        for line in run(repo, sys.executable, "tools/worktree_env.py").stdout.splitlines()
        if "=" in line
    )
    done = run(repo / "backend", "uv", "run", "python", "-c", code, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


@pytest.mark.sample
@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_make_e2e_passes_and_takes_both_screenshot_widths(rendered, name):
    repo = rendered(name)
    spec = repo / "frontend/e2e/leaves-a-row.spec.ts"
    try:
        make_setup(repo)
        in_dev_database(repo, "import seed\nseed.seed()")
        in_dev_database(repo, ADD_USER.format(email="typed.by.hand@example.test"))
        before = in_dev_database(repo, COUNT_USERS)
        spec.write_text(LEAVES_A_ROW % ADD_USER.format(email="made.up.by.a.test@example.test"))
        for _ in range(2):  # the second run starts fresh: a row the first one left would make it fail
            done = run(repo, "make", "e2e", timeout=1500)
            assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
        after = in_dev_database(repo, COUNT_USERS)
        assert after == before and "typed.by.hand@example.test" in after and "made.up.by.a.test" not in after
        shots = sorted(p.name for p in (repo / "frontend/test-results/screenshots").glob("*.png"))
        assert any(s.endswith("-390.png") for s in shots) and any(s.endswith("-1280.png") for s in shots)
    finally:
        spec.unlink(missing_ok=True)
        compose_down(repo)


def test_six_roles_constant_matches_the_odd_profile(odd):
    assert roles_of(odd) == SIX_ROLES
