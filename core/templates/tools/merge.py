#!/usr/bin/env python3
"""`make merge PR=12`: for a repository where GitHub's checks don't run (docs/facts.md). This computer checks the pull
request as main would be with it, in a throwaway copy, then merges it. Nothing merges when a check is red.

    make merge PR=12
    make check-pr PR=12     only the checks: an agent runs it where merging is the owner's

The copy is a clone in the computer's temporary folder, not a git worktree: `make setup` installs git hooks, and a
worktree would point the hooks of this folder at the copy. It has a database and ports of its own, and all of it goes
away at the end, after a failure and Ctrl-C too.

`python3 tools/merge.py --protect` prints what to switch on in GitHub so that main takes only checked pull requests;
with `--apply` it switches it on. That is the owner's, and needs admin rights. Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import ask_guard  # noqa: E402
import setup  # noqa: E402
import worktree_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ("verify", "e2e")
PULLS = "repos/{owner}/{repo}/pulls"  # `gh` fills in this repository's own
STEPS = (  # what the pull request workflow runs, and the nightly tests
    ("make", "setup"),
    ("make", "verify-full"),
    ("uv", "run", "python", "-P", "tools/checks/dep_audit.py"),
)
# This folder's own database and Docker project, which `make` hands to every recipe, what aims git, Django or Python at
# another place, and the owner's GitHub login: none of it is the copy's.
NOT_THE_COPYS = ("APP_", "COMPOSE_", "GIT_", "DJANGO_", "MAKE", "MFLAGS", "GH_", "GITHUB_")
NOR_THESE = {"DATABASE_URL", "ENVIRONMENT", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH"}
# The ports a copy uses, above its web port: the page, and the browser tests' two (tools/worktree_env.py).
ABOVE_WEB = (0, 1000, worktree_env.BROWSER_TESTS_PORT_OFFSET, worktree_env.BROWSER_TESTS_PORT_OFFSET + 1000)


def run(*args: str, cwd: Path = ROOT, stdin: str | None = None) -> str:
    done = subprocess.run(args, cwd=cwd, input=stdin, text=True, capture_output=True, check=False)
    if done.returncode:
        raise SystemExit(f"`{' '.join(args)}` failed:\n{done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def copys_env() -> dict[str, str]:
    kept = {k: v for k, v in os.environ.items() if not k.startswith(NOT_THE_COPYS) and k not in NOR_THESE}
    return kept | {"CI": "true"}  # locked installs only


def free_name(number: str) -> tuple[str, str]:
    """A folder name for the copy whose own ports nobody uses now, and its Docker project."""
    for _ in range(100):
        name = f"merge-{number}-{secrets.token_hex(3)}"
        own = worktree_env.derive(name)
        if not any(map(setup.port_in_use, (own.db_port, *(own.web_port + n for n in ABOVE_WEB)))):
            return name, own.compose_project
    raise SystemExit("No free ports for the copy's database. Fix: close other running apps, then run this again.")


def fill(copy: Path, main: str, head: str) -> None:
    """The copy: main as GitHub has it, which the checks compare with, and the pull request merged into it."""
    run("git", "clone", "-q", "--shared", "--no-checkout", "--no-tags", str(ROOT), str(copy))
    run("git", "update-ref", "refs/remotes/origin/main", main, cwd=copy)
    run("git", "checkout", "-q", "--detach", main, cwd=copy)
    who = ("-c", "user.name=make merge", "-c", "user.email=merge@localhost", "-c", "commit.gpgsign=false")
    run("git", *who, "merge", "-q", "--no-ff", "--no-edit", head, cwd=copy)


def take_away(copy: Path, project: str) -> None:
    """The copy's database, with its network and data. The name is new for each run, so it is nobody else's."""
    if not (copy / "docker-compose.yml").is_file():
        return
    argv = ("docker", "compose", "-p", project, "down", "--volumes", "--remove-orphans")
    try:
        done = subprocess.run(argv, cwd=copy, env=copys_env(), capture_output=True, timeout=120, check=False)
        left = done.returncode != 0
    except (OSError, subprocess.SubprocessError):
        left = True
    if left:
        print(f"The copy's database may still run. `{' '.join(argv[:-1])}` takes it out.", file=sys.stderr)


def check(copy: Path, what: str) -> tuple[str, ...] | None:
    """Every step in the copy. The one that failed, or None."""
    for step in STEPS:
        print(f"{' '.join(step)} on {what}", flush=True)
        if subprocess.run(step, cwd=copy, env=copys_env(), stdin=subprocess.DEVNULL, check=False).returncode:
            return step
    return None


def merge(number: str, *, only_check: bool = False) -> int:
    if not number.isdigit():
        raise SystemExit("Give the pull request's number: make merge PR=12")
    if not only_check and (why := ask_guard.refusal(f"make merge PR={number}")):
        raise SystemExit(why)
    # `gh api`, never `gh pr`: a cloud session lets only GitHub's REST calls through.
    pr = json.loads(run("gh", "api", f"{PULLS}/{number}"))
    if pr["state"] != "open" or pr["base"]["ref"] != "main":
        raise SystemExit(f"Pull request {number} isn't open into main, so there is nothing to merge.")
    head = pr["head"]["sha"]
    run("git", "fetch", "-q", "origin", "main", f"pull/{number}/head")
    main = run("git", "rev-parse", "refs/remotes/origin/main")
    name, project = free_name(number)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so a stop takes the copy away as Ctrl-C does
    with tempfile.TemporaryDirectory(prefix="rekha-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / name
        try:
            fill(copy, main, head)
            red = check(copy, f"{pr['title']} ({head[:7]})")
        finally:
            take_away(copy, project)
    if red:
        print(
            f"\n{'Not right' if only_check else 'Not merged'}: `{' '.join(red)}` failed on pull request {number}.",
            file=sys.stderr,
        )
        return 1
    if run("git", "ls-remote", "origin", "refs/heads/main").split()[0] != main:
        raise SystemExit("Not merged: main moved while the checks ran. Fix: run this again.")
    if only_check:
        print(f"Every check passed on pull request {number} at {head[:7]}, with main at {main[:7]}. Nothing is merged.")
        print("The owner merges it, on GitHub too, while both are still there.")
        return 0
    # GitHub refuses if the branch moved since these checks ran.
    run("gh", "api", "-X", "PUT", f"{PULLS}/{number}/merge", "-f", "merge_method=merge", "-f", f"sha={head}")
    print(f"Merged pull request {number}: every check passed on this computer.")
    return 0


def protect(apply: bool) -> int:
    """Main takes only pull requests whose checks passed, on the newest main, and never a force-push."""
    wanted = {
        "required_status_checks": {"strict": True, "contexts": list(CHECKS)},
        "enforce_admins": False,  # the owner can still merge when the checks themselves are broken
        "required_pull_request_reviews": {"required_approving_review_count": 0},
        "restrictions": None,
        "allow_force_pushes": False,
        "allow_deletions": False,
    }
    path = "repos/{owner}/{repo}/branches/main/protection"
    print(f"gh api -X PUT {path} with:\n{json.dumps(wanted, indent=2)}")
    if apply:
        run("gh", "api", "-X", "PUT", path, "--input", "-", stdin=json.dumps(wanted))
        print("Switched on.")
    return 0


if __name__ == "__main__":
    given = sys.argv[1:]
    if "--protect" in given:
        raise SystemExit(protect("--apply" in given))
    only_check = "--check" in given
    numbers = [a for a in given if a != "--check"]
    raise SystemExit(merge(numbers[0] if numbers else "", only_check=only_check))
