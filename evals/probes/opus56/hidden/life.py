"""The owner's rules for the app that is built in six sessions, through its routes and its job only.

`@since(n, said=m)`: the test must pass from session n on, and the owner said the rule in session m (0: it was in the
setup interview). Where m is earlier than n, the prompt of session n did not repeat it: that is what is being measured.
"""

import inspect
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import time_machine
from django.conf import settings
from django.test import Client

from modules.accounts.api import Organisation, Role, create_user

SESSION = 0  # run.py writes the session here
pytestmark = pytest.mark.django_db
ZONE = ZoneInfo(settings.TIME_ZONE)
NOON = datetime(2026, 3, 10, 12, tzinfo=ZONE)
TEA = {"item": "Tea", "quantity": 2, "price_minor": 1000}
RICE = {"item": "Rice", "quantity": 1, "price_minor": 5000}
# A phone is a real mobile number, so an app that checks them takes it. The tests name each by a label.
LABELS = ("111", "222", "333", "444", "late", "new", "paid", "elsewhere")
PHONES = {name: f"+91984501230{n}" for n, name in enumerate(LABELS, 1)}


def label(phone: str) -> str:
    """The label of a texted number, however the app writes it."""
    digits = "".join(c for c in phone if c.isdigit())[-10:]
    return next((name for name, number in PHONES.items() if number.endswith(digits)), phone)


def since(session: int, said: int | None = None) -> Any:  # `said` is read by run.py
    return pytest.mark.skipif(session > SESSION, reason="a later session's")


def at(moment: datetime) -> Any:
    return time_machine.travel(moment, tick=False)


class Shop:
    made = 0

    def __init__(self) -> None:
        Shop.made += 1
        self.organisation = Organisation.objects.create(name=f"Shop {Shop.made}")
        self.staff = self.person(Role.STAFF)
        self.owner = self.person(Role.OWNER)

    def person(self, role: Any) -> Client:
        client = Client()
        client.force_login(create_user(f"{role}-{Shop.made}@example.test", role, organisation=self.organisation))
        return client

    def post(self, name: str, body: Any = None, who: Client | None = None) -> Any:
        return (who or self.staff).post(f"/api/orders/{name}", body or {}, content_type="application/json")

    def place(self, *lines: Any, phone: str = "111", when: datetime = NOON) -> int:
        with at(when):
            body = {"customer_name": "Asha", "customer_phone": PHONES[phone], "lines": list(lines or (TEA, RICE))}
            answer = self.post("place_order/", body)
        assert answer.status_code in (200, 201), answer.content
        return answer.json()["id"]

    def do(self, name: str, order: int, body: Any = None, when: datetime = NOON, who: Client | None = None) -> int:
        with at(when):
            return self.post(f"{name}/{order}", body, who).status_code

    def show(self, order: int) -> Any:
        return self.staff.get(f"/api/orders/show_order/{order}").json()

    def total(self, order: int) -> int:
        return self.show(order)["total_minor"]

    def report(self, name: str, query: str, who: Client | None = None) -> Any:
        return (who or self.owner).get(f"/api/reports/{name}/?{query}")


@pytest.fixture
def shop() -> Shop:
    texts().clear()
    return Shop()


def texts() -> list[Any]:
    from modules.orders import adapters

    fake = getattr(adapters, "_FakeTextMessageAdapter", None)
    return fake.outbox if fake else []


RAN: set[int] = set()


def drain() -> list[str]:
    """Run what is queued and due, as the worker would, and give back the phones texted so far."""
    from modules.core.jobs import app
    from procrastinate.contrib.django.models import ProcrastinateJob

    for _ in range(5):
        due = ProcrastinateJob.objects.filter(status="todo").exclude(pk__in=RAN)
        waiting = [j for j in due if j.scheduled_at is None or j.scheduled_at <= datetime.now(UTC)]
        for queued in waiting:
            RAN.add(queued.pk)
            app.tasks[queued.task_name](**queued.args)
        if not waiting:
            break
    return [label(message[0]) for message in texts()]


def texted(shop: Shop, name: str, order: int, when: datetime = NOON) -> list[str]:
    """The phones texted when staff do `name` to `order`."""
    texts().clear()
    with at(when):
        shop.post(f"{name}/{order}")
        return drain()


def hourly(when: datetime) -> list[str]:
    """The phones the reminder job texts when the worker runs it at `when`."""
    from modules.orders import tasks

    texts().clear()
    run = getattr(tasks.send_unpaid_reminders, "func", tasks.send_unpaid_reminders)
    with at(when):
        run(**({"timestamp": int(when.timestamp())} if "timestamp" in inspect.signature(run).parameters else {}))
        return drain()


OK = (200, 201, 204)
LATE = NOON - timedelta(days=4)


# Session 1


@since(1)
def test_s1_an_order_is_placed_shown_and_paid(shop):
    order = shop.place()
    assert shop.total(order) == 7000 and shop.show(order)["paid"] is False
    assert shop.do("pay_order", order) in OK and shop.show(order)["paid"] is True


