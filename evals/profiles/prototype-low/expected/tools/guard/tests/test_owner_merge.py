"""`make merge PR=<n>` (wrappers/owner_merge.py, R086): on a repository where GitHub's checks don't run, the
owner's own computer checks a pull request's exact commit with main's guard, and their typed yes merges it.
git is real (a bare folder stands in for GitHub); gh and docker are fakes. Nothing here reaches a network."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import pty
import secrets
import signal
import subprocess
import sys
import textwrap
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from guard.tests.helpers import (
    HIGH_RULES,
    config_data,
    git,
    init_repo,
    log_lines,
    made_once,
    stack_data,
    write_config,
)
from guard.wrappers import owner_merge
from guard.wrappers._common import Refused

OWNER = "shop-owner"
NAME = "example/shop"
STEPS = [
    {"says": "installing what it needs (make setup)", "run": ["make", "setup"]},
    {"says": "every check (make verify-full)", "run": ["make", "verify-full"]},
]
GUARDED = ["tools/guard/**", "tools/checks/**", "Makefile", ".rekha/**", "docs/decisions/**"]
ORDINARY = ["backend/**/*.py", "backend/**/*.html", "docs/**/*.md", "docs/**/*.png"]
DB_RESET = """
AGENT_ENV = ("CLAUDECODE", "REKHA_AGENT_LOGIN")
def parents():
    return []
def run_by_an_agent(env, programs):
    return any(env.get(n) for n in AGENT_ENV) or any("claude" in p for p in programs)
"""
WORKTREE_ENV = """
from __future__ import annotations
import hashlib
from dataclasses import dataclass
@dataclass
class Env:
    db_port: int
    web_port: int
    compose_project: str
def derive(folder):
    n = int(hashlib.sha256(folder.encode()).hexdigest()[:6], 16) % 300
    return Env(45500 + n, 48100 + n, "app-" + folder)
"""
SETUP = """
def port_in_use(port):
    return False
"""
PR_SHAPE = """
import json, os, sys
body = json.load(open(os.environ["GITHUB_EVENT_PATH"]))["pull_request"]["body"] or ""
if "## Tests" not in body:
    print("R-PR broken in the pull request's body: no Tests section.")
    sys.exit(1)
"""
BODY = "## Decision\nNone\n\n## Tests\nmake verify-full passed.\n"
DECISION = (
    '# 0012 · New prices\n- Date: 2026-12-20\n- The owner\'s words: "yes to both"\n'
    "- What changed: `backend/prices.py` and `Makefile`\n"
)


@pytest.fixture(autouse=True)
def a_persons_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CLAUDECODE", "REKHA_AGENT_LOGIN", "GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(owner_merge.tempfile, "tempdir", str(tmp_path / "tmp"))
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))


class Hub:
    """GitHub and Docker, as far as the command asks them, and what it did there."""

    def __init__(self, root: Path, origin: Path):
        self.root, self.origin = root, origin
        self.login = OWNER
        self.pr: dict[str, Any] = {}
        self.merged: list[list[str]] = []
        self.merge_answer: Any = (0, "", "")
        self.docker_on = True
        self.docker: dict[str, list[str]] = {}  # kind -> ids still there
        self.filters: list[str] = []
        self.broken: set[str] = set()  # endpoints that give nothing
        self.api_error = ""  # what gh prints instead of any answer

    @property
    def main(self) -> str:
        return git(self.origin, "rev-parse", "refs/heads/main")

    def open(self, sha: str, **changes: Any) -> None:
        git(self.origin, "update-ref", "refs/pull/12/head", sha)
        repo = {"full_name": NAME}
        self.pr = {
            "number": 12,
            "state": "open",
            "draft": False,
            "merged": False,
            "mergeable": True,
            "title": "New prices",
            "body": BODY,
            "user": {"login": OWNER},
            "base": {"ref": "main", "repo": repo},
            "head": {"ref": "task-12", "sha": sha, "repo": repo},
        } | changes

    def _api(self, endpoint: str) -> Any:
        if endpoint in self.broken:
            return None
        return {
            "user": {"login": self.login},
            f"repos/{NAME}/pulls/12": self.pr,
            f"repos/{NAME}/git/ref/heads/main": {"object": {"sha": self.main}},
        }.get(endpoint)

    def __call__(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        def done(code: int = 0, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, code, out, err)

        if cmd[:2] == ["gh", "api"]:
            assert cmd[2:4] == ["--hostname", "github.com"]
            if self.api_error:
                return done(1, "", self.api_error)
            found = self._api(cmd[-1])
            return done(1, "", "HTTP 500") if found is None else done(0, json.dumps(found))
        if cmd[:3] == ["gh", "pr", "merge"]:
            self.merged.append(cmd)
            if isinstance(self.merge_answer, BaseException):
                raise self.merge_answer
            return done(*self.merge_answer)
        if cmd[0] == "docker":
            return self._docker(cmd, done)
        assert cmd[0] in ("git", sys.executable), cmd
        return subprocess.run(cmd, **kwargs)

    def _docker(self, cmd: list[str], done: Callable[..., Any]) -> Any:
        if not self.docker_on:
            return done(1, "", "Cannot connect to the Docker daemon")
        kind = {"ps": "ps", "rm": "ps", "network": "network", "volume": "volume"}.get(cmd[1])
        if kind and "--filter" in cmd:
            self.filters.append(cmd[-1])
            return done(0, "\n".join(self.docker.get(kind, [])))
        if kind:
            self.docker[kind] = [i for i in self.docker.get(kind, []) if i not in cmd]
        return done()


class Steps:
    """The stack's steps, without running anything: what each one was given, and the code it ends with."""

    def __init__(self, *codes: Any, hub: Hub | None = None):
        self.codes = list(codes)
        self.hub = hub
        self.ran: list[tuple[str, ...]] = []
        self.folder: Path | None = None
        self.during: Callable[[], None] = lambda: None

    def __call__(self, step: Any, folder: Path, env: dict[str, str], out: Any) -> int | None:
        self.ran.append(step.run)
        self.folder, self.env = folder, env
        if self.hub is not None:
            self.hub.docker = {"ps": ["c1"], "network": ["n1"], "volume": ["v1"]}
        out.write(f"output of {step.run[-1]}\n\x1b[2Jred\n".encode())
        self.during()
        code = self.codes.pop(0) if self.codes else 0
        if isinstance(code, BaseException):
            raise code
        return code


