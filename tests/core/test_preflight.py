import json
import os
import subprocess
from pathlib import Path

import pytest

import rekha
from rekha.cli import main
from rekha.pack import load_pack
from rekha.preflight import PreflightReport, describe, preflight
from tests.helpers import FIXTURES

PACK = load_pack(FIXTURES, "pack-mini")
REAL_RUN = subprocess.run  # the CLI tests patch subprocess.run; the folders are still made with git


def every_tool(tool: str) -> str:
    return f"/usr/bin/{tool}"


def gh_says(code: int):
    def run(cmd, **kwargs):
        if cmd[0] == "gh":
            return subprocess.CompletedProcess(cmd, code, "", "")
        if cmd[0] in ("docker", "node"):  # the machine's own Docker and Node are not what these tests are about
            return subprocess.CompletedProcess(cmd, 0, "v24.1.0\n" if cmd[0] == "node" else "", "")
        return REAL_RUN(cmd, **kwargs)

    return run


def empty(folder: Path) -> None:
    folder.mkdir(exist_ok=True)


def git_init(folder: Path) -> None:
    REAL_RUN(["git", "init", "-q", str(folder)], check=True)


def commit(folder: Path) -> None:
    env = ["-c", "user.name=t", "-c", "user.email=t@example.test"]
    REAL_RUN(["git", "-C", str(folder), *env, "commit", "-q", "--allow-empty", "-m", "x"], check=True)


def with_profile(folder: Path) -> None:
    """A finished setup: a confirmed profile in a repo with its first commit."""
    git_init(folder)
    (folder / ".rekha").mkdir(parents=True)
    (folder / ".rekha/profile.json").write_text("{}")
    commit(folder)


def with_unfinished_setup(folder: Path) -> None:
    """What init's 3-tries stop leaves: a confirmed profile and the render, no commit yet."""
    git_init(folder)
    (folder / ".rekha").mkdir(parents=True)
    (folder / ".rekha/profile.json").write_text("{}")
    (folder / "Makefile").write_text("verify:\n")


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
        (with_unfinished_setup, "unfinished-setup"),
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


# --- a folder that was started (the init skill's review): each was seen failing first ----------------------


def state_of(folder: Path) -> str:
    return preflight(folder, PACK, which=every_tool, run=gh_says(0)).state


def test_a_draft_among_other_files_is_not_empty(tmp_path):
    """The draft ranked above the folder's other files: a project folder with a draft read has-draft."""
    with_draft(tmp_path)
    (tmp_path / "notes.txt").write_text("the owner's own file")
    assert state_of(tmp_path) == "not-empty"


def test_a_draft_and_its_backup_are_a_draft(tmp_path):
    """Every save writes the draft and its backup beside it: the two together are still has-draft, in a plain
    folder and in a new git repo."""
    for folder in (tmp_path / "plain", tmp_path / "git"):
        folder.mkdir()
        if folder.name == "git":
            git_init(folder)
        with_draft(folder)
        (folder / ".rekha/profile.draft.backup.json").write_text("{}")
        assert state_of(folder) == "has-draft", folder.name


def test_a_draft_beside_other_rekha_files_or_a_commit_is_not_empty(tmp_path):
    other = tmp_path / "other"
    with_draft(other)
    (other / ".rekha/manifest.json").write_text("{}")
    assert state_of(other) == "not-empty"
    committed = tmp_path / "committed"
    git_init(committed)
    commit(committed)
    with_draft(committed)
    assert state_of(committed) == "not-empty"


def test_only_a_backup_left_is_not_a_draft(tmp_path):
    """Starting again means deleting the whole .rekha folder; a backup left behind is not a draft to resume."""
    (tmp_path / ".rekha").mkdir()
    (tmp_path / ".rekha/profile.draft.backup.json").write_text("{}")
    assert state_of(tmp_path) == "not-empty"


def test_a_confirmed_profile_with_no_commit_is_an_unfinished_setup(tmp_path):
    """What init's 3-tries stop leaves (a confirmed profile, the render, no commit), with or without git yet."""
    with_unfinished_setup(tmp_path / "git")
    assert state_of(tmp_path / "git") == "unfinished-setup"
    plain = tmp_path / "plain"
    (plain / ".rekha").mkdir(parents=True)
    (plain / ".rekha/profile.json").write_text("{}")
    assert state_of(plain) == "unfinished-setup"


