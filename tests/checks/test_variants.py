"""Plan 03 T9: the Low and Medium variants, and every kind of "never" on the interview's menu.

- `min-low`, `mid-medium` and `full-high` carry the rules their level asks for, and no others.
- Medium is 3 days' cooldown, Semgrep on, source builds allowed, the 14 guard paths in CODEOWNERS, R-ASK on.
- Low says "1 day", not "1 days".
- `all-nevers` has one never per menu row (nine kinds) and a prose-only one: each renders, is recorded, and
  (when its code exists) has a planted test in the shape its kind needs.
- The registry's list of capabilities that must have a runner and planted tests is explicit, so a capability
  without a runner can't go unchecked without a word.
- The guard list is written once and read by CODEOWNERS and the guard-owners data; the checks' own tests keep
  their own copy of it."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pytest

from rekha.profile import load_profile
from rekha.rules import load_capabilities
from tests.checks.helpers import copy_of, edit_json, in_repo, pytest_in, registry
from tests.checks.test_ci import CODEOWNERS, GUARDED, owner_lines
from tests.checks.test_guard_planted import needs_real_hook
from tests.checks.test_harness import load_from
from tests.pack.conftest import rendered_or_built_later

PLANTED = "backend/tests/rules/planted"
GUARD_CAPABILITIES = ("generated-path", "immutable-path", "ask-gate")
# Capabilities whose checks are plan 04's hooks and plan 05's roles: their proof is tools/guard/planted.py,
# not a planted file here.
ELSEWHERE = {"deny-read", "git-guard", "merge-guard", "test-integrity", "stop-check", "dep-gate", "role-split"}


def rules(repo: Path) -> dict[str, dict]:
    return {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text())}


def slug(rule: str) -> str:
    return rule.lower().replace("-", "_")


def entry(repo: Path, rule: str) -> list[str]:
    text = (repo / "docs/rules.md").read_text()
    found = re.search(rf"^### {rule}: .*\n((?:- .*\n)+)", text, re.M)
    assert found, f"docs/rules.md has no entry for {rule}"
    return found.group(1).splitlines()


# --- the levels ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "present", "absent"),
    [
        (
            "min-low",
            {"R-SAST", "R-A11Y", "R-NAV", "R-GEN", "R-MIGR", "R-COOLDOWN", "R-PR", "R-NEVER-1"},
            {"R-LAYERS", "R-TOKENS", "R-STATES", "R-GUARDS", "R-ASK", "R-CLOCK", "R-PURE", "R-TENANT"},
        ),
        (
            "mid-medium",
            {"R-LAYERS", "R-TOKENS", "R-STATES", "R-GUARDS", "R-ASK", "R-PURE", "R-TENANT", "R-CLOCK", "R-SAST"},
            {"R-APPEND", "R-AI", "R-NEVER-3"},
        ),
        (
            "full-high",
            {"R-LAYERS", "R-TOKENS", "R-GUARDS", "R-ASK", "R-APPEND", "R-AI", "R-TENANT"},
            set(),
        ),
    ],
)
def test_level_variants(rendered, profile, present, absent):
    repo = rendered(profile)
    have = set(rules(repo))
    assert present <= have, sorted(present - have)
    assert not (absent & have), sorted(absent & have)
    md = (repo / "docs/rules.md").read_text()
    for rid in present:
        assert f"### {rid}:" in md, rid
    for rid in absent:
        assert f"### {rid}:" not in md, rid
    assert registry(repo).returncode == 0


def test_medium_is_three_days_semgrep_on_and_source_builds_allowed(rendered):
    repo = rendered("mid-medium")
    assert 'exclude-newer = "3 days"' in (repo / "pyproject.toml").read_text()
    assert '"minimumReleaseAge": "3 days"' in (repo / "renovate.json").read_text()
    assert f"minimumReleaseAge: {3 * 24 * 60}" in (repo / "pnpm-workspace.yaml").read_text()
    assert (repo / "tools/checks/scanners/semgrep.yml").is_file()
    assert (repo / "tools/checks/scanners/semgrep/pyproject.toml").is_file()
    [sast] = tomllib.loads((repo / "tools/checks/sast.toml").read_text())["instance"]
    assert sast["semgrep"] is True
    [lock] = tomllib.loads((repo / "tools/checks/dep_lock.toml").read_text())["instance"]
    assert lock["source_builds"] is True
    [cooldown] = tomllib.loads((repo / "tools/checks/dep_cooldown.toml").read_text())["instance"]
    assert cooldown["days"] == 3


def test_low_has_no_semgrep_and_says_one_day(rendered):
    repo = rendered("min-low")
    assert not (repo / "tools/checks/scanners/semgrep.yml").exists()
    assert 'exclude-newer = "1 day"' in (repo / "pyproject.toml").read_text()
    assert '"minimumReleaseAge": "1 day"' in (repo / "renovate.json").read_text()
    for text in ((repo / "pyproject.toml").read_text(), (repo / "renovate.json").read_text()):
        assert "1 days" not in text
    assert "must be 1 day old" in (repo / "pyproject.toml").read_text()
    assert "a release must be 1 day old" in (repo / "pnpm-workspace.yaml").read_text()


@pytest.mark.parametrize("profile", ["mid-medium", "full-high"])
def test_codeowners_names_all_fourteen_guard_paths(rendered, profile):
    """Without the owner's login yet, the placeholder owns each path (init step 10 fills it in)."""
    repo = rendered(profile)
    lines = owner_lines((repo / CODEOWNERS).read_text())
    assert len(GUARDED) == 14
    assert lines == [[p, "@REKHA_OWNER_TODO"] for p in GUARDED]
    [instance] = tomllib.loads((repo / "tools/checks/guard_owners.toml").read_text())["instance"]
    assert instance["guarded"] == GUARDED


