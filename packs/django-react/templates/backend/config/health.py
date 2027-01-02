"""What the health addresses stand on (docs/deploy.md): they answer under any host name, and only say that the app is
up when the database has all that this version needs.
"""

from collections.abc import Callable

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpRequest, HttpResponse

ADDRESSES = ("/api/health", "/api/health/jobs")


def any_host(get_response: Callable[[HttpRequest], HttpResponse]) -> Callable[[HttpRequest], HttpResponse]:
    """A host asks each server directly, under a name of its own or the server's changing IP address, and those can't
    all be in ALLOWED_HOSTS. Nothing in the answers comes from the name."""

    def middleware(request: HttpRequest) -> HttpResponse:
        if request.path_info in ADDRESSES:
            request.get_host = lambda: "health"
        return get_response(request)

    return middleware


_released = False


def released() -> bool:
    """Whether the release step has run for this version. Once it has, nobody asks again."""
    global _released
    if not _released:
        executor = MigrationExecutor(connection)
        _released = not executor.migration_plan(executor.loader.graph.leaf_nodes())
    return _released
