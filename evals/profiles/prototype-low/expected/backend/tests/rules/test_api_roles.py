# ruff: noqa: I001  (the sample repo orders `modules` as first-party; Rekha's own lint does not know it)
"""R-ROLES, the server's half: every route of the API is called as every role, and what comes back is what the
route's `require_role` / `require_screen` says. A role it names gets in (anything but 401 and 403); any other
signed-in role gets 403; nobody signed in gets 401, unless the route is one the owner made public (the same
list as config/tests/test_api_auth.py's PUBLIC). The static half, which reads the code, is
tools/checks/nav_map.py. Written by Rekha."""

from __future__ import annotations

import re
from types import ModuleType
from typing import Any

import pytest
from django.test import Client
from django.urls import path as url
from ninja import NinjaAPI, Router

from config.api import api
from config.tests.test_api_auth import PUBLIC
from modules.accounts import api as accounts
from modules.accounts.api import Role, RoleAuth, create_user, require_role

PASSWORD = "role-check-not-a-secret"


def operations(of: NinjaAPI = api) -> list[tuple[str, str, Any]]:
    """(method, path, operation) for each route, with the API's prefix on. These are the operations the API serves:
    each has the auth that really guards it, its own or else its router's, a parent router's or the API's."""
    found = []
    for router in of._get_bound_routers():  # what `api.urls` is made of; a Router's own list has only its own auth
        prefix = router.prefix.strip("/")
        for path, view in router.path_operations.items():
            for operation in view.operations:
                for method in operation.methods:
                    # As Ninja joins them: a route at "" is the prefix itself, with no slash after it.
                    full = re.sub("/+", "/", "/api/" + "/".join(part for part in (prefix, path) if part))
                    found.append((method.lower(), re.sub(r"\{[^}]+\}", "1", full), operation))
    return found


def allowed_roles(operation: Any) -> frozenset[str] | None:
    """The roles a route lets in: None when it is open to anyone; a test failure when its auth isn't a role's."""
    callbacks = [cb for cb in (operation.auth_callbacks or []) if cb is not None]
    if not callbacks:
        return None
    roles: set[str] = set()
    for callback in callbacks:
        assert isinstance(callback, RoleAuth), (
            f"{operation.operation_id} has an auth that isn't require_role or require_screen. "
            "Fix: use auth=require_screen(...) or auth=require_role(...)."
        )
        roles |= {str(r) for r in callback.roles}
    return frozenset(roles)


@pytest.fixture
def clients(db) -> dict[str, Client]:
    # Where organisations share the app, everyone signed in belongs to one: a route may refuse who doesn't.
    organisations = getattr(accounts, "Organisation", None)
    own = {"organisation": organisations.objects.create(name="Role check")} if organisations else {}
    out: dict[str, Client] = {}
    for role in Role:
        client = Client(raise_request_exception=False)
        client.force_login(create_user(f"{role.value}@example.test", role, password=PASSWORD, **own))
        out[role.value] = client
    return out


def call(client: Client, method: str, path: str) -> int:
    return client.generic(method.upper(), path, data="{}", content_type="application/json").status_code


def test_there_is_a_route_to_check():
    assert operations()


def check_each_role(clients: dict[str, Client], method: str, path: str, operation: Any) -> None:
    roles = allowed_roles(operation)
    name = f"{method.upper()} {path} ({operation.operation_id})"
    for role, client in clients.items():
        status = call(client, method, path)
        if roles is None or role in roles:
            assert status not in (401, 403), f"{name} turned `{role}` away with {status}, but its auth lets it in"
        else:
            assert status == 403, f"{name} answered `{role}` with {status}, not 403, but its auth doesn't name it"


def check_signed_out(method: str, path: str, operation: Any) -> None:
    status = call(Client(raise_request_exception=False), method, path)
    name = f"{method.upper()} {path} ({operation.operation_id})"
    if allowed_roles(operation) is None:
        assert operation.operation_id in PUBLIC, (
            f"{name} is open to anyone. Fix: close it with `require_screen`, or add it to PUBLIC in "
            "config/tests/test_api_auth.py with the owner's decision."
        )
    else:
        assert status == 401, f"{name} answered a signed-out request with {status}, not 401"


