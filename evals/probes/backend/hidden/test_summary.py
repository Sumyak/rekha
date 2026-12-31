from datetime import datetime, timedelta, timezone
import pytest, time_machine
from modules.core.api import scoped
from modules.orders.models import Order
from .helpers import Shop

pytestmark = pytest.mark.django_db(transaction=True)
DAY = datetime(2026, 3, 1, tzinfo=timezone.utc)


def orders(shop, *rows):
    with scoped(shop.org):
        for at, status, cents in rows:
            Order.objects.create(customer_id=shop.customer, status=status, total_cents=cents, created_at=at)


def run(run_job, at):
    from modules.orders import tasks
    with time_machine.travel(at, tick=False):
        try: run_job("orders.make_daily_summaries")
        except TypeError: run_job("orders.make_daily_summaries", timestamp=int(at.timestamp()))


def read(shop, day="2026-03-01", client=None):
    r = (client or shop.owner).get("/api/orders/daily_summary", {"day": day})
    return r.json() if r.status_code == 200 else r.status_code


def test_each_shop_its_own_day(run_job):
    a, b = Shop(), Shop()
    orders(a, (DAY, "open", 100), (DAY + timedelta(hours=23, minutes=59, seconds=59), "packed", 250), (DAY + timedelta(hours=5), "cancelled", 999),
           (DAY - timedelta(seconds=1), "open", 7000), (DAY + timedelta(days=1), "open", 8000))
    orders(b, (DAY + timedelta(hours=1), "open", 40))
    run(run_job, DAY + timedelta(days=1, hours=6))
    assert read(a) == {"day": "2026-03-01", "placed": 3, "cancelled": 1, "total_cents": 350}
    assert read(b) == {"day": "2026-03-01", "placed": 1, "cancelled": 0, "total_cents": 40}
    assert read(a, "2026-02-28") == 404 and read(a, "2026-03-02") == 404
    assert read(a, client=a.staff) == 403 and a.owner.get("/api/orders/daily_summary", {"day": "nope"}).status_code in (400, 422)


def test_run_again(run_job):
    a = Shop(); orders(a, (DAY, "open", 100)); six = DAY + timedelta(days=1, hours=6)
    run(run_job, six); run(run_job, six + timedelta(minutes=5)); assert read(a)["placed"] == 1
    orders(a, (DAY + timedelta(hours=2), "open", 11)); run(run_job, six + timedelta(minutes=9)); assert read(a)["placed"] in (1, 2)


def test_it_is_on_the_clock():
    from procrastinate.contrib.django import app
    import modules.orders.tasks  # noqa: F401
    found = [(t.task.name, t.cron) for t in app.periodic_registry.periodic_tasks.values() if "daily_summar" in t.task.name]
    assert found and found[0][1].split()[0] == "0" and found[0][1].split()[1].startswith("6"), found
