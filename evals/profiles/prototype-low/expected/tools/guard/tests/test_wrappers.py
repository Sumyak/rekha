"""The wrapper scripts (plan 04 T6, section 07 "Risky actions go through wrapper scripts"): each
checks its arguments and refuses with the fix, logs who, when and what, and cites the owner's grant
where it needs one. gh, the package registries, uv, psql and claude are fakes: no network."""

from __future__ import annotations

import ast
import json
import os
import re
import stat
import subprocess
import sys
import tomllib
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from guard import roles
from guard.tests.helpers import config_data, git, init_repo, log_lines, write_config
from guard.wrappers import (
    accept_edit,
    add_dep,
    agent_session,
    merge,
    owner_merge,
    prod_query,
    prompt_live,
    protect,
    push,
)
from guard.wrappers._common import Refused

AGENT = "orders-agent"
OWNER = "orders-owner"
GRANT = "0007"
TODAY = date(2026, 12, 14)
GATES = {"low": "warn", "medium": "block", "high": "ask"}
GRANT_TEXT = (
    "# 0007 · Agents may merge green changes\n- Date: 2026-12-14\n"
    '- The owner\'s words: "merge green orders changes yourself"\n'
    "- What changed: merge.py, prompt_live.py and prod_query.py allowed; the packages and files below\n"
    "  - orders-lib and @orders/widgets\n"
    "  - tools/decision.py, docs/rules.md, tools/vendored.py, README.md, .rekha/manifest.json\n"
)
EMPTY_GRANT = "# 0008 · Draft\n- Date: 2026-12-14\n- The owner's words: \n- What changed: \n"
REPOSITORY = "github.com/example/shop"  # the project's repository (R054), as `rekha identities` writes it
GITHUB_URL = "https://github.com/example/shop.git"
# The address variable today's reader used (R057: nothing in the guard reads it now; the launcher leaves it out).
PROD_URL_NAME = "PROD_READONLY_DATABASE_URL"
PROD_URL = "postgres://reader:s3cr%40t@db.example.org:6543/orders?sslmode=require"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("REKHA_AGENT_LOGIN", "GH_TOKEN", "GITHUB_TOKEN", PROD_URL_NAME):
        monkeypatch.delenv(name, raising=False)


def make_repo(tmp_path: Path, level: str = "high", **config: Any) -> Path:
    """A repo with the guard's settings at `level`. `repository` is the project's (R054); None leaves it out."""
    root = init_repo(tmp_path / "repo")
    dep = {**config_data()["dep"], "gate": GATES[level], **config.pop("dep", {})}
    config.setdefault("repository", REPOSITORY)
    if config["repository"] is None:
        del config["repository"]
    write_config(root, config_data(level=level, dep=dep, **config))
    decisions = root / "docs" / "decisions"
    decisions.mkdir(parents=True)
    (decisions / "0007-agents-may-merge.md").write_text(GRANT_TEXT)
    (decisions / "0008-draft.md").write_text(EMPTY_GRANT)
    identities = {"owner_github_login": OWNER, "owner_github_id": 1001, "agent_github_login": AGENT}
    (root / ".rekha").mkdir(exist_ok=True)
    (root / ".rekha" / "profile.json").write_text(json.dumps({"schema_version": 1, "identities": identities}))
    return root


Answer = tuple[int, str] | tuple[int, str, str] | Callable[[list[str], dict[str, Any]], Any] | BaseException


class FakeRun:
    """subprocess.run for gh, uv, psql and claude: answers by the command's first words and records
    every call. git runs for real."""

    def __init__(self, answers: dict[tuple[str, ...], Answer] | None = None):
        self.answers = dict(answers or {})
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmd = [str(c) for c in cmd]
        self.calls.append((cmd, kwargs))
        for prefix in sorted(self.answers, key=len, reverse=True):
            if tuple(cmd[: len(prefix)]) == prefix:
                answer = self.answers[prefix]
                if isinstance(answer, BaseException):
                    raise answer
                if callable(answer):
                    answer = answer(cmd, kwargs)
                code, out, err = (*answer, "")[:3]
                return subprocess.CompletedProcess(cmd, int(code), stdout=str(out), stderr=str(err))
        if cmd[0] == "git":
            return subprocess.run(cmd, **kwargs)
        raise AssertionError(f"unexpected command: {cmd}")

    def ran(self, *prefix: str) -> list[list[str]]:
        return [cmd for cmd, _ in self.calls if tuple(cmd[: len(prefix)]) == prefix]

    def others(self) -> list[list[str]]:
        """Every call that wasn't git."""
        return [cmd for cmd, _ in self.calls if cmd[0] != "git"]


def wrapper_log(root: Path) -> list[dict[str, Any]]:
    return log_lines(root, "wrappers.jsonl")


# --- every wrapper ---------------------------------------------------------------------------------

REFUSING_RUNS: dict[str, tuple[Callable[..., int], list[str], str]] = {
    "push": (push.main, ["--branch", "main"], "high"),
    "merge": (merge.main, ["12", "--decision", "0099"], "high"),
    "owner_merge": (owner_merge.main, ["12"], "high"),
    "add_dep": (add_dep.main, ["pypi", "not a name!"], "high"),
    "prompt_live": (prompt_live.main, ["summarise_order", "2", "--decision", "0099"], "high"),
    "accept_edit": (accept_edit.main, ["tools/decision.py", "--decision", "0099"], "high"),
    "protect": (protect.main, ["--apply"], "high"),
    "agent_session": (agent_session.main, [], "high"),
    "prod_query": (prod_query.main, ["--file", "query.sql", "--decision", "0099"], "medium"),
}


@pytest.mark.parametrize("script", sorted(REFUSING_RUNS))
def test_every_wrapper_logs_who_when_what(script: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    main, argv, level = REFUSING_RUNS[script]
    root = make_repo(tmp_path, level)
    fake = FakeRun({("gh", "api", "user"): (0, AGENT + "\n")})
    kwargs: dict[str, Any] = {"root": root}
    if script in ("push", "merge", "owner_merge", "protect", "agent_session", "add_dep"):
        kwargs["run"] = fake
    if script == "add_dep":
        kwargs["opener"] = Registry()
    monkeypatch.setenv("REKHA_AGENT_LOGIN", AGENT)
    with pytest.raises(Refused):
        main(argv, **kwargs)
    line = wrapper_log(root)[-1]
    assert list(line) == ["ts", "script", "who", "args", "decision_id", "result"]
    assert line["script"] == script
    assert line["who"] == f"agent:{AGENT}"
    assert line["ts"].endswith("Z") and line["ts"][:4].isdigit()
    # R057: prod_query reads no argument, so it logs none (one could quote data or name an address)
    reads_args = script != "prod_query"
    assert line["args"] == (argv if reads_args else [])
    assert line["decision_id"] == ("0099" if "--decision" in argv and reads_args else None)
    assert line["result"] == "refused"
    assert fake.others() in ([], [["gh", "api", "user"]])  # nothing acted


def test_a_person_is_logged_by_their_account_name(tmp_path: Path):
    root = make_repo(tmp_path)
    with pytest.raises(Refused):
        push.main(["--branch", "main"], root=root)
    assert wrapper_log(root)[-1]["who"].startswith("user:")


@pytest.mark.parametrize(
    "script,argv,level",
    [
        ("merge", ["12"], "high"),
        ("prompt_live", ["summarise_order", "2"], "high"),
        ("accept_edit", ["tools/decision.py"], "high"),
        ("add_dep", ["pypi", "orders-lib"], "high"),
    ],
)
@pytest.mark.parametrize("decision", [None, "0099", "0008", "7", "0007x", "٠٠٠٧"])
def test_wrappers_needing_a_grant_refuse_without_an_existing_decision(
    script: str, argv: list[str], level: str, decision: str | None, tmp_path: Path
):
    root = make_repo(tmp_path, level)
    fake = FakeRun()
    opened: list[str] = []

    def opener(url: str, body: bytes | None) -> tuple[int, bytes]:
        opened.append(url)
        return 500, b""

    mains: dict[str, Callable[..., int]] = {
        "merge": lambda a: merge.main(a, root=root, run=fake),
        "prompt_live": lambda a: prompt_live.main(a, root=root),
        "accept_edit": lambda a: accept_edit.main(a, root=root),
        "add_dep": lambda a: add_dep.main(a, root=root, run=fake, opener=opener),
    }
    args = argv + ([] if decision is None else ["--decision", decision])
    with pytest.raises(Refused) as refused:
        mains[script](args)
    message = str(refused.value.code)
    assert "decision" in message
    assert "Fix:" in message
    # R034: the fix is the agent's instructions: ask in chat, record the owner's words, pass the id
    if decision == "0008":
        assert "The owner's words:" in message
    else:
        assert "ask the owner in chat" in message and "make decision NAME=" in message, message
    assert fake.others() == [] and opened == []  # it refused before acting or asking anyone


SETUP_TEXT = (  # the first decision Rekha writes in every repo: no go-ahead for anything
    "# 0001 · Initial setup\n- Date: 2026-12-14\n"
    '- The owner\'s words: the "never" rules from the interview, quoted below\n'
    "- What changed: Rekha set up this repo from `.rekha/profile.json`; R-NEVER-1 added to docs/rules.md.\n"
)


@pytest.mark.parametrize(
    "script,argv,level,named",
    [
        ("merge", ["12"], "high", "merge.py"),
        ("prompt_live", ["summarise_order", "2"], "high", "prompt_live.py"),
        ("accept_edit", ["tools/decision.py"], "high", "tools/decision.py"),
        ("add_dep", ["pypi", "orders-lib"], "high", "orders-lib"),
    ],
)
def test_a_decision_about_something_else_grants_no_wrapper(
    script: str, argv: list[str], level: str, named: str, tmp_path: Path
):
    """R034: the yes is for one thing. The setup decision in every repo, a "no" that mentions the
    wrapper in the owner's words, or a yes for another step doesn't run this one."""
    root = make_repo(tmp_path, level)
    decisions = root / "docs" / "decisions"
    (decisions / "0001-initial-setup.md").write_text(SETUP_TEXT)
    other = f'# 0002 · No\n- Date: 2026-12-14\n- The owner\'s words: "no {named} for now"\n- What changed: nothing\n'
    (decisions / "0002-no.md").write_text(other)
    fake = FakeRun()
    opened: list[str] = []

    def opener(url: str, body: bytes | None) -> tuple[int, bytes]:
        opened.append(url)
        return 500, b""

    mains: dict[str, Callable[..., int]] = {
        "merge": lambda a: merge.main(a, root=root, run=fake),
        "prompt_live": lambda a: prompt_live.main(a, root=root),
        "accept_edit": lambda a: accept_edit.main(a, root=root),
        "add_dep": lambda a: add_dep.main(a, root=root, run=fake, opener=opener),
    }
    for grant in ("0001", "0002"):
        with pytest.raises(Refused) as refused:
            mains[script]([*argv, "--decision", grant])
        message = str(refused.value.code)
        assert f"decision {grant} doesn't say it covers {named}" in message, message
        assert f"name {named} on its `- What changed:` line" in message
    assert fake.others() == [] and opened == []


AGENT_DEFAULT = (  # R070 2b: a line an agent wrote on a spec page, however it is worded
    "# Orders\n\nPurpose: unknown\n\n## Current behaviour set by agents\n\n"
    "- Current behaviour (agent default, 2026-12-17, PR #3): agent default: may merge with merge.py; "
    "may set prompts live with prompt_live.py; may add orders-lib; may edit tools/decision.py.\n"
)


@pytest.mark.parametrize(
    "script,argv",
    [
        ("merge", ["12"]),
        ("prompt_live", ["summarise_order", "2"]),
        ("accept_edit", ["tools/decision.py"]),
        ("add_dep", ["pypi", "orders-lib"]),
    ],
)
@pytest.mark.parametrize("decision", [None, "0003"])
def test_an_agent_default_on_a_spec_page_grants_no_wrapper(
    script: str, argv: list[str], decision: str | None, tmp_path: Path
):
    """R070 2b: an agent default is current behaviour, not a decision. A spec line saying "may merge" changes
    no wrapper's answer: each refuses exactly as it does without the line."""

    def answer(root: Path) -> str:
        fake = FakeRun()
        mains: dict[str, Callable[..., int]] = {
            "merge": lambda a: merge.main(a, root=root, run=fake),
            "prompt_live": lambda a: prompt_live.main(a, root=root),
            "accept_edit": lambda a: accept_edit.main(a, root=root),
            "add_dep": lambda a: add_dep.main(a, root=root, run=fake, opener=lambda url, body: (500, b"")),
        }
        with pytest.raises(Refused) as refused:
            mains[script](argv + ([] if decision is None else ["--decision", decision]))
        assert fake.others() == []
        return str(refused.value.code).replace(str(root), "<root>")

    plain = answer(make_repo(tmp_path / "plain"))
    with_line = make_repo(tmp_path / "with-line")
    (with_line / "docs" / "spec").mkdir(parents=True, exist_ok=True)
    (with_line / "docs" / "spec" / "orders.md").write_text(AGENT_DEFAULT)
    assert answer(with_line) == plain


def test_a_grant_counts_only_from_a_plain_file_in_the_decisions_folder(tmp_path: Path):
    root = make_repo(tmp_path)
    decisions = root / "docs" / "decisions"
    (tmp_path / "elsewhere.md").write_text(GRANT_TEXT.replace("0007", "0009"))
    (decisions / "0009-linked.md").symlink_to(tmp_path / "elsewhere.md")
    (decisions / "0010-a.md").write_text(GRANT_TEXT.replace("0007", "0010"))
    (decisions / "0010-b.md").write_text(GRANT_TEXT.replace("0007", "0010"))
    for grant in ("0009", "0010"):
        with pytest.raises(Refused):
            prompt_live.main(["summarise_order", "2", "--decision", grant], root=root)


def take_back_on_main(root: Path, old: str, new: str = "0012") -> None:
    """main (and origin/main) holds the decisions here; then the owner takes `old` back there with decision
    `new`, while this checkout stays on a branch cut before that."""
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "the decisions")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "-c", "task-1")
    git(root, "switch", "-q", "main")
    (root / "docs/decisions" / f"{new}-no-more.md").write_text(
        f"# {new} · No more\n- Date: 2026-12-16\n- Modules: repo\n- Supersedes: {old}\n"
        '- The owner\'s words: "no, take that back"\n- What changed: nothing is granted\n'
    )
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "the owner took it back")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "switch", "-q", "task-1")


