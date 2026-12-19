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


@pytest.fixture
def someone_elses(ours) -> Iterator[dict[str, object]]:
    """A database with the browser tests' ending that they didn't make: a person gave theirs that name."""
    name = sql.Identifier(str(ours["NAME"]))
    with browser_database.server(ours) as server:
        server.execute(sql.SQL("CREATE DATABASE {}").format(name))
    yield ours
    with browser_database.server(ours) as server:
        server.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))


@pytest.mark.django_db
def test_a_database_with_that_ending_that_the_browser_tests_didnt_make_is_never_emptied(someone_elses):
    with psycopg.connect(
        dbname=str(someone_elses["NAME"]),
        user="app",
        host=str(someone_elses["HOST"]),
        port=str(someone_elses["PORT"]),
        autocommit=True,
    ) as mine:
        mine.execute("CREATE TABLE typed_by_hand (id int)")
    with pytest.raises(browser_database.NotTheBrowserTests, match="Nothing was changed"):
        browser_database.start_empty(someone_elses)
    assert tables(someone_elses) == ["typed_by_hand"]


@pytest.mark.django_db
def test_a_run_stopped_before_it_marked_its_database_doesnt_block_the_next(someone_elses):
    browser_database.start_empty(someone_elses)  # nothing in it, so nothing to lose
    browser_database.start_empty(someone_elses)
    assert tables(someone_elses) == []


@pytest.mark.parametrize("name", ["app_shop_1a2b3c", "app_e2e_1a2b3c", "postgres", "", "_e2e", "x" * 63 + "_e2e"])
def test_a_name_that_isnt_the_browser_tests_is_refused_before_anything_is_asked(ours, monkeypatch, name):
    monkeypatch.setattr(browser_database.psycopg, "connect", lambda *a, **k: pytest.fail("it connected"))
    with pytest.raises(browser_database.NotTheBrowserTests, match="Nothing was changed"):
        browser_database.start_empty({**ours, "NAME": name})


def test_it_never_runs_where_real_people_sign_in(ours, monkeypatch):
    monkeypatch.setattr(browser_database, "ENVIRONMENT", "production")
    monkeypatch.setattr(browser_database.psycopg, "connect", lambda *a, **k: pytest.fail("it connected"))
    with pytest.raises(browser_database.NotTheBrowserTests, match="production"):
        browser_database.start_empty(ours)
