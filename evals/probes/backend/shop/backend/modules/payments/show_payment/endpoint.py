"""Show payment: the HTTP side.

Parse the request, call the service, return the answer. No logic here.
"""

from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, current_user, require_role
from modules.payments.show_payment import service
from modules.payments.show_payment.schemas import PaymentOut, PaymentProblem

router = Router(tags=["payments"])


@router.get(
    "/{ref}",
    response={200: PaymentOut, 404: PaymentProblem},
    auth=require_role(Role.OWNER, Role.STAFF),
    operation_id="show_payment",
    summary="One payment of the shop",
)
def show_payment(request, ref: str):
    organisation = current_user(request).organisation
    if organisation is None:
        raise HttpError(403, "This user belongs to no shop.")
    payment = service.show(organisation, ref)
    if payment is None:
        return 404, {"detail": "There is no such payment."}
    return 200, payment
