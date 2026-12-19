"""Each test run gets a test database no other run is using.

Two runs in one folder (yours and a reviewer's, or two `make verify-full` at once) would otherwise both
create and drop `test_<this folder's database>`, and stop each other halfway. backend/conftest.py asks here
before the first test that needs the database: the first run takes the usual name, one started meanwhile
takes `<name>_2`, then `_3`. A name is held by a Postgres advisory lock on a connection kept open for the
whole run; Postgres drops it when the run ends, however it ends, so nothing stays taken.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg

LOCK = "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))"


def first_free(name: str, take: Callable[[str], bool]) -> str:
    """`name`, or the first of `name_2`, `name_3`, ... that `take` gets."""
    for n in itertools.count(1):
        candidate = name if n == 1 else f"{name}_{n}"
        if take(candidate):
            return candidate
    raise AssertionError("unreachable")  # count() never ends


@contextmanager
def free_test_database(database: dict[str, Any]) -> Iterator[str]:
    """The test database name this run may use, held until the block ends. `database` is one of DATABASES."""
    test = database.get("TEST") or {}
    name = test.get("NAME") or f"test_{database['NAME']}"
    with psycopg.connect(
        dbname="postgres",  # always there; locks count per database, so every run asks in the same one
        user=database.get("USER") or None,
        password=database.get("PASSWORD") or None,
        host=database.get("HOST") or None,
        port=database.get("PORT") or None,
        autocommit=True,
    ) as held:

        def take(candidate: str) -> bool:
            row = held.execute(LOCK, [candidate]).fetchone()
            return bool(row and row[0])

        yield first_free(name, take)
