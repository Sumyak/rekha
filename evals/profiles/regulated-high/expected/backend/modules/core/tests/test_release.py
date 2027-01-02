"""`manage.py release`, which a host runs before a new version starts. `make try-image` runs two at once, for real."""

import io
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from modules.core.management.commands import release

pytestmark = pytest.mark.django_db


def lock_timeout() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SHOW lock_timeout")
        return cursor.fetchone()[0]


def test_it_may_run_again_and_on_an_older_version_than_the_database():
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO django_migrations (app, name, applied) VALUES ('accounts', '9999_newer', now())")
    before = lock_timeout()
    for _ in range(2):
        out = io.StringIO()
        call_command("release", stdout=out)
        assert "No migrations to apply" in out.getvalue() and "ready for this version" in out.getvalue()
    assert lock_timeout() == before


def test_a_migration_that_fails_stops_the_release_and_lets_the_next_one_in(monkeypatch: pytest.MonkeyPatch):
    during = []

    def fail(name: str, **_: Any) -> None:
        during.append(lock_timeout())
        raise CommandError("made up")

    before = lock_timeout()
    monkeypatch.setattr(release, "call_command", fail)
    with pytest.raises(CommandError, match="made up"):
        call_command("release")
    assert during == ["10s"] and lock_timeout() == before
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()")
        assert cursor.fetchone()[0] == 0


def test_the_second_one_waits_for_the_first(monkeypatch: pytest.MonkeyPatch):
    answers, waits = iter([False, False, True]), []
    monkeypatch.setattr(release.Command, "my_turn", lambda self, cursor: next(answers))
    monkeypatch.setattr(release.time, "sleep", waits.append)
    call_command("release", stdout=io.StringIO())
    assert waits == [1, 1]
