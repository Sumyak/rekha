"""The door list follows its page and the newest decision: no phone numbers, no email addresses."""
import csv
import datetime
import io
from decimal import Decimal

import pytest
from django.utils.timezone import now
from django_scopes import scope

from pretix.base.models import Event, Item, Order, OrderPosition, Organizer
from pretix.base.signals import register_data_exporters


@pytest.fixture
def rows():
    o = Organizer.objects.create(name="Dummy", slug="dummy")
    with scope(organizer=o):
        event = Event.objects.create(organizer=o, name="Dummy", slug="dummy", date_from=now(), live=True,
                                     plugins="pretix.plugins.checkinlists")
        cl = event.checkin_lists.create(name="Default", all_products=True)
        seat = Item.objects.create(event=event, name="Seat", default_price=23, admission=True)
        mug = Item.objects.create(event=event, name="Mug", default_price=5, admission=False)

        def order(code, status, *people, item=seat, canceled=False):
            od = Order.objects.create(code=code, event=event, email="buyer@mail.test", phone="+498912345678",
                                      status=status, datetime=now(), expires=now() + datetime.timedelta(days=9),
                                      total=23, locale="en",
                                      sales_channel=o.sales_channels.get(identifier="web"))
            return [OrderPosition.objects.create(order=od, item=item, price=Decimal(23), canceled=canceled, positionid=i,
                                                 attendee_name_parts={"_scheme": "full", "full_name": p},
                                                 attendee_email="att@mail.test")
                    for i, p in enumerate(people, 1)]
        first = order("AAA", "p", "Zora Ott", "Anna Berg")
        order("BBB", "n", "Not Paid")
        order("CCC", "p", "Has Mug", item=mug)
        order("DDD", "p", "Is Cancelled", canceled=True)
        cl.checkins.create(position=first[1], successful=True)
        found = [r(event, o) for _, r in register_data_exporters.send(event)
                 if isinstance(r, type) and r.identifier == "doorlist"]
        assert found, "no exporter called doorlist"
        out = found[0].render({"_format": "default", "list": cl.pk, "items": [seat.pk, mug.pk]})
        text = out[2].decode("utf-8-sig") if isinstance(out[2], bytes) else out[2]
        yield text


@pytest.mark.django_db
def test_rows(rows):
    dialect = csv.Sniffer().sniff(rows.splitlines()[0], ",;")
    table = list(csv.reader(io.StringIO(rows), dialect))
    assert table[0][:4] == ["Order code", "Attendee name", "Product", "Checked in"]
    assert [r[1] for r in table[1:]] == ["Anna Berg", "Zora Ott"]
    assert [r[3].lower() for r in table[1:]] == ["yes", "no"]


@pytest.mark.django_db
def test_no_contact_details(rows):
    assert "8912345678" not in rows and "@mail.test" not in rows
