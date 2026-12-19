"""G4 (R058, R063): the standing grants the pack renders for Renovate, besides R052's action pins: versions of
the Python and npm packages already listed, and the Postgres image's digest. Each has its stack.toml table,
its own seeded decision naming its grant and nothing else, its own Renovate rule and body, and the hash form
that lets a bump through without a record. A re-render never seeds a decision number the team already used."""

from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest

import rekha
from rekha.manifest import Manifest
from rekha.render import RenderError, render
from tests.pack.conftest import render_variant

GRANTS = {  # number: (stack.toml table, grant name, files, the Renovate manager)
    "0003": ("dependency_pins.python", "renovate-python-versions", ["pyproject.toml"], "pep621"),
    "0004": ("dependency_pins.node", "renovate-npm-versions", ["package.json", "frontend/package.json"], "npm"),
    "0005": ("image_digest", "renovate-postgres-digest", ["docker-compose.yml"], "docker-compose"),
}
FORMS = {
    "pyproject.toml": "python-versions",
    "package.json": "npm-versions",
    "frontend/package.json": "npm-versions",
    "docker-compose.yml": "image-digests",
}


def _guard():
    import sys

    core = str(rekha.ROOT / "core")
    if core not in sys.path:
        sys.path.insert(0, core)
    from guard import decisions, pins

    return decisions, pins


def table(stack: dict, dotted: str) -> dict:
    for key in dotted.split("."):
        stack = stack[key]
    return stack


def test_the_stack_lists_one_grant_per_kind(repo):
    stack = tomllib.loads((repo / "tools/guard/stack.toml").read_text())
    for _, (where, grant, files, _) in GRANTS.items():
        got = table(stack, where)
        assert got["grant"] == grant and got["files"] == files
        assert got["author"] == "renovate[bot]" and got["branch_prefix"] == "renovate/"
    assert table(stack, "dependency_pins.python")["lockfiles"] == ["uv.lock"]
    assert table(stack, "dependency_pins.node")["lockfiles"] == ["pnpm-lock.yaml"]
    assert table(stack, "image_digest")["image"] == "postgres"
    _guard()  # the rendered settings load in the guard itself
    from guard.config import load_config

    kinds = [g.kind for g in load_config(repo).standing]
    assert kinds == ["action_pins", "python", "node", "image_digest"]


def test_each_seeded_decision_names_its_grant_and_nothing_else(repo):
    decisions, _ = _guard()
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
    names = {grant for _, grant, _, _ in GRANTS.values()} | {"renovate-action-pins"}
    for number, (_, grant, files, _) in GRANTS.items():
        found = list((repo / "docs/decisions").glob(f"{number}-*.md"))
        assert len(found) == 1, number
        rel = f"docs/decisions/{found[0].name}"
        assert manifest[rel]["kind"] == "seeded"
        text = found[0].read_text()
        assert "\n- Modules: repo\n" in text
        read = decisions.read_grant(found[0].name, found[0].read_bytes())
        assert read is not None and read[0] == number
        assert [n for n in sorted(names) if decisions.names(read[1], n)] == [grant]
        assert not any(decisions.names(read[1], f) for f in files)  # no yes for any edit of the file itself


def test_renovate_keeps_each_kind_apart_and_names_its_decision(repo):
    rules = json.loads((repo / "renovate.json").read_text())["packageRules"]
    prefixes = []
    for number, (_, _, _, manager) in GRANTS.items():
        # The standing grant's rule (plan 08 T11 adds a second Compose rule, for its other updates, before it)
        rule = next(r for r in rules if r.get("matchManagers") == [manager] and "automerge" in r)
        decision = rule["prBodyTemplate"].split("## Decision\n", 1)[1].split("\n## ", 1)[0]
        assert f"standing decision {number}" in decision and "accept_edit" not in decision
        assert rule["automerge"] is False  # the fixtures' C2 = person: the owner merges (R063)
        prefixes.append(rule["additionalBranchPrefix"])
    assert len(set(prefixes)) == 3
    actions = next(r for r in rules if r.get("matchManagers") == ["github-actions"])
    assert "automerge" not in actions and "additionalBranchPrefix" not in actions  # R052's route, unchanged


