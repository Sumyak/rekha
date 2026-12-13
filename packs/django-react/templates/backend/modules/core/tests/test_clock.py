from datetime import UTC, date, datetime

from modules.core import api


def test_now_is_aware_utc_and_moves_with_time_machine(time_machine):
    time_machine.move_to(datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC), tick=False)
    assert api.now() == datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert api.now().tzinfo is UTC
    time_machine.shift(60)
    assert api.now() == datetime(2030, 1, 2, 3, 5, 5, tzinfo=UTC)


def test_today_follows_the_project_time_zone(time_machine, settings):
    time_machine.move_to(datetime(2030, 1, 1, 20, 0, tzinfo=UTC), tick=False)  # already the 2nd in India
    settings.TIME_ZONE = "UTC"
    assert api.today() == date(2030, 1, 1)
    settings.TIME_ZONE = "Asia/Kolkata"
    assert api.today() == date(2030, 1, 2)
