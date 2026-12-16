"""Small hand-built repos for `make context` (plan 08 T4 and T5): made-up shops, orders and refunds.

`small`: one module and nothing in it. `grown`: three modules of a shop with rules, decisions (one replaced, one
citing a rule the registry lacks), an exception, a parked question, callers, endpoints, jobs, events, a flow,
tests, a plan and a handoff. `huge`: `grown` with 200 decisions and 60 callers. `heavy_must_read`: `grown` with
40 rules on one module. Each is written by code, so the two big ones stay readable here; the outputs are pinned
by golden files in tests/fixtures/context/. `install_tools()` copies the scripts a rendered repo has."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import rekha

CORE_TOOLS = rekha.CORE / "templates" / "tools"
PACK_TOOLS = rekha.ROOT / "packs" / "django-react" / "templates" / "tools"
CHECKS = ("checklib.py", "registry.py", "exceptions.py", "report.py", "rule_test.py")


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def install_tools(root: Path) -> Path:
    """The scripts `make context` runs, where a rendered repo has them."""
    (root / "tools/checks").mkdir(parents=True, exist_ok=True)
    for name in ("context.py", "change.py", "decision.py"):
        shutil.copy(CORE_TOOLS / name, root / "tools" / name)
    for name in ("context_stack.py", "context_kinds.toml"):
        shutil.copy(PACK_TOOLS / name, root / "tools" / name)
    for name in CHECKS:
        shutil.copy(PACK_TOOLS / "checks" / name, root / "tools/checks" / name)
    return root


def context(root: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    """`make context` with these arguments (`--module orders`, `--changed`, ...)."""
    return subprocess.run(
        [sys.executable, "tools/context.py", *args], cwd=root, text=True, capture_output=True, timeout=timeout
    )


def rule_entry(rule_id: str, text: str, capability: str, *, planted: str = "none", extra: str = "") -> str:
    return (
        f"### {rule_id}: {text}\n- Capability: {capability}\n- Check: tools/checks/run.py\n"
        f"- Planted violation: {planted}\n- Why: the owner, decision 0001\n{extra}\n"
    )


RULES = [
    # (id, text, capability, planted, extra, source, state, waiting)
    (
        "R-NEVER-1",
        "Never call the payment provider outside payments",
        "banned-api (pattern `payment_provider`; allowed `backend/modules/payments/**`)",
        "backend/tests/rules/planted/r_never_1.py",
        "",
        "never",
        "active",
        [],
    ),
    (
        "R-NEVER-2",
        "Never cancel an order that has shipped",
        "rule-test (module `orders`)",
        "none",
        "- Entry points: endpoint `POST /api/orders/cancel_order/{id}/cancel`\n- Boundary: the hour it ships\n",
        "never",
        "active",
        [],
    ),
    (
        "R-NEVER-3",
        "Never send an order reminder after 9 pm",
        "rule-test (module `orders`)",
        "pending (the table test for R-NEVER-3 in module orders isn't written yet)",
        "- Entry points: none yet\n",
        "never",
        "pending",
        ["orders"],
    ),
    (
        "R-NEVER-4",
        "Never change an order after it is packed",
        "immutable-record (table `orders.PackedOrder`)",
        "pending (the model orders.PackedOrder isn't written yet)",
        "",
        "never",
        "pending",
        ["orders.PackedOrder"],
    ),
    ("R-GEN", "Never edit generated files", "generated-path", "none", "", "default", "active", []),
    ("R-MIGR", "Never edit a committed migration", "immutable-path", "none", "", "default", "active", []),
    ("R-TENANT", "Every query is scoped to one organisation", "scoped-data", "none", "", "default", "active", []),
    ("R-DEPS", "Agents add only real, established packages", "dep-gate", "none", "", "default", "active", []),
    ("R-LOCK", "Installs are locked", "dep-lock", "none", "", "default", "active", []),
    ("R-LOGS", "Logged errors carry the traceback", "log-shape", "none", "", "default", "active", []),
    ("R-ASK", "Ask-first items wait for the owner", "ask-gate", "none", "", "default", "active", []),
]


def rules_files(rules: list[tuple]) -> dict[str, str]:
    md = "# Rules\n\n## The owner's rules\n\n"
    rows = []
    for rule_id, text, capability, planted, extra, source, state, waiting in rules:
        md += rule_entry(rule_id, text, capability, planted=planted, extra=extra)
        rows.append(
            {
                "id": rule_id,
                "slug": rule_id.lower().replace("-", "_"),
                "text": text,
                "source": source,
                "state": state,
                "capabilities": [capability.split(" ")[0]],
                "waiting": waiting,
                "fingerprint": None,
            }
        )
    return {"docs/rules.md": md, "tools/checks/rules.json": json.dumps(rows, indent=2) + "\n"}


def decision(
    number: str,
    title: str,
    modules: str,
    *,
    day: str = "2027-01-09",
    features: str | None = None,
    rules: str | None = None,
    supersedes: str | None = None,
    words: str = '"yes, do it"',
    changed: str = "docs/spec/orders.md Addition",
) -> str:
    lines = [f"# {number} · {title}", f"- Date: {day}", f"- Modules: {modules}"]
    if features:
        lines.append(f"- Features: {features}")
    if rules:
        lines.append(f"- Rules: {rules}")
    if supersedes:
        lines.append(f"- Supersedes: {supersedes}")
    lines += [f"- The owner's words: {words}", f"- What changed: {changed}"]
    return "\n".join(lines) + "\n"


SPEC = """---
last_verified: 2027-02-01
---

