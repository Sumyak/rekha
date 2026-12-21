"""Edit note: the use case."""

from modules.orders.edit_note import logic
from modules.orders.models import Order


class NoteLocked(Exception):
    """The order's delivery note can't be changed any more."""


def edit(order_id: int, note: str) -> str:
    """Change the delivery note of an order in the organisation in scope."""
    order = Order.objects.get(pk=order_id)
    if not logic.may_edit(order.status):
        raise NoteLocked
    order.delivery_note = note
    order.save(update_fields=["delivery_note"])
    return order.delivery_note


def note_for_slip(order_id: int) -> str:
    """The delivery note as the packing slip prints it."""
    return Order.objects.get(pk=order_id).delivery_note
