import json

import pytest
from django.test import Client
from ninja.errors import HttpError

from modules.accounts.api import Role, create_user

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-password"
LOGIN = "/_allauth/browser/v1/auth/login"


def csrf_client() -> tuple[Client, dict[str, str]]:
    """A client that enforces CSRF, and the header it must send (the page gets the cookie from /config)."""
    client = Client(enforce_csrf_checks=True)
    client.get("/_allauth/browser/v1/config")
    return client, {"X-CSRFToken": client.cookies["csrftoken"].value}


def sign_in(client: Client, headers: dict[str, str], email: str, password: str):
    return client.post(
        LOGIN, json.dumps({"email": email, "password": password}), content_type="application/json", headers=headers
    )


def test_signin_sets_a_session_cookie_and_no_token_in_the_body():
    user = create_user("person@example.test", next(iter(Role)), password=PASSWORD)
    client, headers = csrf_client()
    response = sign_in(client, headers, user.email, PASSWORD)
    assert response.status_code == 200
    assert client.cookies["sessionid"].value
    assert client.cookies["sessionid"]["httponly"]  # the page's scripts can't read it
    assert "token" not in json.dumps(response.json()).lower()
    assert client.get("/api/accounts/me").json()["id"] == user.pk  # the cookie alone is the session


def test_an_email_signs_in_once():
    create_user("person@example.test", next(iter(Role)), password=PASSWORD)
    with pytest.raises(HttpError) as raised:
        create_user("Person@example.test", next(iter(Role)), password=PASSWORD)
    assert raised.value.status_code == 409


def test_a_wrong_password_signs_nobody_in():
    user = create_user("person@example.test", next(iter(Role)), password=PASSWORD)
    client, headers = csrf_client()
    response = sign_in(client, headers, user.email, "not-the-password")
    assert response.status_code == 400
    assert "sessionid" not in client.cookies or not client.cookies["sessionid"].value
    assert client.get("/api/accounts/me").status_code == 401


def test_too_many_wrong_passwords_lock_the_login_and_say_so_with_a_code():
    """The sign-in page tells this apart from a wrong password by the error's code
    (frontend/src/shared/auth.ts), so the code is part of what the page relies on."""
    from django.core.cache import cache

    user = create_user("locked@example.test", next(iter(Role)), password=PASSWORD)
    client, headers = csrf_client()
    try:
        answers = [sign_in(client, headers, user.email, "not-the-password") for _ in range(8)]
        codes = [error["code"] for error in answers[-1].json()["errors"]]
        assert answers[-1].status_code == 400 and codes == ["too_many_login_attempts"]
        assert answers[0].json()["errors"][0]["code"] != "too_many_login_attempts"  # the first is just wrong
        right = sign_in(client, headers, user.email, PASSWORD)  # locked out: even the right password waits
        assert right.status_code == 400 and right.json()["errors"][0]["code"] == "too_many_login_attempts"
        assert client.get("/api/accounts/me").status_code == 401
    finally:
        cache.clear()  # the count lives in the cache; the next test starts clean


def test_csrf_is_required_on_post():
    user = create_user("person@example.test", next(iter(Role)), password=PASSWORD)
    client = Client(enforce_csrf_checks=True)
    response = sign_in(client, {}, user.email, PASSWORD)
    assert response.status_code == 403


def test_signing_out_ends_the_session():
    user = create_user("person@example.test", next(iter(Role)), password=PASSWORD)
    client, headers = csrf_client()
    sign_in(client, headers, user.email, PASSWORD)
    # Signing in rotates the CSRF token: the page must read the cookie again, never keep the old value.
    fresh = {"X-CSRFToken": client.cookies["csrftoken"].value}
    assert client.delete("/_allauth/browser/v1/auth/session", headers=fresh).status_code == 401  # 401: now signed out
    assert client.get("/api/accounts/me").status_code == 401


def test_the_old_csrf_token_stops_working_after_sign_in():
    user = create_user("person@example.test", next(iter(Role)), password=PASSWORD)
    client, headers = csrf_client()
    sign_in(client, headers, user.email, PASSWORD)
    assert client.delete("/_allauth/browser/v1/auth/session", headers=headers).status_code == 403


def test_there_is_no_public_sign_up():
    client, headers = csrf_client()
    body = json.dumps({"email": "new@example.test", "password": PASSWORD})
    response = client.post("/_allauth/browser/v1/auth/signup", body, content_type="application/json", headers=headers)
    assert response.status_code == 403


def test_only_the_browser_client_is_served():
    # allauth's "app" client hands out session tokens in the response body; the browser client
    # never does. Only the browser one is on, so no token can end up in the page.
    assert Client().get("/_allauth/browser/v1/config").status_code == 200
    assert Client().get("/_allauth/app/v1/config").status_code == 404