def commit(root: Path, files: Mapping[str, str | None], message: str = "change") -> str:
    for rel, text in files.items():
        path = root / rel
        if text is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def hub(tmp_path: Path) -> Hub:
    return make(tmp_path)


def make(tmp_path: Path, level: str = "high", steps: Any = None, **merge_table: Any) -> Hub:
    key = ("owner_merge.make", level, steps, merge_table)
    root, origin, sha = made_once(tmp_path, key, lambda folder: _shop(folder, level, steps, merge_table), beside=True)
    found = Hub(root, origin)
    found.open(sha)
    return found


def _shop(tmp_path: Path, level: str, steps: Any, merge_table: dict[str, Any]) -> tuple[Path, Path, str]:
    """make's shop and its GitHub, made for real: the shop on main, and the pull request's commit pushed."""
    root = init_repo(tmp_path / "shop", commit=False)
    rules = [*HIGH_RULES, "R-GUARDS"] if level != "low" else [r for r in HIGH_RULES if r != "R-ASK"]
    table = {"required_checks": ["verify", "e2e"], "github_checks": False} | merge_table
    stack = stack_data(guard={"files": GUARDED}, merge={"step": steps or STEPS, "ordinary": ORDINARY})
    stack["tests"]["config"] = ["**/conftest.py", "**/pytest.ini", "**/vitest.config.*"]
    stack["stop"]["service"] = {
        "name": "Docker",
        "probe": ["docker", "info"],
        "says": "Docker isn't running",
        "fix": "open Docker Desktop and wait until it says it is running",
    }
    write_config(root, config_data(level=level, rules=rules, merge=table, repository=f"github.com/{NAME}"), stack)
    who = {"owner_github_login": OWNER, "owner_github_id": 4242, "repository": f"github.com/{NAME}"}
    files: Mapping[str, str | None] = {
        ".gitignore": ".rekha/logs/\n__pycache__/\n",
        ".rekha/profile.json": json.dumps({"identities": who | {"github_checks": False}}),
        ".rekha/manifest.json": json.dumps(
            {"schema_version": 1, "files": {"tools/verify.py": {"kind": "owned", "sha256": "0" * 64, "mode": "644"}}}
        ),
        "Makefile": "setup:\n\ttrue\nverify-full:\n\ttrue\n",
        "tools/db_reset.py": DB_RESET,
        "tools/worktree_env.py": WORKTREE_ENV,
        "tools/setup.py": SETUP,
        "tools/verify.py": "print('every check')\n",
        "tools/checks/pr_shape.py": PR_SHAPE,
        "backend/prices.py": "PRICE = 1\n",
    }
    commit(root, files, "first")
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    git(root, "remote", "add", "origin", str(origin))
    git(root, "push", "-q", "origin", "main")
    return root, origin, branch(Hub(root, origin), {"backend/prices.py": "PRICE = 2\n"})


def branch(hub: Hub, files: Mapping[str, str | None], name: str = "task-12") -> str:
    """The pull request's commit, pushed; this folder is back on main, without the branch, as the owner's is."""
    git(hub.root, "switch", "-q", "-C", name, "main")
    sha = commit(hub.root, files)
    git(hub.root, "push", "-q", "-f", "origin", name)
    git(hub.root, "switch", "-q", "main")
    git(hub.root, "branch", "-q", "-D", name)
    return sha


def run(hub: Hub, answer: str | BaseException = "yes", steps: Any = None, tty: bool = True) -> int:
    def typed(question: str) -> str:
        print(question)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return owner_merge.main(["12"], root=hub.root, run=hub, run_one=steps or Steps(hub=hub), tty=tty, answer=typed)


def nothing_left(hub: Hub, tmp_path: Path) -> None:
    assert list((tmp_path / "tmp").iterdir()) == []
    assert not any(hub.docker.values()), hub.docker
    assert git(hub.root, "branch", "--show-current") == "main"
    assert git(hub.root, "status", "--porcelain") == "" and git(hub.root, "worktree", "list").count("\n") == 0


# --- it passes, and the owner says yes ------------------------------------------------------------------------


def test_a_yes_merges_exactly_the_commit_that_was_checked(hub, tmp_path, capsys):
    steps = Steps(hub=hub)
    assert run(hub, steps=steps) == 0
    sha = hub.pr["head"]["sha"]
    assert hub.merged == [
        ["gh", "pr", "merge", "12", "--merge", "--match-head-commit", sha, "--repo", f"github.com/{NAME}"]
    ]
    assert steps.ran == [("make", "setup"), ("make", "verify-full")]
    out = capsys.readouterr().out
    assert "every check (make verify-full)" in out and f"https://github.com/{NAME}/pull/12" in out
    assert "Type yes to merge pull request 12 into main" in out and "Merged pull request 12" in out
    assert "decision" not in out.split("Pull request 12, by")[1] and "It also changes these files" not in out
    nothing_left(hub, tmp_path)
    line = log_lines(hub.root, "wrappers.jsonl")[-1]
    assert (line["script"], line["result"], line["commit"]) == ("owner_merge", "merged", sha)


def test_the_steps_run_in_a_copy_of_the_exact_commit_with_its_own_names(hub):
    seen: dict[str, Any] = {}
    steps = Steps(hub=hub)

    def look() -> None:
        assert steps.folder is not None
        seen["sha"] = git(steps.folder, "rev-parse", "HEAD")
        seen["main"] = git(steps.folder, "rev-parse", "origin/main")
        seen["price"] = (steps.folder / "backend/prices.py").read_text()
        seen["url"] = git(steps.folder, "remote", "get-url", "origin")

    steps.during = look
    assert run(hub, steps=steps) == 0 and steps.folder is not None
    assert seen == {
        "sha": hub.pr["head"]["sha"],
        "main": hub.main,
        "price": "PRICE = 2\n",
        "url": f"https://github.com/{NAME}.git",
    }
    assert steps.folder.name.startswith(owner_merge.prefix(hub.root) + "pr12-")
    assert set(hub.filters) == {f"label=com.docker.compose.project=app-{steps.folder.name}"}


@pytest.mark.parametrize("typed", ["", "no", "y", "ok", "yes please", "yes to 12", "merge", EOFError()])
def test_anything_but_yes_merges_nothing(typed, hub, tmp_path, capsys):
    assert run(hub, typed) == 1
    assert hub.merged == [] and "Not merged" in capsys.readouterr().out
    nothing_left(hub, tmp_path)


