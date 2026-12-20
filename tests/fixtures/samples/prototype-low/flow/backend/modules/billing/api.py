"""The billing module's public functions: the only file other modules import from `billing`."""

from modules.billing.models import Charge

__all__ = ["charge", "charges", "fee"]


def charge(booking_id: int) -> None:
    """Take the booking's amount (a local write)."""
    Charge.objects.create(booking_id=booking_id, kind="charge")


def fee(booking_id: int) -> None:
    """Take the booking's fee (a local write)."""
    Charge.objects.create(booking_id=booking_id, kind="fee")


def charges() -> list[tuple[int, str]]:
    """Every charge, oldest first: (booking, kind)."""
    return list(Charge.objects.order_by("pk").values_list("booking_id", "kind"))
