# ruff: noqa: I001  (the sample repo orders `modules` as first-party; Rekha's own lint does not know it)
"""R-ROLES, the server's half: every route of the API is called as every role, and what comes back is what the
route's `require_role` / `require_screen` says. A role it names gets in (anything but 401 and 403); any other
signed-in role gets 403; nobody signed in gets 401, unless the route is one the owner made public (the same
list as config/tests/test_api_auth.py's PUBLIC). The static half, which reads the code, is
tools/checks/nav_map.py. Written by Rekha."""

from __future__ import annotations

import re
from typing import Any

import pytest
from django.test import Client

from config.api import api
from config.tests.test_api_auth import PUBLIC
from modules.accounts.api import Role, RoleAuth, create_user

PASSWORD = "role-check-not-a-secret"


def operations() -> list[tuple[str, str, Any]]:
    """(method, path, operation) for each route, with the API's prefix on."""
    found = []
    for prefix, router in api._routers:
        for path, view in router.path_operations.items():
            for operation in view.operations:
                for method in operation.methods:
                    full = "/api/" + (prefix.strip("/") + "/" if prefix.strip("/") else "") + path.lstrip("/")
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
    out: dict[str, Client] = {}
    for role in Role:
        client = Client(raise_request_exception=False)
        client.force_login(create_user(f"{role.value}@example.test", role, password=PASSWORD))
        out[role.value] = client
    return out


def call(client: Client, method: str, path: str) -> int:
    return client.generic(method.upper(), path, data="{}", content_type="application/json").status_code


def test_there_is_a_route_to_check():
    assert operations()


def test_every_route_answers_each_role_as_its_auth_says(clients):
    for method, path, operation in operations():
        roles = allowed_roles(operation)
        name = f"{method.upper()} {path} ({operation.operation_id})"
        for role, client in clients.items():
            status = call(client, method, path)
            if roles is None or role in roles:
                assert status not in (401, 403), f"{name} turned `{role}` away with {status}, but its auth lets it in"
            else:
                assert status == 403, f"{name} answered `{role}` with {status}, not 403, but its auth doesn't name it"


def test_nobody_signed_in_gets_401_unless_the_route_is_public():
    anonymous = Client(raise_request_exception=False)
    for method, path, operation in operations():
        status = call(anonymous, method, path)
        name = f"{method.upper()} {path} ({operation.operation_id})"
        if allowed_roles(operation) is None:
            assert operation.operation_id in PUBLIC, (
                f"{name} is open to anyone. Fix: close it with `require_screen`, or add it to PUBLIC in "
                "config/tests/test_api_auth.py with the owner's decision."
            )
        else:
            assert status == 401, f"{name} answered a signed-out request with {status}, not 401"
