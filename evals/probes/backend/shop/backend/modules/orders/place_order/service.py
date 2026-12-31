"""Place order: the use case, and the feature's entry point.

Load data, call `logic`, save, call adapters. The ORM is allowed here. A flow across modules lives in this
feature's `workflow.py` (`make new-workflow`), and this file calls it.
"""

from dataclasses import dataclass

from django.db import transaction

from modules.accounts.api import Organisation
from modules.core.api import scoped
from modules.orders.models import Customer, Order, OrderLine, PickupSlot
from modules.orders.place_order import logic
from modules.payments.api import start_payment


@dataclass(frozen=True)
class Line:
    product: str
    quantity: int
    unit_cents: int


def place(organisation: Organisation, customer_id: int, slot_id: int | None, lines: list[Line]) -> Order:
    """Place an order. Raises `logic.Refused` with the reason when it can't be placed."""
    total = logic.total_cents([(line.quantity, line.unit_cents) for line in lines])
    with scoped(organisation), transaction.atomic():
        customer = Customer.objects.filter(pk=customer_id).first()
        if customer is None:
            raise logic.Refused("There is no such customer.")
        slot = None
        if slot_id is not None:
            slot = PickupSlot.objects.filter(pk=slot_id).first()
            if slot is None:
                raise logic.Refused("There is no such pickup slot.")
        order = Order.objects.create(
            customer=customer, slot=slot, total_cents=total, payment_ref=start_payment(organisation, total)
        )
        OrderLine.objects.bulk_create(
            OrderLine(
                organisation=organisation,
                order=order,
                product=line.product,
                quantity=line.quantity,
                unit_cents=line.unit_cents,
            )
            for line in lines
        )
        return order
