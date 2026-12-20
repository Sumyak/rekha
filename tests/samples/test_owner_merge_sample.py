"""`make merge PR=<n>` end to end (R086): a repo where GitHub's checks don't run is rendered and set up, and the
owner's one command runs for real: the guard, `make setup`, every check, the typed yes. A bare folder stands in
for GitHub and a small program for `gh`; no GitHub repository is read or changed. Needs Docker, the network (the
packages and the audit of them) and about half an hour.

The command refuses anything a coding agent started, and whoever runs this test may be one. So this sample's main
holds one changed line, in the fake repository only: `tools/db_reset.py` there knows no agent by its program's
name. The refusal itself is tested first, with that line as it ships. At the end the owner changes their mind and
lets agents merge (C2), the line is back as it ships, and an agent merges two pull requests with no terminal."""

from __future__ import annotations

import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rekha.render import render
from tests.helpers import load
from tests.samples.run_sample import Sample, run_sample

NAME = "example/shop"
OWNER = "shop-owner"
PROGRAMS = re.compile(r"^AGENT_PROGRAM = .*$", re.MULTILINE)
PROJECT = "com.docker.compose.project"
QUESTION = "(anything else stops): "
GIVE_UP_S = 2400
# The pull requests here are broken on purpose, so this repo's own commit hooks don't run on them.
NO_HOOKS = ("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null")
BODY = """\
## Decision

{decision}

## What changed

The bakery's notes say when the shop opens.

## Tests

`make verify-full` passed: every check and test.

## Checked as a user

Nothing a person sees changes.

## Reviews

spec-reviewer: no findings.

## Defaulted

None

## Picks made for you

None
"""
GH = """\
import json, pathlib, subprocess, sys
hub = pathlib.Path({hub!r})
def git(*args):
    argv = ["git", "-C", str(hub / "origin.git"), *args]
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout.strip()
args = sys.argv[1:]
with open(hub / "calls", "a") as f:
    f.write(json.dumps(args) + "\\n")
repo = {{"full_name": {name!r}}}
if args[:3] == ["api", "--hostname", "github.com"]:
    asked = args[3]
    if asked == "user":
        print(json.dumps({{"login": {owner!r}}}))
    elif asked == "repos/{name}/git/ref/heads/main":
        print(json.dumps({{"object": {{"sha": git("rev-parse", "refs/heads/main")}}}}))
    elif asked.startswith("repos/{name}/pulls/"):
        number = asked.rsplit("/", 1)[1]
        pr = json.loads((hub / (number + ".json")).read_text())
        pr["head"] = {{"ref": pr.pop("branch"), "sha": git("rev-parse", "refs/pull/" + number + "/head"), "repo": repo}}
        print(json.dumps(pr | {{"base": {{"ref": "main", "repo": repo}}}}))
    else:
        sys.exit("HTTP 404: " + asked)
elif args[:2] == ["pr", "merge"] and "--match-head-commit" in args:
    head = args[args.index("--match-head-commit") + 1]
    if head != git("rev-parse", "refs/pull/" + args[2] + "/head"):
        sys.exit("head commit is not the one that was asked for")
    main = git("rev-parse", "refs/heads/main")
    new = git("commit-tree", head + "^{{tree}}", "-p", main, "-p", head, "-m", "Merge pull request #" + args[2])
    git("update-ref", "refs/heads/main", new, main)
else:
    sys.exit("this gh knows nothing of: " + " ".join(args))
"""


