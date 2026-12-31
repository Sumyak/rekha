"""Look, don't touch: inside `read_only()` the database itself refuses every change.

    with read_only():
        order = find_order(12)      # reads work; any insert, update or delete raises

For code that runs because something outside asked for it: a tool an AI model calls (modules.ai). It holds
for the database only: a call to an outside service is the caller's to keep out. Written by Rekha.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connection, transaction


@contextmanager
def read_only() -> Iterator[None]:
    # A savepoint when a transaction is open: Postgres gives the outer one its writes back at the end.
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
        yield
