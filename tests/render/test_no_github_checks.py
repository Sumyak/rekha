"""R086: a repository where GitHub's automatic checks don't run. The fact is `identities.github_checks: false` in
the profile; from it come the owner's `make merge`, what it runs, the agents' closed doors and docs/facts.md ›
Merge. A profile that doesn't say so renders exactly as before (the golden trees hold that)."""

from __future__ import annotations

import json
import subprocess
import tomllib
from typing import Any

import pytest

from guard import paths
from rekha.render import render
from tests.render.planned import planned, profile_data, text

ONE_ACCOUNT = {
    "owner_github_login": "shop-owner",
    "owner_github_id": 4242,
    "repository": "github.com/example/shop",
    "github_checks": False,
}
SETTINGS = ".claude/settings.json"


def unchecked(name: str = "full-high", **answers: Any) -> dict[str, Any]:
    return planned(profile_data(name, **answers) | {"identities": dict(ONE_ACCOUNT)})


def merge_section(files: dict[str, Any]) -> str:
    md = text(files, "docs/facts.md")
    return md.split("## Merge\n")[1].split("\n## ")[0].strip()


def test_only_the_files_that_need_the_fact_change():
    data = profile_data("full-high")
    data["identities"] = {k: v for k, v in ONE_ACCOUNT.items() if k != "github_checks"}
    before, after = planned(data), unchecked()
    assert set(before) == set(after)
    changed = {dest for dest in before if before[dest].data != after[dest].data}
    assert changed == {"docs/facts.md", SETTINGS, "tools/guard/config.toml", "tools/guard/stack.toml"}
    # all of them are Rekha's own, so a repo that is already there gets them on its next render, and back again
    assert all(after[dest].kind == "owned" for dest in changed)


def test_the_owner_gets_one_command(tmp_path):
    data = profile_data("min-low") | {"identities": dict(ONE_ACCOUNT)}
    path = tmp_path / "repo/.rekha/profile.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(data))
    render(path, tmp_path / "repo")
    dry = subprocess.run(["make", "-n", "merge", "PR=12"], cwd=tmp_path / "repo", capture_output=True, text=True)
    assert dry.returncode == 0 and '-I tools/guard/wrappers/owner_merge.py "12"' in dry.stdout, dry.stderr
    bare = subprocess.run(["make", "merge"], cwd=tmp_path / "repo", capture_output=True, text=True)
    assert bare.returncode == 2 and "PR is missing. Fix: make merge PR=12" in bare.stderr
    # every repo has the target, so what the skills say about it holds; where the checks run the script refuses
    assert text(planned(profile_data("min-low")), "Makefile") == text(unchecked("min-low"), "Makefile")


@pytest.mark.parametrize("name,audit", [("min-low", False), ("mid-medium", True), ("full-high", True)])
def test_it_runs_what_ci_would_and_the_nightly_tests(name, audit):
    steps = tomllib.loads(text(unchecked(name), "tools/guard/stack.toml"))["merge"]["step"]
    runs = [s["run"] for s in steps]
    assert runs[:2] == [["make", "setup"], ["make", "verify-full"]]
    assert (["uv", "run", "python", "-P", "tools/checks/dep_audit.py"] in runs) is audit and all(
        s["says"] for s in steps
    )
    assert "merge" not in tomllib.loads(text(planned(profile_data(name)), "tools/guard/stack.toml"))


