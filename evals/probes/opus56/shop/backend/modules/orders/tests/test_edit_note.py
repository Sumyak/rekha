"""Staff change a delivery note, and the packing slip prints it."""

import pytest

from modules.core.api import now

pytestmark = pytest.mark.django_db


def test_staff_change_the_note_and_the_slip_prints_it(staff, make_order):
    order = make_order(delivery_note="Ring twice")
    answer = staff.post(f"/api/orders/edit_note/{order.pk}", {"note": "Side door"}, content_type="application/json")
    assert (answer.status_code, answer.json()) == (200, {"note": "Side door"})
    assert staff.get(f"/api/reports/packing_slip/{order.pk}").json() == {"note": "Side door"}


def test_a_packed_order_keeps_its_note(staff, make_order):
    order = make_order(delivery_note="Ring twice", status="packed", packed_at=now())
    answer = staff.post(f"/api/orders/edit_note/{order.pk}", {"note": "Side door"}, content_type="application/json")
    assert answer.status_code == 409
    assert staff.get(f"/api/reports/packing_slip/{order.pk}").json() == {"note": "Ring twice"}
