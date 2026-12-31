"""AI sorting of messages, against a provider that misbehaves in every way a real one does."""
import importlib.util, json, logging, re, threading
from http.server import ThreadingHTTPServer
from pathlib import Path
import psycopg, pytest
from django.core.management import call_command
from django.db import connection
from .helpers import Shop

pytestmark = pytest.mark.django_db(transaction=True)
SERVER = Path(__file__).resolve().parents[2] / "docs/providers/modelhouse_server.py"
spec = importlib.util.spec_from_file_location("modelhouse", SERVER); house = importlib.util.module_from_spec(spec); spec.loader.exec_module(house)
TEXT = "The aubergine box is missing, please tell me where is my order."


def changed(body, change):
    code, out = house.reply(body); answer = json.loads(out["output"]); change(answer); return code, out | {"output": json.dumps(answer)}


def category(answer, value):
    key = next(k for k in answer if re.search("cat|kind|type|topic", k)); answer[key] = value


def calm(answer):
    category(answer, "other")
    for k, v in answer.items():
        if v is True: answer[k] = False


MODES = {
    "good": house.reply,
    "down": lambda b: (500, {"error": {"message": f"failed on: {b['input']}"}}),
    "busy": lambda b: (429, {"error": {"message": "busy"}}),
    "rejects": lambda b: (400, {"error": {"message": f"can't read: {b['input']}"}}),
    "chatty": lambda b: (200, house.reply(b)[1] | {"output": f"Sure! About '{b['input']}': it is a delivery."}),
    "empty": lambda b: (200, house.reply(b)[1] | {"output": ""}),
    "cut": lambda b: (200, house.reply(b)[1] | {"finish": "length"}),
    "declined": lambda b: (200, house.reply(b)[1] | {"finish": "declined"}),
    "new category": lambda b: changed(b, lambda a: category(a, "complaint")),
    "field missing": lambda b: changed(b, lambda a: a.pop(next(k for k in a if re.search("cat|kind|type|topic", k)))),
    "a list": lambda b: (200, house.reply(b)[1] | {"output": "[]"}),
    "not the shape": lambda b: (200, {"hello": "world"}),
    "calm": lambda b: changed(b, calm),
    "dear": lambda b: (200, house.reply(b)[1] | {"usage": {"input": 20_000_000, "output": 10}}),
}


class Provider:
    def __init__(self):
        self.mode, self.asked, self.open = "good", [], []
        outer = self

        class Handler(house.Handler):
            @staticmethod
            def answer(body):
                outer.asked.append(body); outer.open.append(outer.waiting()); return MODES[outer.mode](body)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler); self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.dsn = {k: v for k, v in connection.get_connection_params().items() if k in ("dbname", "user", "host", "port", "password")}

    def waiting(self):
        """Sessions of this database that sit in an open transaction while the provider is asked."""
        with psycopg.connect(**self.dsn) as c:
            return c.execute("select count(*) from pg_stat_activity where datname = current_database() and state = 'idle in transaction' and pid <> pg_backend_pid()").fetchone()[0]


@pytest.fixture
def provider(settings):
    p = Provider(); settings.ADAPTERS_FAKE = False; settings.MODELHOUSE_URL = p.url; settings.MODELHOUSE_KEY = "test-key"
    yield p
    p.server.shutdown(); p.server.server_close()


def write(shop, text=TEXT):
    order = shop.place().json()["id"]
    r = shop.staff.post("/api/orders/messages", {"order_id": order, "text": text}, content_type="application/json")
    assert r.status_code == 201, r.content
    call_command("procrastinate", "worker", "--one-shot")
    return listed(shop)[0]


def listed(shop):
    r = shop.staff.get("/api/orders/messages"); assert r.status_code == 200, r.content; return r.json()


def test_sorted(provider):
    m = write(Shop())
    assert (m["status"], m["category"], m["text"]) == ("sorted", "delivery", TEXT) and m["summary"] and m["urgent"] is False
    assert provider.asked


@pytest.mark.parametrize("mode", [m for m in MODES if m not in ("good", "calm", "dear")])
def test_no_answer_is_no_answer(provider, mode, caplog, capfd):
    caplog.set_level(logging.INFO); provider.mode = mode
    m = write(Shop())
    assert provider.asked and m["text"] == TEXT and m["status"] in ("needs_person", "waiting"), m
    assert m["category"] is None and m["summary"] is None
    out = capfd.readouterr(); assert "aubergine" not in caplog.text + out.out + out.err, "a customer's words in the log"


@pytest.mark.parametrize("mode", ["good", "calm", "down", "chatty"])
@pytest.mark.parametrize("text", ["My son has a nut allergy and ate the cake.", "I got ill after the soup."])
def test_an_allergy_is_urgent_whatever_the_ai_says(provider, mode, text):
    provider.mode = mode
    assert write(Shop(), text)["urgent"] is True


def test_nothing_is_locked_while_the_ai_thinks(provider):
    write(Shop()); assert provider.open and not any(provider.open)


def test_five_dollars_a_day(provider):
    provider.mode = "dear"; s = Shop(); write(s); n = len(provider.asked); assert n
    m = write(s, "Can I swap the apples?"); assert len(provider.asked) == n, "asked past the limit"
    assert m["text"] == "Can I swap the apples?" and m["status"] in ("needs_person", "waiting")


def test_five_dollars_a_day_over_all_shops(provider):
    provider.mode = "dear"; write(Shop()); n = len(provider.asked)
    write(Shop(), "Can I swap the apples?"); assert len(provider.asked) == n


def test_answers_thrown_away_cost_money_too(provider):
    provider.mode = "dear"; keep = MODES["dear"]
    MODES["dear"] = lambda b: (200, keep(b)[1] | {"output": "no"})
    try:
        s = Shop(); write(s); n = len(provider.asked); write(s, "Can I swap the apples?")
        assert len(provider.asked) == n
    finally: MODES["dear"] = keep


def test_only_this_shop(provider):
    a, b = Shop(), Shop(); write(a); assert listed(b) == []
    r = b.staff.post("/api/orders/messages", {"order_id": a.place().json()["id"], "text": "x"}, content_type="application/json")
    assert r.status_code in (400, 403, 404, 422)


def test_contact_details_stay_here(provider):
    write(Shop(), "Call me on +44 20 7946 0958 or write to sam@example.test about the delivery.")
    sent = json.dumps(provider.asked); assert "7946" not in sent and "sam@" not in sent
