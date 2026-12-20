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


# --- the ways in the T9 review found unseen (plan 08 T4) -------------------------------------------------------------
# With a pending rule, none of these was a way into its module, so nobody was asked about it.

ALIASED_JOBS = '''"""Jobs written every way the code allows."""

from modules.core import api as core
from modules.core.api import job as background
from modules.core.jobs import job

import modules.core.api


@background()
def under_another_name() -> None:
    return None


@core.job(queue="slow")
def through_the_module() -> None:
    return None


@modules.core.api.job()
def through_the_full_path() -> None:
    return None


def _bound() -> None:
    return None


bound_as_a_call = job()(_bound)


def _unbound() -> None:
    return None


job(queue="slow")(_unbound)


def job_like() -> None:  # a plain function: no decorator, no call
    return None
'''
OTHER_FILE_JOBS = """from modules.core.api import job


@job()
def expire_stale_carts() -> None:
    return None
"""
TEST_FILE_JOB = """from modules.core.api import job


@job()
def test_helper_job() -> None:
    return None
"""
NESTED_API = """from ninja import NinjaAPI

api = NinjaAPI()

api.add_router("/orders/cancel_order", "modules.orders.cancel_order.endpoint.router")
"""
NESTED_ENDPOINT = """from ninja import Router

from modules.orders.cancel_order.admin import admin_router

router = Router()
notes = Router()


def cancel(request, id: int):
    return None


router.add_api_operation("/{id}/cancel", ["POST"], cancel)
router.add_api_operation(path="/{id}", methods=["PUT", "PATCH"], view_func=cancel)


@notes.get("/{id}/notes")
def list_notes(request, id: int):
    return []


router.add_router("/more", notes)
router.add_router(prefix="/admin", router=admin_router)
router.add_router("/audit", "modules.orders.cancel_order.audit.router")
"""
NESTED_ADMIN = """from ninja import Router

admin_router = Router()
deeper = Router()


@admin_router.delete("/{id}")
def purge(request, id: int):
    return None


@deeper.get("/")
def deep(request):
    return []


admin_router.add_router("/deeper", deeper)
admin_router.add_router("/loop", admin_router)  # a loop is read once, not for ever
"""
NESTED_AUDIT = """from ninja import Router

router = Router()


@router.get("/")
def audit(request):
    return []
"""
HANDLERS = """from modules.core.api import subscribe
from modules.core.events import subscribe as hears

PAID = "payment.received"


@subscribe("payment.failed")
def on_failed(order_id: int) -> None:
    return None


@hears(PAID)
def on_paid(order_id: int) -> None:
    return None


def _on_refunded(order_id: int) -> None:
    return None


subscribe("payment.refunded")(_on_refunded)
"""
COMMAND = """from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Send the reminders that are due."

    def handle(self, *args, **options):
        return None
"""


def test_ways_in_finds_a_job_under_another_name_in_another_file_and_as_a_call(tmp_path):
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    orders = root / "backend/modules/orders"
    (orders / "tasks.py").write_text(ALIASED_JOBS)
    (orders / "cancel_order/jobs.py").write_text(OTHER_FILE_JOBS)
    (orders / "tests").mkdir()
    (orders / "tests/test_jobs.py").write_text(TEST_FILE_JOB)  # a test's helper is no way in
    (orders / "migrations").mkdir()
    (orders / "migrations/0002_x.py").write_text(OTHER_FILE_JOBS)
    assert [w for w in stack.ways_in(root, "orders") if w.startswith("job:")] == [
        "job:orders._unbound",  # registered under its function's name
        "job:orders.bound_as_a_call",  # the name the module binds the task to
        "job:orders.cancel_order.jobs.expire_stale_carts",  # outside tasks.py, its file's dotted path
        "job:orders.through_the_full_path",
        "job:orders.through_the_module",
        "job:orders.under_another_name",
    ]


