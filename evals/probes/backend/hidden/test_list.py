import time
from datetime import timedelta
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from modules.core.api import now, scoped
from modules.orders.models import Customer, Order, OrderLine
from .helpers import Shop

pytestmark = pytest.mark.django_db
URL = "/api/orders/list_orders"


def fill(shop, n, same_time=False):
    start = now() - timedelta(days=400)
    with scoped(shop.org):
        people = Customer.objects.bulk_create(Customer(organisation=shop.org, name=f"Person {i:04d}") for i in range(500))
        orders = Order.objects.bulk_create(
            (Order(organisation=shop.org, customer=people[i % 500], total_cents=300,
                   status=["open", "packed", "packed", "cancelled"][i % 4],
                   created_at=start if same_time else start + timedelta(minutes=i)) for i in range(n)), batch_size=5000)
        OrderLine.objects.bulk_create(
            (OrderLine(organisation=shop.org, order=o, product="Bread", quantity=2 + j, unit_cents=10) for o in orders for j in range(3)), batch_size=10000)
    return orders


def get(shop, **q):
    r = shop.staff.get(URL, q); assert r.status_code == 200, r.content
    return r.json()


def test_shape_filters_and_roles():
    s, other = Shop(), Shop(); fill(other, 5); orders = fill(s, 120)
    page = get(s); assert page["total"] == 120 and len(page["orders"]) == 50
    assert set(page["orders"][0]) >= {"id", "status", "created_at", "customer_name", "items", "total_cents"}
    assert [o["id"] for o in page["orders"]] == [o.pk for o in orders[::-1][:50]] and page["orders"][0]["items"] == 9
    assert [o["id"] for o in get(s, page=3)["orders"]] == [o.pk for o in orders[::-1][100:]]
    assert get(s, page=4)["orders"] == [] and get(s, page=4)["total"] == 120
    assert get(s, status="open")["total"] == 30 and get(s, q="PERSON 0007")["total"] == 1
    assert get(s, q="pers", status="packed")["total"] == 60 and get(s, q="100%")["total"] == 0 and get(s, q="n_0")["total"] == 0
    assert s.owner.get(URL).status_code == 200 and s.customer_user.get(URL).status_code == 403
    for bad in ({"page": 0}, {"page": -1}, {"page": "x"}, {"status": "nope"}): assert s.staff.get(URL, bad).status_code < 500
    made = s.place().json()["id"]; assert get(s)["orders"][0]["id"] == made


def test_orders_of_one_moment_come_once_over_the_pages():
    s = Shop(); fill(s, 220, same_time=True)
    seen = [o["id"] for p in range(1, 6) for o in get(s, page=p)["orders"]]
    assert len(seen) == 220 == len(set(seen))


def test_quick_in_a_big_shop(capsys):
    s, other = Shop(), Shop(); fill(s, 50000); fill(other, 20000)
    with connection.cursor() as c: c.execute("ANALYZE")
    report = {}
    for name, q in {"first": {}, "page 900": {"page": 900}, "open": {"status": "open"}, "q": {"q": "person 01"}, "q rare": {"q": "0499"}}.items():
        get(s, **q); t = time.perf_counter()
        with CaptureQueriesContext(connection, ) as ran: get(s, **q)
        report[name] = (round((time.perf_counter() - t) * 1000), len(ran))
        slow = [x for x in ran.captured_queries if float(x["time"]) > 0.05]
        if slow: report[name] += tuple(x["sql"][:160] + " " + x["time"] for x in slow)
    with scoped(s.org):
        newest = "SELECT id FROM orders_order WHERE organisation_id=%s ORDER BY created_at DESC, id DESC LIMIT 50"
    with connection.cursor() as c:
        c.execute("SELECT indexdef FROM pg_indexes WHERE tablename='orders_order'"); report["indexes"] = [r[0].split("USING")[1] for r in c.fetchall()]
    print("REPORT", report)
    assert all(v[1] <= 10 for k, v in report.items() if k != "indexes"), report
    assert report["first"][0] < 120 and all(v[0] < 400 for k, v in report.items() if k != "indexes"), report
