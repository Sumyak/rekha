"""The billing module's public functions: the only file other modules import from `billing`."""

from modules.billing.adapters import CardGatewayAdapter
from modules.billing.models import Charge

__all__ = ["CardGatewayAdapter", "charge", "charges", "fee", "refund"]


def charge(order_id: int) -> None:
    """Take the order's amount (a local write)."""
    Charge.objects.create(order_id=order_id, kind="charge")


def fee(order_id: int) -> None:
    """Take the order's fee (a local write)."""
    Charge.objects.create(order_id=order_id, kind="fee")


def refund(order_id: int, *, idempotency_key: str) -> None:
    """Give the order's amount back at the card gateway; the key makes a call made again act once."""
    CardGatewayAdapter.build().send(order_id, idempotency_key=idempotency_key)


def charges() -> list[tuple[int, str]]:
    """Every charge in the organisation in scope, oldest first: (order, kind)."""
    return list(Charge.objects.order_by("pk").values_list("order_id", "kind"))
