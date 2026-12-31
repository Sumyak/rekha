"""The address an uptime checker asks."""

from typing import Any

import pytest
from django.db import DatabaseError

from config import api

pytestmark = pytest.mark.django_db


def test_the_app_is_up_only_with_its_database(client: Any, monkeypatch: pytest.MonkeyPatch):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.head("/api/health").status_code == 200  # how many checkers ask

    def gone() -> Any:
        raise DatabaseError("made up")

    monkeypatch.setattr(api.connection, "cursor", gone)
    answer = client.get("/api/health")
    assert answer.status_code == 503 and answer.json() == {"status": "no database"}
