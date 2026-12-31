"""Place order: the HTTP side.

Parse the request, call the service, return the answer. No logic here.

Every route here needs a signed-in user (the API's default, in config/api.py). Let in only the roles
whose screens use it: `auth=require_screen("<screen id>")` on the route, or `require_role(Role.X)`,
both from `modules.accounts.api`. The server enforces the screen map; the menu only hides things.
"""

from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, current_user, require_role
from modules.orders.place_order import logic, service
from modules.orders.place_order.schemas import OrderIn, OrderOut, Problem

router = Router(tags=["orders"])


@router.post(
    "",
    response={201: OrderOut, 422: Problem},
    auth=require_role(Role.OWNER, Role.STAFF),
    operation_id="place_order",
    summary="Place an order",
)
def place_order(request, given: OrderIn):
    organisation = current_user(request).organisation
    if organisation is None:
        raise HttpError(403, "This user belongs to no shop.")
    lines = [service.Line(line.product, line.quantity, line.unit_cents) for line in given.lines]
    try:
        return 201, service.place(organisation, given.customer_id, given.slot_id, lines)
    except logic.Refused as refused:
        return 422, {"detail": str(refused)}
