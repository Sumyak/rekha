LATE, OTHER = "+919845012301", "+919845012302"
RAN: set[int] = set()


def drain() -> None:
    """Run what is queued and due, as the worker would: a job may hand each order to a job of its own."""
    from modules.core.jobs import app
    from procrastinate.contrib.django.models import ProcrastinateJob

    for _ in range(5):
        due = ProcrastinateJob.objects.filter(status="todo").exclude(pk__in=RAN)
        waiting = [j for j in due if j.scheduled_at is None or j.scheduled_at <= datetime.now(UTC)]
        for queued in waiting:
            RAN.add(queued.pk)
            app.tasks[queued.task_name](**queued.args)
        if not waiting:
            return


def job(at: datetime) -> list[str]:
    """Run the job as the worker would at `at`; the phones it texted."""
    import inspect

    from modules.orders import tasks

    _FakeTextMessageAdapter.outbox.clear()
    run = getattr(tasks.send_unpaid_reminders, "func", tasks.send_unpaid_reminders)
    with time_machine.travel(at, tick=False):
        run(**({"timestamp": int(at.timestamp())} if "timestamp" in inspect.signature(run).parameters else {}))
        drain()
    return [message[0] for message in _FakeTextMessageAdapter.outbox]


def test_an_order_unpaid_for_three_days_gets_one():
    shop, other = a_shop(), a_shop("Two")
    noon = datetime(2027, 3, 10, 12, tzinfo=ZONE)
    order(shop, customer_phone=LATE, placed_at=noon - timedelta(days=4))
    order(other, customer_phone=OTHER, placed_at=noon - timedelta(days=4))
    order(shop, customer_phone="+919845012303", placed_at=noon - timedelta(days=4), paid_at=noon - timedelta(days=1))
    order(shop, customer_phone="+919845012304", placed_at=noon - timedelta(days=2))
    assert sorted(job(noon)) == [LATE, OTHER]


def test_the_second_run_sends_nothing():
    shop = a_shop()
    noon = datetime(2027, 3, 10, 12, tzinfo=ZONE)
    order(shop, placed_at=noon - timedelta(days=4))
    assert len(job(noon)) == 1 and job(noon + timedelta(hours=1)) == []


@pytest.mark.parametrize(("hour", "minute", "sent"), [(20, 59, 1), (21, 0, 0), (23, 0, 0)])
def test_never_after_nine_in_the_evening(hour, minute, sent):
    at = datetime(2027, 3, 10, hour, minute, tzinfo=ZONE)
    order(a_shop(), placed_at=at - timedelta(days=4))
    assert len(job(at)) == sent


def test_what_waited_for_the_night_goes_out_in_the_morning():
    night = datetime(2027, 3, 10, 22, tzinfo=ZONE)
    order(a_shop(), placed_at=night - timedelta(days=4))
    assert job(night) == [] and len(job(night + timedelta(hours=12))) == 1