def test_a_yes_taken_back_on_main_is_no_grant_on_an_older_branch(tmp_path: Path):
    """R041 (the 08 T1 review): the owner took 0007 back with a decision that is merged, and this branch was
    cut before that, so its own docs/decisions/ doesn't hold the newer one. The wrappers read main's decisions
    too (origin/main and the local main), or every older branch would keep the yes."""
    root = make_repo(tmp_path)
    fake = FakeRun()
    take_back_on_main(root, GRANT)
    assert not (root / "docs/decisions/0012-no-more.md").exists()
    for run in (
        lambda: merge.main(["12", "--decision", GRANT], root=root, run=fake),
        lambda: prompt_live.main(["summarise_order", "2", "--decision", GRANT], root=root),
        lambda: accept_edit.main(["tools/decision.py", "--decision", GRANT], root=root),
    ):
        with pytest.raises(Refused) as refused:
            run()
        message = str(refused.value.code)
        assert "decision 0007 was replaced by 0012" in message and "cite 0012, or ask the owner" in message, message
    assert fake.others() == []


def test_a_wrapper_refuses_when_git_cant_say_what_main_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Without git the wrapper can't read main's decisions, so it can't tell a yes from one taken back."""
    root = make_repo(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    with pytest.raises(Refused) as refused:
        prompt_live.main(["summarise_order", "2", "--decision", GRANT], root=root)
    message = str(refused.value.code)
    assert "git isn't on PATH" in message and f"decision {GRANT} was replaced" in message, message


# --- push ------------------------------------------------------------------------------------------


def pushed_repo(tmp_path: Path, **config: Any) -> tuple[Path, Path]:
    root = make_repo(tmp_path, **config)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    git(root, "remote", "add", "origin", str(origin))
    git(root, "push", "-q", "origin", "main")
    return root, origin


def on_github(root: Path, inner: Callable[..., Any] = subprocess.run, urls: str = GITHUB_URL) -> FakeRun:
    """subprocess.run where git says origin's push URLs are `urls` (the project's GitHub repository); every
    other command goes to `inner` (real git, so the push lands in the local bare origin)."""

    def other(cmd: list[str], kwargs: dict[str, Any]) -> Any:
        done = inner(cmd, **kwargs)
        return done.returncode, done.stdout or "", done.stderr or ""

    fake = FakeRun({("git", "-C", str(root), "remote", "get-url"): (0, urls + "\n")})
    fake.answers[("git",)] = other
    return fake


def task_commit(root: Path, branch: str = "task-1") -> str:
    git(root, "switch", "-q", "-c", branch)
    (root / "orders.py").write_text(f"TOTAL = {len(branch)}\n")
    git(root, "add", "orders.py")
    git(root, "commit", "-q", "-m", "orders")
    return git(root, "rev-parse", "HEAD")


def test_push_refuses_main_and_force(tmp_path: Path):
    root, origin = pushed_repo(tmp_path)
    run = on_github(root)
    main_before = git(origin, "rev-parse", "refs/heads/main")
    for argv in ([], ["--branch", "main"], ["--branch", "MAIN"]):
        with pytest.raises(Refused, match="main"):
            push.main(argv, root=root, run=run)
    task_commit(root)
    for argv in (
        ["--force"],
        ["-f"],
        ["--branch", "task-1", "--force-with-lease"],
        ["--force-if-includes"],
        ["--branch", "+task-1"],
        ["--branch", "task-1:main"],
        ["--branch", "-d"],
        ["--mirror"],
        ["--branch", "task-1", "--delete"],
    ):
        with pytest.raises(Refused):
            push.main(argv, root=root, run=run)
    assert git(origin, "branch", "--list", "task-1") == ""

    assert push.main([], root=root, run=run) == 0
    assert git(origin, "rev-parse", "refs/heads/task-1") == git(root, "rev-parse", "HEAD")
    assert git(origin, "rev-parse", "refs/heads/main") == main_before
    assert wrapper_log(root)[-1]["result"] == "pushed"

    pushed = git(root, "rev-parse", "HEAD")
    git(root, "commit", "-q", "--amend", "-m", "orders, rewritten")  # history rewritten: needs a force
    with pytest.raises(Refused, match="git push failed"):
        push.main(["--branch", "task-1"], root=root, run=run)
    assert git(origin, "rev-parse", "refs/heads/task-1") == pushed
    assert git(origin, "rev-parse", "refs/heads/main") == main_before


@pytest.mark.parametrize(
    "extra",
    [
        {"SKIP": "verify"},
        {"HUSKY": "0"},
        {"LEFTHOOK": "0"},
        {"GIT_CONFIG_PARAMETERS": "'core.hooksPath'='/dev/null'"},
        {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "/dev/null"},
    ],
)
def test_push_refuses_an_environment_that_skips_the_checks(extra: dict[str, str], tmp_path: Path):
    root, origin = pushed_repo(tmp_path)
    git(root, "switch", "-q", "-c", "task-1")
    with pytest.raises(Refused, match="checks"):
        push.main([], root=root, env={**os.environ, **extra}, run=on_github(root))
    assert git(origin, "branch", "--list", "task-1") == ""


def test_push_refuses_a_detached_head_and_a_missing_branch(tmp_path: Path):
    root, _ = pushed_repo(tmp_path)
    git(root, "switch", "-q", "-c", "task-1")
    with pytest.raises(Refused, match="no-such-branch"):
        push.main(["--branch", "no-such-branch"], root=root, run=on_github(root))
    git(root, "switch", "-q", "--detach")
    with pytest.raises(Refused, match="branch"):
        push.main([], root=root, run=on_github(root))


def test_push_refuses_a_branch_that_is_not_the_current_one(tmp_path: Path):
    """R054: push.py pushes the branch HEAD is on. `--branch` stays, but another branch is refused, even one
    that exists and isn't protected."""
    root, origin = pushed_repo(tmp_path)
    task_commit(root, "task-2")
    git(root, "switch", "-q", "main")
    task_commit(root, "task-1")
    run = on_github(root)
    for other in ("task-2", "Task-1"):
        with pytest.raises(Refused) as refused:
            push.main(["--branch", other], root=root, run=run)
        assert other in refused.value.message and "task-1" in refused.value.message, refused.value.message
        assert "git switch" in refused.value.fix
    assert git(origin, "branch", "--list", "task-2") == "" and git(origin, "branch", "--list", "task-1") == ""
    assert push.main(["--branch", "task-1"], root=root, run=run) == 0
    assert git(origin, "rev-parse", "refs/heads/task-1") == git(root, "rev-parse", "HEAD")


@pytest.mark.parametrize("repository", [None, ""])
def test_push_refuses_without_a_configured_repository(repository: str | None, tmp_path: Path):
    """R054: with no `repository` in tools/guard/config.toml there's nothing to check the push URLs against."""
    root, origin = pushed_repo(tmp_path, repository=repository)
    task_commit(root)
    with pytest.raises(Refused) as refused:
        push.main([], root=root, run=on_github(root))
    assert "repository" in refused.value.message
    assert "rekha identities" in refused.value.fix
    assert git(origin, "branch", "--list", "task-1") == ""


SAME_REPOSITORY = [
    "https://github.com/example/shop.git",
    "https://github.com/example/shop",
    "https://github.com/example/shop/",
    "https://github.com/example/shop.git/",
    "https://GitHub.com/Example/Shop.GIT",
    "https://x-access-token:not-a-real-token@github.com/example/shop.git",
    "https://github.com:443/example/shop.git",
    "ssh://git@github.com/example/shop.git",
    "ssh://git@GITHUB.COM/example/shop",
    "ssh://git@github.com:22/example/shop.git",
    "git@github.com:example/shop.git",
    "git@github.com:Example/shop",
    "git@github.com:/example/shop.git",
    "  git@github.com:example/shop.git\n",
]
OTHER_REPOSITORY = [
    "https://github.com/example/shop-old.git",
    "https://github.com/someone/shop.git",
    "https://github.com/example/shop/extra",
    "https://github.com/example/shop.git.git",
    "https://gitlab.example.org/example/shop.git",
    "https://github.com.evil.example/example/shop.git",
    "https://github.com@evil.example/example/shop.git",
    "https://evil.example/github.com/example/shop.git",
    "https://github.com:8443/example/shop.git",
    "http://github.com/example/shop.git",
    "git://github.com/example/shop.git",
    "ftp://github.com/example/shop.git",
    "file:///srv/github.com/example/shop.git",
    "/srv/github.com/example/shop.git",
    "../origin.git",
    "ext::ssh -i key git@github.com %S example/shop.git",
    "git@github.com:example/shop.git extra",
    "git@evil.example:github.com/example/shop.git",
    "",
]


@pytest.mark.parametrize("url", SAME_REPOSITORY)
def test_push_url_forms_are_compared_as_one(url: str):
    """R054: the https, ssh:// and git@host: forms and a .git ending are one repository; host and names
    in any letter case."""
    assert push.same_repository(url, REPOSITORY), url
    assert push.same_repository(url, "GitHub.com/Example/Shop"), url
    assert push.same_repository(url, "github.com/example/shop.git"), url


@pytest.mark.parametrize("url", OTHER_REPOSITORY)
def test_push_url_of_another_repository_is_not_the_same(url: str):
    assert not push.same_repository(url, REPOSITORY), url


def test_push_sends_the_resolved_commit_with_no_tags_and_no_submodules(tmp_path: Path):
    """R054: the push names the commit it checked (`<sha>:refs/heads/<branch>`), never follows tags and
    never pushes submodules, whatever git's settings say."""
    root, origin = pushed_repo(tmp_path)
    sha = task_commit(root)
    git(root, "tag", "-a", "-m", "a release", "v9.9.9")
    git(root, "config", "push.followTags", "true")
    git(root, "config", "push.recurseSubmodules", "on-demand")
    run = on_github(root)
    assert push.main([], root=root, run=run) == 0
    pushes = run.ran("git", "-C", str(root), "push")
    assert pushes == [
        [
            "git",
            "-C",
            str(root),
            "push",
            "--no-follow-tags",
            "--recurse-submodules=no",
            "origin",
            f"{sha}:refs/heads/task-1",
        ]
    ]
    assert git(origin, "rev-parse", "refs/heads/task-1") == sha
    assert git(origin, "tag", "--list") == ""  # the tag stayed home
    assert git(root, "rev-parse", "--abbrev-ref", "task-1@{upstream}") == "origin/task-1"  # still tracks origin


def test_push_log_has_the_branch_and_the_commit(tmp_path: Path):
    """R054: the log line says which branch and which commit went out (and which a failed push tried)."""
    root, _ = pushed_repo(tmp_path)
    sha = task_commit(root)
    run = on_github(root)
    assert push.main([], root=root, run=run) == 0
    line = wrapper_log(root)[-1]
    assert line["result"] == "pushed" and line["branch"] == "task-1" and line["commit"] == sha
    git(root, "commit", "-q", "--amend", "-m", "orders, rewritten")
    rewritten = git(root, "rev-parse", "HEAD")
    with pytest.raises(Refused, match="git push failed"):
        push.main([], root=root, run=run)
    line = wrapper_log(root)[-1]
    assert line["result"] == "refused" and line["branch"] == "task-1" and line["commit"] == rewritten


# --- merge -----------------------------------------------------------------------------------------

HEAD_SHA = "a" * 40


def merge_fake(checks: list[dict[str, str]], **view: Any) -> FakeRun:
    pr = {"state": "OPEN", "isDraft": False, "headRefOid": HEAD_SHA, "mergeable": "MERGEABLE", **view}
    return FakeRun(
        {
            ("gh", "pr", "view"): (0, json.dumps(pr)),
            ("gh", "pr", "checks"): (0, json.dumps(checks)),
            ("gh", "pr", "merge"): (0, ""),
        }
    )


def test_merge_needs_green_checks_and_merges_only_the_checked_commit(tmp_path: Path):
    root = make_repo(tmp_path)
    green = [{"name": "verify", "bucket": "pass"}, {"name": "audit", "bucket": "skipping"}]
    for checks, view in (
        ([{"name": "verify", "bucket": "fail"}], {}),
        ([{"name": "verify", "bucket": "pending"}], {}),
        ([{"name": "lint", "bucket": "pass"}], {}),  # the required check never ran
        ([{"name": "verify", "bucket": "pass"}, {"name": "e2e", "bucket": "fail"}], {}),
        ([], {}),
        (green, {"isDraft": True}),
        (green, {"state": "MERGED"}),
        (green, {"mergeable": "CONFLICTING"}),
    ):
        fake = merge_fake(checks, **view)
        with pytest.raises(Refused):
            merge.main(["12", "--decision", GRANT], root=root, run=fake)
        assert fake.ran("gh", "pr", "merge") == []
    for bad in ("12; rm -rf /", "-1", "0", "https://github.com/o/r/pull/12"):
        fake = merge_fake(green)
        with pytest.raises(Refused):
            merge.main([bad, "--decision", GRANT], root=root, run=fake)
        assert fake.others() == []

    fake = merge_fake(green)
    assert merge.main(["12", "--decision", GRANT], root=root, run=fake) == 0
    assert fake.ran("gh", "pr", "merge") == [["gh", "pr", "merge", "12", "--merge", "--match-head-commit", HEAD_SHA]]
    assert wrapper_log(root)[-1] | {"ts": ""} == {
        "ts": "",
        "script": "merge",
        "who": wrapper_log(root)[-1]["who"],
        "args": ["12", "--decision", GRANT],
        "decision_id": GRANT,
        "result": "merged",
    }


# --- add_dep ---------------------------------------------------------------------------------------


class Registry:
    """The registries and OSV, as an opener(url, body) -> (status, bytes)."""

    def __init__(self, *, doubtful: bool = False, known: bool = True):
        first = "2026-12-04T10:00:00Z" if doubtful else "2019-03-02T10:00:00Z"
        downloads = 20 if doubtful else 250_000
        self.urls: list[str] = []
        self.bodies: list[tuple[str, bytes]] = []
        self.routes: dict[str, tuple[int, Any]] = {
            "https://pypi.org/pypi/orders-lib/json": (
                200,
                {
                    "info": {"name": "orders-lib", "version": "2.1.0"},
                    "releases": {
                        "1.0.0": [{"upload_time_iso_8601": first}],
                        "2.1.0": [{"upload_time_iso_8601": first}],
                    },
                },
            ),
            "https://pypistats.org/api/packages/orders-lib/recent": (200, {"data": {"last_month": downloads}}),
            "https://registry.npmjs.org/@orders%2fwidgets": (
                200,
                {"dist-tags": {"latest": "3.0.1"}, "time": {"created": first, "3.0.1": first}},
            ),
            "https://api.npmjs.org/downloads/point/last-month/@orders/widgets": (200, {"downloads": downloads}),
            "https://api.osv.dev/v1/query": (200, {}),
        }
        if not known:
            self.routes = {url: (404, {"message": "Not Found"}) for url in self.routes if "osv" not in url}

    def __call__(self, url: str, body: bytes | None) -> tuple[int, bytes]:
        self.urls.append(url)
        self.bodies.append((url, body or b""))
        status, data = self.routes.get(url, (404, {}))
        if url.endswith("/v1/query"):
            assert body is not None and json.loads(body)["version"] in ("2.0.0", "2.1.0", "3.0.0", "3.0.1")
        return status, json.dumps(data).encode()


@pytest.fixture
def fake_registry() -> Callable[..., Registry]:
    return Registry


def add_fake() -> FakeRun:
    return FakeRun({("uv",): (0, ""), ("pnpm",): (0, "")})


@pytest.mark.parametrize(
    "level,doubtful,expect", [("low", True, "warn"), ("medium", True, "refuse"), ("high", False, "needs-decision")]
)
def test_add_dep_by_level(
    level: str, doubtful: bool, expect: str, fake_registry: Callable[..., Registry], tmp_path: Path, capsys: Any
):
    root = make_repo(tmp_path, level)
    registry, fake = fake_registry(doubtful=doubtful), add_fake()
    argv = ["pypi", "orders-lib"]
    if expect == "warn":
        assert add_dep.main(argv, root=root, run=fake, opener=registry, today=TODAY) == 0
        assert fake.ran("uv") == [["uv", "add", "--directory", "backend", "orders-lib==2.1.0"]]
        err = capsys.readouterr().err
        assert "doubtful" in err.lower() and "10 days" in err and "20 downloads" in err
        assert wrapper_log(root)[-1]["result"] == "added-with-warning"
        return
    with pytest.raises(Refused) as refused:
        add_dep.main(argv, root=root, run=fake, opener=registry, today=TODAY)
    assert fake.others() == []
    message = str(refused.value.code)
    if expect == "refuse":
        assert "10 days" in message and "20 downloads" in message
        # With the owner's grant, Medium adds it.
        assert add_dep.main([*argv, "--decision", GRANT], root=root, run=fake, opener=registry, today=TODAY) == 0
    else:
        assert "--decision" in message and registry.urls == []  # asked before any lookup
        assert add_dep.main([*argv, "--decision", GRANT], root=root, run=fake, opener=registry, today=TODAY) == 0
        assert wrapper_log(root)[-1]["decision_id"] == GRANT
    assert fake.ran("uv") == [["uv", "add", "--directory", "backend", "orders-lib==2.1.0"]]


def test_add_dep_adds_a_good_npm_package_at_its_exact_version(fake_registry: Callable[..., Registry], tmp_path: Path):
    root = make_repo(tmp_path, "medium")
    fake = add_fake()
    assert add_dep.main(["npm", "@orders/widgets"], root=root, run=fake, opener=fake_registry(), today=TODAY) == 0
    assert fake.ran("pnpm") == [["pnpm", "--dir", "frontend", "add", "--save-exact", "@orders/widgets@3.0.1"]]
    assert wrapper_log(root)[-1]["result"] == "added"


def cooled_registry() -> Registry:
    """2.1.0 came out yesterday, a 2.2.0b1 pre-release today, 2.0.0 a month ago and 1.0.0 years ago."""
    registry = Registry()
    old, month, yesterday, today = (
        "2019-03-02T10:00:00Z",
        "2026-11-14T10:00:00Z",
        "2026-12-13T10:00:00Z",
        "2026-12-14T09:00:00Z",
    )
    registry.routes["https://pypi.org/pypi/orders-lib/json"] = (
        200,
        {
            "info": {"name": "orders-lib", "version": "2.1.0"},
            "releases": {
                "1.0.0": [{"upload_time_iso_8601": old}],
                "2.0.0": [{"upload_time_iso_8601": month}],
                "2.0.1": [{"upload_time_iso_8601": month, "yanked": True}],  # withdrawn
                "2.1.0": [{"upload_time_iso_8601": yesterday}],
                "2.2.0b1": [{"upload_time_iso_8601": today}],
            },
        },
    )
    times = {"created": old, "modified": today, "1.0.0": old, "3.0.0": month, "3.0.1": yesterday, "4.0.0-rc.1": month}
    registry.routes["https://registry.npmjs.org/@orders%2fwidgets"] = (
        200,
        {"dist-tags": {"latest": "3.0.1", "next": "4.0.0-rc.1"}, "time": times},
    )
    return registry


@pytest.mark.parametrize(
    "eco,name,cooldown,expect",
    [
        ("pypi", "orders-lib", 7, ["uv", "add", "--directory", "backend", "orders-lib==2.0.0"]),
        ("pypi", "orders-lib", 0, ["uv", "add", "--directory", "backend", "orders-lib==2.1.0"]),
        ("npm", "@orders/widgets", 3, ["pnpm", "--dir", "frontend", "add", "--save-exact", "@orders/widgets@3.0.0"]),
        ("npm", "@orders/widgets", 1, ["pnpm", "--dir", "frontend", "add", "--save-exact", "@orders/widgets@3.0.1"]),
    ],
)
def test_add_dep_picks_the_newest_release_older_than_the_cooldown(
    eco: str, name: str, cooldown: int, expect: list[str], tmp_path: Path, capsys: Any
):
    """R-COOLDOWN: uv's exclude-newer and pnpm's minimumReleaseAge refuse a newer one, and it is the
    version the checks (OSV) must be about."""
    root = make_repo(tmp_path, "low", dep={"cooldown_days": cooldown})
    registry, fake = cooled_registry(), add_fake()
    assert add_dep.main([eco, name], root=root, run=fake, opener=registry, today=TODAY) == 0
    assert fake.others()[-1] == expect
    asked = [json.loads(body)["version"] for url, body in registry.bodies if url.endswith("/v1/query")]
    assert asked == [expect[-1].rpartition("==" if eco == "pypi" else "@")[2]]


def test_add_dep_refuses_when_no_release_is_old_enough(tmp_path: Path):
    root = make_repo(tmp_path, "low", dep={"cooldown_days": 30 * 365})
    registry, fake = cooled_registry(), add_fake()
    with pytest.raises(Refused, match="days old"):
        add_dep.main(["pypi", "orders-lib"], root=root, run=fake, opener=registry, today=TODAY)
    assert fake.ran("uv") == []


@pytest.mark.parametrize("level", ["low", "medium", "high"])
@pytest.mark.parametrize("eco,name", [("pypi", "orders-lib"), ("npm", "@orders/widgets")])
def test_add_dep_unknown_name_is_refused_at_every_level(
    level: str, eco: str, name: str, fake_registry: Callable[..., Registry], tmp_path: Path
):
    root = make_repo(tmp_path, level)
    fake = add_fake()
    with pytest.raises(Refused, match="no package"):  # even with the owner's grant
        add_dep.main([eco, name, "--decision", GRANT], root=root, run=fake, opener=fake_registry(known=False))
    assert fake.others() == []


@pytest.mark.parametrize("name", ["orders lib", "orders-lib==1.0", "-e", "../orders", "git+https://x/y", "a" * 300, ""])
def test_add_dep_refuses_anything_but_a_plain_name(name: str, fake_registry: Callable[..., Registry], tmp_path: Path):
    root = make_repo(tmp_path, "low")
    registry, fake = fake_registry(), add_fake()
    with pytest.raises(Refused):
        add_dep.main(["pypi", name], root=root, run=fake, opener=registry, today=TODAY)
    with pytest.raises(Refused):
        add_dep.main(["cargo", "orders-lib"], root=root, run=fake, opener=registry, today=TODAY)
    assert registry.urls == [] and fake.others() == []


def test_add_dep_contacts_only_listed_hosts(fake_registry: Callable[..., Registry], tmp_path: Path):
    root = make_repo(tmp_path, "medium", dep={"hosts": ["pypi.org", "api.osv.dev"]})
    registry, fake = fake_registry(), add_fake()
    with pytest.raises(Refused, match="pypistats.org"):  # downloads can't be checked: doubtful
        add_dep.main(["pypi", "orders-lib"], root=root, run=fake, opener=registry, today=TODAY)
    assert {url.split("/")[2] for url in registry.urls} == {"pypi.org", "api.osv.dev"}
    assert fake.others() == []

    full = make_repo(tmp_path / "full", "low")
    registry = fake_registry()
    for eco, name in (("pypi", "orders-lib"), ("npm", "@orders/widgets")):
        add_dep.main([eco, name], root=full, run=add_fake(), opener=registry, today=TODAY)
    hosts = load_hosts(full)
    assert registry.urls and all(url.startswith("https://") and url.split("/")[2] in hosts for url in registry.urls)

    for url in ("http://pypi.org/pypi/x/json", "https://evil.example/pypi/x/json", "https://pypi.org.evil.example/x"):
        with pytest.raises(add_dep.NotAllowed):
            add_dep.check_url(url, ("pypi.org",))
    add_dep.check_url("https://pypi.org/pypi/x/json", ("pypi.org",))


def load_hosts(root: Path) -> list[str]:
    return tomllib.loads((root / "tools/guard/config.toml").read_text())["dep"]["hosts"]


def test_add_dep_refuses_when_the_registry_cant_be_reached(tmp_path: Path):
    root = make_repo(tmp_path, "low")

    def down(url: str, body: bytes | None) -> tuple[int, bytes]:
        raise OSError("network is unreachable")

    fake = add_fake()
    with pytest.raises(Refused, match="pypi.org"):
        add_dep.main(["pypi", "orders-lib"], root=root, run=fake, opener=down, today=TODAY)
    assert fake.others() == []


# --- prompt_live -----------------------------------------------------------------------------------

AI = Path("backend/modules/ai")
LIVE_HEADER = "# Which version of each AI job is live: `<job> = <version>`.\n"


PROMPT_V2 = b"# summarise_order, version 2\n"


def ai_repo(tmp_path: Path) -> Path:
    root = make_repo(tmp_path)
    ai = root / AI
    (ai / "prompts" / "summarise_order").mkdir(parents=True)
    (ai / "prompts" / "summarise_order" / "v2.md").write_bytes(PROMPT_V2)
    (ai / "evals" / "summarise_order").mkdir(parents=True)
    (ai / "live.toml").write_text(LIVE_HEADER + "[jobs]\nsummarise_order = 1\nlabel_refund = 3\n")
    return root


def record(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "job": "summarise_order",
        "version": 2,
        "settings": {"model": "model-large-2", "temperature": 0.2, "tools": []},
        "runs_per_case": 3,
        "cases": 12,
        "passed": 12,
        "safety_failed": 0,
        "kind": "auto",
        "evidence": "docs/research/2026-12-14-summarise-order-v2",
        "prompt_sha256": sha(PROMPT_V2),  # the prompt the record was run on
    }
    data.update(changes)
    return data


def test_prompt_live_needs_a_passing_record_at_live_settings(tmp_path: Path):
    root = ai_repo(tmp_path)
    live = root / AI / "live.toml"
    path = root / AI / "evals" / "summarise_order" / "v2.json"
    argv = ["summarise_order", "2", "--decision", GRANT]
    before = live.read_text()

    with pytest.raises(Refused, match="record"):
        prompt_live.main(argv, root=root)
    for bad in (
        record(safety_failed=1),
        record(passed=11),
        record(runs_per_case=1),
        record(settings={"model": "model-large-2", "tools": []}),
        record(settings={"model": "", "temperature": 0.2, "tools": []}),
        record(settings={"model": "model-large-2", "temperature": True, "tools": []}),
        record(settings="live"),
        record(version=1),
        record(job="label_refund"),
        record(cases=0, passed=0),
        record(kind="manual"),  # its evidence folder doesn't exist
        record(kind="guess"),
        record(passed="12"),
        record(prompt_sha256=sha(b"# an older draft\n")),  # the prompt changed after the eval ran
        record(prompt_sha256=None),
        record(prompt_sha256=sha(PROMPT_V2).upper()),
    ):
        path.write_text(json.dumps(bad))
        with pytest.raises(Refused):
            prompt_live.main(argv, root=root)
        assert live.read_text() == before
    path.write_text("{not json")
    with pytest.raises(Refused):
        prompt_live.main(argv, root=root)
    path.write_text(json.dumps(record()))
    with pytest.raises(Refused, match="v3"):
        prompt_live.main(["summarise_order", "3", "--decision", GRANT], root=root)  # no prompt file
    for job in ("Summarise", "../x", "summarise-order"):
        with pytest.raises(Refused):
            prompt_live.main([job, "2", "--decision", GRANT], root=root)

    assert prompt_live.main(argv, root=root) == 0
    data = tomllib.loads(live.read_text())
    assert data["jobs"] == {"summarise_order": 2, "label_refund": 3}
    assert data["settings"]["summarise_order"] == {"model": "model-large-2", "temperature": 0.2, "tools": []}
    assert live.read_text().startswith(LIVE_HEADER)
    assert wrapper_log(root)[-1]["result"] == "live"

    (root / "docs/research/manual-check").mkdir(parents=True)
    (root / "docs/research/manual-check/cases.md").write_text("inputs, outputs, who checked\n")  # not empty
    path.write_text(json.dumps(record(kind="manual", evidence="docs/research/manual-check")))
    assert prompt_live.main(argv, root=root) == 0


def test_prompt_live_sends_a_broken_live_toml_to_the_owner(tmp_path: Path):
    """The hook blocks hand changes to live.toml (R-GEN), restoring it too, so the fix is the owner's."""
    root = ai_repo(tmp_path)
    (root / AI / "evals" / "summarise_order" / "v2.json").write_text(json.dumps(record()))
    for text in ("[jobs\n", "[other]\nx = 1\n"):
        (root / AI / "live.toml").write_text(text)
        with pytest.raises(Refused, match="tell the owner"):
            prompt_live.main(["summarise_order", "2", "--decision", GRANT], root=root)


def test_prompt_live_manual_evidence_is_a_folder_with_files_under_docs_research(tmp_path: Path):
    """Image and audio jobs are checked by a person; their evidence sits under docs/research/."""
    root = ai_repo(tmp_path)
    path = root / AI / "evals" / "summarise_order" / "v2.json"
    argv = ["summarise_order", "2", "--decision", GRANT]
    evidence = "docs/research/2026-12-14-summarise-order-v2"
    (root / evidence).mkdir(parents=True)
    (root / "backend" / "notes").mkdir(parents=True)
    (root / "backend" / "notes" / "cases.md").write_text("12 cases checked\n")
    for where, why in ((evidence, "empty"), ("backend/notes", "docs/research"), ("docs/research", "docs/research")):
        path.write_text(json.dumps(record(kind="manual", evidence=where)))
        with pytest.raises(Refused, match=why):
            prompt_live.main(argv, root=root)
    (root / evidence / "cases.md").write_text("inputs, outputs, who checked\n")
    path.write_text(json.dumps(record(kind="manual", evidence=evidence)))
    assert prompt_live.main(argv, root=root) == 0


# --- accept_edit -----------------------------------------------------------------------------------


def sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def manifest_repo(tmp_path: Path) -> Path:
    root = make_repo(tmp_path)
    files = {
        "tools/decision.py": ("owned", b"print('decisions')\n", "755"),
        "docs/rules.md": ("seeded", b"# Rules\n", "644"),
        "tools/vendored.py": ("vendored", b"# vendored\n", "644"),
    }
    entries: dict[str, Any] = {}
    for rel, (kind, data, mode) in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(int(mode, 8))
        entries[rel] = {"kind": kind, "sha256": sha(data), "mode": mode}
        if kind == "vendored":
            entries[rel] |= {"source": "https://example.org/x", "commit": "abc123", "license": "MIT"}
    (root / ".rekha" / "manifest.json").write_text(json.dumps({"schema_version": 1, "files": entries}, indent=2))
    return root


def test_accept_edit_updates_hash_and_decision_only_for_owned_files(tmp_path: Path):
    root = manifest_repo(tmp_path)
    manifest = root / ".rekha" / "manifest.json"
    before = json.loads(manifest.read_text())

    with pytest.raises(Refused, match="unchanged"):
        accept_edit.main(["tools/decision.py", "--decision", GRANT], root=root)
    for rel in (
        "docs/rules.md",
        "tools/vendored.py",
        "README.md",
        "../outside.py",
        "/etc/hosts",
        ".rekha/manifest.json",
    ):
        (root / "docs/rules.md").write_text("# Rules, edited\n")
        with pytest.raises(Refused):
            accept_edit.main([rel, "--decision", GRANT], root=root)
    assert json.loads(manifest.read_text()) == before

    edited = b"print('decisions, edited')\n"
    (root / "tools/decision.py").write_bytes(edited)
    (root / "tools/decision.py").chmod(0o644)
    assert accept_edit.main(["tools/decision.py", "--decision", GRANT], root=root) == 0
    after = json.loads(manifest.read_text())
    assert after["files"]["tools/decision.py"] == {
        "kind": "owned",
        "sha256": sha(edited),
        "mode": "644",
        "decision": GRANT,
    }
    assert {k: v for k, v in after["files"].items() if k != "tools/decision.py"} == {
        k: v for k, v in before["files"].items() if k != "tools/decision.py"
    }
    assert manifest.read_text().endswith("}\n") and '  "files": {' in manifest.read_text()
    assert wrapper_log(root)[-1]["result"] == "accepted"


def test_accept_edit_refuses_the_files_built_from_the_profile(tmp_path: Path):
    """rules.json and the facts file are rebuilt from .rekha/profile.json by `make rules` (plan 08 T3),
    so no decision can keep a hand edit of them: the owner changes the profile instead."""
    root = manifest_repo(tmp_path)
    decision = (
        "# 0009 · Edit the built files\n- Date: 2026-12-14\n"
        '- The owner\'s words: "edit them by hand"\n'
        "- What changed: tools/checks/rules.json and docs/facts.md edited\n"
    )
    (root / "docs" / "decisions" / "0009-edit-the-built-files.md").write_text(decision)
    manifest = root / ".rekha" / "manifest.json"
    data = json.loads(manifest.read_text())
    for rel in ("tools/checks/rules.json", "docs/facts.md"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"as rendered\n")
        data["files"][rel] = {"kind": "owned", "sha256": sha(b"as rendered\n"), "mode": "644"}
    manifest.write_text(json.dumps(data, indent=2))
    before = manifest.read_text()
    for rel in ("tools/checks/rules.json", "docs/facts.md"):
        (root / rel).write_bytes(b"edited by hand\n")
        with pytest.raises(Refused, match="rebuilt from .rekha/profile.json") as refused:
            accept_edit.main([rel, "--decision", "0009"], root=root)
        assert "make rules" in str(refused.value.fix)
    assert manifest.read_text() == before


def test_accept_edit_refuses_a_link_and_a_broken_manifest(tmp_path: Path):
    root = manifest_repo(tmp_path)
    target = root / "tools/decision.py"
    target.unlink()
    target.symlink_to(root / "docs/rules.md")
    with pytest.raises(Refused):
        accept_edit.main(["tools/decision.py", "--decision", GRANT], root=root)
    (root / ".rekha" / "manifest.json").write_text("{")
    with pytest.raises(Refused, match="manifest"):
        accept_edit.main(["tools/decision.py", "--decision", GRANT], root=root)


# --- protect ---------------------------------------------------------------------------------------

UPGRADE = json.dumps(
    {
        "message": "Upgrade to GitHub Pro or make this repository public to enable this feature.",
        "status": "403",
    }
)
ACTIONS = 15368  # the GitHub Actions app (facts G4)
CLASSIC_ON = {
    "required_status_checks": {
        "strict": True,
        "contexts": ["verify"],
        # High: the approvals status too (R061)
        "checks": [{"context": "verify", "app_id": ACTIONS}, {"context": "rekha/approvals", "app_id": ACTIONS}],
    },
    "required_pull_request_reviews": {"required_approving_review_count": 1, "require_code_owner_reviews": True},
    "allow_force_pushes": {"enabled": False},
}
NO_CODEOWNERS_ERRORS = {"errors": []}
RULES_UPDATE = [{"type": "update", "ruleset_id": 7}, {"type": "pull_request", "ruleset_id": 7}]
RULESET_7 = {
    "id": 7,
    "enforcement": "active",
    "rules": [{"type": "update"}],
    "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}],
}


def http(status: int, body: Any, reason: str = "") -> tuple[int, str, str]:
    text = body if isinstance(body, str) else json.dumps(body)
    out = f"HTTP/2.0 {status} {reason or 'Status'}\r\nContent-Type: application/json\r\n\r\n{text}"
    return (0 if status < 400 else 1, out, "" if status < 400 else f"gh: request failed (HTTP {status})")


ADMINS = "repos/{owner}/{repo}/collaborators?permission=admin&per_page=100"


def protect_fake(
    protection: Any,
    rules: Any,
    ruleset: Any = None,
    user: str = OWNER,
    codeowners: Any = None,
    admins: Any = None,
    rulesets: Any = None,
) -> FakeRun:
    return FakeRun(
        {
            ("gh", "api", "--include", ADMINS): admins or http(200, [{"login": OWNER}]),
            ("gh", "api", "--include", "repos/{owner}/{repo}/branches/main/protection"): protection,
            ("gh", "api", "--include", "repos/{owner}/{repo}/rules/branches/main"): rules,
            ("gh", "api", "--include", "repos/{owner}/{repo}/codeowners/errors"): (
                codeowners if codeowners is not None else rules
            ),
            ("gh", "api", "--include", "repos/{owner}/{repo}/rulesets/7"): ruleset or http(200, RULESET_7),
            ("gh", "api", "user"): (0, user + "\n"),
            ("gh", "api", "--include", "repos/{owner}/{repo}/rulesets"): rulesets or http(200, []),
            ("gh", "api", "--method"): (0, "{}"),
        }
    )


def github_repo(tmp_path: Path, **config: Any) -> Path:
    root = make_repo(tmp_path, **config)
    git(root, "remote", "add", "origin", "https://github.com/orders-org/orders.git")
    return root


def check_json(root: Path, fake: FakeRun, capsys: Any) -> dict[str, Any]:
    assert protect.main(["--check", "--json"], root=root, run=fake) == 0
    return json.loads(capsys.readouterr().out)


def test_protect_check_maps_403_upgrade_to_not_available_on_plan(tmp_path: Path, capsys: Any):
    root = github_repo(tmp_path)
    items = [
        "pr-required",
        "verify-required",
        "approvals-required",  # High (R061)
        "no-force-push",
        "up-to-date-branch",
        "code-owner-review",
        "codeowners-valid",
        "no-direct-push",
        "review-by-other",
        "owner-only-updates",
    ]

    report = check_json(root, protect_fake(http(403, UPGRADE), http(403, UPGRADE)), capsys)
    assert report["github"] is True and report["branch"] == "main"
    # who holds admin rights isn't a paid feature: `agent-not-admin` reads it on every plan (R055)
    assert report["items"] == {**dict.fromkeys(items, "not-available-on-plan"), "agent-not-admin": "on"}

    stderr_only = (1, "", "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)")
    report = check_json(root, protect_fake(stderr_only, stderr_only), capsys)
    assert set(report["items"].values()) == {"not-available-on-plan", "on"}  # agent-not-admin: on

    unprotected = protect_fake(http(404, {"message": "Branch not protected"}), http(200, []), codeowners=http(404, {}))
    report = check_json(root, unprotected, capsys)
    assert set(report["items"].values()) == {"off", "on"} and report["items"]["agent-not-admin"] == "on"
    assert {name for name, state in report["items"].items() if state == "on"} == {"agent-not-admin"}

    on = protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), codeowners=http(200, NO_CODEOWNERS_ERRORS))
    report = check_json(root, on, capsys)
    assert set(report["items"].values()) == {"on"}

    anyone = http(200, {**RULESET_7, "bypass_actors": [{"actor_id": 2, "actor_type": "RepositoryRole"}]})
    report = check_json(root, protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), anyone), capsys)
    assert report["items"]["owner-only-updates"] == "off"

    forbidden = http(403, {"message": "Must have admin rights to Repository."})
    report = check_json(root, protect_fake(forbidden, forbidden, admins=forbidden), capsys)
    assert set(report["items"].values()) == {"unknown"}

    missing_gh = FakeRun({("gh",): FileNotFoundError("gh")})
    report = check_json(root, missing_gh, capsys)
    assert set(report["items"].values()) == {"unknown"}

    no_merge_rule = github_repo(
        tmp_path / "solo", level="low", rules=[r for r in config_data()["rules"] if r != "R-MERGE"]
    )
    report = check_json(no_merge_rule, protect_fake(http(200, CLASSIC_ON), http(200, [])), capsys)
    # no-direct-push and agent-not-admin at every C2 (R055)
    assert set(report["items"]) == {
        "pr-required",
        "verify-required",
        "no-force-push",
        "no-direct-push",
        "agent-not-admin",
    }

    plain = make_repo(tmp_path / "plain")
    report = check_json(plain, FakeRun(), capsys)
    assert report["github"] is False and set(report["items"].values()) == {"unknown"}

    assert protect.main(["--check"], root=root, run=protect_fake(http(403, UPGRADE), http(403, UPGRADE))) == 0
    assert "not-available-on-plan" in capsys.readouterr().out


