"""Background jobs, declared through one helper (Procrastinate keeps them in Postgres).

    from modules.core.api import job

    @job()
    def send_reminders(order_id: int) -> None: ...

    send_reminders.defer(order_id=7)    # queue it; the worker (`make worker`) runs it

Every module declares its jobs in its own `tasks.py`; the worker finds them there. Only this
file imports Procrastinate, so moving to Django's own task system later changes one file.
"""

from collections.abc import Callable
from typing import Any

from procrastinate.contrib.django import app


def job(*, queue: str = "default") -> Callable[..., Any]:
    """Declare a function as a background job on `queue`."""
    return app.task(queue=queue)
