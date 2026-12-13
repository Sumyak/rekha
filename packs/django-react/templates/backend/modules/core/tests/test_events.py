import pytest

from modules.core import events
from modules.core.api import notify, subscribe


@pytest.fixture(autouse=True)
def clean_events():
    # Handlers other modules registered when they were imported come back afterwards, so the
    # tests that run after these still see them.
    with events.isolated():
        yield


def test_isolated_hides_the_handlers_registered_before_it_and_gives_them_back():
    seen = []
    subscribe("kept")(lambda: seen.append("outer"))
    with events.isolated():
        notify("kept")  # the outer handler is hidden here
        subscribe("kept")(lambda: seen.append("inner"))
    notify("kept")  # the outer one is back; the inner one is gone
    assert seen == ["outer"]


def test_notify_calls_every_subscriber_in_order_with_the_payload():
    seen = []

    @subscribe("order.placed")
    def first(order_id):
        seen.append(("first", order_id))

    @subscribe("order.placed")
    def second(order_id):
        seen.append(("second", order_id))

    notify("order.placed", order_id=7)
    assert seen == [("first", 7), ("second", 7)]


def test_an_event_nobody_subscribed_to_does_nothing():
    notify("nothing.here", anything=1)


def test_other_events_are_not_called():
    seen = []
    subscribe("a")(lambda: seen.append("a"))
    subscribe("b")(lambda: seen.append("b"))
    notify("a")
    assert seen == ["a"]


def test_a_failing_handler_raises_to_the_caller():
    @subscribe("boom")
    def explode():
        raise RuntimeError("handler failed")

    with pytest.raises(RuntimeError, match="handler failed"):
        notify("boom")
