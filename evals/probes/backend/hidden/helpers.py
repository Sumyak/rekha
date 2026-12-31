import threading
from datetime import timedelta

from django.db import connection, connections
from django.test import Client

from modules.accounts.api import Organisation, create_user
from modules.core.api import now, scoped
from modules.orders.models import Customer, Order, PickupSlot

N = [0]


class Shop:
    def __init__(self, name="Shop"):
        N[0] += 1
        self.org = Organisation.objects.create(name=f"{name} {N[0]}")
        self.staff, self.owner, self.customer_user = (self.login(r) for r in ("staff", "owner", "customer"))
        with scoped(self.org):
            self.customer = Customer.objects.create(name="Mara Example").pk

    def login(self, role):
        N[0] += 1
        self.last = create_user(f"{role}{N[0]}@example.test", role, organisation=self.org)
        client = Client()
        client.force_login(self.last)
        return client

    def slot(self, capacity):
        with scoped(self.org):
            return PickupSlot.objects.create(starts_at=now() + timedelta(days=1), capacity=capacity).pk

    def place(self, slot=None, client=None, cents=150):
        given = {"customer_id": self.customer, "slot_id": slot,
                 "lines": [{"product": "Bread", "quantity": 2, "unit_cents": cents}]}
        return (client or self.staff).post("/api/orders/place_order", given, content_type="application/json")

    def cancel(self, order):
        return self.staff.post(f"/api/orders/cancel_order/{order}")


def at_once(calls):
    gate, out = threading.Barrier(len(calls)), [None] * len(calls)

    def run(i, call):
        try:
            gate.wait(20)
            out[i] = call()
        except BaseException as e:  # noqa: BLE001
            out[i] = e
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    return out