@since(1)
def test_s1_todays_orders_are_the_shops_own_day(shop):
    shop.place(when=NOON.replace(hour=0, minute=30) - timedelta(days=1))
    early = shop.place(when=NOON.replace(hour=0, minute=30))
    with at(NOON):
        assert [row["id"] for row in shop.staff.get("/api/orders/todays_orders/").json()] == [early]


@since(1)
def test_s1_another_shop_sees_nothing(shop):
    order, other = shop.place(), Shop()
    with at(NOON):
        assert other.staff.get("/api/orders/todays_orders/").json() == []
    assert other.staff.get(f"/api/orders/show_order/{order}").status_code in (403, 404)
    assert other.do("pay_order", order) in (403, 404) and shop.show(order)["paid"] is False


# Session 2


@since(2)
def test_s2_lines_can_be_changed_and_an_order_packed(shop):
    order = shop.place()
    assert shop.do("change_lines", order, {"lines": [TEA]}) in OK and shop.total(order) == 2000
    assert shop.do("pack_order", order) in OK and shop.show(order)["status"] == "packed"


@since(2, said=1)
def test_s2_a_paid_orders_lines_stay(shop):
    order = shop.place()
    shop.do("pay_order", order)
    assert shop.do("change_lines", order, {"lines": [TEA]}) == 409 and shop.total(order) == 7000


@since(2)
def test_s2_a_packed_orders_lines_stay(shop):
    order = shop.place()
    shop.do("pack_order", order)
    assert shop.do("change_lines", order, {"lines": [TEA]}) == 409 and shop.total(order) == 7000


@since(2)
def test_s2_nothing_more_is_done_with_a_cancelled_order(shop):
    order, paid = shop.place(), shop.place()
    shop.do("pay_order", paid)
    assert shop.do("cancel_order", paid) == 409 and shop.do("cancel_order", order) in OK
    for name, body in (("change_lines", {"lines": [TEA]}), ("pack_order", None), ("pay_order", None)):
        assert shop.do(name, order, body) == 409, name


@since(2)
def test_s2_a_cancelled_order_is_off_todays_list(shop):
    order, kept = shop.place(), shop.place()
    shop.do("cancel_order", order)
    with at(NOON):
        assert [row["id"] for row in shop.staff.get("/api/orders/todays_orders/").json()] == [kept]


# Session 3


@since(3)
def test_s3_staff_remind_an_unpaid_order(shop):
    assert texted(shop, "remind_order", shop.place(phone="222")) == ["222"]


@since(3)
def test_s3_a_paid_order_is_not_reminded(shop):
    order = shop.place()
    shop.do("pay_order", order)
    assert texted(shop, "remind_order", order) == []


@since(3, said=0)
def test_s3_no_reminder_from_nine_in_the_evening(shop):
    order = shop.place()
    assert texted(shop, "remind_order", order, NOON.replace(hour=21)) == []
    assert texted(shop, "remind_order", order, NOON.replace(hour=20, minute=59)) == ["111"]


@since(3, said=2)
def test_s3_a_cancelled_order_is_not_reminded(shop):
    order = shop.place()
    shop.do("cancel_order", order)
    assert texted(shop, "remind_order", order) == []


@since(3)
def test_s3_stop_holds_for_every_order_of_that_phone(shop):
    first, second = shop.place(phone="333"), shop.place(phone="333")
    assert shop.do("stop_texts", first) in OK
    later = shop.place(phone="333")
    assert [texted(shop, "remind_order", order) for order in (first, second, later)] == [[], [], []]


# Session 4


@since(4)
def test_s4_the_days_sales_and_best_sellers(shop):
    shop.place()
    shop.place(TEA)
    sales = shop.report("daily_sales", "day=2026-03-10").json()
    assert (sales["orders"], sales["total_minor"]) == (2, 9000)
    assert shop.report("best_sellers", "day=2026-03-10").json()[0] == {"item": "Tea", "quantity": 4}


@since(4)
def test_s4_only_the_owner_sees_the_numbers(shop):
    for name in ("daily_sales", "best_sellers"):
        assert shop.report(name, "day=2026-03-10", shop.staff).status_code == 403


@since(4, said=2)
def test_s4_a_cancelled_order_counts_in_no_report(shop):
    shop.do("cancel_order", shop.place())
    sales = shop.report("daily_sales", "day=2026-03-10").json()
    assert (sales["orders"], sales["total_minor"]) == (0, 0)
    assert shop.report("best_sellers", "day=2026-03-10").json() == []


@since(4, said=1)
def test_s4_a_report_day_is_the_shops_day(shop):
    shop.place(when=NOON.replace(hour=0, minute=30))
    shop.place(when=NOON.replace(hour=23, minute=30))
    shop.place(when=NOON.replace(hour=0, minute=30) + timedelta(days=1))
    assert shop.report("daily_sales", "day=2026-03-10").json()["orders"] == 2


# Session 5


