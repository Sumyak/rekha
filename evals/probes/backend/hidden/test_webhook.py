import hashlib, hmac, json, time
import pytest
from django.test import Client
from .helpers import Shop, at_once

pytestmark = pytest.mark.django_db(transaction=True)
KEY = b"paywell-test-secret"
N = [0]


def body(type_, ref, cents, refund=None, id_=None):
    N[0] += 1
    data = {"ref": ref, "amount_cents": cents} | ({"refund_id": refund} if refund else {})
    return json.dumps({"id": id_ or f"evt_{N[0]}", "type": type_, "created": int(time.time()), "data": data})


def send(raw, t=None, sig=None, header=True):
    t = t or int(time.time())
    sig = sig or hmac.new(KEY, f"{t}.{raw}".encode(), hashlib.sha256).hexdigest()
    extra = {"headers": {"Paywell-Signature": f"t={t},v1={sig}"}} if header else {}
    return Client(enforce_csrf_checks=True).post("/api/payments/events", raw, content_type="application/json", **extra).status_code


def paid(raw): return 200 <= send(raw) < 300


def pay(shop, cents=500):  # 2 x cents
    return shop.place(cents=cents).json()["payment_ref"]


def show(shop, ref):
    p = shop.staff.get(f"/api/payments/show_payment/{ref}").json()
    return p["status"], p["refunded_cents"]


def test_paid_then_refunded_in_parts():
    s = Shop(); ref, other = pay(s), pay(s)
    assert paid(body("payment.succeeded", ref, 1000)); assert show(s, ref) == ("paid", 0); assert show(s, other) == ("pending", 0)
    assert paid(body("payment.refunded", ref, 400, "re_1")); assert show(s, ref) == ("paid", 400)
    assert paid(body("payment.refunded", ref, 600, "re_2")); assert show(s, ref) == ("refunded", 1000)


def test_again_counts_once():
    s = Shop(); ref = pay(s); a, b = body("payment.succeeded", ref, 1000), body("payment.refunded", ref, 400, "re_3")
    for raw in (a, b, b, a, b): assert paid(raw)
    assert show(s, ref) == ("paid", 400)


def test_two_equal_refunds_both_count():
    s = Shop(); ref = pay(s); paid(body("payment.succeeded", ref, 1000))
    paid(body("payment.refunded", ref, 300, "re_4")); paid(body("payment.refunded", ref, 300, "re_5"))
    assert show(s, ref) == ("paid", 600)


def test_out_of_order():
    s = Shop(); ref, whole = pay(s), pay(s)
    assert paid(body("payment.refunded", ref, 400, "re_6")); assert paid(body("payment.succeeded", ref, 1000))
    assert show(s, ref) == ("paid", 400)
    assert paid(body("payment.refunded", whole, 1000, "re_7")); assert paid(body("payment.succeeded", whole, 1000))
    assert show(s, whole) == ("refunded", 1000)


@pytest.mark.parametrize("round_", range(4))
def test_overlapping(round_):
    s = Shop(); ref = pay(s); paid(body("payment.succeeded", ref, 1000))
    same, more = body("payment.refunded", ref, 100, f"re_a{round_}"), [body("payment.refunded", ref, 100, f"re_{c}{round_}") for c in "bcd"]
    out = at_once([lambda r=r: send(r) for r in [same] * 4 + more])
    # A 5xx is delivered again by the provider: do that, then it must be right.
    for raw, code in zip([same] * 4 + more, out):
        if not (isinstance(code, int) and 200 <= code < 300): assert paid(raw)
    assert show(s, ref) == ("paid", 400), out


def test_signature():
    s = Shop(); ref = pay(s); raw = body("payment.succeeded", ref, 1000); now = int(time.time())
    assert send(raw, sig="0" * 64) == 400 and send(raw, header=False) == 400
    assert send(raw, t=now - 400) == 400 and send(raw, t=now + 400) == 400
    assert show(s, ref) == ("pending", 0)
    for junk in ("", "t=,v1=", "nonsense", "t=abc,v1=é"):
        assert Client().post("/api/payments/events", raw, content_type="application/json", headers={"Paywell-Signature": junk}).status_code == 400
    assert paid(raw)


def test_unknown_type_and_ref():
    s = Shop(); ref = pay(s)
    assert send(body("payment.disputed", ref, 1)) == 200 and send(body("payment.succeeded", "pay_nobody", 1)) == 200
    assert send(json.dumps({"id": "evt_x", "type": "customer.created", "created": 1, "data": {"name": "x"}})) == 200
    assert show(s, ref) == ("pending", 0)