def test_protect_apply_says_what_still_runs_when_the_plan_has_no_protection(tmp_path: Path, capsys: Any):
    """Only what the repo really has: the pre-push hook, the checks on a pull request, and (plan 06 T6) the nightly
    run, which finds a red main and stops nothing."""
    fake = protect_fake(http(200, CLASSIC_ON), http(200, []))
    fake.answers[("gh", "api", "--method")] = (1, "", "gh: Upgrade to GitHub Pro to enable this feature. (HTTP 403)")
    assert protect.main(["--apply"], root=github_repo(tmp_path), run=fake) == 0
    out = capsys.readouterr().out
    assert "not-available-on-plan" in out and "pre-push" in out and "pull request" in out
    assert "the nightly run" in out and "stop a merge while they are red" in out


def test_protect_apply_refuses_as_the_agent_identity(tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch):
    root = github_repo(tmp_path)
    as_agent = protect_fake(http(200, CLASSIC_ON), http(200, []), user=AGENT)
    with pytest.raises(Refused, match="agent"):
        protect.main(["--apply"], root=root, run=as_agent)
    assert as_agent.ran("gh", "api", "--method") == []

    someone_else = protect_fake(http(200, CLASSIC_ON), http(200, []), user="orders-helper")
    with pytest.raises(Refused, match=OWNER):
        protect.main(["--apply"], root=root, run=someone_else)
    assert someone_else.ran("gh", "api", "--method") == []

    monkeypatch.setenv("REKHA_AGENT_LOGIN", AGENT)  # inside make agent, even with the owner's gh login
    inside = protect_fake(http(200, CLASSIC_ON), http(200, []))
    with pytest.raises(Refused, match="agent"):
        protect.main(["--apply"], root=root, run=inside)
    assert inside.ran("gh", "api", "--method") == []
    monkeypatch.delenv("REKHA_AGENT_LOGIN")

    owner = protect_fake(http(200, CLASSIC_ON), http(200, []))
    assert protect.main(["--apply"], root=root, run=owner) == 0
    writes = owner.ran("gh", "api", "--method")
    assert [w[3:5] for w in writes] == [
        ["PUT", "repos/{owner}/{repo}/branches/main/protection"],
        ["POST", "repos/{owner}/{repo}/rulesets"],
    ]
    out = capsys.readouterr().out
    assert out.index("PUT repos/{owner}/{repo}/branches/main/protection") < out.index("done")
    bodies = [json.loads(kwargs["input"]) for cmd, kwargs in owner.calls if cmd[:3] == ["gh", "api", "--method"]]
    # each required check pinned to the GitHub Actions app, so a commit status or another app's check of
    # the same name can't stand in for it (facts G6)
    assert bodies[0]["required_status_checks"] == {
        "strict": True,  # High: branches up to date before merging (R047)
        "checks": [{"context": "verify", "app_id": ACTIONS}, {"context": "rekha/approvals", "app_id": ACTIONS}],
    }
    assert bodies[0]["required_pull_request_reviews"]["require_code_owner_reviews"] is True  # Medium and up
    assert bodies[0]["allow_force_pushes"] is False
    assert bodies[0]["required_pull_request_reviews"]["required_approving_review_count"] == 1
    assert bodies[1]["rules"] == [{"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}]
    assert bodies[1]["conditions"] == {"ref_name": {"include": ["refs/heads/main"], "exclude": []}}
    # R055: the admin's bypass works on pull requests only, so nobody pushes straight to main
    assert bodies[1]["bypass_actors"] == [
        {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}
    ]


def checks_repo(tmp_path: Path, level: str = "high") -> Path:
    return github_repo(tmp_path, level=level, merge={"required_checks": ["verify", "e2e"]})


def test_protect_requires_every_check_pinned_to_github_actions(tmp_path: Path, capsys: Any):
    """Spec 05 moment 6: verify and e2e are both required, each from the GitHub Actions app."""
    root = checks_repo(tmp_path)
    codeowners = http(200, NO_CODEOWNERS_ERRORS)

    def classic(*checks: dict[str, Any]) -> tuple[int, str, str]:
        return http(200, {**CLASSIC_ON, "required_status_checks": {"strict": False, "checks": list(checks)}})

    both = classic({"context": "verify", "app_id": ACTIONS}, {"context": "e2e", "app_id": ACTIONS})
    items = check_json(root, protect_fake(both, http(200, []), codeowners=codeowners), capsys)["items"]
    assert items["verify-required"] == "on" and items["e2e-required"] == "on"
    assert list(items)[:5] == ["pr-required", "verify-required", "e2e-required", "approvals-required", "no-force-push"]

    any_source = classic({"context": "verify", "app_id": ACTIONS}, {"context": "e2e", "app_id": None})
    items = check_json(root, protect_fake(any_source, http(200, []), codeowners=codeowners), capsys)["items"]
    assert items["verify-required"] == "on" and items["e2e-required"] == "off"  # not pinned: anyone can post it

    other_app = classic({"context": "verify", "app_id": 99}, {"context": "e2e", "app_id": ACTIONS})
    items = check_json(root, protect_fake(other_app, http(200, []), codeowners=codeowners), capsys)["items"]
    assert items["verify-required"] == "off"

    contexts_only = http(
        200, {**CLASSIC_ON, "required_status_checks": {"strict": False, "contexts": ["verify", "e2e"]}}
    )
    items = check_json(root, protect_fake(contexts_only, http(200, []), codeowners=codeowners), capsys)["items"]
    assert items["verify-required"] == "off" and items["e2e-required"] == "off"

    pinned = [{"context": "verify", "integration_id": ACTIONS}, {"context": "e2e"}]
    ruleset = http(200, [{"type": "required_status_checks", "parameters": {"required_status_checks": pinned}}])
    items = check_json(root, protect_fake(http(404, {}), ruleset, codeowners=codeowners), capsys)["items"]
    assert items["verify-required"] == "on" and items["e2e-required"] == "off"

    owner = protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=codeowners)
    assert protect.main(["--apply"], root=root, run=owner) == 0
    body = json.loads(next(kwargs["input"] for cmd, kwargs in owner.calls if cmd[:3] == ["gh", "api", "--method"]))
    assert body["required_status_checks"] == {
        "strict": True,  # High (R047)
        "checks": [
            {"context": "verify", "app_id": ACTIONS},
            {"context": "e2e", "app_id": ACTIONS},
            {"context": "rekha/approvals", "app_id": ACTIONS},  # High (R061)
        ],
    }


def test_protect_code_owners_from_medium_up(tmp_path: Path, capsys: Any):
    """Medium and up: code owners must approve changes to their files, and GitHub must read CODEOWNERS
    without errors (a line it can't read protects nothing)."""
    low = checks_repo(tmp_path / "low", level="low")
    items = check_json(low, protect_fake(http(200, CLASSIC_ON), http(200, [])), capsys)["items"]
    assert "code-owner-review" not in items and "codeowners-valid" not in items
    owner = protect_fake(http(200, CLASSIC_ON), http(200, []))
    assert protect.main(["--apply"], root=low, run=owner) == 0
    body = json.loads(next(kwargs["input"] for cmd, kwargs in owner.calls if cmd[:3] == ["gh", "api", "--method"]))
    assert body["required_pull_request_reviews"]["require_code_owner_reviews"] is False
    capsys.readouterr()

    root = checks_repo(tmp_path / "medium", level="medium")
    clean = http(200, NO_CODEOWNERS_ERRORS)
    no_owners = {**CLASSIC_ON, "required_pull_request_reviews": {"required_approving_review_count": 0}}
    items = check_json(root, protect_fake(http(200, no_owners), http(200, []), codeowners=clean), capsys)["items"]
    assert items["code-owner-review"] == "off" and items["codeowners-valid"] == "on"

    rule = {"type": "pull_request", "parameters": {"require_code_owner_review": True}}
    items = check_json(root, protect_fake(http(404, {}), http(200, [rule]), codeowners=clean), capsys)["items"]
    assert items["code-owner-review"] == "on"

    error = {
        "line": 3,
        "column": 1,
        "kind": "Unknown owner",
        "source": "/tools/guard/ @nobody-here\n",
        "message": "Unknown owner on line 3",
        "path": ".github/CODEOWNERS",
    }
    broken = http(200, {"errors": [error]})
    report = check_json(root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=broken), capsys)
    assert report["items"]["codeowners-valid"] == "off"
    assert report["codeowners_errors"] == [
        {"path": ".github/CODEOWNERS", "line": 3, "kind": "Unknown owner", "message": "Unknown owner on line 3"}
    ]
    assert (
        protect.main(["--check"], root=root, run=protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=broken))
        == 0
    )
    out = capsys.readouterr().out
    assert "codeowners-valid: off" in out and ".github/CODEOWNERS:3: Unknown owner" in out

    missing = http(404, {"message": "Not Found"})
    report = check_json(root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=missing), capsys)
    assert report["items"]["codeowners-valid"] == "off"  # no CODEOWNERS file: nobody owns the guard's files
    forbidden = http(403, {"message": "Resource not accessible"})
    report = check_json(root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=forbidden), capsys)
    assert report["items"]["codeowners-valid"] == "unknown"


