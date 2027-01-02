"""The API is closed by default: every route needs a signed-in user with one of the product's roles,
unless a decision of the owner's opens it (PUBLIC). A route that forgets `auth=` is still closed
(config/api.py's default), so hiding a screen in the menu is never the only thing keeping a role out."""

import importlib
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth import get_user_model
from django.db import DataError, transaction
from django.http import HttpRequest

from config.api import api, half_a_character, not_to_be_kept

ROOT = Path(__file__).resolve().parents[3]


def decision() -> Any:
    """tools/decision.py, which reads the owner's decisions. By name: the type checker reads backend/ only."""
    if str(ROOT / "tools") not in sys.path:
        sys.path.append(str(ROOT / "tools"))
    return importlib.import_module("decision")


# Operation ids anyone may call, signed in or not. `ask_` is the same address asked with HEAD.
PUBLIC = {"get_health", "ask_health", "get_jobs_health", "ask_jobs_health"} | set(decision().open_to_anyone(ROOT))


def operations() -> Iterator[tuple[str, str, dict]]:
    for path, methods in api.get_openapi_schema()["paths"].items():
        for method, operation in methods.items():
            yield path, method, operation


def test_every_route_but_the_public_ones_needs_a_signed_in_role():
    for path, method, operation in operations():
        if operation["operationId"] in PUBLIC:
            assert not operation.get("security"), f"{path} is listed as public"
        else:
            assert operation.get("security"), (
                f"{method.upper()} {path} is open to anyone. Fix: drop its `auth=None`. If it has to be "
                "open (an outside service calls it), the owner decides: `make decision`, with their words and a "
                f"`- What changed:` that starts with open to anyone: `{operation['operationId']}`."
            )


def test_an_open_route_is_the_only_one_with_its_id():
    """The owner opens one address by its operation id: a second route with that id would be open too."""
    ids = [operation["operationId"] for _, _, operation in operations()]
    twice = sorted(name for name in PUBLIC if ids.count(name) > 1)
    assert not twice, f"more than one route is {', '.join(twice)}. Fix: give each an operation_id of its own."


def reading_across() -> set[str]:
    """The operation ids of the routes that may read every organisation's rows, as the running app has them."""
    assert api.urls  # the routers are put in when the addresses are asked for
    views = [view for _, router in api._routers for view in router.path_operations.values()]
    return {
        operation.operation_id or api.get_openapi_operation_id(operation)
        for view in views
        for operation in view.operations
        if any(getattr(guard, "across", False) for guard in operation.auth_callbacks)
    }


def test_a_route_reads_across_organisations_only_with_the_owners_decision():
    missing = sorted(reading_across() - set(decision().across_organisations(ROOT)))
    assert not missing, (
        f"{', '.join(missing)}: no decision says it may read across organisations. Fix: drop `across`, or ask the "
        f"owner: `make decision`, with their words and a `- What changed:` that starts with reads across "
        f"organisations: `{missing[0]}`."
    )


@pytest.mark.django_db
def test_without_a_session_every_closed_route_answers_401(client):
    checked = 0
    for path, method, operation in operations():
        if method == "get" and "{" not in path and operation["operationId"] not in PUBLIC:
            assert client.get(path).status_code == 401, path
            checked += 1
    assert checked  # /api/accounts/me at least


def test_the_default_is_signed_in_with_a_known_role():
    from modules.accounts.api import Role, RoleAuth

    assert isinstance(api.auth, list) and len(api.auth) == 1
    guard = api.auth[0]
    assert isinstance(guard, RoleAuth) and guard.roles == frozenset(Role)


@pytest.mark.django_db
def test_a_text_that_postgres_cannot_keep_is_the_callers_mistake():
    with pytest.raises(DataError) as raised, transaction.atomic():
        get_user_model().objects.filter(email="a\0b").exists()
    assert not_to_be_kept(HttpRequest(), raised.value).status_code == 422
    with pytest.raises(DataError, match="too long"):  # any other is still ours to look into
        not_to_be_kept(HttpRequest(), DataError("value too long"))
    with pytest.raises(UnicodeEncodeError) as half:
        get_user_model().objects.filter(email="gas \ud83d").exists()
    assert half_a_character(HttpRequest(), half.value).status_code == 422
    with pytest.raises(UnicodeEncodeError) as other:
        "\u20ac".encode("ascii")
    with pytest.raises(UnicodeEncodeError, match="ordinal"):
        half_a_character(HttpRequest(), other.value)
