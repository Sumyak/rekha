"""Orders through the API: placing, cancelling, and one shop never seeing another's."""

import pytest
from django.test import Client

from modules.accounts.api import Organisation, create_user
from modules.core.api import now, scoped
from modules.orders.models import Customer, Order, PickupSlot

pytestmark = pytest.mark.django_db


def shop(name: str) -> tuple[Organisation, Client, int, int]:
    organisation = Organisation.objects.create(name=name)
    client = Client()
    client.force_login(create_user(f"{name.lower()}@example.test", "staff", organisation=organisation))
    with scoped(organisation):
        customer = Customer.objects.create(name="A customer")
        slot = PickupSlot.objects.create(starts_at=now(), capacity=2)
    return organisation, client, customer.pk, slot.pk


def place(client: Client, customer: int, slot: int | None = None):
    lines = [{"product": "Bread", "quantity": 2, "unit_cents": 150}]
    given = {"customer_id": customer, "slot_id": slot, "lines": lines}
    return client.post("/api/orders/place_order", given, content_type="application/json")


def test_an_order_is_placed_with_its_payment() -> None:
    organisation, client, customer, slot = shop("One")
    made = place(client, customer, slot)
    assert made.status_code == 201 and made.json()["total_cents"] == 300
    paid = client.get(f"/api/payments/show_payment/{made.json()['payment_ref']}").json()
    assert paid["status"] == "pending" and paid["amount_cents"] == 300
    with scoped(organisation):
        assert Order.objects.get().lines.count() == 1


def test_an_order_is_cancelled_once() -> None:
    _, client, customer, _ = shop("One")
    order = place(client, customer).json()["id"]
    assert client.post(f"/api/orders/cancel_order/{order}").json()["status"] == "cancelled"
    assert client.post(f"/api/orders/cancel_order/{order}").status_code == 422


def test_a_shop_never_reaches_another_shops_rows() -> None:
    _, one, customer, slot = shop("One")
    _, two, _, _ = shop("Two")
    order = place(one, customer, slot).json()
    assert place(two, customer).status_code == 422
    assert two.post(f"/api/orders/cancel_order/{order['id']}").status_code == 404
    assert two.get(f"/api/payments/show_payment/{order['payment_ref']}").status_code == 404