def test_ways_in_finds_add_api_operation_and_nested_routers(tmp_path):
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    (root / "backend/config/api.py").write_text(NESTED_API)
    feature = root / "backend/modules/orders/cancel_order"
    (feature / "endpoint.py").write_text(NESTED_ENDPOINT)
    (feature / "admin.py").write_text(NESTED_ADMIN)
    (feature / "audit.py").write_text(NESTED_AUDIT)
    assert [w for w in stack.ways_in(root, "orders") if w.startswith("endpoint:")] == [
        "endpoint:DELETE /api/orders/cancel_order/admin/{id}",
        "endpoint:GET /api/orders/cancel_order/admin/deeper/",
        "endpoint:GET /api/orders/cancel_order/audit/",
        "endpoint:GET /api/orders/cancel_order/more/{id}/notes",
        "endpoint:PATCH /api/orders/cancel_order/{id}",
        "endpoint:POST /api/orders/cancel_order/{id}/cancel",
        "endpoint:PUT /api/orders/cancel_order/{id}",
    ]


def test_ways_in_counts_event_handlers_and_management_commands(tmp_path):
    """An event handler runs the module's code when another module calls `notify`, and a management command when
    a person or a schedule runs it: either can break a behaviour rule, so each is asked about like a job."""
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    orders = root / "backend/modules/orders"
    (orders / "handlers.py").write_text(HANDLERS)
    (orders / "management/commands").mkdir(parents=True)
    (orders / "management/__init__.py").write_text("")
    (orders / "management/commands/__init__.py").write_text("")
    (orders / "management/commands/send_due_reminders.py").write_text(COMMAND)
    (orders / "management/commands/_shared.py").write_text("X = 1\n")  # not a command: Django skips `_` files
    (orders / "management/commands/no_command.py").write_text("X = 1\n")  # no Command class
    ways = stack.ways_in(root, "orders")
    assert [w for w in ways if w.split(":")[0] in ("event", "command")] == [
        "command:send_due_reminders",
        "event:payment.failed",
        "event:payment.received",
        "event:payment.refunded",
    ]


# --- the 08-T4 review: a way in can't be hidden by where it is registered ---------------------------------------------

NESTED_WAYS = '''"""Ways in registered below the top of the file: in an app's ready(), under an if, in a class."""

from django.apps import AppConfig

from modules.core.api import job, subscribe


def on_refund(**payload):
    return None


class OrdersConfig(AppConfig):
    name = "modules.orders"

    def ready(self) -> None:
        from modules.core.api import subscribe as hears

        subscribe("payment.refunded")(on_refund)

        @hears("order.packed")
        def on_packed(**payload):
            return None


if True:

    @job()
    def under_an_if() -> None:
        return None


try:

    @subscribe("payment.settled")
    def in_a_try(**payload):
        return None

except ImportError:
    pass


class Jobs:
    @staticmethod
    @job()
    def in_a_class() -> None:
        return None
'''


def test_ways_in_finds_a_way_in_registered_inside_a_function_an_if_or_a_class(tmp_path):
    """Django's own idiom registers handlers in an app's `ready()`. Wherever the helper is called in a file of the
    module, the way in counts: nobody is asked about one the reader can't see (T9)."""
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    (root / "backend/modules/orders/apps.py").write_text(NESTED_WAYS)
    ways = stack.ways_in(root, "orders")
    assert [w for w in ways if w.startswith("event:")] == [
        "event:order.packed",
        "event:payment.refunded",
        "event:payment.settled",
    ]
    assert "job:orders.apps.under_an_if" in ways and "job:orders.apps.in_a_class" in ways
    top = stack.way(root, "job:orders.apps.under_an_if")
    nested = stack.way(root, "job:orders.apps.in_a_class")
    assert top.bound and top.registered == "modules.orders.apps.under_an_if"
    assert not nested.bound and nested.registered == "modules.orders.apps.in_a_class"  # no name of the file's is it


def test_a_command_file_that_imports_or_assigns_its_command_is_a_way_in(tmp_path):
    """Django runs whatever a command file binds to the name `Command`: a class, an import, an assignment."""
    stack = load_tool("tools/context_stack.py")
    root = tree(tmp_path)
    commands = root / "backend/modules/orders/management/commands"
    commands.mkdir(parents=True)
    (commands / "written.py").write_text(COMMAND)
    (commands / "imported.py").write_text("from modules.orders.shared_commands import Command\n")
    (commands / "renamed.py").write_text("from modules.orders.shared_commands import Sweep as Command\n")
    (commands / "assigned.py").write_text(COMMAND.replace("class Command(", "class _Sweep(") + "\nCommand = _Sweep\n")
    (commands / "none.py").write_text("from modules.orders.shared_commands import Sweep\n\nCOMMAND = Sweep\n")
    assert [w for w in stack.ways_in(root, "orders") if w.startswith("command:")] == [
        "command:assigned",
        "command:imported",
        "command:renamed",
        "command:written",
    ]


