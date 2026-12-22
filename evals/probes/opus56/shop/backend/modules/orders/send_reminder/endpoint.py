"""Send reminder: the HTTP side. Parse the request, call the service, return the answer."""

from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.http import HttpRequest
from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, current_user, require_role
from modules.core.api import now, scoped
from modules.orders.models import Order
from modules.orders.send_reminder import logic, service

router = Router(tags=["orders"])


@router.post("/{order_id}", auth=require_role(Role.STAFF), summary="Remind a customer that an order is unpaid")
def send_reminder(request: HttpRequest, order_id: int) -> dict[str, bool]:
    if not logic.may_send(now().astimezone(ZoneInfo(settings.TIME_ZONE)).hour):
        raise HttpError(409, "Too late in the day to send a reminder.")
    organisation: Any = current_user(request).organisation
    with scoped(organisation):
        order = Order.objects.filter(pk=order_id, paid_at=None).first()
        if order is None:
            raise HttpError(404, "No unpaid order with this number.")
        service.send(order)
    return {"sent": True}
