#!/usr/bin/env python3
"""Push the current task branch to the project's repository: python3 tools/guard/wrappers/push.py [--branch B]

An agent pushes its current task branch without a separate decision; the push is logged (R054). So:
- only the branch HEAD is on: `--branch` stays, but another branch is refused;
- only to the project's repository (tools/guard/config.toml `repository`, from the profile's
  identities.repository): every push URL of origin, as git resolves it (`git remote get-url --push --all
  origin`, which applies pushInsteadOf and insteadOf rewrites), must be that repository, the https, ssh://
  and git@host: forms and a `.git` ending counting as one, host and names in any letter case;
- never a protected branch (branches.is_protected, the matcher the git guard uses too), never a force or a
  delete: the push names the commit it checked on both sides (`<sha>:refs/heads/B`, no `+`), with
  `--no-follow-tags` and `--recurse-submodules=no`, takes no other options, and lets git's own hooks run.
A branch whose history was rewritten is refused by git; rebase on origin/main and push a new branch instead.
Every use is logged (section 07), with the branch and the commit when the push was tried.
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
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

from guard import branches  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    REKHA_IDENTITIES,
    Parser,
    Runner,
    Use,
    call,
    config,
    git,
    owners_merge,
    refuse,
    shorten,
)

TIMEOUT_S = 900  # the pre-push hook runs the checks
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
FORCE = re.compile(r"^(-f|--force.*|--mirror|--delete|-d|--prune|--all|--tags|--no-verify|-n|--dry-run)$")
FIX_FORCE = (
    "push.py never forces or deletes. If the branch is behind or was rewritten, rebase it on origin/main "
    "(git fetch origin && git rebase origin/main), push it under a new branch name, and say so in the pull request"
)
FIX_BRANCH = "make a task branch (git switch -c <task-id>), commit there, then run push.py again"
FIX_IDENTITIES = (
    "if this repo has no GitHub repository, there is nothing to push: leave the work committed on its branch and say "
    "so. If it has one, ask the owner to record it (<host>/<owner>/<name>, in .rekha/profile.json, and from there in "
    f"tools/guard/config.toml) by running {REKHA_IDENTITIES}; then run push.py again"
)
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
NEXT = "Next: gh pr create --base main --body-file <file>."
NEXT_UNCHECKED = (  # R086: nothing runs on GitHub there, so an agent that waits for a check waits for ever
    "Next: gh pr create --base main --body-file <file>. GitHub's checks don't run on this repository, so don't wait "
    f"for them: run make verify-full, put its summary in the pull request, and give the owner {owners_merge()}"
)

# The URL forms git pushes over that name a repository: https://[user@]host[:port]/owner/name[.git],
# ssh://[user@]host[:port]/owner/name[.git] and the scp-like [user@]host:owner/name[.git].
_PATH = r"(?P<path>/?[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/?)"
_HOST = r"(?P<host>[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252}))"
_URLS = (
    re.compile(rf"(?P<scheme>https|ssh)://(?:[^@/\s]*@)?{_HOST}(?::(?P<port>[0-9]{{1,5}}))?/{_PATH}", re.IGNORECASE),
    re.compile(rf"(?:[A-Za-z0-9._-]+@)?{_HOST}:{_PATH}"),
)
DEFAULT_PORTS = {"https": "443", "ssh": "22"}


def _owner_name(path: str) -> str | None:
    path = path.strip("/")
    if path[-4:].casefold() == ".git":
        path = path[:-4]
    owner, _, name = path.partition("/")
    return f"{owner}/{name}" if owner and name and "/" not in name and name not in (".", "..") else None


def repository_of(url: str) -> str | None:
    """The repository a push URL names, as `<host>/<owner>/<name>` in lower case; None for anything else
    (a folder, file://, http://, git://, a transport helper, a path deeper than owner/name)."""
    url = url.strip()
    for form in _URLS:
        m = form.fullmatch(url)
        if m is None:
            continue
        parts = m.groupdict()
        host = parts["host"]
        port = parts.get("port")
        if port and port != DEFAULT_PORTS.get((parts.get("scheme") or "").casefold()):
            host = f"{host}:{port}"
        named = _owner_name(parts["path"])
        return f"{host}/{named}".casefold() if named else None
    return None


def _project(repository: str) -> str:
    host, _, path = repository.strip().partition("/")
    return f"{host}/{_owner_name(path) or path}".casefold()


def same_repository(url: str, repository: str) -> bool:
    """Whether the push URL `url` is the project's `repository` (`<host>/<owner>/<name>`)."""
    found = repository_of(url)
    return found is not None and bool(repository) and found == _project(repository)


def _shown(url: str) -> str:
    """A push URL as the message may show it: the repository it names, or the URL without any user or
    token in it."""
    found = repository_of(url)
    return found if found else shorten(re.sub(r"(?<=://)[^@/\s]*@", "", url.strip())) or "an empty URL"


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

        current = git(run, use.root, "symbolic-ref", "--quiet", "--short", "HEAD")
        if current.returncode != 0 or not current.stdout.strip():
            refuse("HEAD isn't on a branch (a detached HEAD), so there's no task branch to push", FIX_BRANCH)
        branch = current.stdout.strip()
        if args.branch is not None and args.branch != branch:
            asked = shorten(args.branch)
            if asked.startswith("+") or ":" in asked:
                refuse(f"`{asked}` is a refspec, not a branch name", FIX_FORCE)
            refuse(
                f"push.py pushes the branch HEAD is on, {branch}, not {asked}",
                f"to push {asked}, switch to it first (git switch {asked}), then run push.py again",
            )
        if not BRANCH.fullmatch(branch) or ".." in branch or branch.endswith((".", "/", ".lock")):
            refuse(f"`{shorten(branch)}` isn't a plain branch name", "use letters, digits, `.`, `_`, `-` and `/`")
        if branch.casefold() == "head" or branches.is_protected(branch, cfg.protected_branches):
            names = ", ".join(cfg.protected_branches)
            refuse(f"{branch} is a protected branch ({names}): push.py never pushes it", FIX_BRANCH)

        if not cfg.repository:
            refuse(
                "tools/guard/config.toml names no repository for this project, so push.py can't check where it pushes",
                FIX_IDENTITIES,
            )
        fix_remote = (
            f"point origin at the project's repository only (git remote set-url origin https://{cfg.repository}.git), "
            "and drop any other push URL or url.*.insteadOf / pushInsteadOf rewrite that sends it elsewhere; "
            "then run push.py again"
        )
        urls = git(run, use.root, "remote", "get-url", "--push", "--all", "origin")
        listed = [line for line in urls.stdout.splitlines() if line.strip()] if urls.returncode == 0 else []
        if not listed:
            refuse(
                f"origin has no push URL git can name, so it can't be the project's repository ({cfg.repository})",
                fix_remote,
            )
        for url in listed:
            if not same_repository(url, cfg.repository):
                refuse(
                    f"origin pushes to {_shown(url)}, which isn't the project's repository ({cfg.repository})",
                    fix_remote,
                )

        known = git(run, use.root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}")
        sha = known.stdout.strip() if known.returncode == 0 else ""
        if not SHA.fullmatch(sha):
            refuse(
                f"there's no commit on the local branch {branch} to push",
                "commit your work there, then run push.py again",
            )
        use.extra = {"branch": branch, "commit": sha}

        done = call(
            run,
            [
                "git", "-C", str(use.root), "push", "--no-follow-tags", "--recurse-submodules=no",
                "origin", f"{sha}:refs/heads/{branch}",
            ],
            cwd=use.root,
            timeout=TIMEOUT_S,
            env=env,
            interactive=True,
        )  # fmt: skip
        if done.returncode != 0:
            refuse(
                f"git push failed (exit {done.returncode}); its output is above",
                "fix what it says (a failing pre-push check, or a branch that needs a rebase), then run push.py again. "
                + FIX_FORCE.split(". ", 1)[1],
            )
        use.result = "pushed"
        tracked = git(run, use.root, "branch", f"--set-upstream-to=origin/{branch}", branch)
        if tracked.returncode != 0:
            print(
                f"note: {branch} doesn't track origin/{branch} (git branch --set-upstream-to=origin/{branch} sets it)"
            )
        print(
            f"pushed {branch} ({sha[:12]}) to {cfg.repository}. "
            f"No pull request is open by this. {NEXT if cfg.merge.github_checks else NEXT_UNCHECKED}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
