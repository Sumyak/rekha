"""Two test runs at once in one folder use two databases (config/free_database.py)."""

import pytest
from django.conf import settings
from django.db import connection

from config.free_database import first_free, free_test_database


def test_the_first_free_name_is_taken():
    used = {"test_app", "test_app_2"}
    assert first_free("test_app", lambda name: name not in used) == "test_app_3"
    assert first_free("test_other", lambda name: name not in used) == "test_other"


@pytest.mark.django_db
def test_a_run_started_now_gets_another_database_than_this_one():
    mine = str(connection.settings_dict["NAME"])
    usual = {**settings.DATABASES["default"], "TEST": {"NAME": mine}}
    with free_test_database(usual) as theirs, free_test_database(usual) as another:
        assert len({mine, theirs, another}) == 3
