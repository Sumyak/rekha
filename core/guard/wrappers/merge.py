#!/usr/bin/env python3
"""Merge a pull request with the owner's grant: python3 tools/guard/wrappers/merge.py <pr> --decision NNNN

Rendered only where agents may merge (C2 isn't "a person"). It refuses unless the decision exists,
quotes the owner's words and names merge.py on `- What changed:`, the pull request is open, not a
draft and has no conflicts, every required check (tools/guard/config.toml [merge] required_checks:
verify and e2e) passed, and no other check failed or is still running. It merges only the commit those
checks ran on (--match-head-commit), never with --admin. Where GitHub's checks don't run (R086) it refuses at
once, whoever may merge elsewhere: there is nothing for it to read, and the owner merges with `make merge`.
Every use is logged (section 07).
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

from guard.wrappers._common import (  # noqa: E402
    Parser,
    Runner,
    Use,
    call,
    config,
    json_out,
    owners_merge,
    refuse,
    require_decision,
    script_names,
)

TIMEOUT_S = 60
PR = re.compile(r"[1-9][0-9]{0,9}")
SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
GREEN = {"pass", "skipping"}
FIX_GH = "check that gh works here (gh auth status) and the pull request number is right, then run merge.py again"
FIX_WAIT = "wait for the checks to finish green (gh pr checks <pr> --watch), fix any that fail, then run merge.py again"

PARSER = Parser("merge.py", "Merge a pull request whose checks passed, with the owner's grant.")
PARSER.add_argument("pr", help="the pull request number")
PARSER.add_argument("--decision", required=True, help="the decision id that grants agents this merge")


def main(argv: Sequence[str] | None = None, *, root: Path | None = None, run: Runner = subprocess.run) -> int:
    with Use("merge", argv, root) as use:
        args = PARSER.parse_args(use.argv)
        use.decision_id = args.decision
        if not PR.fullmatch(args.pr):
            refuse(f"`{args.pr}` isn't a pull request number", "pass the number only, like 12")
        merging = config(use.root).merge
        if not merging.github_checks:
            refuse(
                "GitHub's automatic checks don't run on this repository, so no check can show that this pull request "
                "is ready: agents don't merge here",
                "run make verify-full, put its summary in the pull request, and give the owner "
                + owners_merge(args.pr),
            )
        require_decision(use.root, args.decision, script_names("merge"))
        required = merging.required_checks

        view = call(
            run,
            ["gh", "pr", "view", args.pr, "--json", "state,isDraft,headRefOid,mergeable"],
            cwd=use.root,
            timeout=TIMEOUT_S,
        )
        pr = json_out(view.stdout) if view.returncode == 0 else None
        if not isinstance(pr, dict):
            refuse(f"gh couldn't read pull request {args.pr}", FIX_GH)
        if pr.get("state") != "OPEN":
            refuse(f"pull request {args.pr} isn't open (it's {pr.get('state')!s})", "merge only an open pull request")
        if pr.get("isDraft") is not False:
            refuse(f"pull request {args.pr} is a draft", "mark it ready for review when it is, then run merge.py again")
        if pr.get("mergeable") == "CONFLICTING":
            refuse(
                f"pull request {args.pr} has conflicts with its base",
                "merge origin/main into the branch, push it, wait for the checks",
            )
        head = pr.get("headRefOid")
        if not isinstance(head, str) or not SHA.fullmatch(head):
            refuse(f"gh didn't say which commit pull request {args.pr} is at", FIX_GH)

        checks = call(run, ["gh", "pr", "checks", args.pr, "--json", "name,bucket"], cwd=use.root, timeout=TIMEOUT_S)
        found = json_out(checks.stdout)  # gh exits non-zero while checks fail or wait; the JSON still says which
        if not isinstance(found, list) or not all(isinstance(c, dict) for c in found):
            refuse(f"gh couldn't read the checks of pull request {args.pr}", FIX_GH)
        not_green = sorted(f"{c.get('name')} ({c.get('bucket')})" for c in found if c.get("bucket") not in GREEN)
        if not_green:
            refuse(f"pull request {args.pr} has checks that aren't green: {', '.join(not_green)}", FIX_WAIT)
        for name in required:
            if not any(c.get("name") == name and c.get("bucket") == "pass" for c in found):
                refuse(f"the required check `{name}` hasn't passed on pull request {args.pr}", FIX_WAIT)

        done = call(
            run,
            ["gh", "pr", "merge", args.pr, "--merge", "--match-head-commit", head],
            cwd=use.root,
            timeout=TIMEOUT_S,
        )
        if done.returncode != 0:
            refuse(f"gh couldn't merge pull request {args.pr}: {done.stderr.strip()[:300]}", FIX_GH)
        use.result = "merged"
        print(f"merged pull request {args.pr} at {head[:12]}, under decision {args.decision}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
