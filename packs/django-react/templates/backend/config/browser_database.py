"""The browser tests' own database, emptied at the start of every run.

`make e2e` signs in, adds and changes rows as a person would. On the database `make dev` uses, what a test made
up stayed in the list its owner opens. So the browser tests have one of their own in the same local Postgres:
`<this folder's database>_e2e` (tools/worktree_env.py --browser-tests). frontend/playwright.config.ts runs this
file before it starts Django, and frontend/e2e/global-setup.ts then migrates the database and makes the demo logins.

Only a name with that ending is ever dropped, so the database you type your own data into can't be.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg import sql

from config.settings.base import ENVIRONMENT, worktree_database

ENDING = "_e2e"  # the same as tools/worktree_env.py's BROWSER_TESTS_ENDING


class NotTheBrowserTests(Exception):
    """The database asked for isn't the browser tests' own."""


def server(database: Mapping[str, Any]) -> psycopg.Connection[Any]:
    """A connection to the Postgres `database` is in, not to the database itself."""
    return psycopg.connect(
        dbname="postgres",  # always there
        user=database["USER"],
        host=database["HOST"],
        port=database["PORT"],
        autocommit=True,  # a database is dropped and made outside a transaction
    )


def start_empty(database: Mapping[str, Any]) -> None:
    """Drop the browser tests' database, whoever is still connected to it, and make it again with nothing in it."""
    name = str(database["NAME"])
    if ENVIRONMENT == "production":
        raise NotTheBrowserTests("This is the production environment, so no database is emptied. Nothing was changed.")
    if not name.endswith(ENDING) or name == ENDING:
        raise NotTheBrowserTests(
            f"`{name}` isn't the browser tests' own database (its name would end in `{ENDING}`). Nothing was "
            "changed. Fix: run the browser tests with `make e2e`, which names it."
        )
    with server(database) as connection:
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))


def main() -> int:
    try:
        start_empty(worktree_database())
    except NotTheBrowserTests as refused:
        print(str(refused), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