class Shop:
    """The sample as the owner has it: the repo on main, GitHub (a folder), and a terminal."""

    def __init__(self, sample: Sample):
        self.sample, self.repo = sample, sample.repo
        self.hub = sample.work / "hub"
        self.tmp = sample.work / "tmp"
        self.bin = sample.work / "bin"
        for folder in (self.hub, self.tmp, self.bin):
            folder.mkdir()
        (self.hub / "gh.py").write_text(GH.format(hub=str(self.hub), name=NAME, owner=OWNER))
        (self.bin / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.hub}/gh.py" "$@"\n')
        (self.bin / "gh").chmod(0o755)
        self.path = os.pathsep.join([str(self.bin), *self.without_gh(os.environ["PATH"])])

    def without_gh(self, path: str) -> list[str]:
        """PATH where no real gh is: a folder that holds one is replaced by links to everything else in it."""
        folders = []
        for n, folder in enumerate(filter(os.path.isabs, path.split(os.pathsep))):
            if (Path(folder) / "gh").exists():
                links = self.sample.work / f"bin-{n}"
                links.mkdir()
                for program in Path(folder).iterdir():
                    if program.name != "gh":
                        (links / program.name).symlink_to(program)
                folder = str(links)
            folders.append(folder)
        return folders

    def git(self, *args: str, at: Path | None = None) -> str:
        argv = ["git", "-C", str(at or self.repo), *NO_HOOKS, *args]
        return subprocess.run(argv, check=True, capture_output=True, text=True, env=self.sample.env).stdout.strip()

    def tool(self, *args: str) -> None:
        done = subprocess.run([sys.executable, *args], cwd=self.repo, capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stdout + done.stderr

    def main(self) -> str:
        return self.git("rev-parse", "refs/heads/main", at=self.hub / "origin.git")

    def main_holds(self, sha: str) -> bool:
        """GitHub's main is now a merge of this commit."""
        return self.git("rev-parse", "refs/heads/main^2", at=self.hub / "origin.git") == sha

    def open(self, number: int, title: str, decision: str = "No decision: agent defaults only.") -> str:
        """The changes in the folder, as a pull request from a branch of their own; the folder is on main again."""
        self.git("switch", "-q", "-c", f"task-{number}")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", title)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/task-{number}", f"HEAD:refs/pull/{number}/head")
        sha = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        pr = {
            "number": number,
            "state": "open",
            "draft": False,
            "merged": False,
            "mergeable": True,
            "title": title,
            "body": BODY.format(decision=decision),
            "user": {"login": OWNER},
            "branch": f"task-{number}",
        }
        (self.hub / f"{number}.json").write_text(json.dumps(pr))
        return sha

    def ours(self) -> list[str]:
        """Docker's containers, networks and volumes of any throwaway copy in this sample's temp folder."""
        found = []
        for kind in (["ps", "--all"], ["network", "ls"], ["volume", "ls"]):
            shown = subprocess.run(
                ["docker", *kind, "--format", f'{{{{.Label "{PROJECT}"}}}}'],
                capture_output=True, text=True, check=True,
            ).stdout  # fmt: skip
            found += [line for line in shown.split() if line in self.projects]
        return found

    projects: frozenset[str] = frozenset()

    def agent_merges(self, *words: str) -> tuple[int, str]:
        """`make merge …` as an agent's background command runs it: no terminal, and nobody to answer."""
        env = {**self.sample.env, "PATH": self.path, "TMPDIR": str(self.tmp), "CLAUDECODE": "1"}
        done = subprocess.run(
            ["make", "merge", *words], cwd=self.repo, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, timeout=GIVE_UP_S, check=False,
        )  # fmt: skip
        self.sample.log.write(
            f"\n$ make merge {' '.join(words)}  (an agent's, exit {done.returncode})\n{done.stdout}\n"
        )
        self.sample.log.flush()
        assert list(self.tmp.glob("rekha-merge-*")) == [] and self.ours() == [], done.stdout
        assert self.git("branch", "--show-current") == "main" and self.git("status", "--porcelain") == ""
        return done.returncode, done.stdout

    def merge(self, number: int, *, says: str = "yes", stop_when_docker_runs: bool = False, **env: str):
        """`make merge PR=<n>` in a terminal of its own, as the owner types it. Returns its exit code and screen."""
        tell = {"PATH": self.path, "TMPDIR": str(self.tmp), **env}
        full = {k: v for k, v in self.sample.env.items() if k not in AGENTS} | tell
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.chdir(self.repo)
                os.execvpe("make", ["make", "merge", f"PR={number}"], full)
            finally:
                os._exit(127)
        screen, began, answered, stopped = "", time.monotonic(), False, False
        try:
            while True:
                if select.select([terminal], [], [], 1)[0]:
                    try:
                        got = os.read(terminal, 65536)
                    except OSError:  # Linux: the other end closed
                        got = b""
                    if not got:
                        break
                    screen += got.decode(errors="replace")
                self.projects |= {copy_project(self.repo, p.name) for p in self.tmp.glob("rekha-merge-*-pr*")}
                if not answered and screen.endswith(QUESTION):
                    answered = True
                    os.write(terminal, f"{says}\n".encode())
                if stop_when_docker_runs and not stopped and self.ours():
                    stopped = True
                    os.write(terminal, b"\x03")  # Ctrl-C, as the terminal sends it
                assert time.monotonic() - began < GIVE_UP_S, screen
        except BaseException:
            os.kill(pid, signal.SIGTERM)
            raise
        finally:
            code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            os.close(terminal)
            self.sample.log.write(f"\n$ make merge PR={number}  (exit {code})\n{screen}\n")
            self.sample.log.flush()
        assert list(self.tmp.glob("rekha-merge-*")) == [] and self.ours() == [], screen
        assert self.git("branch", "--show-current") == "main" and self.git("status", "--porcelain") == ""
        return code, screen.replace("\r\n", "\n")


AGENTS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "AI_AGENT", "REKHA_AGENT_LOGIN", "CODEX_SANDBOX", "CURSOR_AGENT")


