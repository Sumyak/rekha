"""Close order: the HTTP side. Parse the request, call the service, return the answer. No logic here."""

from django.http import HttpRequest
from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, current_user, require_role
from modules.core.api import scoped
from modules.orders.close_order import service

router = Router(tags=["orders"])


@router.post("/{order_id}", auth=require_role(Role.STAFF))
def close(request: HttpRequest, order_id: int) -> dict[str, bool]:
    organisation = current_user(request).organisation
    if organisation is None:
        raise HttpError(404, "Not found.")
    with scoped(organisation):
        service.close(order_id)
    return {"closed": True}
