#!/usr/bin/env python3
"""Start an agent session as the agent's own GitHub identity (make agent, SQ18, section 07):

    python3 tools/guard/wrappers/agent_session.py [-- <claude options>]

It reads the agent's login from .rekha/profile.json (`identities.agent_github_login`), takes that
account's token from gh (`gh auth token --user <login>`; the account was added with `gh auth login`),
and starts `claude` with an environment where that token is the only git and gh credential:
- GH_TOKEN is the agent's token; GITHUB_TOKEN, other gh tokens, SSH_AUTH_SOCK, askpass helpers and
  inherited git config variables are removed;
- git's credential helpers are reset and pointed at gh (`!gh auth git-credential`), and SSH is off
  (GIT_SSH_COMMAND=false), so neither the owner's stored login nor an SSH key reaches git;
- gh gets its own empty config folder for the session, so the owner's gh logins aren't in reach;
- a production database address known by its name doesn't reach the session (R057):
  PROD_READONLY_DATABASE_URL, which the old production reader read, and any variable named like such an
  address (`roles.production_address`) are left out, of gh's calls too, and the launcher prints their
  names, never a value. An address under a plain name (DATABASE_URL) isn't known yet (v0.1 reads the value);
- a database client's and a hosting CLI's own logins don't reach it either (R064, `roles.kept_from_agents`):
  libpq's PGHOST, PGHOSTADDR, PGPASSWORD, PGPASSFILE, PGSERVICE, PGSERVICEFILE and PGSYSCONFDIR, and the
  token variables of railway, heroku, fly, render, vercel and supabase. Their names are printed too.

It refuses, with the fix, when the login is missing, gh has no token for it, the token isn't that
account's, the token holds the `workflow` scope (a workflow it pushed could post `rekha/approvals` as the
GitHub Actions app: the owner's pick on the G review), the account has admin or maintain rights on the
repo (or can't push), or origin isn't an HTTPS remote. The scopes are the `X-OAuth-Scopes` header of the
identity check's response (`gh api user --include`); a fine-grained token sends none, so the launcher says
its Workflows permission can't be read, and starts. The token is never printed or logged. Every use is
logged (section 07).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

from guard.roles import ADDRESS, DATABASE, HOSTING, kept_from_agents  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    AGENT_ENV,
    REKHA_IDENTITIES,
    Parser,
    Runner,
    Use,
    call,
    config,
    git,
    identities,
    json_out,
    refuse,
    shorten,
)

TIMEOUT_S = 30
HTTPS = re.compile(r"https://([A-Za-z0-9.-]+)(?::443)?/[^\s@]+")
TOKEN = re.compile(r"[\x21-\x7e]{8,255}")
HEADERS_END = re.compile(r"\r?\n\r?\n")
TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
REMOVED = (
    *TOKENS,
    "SSH_AUTH_SOCK",
    "SSH_AGENT_PID",
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "GIT_SSH",
    "GIT_SSH_COMMAND",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GH_CONFIG_DIR",
    "GH_HOST",
    "GH_REPO",
)
FIX_LOGIN = (
    "add the agent's machine account to gh (gh auth login, signed in as that account), and record its login "
    f"in .rekha/profile.json (identities.agent_github_login) by running {REKHA_IDENTITIES}"
)
FIX_RIGHTS = "give the agent's account write access only (repo Settings > Collaborators), then run make agent again"
FIX_WORKFLOW = (
    "take the scope off the agent's login: gh auth switch --hostname {host} --user {login}, then "
    "gh auth refresh --hostname {host} --remove-scopes workflow, then gh auth switch back to your own account; "
    "or give it a fine-grained token with no Workflows permission"
)
NO_SCOPES = (
    "{login}'s token sends no scopes (a fine-grained token?), so whether it may change workflows can't be read: "
    "give it no Workflows permission"
)

PARSER = Parser("agent_session.py", "Start claude with the agent's GitHub token as its only credential.")


def without_credentials(env: Mapping[str, str]) -> dict[str, str]:
    return {
        k: v
        for k, v in env.items()
        if k not in REMOVED
        and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
        and kept_from_agents(k, v) is None
    }


def left_out(env: Mapping[str, str]) -> str | None:
    """The lines that say what was left out of the session, by name only: production addresses (R057), then
    a database client's and a hosting CLI's logins (R064). One line per kind."""
    lines: list[str] = []
    for kind, many in ((ADDRESS, "production addresses"), (DATABASE, "database logins"), (HOSTING, "hosting logins")):
        names = sorted(shorten(k) for k, v in env.items() if kept_from_agents(k, v) == kind)
        if names:
            what = kind if len(names) == 1 else many
            lines.append(f"left out of the agent's session: {', '.join(names)} ({what})")
    return "\n".join(lines) or None


def session_env(env: Mapping[str, str], host: str, login: str, token: str, gh_config: str) -> dict[str, str]:
    out = without_credentials(env)
    helpers = [
        ("credential.helper", ""),  # an empty helper resets the list git collected so far
        (f"credential.https://{host}.helper", ""),
        (f"credential.https://{host}.helper", "!gh auth git-credential"),
    ]
    out.update(
        {
            "GH_TOKEN": token,
            "GH_CONFIG_DIR": gh_config,
            "GH_PROMPT_DISABLED": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_SSH_COMMAND": "false",
            "GIT_CONFIG_COUNT": str(len(helpers)),
            AGENT_ENV: login,
        }
    )
    for i, (key, value) in enumerate(helpers):
        out[f"GIT_CONFIG_KEY_{i}"] = key
        out[f"GIT_CONFIG_VALUE_{i}"] = value
    return out


def headers_and_body(text: str) -> tuple[dict[str, str] | None, str]:
    """`gh api --include`'s output: its headers (names in lower case) and its body. No status line, no
    headers (None)."""
    if not text.startswith("HTTP/"):
        return None, text
    head, *rest = HEADERS_END.split(text, maxsplit=1)
    headers: dict[str, str] = {}
    for line in head.splitlines()[1:]:
        name, colon, value = line.partition(":")
        if colon:
            headers[name.strip().casefold()] = value.strip()
    return headers, rest[0] if rest else ""


def scopes_of(headers: Mapping[str, str] | None) -> set[str] | None:
    """A classic token's scopes, from `X-OAuth-Scopes`; None when GitHub sent none (a fine-grained token)."""
    found = {s.strip().casefold() for s in (headers or {}).get("x-oauth-scopes", "").split(",") if s.strip()}
    return found or None


