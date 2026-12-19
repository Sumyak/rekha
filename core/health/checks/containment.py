"""Level 3, containment: no role can be steered into leaking production, no production login is in this session, and no
key is in the files git holds.

There is no check of a production reader: v0 has none (R064), so no agent reads production data here. Whether the box
an agent works in is isolated is level 4's, which v0 doesn't check. Written by Rekha; standard library only.
"""

from __future__ import annotations

import os
import shlex

from health import gitread, rulelist
from health.model import Finding, Status
from health.registry import check
from health.repo import CantCheck, Repo, RepoFileError

AREA = "containment"
ROLES, RUN, AGENTS = "tools/guard/roles.py", "tools/checks/run.py", "tools/db_reset.py"


def _finding(id_: str, status: Status, what: str, where: str, fix: str) -> Finding:
    return Finding(id_, AREA, 3, status, what, where, fix)


@check("containment.role-split", AREA, 3)
def role_split(repo: Repo) -> list[Finding]:
    """No role reads untrusted text, holds production data and can act on it (tools/guard/roles.py), and no
    production address or login is in this session's settings. Only a variable's name is ever shown."""
    id_ = "containment.role-split"
    out = rulelist.tool_findings(repo, id_, AREA, 3, ROLES)
    tool = repo.tool(ROLES)
    held = {name: kind for name, value in os.environ.items() if value and (kind := tool.kept_from_agents(name, value))}
    if not held:
        return out
    names = ", ".join(f"`{n}` ({kind})" for n, kind in sorted(held.items()))
    if repo.by_agent():
        what = f"this agent's session holds {names}, so a session that reads untrusted text can reach production"
        fix = "end this session, and start the agent with `make agent` in a terminal: it leaves these out"
        return [*out, _finding(id_, "fail", what, "this session", fix)]
    what = f"this terminal holds {names}, and an agent started from it gets them too"
    return [
        *out,
        _finding(id_, "info", what, "this terminal", "start the agent with `make agent`: it leaves these out"),
    ]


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
