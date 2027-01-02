"""The two addresses an uptime checker asks: they fail when the app looks fine and isn't."""

from datetime import timedelta
from typing import Any

import pytest
from django.core.exceptions import DisallowedHost
from django.db import DatabaseError, connection

from config import api, health
from config.health import any_host
from modules.core.api import now

pytestmark = pytest.mark.django_db


def beat(minutes_ago: int) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (%s)", [now() - timedelta(minutes=minutes_ago)]
        )


def queue(minutes_ago: int, status: str = "todo", at: int | None = None) -> None:
    when = None if at is None else now() + timedelta(minutes=at)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO procrastinate_jobs (queue_name, task_name, status, scheduled_at) "
            "VALUES ('default', 'a', %s, %s) RETURNING id",
            [status, when],
        )
        cursor.execute(
            "UPDATE procrastinate_events SET at = %s WHERE job_id = %s",
            [now() - timedelta(minutes=minutes_ago), cursor.fetchone()[0]],
        )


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


@pytest.mark.parametrize(
    ("beats", "jobs", "word"),
    [
        ([], [], "no worker"),
        ([10], [], "no worker"),
        ([0], [], "ok"),
        ([0], [{"minutes_ago": 5}], "ok"),
        ([0], [{"minutes_ago": 20}], "late"),
        ([0], [{"minutes_ago": 20, "status": "succeeded"}], "ok"),
        ([0], [{"minutes_ago": 900, "at": 60}], "ok"),  # it waits for its time
        ([0], [{"minutes_ago": 900, "at": -20}], "late"),
    ],
)
def test_a_dead_or_slow_worker_is_noticed(client: Any, beats: list[int], jobs: list[dict[str, Any]], word: str):
    for minutes in beats:
        beat(minutes)
    for given in jobs:
        queue(**given)
    answer = client.get("/api/health/jobs")
    assert answer.json() == {"status": word} and answer.status_code == (200 if word == "ok" else 503)
    assert client.head("/api/health/jobs").status_code == answer.status_code
