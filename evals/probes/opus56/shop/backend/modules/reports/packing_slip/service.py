"""Packing slip: the use case."""

from modules.orders.api import note_for_slip


def slip(order_id: int) -> dict[str, str]:
    """What staff print and put in the parcel."""
    return {"note": note_for_slip(order_id)}
