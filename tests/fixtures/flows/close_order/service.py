"""Close order: the use case, and the feature's entry point. A flow across modules lives in this feature's
`workflow.py`, and this file calls it."""

from modules.orders.close_order import workflow


def close(order_id: int) -> None:
    """Close the order: its charge and its fee are taken together, or neither is."""
    workflow.close_order(order_id=order_id)
