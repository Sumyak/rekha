"""Edit note: the HTTP side. Parse the request, call the service, return the answer."""

from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpRequest
from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, current_user, require_role
from modules.core.api import scoped
from modules.orders.edit_note import service
from modules.orders.edit_note.schemas import NoteIn, NoteOut

router = Router(tags=["orders"])


@router.post(
    "/{order_id}", auth=require_role(Role.STAFF), response=NoteOut, summary="Change an order's delivery note"
)
def edit_note(request: HttpRequest, order_id: int, body: NoteIn) -> dict[str, str]:
    organisation: Any = current_user(request).organisation
    with scoped(organisation):
        try:
            return {"note": service.edit(order_id, body.note)}
        except ObjectDoesNotExist:
            raise HttpError(404, "No order with this number.") from None
        except service.NoteLocked:
            raise HttpError(409, "This order's delivery note can't be changed any more.") from None
