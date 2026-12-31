"""The API: one NinjaAPI, and every feature's router added here by name.

Routers are added as import paths (strings), so adding a feature changes one line of this file,
and a module's `api.py` stays the only thing other modules import.
"""

from django.conf import settings
from ninja import NinjaAPI, Schema

from modules.accounts.api import Role, require_role

# Closed by default: a route that doesn't say `auth=` still needs a signed-in user with one of the
# product's roles (401 without a session, 403 for anyone else). Narrow a route to the roles whose
# screens use it with `require_screen` or `require_role` (modules.accounts.api). Only `auth=None`
# opens a route to everyone; config/tests/test_api_auth.py lists the routes allowed to do that.
api = NinjaAPI(
    title="API",
    version="1",
    docs_url="/docs" if settings.API_DOCS else None,
    openapi_url="/openapi.json" if settings.API_DOCS else None,
    auth=require_role(*Role),
)


class Health(Schema):
    status: str


@api.get("/health", response=Health, auth=None, operation_id="get_health", tags=["health"], summary="Is the app up?")
def health(request) -> dict[str, str]:
    return {"status": "ok"}


# routers:begin (`make new-feature` adds one line here)
api.add_router("/accounts", "modules.accounts.signin.endpoint.router")
api.add_router("/orders/place_order", "modules.orders.place_order.endpoint.router")
api.add_router("/orders/cancel_order", "modules.orders.cancel_order.endpoint.router")
api.add_router("/payments/show_payment", "modules.payments.show_payment.endpoint.router")
# routers:end