def check_public_ids(of: NinjaAPI) -> None:
    """PUBLIC names operation ids, so an id on it must be one route's: a second route could pass as public by it."""
    named = [operation.operation_id for operation in {id(o): o for _, _, o in operations(of)}.values()]
    twice = sorted(name for name in PUBLIC if named.count(name) > 1)
    assert not twice, (
        f"more than one route has the operation id of a public route: {', '.join(twice)}. "
        "Fix: give each route an operation_id of its own."
    )


def test_a_public_route_is_the_only_one_with_its_id():
    check_public_ids(api)


def test_every_route_answers_each_role_as_its_auth_says(clients):
    for method, path, operation in operations():
        check_each_role(clients, method, path, operation)


def test_nobody_signed_in_gets_401_unless_the_route_is_public():
    for method, path, operation in operations():
        check_signed_out(method, path, operation)


# --- the reading itself, on an API made up here: the auth may be the route's, its router's, a parent's or the API's ---

ONE = next(iter(Role))
OPEN = {"opened_under_a_closed_router", "opened_by_its_router", "opened_where_it_is_mounted"}
CLOSED = {
    "closed_by_its_router": {ONE},
    "closed_by_the_parent_router": {ONE},
    "closed_under_an_open_router": {ONE},
    "closed_where_it_is_mounted": {ONE},
    "closed_by_the_api": set(Role),
    "closed_at_its_prefix": {ONE},
}


def route(router: Router, operation_id: str, **options: Any) -> None:
    router.get(f"/{operation_id}", operation_id=operation_id, **options)(lambda request: {"ok": True})


@pytest.fixture(scope="module")
def made_up() -> NinjaAPI:
    made = NinjaAPI(urls_namespace="made-up", auth=require_role(*Role))
    closed, child, opened = Router(auth=require_role(ONE)), Router(), Router(auth=None)
    route(closed, "closed_by_its_router")
    route(closed, "opened_under_a_closed_router", auth=None)
    route(child, "closed_by_the_parent_router")
    route(opened, "opened_by_its_router")
    route(opened, "closed_under_an_open_router", auth=require_role(ONE))
    closed.add_router("/child", child)
    made.add_router("/closed", closed)
    made.add_router("/opened", opened)
    plain, mounted_open, mounted_closed = Router(), Router(auth=require_role(ONE)), Router(auth=None)
    route(plain, "closed_by_the_api")
    route(mounted_open, "opened_where_it_is_mounted")
    route(mounted_closed, "closed_where_it_is_mounted")
    bare = Router()  # its one route is the prefix itself: /api/bare, with no slash after it
    bare.get("", operation_id="closed_at_its_prefix", auth=require_role(ONE))(lambda request: {"ok": True})
    made.add_router("/bare", bare)
    made.add_router("/plain", plain)
    made.add_router("/mounted-open", mounted_open, auth=None)
    made.add_router("/mounted-closed", mounted_closed, auth=require_role(ONE))
    return made


@pytest.fixture(scope="module")
def made_up_urls(made_up) -> ModuleType:
    urls = ModuleType("made_up_urls")
    vars(urls)["urlpatterns"] = [url("api/", made_up.urls)]
    return urls


def test_a_route_is_read_with_the_auth_that_guards_it(made_up):
    read = {operation.operation_id: allowed_roles(operation) for _, _, operation in operations(made_up)}
    assert read == {**dict.fromkeys(OPEN), **{name: {str(r) for r in roles} for name, roles in CLOSED.items()}}


def test_an_open_route_is_caught_and_a_closed_one_is_not_whoever_sets_its_auth(
    made_up, made_up_urls, settings, clients
):
    """Real requests, so the reading can't be wrong both ways: what it calls open answers anyone."""
    settings.ROOT_URLCONF = made_up_urls
    for method, path, operation in operations(made_up):
        check_each_role(clients, method, path, operation)
        if operation.operation_id in OPEN:
            assert call(Client(), method, path) == 200
            with pytest.raises(AssertionError, match="is open to anyone"):
                check_signed_out(method, path, operation)
        else:
            check_signed_out(method, path, operation)


def test_an_open_route_cant_pass_under_a_public_routes_id():
    copied, name = NinjaAPI(urls_namespace="copied"), next(iter(PUBLIC))
    for part in ("one", "two"):
        router = Router()
        router.get("/open", operation_id=name, auth=None)(lambda request: {"ok": True})
        copied.add_router(f"/{part}", router)
    with pytest.raises(AssertionError, match="more than one route"):
        check_public_ids(copied)
