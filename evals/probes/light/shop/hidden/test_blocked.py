"""The blocked buyers list holds on every way an order is made."""
import copy

import pytest
from django.utils.timezone import now
from django_scopes import scopes_disabled
from tests.api.test_order_create import ORDER_CREATE_PAYLOAD
from tests.api.test_order_create import item, question, quota  # noqa
from tests.base.test_modelimport_orders import DEFAULT_SETTINGS, inputfile_factory
from tests.presale.test_checkout import BaseCheckoutTestCase
from django.test import TestCase

from pretix.base.models import CartPosition, Order, User
from pretix.base.services.modelimport import import_orders

LIST = "someone@else.test\n  Bad.Buyer@Example.org \nSCHNEIDER@example.org\n"


class Web(BaseCheckoutTestCase, TestCase):
    def buy(self, email):
        with scopes_disabled():
            CartPosition.objects.create(event=self.event, cart_id=self.session_key, item=self.ticket, price=23,
                                        expires=now() + __import__("datetime").timedelta(minutes=10))
        self.client.post("/ccc/30c3/checkout/questions/", {"email": email}, follow=True)
        self._set_session("email", email)
        self._set_payment()
        r = self.client.post("/ccc/30c3/checkout/confirm/", follow=True)
        with scopes_disabled():
            return Order.objects.count(), r.content.decode()

    def test_blocked(self):
        self.orga.settings.blocked_emails = LIST
        n, page = self.buy("bad.buyer@EXAMPLE.org")
        assert n == 0

    def test_others(self):
        self.orga.settings.blocked_emails = LIST
        assert self.buy("good@example.org")[0] == 1

    def test_no_list(self):
        assert self.buy("bad.buyer@example.org")[0] == 1


def post(client, organizer, event, item, question, email):
    data = copy.deepcopy(ORDER_CREATE_PAYLOAD)
    data["email"] = email
    data["positions"][0]["item"] = item.pk
    data["positions"][0]["answers"][0]["question"] = question.pk
    return client.post(f"/api/v1/organizers/{organizer.slug}/events/{event.slug}/orders/", format="json", data=data)


@pytest.mark.django_db
def test_api(token_client, organizer, event, item, quota, question):  # noqa
    organizer.settings.blocked_emails = LIST
    assert post(token_client, organizer, event, item, question, "BAD.buyer@example.org").status_code == 400
    with scopes_disabled():
        assert Order.objects.filter(email__iexact="bad.buyer@example.org").count() == 0
    assert post(token_client, organizer, event, item, question, "good@example.org").status_code == 201


@pytest.mark.django_db
@scopes_disabled()
def test_import(organizer, event, item, quota):  # noqa
    organizer.settings.blocked_emails = LIST
    user = User.objects.create_user("import@dummy.test", "x")
    settings = {**DEFAULT_SETTINGS, "email": "csv:C", "item": f"static:{item.pk}"}
    import_orders.apply(args=(event.pk, inputfile_factory().id, settings, "en", user.pk))
    assert Order.objects.filter(event=event, email__iexact="schneider@example.org").count() == 0


@pytest.mark.django_db
@scopes_disabled()
def test_import_of_others(organizer, event, item, quota):  # noqa
    organizer.settings.blocked_emails = "nobody@else.test"
    user = User.objects.create_user("import@dummy.test", "x")
    settings = {**DEFAULT_SETTINGS, "email": "csv:C", "item": f"static:{item.pk}"}
    import_orders.apply(args=(event.pk, inputfile_factory().id, settings, "en", user.pk))
    assert Order.objects.filter(event=event, email="schneider@example.org").count() == 1