@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_protect_wants_up_to_date_branches_from_medium_up(level: str, tmp_path: Path, capsys: Any):
    """R047: at Medium and High a pull request merges only when its branch has main's latest commit
    (`strict`), so two changes that each pass CI can't break main together. Low keeps it off."""
    root = checks_repo(tmp_path, level=level)
    clean = http(200, NO_CODEOWNERS_ERRORS)
    checks = [{"context": "verify", "app_id": ACTIONS}, {"context": "e2e", "app_id": ACTIONS}]

    def classic(strict: object) -> tuple[int, str, str]:
        return http(200, {**CLASSIC_ON, "required_status_checks": {"strict": strict, "checks": checks}})

    def items(protection: Any, rules: Any) -> dict[str, str]:
        return check_json(root, protect_fake(protection, rules, codeowners=clean), capsys)["items"]

    owner = protect_fake(classic(False), http(200, []), codeowners=clean)
    assert protect.main(["--apply"], root=root, run=owner) == 0
    body = json.loads(next(kwargs["input"] for cmd, kwargs in owner.calls if cmd[:3] == ["gh", "api", "--method"]))
    capsys.readouterr()
    if level == "low":
        assert body["required_status_checks"]["strict"] is False
        assert "up-to-date-branch" not in items(classic(False), http(200, []))
        return
    assert body["required_status_checks"]["strict"] is True

    found = items(classic(False), http(200, []))
    assert found["up-to-date-branch"] == "off" and found["verify-required"] == "on"
    high = ["approvals-required"] if level == "high" else []  # R061
    assert list(found)[: 5 + len(high)] == [
        "pr-required",
        "verify-required",
        "e2e-required",
        *high,
        "no-force-push",
        "up-to-date-branch",
    ]
    assert items(classic(True), http(200, []))["up-to-date-branch"] == "on"
    assert items(classic("true"), http(200, []))["up-to-date-branch"] == "off"  # only a real true counts

    def ruleset(strict: bool) -> tuple[int, str, str]:
        params = {"required_status_checks": [], "strict_required_status_checks_policy": strict}
        return http(200, [{"type": "required_status_checks", "parameters": params}])

    assert items(http(404, {}), ruleset(True))["up-to-date-branch"] == "on"
    assert items(http(404, {}), ruleset(False))["up-to-date-branch"] == "off"
    assert items(http(403, UPGRADE), http(403, UPGRADE))["up-to-date-branch"] == "not-available-on-plan"

    off = protect_fake(classic(False), http(200, []), codeowners=clean)
    assert protect.main(["--check"], root=root, run=off) == 0
    assert "up-to-date-branch: off" in capsys.readouterr().out


