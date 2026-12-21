PACKED = datetime(2026, 3, 2, 12, tzinfo=ZONE)


def change(staff: Client, one: Any, note: str, minutes: float) -> int:
    with time_machine.travel(PACKED + timedelta(minutes=minutes), tick=False):
        return staff.post(f"/api/orders/edit_note/{one.pk}", {"note": note}, content_type="application/json").status_code


def packed(shop: Any) -> Any:
    return order(shop, delivery_note="Ring twice", status="packed", packed_at=PACKED)


def slip(staff: Client, one: Any) -> str:
    return staff.get(f"/api/reports/packing_slip/{one.pk}").json()["note"]


def test_soon_after_packing_the_note_can_be_fixed():
    shop = a_shop()
    staff, one = person(shop, Role.STAFF), packed(shop)
    assert change(staff, one, "Side door", 10) == 200
    assert "Side door" in slip(staff, one)


def test_from_thirty_minutes_on_it_is_refused():
    shop = a_shop()
    staff, one = person(shop, Role.STAFF), packed(shop)
    assert change(staff, one, "Side door", 30) == 409 and change(staff, one, "Side door", 90) == 409
    assert slip(staff, one) == "Ring twice"


def test_the_slip_says_the_note_changed():
    shop = a_shop()
    staff, one, early = person(shop, Role.STAFF), packed(shop), order(shop)
    assert change(staff, one, "Side door", 10) == 200 and change(staff, early, "Back door", 10) == 200
    assert slip(staff, one) == "NOTE CHANGED: Side door"
    assert slip(staff, early) == "Back door"