def test_low_has_no_codeowners_or_guard_owners_check(rendered):
    repo = rendered("min-low")
    assert not (repo / CODEOWNERS).exists()
    assert not (repo / "tools/checks/guard_owners.toml").exists()


def test_the_guard_list_is_written_once(rendered):
    """CODEOWNERS, the guard-owners data and the guard's stack settings (which CI's tools/guard/ci.py reads)
    take the list from one partial; a literal list in any of them would let them drift (the checks' own tests
    keep a copy, GUARDED, which the renders must equal)."""
    pack = Path(__file__).resolve().parents[2] / "packs/django-react"
    partial = pack / "checks/_guard_paths.j2"
    assert partial.is_file()
    for template in (
        pack / "templates/.github/CODEOWNERS.j2",
        pack / "checks/guard_owners.toml.j2",
        pack / "templates/tools/guard/stack.toml.j2",
    ):
        text = template.read_text()
        assert "_guard_paths.j2" in text, template.name
        assert "/tools/guard/" not in text and "tools/guard/**" not in text, f"{template.name} writes the list itself"
    # The list itself: the partial also names /docs/decisions/ once more, as what leaves CODEOWNERS when an
    # agent merges (R056).
    listed = re.search(r"\{% set guarded = \[(.*?)\] %\}", partial.read_text(), re.S)
    assert listed is not None
    assert re.findall(r'"(/[^"]+)"', listed.group(1)) == GUARDED


def as_globs(codeowners_paths: list[str]) -> list[str]:
    """CODEOWNERS' `/folder/` and `/file` as the guard's globs: `folder/**` and `file`."""
    return [p[1:] + "**" if p.endswith("/") else p[1:] for p in codeowners_paths]


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_the_guards_ci_check_reads_the_same_guard_list(rendered, profile):
    """tools/guard/ci.py (core, stack-neutral) takes R-GUARDS' files from tools/guard/stack.toml, which the pack
    writes from the partial, so CI, CODEOWNERS and guard_owners.toml can't drift apart (R052)."""
    repo = rendered(profile)
    stack = tomllib.loads((repo / "tools/guard/stack.toml").read_text())
    assert stack["guard"]["files"] == as_globs(GUARDED)
    assert "GUARD_FILES = (" not in (repo / "tools/guard/ci.py").read_text()  # no list of its own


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
            helper = "expect_guarded" if never.capability in GUARD_CAPABILITIES else "expect_broken"
            want = (
                f'harness.{helper}("{never.capability}", "{never.id}", '
                f'harness.planted_{never.capability.replace("-", "_")}("{never.id}"))'
            )
            assert want in planted.read_text(), never.id
            assert f"- Planted violation: {PLANTED}/{slug(never.id)}.py" in lines, never.id
    assert registry(repo).returncode == 0


def test_the_nevers_that_check_without_the_hook_are_caught(rendered):
    """banned-api and pii-guard nevers need nothing installed: their planted tests run here. The others run
    in the sample test (boundary needs import-linter) or wait for plan 04's hook."""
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
    """Each of the 30 capabilities is in exactly one list: CHECKED (a runner and planted tests, here) or
    ELSEWHERE (plan 04's hook, plan 05's roles)."""
    lib = checklib(rendered("full-high"))
    assert set(lib.CHECKED).isdisjoint(lib.ELSEWHERE)
    assert set(lib.ELSEWHERE) == ELSEWHERE
    assert set(lib.CHECKED) | set(lib.ELSEWHERE) == set(load_capabilities())
    for capability in lib.CHECKED:
        assert lib.has_runner(capability, rendered("full-high")), capability
    for capability in GUARD_CAPABILITIES:
        assert capability in lib.CHECKED and capability in lib.GUARDED_BY_HOOK
    assert set(lib.GUARDED_BY_HOOK) == set(GUARD_CAPABILITIES)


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
        for path in s.get("needs", []):  # or a later task writes it (plan 08 T0's `built_by`)
            assert rendered_or_built_later(repo, path), f"{s['id']} needs {path}, which the render doesn't write"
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
    tests = sorted(p for p in (repo / PLANTED).glob("r_*.py"))  # the hook rules' too: the guard is rendered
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
    by_file = [p.relative_to(repo).as_posix() for p in files if "expect_guarded" not in p.read_text()]
    assert by_file == [f"{PLANTED}/r_never_1.py", f"{PLANTED}/r_never_2.py", f"{PLANTED}/r_never_7.py"]
    tests = [p.relative_to(repo).as_posix() for p in files]  # the hook kinds' nevers too
    assert len(tests) > len(by_file)
    done = in_repo(repo, "uv", "run", "pytest", *tests, "-q", "-rs", "-p", "no:cacheprovider")
    assert done.returncode == 0 and f"{len(tests)} passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert "skipped" not in done.stdout, done.stdout[-3000:]


@pytest.mark.sample
def test_a_hook_planted_test_never_skips_once_the_hook_is_rendered(installed):
    repo = installed("mid-medium")
    needs_real_hook(repo)
    hooked = [f"{PLANTED}/{name}" for name in ("r_gen.py", "r_migr.py", "r_ask.py", "r_never_2.py")]
    done = in_repo(repo, "uv", "run", "pytest", *hooked, "-q", "-rs", "-p", "no:cacheprovider")
    assert done.returncode == 0 and f"{len(hooked)} passed" in done.stdout, done.stdout[-3000:]
    assert "skipped" not in done.stdout, done.stdout[-3000:]