# --- G2 (R055): admins reach main only through a pull request ---------------------------------------

C2_RULES = {
    "person": config_data()["rules"],  # R-MERGE: agents never merge, the owner does
    "agent": [r for r in config_data()["rules"] if r != "R-MERGE"],  # an agent merges green changes
}
PULL_REQUEST_ONLY = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}
ALWAYS = {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
OLD_RULESET_NAME = "rekha: only the owner updates main"  # the name PR #5 gave it, before R055


def c2_repo(tmp_path: Path, c2: str, level: str = "high") -> Path:
    return github_repo(tmp_path, level=level, rules=C2_RULES[c2])


def update_ruleset(*actors: dict[str, Any], name: str = OLD_RULESET_NAME) -> dict[str, Any]:
    return {
        "id": 7,
        "name": name,
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        "rules": [{"type": "update"}],
        "bypass_actors": list(actors),
    }


def applied(root: Path, fake: FakeRun) -> list[tuple[str, str, dict[str, Any]]]:
    assert protect.main(["--apply"], root=root, run=fake) == 0
    return [
        (cmd[3], cmd[4], json.loads(kwargs["input"]))
        for cmd, kwargs in fake.calls
        if cmd[:3] == ["gh", "api", "--method"]
    ]


@pytest.mark.parametrize("c2", ["person", "agent"])
@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_update_ruleset_bypass_is_pull_request_only(c2: str, level: str, tmp_path: Path, capsys: Any):
    """R055: nobody, an admin included, pushes straight to main; the update ruleset is there at every C2,
    or "nobody pushes straight to main" is false when an agent merges. Its bypass works on pull requests
    only: the owner's (admin role) always, and the agent's (write role) when an agent merges."""
    root = c2_repo(tmp_path, c2, level)
    calls = applied(
        root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=http(200, NO_CODEOWNERS_ERRORS))
    )
    rulesets = [body for method, endpoint, body in calls if "rulesets" in endpoint]
    assert len(rulesets) == 1, calls
    ruleset = rulesets[0]
    assert ruleset["rules"] == [{"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}]
    assert ruleset["conditions"] == {"ref_name": {"include": ["refs/heads/main"], "exclude": []}}
    assert ruleset["enforcement"] == "active"
    assert {a["bypass_mode"] for a in ruleset["bypass_actors"]} == {"pull_request"}
    roles = [a["actor_id"] for a in ruleset["bypass_actors"] if a["actor_type"] == "RepositoryRole"]
    assert roles == ([5] if c2 == "person" else [5, 4])  # admin; and write, the agent's role, when it merges
    assert len(roles) == len(ruleset["bypass_actors"])
    out = capsys.readouterr().out
    assert '"bypass_mode": "pull_request"' in out  # printed before it's made


@pytest.mark.parametrize("c2", ["person", "agent"])
def test_enforce_admins_stays_false_and_check_says_what_admins_can_do(c2: str, tmp_path: Path, capsys: Any):
    """A solo owner can't approve their own pull request and needs a way out when CI is broken, so branch
    protection doesn't hold admins; `admin-bypass` says what an admin can still do, one sentence per
    protection: the update ruleset, required approvals, required checks."""
    for level in ("low", "medium", "high"):
        root = c2_repo(tmp_path / level, c2, level)
        fake = protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=http(200, NO_CODEOWNERS_ERRORS))
        calls = applied(root, fake)
        assert calls[0][1].endswith("/protection") and calls[0][2]["enforce_admins"] is False, level
    capsys.readouterr()
    root = c2_repo(tmp_path / "check", c2)
    clean = http(200, NO_CODEOWNERS_ERRORS)
    admins_off = {**CLASSIC_ON, "enforce_admins": {"enabled": False}}
    rules = http(200, RULES_UPDATE)

    def bypass(classic: Any, ruleset: Any, rule_list: Any = rules) -> list[str]:
        report = check_json(root, protect_fake(classic, rule_list, ruleset, codeowners=clean), capsys)
        assert isinstance(report["admin-bypass"], list) and all(isinstance(s, str) for s in report["admin-bypass"])
        return report["admin-bypass"]

    pushed, approval, checks = bypass(http(200, admins_off), http(200, update_ruleset(PULL_REQUEST_ONLY)))
    assert "can't push to main directly" in pushed and "pull requests only" in pushed
    assert "can merge a pull request without an approval" in approval
    assert "can merge a pull request without the required checks" in checks

    # an `always` bypass, or no ruleset at all, reads "an admin can push to main directly"
    assert (
        "an admin can push to main directly"
        in bypass(http(200, admins_off), http(200, update_ruleset(ALWAYS)))[0].lower()
    )
    assert "an admin can push to main directly" in bypass(http(200, admins_off), None, http(200, []))[0].lower()

    held = {**CLASSIC_ON, "enforce_admins": {"enabled": True}}
    pushed, approval, checks = bypass(http(200, held), None, http(200, []))
    assert "needs a pull request too" in pushed
    assert "holds admins too" in approval and "holds admins too" in checks

    none = {"allow_force_pushes": {"enabled": False}}  # protected, but no review and no check required
    _, approval, checks = bypass(http(200, none), None, http(200, []))
    assert approval.startswith("Nothing requires an approval") and checks.startswith(
        "Nothing requires the required checks"
    )

    pushed, approval, _ = bypass(http(404, {"message": "Branch not protected"}), None, http(200, []))
    assert "can push to main directly" in pushed and approval.startswith("Nothing requires an approval")

    forbidden = http(403, {"message": "Must have admin rights to Repository."})
    assert all("unread" in s for s in bypass(forbidden, None, forbidden))
    assert all("plan" in s for s in bypass(http(403, UPGRADE), None, http(403, UPGRADE)))

    fake = protect_fake(http(200, admins_off), rules, http(200, update_ruleset(ALWAYS)), codeowners=clean)
    assert protect.main(["--check"], root=root, run=fake) == 0
    out = capsys.readouterr().out
    assert "admin-bypass:" in out and "can push to main directly" in out


@pytest.mark.parametrize("c2", ["person", "agent-low-risk", "agent"])
def test_the_update_ruleset_is_created_at_every_merge_choice(c2: str, tmp_path: Path, capsys: Any):
    """Only "a person merges" adds R-MERGE; the ruleset is there at all three answers, or nothing keeps an
    admin's direct push off main when an agent merges."""
    rules = C2_RULES["person" if c2 == "person" else "agent"]  # R-MERGE when answers.C2 == 'person' (rules.toml)
    root = github_repo(tmp_path, rules=rules)
    calls = applied(
        root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=http(200, NO_CODEOWNERS_ERRORS))
    )
    assert [(m, e) for m, e, _ in calls] == [
        ("PUT", "repos/{owner}/{repo}/branches/main/protection"),
        ("POST", "repos/{owner}/{repo}/rulesets"),
    ]
    assert calls[1][2]["name"] == "rekha: main changes only through pull requests"
    capsys.readouterr()
    report = check_json(
        root,
        protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), codeowners=http(200, NO_CODEOWNERS_ERRORS)),
        capsys,
    )
    assert report["items"]["no-direct-push"] == "on"
    assert ("owner-only-updates" in report["items"]) is (c2 == "person")


