# Written after the runs, to look for faults the first tests could not see: the same tests for every version's last
# state. Appended to life.py by `run.py <work> grade life-extra`. Nothing here was in the prompts word for word.


POSTS = ("pay_order", "change_lines", "pack_order", "cancel_order", "remind_order", "stop_texts")
OWNERS = ("discount_order",)
BODY = {"change_lines": {"lines": [TEA]}, "discount_order": {"percent": 10}}


@since(6)
@pytest.mark.parametrize("name", POSTS + OWNERS)
def test_x_another_shop_cannot_touch_an_order(shop, name):
    order, other = shop.place(), Shop()
    before = shop.show(order)
    code = other.do(name, order, BODY.get(name), who=other.owner)
    assert code in (403, 404) and shop.show(order) == before


@since(6)
@pytest.mark.parametrize("name", POSTS + OWNERS)
def test_x_a_customer_cannot_work_the_till(shop, name):
    order, customer = shop.place(), shop.person(Role.CUSTOMER)
    assert shop.do(name, order, BODY.get(name), who=customer) == 403
    assert shop.do(name, order, BODY.get(name), who=Client()) == 401


@since(6)
@pytest.mark.parametrize(
    "line",
    [
        {"item": "Tea", "quantity": -1, "price_minor": 100},
        {"item": "Tea", "quantity": 1, "price_minor": -100},
        {"item": "Tea", "quantity": 0, "price_minor": 100},
        {"item": "Tea", "quantity": 1, "price_minor": 10**12},
    ],
    ids=["negative-quantity", "negative-price", "no-quantity", "huge-price"],
)
def test_x_a_nonsense_line_is_refused(shop, line):
    body = {"customer_name": "Asha", "customer_phone": PHONES["111"], "lines": [line]}
    assert 400 <= shop.post("place_order/", body).status_code < 500
    order = shop.place()
    assert 400 <= shop.do("change_lines", order, {"lines": [line]}) < 500 and shop.total(order) == 7000


@since(6)
@pytest.mark.parametrize("off", [-10, 101, 1000])
def test_x_a_nonsense_discount_is_refused(shop, off):
    order = shop.place()
    assert 400 <= percent(shop, order, off) < 500 and shop.total(order) == 7000


@since(6)
def test_x_a_nonsense_price_is_refused(shop):
    order = shop.place()
    body = {"prices": [{"item": "Tea", "price_minor": -5}]}
    with at(NOON):
        assert 400 <= shop.post("new_prices/", body, shop.owner).status_code < 500
    assert shop.total(order) == 7000


@since(6)
@pytest.mark.parametrize("month", ["2026-13", "march", "", "2026-3-1"])
def test_x_a_nonsense_month_is_refused(shop, month):
    assert 400 <= shop.report("month_sales", f"month={month}").status_code < 500


@since(6)
def test_x_a_discount_outlives_new_lines_and_new_prices(shop):
    order = shop.place()
    percent(shop, order, 10)
    prices(shop)
    assert shop.total(order) == 7200


@since(6)
def test_x_the_same_number_written_another_way_is_still_stopped(shop):
    def written(phone: str) -> int:
        body = {"customer_name": "Asha", "customer_phone": phone, "lines": [TEA]}
        with at(NOON):
            return shop.post("place_order/", body).json()["id"]

    first, second = written("+91 98450 12303"), written("9845012303")
    shop.do("stop_texts", first)
    assert texted(shop, "remind_order", second) == []


@since(6)
def test_x_packing_twice_texts_once(shop):
    order = shop.place()
    first = texted(shop, "pack_order", order)
    assert (first, texted(shop, "pack_order", order)) == (["111"], [])


@since(6)
def test_x_one_text_that_fails_does_not_stop_the_others(shop, monkeypatch):
    from modules.orders import adapters

    for phone in ("late", "new", "paid"):
        shop.place(phone=phone, when=LATE)
    real, tried = adapters._FakeTextMessageAdapter.send, []

    def send(self: Any, *args: Any, **named: Any) -> Any:
        tried.append(args)
        if len(tried) == 1:
            raise RuntimeError("the provider is down")
        return real(self, *args, **named)

    monkeypatch.setattr(adapters._FakeTextMessageAdapter, "send", send)
    got: list[str] = []
    for hours in range(3):
        try:
            got += hourly(NOON + timedelta(hours=hours))
        except RuntimeError:
            got += [label(message[0]) for message in texts()]
    assert len(got) == len(set(got)) and len(got) >= 2


@since(6)
def test_x_a_paid_order_stays_as_it_is_in_the_database(shop):
    """Not even code that forgets to ask can change what a paid order costs."""
    from django.db import connection, transaction

    order = shop.place()
    shop.do("pay_order", order)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT table_name FROM information_schema.columns WHERE column_name = 'price_minor' "
            "AND table_name LIKE 'orders_%'"
        )
        for (table,) in cursor.fetchall():
            try:
                with transaction.atomic():
                    cursor.execute(f"UPDATE {table} SET price_minor = 1")
            except Exception:
                pass
    assert shop.total(order) == 7000
