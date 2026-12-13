import json
import subprocess
from pathlib import Path

import pytest

import rekha
from rekha.cli import main
from rekha.pack import load_pack
from rekha.preflight import PreflightReport, describe, preflight
from tests.helpers import FIXTURES

PACK = load_pack(FIXTURES, "pack-mini")


def every_tool(tool: str) -> str:
    return f"/usr/bin/{tool}"


def gh_says(code: int):
    def run(cmd, **kwargs):
        if cmd[0] == "gh":
            return subprocess.CompletedProcess(cmd, code, "", "")
        return subprocess.run(cmd, **kwargs)

    return run


def empty(folder: Path) -> None:
    folder.mkdir(exist_ok=True)


def git_init(folder: Path) -> None:
    subprocess.run(["git", "init", "-q", str(folder)], check=True)


def with_profile(folder: Path) -> None:
    (folder / ".rekha").mkdir(parents=True)
    (folder / ".rekha/profile.json").write_text("{}")


def with_draft(folder: Path) -> None:
    (folder / ".rekha").mkdir(parents=True)
    (folder / ".rekha/profile.draft.json").write_text("{}")


def with_files(folder: Path) -> None:
    folder.mkdir(exist_ok=True)
    (folder / "README.md").write_text("an existing project")


@pytest.mark.parametrize(
    "setup,state",
    [
        (empty, "empty"),
        (git_init, "new-git"),
        (with_profile, "has-profile"),
        (with_draft, "has-draft"),
        (with_files, "not-empty"),
    ],
)
def test_preflight_folder_states(tmp_path, setup, state):
    folder = tmp_path / "repo"
    setup(folder)
    report = preflight(folder, PACK, which=every_tool, run=gh_says(0))
    assert isinstance(report, PreflightReport) and report.state == state
    assert report.ok is (state in ("empty", "new-git"))


def test_a_folder_that_doesnt_exist_yet_is_empty(tmp_path):
    assert preflight(tmp_path / "new", PACK, which=every_tool, run=gh_says(0)).state == "empty"


def test_a_git_repo_with_commits_is_not_new(tmp_path):
    git_init(tmp_path)
    env = ["-c", "user.name=t", "-c", "user.email=t@example.test"]
    subprocess.run(["git", "-C", str(tmp_path), *env, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    assert preflight(tmp_path, PACK, which=every_tool, run=gh_says(0)).state == "not-empty"


def test_a_profile_wins_over_a_draft(tmp_path):
    with_profile(tmp_path)
    (tmp_path / ".rekha/profile.draft.json").write_text("{}")
    assert preflight(tmp_path, PACK, which=every_tool, run=gh_says(0)).state == "has-profile"


def test_missing_tools_listed_with_install_command(tmp_path):
    r = preflight(tmp_path, PACK, which=lambda t: None, run=gh_says(0))
    assert [t for t, _ in r.missing] == ["git", "uv", "node", "pnpm", "docker", "gh"]
    assert all(cmd for _, cmd in r.missing) and not r.ok
    assert "https://docs.astral.sh/uv/" in dict(r.missing)["uv"]


def test_gh_not_logged_in_is_reported(tmp_path):
    r = preflight(tmp_path, PACK, which=every_tool, run=gh_says(1))
    assert r.gh_logged_in is False and r.missing == [] and not r.ok
    assert "gh auth login" in describe(r)


def test_gh_missing_means_not_logged_in(tmp_path):
    r = preflight(tmp_path, PACK, which=lambda t: None if t == "gh" else every_tool(t), run=gh_says(0))
    assert r.gh_logged_in is False and [t for t, _ in r.missing] == ["gh"]


def test_gh_that_hangs_counts_as_not_logged_in(tmp_path):
    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 0))

    assert preflight(tmp_path, PACK, which=every_tool, run=slow).gh_logged_in is False


def test_ready_folder_says_so(tmp_path):
    r = preflight(tmp_path, PACK, which=every_tool, run=gh_says(0))
    assert r.ok and "ready" in describe(r)


# --- CLI ----------------------------------------------------------------------------------------


@pytest.fixture
def cli(monkeypatch):
    monkeypatch.setattr(rekha, "ROOT", FIXTURES)
    monkeypatch.setattr("rekha.preflight.shutil.which", every_tool)
    monkeypatch.setattr("rekha.preflight.subprocess.run", gh_says(0))


def test_has_profile_points_to_health(tmp_path, cli, capsys):
    with_profile(tmp_path)
    assert main(["check", "preflight", str(tmp_path), "--pack", "pack-mini"]) == 1
    out = capsys.readouterr().out
    assert "/rekha:health" in out


def test_has_draft_offers_to_resume(tmp_path, cli, capsys):
    with_draft(tmp_path)
    assert main(["check", "preflight", str(tmp_path), "--pack", "pack-mini"]) == 1
    assert "resume" in capsys.readouterr().out


def test_preflight_cli_json(tmp_path, cli, capsys):
    assert main(["check", "preflight", str(tmp_path), "--pack", "pack-mini", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown == {"state": "empty", "ok": True, "missing": [], "gh_logged_in": True, "message": shown["message"]}


def test_preflight_cli_defaults_to_the_current_folder(tmp_path, cli, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "x.txt").write_text("x")
    assert main(["check", "preflight", "--pack", "pack-mini"]) == 1
    assert "not-empty" in capsys.readouterr().out
