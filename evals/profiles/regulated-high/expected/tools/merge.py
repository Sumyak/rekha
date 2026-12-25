#!/usr/bin/env python3
"""`make merge PR=12`: for a repository where GitHub's checks don't run (docs/facts.md). This computer checks the pull
request as main would be with it, in a throwaway copy, then merges it. Nothing merges when a check is red.

    make merge PR=12

`python3 tools/merge.py --protect` prints what to switch on in GitHub so that main takes only checked pull requests;
with `--apply` it switches it on. That is the owner's, and needs admin rights. Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKS = ("verify", "e2e")
STEPS = (  # what the pull request workflow runs, and the nightly tests
    ("make", "setup"),
    ("make", "verify-full"),
    ("uv", "run", "python", "-P", "tools/checks/dep_audit.py"),
)


def run(*args: str, cwd: Path = ROOT, stdin: str | None = None) -> str:
    done = subprocess.run(args, cwd=cwd, input=stdin, text=True, capture_output=True, check=False)
    if done.returncode:
        raise SystemExit(f"`{' '.join(args)}` failed:\n{done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def merge(number: str) -> int:
    if not number.isdigit():
        raise SystemExit("Give the pull request's number: make merge PR=12")
    pr = json.loads(run("gh", "pr", "view", number, "--json", "headRefOid,baseRefName,state,title"))
    if pr["state"] != "OPEN" or pr["baseRefName"] != "main":
        raise SystemExit(f"Pull request {number} isn't open into main, so there is nothing to merge.")
    head = pr["headRefOid"]
    run("git", "fetch", "-q", "origin", "main", f"pull/{number}/head")
    with tempfile.TemporaryDirectory(prefix="rekha-merge-") as tmp:
        copy = Path(tmp) / f"pr-{number}"
        run("git", "worktree", "add", "-q", "--detach", str(copy), "origin/main")
        try:
            who = ("-c", "user.name=make merge", "-c", "user.email=merge@localhost")
            run("git", *who, "merge", "-q", "--no-ff", "--no-edit", head, cwd=copy)
            for step in STEPS:
                print(f"{' '.join(step)} on {pr['title']} ({head[:7]})", flush=True)
                if subprocess.run(step, cwd=copy, check=False).returncode:
                    print(f"\nNot merged: `{' '.join(step)}` failed on pull request {number}.", file=sys.stderr)
                    return 1
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(copy)], cwd=ROOT, check=False)
    # GitHub refuses if the branch moved since these checks ran.
    run("gh", "pr", "merge", number, "--merge", "--match-head-commit", head)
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
    raise SystemExit(merge(given[0] if given else ""))