def test_an_unfinished_setup_offers_to_carry_on_from_the_render(tmp_path):
    with_unfinished_setup(tmp_path)
    report = preflight(tmp_path, PACK, which=every_tool, run=gh_says(0))
    said = describe(report)
    assert not report.ok and "unfinished-setup" in said and "render" in said and "/rekha:init" in said
    assert "/rekha:health" not in said


# --- the review of the CLI fixes (2026-12-18): each was seen failing first ------------------------------------


def orphan(folder: Path) -> None:
    """A repo whose history is on `main` while HEAD sits on a branch with no commit yet."""
    git_init(folder)
    commit(folder)
    REAL_RUN(["git", "-C", str(folder), "switch", "-q", "--orphan", "fresh"], check=True)


def test_a_commit_on_another_branch_is_a_commit(tmp_path):
    """Only HEAD was asked, so a repo with its history on another branch read as having no commit: a finished
    setup read unfinished-setup (render again, make a "first commit"), and a used repo read new-git."""
    for name in ("profile", "draft", "bare"):
        orphan(tmp_path / name)
    (tmp_path / "profile/.rekha").mkdir()
    (tmp_path / "profile/.rekha/profile.json").write_text("{}")
    with_draft(tmp_path / "draft")
    assert state_of(tmp_path / "profile") == "has-profile"
    assert state_of(tmp_path / "draft") == "not-empty"
    assert state_of(tmp_path / "bare") == "not-empty"


def test_a_commit_that_only_a_remote_branch_holds_is_a_commit(tmp_path):
    source = tmp_path / "source"
    git_init(source)
    commit(source)
    folder = tmp_path / "repo"
    git_init(folder)
    REAL_RUN(["git", "-C", str(folder), "fetch", "-q", str(source), "HEAD:refs/remotes/origin/main"], check=True)
    assert state_of(folder) == "not-empty"


def test_a_git_folder_that_git_cant_read_counts_as_a_commit(tmp_path):
    """git answers with an error for a `.git` it can't read (damaged, or not this user's): that read as "no
    commit", so a finished setup read unfinished-setup. When git can't say, nothing is started or carried on."""
    for name in ("profile", "draft", "bare"):
        (tmp_path / name / ".git").mkdir(parents=True)
    (tmp_path / "profile/.rekha").mkdir()
    (tmp_path / "profile/.rekha/profile.json").write_text("{}")
    with_draft(tmp_path / "draft")
    assert state_of(tmp_path / "profile") == "has-profile"
    assert state_of(tmp_path / "draft") == "not-empty"
    assert state_of(tmp_path / "bare") == "not-empty"


def test_git_that_hangs_counts_as_a_commit(tmp_path):
    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 0))

    with_unfinished_setup(tmp_path)
    assert preflight(tmp_path, PACK, which=every_tool, run=slow).state == "has-profile"


def test_without_git_installed_the_folder_reads_as_before(tmp_path):
    """git is then in `missing`, and preflight runs again once it is installed."""
    git_init(tmp_path)
    without_git = lambda tool: None if tool == "git" else every_tool(tool)  # noqa: E731
    assert preflight(tmp_path, PACK, which=without_git, run=gh_says(0)).state == "new-git"


def test_a_linked_rekha_folder_is_not_this_folders_setup(tmp_path):
    """`.rekha` as a link to another folder's: its profile read as this folder's unfinished setup (the render
    would follow), and its draft as this folder's, saved through the link. A link is another folder's file."""
    for kind in ("profile.json", "profile.draft.json"):
        other = tmp_path / f"other-{kind}"
        (other / ".rekha").mkdir(parents=True)
        (other / ".rekha" / kind).write_text("{}")
        folder = tmp_path / f"linked-{kind}"
        folder.mkdir()
        (folder / ".rekha").symlink_to(other / ".rekha", target_is_directory=True)
        assert state_of(folder) == "not-empty", kind
        own = tmp_path / f"own-{kind}"
        (own / ".rekha").mkdir(parents=True)
        (own / ".rekha" / kind).symlink_to(other / ".rekha" / kind)
        assert state_of(own) == "not-empty", kind


