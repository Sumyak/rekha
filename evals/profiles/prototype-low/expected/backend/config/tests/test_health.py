"""The address an uptime checker asks."""

from typing import Any

import pytest
from django.core.exceptions import DisallowedHost
from django.db import DatabaseError, connection

from config import api, health
from config.health import any_host

pytestmark = pytest.mark.django_db


def test_the_app_is_up_only_with_its_database(client: Any, monkeypatch: pytest.MonkeyPatch):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.head("/api/health").status_code == 200  # how many checkers ask

    def gone() -> Any:
        raise DatabaseError("made up")

    monkeypatch.setattr(api.connection, "cursor", gone)
    answer = client.get("/api/health")
    assert answer.status_code == 503 and answer.json() == {"status": "no database"}


def test_no_other_site_may_show_the_app_in_a_frame(client: Any):
    assert client.get("/api/health")["X-Frame-Options"] == "DENY"


def test_a_version_whose_release_step_has_not_run_is_not_up(client: Any, monkeypatch: pytest.MonkeyPatch):
    """A host that forgot it would send people to an app that can't answer them."""
    monkeypatch.setattr(health, "_released", False)
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM django_migrations WHERE app = 'accounts'")
    answer = client.get("/api/health")
    assert answer.status_code == 503 and answer.json() == {"status": "the release step has not run"}


def test_only_the_health_addresses_answer_under_any_host_name(rf: Any):
    """A host asks each server under a name or an IP address of its own."""

    def name(request: Any) -> Any:
        return request.get_host()

    for address in ("/api/health", "/api/health/jobs"):
        any_host(name)(rf.get(address, HTTP_HOST="10.0.0.7"))
    for address in ("/", "/api/healthy", "/api/accounts/me"):
        with pytest.raises(DisallowedHost):
            any_host(name)(rf.get(address, HTTP_HOST="10.0.0.7"))
