"""The browser tests' own database starts empty at every run; no other is ever emptied (config/browser_database.py)."""

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from django.conf import settings
from psycopg import sql

from config import browser_database


@pytest.fixture
def ours() -> dict[str, object]:
    """This folder's Postgres, with a database name nothing else has."""
    return {**settings.DATABASES["default"], "NAME": f"rekha_{uuid.uuid4().hex[:12]}_e2e"}


@pytest.fixture
def made(ours) -> Iterator[dict[str, object]]:
    browser_database.start_empty(ours)
    yield ours
    with browser_database.server(ours) as server:
        server.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(str(ours["NAME"]))))


def tables(database: dict[str, object]) -> list[str]:
    with psycopg.connect(
        dbname=str(database["NAME"]), user="app", host=str(database["HOST"]), port=str(database["PORT"])
    ) as connection:
        found = connection.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
        return [name for (name,) in found]


@pytest.mark.django_db  # the local Postgres is up
def test_each_run_starts_with_an_empty_database_even_while_one_is_connected(made):
    with psycopg.connect(
        dbname=str(made["NAME"]), user="app", host=str(made["HOST"]), port=str(made["PORT"]), autocommit=True
    ) as left_open:
        left_open.execute("CREATE TABLE left_by_the_last_run (id int)")
        assert tables(made) == ["left_by_the_last_run"]
        browser_database.start_empty(made)
    assert tables(made) == []


@pytest.mark.parametrize("name", ["app_shop_1a2b3c", "app_e2e_1a2b3c", "postgres", "", "_e2e"])
def test_a_name_that_isnt_the_browser_tests_is_refused_before_anything_is_asked(ours, monkeypatch, name):
    monkeypatch.setattr(browser_database.psycopg, "connect", lambda *a, **k: pytest.fail("it connected"))
    with pytest.raises(browser_database.NotTheBrowserTests, match="Nothing was changed"):
        browser_database.start_empty({**ours, "NAME": name})


def test_it_never_runs_where_real_people_sign_in(ours, monkeypatch):
    monkeypatch.setattr(browser_database, "ENVIRONMENT", "production")
    monkeypatch.setattr(browser_database.psycopg, "connect", lambda *a, **k: pytest.fail("it connected"))
    with pytest.raises(browser_database.NotTheBrowserTests, match="production"):
        browser_database.start_empty(ours)
