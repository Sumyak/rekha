"""Level 3, containment: no key is in the files git holds.

Whether the box an agent works in is isolated is level 4's, which v0 doesn't check. Written by Rekha; standard
library only.
"""

from __future__ import annotations

import shlex

from health import gitread, rulelist
from health.model import Finding, Status
from health.registry import check
from health.repo import CantCheck, Repo, RepoFileError

AREA = "containment"
RUN = "tools/checks/run.py"


def _finding(id_: str, status: Status, what: str, where: str, fix: str) -> Finding:
    return Finding(id_, AREA, 3, status, what, where, fix)


def _environment_file(rel: str) -> bool:
    """`.env`, `.env.production`, `.ENV`, `.env.d/prod`, `prod.env`: what .gitignore keeps out and what it misses. The
    scan for secrets doesn't know a password that is made of words, so the name has to do."""
    parts = rel.lower().split("/")
    return any(p.startswith(".env") for p in parts) or parts[-1].endswith(".env")


@check("containment.no-key-files", AREA, 3)
def no_key_files(repo: Repo) -> list[Finding]:
    """No environment file is in git, and gitleaks finds no secret in the files git holds or would take."""
    id_ = "containment.no-key-files"
    listed = gitread.git(repo, "ls-files", "-z")
    if listed is None:
        raise CantCheck(
            "git",
            "git couldn't list this folder's files, so the ones it holds are unknown",
            "run `git status` to read why",
        )
    out = [
        _finding(
            id_,
            "fail",
            "an environment file is in git, where every agent and everyone with the repo can read it",
            rel,
            f"run `git rm --cached -- {shlex.quote(rel)}` and commit; replace any key it held: the history still "
            "has it",
        )
        for rel in filter(None, listed.split("\0"))
        if _environment_file(rel)
    ]
    lib = repo.tool(rulelist.CHECKLIB)
    rel = "tools/checks/secret_scan.toml"
    try:
        scanned = bool(lib.active_instances("secret-scan", repo.root, "R-SECRETS"))
    except Exception as exc:
        if not rulelist.is_data_error(exc):
            raise
        raise RepoFileError(
            rel, f"its settings can't be read ({type(exc).__name__})", rulelist.put_back(repo, rel)
        ) from None
    if not scanned:
        what = "the scan for secrets is switched off here, so a key in a file would go unseen"
        return [*out, _finding(id_, "fail", what, rel, rulelist.put_back(repo, rel))]
    return out + rulelist.tool_findings(repo, id_, AREA, 3, RUN, "secret-scan", stopped="unknown")
