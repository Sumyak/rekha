"""Dependency settings (section 05): the cooldown in uv, pnpm and Renovate by level (1 / 3 / 7 days),
no source builds only at High, and pnpm runs install scripts only for packages on its allow list."""

import json
import re
import tomllib

import pytest


def uv_settings(repo) -> dict:
    return tomllib.loads((repo / "pyproject.toml").read_text())["tool"]["uv"]


def pnpm_setting(repo, name: str) -> str:
    found = re.search(rf"^{name}: (\S+)", (repo / "pnpm-workspace.yaml").read_text(), re.M)
    assert found, f"pnpm-workspace.yaml has no {name}"
    return found.group(1)


@pytest.mark.parametrize("profile,days", [("min-low", 1), ("full-high", 7)])
def test_cooldown_days_in_uv_pnpm_and_renovate(rendered, profile, days):
    repo = rendered(profile)
    spoken = f"{days} day{'s' if days != 1 else ''}"  # "1 day", never "1 days"
    assert uv_settings(repo)["exclude-newer"] == spoken
    assert pnpm_setting(repo, "minimumReleaseAge") == str(days * 24 * 60)  # minutes
    renovate = json.loads((repo / "renovate.json").read_text())
    assert renovate["minimumReleaseAge"] == spoken
    assert renovate["internalChecksFilter"] == "strict"  # a release still in its cooldown isn't proposed


def test_medium_would_be_three_days():
    from rekha.derive import load_levels

    days = {name: row["dep"]["cooldown_days"] for name, row in load_levels()["level"].items()}
    assert days == {"low": 1, "medium": 3, "high": 7}


def test_no_source_builds_only_at_high(rendered):
    assert uv_settings(rendered("full-high"))["no-build"] is True
    assert "no-build" not in uv_settings(rendered("min-low"))


def test_pnpm_runs_install_scripts_only_for_the_allow_list(repo, pack):
    """pnpm's allow list is `allowBuilds` (a map of package: true). `onlyBuiltDependencies` was replaced
    by it in pnpm 11 and has been silently ignored since (pnpm's changelog says so, and pnpm 12 fails an
    install on a build that only the old setting names), so writing the old name would allow nothing."""
    assert int(pack.versions["pnpm"].split(".")[0]) >= 11
    text = (repo / "pnpm-workspace.yaml").read_text()
    assert re.search(r"^packages:\n  - frontend$", text, re.M)
    assert re.search(r"^allowBuilds: \{\}$", text, re.M)  # an empty map is a real answer: nothing builds
    assert "onlyBuiltDependencies" not in text
    assert "dangerouslyAllowAllBuilds" not in text


def test_pre_commit_is_a_dev_dependency_at_the_packs_pin(repo, pack):
    dev = tomllib.loads((repo / "pyproject.toml").read_text())["dependency-groups"]["dev"]
    assert f"pre-commit=={pack.versions['pre_commit']}" in dev
    assert re.fullmatch(r"\d+\.\d+\.\d+", pack.versions["pre_commit"])


def test_rekha_logs_are_git_ignored(repo):
    assert ".rekha/logs/" in (repo / ".gitignore").read_text().splitlines()


def test_dependency_files_are_owned_and_docs_are_seeded(repo):
    kinds = {p: e["kind"] for p, e in json.loads((repo / ".rekha/manifest.json").read_text())["files"].items()}
    for path in ("renovate.json", "pyproject.toml", "pnpm-workspace.yaml", "package.json"):
        assert kinds[path] == "owned", path
    for path in ("AGENTS.md", "CLAUDE.md", "docs/product.md", "docs/deploy.md", "docs/glossary.md", "docs/cleanup.md"):
        assert kinds[path] == "seeded", path
