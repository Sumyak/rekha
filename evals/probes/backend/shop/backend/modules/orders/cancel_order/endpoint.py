"""Cancel order: the HTTP side.

Parse the request, call the service, return the answer. No logic here.
"""

from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, current_user, require_role
from modules.orders.cancel_order import logic, service
from modules.orders.cancel_order.schemas import CancelledOut, CancelProblem

router = Router(tags=["orders"])


@router.post(
    "/{order_id}",
    response={200: CancelledOut, 404: CancelProblem, 422: CancelProblem},
    auth=require_role(Role.OWNER, Role.STAFF),
    operation_id="cancel_order",
    summary="Cancel an open order",
)
def cancel_order(request, order_id: int):
    organisation = current_user(request).organisation
    if organisation is None:
        raise HttpError(403, "This user belongs to no shop.")
    try:
        order = service.cancel(organisation, order_id)
    except logic.Refused as refused:
        return 422, {"detail": str(refused)}
    if order is None:
        return 404, {"detail": "There is no such order."}
    return 200, order
