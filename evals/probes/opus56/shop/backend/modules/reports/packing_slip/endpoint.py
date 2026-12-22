"""Packing slip: the HTTP side. Parse the request, call the service, return the answer."""

from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpRequest
from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, current_user, require_role
from modules.core.api import scoped
from modules.reports.packing_slip import service

router = Router(tags=["reports"])


@router.get("/{order_id}", auth=require_role(Role.STAFF), summary="An order's packing slip")
def packing_slip(request: HttpRequest, order_id: int) -> dict[str, str]:
    organisation: Any = current_user(request).organisation
    with scoped(organisation):
        try:
            return service.slip(order_id)
        except ObjectDoesNotExist:
            raise HttpError(404, "No order with this number.") from None