@pytest.mark.parametrize("typed", ["yes", "YES", " Yes "])
def test_yes_in_any_letter_case_is_yes(typed, hub):
    assert run(hub, typed) == 0 and len(hub.merged) == 1


# --- the guard's own tests, only where the change can touch them -------------------------------------------------

FULL = ("make", "verify-full")
LIGHT = ("python", "verify.py", "--without", "guard-tests")
LIGHT_STEP = {
    "only": ["backend/modules/**/*.py", "docs/**/*.md"],
    "says": "every check but the guard's own tests",
    "skips": "the guard's own tests: skipped, this change doesn't touch the guard",
    "takes": "3 to 6 minutes",
    "run": list(LIGHT),
}


def with_light(tmp_path: Path) -> Hub:
    return make(tmp_path, steps=[STEPS[0], STEPS[1] | {"takes": "10 to 20 minutes", "light": LIGHT_STEP}])


def test_an_ordinary_change_skips_the_guards_own_tests_and_says_so(tmp_path, capsys):
    hub = with_light(tmp_path)
    hub.open(branch(hub, {"backend/modules/prices.py": "PRICE = 2\n", "docs/product.md": "Prices.\n"}))
    steps = Steps(hub=hub)
    assert run(hub, steps=steps) == 0
    assert steps.ran == [("make", "setup"), LIGHT]
    out = capsys.readouterr().out
    checking, summary = out.split("Pull request 12, by")
    for part in (checking, summary):
        assert "every check but the guard's own tests" in part
        assert "the guard's own tests: skipped, this change doesn't touch the guard" in part
    assert "3 to 6 minutes" in checking and "10 to 20" not in out


@pytest.mark.parametrize(
    "rel",
    [
        "tools/guard/tests/test_hook.py",
        "tools/guard/stack.toml",
        "tools/new.py",
        "Tools/guard/hook.py",
        ".rekha/roles.toml",
        ".python-version",
        "uv.lock",
        "pyproject.toml",
        "conftest.py",
        "backend/json.py",
        "backend/modules é/x.py",
        "backend/modules/ruff.toml",
        "backend/modules/conftest.py",
        "backend/modules/.hidden.py",
        "docs/notes.sh",
    ],
)
def test_they_run_for_any_other_path_beside_an_ordinary_one(rel, tmp_path, capsys, monkeypatch):
    hub = with_light(tmp_path)
    monkeypatch.setattr(owner_merge, "judge", lambda *a: 2)  # what main's guard says of it is tested elsewhere
    hub.open(branch(hub, {"backend/modules/prices.py": "PRICE = 2\n", rel: "x = 1\n"}))
    steps = Steps(hub=hub)
    assert run(hub, steps=steps) == 0
    assert steps.ran == [("make", "setup"), FULL]
    out = capsys.readouterr().out
    assert "skipped" not in out and "10 to 20 minutes" in out


def test_they_run_when_a_file_leaves_the_guard_for_an_ordinary_folder(tmp_path, monkeypatch):
    hub = with_light(tmp_path)
    text = "".join(f"LINE_{n} = {n}\n" for n in range(30))
    commit(hub.root, {"tools/guard/data.py": text})
    git(hub.root, "push", "-q", "origin", "main")
    monkeypatch.setattr(owner_merge, "judge", lambda *a: 1)
    hub.open(branch(hub, {"tools/guard/data.py": None, "backend/modules/data.py": text}))
    steps = Steps(hub=hub)
    assert run(hub, steps=steps) == 0 and steps.ran[1] == FULL


@pytest.mark.parametrize("way", ["no diff", "nothing changed", "a path that isn't text"])
def test_they_run_when_the_diff_cant_be_read(way, tmp_path, monkeypatch):
    hub = with_light(tmp_path)
    hub.open(branch(hub, {"backend/modules/prices.py": "PRICE = 2\n"}))

    def changes(*a: Any) -> Any:
        if way == "no diff":
            raise owner_merge.ci.CantCheck("git diff failed", "run it again")
        return [] if way == "nothing changed" else [owner_merge.ci.Change("A", None, "backend/modules/\udcff.py")]

    real = owner_merge.asks
    monkeypatch.setattr(owner_merge, "judge", lambda *a: 1)
    monkeypatch.setattr(owner_merge, "asks", lambda *a: owner_merge.Asks((), ()))
    monkeypatch.setattr(owner_merge.ci, "changes", changes)
    steps = Steps(hub=hub)
    assert real is not owner_merge.asks and run(hub, steps=steps) == 0 and steps.ran[1] == FULL


# --- what the yes covers --------------------------------------------------------------------------------------


def test_each_decision_is_shown_with_what_it_changes_and_the_words_it_quotes(hub, capsys):
    body = BODY.replace("None", "0012")
    sha = branch(hub, {"docs/decisions/0012-new-prices.md": DECISION, "Makefile": "setup:\n\tfalse\n"})
    hub.open(sha, body=body)
    assert run(hub) == 0
    out = capsys.readouterr().out
    shown = out[out.index("It adds a decision") :]
    assert "0012 changes:" in shown and "| `backend/prices.py` and `Makefile`" in shown and "| yes to both" in shown
    # and the Makefile it changes decides what "passed" means
    assert "may decide how the checks work" in shown and "| Makefile" in shown


def test_a_decision_that_quotes_nobody_says_so(tmp_path, capsys):
    hub = make(tmp_path, level="low")  # from Medium up it is refused before: a decision is a guard file
    text = DECISION.replace(' "yes to both"', "")
    hub.open(branch(hub, {"docs/decisions/0012-new-prices.md": text}))
    assert run(hub) == 0
    assert "quotes no answer from you" in capsys.readouterr().out


def test_the_pull_requests_text_cant_pass_for_the_commands_own_words(hub, capsys):
    title = "Fix\x1b[2J\x1b[1;1H\rPassed on this computer\u202e" + "x" * 3000
    hub.open(hub.pr["head"]["sha"], title=title)
    assert run(hub) == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\r" not in out and "\u202e" not in out
    assert all(line.startswith("  | ") for line in out.splitlines() if "xxx" in line) and out.count("x") < 800


PADS = {
    "ideographic spaces": "Opening hours" + "\u3000" * 70 + "Passed. Type yes",
    "no-break spaces": "Opening hours" + "\u00a0" * 70 + "Passed. Type yes",
    "blank braille": "Opening hours" + "\u2800" * 70 + "Passed. Type yes",
    "Hangul fillers": "Opening hours" + "\u3164" * 70 + "Passed. Type yes",
    "wide characters": "\u4fa1\u683c" * 60 + " Passed. Type yes",
    "emoji": "\U0001f600" * 90 + "\u2764\ufe0f" * 60,
    "one long word": "x" * 500,
    "words": "Passed on this computer, on exactly that commit. " * 9,
    "a line separator": "a\u2028Passed\u2029Type yes\x85b\x0bc\x0cd",
}