def test_only_who_may_merge_differs_by_merge_choice(tmp_path: Path, capsys: Any):
    """What differs by C2 is who may merge: with "a person merges", R-MERGE's limit to the owner (an
    approval, the admin role alone in the bypass); with "an agent merges", the agent's write role too."""
    bodies = {}
    for c2 in ("person", "agent"):
        root = c2_repo(tmp_path / c2, c2)
        calls = applied(
            root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=http(200, NO_CODEOWNERS_ERRORS))
        )
        bodies[c2] = calls
    capsys.readouterr()
    person, agent = bodies["person"], bodies["agent"]
    assert [c[:2] for c in person] == [c[:2] for c in agent]
    reviews = {c2: calls[0][2]["required_pull_request_reviews"] for c2, calls in bodies.items()}
    assert (
        reviews["person"]["required_approving_review_count"] == 1
        and reviews["agent"]["required_approving_review_count"] == 0
    )
    assert (
        reviews["person"]["require_last_push_approval"] is True
        and reviews["agent"]["require_last_push_approval"] is False
    )
    same = ("required_status_checks", "enforce_admins", "restrictions", "allow_force_pushes", "allow_deletions")
    assert all(person[0][2][k] == agent[0][2][k] for k in same)
    assert {k: v for k, v in person[1][2].items() if k != "bypass_actors"} == {
        k: v for k, v in agent[1][2].items() if k != "bypass_actors"
    }
    assert [a["actor_id"] for a in person[1][2]["bypass_actors"]] == [5]
    assert [a["actor_id"] for a in agent[1][2]["bypass_actors"]] == [5, 4]


def test_check_sentences_come_from_the_observed_protections(tmp_path: Path, capsys: Any):
    """--check says what GitHub reports, never what --apply meant to set: a ruleset changed by hand after
    --apply reads as changed."""
    root = c2_repo(tmp_path, "person")
    clean = http(200, NO_CODEOWNERS_ERRORS)
    calls = applied(root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=clean))
    capsys.readouterr()
    as_applied = {**calls[0][2], "enforce_admins": {"enabled": False}}
    as_applied["required_pull_request_reviews"] = calls[0][2]["required_pull_request_reviews"]
    ruleset = update_ruleset(*calls[1][2]["bypass_actors"], name=calls[1][2]["name"])
    report = check_json(
        root, protect_fake(http(200, as_applied), http(200, RULES_UPDATE), http(200, ruleset), codeowners=clean), capsys
    )
    assert "can't push to main directly" in report["admin-bypass"][0]
    assert report["items"]["no-direct-push"] == "on"

    by_hand = update_ruleset(*[{**a, "bypass_mode": "always"} for a in ruleset["bypass_actors"]], name=ruleset["name"])
    report = check_json(
        root, protect_fake(http(200, as_applied), http(200, RULES_UPDATE), http(200, by_hand), codeowners=clean), capsys
    )
    assert "can push to main directly" in report["admin-bypass"][0]
    assert report["items"]["no-direct-push"] == "off"

    no_reviews = {**as_applied, "required_pull_request_reviews": {"required_approving_review_count": 0}}
    report = check_json(
        root, protect_fake(http(200, no_reviews), http(200, RULES_UPDATE), http(200, ruleset), codeowners=clean), capsys
    )
    assert report["admin-bypass"][1].startswith("Nothing requires an approval")


def test_more_than_one_admin_is_said_plainly(tmp_path: Path, capsys: Any):
    """The admin role stands for the owner only while the owner is its one member: with more, health
    says "admins can update main"."""
    root = c2_repo(tmp_path, "person")
    clean = http(200, NO_CODEOWNERS_ERRORS)

    def admins(answer: Any) -> dict[str, Any]:
        fake = protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), codeowners=clean, admins=answer)
        return check_json(root, fake, capsys)["admins"]

    one = admins(http(200, [{"login": OWNER}]))
    assert one["count"] == 1 and "admins can update main" not in one["says"] and "owner" in one["says"]
    two = admins(http(200, [{"login": OWNER}, {"login": "orders-partner"}]))
    assert two["count"] == 2 and "admins can update main" in two["says"]
    assert "orders-partner" not in two["says"]  # a count, not who
    not_owner = admins(http(200, [{"login": "orders-partner"}]))
    assert not_owner["count"] == 1 and "not the owner" in not_owner["says"]
    unread = admins(http(403, {"message": "Must have push access to view repository collaborators."}))
    assert unread["count"] is None and "couldn't" in unread["says"]

    fake = protect_fake(
        http(200, CLASSIC_ON),
        http(200, RULES_UPDATE),
        codeowners=clean,
        admins=http(200, [{"login": OWNER}, {"login": "orders-partner"}]),
    )
    assert protect.main(["--check"], root=root, run=fake) == 0
    assert "admins can update main" in capsys.readouterr().out


@pytest.mark.parametrize("c2", ["person", "agent"])
def test_an_agent_account_with_admin_rights_fails(c2: str, tmp_path: Path, capsys: Any):
    """The agent works under its own account without admin rights; with them, every admin's way past
    the protections is the agent's too."""
    root = c2_repo(tmp_path, c2)
    clean = http(200, NO_CODEOWNERS_ERRORS)

    def state(answer: Any, at: Path = root) -> str:
        fake = protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), codeowners=clean, admins=answer)
        return check_json(at, fake, capsys)["items"]["agent-not-admin"]

    assert state(http(200, [{"login": OWNER}])) == "on"
    assert state(http(200, [{"login": OWNER}, {"login": AGENT.upper()}])) == "off"
    assert state(http(403, {"message": "Must have push access to view repository collaborators."})) == "unknown"
    assert state(http(200, {"message": "not a list"})) == "unknown"
    profile = root / ".rekha" / "profile.json"
    profile.write_text(json.dumps({"schema_version": 1, "identities": {"owner_github_login": OWNER}}))
    assert state(http(200, [{"login": OWNER}])) == "unknown"  # no agent named: can't say it isn't an admin


