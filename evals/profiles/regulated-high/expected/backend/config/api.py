"""The API: one NinjaAPI, and every feature's router added here by name.

Routers are added as import paths (strings), so adding a feature changes one line of this file,
and a module's `api.py` stays the only thing other modules import.
"""

from django.conf import settings
from django.db import DatabaseError, DataError, connection
from django.http import HttpRequest, HttpResponse
from ninja import NinjaAPI, Schema

from config.health import released
from modules.accounts.api import Role, require_role
from modules.core.api import trouble_with_jobs

# Closed by default: a route that doesn't say `auth=` still needs a signed-in user with one of the
# product's roles (401 without a session, 403 for anyone else). Narrow a route to the roles whose
# screens use it with `require_screen` or `require_role` (modules.accounts.api). Only `auth=None`
# opens a route to everyone; the owner decides which may (docs/decisions/README.md).
api = NinjaAPI(
    title="API",
    version="1",
    docs_url="/docs" if settings.API_DOCS else None,
    openapi_url="/openapi.json" if settings.API_DOCS else None,
    auth=require_role(*Role),
)


@api.exception_handler(DataError)
def not_to_be_kept(request: HttpRequest, error: DataError) -> HttpResponse:
    """A NUL character in a text, or half a character in a json: Postgres can't keep one, and only a broken or hostile
    caller sends it."""
    known = "NUL" in str(error) or "surrogate" in str(error)
    if not known and getattr(error.__cause__, "sqlstate", None) != "22P05":
        raise error
    return api.create_response(request, {"detail": "The text holds a character that can't be kept."}, status=422)


@api.exception_handler(UnicodeEncodeError)
def half_a_character(request: HttpRequest, error: UnicodeEncodeError) -> HttpResponse:
    """Half an emoji (a lone surrogate) in a text: JSON can carry one, and no database can keep it."""
    if error.reason != "surrogates not allowed":
        raise error
    return api.create_response(request, {"detail": "The text holds a character that can't be kept."}, status=422)


class Health(Schema):
    status: str


# For the host and for an uptime checker (docs/deploy.md): anyone may ask, so the answer is no more than a word.
# Many checkers ask with HEAD.
UP = {200: Health, 503: Health}


@api.api_operation(["HEAD"], "/health", response=UP, auth=None, operation_id="ask_health", include_in_schema=False)
@api.get("/health", response=UP, auth=None, operation_id="get_health", tags=["health"], summary="Is the app up?")
def health(request) -> tuple[int, dict[str, str]]:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return 503, {"status": "no database"}
    if not settings.DEBUG and not released():  # on your computer the browser tests start the app first
        return 503, {"status": "the release step has not run"}
    return 200, {"status": "ok"}


@api.api_operation(
    ["HEAD"], "/health/jobs", response=UP, auth=None, operation_id="ask_jobs_health", include_in_schema=False
)
@api.get("/health/jobs", response=UP, auth=None, operation_id="get_jobs_health", tags=["health"])
def jobs_health(request) -> tuple[int, dict[str, str]]:
    """Are background jobs being done? The app itself looks fine when its worker is dead."""
    trouble = trouble_with_jobs()
    return (503, {"status": trouble}) if trouble else (200, {"status": "ok"})


# routers:begin (`make new-feature` adds one line here)
api.add_router("/accounts", "modules.accounts.signin.endpoint.router")
api.add_router("/orders/place_order", "modules.orders.place_order.endpoint.router")
# routers:end
