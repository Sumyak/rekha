"""Send reminder: the use case."""

from modules.core.api import now
from modules.orders.adapters import TextMessageAdapter
from modules.orders.models import Order

TEXT = "A reminder from your shop: your order is waiting for payment."


def send(order: Order) -> None:
    """Text the customer that `order` is waiting for payment."""
    TextMessageAdapter.build().send(order.customer_phone, TEXT, idempotency_key=f"reminder:{order.pk}")
    order.reminded_at = now()
    order.save(update_fields=["reminded_at"])
