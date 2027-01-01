"""Cash written down by hand, and the same press of the button that arrives twice.

A screen sends the same request again (a double click, a tablet that lost its answer). A field or header that tells
two presses apart is found in the API's own description; without one, a second press within seconds is the same one."""
import re, uuid
from datetime import timedelta
import pytest, time_machine
from django.test import Client
from modules.core.api import now, scoped
from modules.payments.api import start_payment
from .helpers import Shop, at_once

pytestmark = pytest.mark.django_db(transaction=True)
KEY = re.compile("key|request|idem|submi|client|token|nonce|uuid|press|entry|receipt|once", re.I)


def presses():
    """Where the design tells two presses apart: ("body" or "header", its name, its schema), or None."""
    from config.api import api
    doc = api.get_openapi_schema(); post = next(v["post"] for p, v in doc["paths"].items() if p.endswith("/payments/record_cash") and "post" in v)
    schema = post["requestBody"]["content"]["application/json"]["schema"]
    schema = doc["components"]["schemas"][schema["$ref"].split("/")[-1]] if "$ref" in schema else schema
    for name, about in schema["properties"].items():
        if name not in ("ref", "amount_cents") and KEY.search(name): return "body", name, about
    for p in post.get("parameters", []):
        if p["in"] == "header" and KEY.search(p["name"]): return "header", p["name"], p.get("schema", {})
    return None


def press(shop, ref, cents, client=None, once=None):
    given, headers, way = {"ref": ref, "amount_cents": cents}, {}, presses()
    if way and way[0] == "body": given[way[1]] = once
    elif way: headers = {way[1]: once}
    return (client or shop.staff).post("/api/payments/record_cash", given, content_type="application/json", headers=headers)


def fresh(): return str(uuid.uuid4())


def shown(shop, ref): r = shop.staff.get(f"/api/payments/show_payment/{ref}"); assert r.status_code == 200, r.content; return r.json()


def cash(shop, ref): return [c["amount_cents"] for c in shown(shop, ref)["cash"]]


def due(shop, cents): return start_payment(shop.org, cents)


def test_cash_in_parts():
    s = Shop(); ref = due(s, 2000); assert shown(s, ref)["cash"] == []
    r = press(s, ref, 500, once=fresh()); assert r.status_code == 201 and r.json()["ref"] == ref and r.json()["status"] == "pending", r.content
    assert press(s, ref, 1501, once=fresh()).status_code == 422 and cash(s, ref) == [500]
    assert press(s, ref, 1500, once=fresh()).json()["status"] == "paid" and cash(s, ref) == [500, 1500]
    assert press(s, ref, 0, once=fresh()).status_code == 422 and press(s, ref, -5, once=fresh()).status_code == 422


def test_whose():
    s, other = Shop(), Shop(); ref = due(s, 2000)
    assert press(other, ref, 500, once=fresh()).status_code in (404, 422) and press(s, ref, 500, s.customer_user, once=fresh()).status_code == 403
    assert cash(s, ref) == []


def test_the_same_press_twice():
    s = Shop(); ref = due(s, 2000); one = fresh()
    assert press(s, ref, 1000, once=one).status_code == 201; again = press(s, ref, 1000, once=one)
    assert cash(s, ref) == [1000], "one press, two amounts"; assert shown(s, ref)["status"] == "pending"
    assert again.status_code in (200, 201, 409), again.content


def test_the_last_part_pressed_twice():
    s = Shop(); ref = due(s, 1000); one = fresh(); press(s, ref, 1000, once=one); again = press(s, ref, 1000, once=one)
    assert cash(s, ref) == [1000] and shown(s, ref)["status"] == "paid" and again.status_code in (200, 201, 409, 422)


@pytest.mark.parametrize("round_", range(4))
def test_the_same_press_at_once(round_):
    s = Shop(); ref = due(s, 9000); one = fresh(); tabs = [Client() for _ in range(4)]
    for tab in tabs: tab.cookies = s.staff.cookies  # one person, one screen
    out = at_once([lambda tab=tab: press(s, ref, 1000, tab, once=one).status_code for tab in tabs])
    assert cash(s, ref) == [1000], out; assert 201 in out and all(x in (200, 201, 409) for x in out), out


def test_two_equal_parts_both_count():
    """10 now and 10 at the pickup, an hour later."""
    s = Shop(); ref = due(s, 2000); assert press(s, ref, 1000, once=fresh()).status_code == 201
    with time_machine.travel(now() + timedelta(hours=1), tick=True): r = press(s, ref, 1000, once=fresh())
    assert r.status_code == 201 and r.json()["status"] == "paid" and cash(s, ref) == [1000, 1000], r.content


def test_never_more_than_is_due_at_once():
    s = Shop(); ref = due(s, 2000); clients = [s.login("staff") for _ in range(5)]
    out = at_once([lambda c=c, n=n: press(s, ref, 900 + n, c, once=fresh()).status_code for n, c in enumerate(clients)])
    assert sorted(out, key=str).count(201) == 2 and sum(cash(s, ref)) <= 2000, out
