"""The address an uptime checker asks."""

from typing import Any

import pytest
from django.core.exceptions import DisallowedHost
from django.db import DatabaseError

from config import api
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


def test_only_the_health_addresses_answer_under_any_host_name(rf: Any):
    """A host asks each server under a name or an IP address of its own."""

    def name(request: Any) -> Any:
        return request.get_host()

    for address in ("/api/health", "/api/health/jobs"):
        any_host(name)(rf.get(address, HTTP_HOST="10.0.0.7"))
    for address in ("/", "/api/healthy", "/api/accounts/me"):
        with pytest.raises(DisallowedHost):
            any_host(name)(rf.get(address, HTTP_HOST="10.0.0.7"))