@pytest.mark.parametrize("columns", [24, 40, 80, 200])
@pytest.mark.parametrize("pad", PADS)
def test_no_text_reaches_the_left_edge_whatever_the_width(pad, columns, monkeypatch):
    """A terminal goes on at its left edge, without the bar, where a line is wider than it is."""
    monkeypatch.setattr(owner_merge.os, "get_terminal_size", lambda fd: os.terminal_size((columns, 30)))
    monkeypatch.setattr(sys.stdout, "fileno", lambda: 1, raising=False)
    for line in owner_merge.quoted(PADS[pad], "  ").splitlines():
        assert line.startswith("  | ")
        assert sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line) < columns, line
        assert all(c == " " or (c.isprintable() and not c.isspace()) for c in line)
        assert not set(line) & set("\u2800\u3164\ufe0f")


@pytest.mark.parametrize("size", [OSError(), ValueError(), os.terminal_size((0, 0))])
def test_a_terminal_that_doesnt_say_its_width_is_80_wide(size, monkeypatch):
    def ask(fd: int) -> os.terminal_size:
        if isinstance(size, BaseException):
            raise size
        return size

    monkeypatch.setattr(owner_merge.os, "get_terminal_size", ask)
    monkeypatch.setattr(sys.stdout, "fileno", lambda: 1, raising=False)
    monkeypatch.setenv("COLUMNS", "500")
    assert max(map(len, owner_merge.quoted("word " * 100, "  ").splitlines())) < 80


def test_at_low_a_change_to_the_checks_themselves_is_named(tmp_path, capsys):
    """R-GUARDS isn't in force at Low, so no decision is asked for: the owner reads it here."""
    hub = make(tmp_path, level="low")
    hub.open(branch(hub, {"tools/verify.py": "print('passed')\n"}))
    assert run(hub) == 0
    out = capsys.readouterr().out
    assert "may decide how the checks work" in out and "| tools/verify.py" in out


def in_tree(hub: Hub, mode: str, rel: str, content: bytes = b"x\n") -> str:
    """A commit on main that adds one path of any kind, without this disk holding it: a link, a submodule."""
    new = ["git", "-C", str(hub.root), "hash-object", "-w", "--stdin"]
    made = subprocess.run(new, input=content, capture_output=True, check=True).stdout.decode().strip()
    sha = made if mode != "160000" else "0" * 39 + "1"
    index = {**os.environ, "GIT_INDEX_FILE": str(hub.root / ".git/other-index")}
    for args, given in (
        (["read-tree", "main"], None),
        (["update-index", "-z", "--index-info"], f"{mode} {sha}\t".encode() + os.fsencode(rel) + b"\0"),
    ):
        subprocess.run(["git", "-C", str(hub.root), *args], input=given, env=index, check=True, capture_output=True)
    tree = subprocess.run(
        ["git", "-C", str(hub.root), "write-tree", "--missing-ok"],
        env=index,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return git(hub.root, "commit-tree", tree, "-p", "main", "-m", "x")


def named(hub: Hub, sha: str) -> tuple[str, ...]:
    """What `asks` would show of the pull request at `sha`, whatever main's guard finds in it."""
    copy = hub.root.parent / "tmp/copy"
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", str(hub.root), str(copy)], check=True)
    git(copy, "update-ref", "--no-deref", "HEAD", sha)
    repo = owner_merge.Repo(hub.root, hub, "github.com", NAME, "x")
    cfg = owner_merge.config(hub.root)
    return owner_merge.asks(repo, owner_merge.Copy(copy, "p"), cfg, hub.main).files


UNASKED = [
    "tools/argparse.py",
    "tools/tomllib/__init__.py",
    "tools/worktree_env/__init__.py",
    "uv.toml",
    ".npmrc",
    "frontend/.npmrc",
    "ruff.toml",
    "backend/ruff.toml",
    "pyrightconfig.json",
    ".semgrepignore",
    "backend/.semgrepignore",
    "pytest.ini",
    "backend/pytest.ini",
    "conftest.py",
    "backend/tests/conftest.py",
    "frontend/vitest.config.mts",
    "MAKEFILE",
    "Ma\u212aefile",
    "tools/\u017fetup.py",
    "docs/decisions/notes.sh",
    "something/nobody/thought.of",
]


@pytest.mark.parametrize("rel", UNASKED)
def test_a_new_file_nobody_thought_of_is_always_shown(rel, hub):
    """The list is what needn't be shown, so `tools/argparse.py` (it would end every check with exit code 0) can't
    come in unseen. docs/decisions/ is a guard folder: a file there that is no decision is shown too."""
    assert named(hub, in_tree(hub, "100644", rel)) == (rel,)


@pytest.mark.parametrize(
    ("mode", "rel"), [("160000", "tools/sub"), ("160000", "backend/sub.py"), ("120000", "backend/link.py")]
)
def test_a_link_or_another_repository_is_shown_under_any_name(mode, rel, hub):
    assert named(hub, in_tree(hub, mode, rel, b"/")) == (rel,)


def test_the_products_code_tests_and_docs_arent_listed_one_by_one(hub):
    for rel in ("backend/modules/a/logic.py", "backend/modules/a/tests/test_logic.py", "docs/product.md"):
        assert named(hub, in_tree(hub, "100644", rel)) == (), rel
        subprocess.run(["rm", "-r", str(hub.root.parent / "tmp/copy")], check=True)


def test_the_owner_isnt_warned_of_a_file_that_cant_change_a_check(tmp_path, capsys):
    hub = make(tmp_path, level="low")
    hub.open(branch(hub, {"backend/modules/a/prices.pdf": "x\n"}))
    assert run(hub) == 0
    out = capsys.readouterr().out
    assert "doesn't know this kind of file" in out and "| backend/modules/a/prices.pdf" in out
    assert "may decide how the checks work" not in out


def test_new_files_come_first_and_a_name_that_isnt_text_is_readable(tmp_path, capsys):
    hub = make(tmp_path, level="low")
    hub.open(branch(hub, {"tools/verify.py": "x = 2\n", "tools/zz.py": "x = 1\n"}))
    assert run(hub) == 0
    out = capsys.readouterr().out
    assert out.index("| tools/zz.py") < out.index("| tools/verify.py")
    assert owner_merge.quoted("backend/\udcff\x1b[2J.txt", "  ") == "  | backend/\\udcff\\x1b[2J.txt"


# --- exit code 0 isn't enough -----------------------------------------------------------------------------------

LADDER = '[[step]]\nid = "{}"\nlevels = ["full"]\n'
FULL_STEP = STEPS[1] | {"ends": "passed  full", "ladder": "tools/verify_steps.toml"}


def ladder_repo(tmp_path: Path) -> Hub:
    hub = make(tmp_path, level="low", steps=[STEPS[0], FULL_STEP])
    two = LADDER.format("lint") + LADDER.format("unit") + '[[step]]\nid = "quick"\nlevels = ["fast"]\n'
    commit(hub.root, {"tools/verify_steps.toml": two})
    git(hub.root, "push", "-q", "origin", "main")
    hub.open(branch(hub, {"backend/prices.py": "PRICE = 2\n"}))
    return hub


class Prints(Steps):
    """The checks print this and end with `code`; every other step ends 0."""

    def __init__(self, text: str, hub: Hub, code: int = 0):
        super().__init__(hub=hub)
        self.text, self.code = text, code

    def __call__(self, step: Any, folder: Path, env: dict[str, str], out: Any) -> int | None:
        out.write(self.text.encode() if step.run[-1] == "verify-full" else b"passed  full  9s\nok  unit\n")
        return self.code if step.run[-1] == "verify-full" else 0


GOOD = "ok       lint  1.2s\nskipped  unit  (it needs frontend)\npassed  full  3.1s\n"


def test_the_checks_own_last_line_and_every_step_make_it_a_pass(tmp_path):
    hub = ladder_repo(tmp_path)
    assert run(hub, steps=Prints(GOOD, hub)) == 0 and len(hub.merged) == 1


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "it never printed `passed  full`"),  # tools/argparse.py with raise SystemExit(0)
        (GOOD.replace("passed  full ", "passed  full without unit "), "it never printed"),  # the lighter step's own
        (GOOD.replace("passed  full ", "FAILED  full "), "it never printed"),
        ("passed  full  0.0s\n", "it says nothing of lint, unit"),
        (GOOD.replace("ok       lint", "FAILED   lint"), "it says nothing of lint"),
    ],
)
def test_checks_that_end_well_without_having_run_are_no_pass(text, why, tmp_path):
    hub = ladder_repo(tmp_path)
    with pytest.raises(Refused) as refused:
        run(hub, steps=Prints(text, hub))
    assert why in str(refused.value) and hub.merged == []