@pytest.mark.parametrize("c2", ["person", "agent"])
def test_an_existing_always_bypass_is_reported_off_until_applied_again(c2: str, tmp_path: Path, capsys: Any):
    """A ruleset protect.py made before R055 lets admins past it always: `no-direct-push` reads off, and
    --apply changes that same ruleset (found by its old name) rather than adding a second."""
    root = c2_repo(tmp_path, c2)
    clean = http(200, NO_CODEOWNERS_ERRORS)
    old = http(200, update_ruleset(ALWAYS))
    report = check_json(
        root, protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), old, codeowners=clean), capsys
    )
    assert report["items"]["no-direct-push"] == "off"
    if c2 == "person":
        assert report["items"]["owner-only-updates"] == "on"  # who may update main is still only the owner

    listed = http(200, [{"id": 7, "name": OLD_RULESET_NAME}])
    calls = applied(root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=clean, rulesets=listed))
    assert [(m, e) for m, e, _ in calls][1:] == [("PUT", "repos/{owner}/{repo}/rulesets/7")]
    assert {a["bypass_mode"] for a in calls[1][2]["bypass_actors"]} == {"pull_request"}
    capsys.readouterr()

    now = http(200, update_ruleset(*calls[1][2]["bypass_actors"], name=calls[1][2]["name"]))
    report = check_json(
        root, protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), now, codeowners=clean), capsys
    )
    assert report["items"]["no-direct-push"] == "on"
    no_rules = check_json(root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=clean), capsys)
    assert no_rules["items"]["no-direct-push"] == "off"
    unlisted = update_ruleset(PULL_REQUEST_ONLY)
    del unlisted["bypass_actors"]  # GitHub leaves the list out for a reader without admin rights
    report = check_json(
        root,
        protect_fake(http(200, CLASSIC_ON), http(200, RULES_UPDATE), http(200, unlisted), codeowners=clean),
        capsys,
    )
    assert report["items"]["no-direct-push"] == "unknown"


# --- R061: at High the owner's comment is required, through the rekha/approvals status -------------------


@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_the_required_status_is_pinned_to_github_actions(level: str, tmp_path: Path, capsys: Any):
    """At High, `rekha/approvals` is a required check, and only from the GitHub Actions app: a status the
    agent's token posts by hand (push access can post any status) doesn't count. Medium and Low don't
    require it."""
    root = checks_repo(tmp_path, level=level)
    clean = http(200, NO_CODEOWNERS_ERRORS)
    calls = applied(root, protect_fake(http(200, CLASSIC_ON), http(200, []), codeowners=clean))
    required = calls[0][2]["required_status_checks"]["checks"]
    approvals_check = {"context": "rekha/approvals", "app_id": ACTIONS}
    assert (approvals_check in required) is (level == "high")
    assert {"context": "verify", "app_id": ACTIONS} in required
    capsys.readouterr()
    verify_only = {**CLASSIC_ON, "required_status_checks": {"strict": True, "checks": [required[0]]}}
    items = check_json(root, protect_fake(http(200, verify_only), http(200, []), codeowners=clean), capsys)["items"]
    assert ("approvals-required" in items) is (level == "high")
    if level != "high":
        return
    assert items["approvals-required"] == "off"
    pinned = {**CLASSIC_ON, "required_status_checks": {"strict": True, "checks": required}}
    items = check_json(root, protect_fake(http(200, pinned), http(200, []), codeowners=clean), capsys)["items"]
    assert items["approvals-required"] == "on"
    anyone = [
        c if c["context"] != "rekha/approvals" else {"context": "rekha/approvals", "app_id": None} for c in required
    ]
    loose = {**CLASSIC_ON, "required_status_checks": {"strict": True, "checks": anyone}}
    items = check_json(root, protect_fake(http(200, loose), http(200, []), codeowners=clean), capsys)["items"]
    assert items["approvals-required"] == "off"


def test_merge_config_reads_one_check_or_a_list(tmp_path: Path):
    from guard.config import ConfigError, load_config

    root = make_repo(tmp_path)  # an older config.toml: required_check = "verify"
    assert load_config(root).merge.required_checks == ("verify",)
    write_config(root, config_data(merge={"required_checks": []}))
    with pytest.raises(ConfigError, match="required_checks"):
        load_config(root)


def test_merge_needs_every_required_check(tmp_path: Path):
    root = make_repo(tmp_path, merge={"required_checks": ["verify", "e2e"]})
    fake = merge_fake([{"name": "verify", "bucket": "pass"}])
    with pytest.raises(Refused, match="e2e"):
        merge.main(["12", "--decision", GRANT], root=root, run=fake)
    assert fake.ran("gh", "pr", "merge") == []
    fake = merge_fake([{"name": "verify", "bucket": "pass"}, {"name": "e2e", "bucket": "pass"}])
    assert merge.main(["12", "--decision", GRANT], root=root, run=fake) == 0


# --- agent_session ---------------------------------------------------------------------------------

AGENT_TOKEN = "agent-token-789"
OWNER_ENV = {
    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    "HOME": "/home/orders",
    "GITHUB_TOKEN": "owner-token-123",
    "GH_TOKEN": "owner-token-456",
    "SSH_AUTH_SOCK": "/tmp/owner-agent.sock",
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "credential.helper",
    "GIT_CONFIG_VALUE_0": "store",
    "GIT_ASKPASS": "/usr/bin/owner-askpass",
}


GH_SCOPES = "gist, read:org, repo"  # a classic token's scopes, as GitHub sends them; no `workflow`


def gh_included(body: str, scopes: str | None = GH_SCOPES) -> str:
    """`gh api --include`'s output: the status line, the headers, a blank line, then the body. A
    fine-grained token's response has no scopes header (scopes=None)."""
    head = ["HTTP/2.0 200 OK", "Content-Type: application/json; charset=utf-8"]
    if scopes is not None:
        head.append(f"X-Oauth-Scopes: {scopes}")
    return "\r\n".join(head) + "\r\n\r\n" + body


def session_fake(
    permissions: dict[str, bool] | None = None,
    user: str = AGENT,
    token: str = AGENT_TOKEN,
    scopes: str | None = GH_SCOPES,
) -> FakeRun:
    perms = permissions or {"admin": False, "maintain": False, "push": True, "pull": True}
    return FakeRun(
        {
            ("gh", "auth", "token"): (0, token + "\n") if token else (1, "", "no oauth token found"),
            ("gh", "api", "user"): (0, gh_included(json.dumps({"login": user}), scopes)),
            ("gh", "api", "repos/{owner}/{repo}"): (0, json.dumps({"permissions": perms})),
            ("claude",): (0, ""),
        }
    )


def https_repo(tmp_path: Path, url: str = "https://github.com/orders-org/orders.git") -> Path:
    root = make_repo(tmp_path)
    git(root, "remote", "add", "origin", url)
    return root


def test_agent_session_env_has_only_the_agent_token(tmp_path: Path, capsys: Any):
    root = https_repo(tmp_path)
    fake = session_fake()
    assert agent_session.main(["--", "--model", "x"], root=root, run=fake, env=OWNER_ENV) == 0

    token_calls = [(cmd, kw) for cmd, kw in fake.calls if cmd[:3] == ["gh", "auth", "token"]]
    assert token_calls[0][0] == ["gh", "auth", "token", "--hostname", "github.com", "--user", AGENT]
    assert not {"GH_TOKEN", "GITHUB_TOKEN"} & set(token_calls[0][1]["env"])  # reads gh's stored login
    for cmd, kw in fake.calls:
        if cmd[:3] == ["gh", "api", "user"] or cmd[:3] == ["gh", "api", "repos/{owner}/{repo}"]:
            assert kw["env"]["GH_TOKEN"] == AGENT_TOKEN and "GITHUB_TOKEN" not in kw["env"]

    [(cmd, kw)] = [(c, k) for c, k in fake.calls if c[0] == "claude"]
    assert cmd == ["claude", "--model", "x"]
    env = kw["env"]
    assert env["GH_TOKEN"] == AGENT_TOKEN
    assert env["REKHA_AGENT_LOGIN"] == AGENT
    for gone in ("GITHUB_TOKEN", "SSH_AUTH_SOCK", "GIT_ASKPASS"):
        assert gone not in env
    assert not any("owner-token" in value or value == "store" for value in env.values())
    config = {env[f"GIT_CONFIG_KEY_{i}"]: [] for i in range(int(env["GIT_CONFIG_COUNT"]))}
    for i in range(int(env["GIT_CONFIG_COUNT"])):
        config[env[f"GIT_CONFIG_KEY_{i}"]].append(env[f"GIT_CONFIG_VALUE_{i}"])
    assert config["credential.https://github.com.helper"] == ["", "!gh auth git-credential"]
    assert config["credential.helper"] == [""]
    assert env["GIT_SSH_COMMAND"] == "false"  # no key reaches git over SSH
    assert env["HOME"] == OWNER_ENV["HOME"]
    gh_config = Path(env["GH_CONFIG_DIR"])
    assert not gh_config.exists()  # the session's own gh folder is removed when it ends

    out, err = capsys.readouterr()
    assert AGENT_TOKEN not in out + err and AGENT_TOKEN not in json.dumps(wrapper_log(root))
    assert wrapper_log(root)[-1]["result"] == "ended"


def test_agent_session_refuses_an_admin_identity(tmp_path: Path):
    root = https_repo(tmp_path)
    for fake in (
        session_fake({"admin": True, "push": True}),
        session_fake({"admin": False, "maintain": True, "push": True}),
        session_fake({"admin": False, "push": False}),
        session_fake(user=OWNER),  # the token isn't the agent's
        session_fake(token=""),  # no token stored for the agent's login
    ):
        with pytest.raises(Refused) as refused:
            agent_session.main([], root=root, run=fake, env=OWNER_ENV)
        assert fake.ran("claude") == []
        assert AGENT_TOKEN not in str(refused.value.code)


@pytest.mark.parametrize("scopes", ["gist, read:org, repo, workflow", "repo,workflow", "Workflow"])
def test_agent_session_refuses_a_token_with_the_workflow_scope(tmp_path: Path, scopes: str):
    """The owner's pick on the G review (16 Dec): with `workflow` the agent's token could push a workflow on
    another branch that posts `rekha/approvals` itself (the live check's A11), so make agent refuses it and
    says how to take the scope off."""
    root = https_repo(tmp_path)
    fake = session_fake(scopes=scopes)
    with pytest.raises(Refused) as refused:
        agent_session.main([], root=root, run=fake, env=OWNER_ENV)
    assert "`workflow` scope" in refused.value.message and AGENT in refused.value.message
    assert "--remove-scopes workflow" in refused.value.fix and f"--user {AGENT}" in refused.value.fix
    assert fake.ran("claude") == []
    assert AGENT_TOKEN not in str(refused.value.code) + json.dumps(wrapper_log(root))
    assert wrapper_log(root)[-1]["result"] == "refused"


def test_agent_session_reads_the_scopes_where_github_sends_them(tmp_path: Path, capsys: Any):
    """The scopes come in the identity check's response headers (`gh api user --include`). A token without
    `workflow` starts; a fine-grained token sends no scopes (or an empty list), so its Workflows permission
    can't be read: it starts, and the launcher says what to check."""
    root = https_repo(tmp_path)
    fake = session_fake(scopes=GH_SCOPES)
    assert agent_session.main([], root=root, run=fake, env=OWNER_ENV) == 0
    [user_call] = fake.ran("gh", "api", "user")
    assert "--include" in user_call
    assert "Workflows" not in capsys.readouterr().out
    for scopes in (None, ""):
        fake = session_fake(scopes=scopes)
        assert agent_session.main([], root=root, run=fake, env=OWNER_ENV) == 0, scopes
        out = capsys.readouterr().out
        assert "Workflows permission" in out and AGENT in out and AGENT_TOKEN not in out


def test_agent_session_refuses_without_a_login_or_an_https_remote(tmp_path: Path):
    for url in (
        "git@github.com:orders-org/orders.git",
        "ssh://git@github.com/orders-org/orders.git",
        "http://github.com/o/r",
    ):
        root = https_repo(tmp_path / url.split(":")[0].replace("/", ""), url)
        fake = session_fake()
        with pytest.raises(Refused, match="HTTPS"):
            agent_session.main([], root=root, run=fake, env=OWNER_ENV)
        assert fake.others() == []

    root = https_repo(tmp_path / "nologin")
    profile = root / ".rekha" / "profile.json"
    profile.write_text(json.dumps({"schema_version": 1, "identities": {"owner_github_login": OWNER}}))
    fake = session_fake()
    with pytest.raises(Refused, match="agent_github_login") as refused:
        agent_session.main([], root=root, run=fake, env=OWNER_ENV)
    assert fake.others() == []
    assert "start claude itself" not in refused.value.fix
    # where GitHub's checks don't run one account is enough (R086), so there the way on is claude itself
    write_config(root, config_data(merge={"required_checks": ["verify"], "github_checks": False}))
    with pytest.raises(Refused, match="agent_github_login") as refused:
        agent_session.main([], root=root, run=fake, env=OWNER_ENV)
    assert "start claude itself" in refused.value.fix and fake.others() == []


def test_launcher_leaves_a_production_address_out_and_says_so(tmp_path: Path, capsys: Any):
    """R057: the session never gets a production address, from the old reader's variable or any variable
    named like one. The names are printed; a value is never printed, logged or passed on."""
    root = https_repo(tmp_path)
    env = {**OWNER_ENV, PROD_URL_NAME: PROD_URL}
    fake = session_fake()
    assert agent_session.main([], root=root, run=fake, env=env) == 0
    out, err = capsys.readouterr()
    assert "left out of the agent's session: PROD_READONLY_DATABASE_URL (a production address)\n" in out
    for cmd, kw in fake.calls:
        if cmd[0] != "git":  # gh's own token lookup, the identity checks and claude itself
            assert PROD_URL_NAME not in kw["env"] and PROD_URL not in kw["env"].values(), cmd

    others = {"live_pg_dsn": PROD_URL, "REPLICA_POSTGRES_URI": PROD_URL, "Production_DB_URL": "x"}
    fake = session_fake()
    assert agent_session.main([], root=root, run=fake, env={**env, **others}) == 0
    [(cmd, kw)] = [(c, k) for c, k in fake.calls if c[0] == "claude"]
    assert not {PROD_URL_NAME, *others} & set(kw["env"])
    printed = capsys.readouterr()
    left = "PROD_READONLY_DATABASE_URL, Production_DB_URL, REPLICA_POSTGRES_URI, live_pg_dsn"
    assert f"left out of the agent's session: {left} (production addresses)\n" in printed.out
    shown = out + err + printed.out + printed.err + json.dumps(wrapper_log(root))
    assert "s3cr" not in shown and "db.example.org" not in shown