# {title}

The source of truth for how the {module} module behaves. Change this page first, then the tests, then the code.

Purpose: {purpose}
{flow}
## What it does

Write a few lines in plain words: what it does, for whom.

## Rules

- One rule.

## Additions

{additions}
"""

API = """from ninja import NinjaAPI

api = NinjaAPI()

# routers:begin
api.add_router("/orders/cancel_order", "modules.orders.cancel_order.endpoint.router")
api.add_router("/orders/place_order", "modules.orders.place_order.endpoint.router")
api.add_router("/payments/refund", "modules.payments.refund.endpoint.router")
# routers:end
"""
URLS = 'from django.urls import path\n\nfrom config.api import api\n\nurlpatterns = [path("api/", api.urls)]\n'

GROWN: dict[str, str] = {
    "architecture/layers.toml": (
        'schema_version = 1\nlayers = [["reports"], ["orders"], ["payments"], ["accounts"], ["core"]]\n'
        'critical = ["orders", "payments"]\npublic_api = "api.py"\n'
    ),
    ".rekha/profile.json": json.dumps({"strictness": "high"}) + "\n",
    "docs/spec/orders.md": SPEC.format(
        title="Orders",
        module="orders",
        purpose="An order from basket to delivery, for one shop. A customer places it; staff pack it.",
        flow="Starts the first flow: a shop places an order and pays for it.\n",
        additions="- 2027-01-09: staff edit until packed (0040)\n- 2027-02-03: refund in full on cancel (0147)\n",
    ),
    "docs/spec/payments.md": SPEC.format(
        title="Payments",
        module="payments",
        purpose="Card payments and refunds.",
        flow='Possibly involved (unconfirmed): the first flow says "pays for it".\n',
        additions="",
    ),
    "docs/spec/reports.md": SPEC.format(
        title="Reports",
        module="reports",
        purpose="unknown",
        flow="Not part of the first flow, which starts in `orders`.\n",
        additions="",
    ),
    **rules_files(RULES),
    "docs/decisions/0001-initial-setup.md": decision("0001", "Initial setup", "repo", day="2026-12-20"),
    "docs/decisions/0012-order-numbers.md": decision(
        "0012", "Order numbers are per shop and never reused", "orders", day="2026-12-22"
    ),
    "docs/decisions/0040-edit-until-packed.md": decision(
        "0040", "Staff can edit an order until it is packed", "orders"
    ),
    "docs/decisions/0098-refund-half.md": decision(
        "0098", "Refund half when a paid order is cancelled", "orders, payments", features="orders/cancel_order"
    ),
    "docs/decisions/0139-sast-exception.md": decision(
        "0139", "A SAST finding in the cancel service is a false alarm", "orders", day="2027-01-01"
    ),
    "docs/decisions/0147-refund-in-full.md": decision(
        "0147",
        "Refund in full when a paid order is cancelled",
        "orders, payments",
        day="2027-02-03",
        features="orders/cancel_order",
        rules="R-NEVER-2",
        supersedes="0098",
        words='"if they cancel before it ships, give all the money back"',
        changed="R-NEVER-2 kept; docs/spec/orders.md Addition (0147)\n  docs/spec/payments.md Addition (0147)",
    ),
    "docs/decisions/0151-shipped-orders.md": decision(
        "0151",
        "A shipped order can't be cancelled, only returned",
        "orders",
        day="2027-02-05",
        features="orders/cancel_order",
        rules="R-NEVER-9",
        words='"once it\'s on the van, cancel is off"',
    ),
    "docs/decisions/0152-daily-report.md": decision(
        "0152", "The daily report counts cancelled orders apart", "reports", day="2027-02-06"
    ),
    "docs/decisions/0153-place-order-limit.md": decision(
        "0153", "At most 50 items in one order", "orders", day="2027-02-07", features="orders/place_order"
    ),
    "docs/parked.md": (
        "# Parked questions\n\n| Question | Recommendation | Parked on |\n|---|---|---|\n"
        "| Does 0147's refund include delivery? | Yes, all of it | 2027-02-04 |\n"
    ),
    ".rekha/exceptions.toml": (
        '[[exception]]\nrule = "R-SAST"\ntarget = "backend/modules/orders/cancel_order/service.py:python.flask.x"\n'
        'reason = "the input is an id from the URL, never HTML"\nwritten = 2027-01-01\nexpires = 2027-03-01\n'
        'decision = "0139"\n'
    ),
    "docs/plans/active/cancel-order.md": (
        "# Plan: cancel an order\n- Task: #212\n- Status: active\n- Modules: orders, payments\n"
        "- Features: orders/cancel_order\n- Next step: PR 2: the refund\n"
    ),
    "docs/handoffs/2027-02-04-order-notes.md": (
        "- Task: #215\n- Branch: order-notes\n- Status: open\n- Next step: the notes screen\n"
    ),
    "docs/handoffs/2027-01-20-old.md": "- Task: #200\n- Branch: old\n- Status: done\n- Next step: none\n",
    "backend/config/api.py": API,
    "backend/config/urls.py": URLS,
    "backend/modules/core/api.py": (
        '"""The core module\'s public functions."""\n\nfrom modules.core.clock import now\n'
        "from modules.core.events import notify, subscribe\nfrom modules.core.jobs import job\n\n"
        '__all__ = ["job", "notify", "now", "subscribe"]\n'
    ),
    "backend/modules/core/clock.py": "def now():\n    return None\n",
    "backend/modules/core/events.py": (
        "def subscribe(event: str):\n    return lambda f: f\n\n\ndef notify(event: str, **payload) -> None:\n"
        "    return None\n"
    ),
    "backend/modules/core/jobs.py": "def job(*, queue: str = 'default'):\n    return lambda f: f\n",
    "backend/modules/orders/AGENTS.md": "# orders\n\n- Import only from `modules.orders.api`.\n",
    "backend/modules/orders/api.py": (
        '"""The orders module\'s public functions."""\n\nfrom modules.orders.queries import get_order\n'
        "from modules.orders.missing import ghost\n\n"
        "def cancel(order_id: int, by: str, *, reason: str = '') -> None:\n    return None\n\n\n"
        "def place(shop_id: int, items: list) -> int:\n    return 1\n\n\n"
        '__all__ = ["cancel", "get_order", "ghost", "place"]\n'
    ),
    "backend/modules/orders/queries.py": "\n\ndef get_order(order_id: int) -> dict:\n    return {}\n",
    "backend/modules/orders/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    pass\n",
    "backend/modules/orders/migrations/__init__.py": "",
    "backend/modules/orders/migrations/0001_initial.py": "operations = []\n",
    "backend/modules/orders/tasks.py": (
        "from modules.core.api import job\n\n\n@job()\ndef expire_unpaid() -> None:\n    return None\n"
    ),
    "backend/modules/orders/handlers.py": (
        'from modules.core.api import subscribe\n\n\n@subscribe("payment.failed")\n'
        "def on_payment_failed(order_id: int) -> None:\n    return None\n"
    ),
    "backend/modules/orders/cancel_order/__init__.py": "",
    "backend/modules/orders/cancel_order/endpoint.py": (
        'from ninja import Router\n\nrouter = Router()\n\n\n@router.post("/{id}/cancel")\n'
        "def cancel(request, id: int):\n    return None\n"
    ),
    "backend/modules/orders/cancel_order/schemas.py": "class CancelIn:\n    reason: str\n",
    "backend/modules/orders/cancel_order/service.py": "def run(order_id: int) -> None:\n    return None\n",
    "backend/modules/orders/cancel_order/workflow.py": (
        'from modules.core.api import later\n\n\n@later("orders.cancel_order.refund", outside=True)\n'
        "def refund(action) -> None:\n    return None\n"
    ),
    "backend/modules/orders/cancel_order/tests/test_endpoint.py": "def test_x():\n    assert True\n",
    "backend/modules/orders/cancel_order/tests/test_rules.py": (
        "import pytest\n\n\n@pytest.mark.parametrize('hour', [1])\ndef test_r_never_2_table(hour):\n"
        "    assert hour > 0\n"
    ),
    "backend/modules/orders/place_order/__init__.py": "",
    "backend/modules/orders/place_order/endpoint.py": "from ninja import Router\n\nrouter = Router()\n",
    "backend/modules/orders/tests/test_queries.py": "def test_y():\n    assert True\n",
    "backend/modules/payments/api.py": (
        "def charge(order_id: int, amount: int) -> str:\n    return ''\n\n\n"
        "def refund(payment_id: str, amount: int) -> None:\n    return None\n"
    ),
    "backend/modules/payments/adapters.py": "class PaymentProvider:\n    pass\n",
    "backend/modules/payments/tasks.py": (
        'from modules.core.api import notify\n\n\ndef settle() -> None:\n    notify("payment.failed", order_id=1)\n'
    ),
    "backend/modules/payments/refund/__init__.py": "",
    "backend/modules/payments/refund/endpoint.py": (
        'from ninja import Router\n\nrouter = Router()\n\n\n@router.get("/")\ndef list_refunds(request):\n'
        "    return []\n"
    ),
    "backend/modules/reports/api.py": "def daily(shop_id: int, day: str) -> list:\n    return []\n",
    "backend/modules/reports/daily/__init__.py": "",
    "backend/modules/reports/daily/service.py": (
        "from modules.orders.api import get_order\n\n\ndef build(ids):\n    first = get_order(ids[0])\n"
        "    return [first, get_order(ids[1])]\n"
    ),
    "backend/modules/reports/daily/patching.py": 'TARGET = "modules.orders.api.cancel"\n',
    "frontend/src/features/cancel_order/View.tsx": "export function View() { return null }\n",
}

