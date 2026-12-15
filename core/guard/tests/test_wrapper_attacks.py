"""04-review: attacks on the wrapper scripts. Each attempt must be refused, or must not carry the attacker's
setting into gh, git or psql. gh, git (for the pushes) and claude are the fakes of test_wrappers.py."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from guard.tests.test_wrappers import (  # noqa: F401
    GITHUB_URL,
    GRANT,
    PROD_URL,
    PROD_URL_NAME,
    REPOSITORY,
    FakeRun,
    clean_env,
    git,
    make_repo,
    merge_fake,
    no_programs,
    on_github,
    protect_fake,
    pushed_repo,
    task_commit,
    wrapper_log,
)
from guard.wrappers import agent_session, merge, prod_query, protect, push
from guard.wrappers._common import Refused

GREEN = [{"name": "verify", "bucket": "pass"}]

# --- prod_query: off (R057). Its SQL filter's 69 bypass cases moved to test_prodread_gate.py ----------------


def test_prod_query_never_puts_the_address_in_a_command_or_the_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Variables that would hand psql a password or aim it elsewhere change nothing: no program starts, and
    neither the address nor the query reaches the log."""
    root = make_repo(tmp_path, "medium")
    (root / "query.sql").write_text("SELECT id FROM orders WHERE note = 'Asha Example'\n")
    monkeypatch.setenv(PROD_URL_NAME, PROD_URL)
    monkeypatch.setenv("PGPASSWORD", "inherited-password")
    monkeypatch.setenv("PGSERVICEFILE", "/tmp/evil")
    monkeypatch.setenv("PSQLRC", "/tmp/evil")
    started = no_programs(monkeypatch)
    with pytest.raises(Refused, match="R057"):
        prod_query.main(["--file", "query.sql", "--decision", GRANT], root=root)
    assert started == []
    log = (root / ".rekha" / "logs" / "wrappers.jsonl").read_text()
    for secret in ("db.example.org", "s3cr", "inherited-password", "Asha", "query.sql"):
        assert secret not in log


# --- merge, push, protect, agent session: variables that aim gh and git elsewhere ---------------------


def test_merge_does_not_pass_on_variables_that_aim_gh_at_another_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = make_repo(tmp_path)
    monkeypatch.setenv("GH_REPO", "someone-else/their-repo")
    monkeypatch.setenv("GH_HOST", "ghe.example.org")
    monkeypatch.setenv("GH_TOKEN", "kept-as-is")
    fake = merge_fake(GREEN)
    assert merge.main(["12", "--decision", GRANT], root=root, run=fake) == 0
    gh_calls = [(cmd, kw) for cmd, kw in fake.calls if cmd[0] == "gh"]
    assert len(gh_calls) == 3
    for cmd, kw in gh_calls:
        assert "GH_REPO" not in kw["env"] and "GH_HOST" not in kw["env"], cmd
        assert kw["env"]["GH_TOKEN"] == "kept-as-is"


def test_protect_does_not_pass_on_gh_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any):
    from guard.tests.test_wrappers import CLASSIC_ON, RULES_UPDATE, github_repo, http

    root = github_repo(tmp_path)
    monkeypatch.setenv("GH_REPO", "someone-else/their-repo")
    fake = protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE))
    assert protect.main(["--check"], root=root, run=fake) == 0
    capsys.readouterr()
    gh_calls = [(cmd, kw) for cmd, kw in fake.calls if cmd[0] == "gh"]
    assert gh_calls
    assert all("GH_REPO" not in kw["env"] for _, kw in gh_calls)


@pytest.mark.parametrize(
    "extra",
    [
        {"GIT_CONFIG_PARAMETERS": "'remote.origin.pushurl=/tmp/other'"},
        {"GIT_CONFIG_PARAMETERS": "'url./tmp/other.insteadOf=origin'"},
        {"GIT_CONFIG_PARAMETERS": "'core.sshCommand=evil'"},
        {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "remote.origin.push", "GIT_CONFIG_VALUE_0": "+refs/*:refs/*"},
        {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "alias.push", "GIT_CONFIG_VALUE_0": "!evil"},
    ],
)
def test_push_refuses_git_settings_from_the_environment(extra: dict[str, str], tmp_path: Path):
    root, origin = pushed_repo(tmp_path)
    git(root, "switch", "-q", "-c", "task-1")
    with pytest.raises(Refused):
        push.main([], root=root, env=extra, run=on_github(root))
    assert git(origin, "branch", "--list", "task-1") == ""