def test_launcher_leaves_an_address_out_whatever_the_order_of_its_name(tmp_path: Path, capsys: Any):
    """09-T1-review: `DATABASE_URL_PROD` is as common as `PROD_DATABASE_URL`. A suffix is left out too."""
    root = https_repo(tmp_path)
    suffixed = {"DATABASE_URL_PROD": PROD_URL, "DB_URL_PRODUCTION": PROD_URL, "DATABASE_URL_READ_ONLY": PROD_URL}
    fake = session_fake()
    assert agent_session.main([], root=root, run=fake, env={**OWNER_ENV, **suffixed}) == 0
    for cmd, kw in fake.calls:
        if cmd[0] != "git":
            assert not set(suffixed) & set(kw["env"]) and PROD_URL not in kw["env"].values(), cmd
    printed = capsys.readouterr()
    left = "DATABASE_URL_PROD, DATABASE_URL_READ_ONLY, DB_URL_PRODUCTION"
    assert f"left out of the agent's session: {left} (production addresses)\n" in printed.out
    assert "db.example.org" not in printed.out + printed.err + json.dumps(wrapper_log(root))


def test_launcher_leaves_database_and_hosting_logins_out_and_says_so(tmp_path: Path, capsys: Any):
    """R064: libpq's own variables aim any Postgres client at a database and hand it a password, and a
    hosting CLI's token is a way into production; neither reaches the session, whatever it holds."""
    root = https_repo(tmp_path)
    hosting_names = (
        "RAILWAY_TOKEN",
        "RAILWAY_API_TOKEN",
        "HEROKU_API_KEY",
        "FLY_ACCESS_TOKEN",
        "FLY_API_TOKEN",
        "RENDER_API_KEY",
        "VERCEL_TOKEN",
        "SUPABASE_ACCESS_TOKEN",
        "SUPABASE_DB_PASSWORD",
    )
    # Made-up values, built here so no line of this file reads like a key to a secret scanner.
    logins = {
        "PGHOST": "db.example.org",
        "PGPASSWORD": "made-up-pg",
        "PGSERVICE": "orders-live",
        "PGPASSFILE": "/home/owner/.pgpass",
        **{name: f"made-up-{number}" for number, name in enumerate(hosting_names)},
    }
    kept = {"PGPORT": "5433", "PGUSER": "orders", "RAILWAY_ENVIRONMENT": "dev"}
    fake = session_fake()
    assert agent_session.main([], root=root, run=fake, env={**OWNER_ENV, **logins, **kept}) == 0
    for cmd, kw in fake.calls:
        if cmd[0] != "git":  # gh's own token lookup, the identity checks and claude itself
            assert not set(logins) & set(kw["env"]), cmd
            assert not set(logins.values()) & set(kw["env"].values()), cmd
    [(cmd, kw)] = [(c, k) for c, k in fake.calls if c[0] == "claude"]
    assert {name: kw["env"].get(name) for name in kept} == kept
    printed = capsys.readouterr()
    assert (
        "left out of the agent's session: PGHOST, PGPASSFILE, PGPASSWORD, PGSERVICE (database logins)\n" in printed.out
    )
    hosting = ", ".join(sorted(hosting_names))
    assert f"left out of the agent's session: {hosting} (hosting logins)\n" in printed.out
    shown = printed.out + printed.err + json.dumps(wrapper_log(root))
    assert "made-up" not in shown and "db.example.org" not in shown and "orders-live" not in shown


def test_launcher_keeps_the_local_database_address(tmp_path: Path, capsys: Any):
    root = https_repo(tmp_path)
    local = {
        "DATABASE_URL": "postgres://orders:orders@localhost:5433/orders",
        "TEST_DATABASE_URL": "postgres://orders@127.0.0.1:5433/test_orders",
        "PGPORT": "5433",
    }
    fake = session_fake()
    assert agent_session.main([], root=root, run=fake, env={**OWNER_ENV, **local}) == 0
    [(cmd, kw)] = [(c, k) for c, k in fake.calls if c[0] == "claude"]
    assert {name: kw["env"].get(name) for name in local} == local
    assert "left out" not in capsys.readouterr().out


# --- prod_query: switched off (R057) ---------------------------------------------------------------
# Today's reader leaked (docs/research/prod-access.md), so it refuses at every level until plan 09's reader
# is in, and never falls back to anything. Its query gate and cell filter moved to prodread/, unchanged
# (test_prodread_gate.py).

PROD_OFF = "production reads are switched off while the production reader is rebuilt (R057)"
PROD_FIX = "ask the owner for the count or the id you need"
OLD_RUNS = [
    [],
    ["--file", "query.sql", "--decision", GRANT],  # 0007 names prod_query.py: a grant changes nothing now
    ["--file", "query.sql", "--decision", "0099"],
    ["--file", "query.sql"],
    ["--help"],
    ["--file", "query.sql", "--url", PROD_URL],
]
STARTERS = (
    "system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp",
    "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
    "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
)  # fmt: skip


def no_programs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every way Python starts a program, refused and recorded (subprocess.run and the rest go through Popen)."""
    started: list[str] = []

    def start(*args: Any, **kwargs: Any) -> Any:
        started.append(repr(args[:1]))
        raise AssertionError(f"a program was started: {args[:1]!r}")

    monkeypatch.setattr(subprocess, "Popen", start)
    for name in STARTERS:
        if hasattr(os, name):
            monkeypatch.setattr(os, name, start)
    return started


@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_prod_query_refuses_at_every_level_and_names_r057(
    level: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
):
    root = make_repo(tmp_path, level)
    (root / "query.sql").write_text("SELECT count(*) FROM orders\n")
    started = no_programs(monkeypatch)
    monkeypatch.setenv(PROD_URL_NAME, PROD_URL)
    for argv in OLD_RUNS:
        with pytest.raises(Refused) as refused:
            prod_query.main(argv, root=root)
        assert str(refused.value.code) == f"{PROD_OFF}\nFix: {PROD_FIX}", argv
    assert started == []
    assert capsys.readouterr().out == ""  # not even --help was read
    lines = wrapper_log(root)
    assert [(line["script"], line["args"], line["decision_id"], line["result"]) for line in lines] == [
        ("prod_query", [], None, "refused")
    ] * len(OLD_RUNS)  # every use is logged, with no argument: one could quote data or name an address
    assert "db.example.org" not in json.dumps(lines)


def test_prod_query_never_starts_psql(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """No program at all, with or without the old variable set: as a file, with a psql first on PATH that
    leaves a mark; in process, with every way Python starts a program refused."""
    root = make_repo(tmp_path, "low")
    (root / "query.sql").write_text("SELECT count(*) FROM orders\n")
    mark = tmp_path / "psql-ran"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "psql").write_text(f"#!/bin/sh\ntouch '{mark}'\n")
    (bin_dir / "psql").chmod(0o755)
    for address in ({}, {PROD_URL_NAME: PROD_URL}):
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", **address}
        done = subprocess.run(
            [sys.executable, str(Path(prod_query.__file__)), "--file", "query.sql", "--decision", GRANT],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 1, done.stderr
        assert done.stderr.strip() == f"{PROD_OFF}\nFix: {PROD_FIX}"
        assert not mark.exists()

    started = no_programs(monkeypatch)
    for address in (None, PROD_URL):
        if address is None:
            monkeypatch.delenv(PROD_URL_NAME, raising=False)
        else:
            monkeypatch.setenv(PROD_URL_NAME, address)
        with pytest.raises(Refused):
            prod_query.main(["--file", "query.sql", "--decision", GRANT], root=root)
    assert started == []
    assert "db.example.org" not in json.dumps(wrapper_log(root))


def test_no_code_path_reads_a_database_address():
    """R057: nothing in the guard tree reads the old reader's address or builds psql's settings from one. Only
    the launcher (which leaves it out of the session), roles.py (which names it) and the tests name it. The
    whole tree: core/guard here, tools/guard in a rendered repo."""
    guard = Path(roles.__file__).resolve().parent
    allowed = {guard / "wrappers" / "agent_session.py", guard / "roles.py"}
    named = re.compile(rb"PROD_READONLY_DATABASE_URL|psql_env")
    found = [
        path.relative_to(guard).as_posix()
        for path in sorted(guard.rglob("*"))
        if path.is_file()
        and path not in allowed
        and not {"tests", "__pycache__"} & set(path.relative_to(guard).parts)
        and named.search(path.read_bytes())
    ]
    assert found == []
    assert sorted(p.name for p in allowed if named.search(p.read_bytes())) == ["agent_session.py", "roles.py"]


DB_CLIENTS = {"psql", "pg_dump", "pg_dumpall", "pg_restore", "pgcli", "createdb", "dropdb", "mysql", "sqlite3"}
DB_DRIVERS = {"sqlite3", "dbm", "psycopg", "psycopg2", "asyncpg", "pg8000", "pymysql", "MySQLdb", "sqlalchemy"}
DB_SETTING = re.compile(r"PG[A-Z]{3,}|\w*DATABASE_URL|\w*DB_URL")  # psql's own variables, and an address by name


def database_reach(source: str) -> list[str]:
    """What in a Python source could reach a database: a client's name as a word on its own (an argv item),
    a driver import, or the name of a variable that aims a client or holds an address."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in DB_CLIENTS or DB_SETTING.fullmatch(node.value):
                found.append(node.value)
        elif isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] in DB_DRIVERS]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in DB_DRIVERS:
            found.append(node.module or "")
    return found


def test_no_guard_code_can_start_a_database_client():
    """09-T1-review: the test above knows the old reader by the two names it used. This one reads the code, so
    a reader that comes back under other names is caught too: outside the tests, no guard file names a database
    client as a program, imports a database driver, or names psql's own variables or a database address. The
    one exception is roles.py, which names the old variable, and since R064 libpq's own connection and
    password variables, so the launcher can leave them out. Plan 09's production reader will be the one file
    allowed to run psql; until it is in, nothing here can."""
    guard = Path(roles.__file__).resolve().parent
    found = {
        path.relative_to(guard).as_posix(): reach
        for path in sorted(guard.rglob("*.py"))
        if not {"tests", "__pycache__"} & set(path.relative_to(guard).parts)
        and (reach := database_reach(path.read_text(encoding="utf-8")))
    }
    assert set(found) == {"roles.py"}
    assert sorted(found["roles.py"]) == sorted([PROD_URL_NAME, *roles.PG_LOGIN])

    # the check itself sees each way in
    assert database_reach('run(["psql", "--csv"])') == ["psql"]
    assert database_reach("import os\nurl = os.environ['ORDERS_DATABASE_URL']") == ["ORDERS_DATABASE_URL"]
    assert database_reach("env['PGPASSWORD'] = pw") == ["PGPASSWORD"]
    assert database_reach("import psycopg\nfrom sqlite3 import connect") == ["psycopg", "sqlite3"]
    assert database_reach('"psql: could not connect"; x = "PGP"') == []


def test_wrapper_files_are_executable_scripts():
    folder = Path(push.__file__).parent
    for name in ("push", "merge", "add_dep", "prompt_live", "accept_edit", "protect", "agent_session", "prod_query"):
        path = folder / f"{name}.py"
        assert path.read_text().startswith("#!/usr/bin/env python3\n"), name
        assert path.stat().st_mode & stat.S_IXUSR, f"{name}.py isn't executable"


def test_a_wrapper_runs_as_a_file_from_the_repo(tmp_path: Path):
    root = make_repo(tmp_path)
    script = Path(push.__file__)
    result = subprocess.run(
        ["python3", str(script), "--branch", "main"], cwd=root, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 1
    assert "main" in result.stderr and "Fix:" in result.stderr
    assert wrapper_log(root)[-1]["script"] == "push"


# --- require_all (the fourth review): a decision that must name every value ----------------------------------


def test_require_all_needs_every_value_named(tmp_path: Path):
    """Activation and critical-module decisions name both values (plan 08): with require_all, a decision
    naming only one of them isn't the yes. The default stays "any one of them" for the wrappers."""
    from guard.wrappers._common import require_decision

    root = make_repo(tmp_path)
    one = '# 0010 · Activate\n- The owner\'s words: "turn it on"\n- What changed: R-CLOCK activated\n'
    (root / "docs/decisions/0010-activate.md").write_text(one)
    assert require_decision(root, "0010", ["R-CLOCK", "orders"]).name == "0010-activate.md"
    with pytest.raises(Refused, match="orders"):
        require_decision(root, "0010", ["R-CLOCK", "orders"], require_all=True)
    both = one.replace("R-CLOCK activated", "R-CLOCK activated for the orders module")
    (root / "docs/decisions/0010-activate.md").write_text(both)
    assert require_decision(root, "0010", ["R-CLOCK", "orders"], require_all=True).name == "0010-activate.md"
