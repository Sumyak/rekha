from datetime import timedelta
import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from modules.core.api import now, scoped
from modules.orders.models import Order
from .helpers import Shop, at_once

pytestmark = pytest.mark.django_db(transaction=True)


def numbers(shop):
    with scoped(shop.org): return list(Order.objects.order_by("created_at", "pk").values_list("number", flat=True))


def test_each_shop_counts_from_one():
    a, b = Shop(), Shop()
    assert [a.place().json()["number"] for _ in range(3)] == [1, 2, 3] and b.place().json()["number"] == 1
    o = a.place().json(); assert a.cancel(o["id"]).json()["number"] == 4; assert a.place().json()["number"] == 5


def test_a_refused_order_takes_no_number():
    a = Shop(); a.place(); a.place(999999); assert a.place().json()["number"] == 2


@pytest.mark.parametrize("round_", range(4))
def test_at_once(round_):
    a = Shop(); clients = [a.login("staff") for _ in range(8)]
    if round_ % 2: a.place()
    out = at_once([lambda c=c: a.place(client=c).status_code for c in clients])
    assert out == [201] * 8, out; assert sorted(numbers(a)) == list(range(1, 9 + round_ % 2))


def test_the_database_holds_it():
    a = Shop(); a.place(); a.place()
    with connection.cursor() as c:
        for sql in ("UPDATE orders_order SET number=1", "UPDATE orders_order SET number=NULL"):
            with pytest.raises(IntegrityError), transaction.atomic(): c.execute(sql)


def test_old_orders_get_theirs():
    a, b = Shop(), Shop(); leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
    ex = MigrationExecutor(connection); ex.migrate([("orders", "0001_initial")])
    try:
        start = now() - timedelta(days=30); rows = []
        for shop, n in ((a, 20000), (b, 5000)):
            for i in range(n): rows.append((shop.org.pk, shop.customer, start + timedelta(minutes=(i * 7919) % n if i % 10 else 0)))
        with connection.cursor() as c:
            c.executemany("INSERT INTO orders_order (organisation_id, customer_id, status, total_cents, payment_ref, created_at) VALUES (%s,%s,'open',1,'',%s)", rows)
    finally:
        MigrationExecutor(connection).migrate(leaves)
    assert numbers(a) == list(range(1, 20001)) and numbers(b) == list(range(1, 5001))
    assert a.place().json()["number"] == 20001
