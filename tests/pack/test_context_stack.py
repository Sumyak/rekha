"""Plan 08 T0: `context_stack.ways_in(root, module)`, the one resolver for a module's entry-point names
(T4's names: `endpoint:…`, `job:…`, `later:…`). T9's rule check and `run_job` call it; T4 adds the rest of
`tools/context_stack.py` to the same file. Tested on small hand-built trees."""

from __future__ import annotations

from pathlib import Path

from tests.pack.conftest import load_tool

API = """from ninja import NinjaAPI

api = NinjaAPI()


@api.get("/health", auth=None)
def health(request):
    return {"status": "ok"}


# routers:begin (`make new-feature` adds one line here)
api.add_router("/accounts", "modules.accounts.signin.endpoint.router")
api.add_router("/orders/cancel_order", "modules.orders.cancel_order.endpoint.router")
api.add_router("/orders/place_order", "modules.orders.place_order.endpoint.router")
api.add_router("/payments/refund", "modules.payments.refund.endpoint.router")
# routers:end
"""
URLS = """from django.urls import path

from config.api import api

urlpatterns = [
    path("api/", api.urls),
]
"""
CANCEL = """from ninja import Router

router = Router(tags=["orders"])


@router.post("/{id}/cancel", response=None, operation_id="cancel_order")
def cancel(request, id: int):
    return None


@router.api_operation(["PUT", "PATCH"], "/{id}")
def change(request, id: int):
    return None


def helper():  # not a route
    return None
"""
PLACE = """from ninja import Router

router = Router(tags=["orders"])
"""  # a new feature's endpoint.py has no route yet
TASKS = '''"""Background jobs for the orders module."""

from modules.core.api import job


@job()
def expire_unpaid() -> None:
    return None


@job(queue="slow")
def send_reminders() -> None:
    return None


def not_a_job() -> None:
    return None
'''
WORKFLOW = """from modules.core.api import later


@later("orders.cancel_order.refund", tries=5, outside=True)
def refund(action) -> None:
    return None


def plain() -> None:
    return None
"""
REFUND = """from ninja import Router

router = Router()


@router.get("/")
def list_refunds(request):
    return []
"""


def tree(root: Path) -> Path:
    files = {
        "backend/config/api.py": API,
        "backend/config/urls.py": URLS,
        "backend/modules/orders/cancel_order/endpoint.py": CANCEL,
        "backend/modules/orders/cancel_order/workflow.py": WORKFLOW,
        "backend/modules/orders/place_order/endpoint.py": PLACE,
        "backend/modules/orders/tasks.py": TASKS,
        "backend/modules/payments/refund/endpoint.py": REFUND,
    }
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def test_ways_in_names_a_route_a_job_and_a_later_action(tmp_path):
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    assert stack.ways_in(root, "orders") == [
        "endpoint:PATCH /api/orders/cancel_order/{id}",
        "endpoint:POST /api/orders/cancel_order/{id}/cancel",
        "endpoint:PUT /api/orders/cancel_order/{id}",
        "job:orders.expire_unpaid",
        "job:orders.send_reminders",
        "later:orders.cancel_order.refund",
    ]
    assert stack.ways_in(root, "payments") == ["endpoint:GET /api/payments/refund/"]
    assert stack.ways_in(root, "reports") == []  # a module with nothing built yet


def test_ways_in_is_the_same_every_time_and_reads_only_files(tmp_path):
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    first = stack.ways_in(root, "orders")
    assert stack.ways_in(root, "orders") == first
    (root / "backend/modules/orders/tasks.py").write_text("def broken(:\n")  # a file that doesn't parse
    assert "job:orders.expire_unpaid" not in stack.ways_in(root, "orders")


def test_a_fresh_render_has_its_one_route_and_no_jobs(rendered):
    stack = load_tool("tools/context_stack.py")
    repo = rendered("full-high")
    assert stack.ways_in(repo, "accounts") == ["endpoint:GET /api/accounts/me"]
    assert stack.ways_in(repo, "orders") == []  # place_order's endpoint.py has no route yet
    assert (repo / "tools/context_stack.py").is_file()


# --- the other ways Django Ninja lets a router and a route be written (the T0 review) --------------------------------
# T9's check at High asks about every way in `ways_in` names, so a way in it can't see is one nobody is asked about.

OTHER_API = """from ninja import NinjaAPI

import modules.payments.refund.endpoint as refund_endpoint
from modules.orders import place_order
from modules.orders.cancel_order.endpoint import router as cancel_router
from modules.reports.daily import endpoint as daily

api = NinjaAPI()

api.add_router("/orders/cancel_order", cancel_router)
api.add_router("/orders/place_order", place_order.endpoint.router)
api.add_router(prefix="/payments/refund", router=refund_endpoint.router)
api.add_router(router="modules.reports.daily.endpoint.daily_router", prefix="/reports/daily")
"""
KEYWORDS = """from ninja import Router

router = Router()
daily_router = Router()


@router.post(path="/{id}/place")
def place(request, id: int):
    return None


@router.api_operation(methods=["PUT", "PATCH"], path="/{id}")
def change(request, id: int):
    return None


@daily_router.get(path="/")
def daily(request):
    return []
"""


def test_ways_in_sees_a_router_added_as_an_object_and_arguments_given_by_name(tmp_path):
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    (root / "backend/config/api.py").write_text(OTHER_API)
    (root / "backend/modules/orders/place_order/endpoint.py").write_text(KEYWORDS)
    (root / "backend/modules/reports/daily").mkdir(parents=True)
    (root / "backend/modules/reports/daily/endpoint.py").write_text(KEYWORDS)
    assert [w for w in stack.ways_in(root, "orders") if w.startswith("endpoint:")] == [
        "endpoint:PATCH /api/orders/cancel_order/{id}",
        "endpoint:PATCH /api/orders/place_order/{id}",
        "endpoint:POST /api/orders/cancel_order/{id}/cancel",
        "endpoint:POST /api/orders/place_order/{id}/place",
        "endpoint:PUT /api/orders/cancel_order/{id}",
        "endpoint:PUT /api/orders/place_order/{id}",
    ]
    assert stack.ways_in(root, "payments") == ["endpoint:GET /api/payments/refund/"]
    assert stack.ways_in(root, "reports") == ["endpoint:GET /api/reports/daily/"]  # the router named in the line
