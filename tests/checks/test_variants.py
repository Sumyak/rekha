"""Plan 03 T9: what a small app and one with something at stake each get, and every kind of "never" on the
interview's menu.

- `min-low`, `mid-medium` and `full-high` carry the rules their answers ask for, and no others. The app's size
  changes nothing; what is at stake sets the cooldown, Semgrep and source builds.
- `all-nevers` has one never per menu row (nine kinds) and a prose-only one: each renders, is recorded, and
  (when its code exists) has a planted test in the shape its kind needs.
- The registry's list of capabilities that must have a runner and planted tests is explicit, so a capability
  without a runner can't go unchecked without a word."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

from rekha.profile import load_profile
from rekha.rules import load_capabilities
from tests.checks.helpers import copy_of, edit_json, in_repo, pytest_in, registry
from tests.checks.test_harness import load_from

PLANTED = "backend/tests/rules/planted"
# Compared with main, so their planted tests make a change in a scratch repo (harness.expect_change_broken).
AGAINST_MAIN = ("generated-path", "immutable-path", "ask-gate")
ELSEWHERE = {"deny-read", "git-guard"}  # the guard keeps these; its own `--check` proves them
EVERY_REPO = {
    *("R-SECRETS", "R-GIT", "R-TESTS", "R-GEN", "R-MIGR", "R-LAYERS", "R-CLOCK", "R-ENV", "R-LOGS", "R-ASK"),
    *("R-NAV", "R-LINKS", "R-ROLES", "R-A11Y", "R-TOKENS", "R-STATES", "R-RULES", "R-COOLDOWN", "R-LOCK", "R-CVE"),
    *("R-SAST", "R-PR", "R-TODO", "R-MAP", "R-NEVER-1"),
}


def rules(repo: Path) -> dict[str, dict]:
    return {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text())}


def slug(rule: str) -> str:
    return rule.lower().replace("-", "_")


def entry(repo: Path, rule: str) -> list[str]:
    text = (repo / "docs/rules.md").read_text()
    found = re.search(rf"^### {rule}: .*\n((?:- .*\n)+)", text, re.M)
    assert found, f"docs/rules.md has no entry for {rule}"
    return found.group(1).splitlines()


# --- what each app gets --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "more"),
    [
        ("min-low", set()),
        ("mid-medium", {"R-PII", "R-TENANT", "R-STAGE", "R-PURE", "R-NEVER-2"}),
        (
            "full-high",
            {"R-PII", "R-AI", "R-TENANT", "R-APPEND", "R-STAGE", "R-PURE", "R-NEVER-2", "R-NEVER-3", "R-NEVER-4"},
        ),
    ],
)
def test_the_answers_choose_the_rules(rendered, profile, more):
    """Every app has the same rules; the rest come with the answer that needs them (people's data, organisations,
    records that are only added to, AI, a pilot, critical modules, the owner's nevers)."""
    repo = rendered(profile)
    have = set(rules(repo))
    assert have == EVERY_REPO | more
    md = (repo / "docs/rules.md").read_text()
    assert set(re.findall(r"^### (R-[A-Z0-9-]+):", md, re.M)) == have
    assert registry(repo).returncode == 0


@pytest.mark.parametrize(("profile", "days", "at_stake"), [("min-low", 3, False), ("mid-medium", 7, True)])
def test_what_is_at_stake_sets_the_dependency_rules(rendered, profile, days, at_stake):
    repo = rendered(profile)
    assert f'exclude-newer = "{days} days"' in (repo / "pyproject.toml").read_text()
    assert f'"minimumReleaseAge": "{days} days"' in (repo / "renovate.json").read_text()
    assert f"minimumReleaseAge: {days * 24 * 60}" in (repo / "pnpm-workspace.yaml").read_text()
    assert (repo / "tools/checks/scanners/semgrep.yml").exists() is at_stake
    [sast] = tomllib.loads((repo / "tools/checks/sast.toml").read_text())["instance"]
    assert sast["semgrep"] is at_stake
    [lock] = tomllib.loads((repo / "tools/checks/dep_lock.toml").read_text())["instance"]
    assert lock["source_builds"] is not at_stake
    [cooldown] = tomllib.loads((repo / "tools/checks/dep_cooldown.toml").read_text())["instance"]
    assert cooldown["days"] == days


# --- the nevers on the menu ---------------------------------------------------------------------------------------


def menu() -> list[str]:
    return sorted(c for c, cap in load_capabilities().items() if cap.never_menu)


def test_the_menu_has_nine_kinds_and_all_nevers_uses_each_once():
    assert len(menu()) == 9
    profile = load_profile(Path(__file__).resolve().parents[1] / "fixtures/profiles/all-nevers.json")
    used = [n.capability for n in profile.nevers]
    assert sorted(c for c in used if c != "prose-only") == menu()
    assert used.count("prose-only") == 1


def test_every_never_kind_renders_and_is_recorded(rendered):
    repo = rendered("all-nevers")
    profile = load_profile(repo / ".rekha/profile.json")
    listed = rules(repo)
    pending = {"immutable-record", "scoped-data", "rule-test"}  # they wait for the code they name
    for never in profile.nevers:
        rule = listed[never.id]
        lines = entry(repo, never.id)
        planted = repo / PLANTED / f"{slug(never.id)}.py"
        if never.capability == "prose-only":
            assert rule["state"] == "prose-only" and rule["capabilities"] == []
            assert not planted.exists()
            assert any(line.startswith("- Capability: prose only (") for line in lines)
            assert "- Planted violation: none (prose only)" in lines
        elif never.capability in pending:
            assert rule["state"] == "pending" and rule["capabilities"] == [never.capability], never.id
            assert not planted.exists()
            assert any(line.startswith("- Planted violation: pending (") for line in lines), never.id
        else:
            assert rule["state"] == "active" and rule["capabilities"] == [never.capability], never.id
            helper = "expect_change_broken" if never.capability in AGAINST_MAIN else "expect_broken"
            want = (
                f'harness.{helper}("{never.capability}", "{never.id}", '
                f'harness.planted_{never.capability.replace("-", "_")}("{never.id}"))'
            )
            assert want in planted.read_text(), never.id
            assert f"- Planted violation: {PLANTED}/{slug(never.id)}.py" in lines, never.id
    assert registry(repo).returncode == 0


def test_the_nevers_that_need_nothing_installed_are_caught(rendered):
    """The sample test runs the others too (boundary needs import-linter)."""
    repo = rendered("all-nevers")
    tests = [f"{PLANTED}/r_never_1.py", f"{PLANTED}/r_never_7.py"]
    done = pytest_in(repo, *tests)
    assert done.returncode == 0 and "2 passed" in done.stdout, done.stdout[-3000:]
    assert not [p for p in repo.rglob("*planted_r_*") if ".venv" not in p.parts]


def test_prose_only_never_is_in_rules_md_and_has_no_planted_file(rendered):
    repo = rendered("all-nevers")
    lines = entry(repo, "R-NEVER-10")
    assert "- Capability: prose only (Promises are written by people in free text; no pattern catches them)" in lines
    assert "- Planted violation: none (prose only)" in lines
    assert not (repo / PLANTED / "r_never_10.py").exists()
    assert "prose only" in (repo / "docs/rules.md").read_text()


def test_a_planted_file_for_a_prose_only_never_is_refused(tmp_path, rendered):
    repo = copy_of(rendered("all-nevers"), tmp_path)
    (repo / PLANTED / "r_never_10.py").write_text(
        "from tests.rules import harness\ndef test_r_never_10_is_caught():\n"
        '    harness.expect_broken("banned-api", "R-NEVER-10", harness.planted_banned_api("R-NEVER-10"))\n'
    )
    done = registry(repo)
    assert done.returncode != 0 and "R-NEVER-10" in done.stdout


# --- the registry's explicit list ----------------------------------------------------------------------------------


def checklib(repo: Path):
    return load_from(repo, "tools/checks/checklib.py")


def test_every_capability_is_either_checked_here_or_named_as_someone_elses(rendered):
    """Each capability is in exactly one list: CHECKED (a runner and planted tests, here) or ELSEWHERE (the
    guard)."""
    lib = checklib(rendered("full-high"))
    assert set(lib.CHECKED).isdisjoint(lib.ELSEWHERE)
    assert set(lib.ELSEWHERE) == ELSEWHERE
    assert set(lib.CHECKED) | set(lib.ELSEWHERE) == set(load_capabilities())
    for capability in lib.CHECKED:
        assert lib.has_runner(capability, rendered("full-high")), capability


@pytest.mark.parametrize("capability", ["banned-api", "sast", "a11y", "pr-shape", "generated-path"])
def test_registry_fails_when_a_checked_capabilitys_runner_is_gone(tmp_path, rendered, capability):
    """It used to go unchecked without a word (the registry gated on the runner being there)."""
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / f"tools/checks/{capability.replace('-', '_')}.py").unlink()
    done = registry(repo)
    assert done.returncode != 0, done.stdout[-2000:]
    assert capability in done.stdout and ("runner" in done.stdout or "isn't there" in done.stdout), done.stdout[-2000:]


