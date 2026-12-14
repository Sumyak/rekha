"""Seed data, browser tests and the screenshot helper (plan 02 T7). Static checks on the render; the
Playwright specs themselves are templates, run by the `sample` tests (which need Docker)."""

import json
import re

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


def test_playwright_runs_one_worker_with_both_servers_and_a_seeded_database(any_repo):
    config = (any_repo / "frontend/playwright.config.ts").read_text()
    assert "workers: 1" in config and "webServer" in config and "globalSetup" in config
    setup = (any_repo / "frontend/e2e/global-setup.ts").read_text()
    assert "migrate" in setup and "seed.py" in setup
    package = json.loads((any_repo / "frontend/package.json").read_text())
    assert "@axe-core/playwright" in package["devDependencies"] and "@playwright/test" in package["devDependencies"]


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


@pytest.mark.sample
@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_make_e2e_passes_and_takes_both_screenshot_widths(rendered, name):
    repo = rendered(name)
    try:
        make_setup(repo)
        done = run(repo, "make", "e2e", timeout=1500)
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
        shots = sorted(p.name for p in (repo / "frontend/test-results/screenshots").glob("*.png"))
        assert any(s.endswith("-390.png") for s in shots) and any(s.endswith("-1280.png") for s in shots)
    finally:
        compose_down(repo)


def test_six_roles_constant_matches_the_odd_profile(odd):
    assert roles_of(odd) == SIX_ROLES
