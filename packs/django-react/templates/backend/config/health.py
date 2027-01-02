"""The health addresses answer under any host name (docs/deploy.md).

A host asks each server directly, under a name of its own or the server's changing IP address, and those can't all be in
ALLOWED_HOSTS. Nothing in the answers comes from the name.
"""

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

ADDRESSES = ("/api/health", "/api/health/jobs")


def any_host(get_response: Callable[[HttpRequest], HttpResponse]) -> Callable[[HttpRequest], HttpResponse]:
    def middleware(request: HttpRequest) -> HttpResponse:
        if request.path_info in ADDRESSES:
            request.get_host = lambda: "health"
        return get_response(request)

    return middleware