def test_registry_fails_for_a_capability_in_neither_list(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    edit_json(
        repo / "tools/checks/rules.json",
        lambda rs: [r["capabilities"].append("brand-new") for r in rs if r["id"] == "R-CLOCK"],
    )
    done = registry(repo)
    assert done.returncode != 0 and "brand-new" in done.stdout, done.stdout[-2000:]


# --- verify's `needs` ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_no_verify_step_can_skip_for_a_file_that_is_always_there(rendered, profile):
    """`needs` skips a step when a path is missing; for a file the render always writes, that would let a
    deleted Playwright config or package.json switch the step off without a word."""
    repo = rendered(profile)
    steps = tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]
    for s in steps:
        for path in s.get("needs", []):
            assert (repo / path).exists(), f"{s['id']} needs {path}, which the render doesn't write"
    by_id = {s["id"]: s for s in steps}
    for always in ("e2e", "types-ts", "unit-ts", "lint-ts", "api-drift", "routes-drift"):
        assert "needs" not in by_id[always], always
    assert (repo / "frontend/playwright.config.ts").is_file()


# --- the samples ---------------------------------------------------------------------------------------------------


@pytest.mark.sample
def test_medium_profile_verifies_and_catches_its_planted_violations(installed):
    repo = installed("mid-medium")
    done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "all")
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "empty")
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    tests = sorted(p for p in (repo / PLANTED).glob("r_*.py"))
    assert {"r_gen.py", "r_migr.py", "r_ask.py", "r_never_2.py"} <= {p.name for p in tests}
    done = in_repo(
        repo,
        "uv",
        "run",
        "pytest",
        *(p.relative_to(repo).as_posix() for p in tests),
        "-q",
        "-rs",
        "-p",
        "no:cacheprovider",
    )
    assert done.returncode == 0 and f"{len(tests)} passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert "skipped" not in done.stdout, done.stdout[-3000:]
    assert not [p for p in repo.rglob("*planted_r_*") if "node_modules" not in p.parts and ".venv" not in p.parts]
    registry_run = in_repo(
        repo, "uv", "run", "pytest", "backend/tests/rules/test_registry.py", "-q", "-p", "no:cacheprovider"
    )
    assert registry_run.returncode == 0, registry_run.stdout[-3000:]


@pytest.mark.sample
def test_all_nevers_planted_tests_pass_in_the_installed_repo(installed):
    repo = installed("all-nevers")
    files = sorted((repo / PLANTED).glob("r_never_*.py"))
    tests = [p.relative_to(repo).as_posix() for p in files]
    assert len(tests) == 6, tests  # the others wait for the code they name, or are prose only
    done = in_repo(repo, "uv", "run", "pytest", *tests, "-q", "-rs", "-p", "no:cacheprovider")
    assert done.returncode == 0 and f"{len(tests)} passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert "skipped" not in done.stdout, done.stdout[-3000:]
