"""Close booking: the HTTP side. Parse the request, call the service, return the answer. No logic here."""

from django.http import HttpRequest
from ninja import Router

from modules.accounts.api import Role, require_role
from modules.bookings.close_booking import service

router = Router(tags=["bookings"])


@router.post("/{booking_id}", auth=require_role(Role.OWNER))
def close(request: HttpRequest, booking_id: int) -> dict[str, bool]:
    service.close(booking_id)
    return {"closed": True}
