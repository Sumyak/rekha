#!/usr/bin/env python3
"""R-ROLESPLIT (section 07): `python tools/guard/roles.py [--root DIR]` reads .rekha/roles.toml and exits 1
with one `broken(...)` block per role that holds all three of: untrusted text (`reads_untrusted = true`),
production data or a key (any `holds` item but the few known to reach nothing private: the dev database,
the capped AI key, the agent's own git identity, the QA agent's seed logins), and a way to act beyond
pushing a branch (a `can` item other than push_branch, open_pr, comment, file_task).

Both lists are closed: a new kind of key or action counts until it is named here. The file is read as
data and checked closed: a missing file, bad TOML, a wrong type, a missing field or no roles at all is an
error, never a pass.

`production_address(name, value)` says whether an environment variable holds, or may hold, a production
database address; the session launcher (make agent) leaves every such variable out of the agent's session
(R057). `kept_from_agents(name, value)` adds a database client's and a hosting CLI's own login variables
(R064), and says which kind a name is. Standard library only."""

from __future__ import annotations

import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parent))

from guard.message import broken  # noqa: E402

PATH = ".rekha/roles.toml"
MAY = frozenset({"push_branch", "open_pr", "comment", "file_task"})  # actions that stop at a branch or a note
SAFE_HOLDS = frozenset({"dev_db", "ai_key_capped", "git_agent_identity", "seed_logins"})  # reach nothing private
FIX_FILE = "restore .rekha/roles.toml from git, or re-render the repo with Rekha"
# R057: a production database address never reaches an agent's session. Known by its name for now; plan 09
# Task 10 also reads the value (a postgres:// address whose host isn't local). The name holds a word from each
# of the three groups, in any order: DATABASE_URL_PROD is as common as PROD_DATABASE_URL. `prod` covers
# `production`. A name like these words (PRODUCT_DB_URL) is left out too: that errs on the safe side.
PROD_ADDRESS = "PROD_READONLY_DATABASE_URL"  # the variable the old production reader read
PROD_NAME = re.compile(
    r"(?is)(?=.*(?:prod|live|replica|read_?only))(?=.*(?:database|db|pg|postgres))(?=.*(?:url|uri|dsn))"
)


# R064: variables that give any Postgres client, or a hosting CLI, a way in without naming an address.
# libpq reads these itself ("Environment Variables" in its manual): where to connect (PGHOST, PGHOSTADDR),
# the password or the file it is in (PGPASSWORD, PGPASSFILE), and a saved connection by name or the file
# that holds it (PGSERVICE, PGSERVICEFILE, PGSYSCONFDIR). PGPORT, PGUSER and PGDATABASE reach nothing alone.
PG_LOGIN = frozenset({"PGHOST", "PGHOSTADDR", "PGPASSWORD", "PGPASSFILE", "PGSERVICE", "PGSERVICEFILE", "PGSYSCONFDIR"})
# Each hosting CLI's token variable, from its own docs: railway, heroku, fly, render, vercel, supabase
# (SUPABASE_DB_PASSWORD is the linked project's database password).
HOSTING_LOGIN = frozenset(
    {
        "RAILWAY_TOKEN",
        "RAILWAY_API_TOKEN",
        "HEROKU_API_KEY",
        "FLY_ACCESS_TOKEN",
        "FLY_API_TOKEN",
        "RENDER_API_KEY",
        "VERCEL_TOKEN",
        "SUPABASE_ACCESS_TOKEN",
        "SUPABASE_DB_PASSWORD",
    }
)
ADDRESS, DATABASE, HOSTING = "a production address", "a database login", "a hosting login"


class RolesError(Exception):
    pass


def production_address(name: str, value: str) -> bool:
    """True when the environment variable `name` holds, or may hold, a production database address: the old
    production reader's variable, or a name like one. `value` isn't read yet (plan 09 Task 10), so an address
    under a plain name (DATABASE_URL pointed at production, PGHOST) isn't known here; it is never printed or
    logged."""
    return name == PROD_ADDRESS or PROD_NAME.match(name) is not None


def kept_from_agents(name: str, value: str) -> str | None:
    """What the environment variable `name` is, when it never reaches an agent's session: ADDRESS (R057),
    DATABASE (libpq's own connection and password variables) or HOSTING (a hosting CLI's token), by its name
    (R064). None for any other variable. The value is never printed or logged."""
    if production_address(name, value):
        return ADDRESS
    if name in PG_LOGIN:
        return DATABASE
    if name in HOSTING_LOGIN:
        return HOSTING
    return None


@dataclass(frozen=True)
class Role:
    name: str
    reads_untrusted: bool
    holds: tuple[str, ...]
    can: tuple[str, ...]


def _bad(what: str) -> RolesError:
    return RolesError(f"{PATH}: {what}. Fix: {FIX_FILE}.")


def _texts(name: str, key: str, value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _bad(f"role {name}: `{key}` must be a list of text")
    return tuple(value)


def load(root: Path) -> dict[str, Role]:
    path = Path(root) / PATH
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise _bad("the file is missing, so the role split can't be checked") from None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise _bad(f"the file can't be read ({type(e).__name__})") from None
    version = data.get("schema_version")
    if version != 1 or isinstance(version, bool):
        raise _bad(f"schema_version is {version!r}; this check reads 1")
    table = data.get("role")
    if not isinstance(table, dict) or not table:
        raise _bad("it holds no [role.<name>] tables, so there is nothing to check")
    out: dict[str, Role] = {}
    for name, raw in table.items():
        if not isinstance(raw, dict):
            raise _bad(f"role {name} must be a table")
        untrusted = raw.get("reads_untrusted")
        if not isinstance(untrusted, bool):
            raise _bad(f"role {name}: `reads_untrusted` must be true or false")
        out[name] = Role(name, untrusted, _texts(name, "holds", raw.get("holds")), _texts(name, "can", raw.get("can")))
    return out


def split_violations(loaded: dict[str, Role]) -> list[str]:
    """One `broken(...)` block per role that holds all three legs."""
    found = []
    for name in sorted(loaded):
        role = loaded[name]
        production = [h for h in role.holds if h.strip() not in SAFE_HOLDS]
        acts = [c for c in role.can if c.strip() not in MAY]
        if role.reads_untrusted and production and acts:
            what = (
                f"role {name} reads untrusted text, holds {', '.join(production)} (production data or a key) and "
                f"can {', '.join(acts)}: one session with all three can be steered into leaking or acting on production"
            )
            fix = (
                f"take one of the three away from {name}: hold only {', '.join(sorted(SAFE_HOLDS))}, "
                f"drop {', '.join(acts)}, or read no untrusted text"
            )
            found.append(broken("R-ROLESPLIT", PATH, None, what, fix))
    return found


def main(argv: list[str]) -> int:
    root = Path(".")
    if argv[:1] == ["--root"] and len(argv) == 2:
        root = Path(argv[1])
    elif argv:
        print("usage: roles.py [--root DIR]", file=sys.stderr)
        return 2
    try:
        found = split_violations(load(root))
    except RolesError as e:
        print(broken("R-ROLESPLIT", PATH, None, str(e).split(". Fix:")[0].removeprefix(f"{PATH}: "), FIX_FILE))
        return 1
    for block in found:
        print(block)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