def copy_project(repo: Path, folder: str) -> str:
    """The Docker project the copy in this folder uses, as its own Makefile works it out."""
    code = "import sys; sys.path.insert(0, 'tools'); import worktree_env as w\n"
    code += f"print(w.derive({folder!r}).compose_project)"
    return subprocess.run(
        [sys.executable, "-c", code], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()


def ran(repo: Path, number: int) -> set[str]:
    """The steps of the ladder that passed in the last `make merge` of this pull request."""
    text = (repo / f".rekha/logs/merge-{number}.log").read_text()
    return set(re.findall(r"^ok +(\S+)", text, re.MULTILINE))


def decided(shop: Shop, name: str, words: str, changed: str) -> str:
    """A decision with the owner's words in it, in the folder; its number."""
    shop.tool("tools/decision.py", "new", name, "--modules", "repo")
    decision = next((shop.repo / "docs" / "decisions").glob(f"*-{name}.md"))
    asked = decision.read_text().replace("- The owner's words: ", f'- The owner\'s words: "{words}"')
    decision.write_text(asked.replace("- What changed: ", f"- What changed: {changed}"))
    return decision.name[:4]


def step_merge(sample: Sample) -> int:
    shop = Shop(sample)
    repo = shop.repo
    origin = shop.hub / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    shop.git("remote", "add", "origin", str(origin))
    shop.git("add", "-A")
    shop.git("commit", "-q", "-m", "What make setup wrote: the lockfiles and the API client")
    shop.git("push", "-q", "origin", "main")

    # an agent, by what Claude Code puts in its commands' environment
    code, screen = shop.merge(1, CLAUDECODE="1")
    assert code != 0 and "only the owner merges here" in screen and "make verify-full" in screen, screen

    # the sample's one changed line (see the top of this file)
    reset = repo / "tools" / "db_reset.py"
    shipped = reset.read_text()
    changed, times = PROGRAMS.subn('AGENT_PROGRAM = re.compile(r"(?!)")', shipped)
    assert times == 1
    reset.write_text(changed)
    shop.git("commit", "-q", "-am", "The sample's stand-in for an owner's own terminal")
    shop.git("push", "-q", "origin", "main")

    readme = repo / "docs" / "product.md"
    text = readme.read_text()
    (repo / "Makefile").write_text((repo / "Makefile").read_text() + "\n# The shop opens at eight.\n")
    shop.open(12, "A note in the Makefile, and nobody was asked")
    broken = repo / "backend" / "opening.py"
    broken.write_text("import os\n\nOPENS_AT = 8\n")
    shop.open(13, "Opening hours, with a mistake in them")
    # a file that would end every check at once, with exit code 0, if a tool took it for Python's own
    number = decided(
        shop, "argument-reading", "yes, read them our way", "`tools/argparse.py`, how tools read arguments"
    )
    (repo / "tools" / "argparse.py").write_text("raise SystemExit(0)\n")
    shop.open(16, "Read the arguments our way", number)
    (repo / "Makefile").write_text((repo / "Makefile").read_text() + "\n# The shop opens at eight.\n")
    words = "yes, write down that we open at eight"
    number = decided(shop, "opening-hours", words, "`Makefile`, a note of when the shop opens")
    shop.tool("tools/guard/wrappers/accept_edit.py", "Makefile", "--decision", number)
    asked_for = shop.open(14, "Write down when the shop opens", number)
    readme.write_text(text + "\nThe shop opens at eight.\n")
    plain = shop.open(15, "Say when the shop opens")
    before = shop.main()

    # main's guard stops it before anything of the pull request's runs
    code, screen = shop.merge(12)
    assert code != 0 and "Makefile" in screen and "[2/" not in screen and "not merged" in screen, screen
    # a check that fails
    code, screen = shop.merge(13)
    assert code != 0 and "opening.py" in screen and "not merged" in screen and QUESTION not in screen, screen
    # the planted argparse.py stands in for nothing: the setup really runs, as far as its database
    code, screen = shop.merge(16, stop_when_docker_runs=True)
    assert code != 0 and "[2/" in screen and "passed in 0 s" not in screen and shop.projects, screen
    # Ctrl-C while its database runs
    code, screen = shop.merge(14, stop_when_docker_runs=True)
    assert code != 0 and "Nothing was merged. The throwaway copy is gone." in screen, screen
    assert shop.main() == before and shop.projects
    # everything passes, and the owner's yes covers a decision
    code, screen = shop.merge(14)
    assert code == 0 and "yes, write down that we open at eight" in screen and "| Makefile" in screen, screen
    merged = shop.git("rev-list", "--parents", "-n1", "refs/heads/main", at=origin).split()
    assert merged[1:] == [before, asked_for]
    # it changed the Makefile, so the guard's own tests ran too
    assert "10 to 20 minutes" in screen and "skipped" not in screen, screen
    assert "guard-tests" in ran(repo, 14), screen
    # the next one is behind main now; once it holds main it is merged too
    shop.git("pull", "-q", "--ff-only", "origin", "main")
    code, screen = shop.merge(15)
    assert code != 0 and "doesn't hold main's latest changes" in screen, screen
    shop.git("switch", "-q", "task-15")
    shop.git("merge", "-q", "--no-edit", "main")
    newer = shop.git("rev-parse", "HEAD")
    shop.git("push", "-q", "origin", "HEAD:refs/heads/task-15", "HEAD:refs/pull/15/head")
    shop.git("switch", "-q", "main")
    code, screen = shop.merge(15)
    assert code == 0 and "It adds" not in screen and "Merged pull request 15" in screen, screen
    # an ordinary change: every step but the guard's own tests, and the owner is told
    assert screen.count("the guard's own tests: skipped, this change doesn't touch the guard") == 2, screen
    assert ran(repo, 14) - ran(repo, 15) == {"guard-tests"} and "e2e" in ran(repo, 15)
    merged = shop.git("rev-list", "--parents", "-n1", "refs/heads/main", at=origin).split()
    assert merged[2] == newer != plain

    # the owner lets changes go in by themselves
    shop.git("pull", "-q", "--ff-only", "origin", "main")
    reset.write_text(shipped)
    profile = repo / ".rekha" / "profile.json"
    data = json.loads(profile.read_text())
    data["answers"]["C2"] = "agent"
    profile.write_text(json.dumps(data, indent=2) + "\n")
    render(profile, repo)
    rules = repo / "docs" / "rules.md"  # the team's own after init, so its entry for "Agents never merge" goes by hand
    entry = re.compile(r'<a name="r-merge"></a>\n.*?(?=<a name=|\n## |\Z)', re.DOTALL)
    rules.write_text(entry.sub("", rules.read_text()))
    shop.git("commit", "-q", "-am", "The owner lets agents merge")
    shop.git("push", "-q", "origin", "main")
    # an everyday change, a new module: checked as for the owner, and merged with no question
    shop.tool("tools/scaffold/new_module.py", "billing")
    made = shop.open(17, "A module for the bills")
    code, screen = shop.agent_merges("PR=17")
    assert code == 0 and "Merged pull request 17" in screen and "yes" not in screen, screen
    assert ran(repo, 17) == ran(repo, 15) and shop.main_holds(made), screen
    # a decision: it waits for the owner's yes in chat, before the long checks; the command it prints carries that yes
    shop.git("pull", "-q", "--ff-only", "origin", "main")
    number = decided(shop, "bills-monthly", "yes, every month", "bills go out every month")
    asked_for = shop.open(18, "Bills go out every month", number)
    before = shop.main()
    code, screen = shop.agent_merges("PR=18")
    assert code != 0 and "[2/" not in screen and shop.main() == before, screen
    [command] = set(re.findall(r"make merge (PR=18 DECISIONS=\S+ COMMIT=[0-9a-f]+)", screen))
    assert command == f"PR=18 DECISIONS={number} COMMIT={asked_for}"
    code, screen = shop.agent_merges(*command.split())
    assert code == 0 and "Merged pull request 18" in screen and shop.main_holds(asked_for), screen
    # the files that check the work are the owner's, whatever was said in chat
    shop.git("pull", "-q", "--ff-only", "origin", "main")
    (repo / "Makefile").write_text((repo / "Makefile").read_text() + "\n# The shop closes at six.\n")
    number = decided(shop, "closing-hours", "yes, at six", "`Makefile`, a note of when the shop closes")
    shop.tool("tools/guard/wrappers/accept_edit.py", "Makefile", "--decision", number)
    asked_for, before = shop.open(19, "Write down when the shop closes", number), shop.main()
    for words in (["PR=19"], ["PR=19", f"DECISIONS={number}", f"COMMIT={asked_for}"]):
        code, screen = shop.agent_merges(*words)
        assert code != 0 and "Pull request 19 needs you" in screen and shop.main() == before, screen
        assert "\ngit switch main && git pull --ff-only && make merge PR=19\n" in screen, screen
    return 0


@pytest.mark.sample
def test_the_owner_merges_from_their_own_terminal(tmp_path):
    data = load("mid-medium.json")
    data["identities"] = {
        "owner_github_login": OWNER,
        "owner_github_id": 4242,
        "repository": f"github.com/{NAME}",
        "github_checks": False,
    }
    profile = tmp_path / "owner-merge.json"
    profile.write_text(json.dumps(data))
    r = run_sample(profile, tmp_path / "work", steps=("render", "setup", "merge"), registry={"merge": step_merge})
    assert r.ok, f"{r.failed_step}: see {r.log_path}\n{r.detail}"
