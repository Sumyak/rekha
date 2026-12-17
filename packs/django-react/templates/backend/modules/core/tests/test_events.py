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


def test_subscribers_are_loaded_in_every_process(tmp_path):
    """A module's subscribers live in its `handlers.py`, which nothing imports: core's app config loads every
    module's when Django starts, so a process that only runs a command (a worker, say) has them too."""
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parents[3]
    (tmp_path / "probe_events").mkdir()
    (tmp_path / "probe_events" / "__init__.py").write_text("")
    (tmp_path / "probe_events" / "handlers.py").write_text(
        "from modules.core.api import subscribe\n\n\n"
        '@subscribe("probe.loaded")\n'
        "def loaded() -> None:\n"
        '    print("the subscriber ran")\n'
    )
    (tmp_path / "probe_settings.py").write_text(
        "from config.settings.test import *  # noqa: F403\n"
        "from config.settings.test import INSTALLED_APPS\n\n"
        'INSTALLED_APPS = [*INSTALLED_APPS, "probe_events"]\n'
    )
    done = subprocess.run(
        [sys.executable, "manage.py", "shell", "--settings=probe_settings", f"--pythonpath={tmp_path}"]
        + ["-c", "from modules.core.api import notify; notify('probe.loaded')"],
        cwd=backend,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    assert "the subscriber ran" in done.stdout
