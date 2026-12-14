from types import SimpleNamespace

import pytest
from django.http import HttpRequest
from django.test import override_settings
from django.urls import include, path
from ninja import NinjaAPI
from ninja.errors import HttpError

from modules.accounts.api import ROLE_SCREENS, Role, create_user, require_role, require_screen

pytestmark = pytest.mark.django_db


def test_me_requires_a_session(client):
    assert client.get("/api/accounts/me").status_code == 401


@pytest.mark.parametrize("role", list(Role))
def test_each_role_gets_only_its_screens(client_as, role):
    body = client_as(role).get("/api/accounts/me").json()
    assert body["role"] == role.value
    assert body["screens"] == ROLE_SCREENS[role]  # its own list, nobody else's


@pytest.mark.parametrize("role", list(Role))
def test_every_role_has_at_least_one_screen(role):
    assert ROLE_SCREENS[role]


def test_wrong_role_is_403_not_404():
    request = HttpRequest()
    request.user = SimpleNamespace(is_authenticated=True, role="somebody-else")  # type: ignore[assignment]
    with pytest.raises(HttpError) as raised:
        require_role(*Role).authenticate(request, "key")
    assert raised.value.status_code == 403


def test_no_session_authenticates_nobody():
    request = HttpRequest()
    request.user = SimpleNamespace(is_authenticated=False)  # type: ignore[assignment]
    assert require_role(*Role).authenticate(request, None) is None  # Ninja answers this with a 401


def test_require_role_needs_a_role():
    with pytest.raises(ValueError, match="at least one role"):
        require_role()


def signed_in(role: str) -> HttpRequest:
    request = HttpRequest()
    request.user = SimpleNamespace(is_authenticated=True, role=role)  # type: ignore[assignment]
    return request


@pytest.mark.parametrize("role", list(Role))
def test_require_screen_lets_in_exactly_the_roles_the_screen_map_gives_it(role):
    """The server enforces the same map as the menu: a role without the screen gets a 403."""
    every_screen = sorted({screen for screens in ROLE_SCREENS.values() for screen in screens})
    for screen in every_screen:
        guard = require_screen(screen)
        request = signed_in(role.value)
        if screen in ROLE_SCREENS[role]:
            assert guard.authenticate(request, "key") is request.user, screen
        else:
            with pytest.raises(HttpError) as raised:
                guard.authenticate(request, "key")
            assert raised.value.status_code == 403, screen


def test_require_screen_refuses_a_screen_the_map_does_not_have():
    with pytest.raises(ValueError, match="No role has the screen"):
        require_screen("no-such-screen")


def test_create_user_refuses_an_unknown_role():
    with pytest.raises(ValueError, match="isn't one of the roles"):
        create_user("someone@example.test", "not-a-role")


def test_create_user_lowercases_the_email_and_hashes_the_password():
    user = create_user("Someone@Example.TEST", next(iter(Role)), password="a-long-test-password")
    assert user.email == "someone@example.test"
    assert user.password != "a-long-test-password"
    assert user.check_password("a-long-test-password")


# A state-changing request guarded by a role must carry the CSRF token, like every session-cookie request.
guarded = NinjaAPI(urls_namespace="csrf-check")


@guarded.post("/touch", auth=require_role(*Role))
def touch(request):
    return {"touched": True}


urlpatterns = [path("guarded/", guarded.urls), path("_allauth/", include("allauth.headless.urls"))]


@override_settings(ROOT_URLCONF=__name__)
def test_a_guarded_post_needs_the_csrf_token(client_as):
    client = client_as(next(iter(Role)), enforce_csrf_checks=True)
    assert client.post("/guarded/touch").status_code == 403
    client.get("/_allauth/browser/v1/config")  # sets the CSRF cookie, as the page does
    token = client.cookies["csrftoken"].value
    assert client.post("/guarded/touch", headers={"X-CSRFToken": token}).json() == {"touched": True}