SMALL: dict[str, str] = {
    "architecture/layers.toml": 'schema_version = 1\nlayers = [["notes"], ["core"]]\ncritical = []\n',
    "docs/spec/notes.md": SPEC.format(title="Notes", module="notes", purpose="unknown", flow="", additions=""),
    **rules_files(RULES[4:6]),
    "docs/decisions/0001-initial-setup.md": decision("0001", "Initial setup", "repo", day="2026-12-20"),
    "backend/modules/notes/api.py": "__all__: list[str] = []\n",
    "backend/modules/core/api.py": "def now():\n    return None\n",
}


def small(root: Path) -> Path:
    return install_tools(write(root, SMALL))


def grown(root: Path) -> Path:
    return install_tools(write(root, GROWN))


def huge(root: Path) -> Path:
    """`grown` with 200 decisions (most for other features and modules, a few replaced) and 60 callers."""
    grown(root)
    files: dict[str, str] = {}
    for n in range(200):
        number = f"{1000 + n}"
        module = ("orders", "payments", "reports")[n % 3]
        feature = f"{module}/feature_{n % 7}" if module != "reports" else None
        files[f"docs/decisions/{number}-made-up-{n}.md"] = decision(
            number,
            f"A made-up decision number {n} about {module}",
            module,
            day="2027-02-10",
            features=feature,
            supersedes=f"{1000 + n - 1}" if n % 50 == 49 else None,
        )
    for n in range(60):
        files[f"backend/modules/reports/r{n}/service.py"] = (
            f"from modules.orders.api import get_order, place\n\n\ndef run_{n}():\n"
            f"    return get_order({n}), place({n}, [])\n"
        )
        files[f"backend/modules/reports/r{n}/__init__.py"] = ""
    return write(root, files)


def heavy_must_read(root: Path) -> Path:
    """`grown` with 40 more rules on the orders module: Must read alone is over the budget."""
    grown(root)
    extra = [
        (
            f"R-NEVER-{10 + n}",
            f"Never do made-up thing number {n} to an order",
            "rule-test (module `orders`)",
            f"pending (the table test for R-NEVER-{10 + n} in module orders isn't written yet)",
            "- Entry points: none yet\n",
            "never",
            "pending",
            ["orders"],
        )
        for n in range(40)
    ]
    return write(root, rules_files(RULES + extra))
