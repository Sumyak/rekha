"""Close booking: the use case, and the feature's entry point. A flow across modules lives in this feature's
`workflow.py`, and this file calls it."""

from modules.bookings.close_booking import workflow


def close(booking_id: int) -> None:
    """Close the booking: its charge and its fee are taken together, or neither is."""
    workflow.close_booking(booking_id=booking_id)