def local_settings(folder: Path) -> None:
    (folder / ".claude").mkdir(parents=True, exist_ok=True)
    (folder / ".claude/settings.local.json").write_text('{"permissions": {"allow": ["Bash(rekha check:*)"]}}')


def test_the_agents_own_local_settings_dont_make_a_folder_not_empty(tmp_path):
    """Answering "don't ask again" to a permission prompt makes the agent's app write .claude/settings.local.json in
    the folder, during `/rekha:init` itself: the next preflight then read `not-empty`, in a fresh folder and for
    a draft to resume. That one file (per-person, git-ignored by the render) is not the folder's content."""
    fresh, new_git, draft = tmp_path / "fresh", tmp_path / "new-git", tmp_path / "draft"
    for folder in (fresh, new_git, draft):
        local_settings(folder)
    git_init(new_git)
    git_init(draft)
    with_draft(draft)
    assert state_of(fresh) == "empty"
    assert state_of(new_git) == "new-git"
    assert state_of(draft) == "has-draft"


def test_anything_else_in_the_agents_folder_still_counts(tmp_path):
    shared, more, linked = tmp_path / "shared", tmp_path / "more", tmp_path / "linked"
    (shared / ".claude").mkdir(parents=True)
    (shared / ".claude/settings.json").write_text("{}")  # the project's own settings: a file of the folder's
    local_settings(more)
    (more / ".claude/skills").mkdir()
    (tmp_path / "elsewhere").mkdir()
    linked.mkdir()
    (linked / ".claude").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    for folder in (shared, more, linked):
        assert state_of(folder) == "not-empty", folder.name
        with_draft(folder)
        assert state_of(folder) == "not-empty", folder.name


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
    assert "/rekha:health" in out and "no health check is built yet" not in out


def test_has_draft_offers_to_resume(tmp_path, cli, capsys):
    with_draft(tmp_path)
    assert main(["check", "preflight", str(tmp_path), "--pack", "pack-mini"]) == 1
    assert "resume" in capsys.readouterr().out


