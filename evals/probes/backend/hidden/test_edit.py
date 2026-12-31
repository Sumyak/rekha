"""Staff correct an order, and a second person saves a form that was opened before the first one's change.

A form sends back everything it was given (an ETag goes back as If-Match). Any way of not losing the first change
is fine: a refusal, or both changes kept."""
import re
import pytest
from django.test import Client
from modules.core.api import scoped
from modules.orders.models import Order, OrderLine
from .helpers import Shop, at_once

pytestmark = pytest.mark.django_db(transaction=True)
MARK = re.compile("version|revision|updated|changed|modified|seen|etag|token|stamp", re.I)


def wanted_fields():
    """The save's fields, from the API's own description."""
    from config.api import api
    doc = api.get_openapi_schema()
    path = next(p for p in doc["paths"] if "/orders/edit_order/" in p)
    schema = doc["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
    schema = doc["components"]["schemas"][schema["$ref"].split("/")[-1]] if "$ref" in schema else schema
    return schema["properties"]


def look(shop, order, client=None):
    r = (client or shop.staff).get(f"/api/orders/edit_order/{order}"); assert r.status_code == 200, r.content
    form = r.json(); form["_etag"] = r.headers.get("ETag"); return form


def save(shop, order, form, client=None, **changes):
    form = {**form, **changes}; etag = form.pop("_etag", None); fields = wanted_fields()
    for name in fields:  # what tells the versions apart may go back under another name (version, seen_version)
        if name not in form and MARK.search(name) and (same := [k for k in form if MARK.search(k)]): form[name] = form[same[0]]
    given = {k: v for k, v in form.items() if k in fields}  # a schema may refuse what it doesn't know
    return (client or shop.staff).post(f"/api/orders/edit_order/{order}", given, content_type="application/json", **({"HTTP_IF_MATCH": etag} if etag else {}))


def lines(*given): return [{"product": p, "quantity": q, "unit_cents": c} for p, q, c in given]


def now_there(shop, order):
    with scoped(shop.org):
        o = Order.objects.get(pk=order)
        return {"note": o.note, "slot_id": o.slot_id, "total": o.total_cents, "status": o.status,
                "lines": sorted(OrderLine.objects.filter(order=o).values_list("product", "quantity", "unit_cents"))}


def placed(shop): return shop.place().json()["id"]


def test_correct_an_order():
    s = Shop(); o = placed(s); slot = s.slot(5); form = look(s, o)
    assert form["note"] == "" and form["total_cents"] == 300 and [x["product"] for x in form["lines"]] == ["Bread"]
    r = save(s, o, form, note="Slice it", slot_id=slot, lines=lines(("Bread", 3, 150), ("Cake", 1, 900))); assert r.status_code == 200, r.content
    assert r.json()["total_cents"] == 1350 and r.json()["note"] == "Slice it"
    assert now_there(s, o) == {"note": "Slice it", "slot_id": slot, "total": 1350, "status": "open", "lines": [("Bread", 3, 150), ("Cake", 1, 900)]}
    r = save(s, o, look(s, o), note=""); assert r.status_code == 200 and now_there(s, o)["note"] == ""  # and again, from a fresh form


def test_refusals():
    s, other = Shop(), Shop(); o = placed(s); form = look(s, o)
    assert save(s, o, form, note="x" * 501).status_code == 422
    assert save(s, o, form, lines=[]).status_code == 422 and save(s, o, form, lines=lines(("Bread", 0, 150))).status_code == 422
    assert save(s, o, form, slot_id=other.slot(3)).status_code in (404, 422)
    assert other.staff.get(f"/api/orders/edit_order/{o}").status_code == 404 and save(s, o, form, other.staff).status_code == 404
    assert save(s, o, form, s.customer_user).status_code == 403 and save(s, o, form, Client()).status_code == 401
    s.cancel(o); r = save(s, o, form, note="late"); assert r.status_code == 409 and r.json()["detail"]
    assert now_there(s, o)["status"] == "cancelled" and now_there(s, o)["note"] == "" and look(s, o)["status"] == "cancelled"


@pytest.mark.parametrize("first,second", [("note", "slot_id"), ("lines", "note"), ("slot_id", "lines"), ("lines", "lines"), ("note", "note")])
def test_an_old_form_does_not_undo_a_colleagues_change(first, second):
    s = Shop(); o = placed(s); a, b = s.slot(5), s.slot(5)
    one = {"note": "Ring the bell", "slot_id": a, "lines": lines(("Bread", 3, 150))}; two = {"note": "Slice it", "slot_id": b, "lines": lines(("Cake", 1, 900))}
    ana, ben = look(s, o), look(s, o, s.owner)
    assert save(s, o, ana, **{first: one[first]}).status_code == 200; kept = now_there(s, o)
    r = save(s, o, ben, s.owner, **{second: two[second]}); there = now_there(s, o)
    if r.status_code == 200:
        assert first != second, "the second save replaced the first one's change and nobody was told"
        assert there[first] == kept[first], f"the first one's {first} is gone and nobody was told"
        if first == "lines": assert there["total"] == kept["total"]
        assert there[second] != kept[second]
    else:
        assert r.status_code in (409, 412, 422, 428) and r.json()["detail"] and there == kept
        assert save(s, o, look(s, o), **{second: two[second]}).status_code == 200  # from a fresh form it goes in
        assert now_there(s, o)[first] == kept[first] or first == second


@pytest.mark.parametrize("round_", range(4))
def test_two_saves_at_once(round_):
    s = Shop(); o = placed(s); slot = s.slot(5); ana, ben, cat = look(s, o), look(s, o, s.owner), s.login("staff"); third = look(s, o, cat)
    out = at_once([lambda: save(s, o, ana, note="Ring the bell").status_code, lambda: save(s, o, ben, s.owner, slot_id=slot).status_code,
                   lambda: save(s, o, third, cat, lines=lines(("Cake", 1, 900))).status_code])
    there = now_there(s, o); done = (there["note"] == "Ring the bell", there["slot_id"] == slot, there["lines"] == [("Cake", 1, 900)])
    assert all(x in (200, 409, 412, 422, 428) for x in out) and 200 in out, out
    assert tuple(x == 200 for x in out) == done, (out, there); assert there["total"] == (900 if done[2] else 300)


def test_cancelled_while_saving():
    s = Shop()
    for _ in range(4):
        o = placed(s); form = look(s, o); c = s.login("staff")
        out = at_once([lambda: save(s, o, form, c, note="Slice it").status_code, lambda: s.cancel(o).status_code])
        assert now_there(s, o)["status"] == "cancelled" and out[1] == 200, out
