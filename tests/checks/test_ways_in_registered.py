"""`tools/context_stack.py`'s ways_in against what an installed sample really registers (plan 08 T4).

ways_in reads files; Django Ninja, Procrastinate, the event hub and Django's commands register what runs. A way in
the reader misses is one no behaviour rule is asked about (T9), so the two lists are compared on a sample with
every form the T9 review found unseen: a job imported under another name, in another file, and as a call; a route
added with `add_api_operation` and on nested routers; an event handler; a management command. The probe imports
every file of the module, as the app does once the code is used (the worker itself loads only `tasks.py`: whether a
job outside it is loaded is the later-action task's question, not the resolver's)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.checks.helpers import copy_of
from tests.pack.test_context_stack import (
    ALIASED_JOBS,
    COMMAND,
    HANDLERS,
    NESTED_ADMIN,
    NESTED_AUDIT,
    NESTED_ENDPOINT,
    OTHER_FILE_JOBS,
)

PROBE = r"""
import importlib, json, os, sys
from pathlib import Path

sys.path[:0] = ["backend", "tools"]
os.environ.update(DJANGO_SETTINGS_MODULE="config.settings.test", APP_DB_NAME="unused", APP_DB_PORT="1")
import django

django.setup()

import context_stack
from django.core.management import get_commands
from ninja.utils import normalize_path

from config.api import api
from modules.core import events
from modules.core.jobs import app

module = sys.argv[1]
for path in context_stack.module_files(Path("."), module):  # every file, as the app loads them when used
    importlib.import_module(".".join(path.relative_to("backend").with_suffix("").parts).removesuffix(".__init__"))

ours = f"modules.{module}"
mount = "/api"  # backend/config/urls.py: path("api/", api.urls)
found = set()
api.urls  # binds every router, nested ones too, and lists them all in api._routers
for prefix, router in api._routers:
    for route, view in router.path_operations.items():
        for operation in view.operations:
            if operation.view_func.__module__.startswith(ours + "."):
                full = normalize_path("/".join(part for part in (prefix, route) if part))
                for method in operation.methods:
                    found.add(f"endpoint:{method} {mount}/{full.lstrip('/')}")
for name in app.tasks:
    if name.startswith(ours + "."):
        found.add(f"task:{name}")
for event, handlers in events._handlers.items():
    if any(h.__module__.startswith(ours + ".") for h in handlers):
        found.add(f"event:{event}")
for name, app_name in get_commands().items():
    if app_name == ours:
        found.add(f"command:{name}")
print(json.dumps(sorted(found)))
"""


def plant(repo: Path) -> None:
    """Every form the T9 review found unseen, in the orders module and the API's router list."""
    orders = repo / "backend/modules/orders"
    (orders / "tasks.py").write_text(ALIASED_JOBS)
    feature = orders / "cancel_order"
    feature.mkdir()
    (feature / "__init__.py").write_text("")
    (feature / "jobs.py").write_text(OTHER_FILE_JOBS)
    (feature / "endpoint.py").write_text(NESTED_ENDPOINT)
    (feature / "admin.py").write_text(NESTED_ADMIN.replace('admin_router.add_router("/loop", admin_router)', ""))
    (feature / "audit.py").write_text(NESTED_AUDIT)
    (orders / "handlers.py").write_text(HANDLERS)
    commands = orders / "management/commands"
    commands.mkdir(parents=True)
    (orders / "management/__init__.py").write_text("")
    (commands / "__init__.py").write_text("")
    (commands / "send_due_reminders.py").write_text(COMMAND)
    api = repo / "backend/config/api.py"
    line = 'api.add_router("/orders/place_order", "modules.orders.place_order.endpoint.router")\n'
    text = api.read_text()
    assert line in text
    api.write_text(text.replace(line, line + line.replace("place_order", "cancel_order")))


@pytest.mark.sample
def test_ways_in_names_match_the_registered_job_and_route(tmp_path, installed):
    """Each way in ways_in names is registered, and each registered one is named: the job helper's tasks by the
    name the job runner registers (`registered`), the routes by method and whole path, the handlers by event, the
    commands by name."""
    base = installed("full-high")
    repo = copy_of(base, tmp_path, "ways-in")
    plant(repo)
    python = base / ".venv/bin/python"
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    done = subprocess.run(
        [str(python), "-c", PROBE, "orders"], cwd=repo, env=env, text=True, capture_output=True, timeout=300
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    registered = set(json.loads(done.stdout.strip().splitlines()[-1]))

    from tests.pack.conftest import load_tool

    stack = load_tool("tools/context_stack.py")

    def names(module: str) -> set[str]:
        found = set()
        for name in stack.ways_in(repo, module):
            if name.startswith("job:"):
                way = stack.way(repo, name)
                assert way is not None, name
                found.add(f"task:{way.registered}")
            else:
                found.add(name)
        return found

    named = names("orders")
    assert named == registered
    # core's own: its later-action runner, the two jobs `@periodic` declares, and its command (the 08-T4 review)
    done = subprocess.run(
        [str(python), "-c", PROBE, "core"], cwd=repo, env=env, text=True, capture_output=True, timeout=300
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    core = set(json.loads(done.stdout.strip().splitlines()[-1]))
    assert names("core") == core
    assert {"task:modules.core.tasks.retry_stalled_jobs", "task:modules.core.tasks.sweep_later_actions"} <= core
    assert len([n for n in named if n.startswith("task:")]) == 6
    assert {"command:send_due_reminders", "event:payment.failed", "event:payment.refunded"} <= named
    assert "endpoint:GET /api/orders/cancel_order/admin/deeper/" in named