@pytest.mark.parametrize("merges", ["agent", "agent-low-risk"])
def test_when_an_agent_merges_renovates_library_and_postgres_updates_merge_unattended(tmp_path, merges):
    """R063: libraries and the Postgres digest merge with nobody there; action pins stay owner-merged."""

    def edit(data):
        data["answers"]["C2"] = merges

    repo = render_variant(tmp_path, f"c2-{merges}", edit, profile="full-high")
    rules = json.loads((repo / "renovate.json").read_text())["packageRules"]
    # action pins; Compose images pinned (plan 08 T11); every digest's cooldown (T11); then the three grants
    on = [r for r in rules if r.get("enabled", True)]  # the overrides' rule only switches Renovate off for a file
    assert [r.get("automerge") for r in on] == [None, None, None, True, True, True]
    assert "nobody: Renovate merges it" in next((repo / "docs/decisions").glob("0003-*.md")).read_text()


def test_the_dependency_files_are_hashed_without_their_versions(repo):
    _, pins = _guard()
    manifest = Manifest.load(repo)
    for rel, form in FORMS.items():
        entry = manifest.get(rel)
        assert entry is not None and entry.kind == "owned" and entry.hash == form
        assert entry.sha256 == pins.digest((repo / rel).read_bytes(), form)


def test_a_version_bump_is_not_drift_and_a_new_package_is(tmp_path, rendered):
    repo = tmp_path / "repo"
    shutil.copytree(rendered("min-low"), repo)
    path = repo / "pyproject.toml"
    text = path.read_text()
    assert '"django==' in text
    path.write_text(_bump(text))
    assert Manifest.load(repo).drift(repo) == []
    path.write_text(_bump(text).replace("dependencies = [\n", 'dependencies = [\n    "requests==2.40.0",\n', 1))
    assert [d.path for d in Manifest.load(repo).drift(repo)] == ["pyproject.toml"]


def _bump(text: str) -> str:
    """Every listed Python package one version on, as Renovate would move them (made-up versions)."""
    import re

    return re.sub(r'(    "[A-Za-z0-9._\[\]-]+==)([0-9][^"]*)(")', r"\g<1>99.0.0\3", text)


# --- the PR #6 review: a re-render never seeds a second decision with a number the team used ---------------------


def _copy(rendered, tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(rendered("min-low"), repo)
    return repo


def test_a_re_render_onto_its_own_decision_number_refuses_with_a_fix(tmp_path, rendered):
    """A repo rendered before 0003 was seeded, which then wrote its own 0003: the re-render refuses, writes
    nothing, and says how to renumber."""
    repo = _copy(rendered, tmp_path)
    data = json.loads((repo / ".rekha/manifest.json").read_text())
    del data["files"]["docs/decisions/0003-renovate-python-versions.md"]
    (repo / ".rekha/manifest.json").write_text(json.dumps(data, indent=2))
    (repo / "docs/decisions/0003-renovate-python-versions.md").unlink()
    (repo / "docs/decisions/0003-orders-export.md").write_text("# 0003 · Orders export\n")
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    with pytest.raises(RenderError) as refused:
        render(repo / ".rekha/profile.json", repo)
    message = str(refused.value)
    assert "0003-orders-export.md already has the number 0003" in message and "Nothing was written" in message
    assert "Fix: renumber yours" in message and "docs/decisions/0006-orders-export.md" in message
    assert {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()} == before


def test_a_re_render_of_an_untouched_repo_keeps_the_seeded_decisions(tmp_path, rendered):
    repo = _copy(rendered, tmp_path)
    result = render(repo / ".rekha/profile.json", repo)
    assert "docs/decisions/0003-renovate-python-versions.md" in result.kept_seeded