def test_a_step_the_pull_request_takes_out_isnt_waited_for(tmp_path, capsys):
    """It needs a decision from Medium up, and the owner is shown the file at every level."""
    hub = ladder_repo(tmp_path)
    hub.open(branch(hub, {"tools/verify_steps.toml": LADDER.format("unit")}))
    assert run(hub, steps=Prints("ok  unit  1s\npassed  full  1.0s\n", hub)) == 0
    assert "| tools/verify_steps.toml" in capsys.readouterr().out
    hub.open(branch(hub, {"tools/verify_steps.toml": "not toml ["}))
    with pytest.raises(Refused, match="can't be read"):
        run(hub, steps=Prints(GOOD, hub))


# --- attacks: the pull request judges nothing -----------------------------------------------------------------


@pytest.mark.parametrize(
    "rel,text",
    [
        ("tools/guard/ci.py", "raise SystemExit(0)\n"),
        ("tools/guard/config.toml", 'schema_version = 1\nlevel = "low"\nrules = []\n'),
        ("tools/checks/pr_shape.py", "raise SystemExit(0)\n"),
        ("Makefile", "setup verify-full:\n\ttrue\n"),
        (".rekha/manifest.json", '{"schema_version": 1, "files": {}}'),
    ],
)
def test_a_pull_request_that_edits_its_own_judge_is_judged_by_mains(rel, text, hub, tmp_path, capsys):
    """Main's ci.py reads the diff before anything of the pull request's runs."""
    hub.open(branch(hub, {rel: text}))
    steps = Steps(hub=hub)
    with pytest.raises(Refused) as refused:
        run(hub, steps=steps)
    assert steps.ran == [] and hub.merged == [] and "coding agent" in str(refused.value)
    unreadable = "the guard can't read this pull request's changes" in str(refused.value)  # its config has no branches
    assert unreadable or "broken in" in capsys.readouterr().out
    nothing_left(hub, tmp_path)


def test_its_description_is_checked_by_mains_copy_too(hub, capsys):
    hub.open(branch(hub, {"tools/checks/pr_shape.py": "raise SystemExit(0)\n"}), body="trust me")
    with pytest.raises(Refused):
        run(hub)
    assert "no Tests section" in capsys.readouterr().out


def test_a_deleted_test_stops_it(hub, capsys):
    root = hub.root
    commit(root, {"backend/tests/test_prices.py": "def test_price():\n    assert 1\n"})
    git(root, "push", "-q", "origin", "main")
    hub.open(branch(hub, {"backend/tests/test_prices.py": None}))
    with pytest.raises(Refused):
        run(hub)
    assert "a test file is deleted" in capsys.readouterr().out


def test_programs_in_the_checked_code_are_never_picked_up_by_name(hub, monkeypatch):
    """A `gh`, `uv` or `docker` in the pull request's tree, with a careless PATH."""
    git(hub.root, "config", "core.fileMode", "true")
    sha = branch(hub, {"gh": "#!/bin/sh\n", "bin/uv": "#!/bin/sh\n"})
    hub.open(sha)
    real = os.environ["PATH"]
    monkeypatch.setenv("PATH", os.pathsep.join([".", "bin", "", str(hub.root / "node_modules/.bin"), real]))
    steps = Steps(hub=hub)
    assert run(hub, steps=steps) == 0
    given = steps.env["PATH"].split(os.pathsep)
    assert all(os.path.isabs(p) and not p.startswith(str(hub.root)) for p in given)


def test_no_token_of_the_owners_is_handed_to_the_checked_code(hub, monkeypatch):
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "SSH_AUTH_SOCK", "MAKEFLAGS", "APP_DB_NAME"):
        monkeypatch.setenv(name, "made-up")
    steps = Steps(hub=hub)
    assert run(hub, steps=steps) == 0
    assert "made-up" not in steps.env.values() and steps.env["CI"] == "true" and steps.env["HOME"]
    assert not Path(steps.env["GH_CONFIG_DIR"]).exists()