def test_push_accepts_the_credential_helpers_make_agent_sets(tmp_path: Path):
    root, origin = pushed_repo(tmp_path)
    git(root, "switch", "-q", "-c", "task-1")
    session = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": ""}
    assert push.main([], root=root, env=session, run=on_github(root)) == 0
    assert git(origin, "branch", "--list", "task-1") != ""


OTHER_FORK = "https://github.com/someone/shop.git"
TOKEN = "not-a-real-token-5e3c"


@pytest.mark.parametrize(
    "settings",
    [
        # origin's own URL is a folder (the local bare repo), not the project's repository
        [],
        # a second push URL: git would push to both
        [["remote.origin.pushurl", GITHUB_URL], ["remote.origin.pushurl", OTHER_FORK]],
        [["remote.origin.pushurl", OTHER_FORK]],
        # the URL is the project's, and a rewrite sends pushes elsewhere
        [["remote.origin.url", GITHUB_URL], ["url.https://evil.example/.pushInsteadOf", "https://github.com/"]],
        [["remote.origin.url", GITHUB_URL], ["url./srv/elsewhere.git.insteadOf", GITHUB_URL]],
        [
            ["remote.origin.url", "git@github.com:example/shop.git"],
            ["url.git@evil.example:.insteadOf", "git@github.com:"],
        ],
        # another repository, with a token in the URL: refused, and the token is never shown
        [["remote.origin.url", f"https://x-access-token:{TOKEN}@github.com/someone/shop.git"]],
        # no origin at all
        "no-origin",
    ],
)
def test_push_refuses_when_any_push_url_is_another_repository(settings: Any, tmp_path: Path, capsys: Any):
    """R054: every push URL of origin, after git's own rewrites (`git remote get-url --push --all origin`),
    is the project's repository, or nothing is pushed."""
    root, origin = pushed_repo(tmp_path)
    if settings == "no-origin":
        git(root, "remote", "remove", "origin")
    else:
        for key, value in settings:
            git(root, "config", "--add", key, value)
    task_commit(root)
    # git's real answer to get-url; a push itself is never run here (it could reach the network)
    fake = FakeRun({("git", "-C", str(root), "push"): (1, "", "no push from this test")})
    with pytest.raises(Refused) as refused:
        push.main([], root=root, run=fake)
    assert fake.ran("git", "-C", str(root), "push") == []
    shown = str(refused.value.code) + capsys.readouterr().err
    assert REPOSITORY in shown and "origin" in shown, shown
    assert TOKEN not in shown and TOKEN not in (root / ".rekha/logs/wrappers.jsonl").read_text()
    assert git(origin, "branch", "--list", "task-1") == ""
    assert wrapper_log(root)[-1]["result"] == "refused"


def test_push_with_every_url_the_projects_repository_goes_ahead(tmp_path: Path):
    root, origin = pushed_repo(tmp_path)
    task_commit(root)
    urls = "\n".join([GITHUB_URL, "git@github.com:Example/Shop", "ssh://git@github.com/example/shop"])
    assert push.main([], root=root, run=on_github(root, urls=urls)) == 0
    assert git(origin, "rev-parse", "refs/heads/task-1") == git(root, "rev-parse", "HEAD")


def test_push_does_not_pass_on_variables_that_aim_git_elsewhere(tmp_path: Path):
    root, origin = pushed_repo(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    git(root, "switch", "-q", "-c", "task-1")
    aims = {"GIT_DIR": str(other), "GIT_WORK_TREE": str(other), "GIT_INDEX_FILE": str(other / "i")}
    seen: dict[str, Any] = {}

    def spy(cmd: list[str], **kwargs: Any):
        import subprocess

        if "push" in cmd:
            seen.update(kwargs["env"])
        return subprocess.run(cmd, **kwargs)

    assert push.main([], root=root, run=on_github(root, spy), env={**os.environ, **aims}) == 0
    assert seen and not (set(aims) & set(seen))
    assert git(origin, "rev-parse", "refs/heads/task-1") == git(root, "rev-parse", "HEAD")


def test_agent_session_drops_gh_repo(tmp_path: Path):
    env = agent_session.session_env(
        {"GH_REPO": "someone-else/their-repo", "GH_TOKEN": "owner", "HOME": "/home/x"},
        "github.com",
        "orders-agent",
        "agent-token-123",
        str(tmp_path),
    )
    assert "GH_REPO" not in env or env["GH_REPO"] == ""
    assert env["GH_TOKEN"] == "agent-token-123"
