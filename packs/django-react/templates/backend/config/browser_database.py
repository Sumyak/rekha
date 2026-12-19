"""The browser tests' own database, emptied at the start of every run.

`make e2e` signs in, adds and changes rows as a person would. On the database `make dev` uses, what a test made
up stayed in the list its owner opens. So the browser tests have one of their own in the same local Postgres:
`<this folder's database>_e2e` (tools/worktree_env.py --browser-tests). frontend/playwright.config.ts runs this
file before it starts Django, and frontend/e2e/global-setup.ts then migrates the database and makes the demo logins.

Only a name with that ending is ever dropped, and only a database this file made (it leaves a comment on each) or
one with nothing in it. So the database you type your own data into can't be, even if you gave it such a name.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg import sql

from config.settings.base import ENVIRONMENT, worktree_database

ENDING = "_e2e"  # the same as tools/worktree_env.py's BROWSER_TESTS_ENDING
NAME_LIMIT = 63  # bytes: Postgres cuts a longer name without an error, ending and all
MADE_HERE = "made by the browser tests, which empty it at every run"  # the comment on a database this file made

COMMENT = "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s"
HOLDS_ANYTHING = """
    SELECT EXISTS (
        SELECT FROM pg_class JOIN pg_namespace ON pg_namespace.oid = relnamespace
        WHERE nspname <> 'information_schema' AND nspname NOT LIKE 'pg\\_%'
    )
"""


class NotTheBrowserTests(Exception):
    """The database asked for isn't the browser tests' own."""


def server(database: Mapping[str, Any], name: str = "postgres") -> psycopg.Connection[Any]:
    """A connection to the Postgres `database` is in: to its `postgres` database, which is always there, or `name`."""
    return psycopg.connect(
        dbname=name,
        user=database["USER"],
        host=database["HOST"],
        port=database["PORT"],
        autocommit=True,  # a database is dropped and made outside a transaction
    )


def may_be_someones(database: Mapping[str, Any], connection: psycopg.Connection[Any]) -> bool:
    """Whether the database is there, this file didn't make it, and there is something in it."""
    name = str(database["NAME"])
    found = connection.execute(COMMENT, [name]).fetchone()
    if found is None or found[0] == MADE_HERE:
        return False
    with server(database, name) as inside:  # no comment: a person's own, or a run stopped before it wrote one
        row = inside.execute(HOLDS_ANYTHING).fetchone()
        return row is None or bool(row[0])


def start_empty(database: Mapping[str, Any]) -> None:
    """Drop the browser tests' database, whoever is still connected to it, and make it again with nothing in it."""
    name = str(database["NAME"])
    if ENVIRONMENT == "production":
        raise NotTheBrowserTests("This is the production environment, so no database is emptied. Nothing was changed.")
    if not name.endswith(ENDING) or name == ENDING or len(name.encode("utf-8")) > NAME_LIMIT:
        raise NotTheBrowserTests(
            f"`{name}` isn't the browser tests' own database (its name would end in `{ENDING}` and be {NAME_LIMIT} "
            "bytes or shorter). Nothing was "
            "changed. Fix: run the browser tests with `make e2e`, which names it."
        )
    with server(database) as connection:
        if may_be_someones(database, connection):
            raise NotTheBrowserTests(
                f"The database `{name}` has data in it that the browser tests didn't make, so it may be yours. "
                "Nothing was changed. Fix: give yours another name (`ALTER DATABASE ... RENAME TO ...`), then run "
                "`make e2e` again."
            )
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        connection.execute(sql.SQL("COMMENT ON DATABASE {} IS {}").format(sql.Identifier(name), sql.Literal(MADE_HERE)))


def main() -> int:
    try:
        start_empty(worktree_database())
    except NotTheBrowserTests as refused:
        print(str(refused), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
