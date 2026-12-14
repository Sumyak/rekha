#!/usr/bin/env python3
"""Push the current task branch to origin: python tools/guard/wrappers/push.py [--branch B]

It never pushes a protected branch (main) and never forces: the push names the branch on both
sides (`refs/heads/B:refs/heads/B`, no `+`), takes no other options, and lets git's own hooks run.
A branch whose history was rewritten is refused by git; rebase on origin/main and push a new branch
instead. Every use is logged (section 07).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))

from guard.wrappers._common import Parser, Runner, Use, call, config, git, refuse  # noqa: E402

TIMEOUT_S = 900  # the pre-push hook runs the checks
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
FORCE = re.compile(r"^(-f|--force.*|--mirror|--delete|-d|--prune|--all|--tags|--no-verify|-n|--dry-run)$")
FIX_FORCE = (
    "push.py never forces or deletes. If the branch is behind or was rewritten, rebase it on origin/main "
    "(git fetch origin && git rebase origin/main), push it under a new branch name, and say so in the pull request"
)
FIX_BRANCH = "make a task branch (git switch -c <task-id>), commit there, then run push.py again"

SKIPS = {"SKIP": "", "HUSKY": "0", "HUSKY_SKIP_HOOKS": "", "LEFTHOOK": "0", "LEFTHOOK_EXCLUDE": ""}


def skipped_checks(env: Mapping[str, str]) -> str | None:
    """The variable that would make git's hooks skip a check, if any ("" in SKIPS: any value)."""
    for name, value in SKIPS.items():
        if env.get(name) and (not value or env[name] == value):
            return name
    # git settings handed in through the environment (git -c ..., GIT_CONFIG_KEY_n): only the credential
    # helpers `make agent` sets. Anything else could turn the hooks off or point the push elsewhere.
    for key in re.findall(r"'([^'=]+)", env.get("GIT_CONFIG_PARAMETERS", "")):
        if not key.lower().startswith("credential."):
            return "GIT_CONFIG_PARAMETERS"
    for name, value in env.items():
        if name.startswith("GIT_CONFIG_KEY_") and not value.strip().lower().startswith("credential."):
            return name
    return None


PARSER = Parser("push.py", "Push the current task branch to origin (never main, never a force push).")
PARSER.add_argument("--branch", help="the branch to push (default: the current one)")


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    run: Runner = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> int:
    env = os.environ if env is None else env
    with Use("push", argv, root, env=env) as use:
        for arg in use.argv:
            if FORCE.match(arg) or arg.startswith("+"):
                refuse(f"`{arg}` would force, delete or skip the checks", FIX_FORCE)
        args = PARSER.parse_args(use.argv)
        cfg = config(use.root)
        skip = skipped_checks(env)
        if skip:
            refuse(f"{skip} is set, which would skip git's checks on the push", f"unset {skip}, then run push.py again")

        branch = args.branch
        if branch is None:
            current = git(run, use.root, "symbolic-ref", "--quiet", "--short", "HEAD")
            if current.returncode != 0 or not current.stdout.strip():
                refuse("HEAD isn't on a branch (a detached HEAD), so there's no task branch to push", FIX_BRANCH)
            branch = current.stdout.strip()
        if branch.startswith("+") or ":" in branch:
            refuse(f"`{branch}` is a refspec, not a branch name", FIX_FORCE)
        if not BRANCH.fullmatch(branch) or ".." in branch or branch.endswith((".", "/", ".lock")):
            refuse(f"`{branch}` isn't a plain branch name", "use letters, digits, `.`, `_`, `-` and `/`")
        protected = {b.casefold() for b in cfg.protected_branches} | {"head"}
        if branch.casefold() in protected:
            names = ", ".join(cfg.protected_branches)
            refuse(f"{branch} is a protected branch ({names}): push.py never pushes it", FIX_BRANCH)
        known = git(run, use.root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        if known.returncode != 0:
            refuse(f"there's no local branch {branch}", "check the name with git branch, then run push.py again")

        ref = f"refs/heads/{branch}"
        done = call(
            run,
            ["git", "-C", str(use.root), "push", "--set-upstream", "origin", f"{ref}:{ref}"],
            cwd=use.root,
            timeout=TIMEOUT_S,
            env=env,
            interactive=True,
        )
        if done.returncode != 0:
            refuse(
                f"git push failed (exit {done.returncode}); its output is above",
                "fix what it says (a failing pre-push check, or a branch that needs a rebase), then run push.py again. "
                + FIX_FORCE.split(". ", 1)[1],
            )
        use.result = "pushed"
        print(f"pushed {branch} to origin. Next: open a pull request (gh pr create --base main --body-file <file>).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