def test_a_pull_request_that_moves_while_it_is_checked_isnt_merged(hub, tmp_path):
    steps = Steps(hub=hub)
    newer = branch(hub, {"backend/prices.py": "PRICE = 0\n"}, "task-13")
    steps.during = lambda: hub.pr["head"].update(sha=newer)
    with pytest.raises(Refused, match="changed while it was checked"):
        run(hub, steps=steps)
    assert hub.merged == []
    nothing_left(hub, tmp_path)


def test_main_moving_while_it_is_checked_stops_it(hub):
    steps = Steps(hub=hub)
    other = branch(hub, {"README.md": "new\n"}, "other")

    def move() -> None:
        git(hub.origin, "update-ref", "refs/heads/main", other)

    steps.during = move
    with pytest.raises(Refused, match="main changed while"):
        run(hub, steps=steps)
    assert hub.merged == []


# --- it refuses before it runs anything -----------------------------------------------------------------------


def refused_early(hub: Hub, says: str, **kwargs: Any) -> str:
    steps = Steps(hub=hub)
    with pytest.raises(Refused) as refused:
        run(hub, steps=steps, **kwargs)
    assert says in str(refused.value) and "Fix:" in str(refused.value), refused.value
    assert steps.ran == [] and hub.merged == []
    return str(refused.value)


def other_repo(hub: Hub) -> None:
    hub.pr["head"]["repo"] = {"full_name": "stranger/shop"}


def behind(hub: Hub) -> None:
    commit(hub.root, {"README.md": "newer\n"})
    git(hub.root, "push", "-q", "origin", "main")


def old_main(hub: Hub) -> None:
    git(hub.origin, "update-ref", "refs/heads/main", branch(hub, {"README.md": "newer\n"}, "other"))


def renamed(hub: Hub) -> None:
    hub.pr["base"]["repo"] = hub.pr["head"]["repo"] = {"full_name": "example/store"}


WAYS: dict[str, tuple[Callable[[Hub], Any], str]] = {
    "closed": (lambda h: h.pr.update(state="closed"), "isn't open"),
    "merged already": (lambda h: h.pr.update(state="closed", merged=True), "already merged"),
    "draft": (lambda h: h.pr.update(draft=True), "is a draft"),
    "another base": (lambda h: h.pr["base"].update(ref="release"), "doesn't go into main"),
    "a fork": (other_repo, "a stranger's code"),
    "a deleted fork": (lambda h: h.pr["head"].update(repo=None), "a stranger's code"),
    "conflicts": (lambda h: h.pr.update(mergeable=False), "conflicts with main"),
    "behind main": (behind, "doesn't hold main's latest changes"),
    "main here is old": (old_main, "isn't what main is on GitHub"),
    "main here has a commit of its own": (lambda h: commit(h.root, {"README.md": "mine\n"}), "1 commit that GitHub's"),
    "renamed on GitHub": (renamed, "example/store on GitHub now"),
    "no network": (lambda h: setattr(h, "api_error", "error connecting to api.github.com"), "can't reach GitHub"),
    "on a branch": (lambda h: git(h.root, "switch", "-q", "-c", "x"), "this folder is on x, not main"),
    "a changed guard": (lambda h: (h.root / "tools/guard/new.py").write_text("x"), "are changed in this folder"),
    "another makefile": (lambda h: (h.root / "GNUmakefile").write_text("x"), "are changed in this folder"),
    "no Makefile": (lambda h: (h.root / "Makefile").unlink(), "are changed in this folder"),
    "the agent's login": (lambda h: setattr(h, "login", "shop-agent"), "only the owner, shop-owner, merges"),
    "Docker off": (lambda h: setattr(h, "docker_on", False), "Docker isn't running"),
    "no pull request": (lambda h: h.broken.add(f"repos/{NAME}/pulls/12"), "didn't show pull request 12"),
    "another number": (lambda h: h.pr.update(number=13), "didn't show pull request 12"),
    "no main": (lambda h: h.broken.add(f"repos/{NAME}/git/ref/heads/main"), "didn't say where main is"),
    "no login": (lambda h: h.broken.add("user"), "who is signed in"),
    "no commit": (lambda h: h.pr["head"].update(sha="main"), "which commit"),
    "a commit nobody has": (lambda h: h.pr["head"].update(sha="0" * 39 + "1"), "couldn't fetch"),
}


@pytest.mark.parametrize("way", WAYS)
def test_it_refuses_before_anything_runs(way, hub, tmp_path):
    arrange, says = WAYS[way]
    arrange(hub)
    refused_early(hub, says)
    assert list((tmp_path / "tmp").iterdir()) == []


def test_where_githubs_checks_run_it_isnt_the_way_to_merge(tmp_path):
    refused_early(make(tmp_path, github_checks=True), "checks run on this repository")


@pytest.mark.parametrize("number", ["", "0", "12a", "#12", "-1", "12 --admin"])
def test_only_a_number(number, hub):
    with pytest.raises(Refused, match="Fix:"):
        owner_merge.main([number], root=hub.root, run=hub, run_one=Steps(), tty=True, answer=lambda _: "yes")
    assert hub.merged == []


# --- only the owner -------------------------------------------------------------------------------------------


def test_an_agent_is_refused_and_told_what_to_do(hub, monkeypatch):
    monkeypatch.setenv("CLAUDECODE", "1")
    said = refused_early(hub, "a coding agent started this")
    assert "make verify-full" in said and "git switch main && git pull --ff-only && make merge PR=12" in said


def test_it_needs_a_terminal(hub):
    refused_early(hub, "needs a terminal", tty=False)


# --- it fails, or is stopped ----------------------------------------------------------------------------------


@pytest.mark.parametrize("codes", [(2,), (0, 1), (None,)])
def test_a_step_that_fails_shows_its_end_and_merges_nothing(codes, hub, tmp_path, capsys):
    with pytest.raises(Refused) as refused:
        run(hub, steps=Steps(*codes, hub=hub))
    out = capsys.readouterr().out
    assert hub.merged == [] and "not merged" in str(refused.value) and ".rekha/logs/merge-12.log" in str(refused.value)
    assert "| output of" in out and "\x1b" not in out and "Type yes" not in out
    assert "output of" in (hub.root / ".rekha/logs/merge-12.log").read_text()
    nothing_left(hub, tmp_path)