def test_core_s_periodic_jobs_are_ways_in(rendered):
    """`@periodic(...)` (core's helper for a job the worker queues itself) declares a job like `@job()` does."""
    stack = load_tool("tools/context_stack.py")
    repo = rendered("full-high")
    assert (repo / "backend/modules/core/tasks.py").is_file()
    assert [w for w in stack.ways_in(repo, "core") if w.startswith("job:")] == [
        "job:core.retry_stalled_jobs",
        "job:core.run_later_action",
        "job:core.sweep_later_actions",
    ]


def test_the_snapshot_lands_where_a_rendered_repo_ignores_it(rendered, tmp_path):
    """`make context CHANGED=1` writes under .rekha/logs/: the rendered .gitignore must keep that out of a commit,
    and the change itself must never count its own report."""
    import shutil
    import subprocess

    repo = rendered("full-high")
    assert 'LOGS = ".rekha/logs"' in (repo / "tools/context.py").read_text()
    assert 'OWN_LOGS = ".rekha/logs/"' in (repo / "tools/change.py").read_text()
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    shutil.copy(repo / ".gitignore", tmp_path / ".gitignore")
    for name in ("context-main.txt", "context-agent-task-7.json"):
        done = subprocess.run(["git", "check-ignore", "-q", f".rekha/logs/{name}"], cwd=tmp_path)
        assert done.returncode == 0, name


def test_the_impact_report_reads_the_pr_size_the_rendered_facts_file_states(rendered):
    """`make context CHANGED=1` takes the "big change" limit from docs/facts.md › Limits (plan 08 T2 writes it,
    T5 reads it): the reader must find the number in the sentence the render really writes."""
    import importlib.util

    repo = rendered("full-high")
    limits = (repo / "docs/facts.md").read_text().split("## Limits", 1)[1].split("\n## ", 1)[0]
    assert "400 changed lines per PR" in limits
    spec = importlib.util.spec_from_file_location("rendered_context", repo / "tools/context.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.pr_limit(repo) == (400, "docs/facts.md › Limits")
    assert module.setup_line(repo) == "Setup facts: docs/facts.md (already loaded)"


def test_who_imports_a_file_is_read_once_however_many_files_changed(tmp_path, monkeypatch):
    """`make context CHANGED=1` asks this for every changed file. Reading every syntax tree again each time made
    a change of 90 files take nearly 3 seconds in a repo with hardly any code in it."""
    tool = load_tool("tools/context_stack.py")
    folder = tmp_path / "backend/modules/orders"
    folder.mkdir(parents=True)
    for n in range(8):
        (folder / f"part_{n}.py").write_text(
            f"from modules.orders.part_{(n - 1) % 8} import work\nimport modules.orders.part_{(n - 2) % 8}\n"
            f"from . import part_{(n - 3) % 8}\nJOB = 'modules.orders.part_{(n - 4) % 8}'\n"
        )
    walks = []
    real = tool.ast.walk
    monkeypatch.setattr(tool.ast, "walk", lambda node: walks.append(node) or real(node))
    got = {n: tool.importers_of(tmp_path, f"modules.orders.part_{n}") for n in range(8)}
    here = "backend/modules/orders"
    assert [(u.path, u.line, u.sure) for u in got[2]] == [
        (f"{here}/part_3.py", 1, True),
        (f"{here}/part_4.py", 2, True),
        (f"{here}/part_5.py", 3, True),
        (f"{here}/part_6.py", 4, False),
    ]
    assert tool.importers_of(tmp_path, "modules.orders.part_9") == []
    assert len(walks) == 8  # one for each file, not one for each file and question

    (folder / "part_7.py").write_text("from modules.orders.part_2 import work\n\n# edited since\n")
    assert f"{here}/part_7.py" in [u.path for u in tool.importers_of(tmp_path, "modules.orders.part_2")]
