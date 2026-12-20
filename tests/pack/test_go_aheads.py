"""G3 (R056, R059, R061) in the rendered repo: the approvals workflow that turns the owner's comment into the
`rekha/approvals` status, and who code-owns the decisions at each merge choice."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.pack.conftest import render_variant

APPROVALS = ".github/workflows/approvals.yml"
CODEOWNERS = ".github/CODEOWNERS"
GUARD_PATHS = [
    "/.claude/",
    "/.rekha/",
    "/tools/",
    "/.github/",
    "/.github/workflows/",
    "/.githooks/",
    "/Makefile",
    "/GNUmakefile",
    "/makefile",
    "/.pre-commit-config.yaml",
    "/pnpm-workspace.yaml",
    "/renovate.json",
    "/uv.toml",
    "/.npmrc",
    "/frontend/.npmrc",
    "/.pnpmfile.cjs",
    "/ruff.toml",
    "/.ruff.toml",
    "/pyrightconfig.json",
    "/.semgrepignore",
    "/.gitleaksignore",
    "/pytest.ini",
    "/conftest.py",
]
DECISIONS = "/docs/decisions/"


def variant(tmp_path: Path, level: str, merges: str) -> Path:
    def edit(data: dict[str, Any]) -> None:
        data["strictness"] = data["answers"]["B1"] = level
        data["answers"]["C2"] = merges
        data["identities"] = {"owner_github_login": "orders-owner", "owner_github_id": 1001}

    return render_variant(tmp_path, f"{level}-{merges}", edit, profile="full-high")


def owner_paths(repo: Path) -> list[str]:
    lines = (repo / CODEOWNERS).read_text().splitlines()
    return [line.split()[0] for line in lines if line.strip() and not line.startswith("#")]


@pytest.mark.parametrize("level", ["medium", "high"])
def test_the_approvals_workflow_runs_only_base_branch_code(level: str, tmp_path: Path):
    repo = variant(tmp_path, level, "person")
    text = (repo / APPROVALS).read_text()
    wf = yaml.safe_load(text)
    on = wf[True]  # YAML 1.1 reads the key `on` as True
    assert set(on) == {"issue_comment", "pull_request_target"}
    assert on["issue_comment"]["types"] == ["created", "edited", "deleted"]
    assert on["pull_request_target"]["types"] == ["opened", "synchronize", "reopened"]
    assert wf["permissions"] == {"contents": "read", "pull-requests": "read", "statuses": "write"}
    [job] = wf["jobs"].values()
    assert "permissions" not in job
    checkout, approvals = job["steps"]
    assert checkout["uses"].startswith("actions/checkout@") and len(checkout["uses"].split("@")[1].split()[0]) == 40
    assert "ref" not in checkout["with"] and "repository" not in checkout["with"]  # the default branch only
    assert checkout["with"]["persist-credentials"] is False
    assert checkout["with"]["sparse-checkout"].split() == ["tools/guard", ".rekha/profile.json"]
    assert approvals["run"] == 'python3 -I tools/guard/approvals.py --pr "$PR_NUMBER"'
    assert approvals["env"]["GH_TOKEN"] == "${{ github.token }}"
    for never in ("head.sha", "head.ref", "github.head_ref", "secrets.", "GITHUB_TOKEN", "pull_request.head"):
        assert never not in text, never
    # its pinned actions move on R052's route like verify.yml's
    stack = tomllib.loads((repo / "tools/guard/stack.toml").read_text())
    assert APPROVALS in stack["action_pins"]["files"]
    assert ("At High that status is required" in text) is (level == "high")


def test_low_has_no_approvals_workflow(tmp_path: Path):
    repo = variant(tmp_path, "low", "person")
    assert not (repo / APPROVALS).exists()
    stack = tomllib.loads((repo / "tools/guard/stack.toml").read_text())
    assert APPROVALS not in stack["action_pins"]["files"]


@pytest.mark.parametrize("level", ["medium", "high"])
def test_decisions_are_not_code_owned_when_an_agent_merges(level: str, tmp_path: Path):
    """With "an agent merges" a pull request that records a decision doesn't wait for the owner's review;
    the transcript check (R056), CI's R052 check and, at High, the owner's comment (R061) stand behind it."""
    repo = variant(tmp_path, level, "agent")
    assert owner_paths(repo) == GUARD_PATHS
    guard_owners = tomllib.loads((repo / "tools/checks/guard_owners.toml").read_text())
    [instance] = guard_owners["instance"]
    assert instance["guarded"] == GUARD_PATHS


@pytest.mark.parametrize("merges", ["person", "agent-low-risk"])
@pytest.mark.parametrize("level", ["medium", "high"])
def test_decisions_stay_code_owned_when_a_person_merges(level: str, merges: str, tmp_path: Path):
    repo = variant(tmp_path, level, merges)
    assert owner_paths(repo) == [*GUARD_PATHS, DECISIONS]


@pytest.mark.parametrize("merges", ["person", "agent", "agent-low-risk"])
def test_guard_files_stay_code_owned(merges: str, tmp_path: Path):
    """Changing the agent's own rules still waits for the owner, at every merge choice; and the guard's CI
    check keeps the decisions among the guard files either way."""
    repo = variant(tmp_path, "high", merges)
    assert owner_paths(repo)[: len(GUARD_PATHS)] == GUARD_PATHS
    stack = tomllib.loads((repo / "tools/guard/stack.toml").read_text())
    assert "docs/decisions/**" in stack["guard"]["files"]