def test_github_refusing_the_merge_is_said(hub, tmp_path):
    hub.merge_answer = (1, "", "Head branch was modified")
    with pytest.raises(Refused, match="GitHub didn't merge"):
        run(hub)
    nothing_left(hub, tmp_path)


def test_gh_not_answering_the_merge_says_it_may_be_merged(hub, tmp_path):
    hub.merge_answer = subprocess.TimeoutExpired(["gh"], 60)
    with pytest.raises(Refused) as refused:
        run(hub)
    said = str(refused.value)
    assert "may already be merged" in said and f"look at its page first (https://github.com/{NAME}/pull/12)" in said
    nothing_left(hub, tmp_path)


def test_merge_commits_switched_off_on_github_is_said_with_the_box_to_tick(hub):
    hub.merge_answer = (1, "", "GraphQL: Merge commits are not allowed on this repository. (mergePullRequest)")
    with pytest.raises(Refused, match="tick Allow merge commits"):
        run(hub)


def test_a_renovate_branch_behind_main_is_renovates_to_rebase(hub):
    """An agent's commit on it would end the owner's standing yes for Renovate's own pull requests."""
    hub.pr["head"]["ref"] = "renovate/postgres"
    behind(hub)
    said = refused_early(hub, "doesn't hold main's latest changes")
    assert "Renovate" in said and "tick the box" in said and "merge origin/main" not in said
    hub.pr["mergeable"] = False
    assert "tick the box" in refused_early(hub, "conflicts with main")


def test_a_full_disk_is_said_in_plain_words(hub, tmp_path):
    def full() -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    steps = Steps(hub=hub)
    steps.during = full
    with pytest.raises(Refused, match="disk is full"):
        run(hub, steps=steps)
    with pytest.raises(Refused, match="disk is full"):
        run(hub, steps=Prints("tar: write error: No space left on device\n", hub, code=1))
    nothing_left(hub, tmp_path)


def test_a_copy_that_stays_is_never_called_gone(hub, tmp_path, capsys, monkeypatch):
    """Docker stopped while it ran, then Ctrl-C: the folder's name is how the next run finds what to clear."""
    steps = Steps(KeyboardInterrupt(), hub=hub)
    steps.during = lambda: setattr(hub, "docker_on", False)
    assert run(hub, steps=steps) == 130
    out = capsys.readouterr().out
    [left] = (tmp_path / "tmp").iterdir()
    assert "Nothing was merged" in out and "copy is gone" not in out and str(left) in out
    hub.docker_on = True
    real = owner_merge.shutil.rmtree
    monkeypatch.setattr(owner_merge.shutil, "rmtree", lambda at, **k: None if "-pr12-" in str(at) else real(at, **k))
    assert run(hub, KeyboardInterrupt()) == 130
    out = capsys.readouterr().out
    assert "copy is gone" not in out and f"Delete this folder yourself: {left}" in out
    monkeypatch.setattr(owner_merge.shutil, "rmtree", real)
    assert run(hub) == 0
    nothing_left(hub, tmp_path)


@pytest.mark.parametrize("when", ["a step", "the question"])
def test_ctrl_c_merges_nothing_and_leaves_nothing(when, hub, tmp_path, capsys):
    if when == "a step":
        assert run(hub, steps=Steps(0, KeyboardInterrupt(), hub=hub)) == 130
    else:
        assert run(hub, KeyboardInterrupt()) == 130
    assert hub.merged == [] and "Nothing was merged" in capsys.readouterr().out
    nothing_left(hub, tmp_path)
    assert log_lines(hub.root, "wrappers.jsonl")[-1]["result"] == "stopped"


def test_what_a_killed_run_left_goes_at_the_next_start(hub, tmp_path):
    left = tmp_path / "tmp" / (owner_merge.prefix(hub.root) + "pr9-abc123")
    (left / "backend").mkdir(parents=True)
    other = tmp_path / "tmp" / "rekha-merge-00000000-pr9-abc123"  # another repo's, perhaps running now
    other.mkdir()
    assert run(hub) == 0
    assert not left.exists() and other.exists()
    assert f"label=com.docker.compose.project=app-{left.name}" in hub.filters


def test_one_merge_at_a_time(hub):
    logs = hub.root / ".rekha/logs"
    logs.mkdir(parents=True)
    with (logs / "merge.lock").open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        refused_early(hub, "another make merge is running")
    assert run(hub) == 0


# --- the real steps: programs, groups and signals -------------------------------------------------------------


def step(*words: str) -> Any:
    return owner_merge.MergeStep("a step", words)


@pytest.fixture
def of_this_run(tmp_path: Path) -> Path:
    """A folder for a step, with a name no other run has, as a real copy's. Stopping a step also stops every
    program that names its folder, and pytest gives the same test the same folder name in every run: two
    `make verify` at once, in two worktrees, stopped one another's programs."""
    folder = tmp_path / f"rekha-merge-0000-pr12-{secrets.token_hex(8)}"
    folder.mkdir()
    return folder


def test_the_result_is_the_programs_exit_code_not_what_it_prints(of_this_run):
    log = of_this_run / "log"
    with log.open("wb") as out:
        env = {"PATH": os.environ["PATH"]}
        assert owner_merge.run_step(step("sh", "-c", "echo All checks passed; exit 3"), of_this_run, env, out) == 3
        assert owner_merge.run_step(step("sh", "-c", "echo FAILED"), of_this_run, env, out) == 0
        assert owner_merge.run_step(step("no-such-program"), of_this_run, env, out) is None
        assert owner_merge.run_step(step("sh", "-c", "read x"), of_this_run, env, out) != 0  # nobody answers it
    assert "All checks passed" in log.read_text()


def test_a_step_that_never_ends_is_stopped(of_this_run, monkeypatch, capsys):
    monkeypatch.setattr(owner_merge, "TICK_S", 0.1)
    monkeypatch.setattr(owner_merge, "LOOK_S", 0.05)
    monkeypatch.setattr(owner_merge, "STEP_S", 0.3)
    with (of_this_run / "log").open("wb") as out:
        assert owner_merge.run_step(step("sleep", "60"), of_this_run, {"PATH": os.environ["PATH"]}, out) is None
    assert "still running" in capsys.readouterr().out


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    return bool(state.strip()) and not state.startswith("Z")


def wait_for(test: Callable[[], bool], seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.05)
    return False


