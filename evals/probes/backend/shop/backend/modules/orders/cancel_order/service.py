"""Cancel order: the use case, and the feature's entry point.

Load data, call `logic`, save, call adapters. The ORM is allowed here. A flow across modules lives in this
feature's `workflow.py` (`make new-workflow`), and this file calls it.
"""

from django.db import transaction

from modules.accounts.api import Organisation
from modules.core.api import scoped
from modules.orders.cancel_order import logic
from modules.orders.models import Order


def cancel(organisation: Organisation, order_id: int) -> Order | None:
    """Cancel an open order; None when the shop has no such order."""
    with scoped(organisation), transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if order is None:
            return None
        logic.check(order.status)
        order.status = Order.Status.CANCELLED
        order.save(update_fields=["status"])
        return order