def test_preflight_cli_json(tmp_path, cli, capsys):
    assert main(["check", "preflight", str(tmp_path), "--pack", "pack-mini", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    said = {"state": "empty", "ok": True, "missing": [], "gh_logged_in": True, "cloud": False, "makes_repos": False}
    assert shown == said | {"message": shown["message"]}


def test_preflight_cli_defaults_to_the_current_folder(tmp_path, cli, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "x.txt").write_text("x")
    assert main(["check", "preflight", "--pack", "pack-mini"]) == 1
    assert "not-empty" in capsys.readouterr().out


# --- Node's version, and no pnpm (2026-12-19, try 3) ----------------------------------------------

DJANGO_REACT = load_pack(rekha.ROOT, "django-react")


def node_says(version: str, code: int = 0):
    def run(cmd, **kwargs):
        if cmd[0] == "node":
            return subprocess.CompletedProcess(cmd, code, version + "\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return run


def test_pnpm_is_not_asked_for_because_make_setup_installs_it(tmp_path):
    r = preflight(
        tmp_path, DJANGO_REACT, which=lambda t: None if t == "pnpm" else every_tool(t), run=node_says("v24.1.0")
    )
    assert r.missing == [] and r.ok
    nothing = preflight(tmp_path, DJANGO_REACT, which=lambda t: None, run=node_says("v24.1.0"))
    assert [t for t, _ in nothing.missing] == ["git", "uv", "node", "docker", "gh"]
    assert "pnpm" not in describe(nothing) and "corepack" not in describe(nothing)


def test_a_node_older_than_the_pack_needs_is_reported_before_the_interview(tmp_path):
    r = preflight(tmp_path, DJANGO_REACT, which=every_tool, run=node_says("v22.11.0"))
    [(tool, how)] = r.missing
    assert tool == "node" and "22.11.0" in how and "24" in how and "https://nodejs.org" in how
    assert "brew upgrade node" in how and "run /rekha:init again" in how
    assert not r.ok and "Node 22.11.0 is too old" in describe(r)


@pytest.mark.parametrize("version", ["v24.0.0", "v24.24.0", "v25.1.0", "v26.0.1"])
def test_a_new_enough_node_passes(tmp_path, version):
    assert preflight(tmp_path, DJANGO_REACT, which=every_tool, run=node_says(version)).missing == []


@pytest.mark.parametrize("code,out", [(0, "garbage"), (1, "")])
def test_a_node_that_says_nothing_readable_is_left_to_setup(tmp_path, code, out):
    assert preflight(tmp_path, DJANGO_REACT, which=every_tool, run=node_says(out, code)).missing == []


def test_a_node_that_cannot_be_run_is_left_to_setup(tmp_path):
    def broken(cmd, **kwargs):
        raise OSError("no such file")

    assert preflight(tmp_path, DJANGO_REACT, which=every_tool, run=broken).missing == []


def docker_says(code: int):
    def run(cmd, **kwargs):
        if cmd[0] == "docker":
            return subprocess.CompletedProcess(cmd, code, "", "Cannot connect to the Docker daemon")
        return node_says("v24.1.0")(cmd, **kwargs)

    return run


def test_docker_that_is_installed_but_not_running_is_reported(tmp_path):
    r = preflight(tmp_path, DJANGO_REACT, which=every_tool, run=docker_says(1))
    [(tool, how)] = r.missing
    assert tool == "docker" and "not running" in how and "Docker Desktop" in how and "run /rekha:init again" in how
    assert not r.ok and "Docker is installed but not running" in describe(r)
    assert preflight(tmp_path, DJANGO_REACT, which=every_tool, run=docker_says(0)).missing == []


def test_docker_that_hangs_counts_as_not_running(tmp_path):
    def slow(cmd, **kwargs):
        if cmd[0] == "docker":
            raise subprocess.TimeoutExpired(cmd, 20)
        return node_says("v24.1.0")(cmd, **kwargs)

    assert [t for t, _ in preflight(tmp_path, DJANGO_REACT, which=every_tool, run=slow).missing] == ["docker"]


def test_missing_docker_is_still_the_install_message(tmp_path):
    r = preflight(
        tmp_path, DJANGO_REACT, which=lambda t: None if t == "docker" else every_tool(t), run=node_says("v24.1.0")
    )
    assert dict(r.missing)["docker"].startswith("install Docker")


# --- a Claude Code cloud session (R108): seen there with Node 22 first, Docker stopped, `gh auth status` red ----


def cloud_says(calls: list, signed_in: bool = True):
    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "node":
            return subprocess.CompletedProcess(cmd, 0, "v22.24.0\n", "")
        if cmd[0] == "docker" or cmd[:2] == ["gh", "auth"]:
            return subprocess.CompletedProcess(cmd, 1, "", "")
        if cmd[0] == "gh":
            return subprocess.CompletedProcess(cmd, 0 if signed_in else 1, "", "")
        return REAL_RUN(cmd, **kwargs)

    return run


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    (tmp_path / "node24").mkdir()
    (tmp_path / "node24/node").write_text("")
    monkeypatch.setattr("rekha.preflight.NODES", str(tmp_path / "node{}"))
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    git_init(tmp_path / "new")
    REAL_RUN(["git", "init", "-q", "--bare", str(tmp_path / "origin.git")], check=True)
    origin = ["remote", "add", "origin", str(tmp_path / "origin.git")]
    REAL_RUN(["git", "-C", str(tmp_path / "new"), *origin], check=True)
    return load_pack(rekha.ROOT, "django-react")


def test_a_cloud_session_that_may_not_push_is_told_before_the_interview(tmp_path, cloud):
    """The account may write to the repo and the session still not: the answers would be lost at the very end."""
    assert preflight(tmp_path / "new", cloud, which=every_tool, run=cloud_says([])).ok
    assert preflight(tmp_path / "new", cloud, which=every_tool, run=cloud_says([])).state == "new-git"  # still
    refs = REAL_RUN(["git", "-C", str(tmp_path / "origin.git"), "for-each-ref"], capture_output=True, text=True)
    assert refs.stdout == ""

    def refused(cmd, **kwargs):
        if "push" in cmd:
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: unable to access: The requested URL returned 403")
        return cloud_says([])(cmd, **kwargs)

    report = preflight(tmp_path / "new", cloud, which=every_tool, run=refused)
    assert [what for what, _ in report.missing] == ["leave to push"] and not report.ok
    assert "claude.ai/connect-github" in describe(report)


def test_a_cloud_session_is_ready_as_it_comes(tmp_path, cloud, monkeypatch):
    report = preflight(tmp_path / "new", cloud, which=every_tool, run=cloud_says([]))
    assert report.ok and report.cloud, describe(report)
    monkeypatch.delenv("CLAUDE_CODE_REMOTE")
    report = preflight(tmp_path / "new", cloud, which=every_tool, run=cloud_says([]))
    assert {tool for tool, _ in report.missing} == {"node", "docker"} and not report.gh_logged_in
    assert not report.cloud


def test_a_cloud_session_with_no_repo_to_push_to_is_told_before_the_interview(tmp_path, cloud, monkeypatch):
    for folder in (tmp_path / "bare", tmp_path / "plain"):
        folder.mkdir()
    git_init(tmp_path / "bare")
    for folder in ("bare", "plain"):
        report = preflight(tmp_path / folder, cloud, which=every_tool, run=cloud_says([]))
        assert not report.ok and "https://claude.ai/code" in describe(report)
        assert [what for what, _ in report.missing] == ["a GitHub repo"]
    (tmp_path / "plain/session.log").write_text("an ordinary chat's folder holds files of its own")
    report = preflight(tmp_path / "plain", cloud, which=every_tool, run=cloud_says([]))
    assert report.state == "not-empty" and "not-empty" not in describe(report)  # the clone will be the folder
    monkeypatch.delenv("CLAUDE_CODE_REMOTE")
    assert "not-empty" in describe(preflight(tmp_path / "plain", PACK, which=every_tool, run=gh_says(0)))
    assert preflight(tmp_path / "bare", PACK, which=every_tool, run=gh_says(0)).ok  # a computer keeps it


def test_a_cloud_session_knows_whether_it_may_make_the_repo(tmp_path, cloud):
    """A session held to its own repos gets a 403 for the account's list, where a new one is made too."""
    (tmp_path / "plain").mkdir()
    calls: list = []
    assert preflight(tmp_path / "plain", cloud, which=every_tool, run=cloud_says(calls)).makes_repos
    assert ["gh", "api", "user/repos?per_page=1", "--silent"] in calls

    def held(cmd, **kwargs):
        if "user/repos?per_page=1" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", "gh: This GitHub API path is not available (HTTP 403)")
        return cloud_says([])(cmd, **kwargs)

    assert not preflight(tmp_path / "plain", cloud, which=every_tool, run=held).makes_repos
    assert not preflight(tmp_path / "new", cloud, which=every_tool, run=cloud_says(calls := [])).makes_repos
    assert ["gh", "api", "user/repos?per_page=1", "--silent"] not in calls  # it has its repo: nothing to ask


def test_a_cloud_session_still_says_what_is_really_missing(tmp_path, cloud):
    (tmp_path / "node24/node").unlink()
    no_docker = lambda tool: None if tool in ("docker", "dockerd") else every_tool(tool)  # noqa: E731
    report = preflight(tmp_path / "new", cloud, which=no_docker, run=cloud_says([], signed_in=False))
    assert {tool for tool, _ in report.missing} == {"node", "docker"}
    assert "claude.ai/connect-github" in describe(report) and "gh auth login" not in describe(report)


def test_the_repo_looks_for_node_where_preflight_does():
    from rekha.preflight import NODES

    tool = rekha.ROOT / "core/templates/tools/worktree_env.py"
    assert f'NODES = "{NODES}"' in tool.read_text()


def test_git_without_a_name_is_said_before_the_interview(tmp_path, monkeypatch):
    """The first commit failed with "Author identity unknown" after every answer, the render and the checks."""
    for name in [n for n in os.environ if n.startswith(("GIT_AUTHOR", "GIT_COMMITTER", "EMAIL"))]:
        monkeypatch.delenv(name)
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tuseConfigOnly = true\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    folder = tmp_path / "product"
    empty(folder)
    report = preflight(folder, PACK, which=every_tool, run=gh_says(0))
    assert ("a name for git" in dict(report.missing)) and "git config --global user.name" in describe(report)
    config.write_text("[user]\n\tname = T\n\temail = t@example.test\n")
    assert "a name for git" not in dict(preflight(folder, PACK, which=every_tool, run=gh_says(0)).missing)
