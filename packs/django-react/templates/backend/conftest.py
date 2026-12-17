"""Shared pytest fixtures. Module-specific ones live in that module's `tests/conftest.py`."""

from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

DEMO_PASSWORD = "test-password-not-a-secret"


@pytest.fixture
def client_as(db) -> Callable[..., Client]:
    """`client_as(role)` -> a test client signed in as a new user with that role (each call is a new user)."""
    from modules.accounts.api import create_user

    made = 0

    def sign_in(role: str, **options: object) -> Client:
        nonlocal made
        made += 1
        user = create_user(f"{role}-{made}@example.test", role, password=DEMO_PASSWORD)
        client = Client(**options)  # type: ignore[arg-type]
        client.force_login(user)
        return client

    return sign_in


@pytest.fixture
def run_job(db) -> Callable[..., Any]:
    """`run_job("job:orders.expire_unpaid", **args)` (or `run_job("orders.expire_unpaid")`) runs that job now, in
    this process, as the worker would: the name is a way in tools/context_stack.py gives for the module, and
    the function is the very task the worker registered, so a wiring test goes through the real job."""
    import importlib
    import sys
    from pathlib import Path

    tools = str(Path(__file__).resolve().parents[1] / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    # tools/context_stack.py, the one resolver for entry points. By name: the type checker reads backend/, and
    # tools/ is on the path only from here on.
    context_stack: Any = importlib.import_module("context_stack")

    def run(name: str, **args: Any) -> Any:
        if name.startswith("later:"):
            raise NotImplementedError(
                f"{name}: a later action runs through its runner, which plan 08 T7 builds. Fix: until then, run "
                "the job that records it."
            )
        way = name if name.startswith("job:") else f"job:{name}"
        module, _, function = way.removeprefix("job:").partition(".")
        root = Path(__file__).resolve().parents[1]
        if not function or way not in context_stack.ways_in(root, module):
            jobs = [w for w in context_stack.ways_in(root, module) if w.startswith("job:")] if module else []
            raise LookupError(
                f"{way} isn't a way in of the module {module or '?'} (its jobs: {', '.join(jobs) or 'none'}). Fix: "
                "name a job of the module as `make context MODULE=<module>` lists it."
            )
        # The one file that knows the job runner. By name: a repo without background jobs has no such file.
        registry: Any = importlib.import_module("modules.core.jobs")

        found = context_stack.way(root, way)
        assert found is not None  # ways_in named it
        file = importlib.import_module(found.importable)  # a job outside tasks.py is registered once it is imported
        task = registry.app.tasks.get(found.registered)
        if task is None or (found.bound and getattr(file, found.attribute, None) is not task):
            raise LookupError(
                f"{way} is a @job() in {found.file}, but {found.importable}.{found.attribute} isn't the task the "
                f"worker registered. Fix: don't rebind the job's name in {found.file.rsplit('/', 1)[-1]}."
            )
        return task(**args)

    return run