def remote_host(run: Runner, root: Path) -> str:
    hosts = set()
    for extra in ([], ["--push"]):
        url = git(run, root, "remote", "get-url", *extra, "origin")
        found = HTTPS.fullmatch(url.stdout.strip()) if url.returncode == 0 else None
        if found is None:
            refuse(
                "origin isn't an HTTPS remote (or holds a login in its URL), "
                "so the agent's token can't be its only credential",
                "use the HTTPS address: git remote set-url origin https://github.com/<owner>/<repo>.git",
            )
        hosts.add(found.group(1).lower())
    if len(hosts) != 1:
        refuse("origin fetches from one host and pushes to another", "point both at the same HTTPS address")
    return hosts.pop()


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    run: Runner = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> int:
    env = dict(os.environ if env is None else env)
    code = 1
    with Use("agent_session", argv, root, env=env) as use:
        own, rest = use.argv, []
        if "--" in own:
            cut = own.index("--")
            own, rest = own[:cut], own[cut + 1 :]
        PARSER.parse_args(own)

        login = identities(use.root).get("agent_github_login")
        if not login:
            fix = FIX_LOGIN
            if not config(use.root).merge.github_checks:  # the one kind of repo where one account is allowed (R086)
                fix = f"start claude itself in this folder, with your own account; or, safer, {FIX_LOGIN}"
            refuse(".rekha/profile.json names no agent_github_login, so there's no agent identity to start", fix)
        host = remote_host(run, use.root)

        owner_gh = without_credentials(env)  # gh's own stored logins, not a token from the environment
        got = call(
            run,
            ["gh", "auth", "token", "--hostname", host, "--user", login],
            cwd=use.root,
            timeout=TIMEOUT_S,
            env=owner_gh,
        )
        token = got.stdout.strip()
        if got.returncode != 0 or not TOKEN.fullmatch(token):
            refuse(f"gh has no token for {login} on {host}", FIX_LOGIN)

        gh_config = tempfile.mkdtemp(prefix="rekha-agent-gh-")
        try:
            agent_env = session_env(env, host, login, token, gh_config)
            me = call(run, ["gh", "api", "user", "--include"], cwd=use.root, timeout=TIMEOUT_S, env=agent_env)
            headers, body = headers_and_body(me.stdout)
            user = json_out(body)
            actual = user.get("login") if isinstance(user, dict) else None
            if not isinstance(actual, str) or actual.casefold() != login.casefold():
                refuse(f"the token gh holds for {login} belongs to another account ({actual!s})", FIX_LOGIN)
            scopes = scopes_of(headers)
            if scopes is not None and "workflow" in scopes:
                refuse(
                    f"the token gh holds for {login} has the `workflow` scope: the agent could push a workflow "
                    "that posts rekha/approvals as the GitHub Actions app",
                    FIX_WORKFLOW.format(host=host, login=login),
                )
            repo = json_out(
                call(run, ["gh", "api", "repos/{owner}/{repo}"], cwd=use.root, timeout=TIMEOUT_S, env=agent_env).stdout
            )
            rights = repo.get("permissions") if isinstance(repo, dict) else None
            if not isinstance(rights, dict):
                refuse(f"{login} can't see this repo on {host}", f"add {login} as a collaborator with write access")
            if rights.get("admin") is not False or rights.get("maintain") is True:
                level = "admin" if rights.get("admin") is not False else "maintain"
                refuse(f"{login} has {level} rights on this repo, so it could switch protection off", FIX_RIGHTS)
            if rights.get("push") is not True:
                refuse(f"{login} can't push to this repo", f"give {login} write access, then run make agent again")

            note = left_out(env)
            if note:
                print(note, flush=True)
            if scopes is None:
                print(NO_SCOPES.format(login=login), flush=True)
            print(f"Starting claude as {login}: its token is this session's only git and gh credential.", flush=True)
            code = call(run, ["claude", *rest], cwd=use.root, timeout=None, env=agent_env, interactive=True).returncode
        finally:
            shutil.rmtree(gh_config, ignore_errors=True)
        use.result = "ended"
    return code


if __name__ == "__main__":
    raise SystemExit(main())