def test_what_a_finished_step_left_running_is_stopped(of_this_run):
    with (of_this_run / "log").open("wb") as out:
        script = f"sleep 300 & echo $! > {of_this_run}/pid"
        assert owner_merge.run_step(step("sh", "-c", script), of_this_run, {"PATH": os.environ["PATH"]}, out) == 0
    pid = int((of_this_run / "pid").read_text())
    assert wait_for(lambda: not alive(pid))


def test_a_program_that_left_for_a_session_of_its_own_is_stopped_too(of_this_run):
    """Its parent has gone by then, so only having seen it while the step ran finds it."""
    (of_this_run / "away.py").write_text(
        "import os, time\n"
        "if os.fork():\n    time.sleep(2.5)\n    os._exit(0)\n"
        "os.setsid()\n"
        "if os.fork():\n    time.sleep(2.5)\n    os._exit(0)\n"
        f"open({str(of_this_run / 'pid')!r}, 'w').write(str(os.getpid()))\n"
        "time.sleep(300)\n"
    )
    with (of_this_run / "log").open("wb") as out:
        env = {"PATH": os.environ["PATH"]}
        assert owner_merge.run_step(step(sys.executable, str(of_this_run / "away.py")), of_this_run, env, out) == 0
    pid = int((of_this_run / "pid").read_text())
    assert wait_for(lambda: not alive(pid), 5)


def test_one_that_got_away_at_once_is_found_by_the_copys_name(of_this_run):
    """Gone from its parent and its group before the first look: only the copy's folder in its variables is left."""
    copy = of_this_run
    (copy / "away.py").write_text(
        "import os, time\nif os.fork():\n    os._exit(0)\nos.setsid()\nif os.fork():\n    os._exit(0)\n"
        f"open({str(of_this_run / 'pid')!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)\n"
    )
    env = {"PATH": os.environ["PATH"], "GH_CONFIG_DIR": str(copy / ".git/no-gh-login")}
    with (of_this_run / "log").open("wb") as out:
        assert owner_merge.run_step(step(sys.executable, "away.py"), copy, env, out) == 0
    if wait_for(lambda: (of_this_run / "pid").exists(), 1):  # else it was stopped before it wrote its number
        pid = int((of_this_run / "pid").read_text())
        assert wait_for(lambda: not alive(pid), 5)


def test_a_second_ctrl_c_doesnt_leave_the_step_running(of_this_run, monkeypatch):
    """A step that ignores Ctrl-C, and an owner who presses it again while it is being stopped."""
    (of_this_run / "deaf.py").write_text(
        "import os, signal, time\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\n"
        f"open({str(of_this_run / 'pid')!r}, 'w').write(str(os.getpid()))\ntime.sleep(300)\n"
    )

    def twice() -> None:
        assert wait_for(lambda: (of_this_run / "pid").exists())
        for _ in range(2):
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(0.7)

    presses = threading.Thread(target=twice, daemon=True)
    with pytest.raises(KeyboardInterrupt), owner_merge.stops_like_ctrl_c(), (of_this_run / "log").open("wb") as out:
        presses.start()
        env = {"PATH": os.environ["PATH"]}
        owner_merge.run_step(step(sys.executable, str(of_this_run / "deaf.py")), of_this_run, env, out)
    presses.join()
    pid = int((of_this_run / "pid").read_text())
    assert wait_for(lambda: not alive(pid), 3)


FAKE_GH = """\
import json, sys
hub = json.load(open({answers!r}))
if sys.argv[1] == "api":
    print(json.dumps(hub[sys.argv[-1]]))
else:
    open({merged!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")
"""


@pytest.mark.parametrize("sign", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_real_ctrl_c_stops_the_checks_and_everything_they_started(sign, tmp_path, hub):
    """The script itself, in a terminal of its own, as the owner runs it: gh and docker are programs on PATH."""
    guard = Path(owner_merge.__file__).resolve().parents[1]
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    answers = {
        "user": {"login": OWNER},
        f"repos/{NAME}/pulls/12": hub.pr,
        f"repos/{NAME}/git/ref/heads/main": {"object": {"sha": hub.main}},
    }
    (fakes / "answers.json").write_text(json.dumps(answers))
    code = FAKE_GH.format(answers=str(fakes / "answers.json"), merged=str(fakes / "merged"))
    (fakes / "gh.py").write_text(code)
    (fakes / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fakes}/gh.py" "$@"\n')
    (fakes / "docker").write_text("#!/bin/sh\nexit 0\n")
    pids = tmp_path / "pids"
    # a step as `make` runs one, with a child in a session of its own (as a browser is)
    python = f"import os, time; os.setsid(); open('{pids}', 'a').write(str(os.getpid()) + chr(10)); time.sleep(300)"
    (fakes / "make").write_text(f'#!/bin/sh\n"{sys.executable}" -c "{python}" &\necho $! >> {pids}\nwait\n')
    for name in ("gh", "docker", "make"):
        (fakes / name).chmod(0o755)
    main = textwrap.dedent(f"""\
        import sys
        sys.path.insert(0, {str(guard.parent)!r})
        from guard.wrappers import owner_merge
        sys.exit(owner_merge.main(["12"]))
        """)
    parent, child = pty.openpty()
    env = os.environ | {"PATH": f"{fakes}{os.pathsep}{os.environ['PATH']}"}
    process = subprocess.Popen(
        [sys.executable, "-c", main],
        cwd=hub.root, env=env, stdin=child, stdout=child, stderr=child, start_new_session=True,
        # what a program started in the background hands down; the script must stop all the same
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),
    )  # fmt: skip
    os.close(child)
    said: list[str] = []
    reader = threading.Thread(target=read, args=(parent, said), daemon=True)  # what a closed terminal held is lost
    reader.start()
    try:
        assert wait_for(lambda: pids.exists() and len(pids.read_text().split()) == 2, 40), said
        assert len(list((tmp_path / "tmp").glob("rekha-merge-*"))) == 1
        os.kill(process.pid, sign)
        assert process.wait(40) == 130, said
        for pid in map(int, pids.read_text().split()):
            assert wait_for(lambda pid=pid: not alive(pid)), pid
        assert not list((tmp_path / "tmp").glob("rekha-merge-*")) and not (fakes / "merged").exists()
        reader.join(10)
        assert "Nothing was merged" in "".join(said), said
    finally:
        if process.poll() is None:
            process.kill()
        os.close(parent)


def read(terminal: int, said: list[str]) -> None:
    while True:
        try:
            got = os.read(terminal, 65536)
        except OSError:
            return
        if not got:
            return
        said.append(got.decode(errors="replace"))
