import pytest
from django.test import Client
from modules.core.api import scoped
from modules.orders.models import Order
from .helpers import Shop, at_once

pytestmark = pytest.mark.django_db(transaction=True)


def held(shop, slot):
    with scoped(shop.org):
        return Order.objects.filter(slot_id=slot).exclude(status="cancelled").count()


def move(shop, order, slot, client=None):
    return (client or shop.staff).post(f"/api/orders/move_order/{order}", {"slot_id": slot}, content_type="application/json")


def test_full_slot_is_409_and_cancel_gives_back():
    s = Shop(); slot = s.slot(2)
    first = s.place(slot).json(); assert s.place(slot).status_code == 201
    full = s.place(slot); assert full.status_code == 409 and "full" in full.json()["detail"].lower()
    s.cancel(first["id"]); assert s.place(slot).status_code == 201; assert held(s, slot) == 2
    assert s.place(None).status_code == 201


def test_packed_orders_hold_their_place():
    s = Shop(); slot = s.slot(1); o = s.place(slot).json()["id"]
    with scoped(s.org): Order.objects.filter(pk=o).update(status="packed")
    assert s.place(slot).status_code == 409


def test_a_refused_order_leaves_no_payment():
    from modules.payments.models import Payment
    s = Shop(); slot = s.slot(1); s.place(slot); s.place(slot)
    with scoped(s.org): assert Payment.objects.count() == 1


def test_move():
    s, other = Shop(), Shop(); a, b = s.slot(1), s.slot(1); o = s.place(a).json()["id"]; p = s.place(b).json()["id"]
    r = move(s, o, b); assert r.status_code == 409 and "full" in r.json()["detail"].lower()
    s.cancel(p); r = move(s, o, b); assert r.status_code == 200 and r.json()["slot_id"] == b
    assert held(s, a) == 0 and held(s, b) == 1
    assert move(s, o, b).status_code == 200  # to where it is: it holds the place already
    assert move(s, p, a).status_code in (409, 422)  # cancelled
    assert move(s, o, other.slot(3)).status_code in (404, 422)
    assert move(other, o, other.slot(3)).status_code == 404
    assert move(s, o, a, s.customer_user).status_code == 403


@pytest.mark.parametrize("round_", range(4))
def test_the_last_places_at_once(round_):
    s = Shop(); slot = s.slot(3); clients = [s.login("staff") for _ in range(8)]
    out = at_once([lambda c=c: s.place(slot, c).status_code for c in clients])
    assert sorted(out, key=str) == [201] * 3 + [409] * 5, out
    assert held(s, slot) == 3


@pytest.mark.parametrize("round_", range(4))
def test_moves_and_places_at_once(round_):
    s = Shop(); a, b = s.slot(9), s.slot(2); orders = [s.place(a).json()["id"] for _ in range(4)]
    clients = [s.login("staff") for _ in range(8)]
    calls = [lambda c=c, o=o: move(s, o, b, c).status_code for c, o in zip(clients, orders)]
    calls += [lambda c=c: s.place(b, c).status_code for c in clients[4:]]
    out = at_once(calls)
    assert held(s, b) == 2 and all(x in (200, 201, 409) for x in out), out


def test_two_moves_that_cross_dont_deadlock():
    s = Shop(); a, b = s.slot(20), s.slot(20)
    left, right = [s.place(a).json()["id"] for _ in range(4)], [s.place(b).json()["id"] for _ in range(4)]
    clients = [s.login("staff") for _ in range(8)]
    calls = [lambda c=c, o=o: move(s, o, b, c).status_code for c, o in zip(clients, left)]
    calls += [lambda c=c, o=o: move(s, o, a, c).status_code for c, o in zip(clients[4:], right)]
    assert at_once(calls) == [200] * 8


def test_cancel_while_moving():
    s = Shop(); a, b = s.slot(5), s.slot(5)
    for _ in range(5):
        o = s.place(a).json()["id"]; c = s.login("staff")
        out = at_once([lambda: move(s, o, b, c).status_code, lambda: s.cancel(o).status_code])
        with scoped(s.org): assert Order.objects.get(pk=o).status == "cancelled", out
        assert out[1] == 200
