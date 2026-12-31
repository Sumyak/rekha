"""Look, don't touch: inside `read_only()` the database itself refuses every change.

    with read_only():
        order = find_order(12)      # reads work; any insert, update or delete raises

For code that runs because something outside asked for it: a tool an AI model calls (modules.ai). Queueing a
job and `transaction.on_commit` raise too: they would change something later. It stops mistakes, not code
that means to get round it (raw SQL that switches the transaction back, a thread of its own), and a call to
an outside service is the caller's to keep out. Written by Rekha.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import connection, transaction

_looking: ContextVar[bool] = ContextVar("read_only", default=False)


class ReadOnly(RuntimeError):
    """Something that only looks tried to have a change made later."""


def refuse_if_read_only(what: str) -> None:
    if _looking.get():
        raise ReadOnly(f"{what} inside read_only(). Fix: return what was found, and do the change after it.")


@contextmanager
def read_only() -> Iterator[None]:
    # A savepoint when a transaction is open: Postgres gives the outer one its writes back at the end.
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
        waiting, before = len(connection.run_on_commit), _looking.set(True)
        try:
            yield
        finally:
            _looking.reset(before)
        if len(connection.run_on_commit) > waiting:
            raise ReadOnly("transaction.on_commit() inside read_only(). Fix: do the change after it.")
