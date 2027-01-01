"""Shared pytest fixtures. Module-specific ones live in that module's `tests/conftest.py`."""

from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from django.conf import settings
from django.test import Client

DEMO_PASSWORD = "test-password-not-a-secret"


@pytest.fixture(scope="session")
def django_db_modify_db_settings(django_db_modify_db_settings_parallel_suffix: None) -> Iterator[None]:
    """pytest-django asks this before it creates the test database: a run started while another one is going
    in this folder gets a database of its own."""
    from config.free_database import free_test_database

    database = settings.DATABASES["default"]
    with free_test_database(database) as name:
        database.setdefault("TEST", {})["NAME"] = name
        yield


@pytest.fixture
def organisation(db) -> Any:
    """The test's organisation: the one `client_as` signs people in to."""
    from modules.accounts.api import Organisation

    return Organisation.objects.create(name="Test organisation")


@pytest.fixture
def client_as(organisation: Any) -> Callable[..., Client]:
    """`client_as(role)` -> a test client signed in as a new user with that role (each call is a new user), of the
    test's `organisation`; `client_as(role, organisation=other)` is a user of another one."""
    from modules.accounts.api import create_user

    made = 0

    own = organisation

    def sign_in(role: str, organisation: Any = own, **options: object) -> Client:
        nonlocal made
        made += 1
        user = create_user(f"{role}-{made}@example.test", role, password=DEMO_PASSWORD, organisation=organisation)
        client = Client(**options)  # type: ignore[arg-type]
        client.force_login(user)
        return client

    return sign_in


@pytest.fixture
def before_migration(transactional_db: None) -> Iterator[Callable[[str, str], Any]]:
    """For testing a migration on data that already exists:

        old = before_migration("orders", "0001_initial")      # the tables as that migration left them, empty
        old.get_model("orders", "Order").objects.create(...)  # a row from then

        old.migrate()                                         # the later migrations run over it

    The row's organisation: take the fixture `organisation` too, and give `organisation_id=organisation.pk`.
    A test that needs another module's old rows too goes in backend/tests/, where no module's border is crossed.
    After the test every migration is on again."""
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    latest = MigrationExecutor(connection).loader.graph.leaf_nodes()

    def forward() -> None:
        MigrationExecutor(connection).migrate(latest)

    def back(app: str, name: str) -> Any:
        executor = MigrationExecutor(connection)
        executor.migrate([(app, name)])
        apps = MigrationExecutor(connection).loader.project_state([(app, name)]).apps
        return SimpleNamespace(get_model=apps.get_model, migrate=forward)

    yield back
    forward()


@pytest.fixture
def run_job(db) -> Callable[..., Any]:
    """`run_job("job:orders.expire_unpaid", **args)` (or `run_job("orders.expire_unpaid")`) runs that job now, in
    this process, as the worker would: the name is a way in tools/context_stack.py gives for the module, and
    the function is the very task the worker registered, so a wiring test goes through the real job.

    `run_job("later:orders.cancel_order.refund")` runs each action recorded under that name through the runner
    job the worker registered (`core.tasks.run_later_action`), oldest first, and returns how many it ran. The
    runner decides as it does in the worker: an action that is done, failed or not due yet is left as it is, so
    running it twice is what a second job for one action does."""
    import importlib
    import sys
    from pathlib import Path

    tools = str(Path(__file__).resolve().parents[1] / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    # tools/context_stack.py, the one resolver for entry points. By name: the type checker reads backend/, and
    # tools/ is on the path only from here on.
    context_stack: Any = importlib.import_module("context_stack")

    def run_later(way: str, args: dict[str, Any]) -> int:
        name = way.removeprefix("later:")
        module = name.split(".", 1)[0]
        root = Path(__file__).resolve().parents[1]
        if args or way not in context_stack.ways_in(root, module):
            laters = [w for w in context_stack.ways_in(root, module) if w.startswith("later:")]
            raise LookupError(
                f"{way} isn't a later action of the module {module} (its later actions: {', '.join(laters) or 'none'})"
                ", or was given arguments. Fix: name a later action of the module as `make context MODULE=<module>` "
                "lists it, with no arguments: the action's payload is what it was recorded with."
            )
        # By name: a repo without background jobs has no later actions.
        runner = importlib.import_module("modules.core.tasks").run_later_action
        actions = importlib.import_module("modules.core.models").LaterAction.objects.filter(name=name)
        ids = list(actions.order_by("pk").values_list("pk", flat=True))
        for action_id in ids:
            runner(action_id=action_id)
        return len(ids)

    def run(name: str, **args: Any) -> Any:
        if name.startswith("later:"):
            return run_later(name, args)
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


@pytest.fixture
def later_actions(db) -> Callable[[str], list[dict[str, Any]]]:
    """`later_actions("orders.cancel_order.refund")` -> each action recorded under that name, oldest first, as
    `make later` shows it: {"id", "key", "status", "tries", "last_error"}. The key is the one recorded, not the one a
    handler is given (`<name>:<key>`, see modules/core/later.py). For a flow's tests (`make new-workflow`)."""
    import importlib

    def read(name: str) -> list[dict[str, Any]]:
        # By name: a repo without background jobs has no later actions.
        actions = importlib.import_module("modules.core.models").LaterAction.objects.filter(name=name)
        return [dict(row) for row in actions.order_by("pk").values("id", "key", "status", "tries", "last_error")]

    return read