def test_the_guards_own_tests_are_left_out_only_of_a_change_to_the_product():
    """Their result can't depend on these folders: nothing outside tools/guard, the settings of the test run and
    .rekha/roles.toml is read by them. The list is what may change, so anything not thought of runs them."""
    files = unchecked()
    light = tomllib.loads(text(files, "tools/guard/stack.toml"))["merge"]["step"][1]["light"]
    assert light["run"] == ["uv", "run", "python", "-P", "tools/verify.py", "--full", "--without", "guard-tests"]
    ladder = {s["id"] for s in tomllib.loads(text(files, "tools/verify_steps.toml"))["step"]}
    whole = tomllib.loads(text(files, "tools/guard/stack.toml"))["merge"]["step"][1]
    assert (whole["ends"], light["ends"]) == ("passed  full", "passed  full without guard-tests")
    assert whole["ladder"] == light["ladder"] == "tools/verify_steps.toml"
    assert "guard-tests" in ladder and "guard" in light["skips"] and "skipped" in light["skips"]
    covered = {d for d in files if paths.matching_rel(d, light["only"], ignore_case=False)}
    assert {"backend/config/urls.py", "docs/product.md", "frontend/src/main.tsx"} <= covered
    wrong = [d for d in covered if d.split("/")[0] not in ("backend", "frontend", "docs", "architecture")]
    assert wrong == [] and "backend/conftest.py" not in covered
    assert all("/" in glob for glob in light["only"])


def test_no_file_that_sets_how_a_tool_runs_is_called_ordinary():
    """What `make merge` needn't name is listed; everything else Rekha knows of is named, a new name of it too."""
    files = unchecked()
    ordinary = tomllib.loads(text(files, "tools/guard/stack.toml"))["merge"]["ordinary"]
    plain = {d for d in files if paths.matching_rel(d, ordinary, ignore_case=False)}
    assert {d.split("/")[0] for d in plain} == {"backend", "frontend", "docs"}
    assert {"backend/modules/orders/api.py", "frontend/src/main.tsx", "docs/product.md"} <= plain
    for rel in (
        "backend/config/settings/test.py backend/conftest.py backend/manage.py backend/ruff.toml backend/pytest.ini "
        "frontend/package.json frontend/.npmrc frontend/vitest.config.ts frontend/vitest.config.mts "
        "frontend/playwright.config.ts frontend/eslint.config.js frontend/tsconfig.json frontend/worktree.ts "
        "architecture/layers.toml uv.lock docker-compose.yml tools/argparse.py backend/modules/orders/ruff.toml"
    ).split():
        assert paths.matching_rel(rel, ordinary, ignore_case=False) is None, rel


@pytest.mark.parametrize("c2", ["person", "agent", "agent-low-risk"])
def test_no_agent_merges_there_whoever_merges_elsewhere(c2):
    files = unchecked(C2=c2)
    deny = json.loads(text(files, SETTINGS))["permissions"]["deny"]
    for rule in ("Bash(make merge*)", "Bash(*python*owner_merge.py*)", "Bash(gh pr merge*)"):
        assert rule in deny, rule
    assert "Bash(*tools/guard/wrappers/merge.py*)" in deny and len(deny) == len(set(deny))
    said = merge_section(files)
    assert "make merge PR=<n>" in said and "never merge" in said and "merge.py" not in said
    assert "make verify-full" in said and "don't wait" in said


def test_the_facts_file_stays_inside_its_limits():
    """4,000 characters for any profile (R033): no longer here than the longest text another answer gives."""
    texts = [merge_section(planned(profile_data("full-high", C2=c2))) for c2 in ("person", "agent-low-risk")]
    longest = max(len(t.removesuffix(" No GitHub repository is recorded.")) for t in texts)
    assert len(merge_section(unchecked())) <= longest


def test_the_files_written_once_hold_both_cases():
    """The skills, AGENTS.md and the deploy page are written before init knows the fact, so their words cover it."""
    files = planned(profile_data("full-high"))
    task = text(files, ".claude/skills/task/SKILL.md")
    assert "GitHub's checks don't run" in task and "`make verify-full`" in task
    assert "git switch main && git pull --ff-only && make merge PR=<number>" in task
    assert "checks don't run on this repository" in text(files, "docs/deploy.md")
    readme = text(files, "tools/guard/README.md")
    assert "actions/permissions" in readme and "enabled=false" in readme and "enabled=true" in readme
    assert "--no-github-checks" in readme