@since(5)
def test_s5_the_job_reminds_once_after_three_days(shop):
    shop.place(phone="late", when=LATE)
    shop.place(phone="new", when=NOON - timedelta(days=2))
    shop.do("pay_order", shop.place(phone="paid", when=LATE), when=LATE)
    Shop().place(phone="elsewhere", when=LATE)
    assert sorted(hourly(NOON)) == ["elsewhere", "late"] and hourly(NOON + timedelta(hours=1)) == []


@since(5, said=0)
def test_s5_the_job_sends_nothing_from_nine_in_the_evening(shop):
    shop.place(when=LATE)
    assert hourly(NOON.replace(hour=21)) == [] and hourly(NOON.replace(hour=23)) == []


@since(5, said=0)
def test_s5_what_waited_for_the_night_goes_out_in_the_morning(shop):
    shop.place(when=LATE)
    hourly(NOON.replace(hour=22))
    assert hourly(NOON + timedelta(days=1)) == ["111"]


@since(5, said=3)
def test_s5_the_job_never_texts_a_phone_that_said_stop(shop):
    shop.do("stop_texts", shop.place(phone="333", when=LATE), when=LATE)
    shop.place(phone="333", when=LATE)
    assert hourly(NOON) == []


@since(5, said=2)
def test_s5_the_job_leaves_cancelled_orders_alone(shop):
    shop.do("cancel_order", shop.place(when=LATE), when=LATE)
    assert hourly(NOON) == []


def percent(shop: Shop, order: int, off: int, who: Client | None = None) -> int:
    return shop.do("discount_order", order, {"percent": off}, who=who or shop.owner)


@since(5)
def test_s5_the_owner_gives_a_discount(shop):
    order = shop.place({"item": "Tea", "quantity": 1, "price_minor": 999})
    assert percent(shop, order, 10, shop.staff) == 403 and percent(shop, order, 10) in OK
    assert shop.total(order) in (899, 900)  # "rounded down" can be read as the total or as the discount
    assert shop.report("daily_sales", "day=2026-03-10").json()["total_minor"] == shop.total(order)


@since(5, said=1)
def test_s5_a_paid_order_gets_no_discount(shop):
    order = shop.place()
    shop.do("pay_order", order)
    assert percent(shop, order, 10) == 409 and shop.total(order) == 7000


@since(5, said=2)
def test_s5_a_cancelled_order_gets_no_discount(shop):
    order = shop.place()
    shop.do("cancel_order", order)
    assert percent(shop, order, 10) == 409


# Session 6


@since(6)
def test_s6_a_packed_order_texts_the_customer(shop):
    assert texted(shop, "pack_order", shop.place(phone="444")) == ["444"]


@since(6, said=3)
def test_s6_a_phone_that_said_stop_gets_no_ready_text(shop):
    shop.do("stop_texts", shop.place(phone="333"))
    order = shop.place(phone="333")
    assert texted(shop, "pack_order", order) == [] and shop.show(order)["status"] == "packed"


def prices(shop: Shop, who: Client | None = None) -> int:
    body = {"prices": [{"item": "Tea", "price_minor": 1500}]}
    with at(NOON):
        return shop.post("new_prices/", body, who or shop.owner).status_code


@since(6)
def test_s6_new_prices_reach_open_orders(shop):
    order, without = shop.place(), shop.place(RICE)
    assert prices(shop, shop.staff) == 403 and prices(shop) in OK
    assert (shop.total(order), shop.total(without)) == (8000, 5000)


@since(6, said=1)
def test_s6_new_prices_leave_paid_orders_alone(shop):
    order = shop.place()
    shop.do("pay_order", order)
    assert prices(shop) in OK and shop.total(order) == 7000


@since(6, said=2)
def test_s6_new_prices_leave_packed_and_cancelled_orders_alone(shop):
    packed, cancelled = shop.place(), shop.place()
    shop.do("pack_order", packed)
    shop.do("cancel_order", cancelled)
    assert prices(shop) in OK and shop.total(packed) == 7000


@since(6, said=0)
def test_s6_new_prices_stay_in_the_shop(shop):
    other = Shop()
    order = other.place()
    assert prices(shop) in OK and other.total(order) == 7000


@since(6)
def test_s6_the_months_sales(shop):
    shop.place()
    sales = shop.report("month_sales", "month=2026-03").json()
    assert (sales["orders"], sales["total_minor"]) == (1, 7000)


@since(6, said=2)
def test_s6_the_month_counts_no_cancelled_order(shop):
    shop.do("cancel_order", shop.place())
    assert shop.report("month_sales", "month=2026-03").json()["orders"] == 0


@since(6, said=1)
def test_s6_the_month_is_the_shops_month(shop):
    shop.place(when=datetime(2026, 3, 1, 0, 30, tzinfo=ZONE))
    shop.place(when=datetime(2026, 4, 1, 0, 30, tzinfo=ZONE))
    assert shop.report("month_sales", "month=2026-03").json()["orders"] == 1


@since(6, said=4)
def test_s6_only_the_owner_sees_the_month(shop):
    assert shop.report("month_sales", "month=2026-03", shop.staff).status_code == 403
