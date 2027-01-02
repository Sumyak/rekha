# ruff: noqa: I001  (the sample repo orders `modules` as first-party; Rekha's own lint does not know it)
"""Organisation scoping (R-TENANT): a scoped table refuses to be used outside `scoped(organisation)`, and
inside it sees and writes one organisation's rows only, through its related managers too. Run on two
tables made for each test (the test's transaction removes them). It is here, not in core's tests,
because it needs accounts' organisations, and core imports no other module."""

import asyncio
import contextvars
import logging
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from asgiref.sync import async_to_sync
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import serializers
from django.core.exceptions import FieldError
from django.core.signals import request_finished, request_started
from django.db import DatabaseError, close_old_connections, connection, models, transaction
from django.db.models import Count, Exists, F, OuterRef, Prefetch, ProtectedError, Subquery, Value
from django.db.models.signals import post_save
from django.test import AsyncClient, Client
from django.urls import path
from ninja import NinjaAPI

from modules.accounts.api import Organisation, Role, create_user, require_role
from modules.core.api import ScopedManager, ScopedModel, UnscopedQuery, organisation_in_scope, scoped, unscoped

pytestmark = pytest.mark.django_db


def organisation(name: str) -> Any:
    return Organisation.objects.create(name=name)


def probe_models() -> tuple[Any, Any]:
    """Two scoped tables, defined for one test and taken out of the app registry after it, so no other
    test (one deleting an organisation, say) looks for their rows."""

    class ScopeShelf(ScopedModel):
        name = models.CharField(max_length=40)
        code = models.CharField(max_length=40, null=True, unique=True)

        class Meta(ScopedModel.Meta):
            app_label = "core"
            managed = False  # made by the test itself, inside its transaction

    class ScopeBox(ScopedModel):
        shelf = models.ForeignKey(ScopeShelf, on_delete=models.CASCADE, related_name="boxes")
        spare = models.ForeignKey(ScopeShelf, null=True, on_delete=models.PROTECT, related_name="spares")
        label = models.CharField(max_length=40, default="")
        spare_shelves = models.ManyToManyField(ScopeShelf, related_name="spare_boxes")
        # Keys to a table every organisation shares are hidden (`+`), so no query on it reaches these rows.
        buyer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
        watchers = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="+")

        class Meta(ScopedModel.Meta):
            app_label = "core"
            managed = False

    return ScopeShelf, ScopeBox


@pytest.fixture
def shops() -> Iterator[SimpleNamespace]:
    """The two tables, and two organisations: a and b."""
    shelf, box = probe_models()
    try:
        with connection.schema_editor() as editor:
            editor.create_model(shelf)
            editor.create_model(box)
        yield SimpleNamespace(Shelf=shelf, Box=box, a=organisation("Shop A"), b=organisation("Shop B"))
    finally:
        for name in [n for n in apps.all_models["core"] if n.startswith("scope")]:  # the tables and the link tables
            apps.all_models["core"].pop(name)
        apps.clear_cache()


def test_unscoped_query_raises_with_the_fix_in_the_message(shops):
    with pytest.raises(UnscopedQuery) as caught:
        shops.Shelf.objects.all()
    text = str(caught.value)
    assert text.startswith("R-TENANT broken in core.ScopeShelf: ")
    assert "\nFix: wrap the work in `with scoped(organisation):` (from modules.core.api)" in text
    assert text.endswith("Why: docs/rules.md#r-tenant")
    for refused in (
        lambda: shops.Shelf.objects.count(),
        lambda: shops.Shelf.objects.create(name="a"),
        lambda: shops.Shelf(name="a").save(),
        lambda: shops.Shelf.objects.bulk_create([shops.Shelf(name="a")]),
        lambda: shops.Shelf._default_manager.filter(name="a"),
    ):
        with pytest.raises(UnscopedQuery):
            refused()


def test_unscoped_needs_a_reason(shops, caplog):
    for reason in ("", "   ", None):
        with pytest.raises(ValueError, match="needs the reason"), unscoped(reason):  # type: ignore[arg-type]
            pass
    with caplog.at_level(logging.WARNING, logger="modules.core.scoping"), unscoped("nightly totals"):
        assert shops.Shelf.objects.count() == 0
        assert organisation_in_scope() is None
    assert "nightly totals" in caplog.text


def test_scoped_needs_a_saved_organisation():
    with pytest.raises(ValueError, match="saved organisation"), scoped(Organisation(name="Unsaved")):
        pass


def test_rows_made_under_one_organisation_are_invisible_under_another(shops):
    a, b, Shelf = shops.a, shops.b, shops.Shelf
    with scoped(a):
        shelf = Shelf.objects.create(name="front")
        assert shelf.organisation_id == a.pk and organisation_in_scope() == a.pk
    with scoped(b):
        assert Shelf.objects.count() == 0
        assert not Shelf.objects.filter(pk=shelf.pk).exists()
        with pytest.raises(Shelf.DoesNotExist):
            Shelf.objects.get(pk=shelf.pk)
        assert Shelf.objects.filter(pk=shelf.pk).update(name="taken") == 0
        assert Shelf.objects.filter(pk=shelf.pk).delete()[0] == 0
    with scoped(a):
        assert Shelf.objects.get(pk=shelf.pk).name == "front"
    with unscoped("the test reads both shops"):
        assert Shelf.objects.count() == 1


def test_a_row_is_written_for_the_organisation_in_scope(shops):
    a, b, Shelf = shops.a, shops.b, shops.Shelf
    with scoped(a):
        made = Shelf.objects.bulk_create([Shelf(name="one"), Shelf(name="two")])
        assert {row.organisation_id for row in made} == {a.pk}
        with pytest.raises(UnscopedQuery, match="a row of another organisation was written"):
            Shelf(name="theirs", organisation=b).save()
        with pytest.raises(UnscopedQuery, match="a row of another organisation was written"):
            Shelf.objects.bulk_create([Shelf(name="theirs", organisation=b)])


def test_many_rows_at_once_cost_the_same_queries_as_a_few(shops, django_assert_num_queries):
    a, Shelf, Box = shops.a, shops.Shelf, shops.Box
    with scoped(a):
        few, many = (Shelf.objects.bulk_create(Shelf(name=str(n)) for n in range(size)) for size in (2, 200))
        for shelves in (few, many):
            with django_assert_num_queries(2):  # one for the links to the shelves, one for the rows
                boxes = Box.objects.bulk_create(Box(shelf=shelf) for shelf in shelves)
            with django_assert_num_queries(2):
                Box.objects.bulk_update(boxes, ["label"])


def test_one_wrong_link_among_many_rows_is_refused(shops):
    a, b, Shelf, Box = shops.a, shops.b, shops.Shelf, shops.Box
    refused = pytest.raises(UnscopedQuery, match="`shelf` links to another organisation's core.ScopeShelf row")
    with scoped(b):
        theirs = Shelf.objects.create(name="theirs")
    with scoped(a):
        mine = Shelf.objects.create(name="mine")
        with refused:
            Box.objects.bulk_create([Box(shelf=mine), Box(shelf=theirs), Box(shelf=mine)])
        made = Box.objects.bulk_create([Box(shelf_id=str(mine.pk)), Box(shelf=mine)])  # "7" and 7 are one shelf
        assert len(made) == 2
        made[1].shelf = theirs
        with refused:
            Box.objects.bulk_update(made, ["shelf"])


def test_a_link_given_as_an_expression_is_checked_too(world):
    """Only the database knows which row an expression names."""
    Box, theirs, mine = world.Box, world.user_b.pk, world.user_a.pk
    with scoped(world.a):
        for user in (Value(theirs), Subquery(get_user_model().objects.filter(pk=theirs).values("pk")[:1])):
            refused = pytest.raises(UnscopedQuery, match="links to another organisation's accounts.User row")
            with refused:
                Box(shelf=world.shelf_a, buyer_id=user).save()
            with refused:
                Box.objects.bulk_create(
                    [Box(shelf=world.shelf_a, buyer_id=mine), Box(shelf=world.shelf_a, buyer_id=user)]
                )
            world.box_a.buyer_id = user
            with refused:
                Box.objects.bulk_update([world.box_a], ["buyer"])
        Box(shelf=world.shelf_a, buyer_id=Value(mine), label="ours").save()
        assert Box.objects.get(label="ours").buyer_id == mine


def test_a_link_to_a_row_saved_after_it_was_set_is_checked_too(shops):
    a, b, Shelf, Box = shops.a, shops.b, shops.Shelf, shops.Box
    shelf = Shelf(name="saved later, in the other organisation")
    box = Box(shelf=shelf)  # no key to check yet
    with scoped(b):
        shelf.save()
    with scoped(a), pytest.raises(UnscopedQuery, match="`shelf` links to another organisation's core.ScopeShelf row"):
        Box.objects.bulk_create([box])


def test_rows_cannot_move_to_another_organisation(shops):
    a, b, Shelf = shops.a, shops.b, shops.Shelf
    with scoped(a):
        shelf = Shelf.objects.create(name="front")
        with pytest.raises(UnscopedQuery, match="can't be moved"):
            Shelf.objects.update(organisation=b)
        with pytest.raises(UnscopedQuery, match="can't be moved"):
            Shelf.objects.filter(pk=shelf.pk).update(organisation_id=b.pk)
        shelf.organisation = b
        with pytest.raises(UnscopedQuery, match="can't be moved"):
            Shelf.objects.bulk_update([shelf], ["organisation"])
        with pytest.raises(UnscopedQuery, match="another organisation"):
            shelf.save()


def test_a_link_to_another_organisations_row_is_refused(shops):
    a, b, Shelf, Box = shops.a, shops.b, shops.Shelf, shops.Box
    with scoped(a):
        shelf = Shelf.objects.create(name="front")
    with scoped(b), pytest.raises(UnscopedQuery, match="links to another organisation's core.ScopeShelf row"):
        Box.objects.create(shelf=shelf)
    with unscoped("the test links across shops"):
        with pytest.raises(UnscopedQuery, match="another organisation's core.ScopeShelf row"):
            Box.objects.create(shelf=shelf, organisation=b)
        assert Box.objects.create(shelf=shelf, organisation=a).organisation_id == a.pk


def test_an_update_that_links_to_another_organisations_row_is_refused(shops):
    a, b, Shelf, Box = shops.a, shops.b, shops.Shelf, shops.Box
    with scoped(b):
        theirs = Shelf.objects.create(name="theirs")
    with scoped(a):
        mine = Shelf.objects.create(name="mine")
        box = Box.objects.create(shelf=mine)
        with pytest.raises(UnscopedQuery, match="`shelf` links to another organisation's core.ScopeShelf row"):
            Box.objects.filter(pk=box.pk).update(shelf=theirs)
        with pytest.raises(UnscopedQuery, match="`shelf_id` links to another organisation's core.ScopeShelf row"):
            Box.objects.update(shelf_id=theirs.pk)
        assert Box.objects.update(shelf=mine) == 1
    with unscoped("the test moves links across shops"), pytest.raises(UnscopedQuery, match="another organisation"):
        Box.objects.update(shelf=theirs)


def test_a_many_to_many_link_to_another_organisations_row_is_refused(shops):
    a, b, Shelf, Box = shops.a, shops.b, shops.Shelf, shops.Box
    with scoped(b):
        theirs = Shelf.objects.create(name="theirs")
    with scoped(a):
        mine = Shelf.objects.create(name="mine")
        box = Box.objects.create(shelf=mine)
        box.spare_shelves.add(mine)
        # add() runs in the caller's transaction, which a refusal spoils: each try gets its own savepoint.
        refused = pytest.raises(UnscopedQuery, match="a link to another organisation's core.ScopeShelf row")
        with refused, transaction.atomic():
            box.spare_shelves.add(theirs)
        with pytest.raises(UnscopedQuery, match="another organisation's core.ScopeShelf row"), transaction.atomic():
            box.spare_shelves.set([mine, theirs])
        assert list(box.spare_shelves.all()) == [mine]
    refused = pytest.raises(UnscopedQuery, match="a link to another organisation's core.ScopeBox row")
    with scoped(b), refused, transaction.atomic():
        theirs.spare_boxes.add(box)


def test_related_managers_are_scoped(shops):
    a, b, Shelf, Box = shops.a, shops.b, shops.Shelf, shops.Box
    with scoped(a):
        shelf = Shelf.objects.create(name="front")
        Box.objects.create(shelf=shelf)
        assert shelf.boxes.count() == 1
        assert isinstance(shelf.boxes, ScopedManager)
    with pytest.raises(UnscopedQuery):
        shelf.boxes.all()
    with scoped(b):
        assert shelf.boxes.count() == 0


def test_raw_sql_is_refused(shops):
    with scoped(shops.a), pytest.raises(UnscopedQuery, match="raw SQL can't be scoped"):
        shops.Shelf.objects.raw("SELECT * FROM core_scopeshelf")


def test_another_organisations_row_cannot_be_deleted(shops):
    a, b, Shelf = shops.a, shops.b, shops.Shelf
    with scoped(b):
        theirs = Shelf.objects.create(name="theirs")
    with scoped(a), pytest.raises(UnscopedQuery, match="a row of another organisation was deleted"):
        theirs.delete()
    with scoped(b):
        theirs.delete()
        assert Shelf.objects.count() == 0


def test_an_organisation_with_rows_cannot_be_deleted(shops):
    with scoped(shops.a):
        shops.Shelf.objects.create(name="front")
    with pytest.raises(UnscopedQuery):  # deleting it looks for its rows, which needs a scope like any read
        shops.a.delete()
    with unscoped("the test deletes a shop"), pytest.raises(ProtectedError):
        shops.a.delete()
    with scoped(shops.a), pytest.raises(ProtectedError):
        shops.a.delete()


def test_the_scope_ends_with_its_block(shops):
    a, b = shops.a, shops.b
    with scoped(a):
        with scoped(b):
            assert organisation_in_scope() == b.pk
        assert organisation_in_scope() == a.pk
    assert organisation_in_scope() is None
    with pytest.raises(UnscopedQuery):
        shops.Shelf.objects.all()


# --- the ways round the scope that were tried (each was a leak once, or could be) -----------------------------


@pytest.fixture
def world(shops) -> SimpleNamespace:
    """Shop A and shop B, each with a user, a shelf and a box on it."""
    role = next(iter(Role))
    shops.user_a = create_user("owner@a.example.test", role, organisation=shops.a)
    shops.user_b = create_user("owner@b.example.test", role, organisation=shops.b)
    shops.nobody = create_user("support@example.test", role)  # a user of no organisation
    with scoped(shops.a):
        shops.shelf_a = shops.Shelf.objects.create(name="a-shelf", code="A")
        shops.box_a = shops.Box.objects.create(shelf=shops.shelf_a, label="a-box", buyer=shops.user_a)
    with scoped(shops.b):
        shops.shelf_b = shops.Shelf.objects.create(name="b-shelf", code="B")
        shops.box_b = shops.Box.objects.create(shelf=shops.shelf_b, label="b-box", buyer=shops.user_b)
    return shops


def shop_b_is_untouched(world) -> None:
    with unscoped("the test reads both shops"):
        shelf = world.Shelf.objects.get(pk=world.shelf_b.pk)
        box = world.Box.objects.get(pk=world.box_b.pk)
        assert (shelf.name, shelf.organisation_id) == ("b-shelf", world.b.pk)
        assert (box.label, box.organisation_id, box.shelf_id) == ("b-box", world.b.pk, world.shelf_b.pk)
        assert world.Shelf.objects.filter(organisation=world.b).count() == 1


def test_scoped_takes_an_organisation_not_a_user_or_an_id(world):
    """`scoped(request.user)` would scope to whichever organisation has the user's id."""
    for wrong in (world.user_a, world.a.pk, str(world.a.pk), None, world.shelf_a):
        with pytest.raises(ValueError, match="needs a saved organisation"), scoped(wrong):
            pass
    assert organisation_in_scope() is None


def test_the_base_manager_is_scoped_too(world):
    """Django follows keys, refreshes and saves rows through the base manager."""
    Shelf, Box = world.Shelf, world.Box
    for manager in (Shelf._base_manager, Shelf._default_manager, Shelf._meta.base_manager, Shelf._meta.default_manager):
        with pytest.raises(UnscopedQuery):
            manager.all()
        with scoped(world.a):
            assert [s.name for s in manager.all()] == ["a-shelf"]
    with scoped(world.a):
        forged = Shelf(pk=world.shelf_b.pk)
        with pytest.raises(Shelf.DoesNotExist):
            forged.refresh_from_db()
        with pytest.raises(Shelf.DoesNotExist):
            _ = Box(shelf_id=world.shelf_b.pk).shelf
        box = Box.objects.get(pk=world.box_a.pk)
        assert box.shelf.name == "a-shelf"
    with pytest.raises(UnscopedQuery):  # a key followed after the scope ended
        _ = Box(shelf_id=world.shelf_a.pk).shelf


def test_a_model_with_a_meta_of_its_own_keeps_its_scoped_managers():
    class ScopeLoose(ScopedModel):
        class Meta:  # pyright: ignore[reportIncompatibleVariableOverride]  (on purpose: not Meta(ScopedModel.Meta))
            app_label = "core"
            managed = False

    try:
        assert isinstance(ScopeLoose._base_manager, ScopedManager)
        assert isinstance(ScopeLoose._default_manager, ScopedManager)
    finally:
        apps.all_models["core"].pop("scopeloose")
        apps.clear_cache()


def test_every_way_of_reading_sees_one_organisation(world):
    Shelf, Box = world.Shelf, world.Box
    with scoped(world.a):
        assert list(Box.objects.values_list("label", flat=True)) == ["a-box"]
        assert Box.objects.aggregate(n=Count("id"))["n"] == 1
        assert list(Shelf.objects.annotate(n=Count("boxes")).values_list("name", "n")) == [("a-shelf", 1)]
        assert list(Shelf.objects.values_list("boxes__label", flat=True)) == ["a-box"]
        label = Box.objects.filter(shelf=OuterRef("pk")).values("label")[:1]
        assert list(Shelf.objects.annotate(label=Subquery(label)).values_list("label", flat=True)) == ["a-box"]
        assert Shelf.objects.filter(Exists(Box.objects.filter(shelf=OuterRef("pk")))).count() == 1
        assert Box.objects.in_bulk([world.box_a.pk, world.box_b.pk]).keys() == {world.box_a.pk}
        assert [b.label for b in Box.objects.iterator()] == ["a-box"]
        both = Box.objects.filter(label="a-box").union(Box.objects.filter(label="b-box"))
        assert [b.label for b in both] == ["a-box"]
        assert [b.label for b in Box.objects.all().intersection(Box.objects.all())] == ["a-box"]
        either = Box.objects.filter(label="a-box") | Box.objects.filter(label="b-box")
        assert [b.label for b in either] == ["a-box"]
        assert [b.shelf.name for b in Box.objects.select_related("shelf")] == ["a-shelf"]
        assert [[b.label for b in s.boxes.all()] for s in Shelf.objects.prefetch_related("boxes")] == [["a-box"]]
        assert not Box.objects.filter(shelf__name="b-shelf").exists()
        assert not Box.objects.filter(shelf=world.shelf_b).exists()
        assert not Box.objects.filter(shelf__boxes__label="b-box").exists()
        assert not Box.objects.exclude(organisation=world.a).exists()
        assert not Box.objects.filter(label=F("shelf__name")).exists()
        assert Shelf.objects.filter(boxes__in=Box.objects.all()).count() == 1
        assert "b-box" not in serializers.serialize("json", Box.objects.all())
        assert list(world.shelf_b.boxes.all()) == []  # their shelf's related manager, in my scope
        with pytest.raises(UnscopedQuery, match="extra"):
            Box.objects.extra(select={"theirs": "SELECT label FROM core_scopebox ORDER BY id DESC LIMIT 1"})


def test_a_shared_table_has_no_way_into_scoped_rows(world):
    """Users are shared by every organisation: a key to them is hidden (`+`), so a query on users has no
    name to join to an organisation's rows by (ScopedModel.check and the leak test refuse a key that isn't
    hidden; the scoped-data check refuses a lookup written through `+` itself)."""
    users = get_user_model().objects
    for name in ("scopebox", "scopebox_set", "buyer", "watchers", "core_scopebox"):
        with pytest.raises(FieldError):
            list(users.values_list(f"{name}__label", flat=True))
    for name in ("scopeshelf", "scopeshelf_set", "core_scopeshelf"):
        with pytest.raises(FieldError):
            list(Organisation.objects.values_list(f"{name}__name", flat=True))
    assert not hasattr(world.user_b, "scopebox_set") and not hasattr(world.b, "scopeshelf_set")


def test_a_key_to_a_shared_table_must_be_hidden():
    class ScopeOpen(ScopedModel):
        buyer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
        fans = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="fan_of")
        hidden = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")

        class Meta(ScopedModel.Meta):
            app_label = "core"
            managed = False

    try:
        found = [e for e in ScopeOpen.check() if e.id == "rekha.E001"]
        assert [e.msg.split(": ")[0] for e in found] == ["R-TENANT broken in core.ScopeOpen"] * 2
        assert "`buyer` links to accounts.User" in found[0].msg and "`fans` links to accounts.User" in found[1].msg
        assert 'Fix: give the key related_name="+"' in found[0].msg
        assert found[0].msg.endswith("Why: docs/rules.md#r-tenant")
    finally:
        for name in [n for n in apps.all_models["core"] if n.startswith("scopeopen")]:
            apps.all_models["core"].pop(name)
        apps.clear_cache()


def test_a_manager_that_leaves_rows_out_has_a_name_of_its_own():
    """Django saves and follows keys through `objects`: a row it hides can't be saved."""

    class OpenOnly(ScopedManager):
        def get_queryset(self) -> Any:
            return super().get_queryset().exclude(name="closed")

    class ScopeHides(ScopedModel):
        name = models.CharField(max_length=10)
        objects = OpenOnly()  # pyright: ignore[reportAssignmentType]

        class Meta(ScopedModel.Meta):
            app_label = "core"
            managed = False

    class ScopeShows(ScopedModel):
        name = models.CharField(max_length=10)
        open = OpenOnly()

        class Meta(ScopedModel.Meta):
            app_label = "core"
            managed = False

    class ScopeNames(ScopedModel):
        name = models.CharField(max_length=10)
        open = OpenOnly()

        class Meta(ScopedModel.Meta):
            app_label = "core"
            managed = False
            base_manager_name = "open"

    class ScopePlainMeta(ScopedModel):
        name = models.CharField(max_length=10)
        open = OpenOnly()

        # Without ScopedModel.Meta the first manager here is what a link from another table uses.
        class Meta:  # pyright: ignore[reportIncompatibleVariableOverride]
            app_label = "core"
            managed = False

    try:
        found = [e.msg for e in ScopeHides.check() if e.id == "rekha.E004"]
        assert len(found) == 1 and "core.ScopeHides.objects" in found[0] and "`active = OpenOnly()`" in found[0]
        assert [e for e in ScopeShows.check() if e.id == "rekha.E004"] == []
        for model in (ScopeNames, ScopePlainMeta):
            assert [f"{model._meta.label}.open has" in e.msg for e in model.check() if e.id == "rekha.E004"] == [True]
    finally:
        for name in ("scopehides", "scopeshows", "scopenames", "scopeplainmeta"):
            apps.all_models["core"].pop(name)
        apps.clear_cache()


def test_a_query_runs_only_in_the_scope_that_made_it(world):
    Shelf = world.Shelf
    with scoped(world.a):
        made_in_a = Shelf.objects.filter(name__startswith="a")
        assert made_in_a.count() == 1
    for run in (lambda: list(made_in_a), made_in_a.count, made_in_a.exists, lambda: str(made_in_a.query)):
        with pytest.raises(UnscopedQuery, match="ran outside the scope that made it"):
            run()
        with scoped(world.b), pytest.raises(UnscopedQuery, match="ran outside the scope that made it"):
            run()
    with scoped(world.b):
        theirs = world.Box.objects.all()
    with scoped(world.a), pytest.raises(UnscopedQuery):
        list(Shelf.objects.prefetch_related(Prefetch("boxes", queryset=theirs)))
    with unscoped("the test runs shop A's query"):
        assert [s.name for s in made_in_a] == ["a-shelf"]


def test_a_row_cannot_be_overwritten_by_its_key(world):
    """`Shelf(pk=theirs).save()` is an UPDATE by key: it must not reach another organisation's row."""
    Shelf = world.Shelf
    theirs = world.shelf_b.pk
    with scoped(world.a):
        for forged in (Shelf(pk=theirs, name="taken"), Shelf(pk=theirs, name="taken", organisation_id=world.a.pk)):
            with pytest.raises(DatabaseError), transaction.atomic():
                forged.save()  # no row of mine to update, and the key is taken
            with pytest.raises(DatabaseError), transaction.atomic():
                forged.save(update_fields=["name"])
            with pytest.raises(DatabaseError), transaction.atomic():
                forged.save(force_update=True)
        claimed = Shelf(pk=theirs, name="taken", organisation_id=world.a.pk)
        assert Shelf.objects.bulk_update([claimed], ["name"]) == 0
        with pytest.raises(UnscopedQuery, match="a row of another organisation was written"):
            claimed.organisation_id = world.b.pk
            claimed.save_base()
    shop_b_is_untouched(world)


def test_a_row_cannot_be_deleted_by_its_key(world):
    Shelf = world.Shelf
    with scoped(world.b):
        lone = Shelf.objects.create(name="lone")
    with scoped(world.a):
        with pytest.raises(UnscopedQuery, match="a row of another organisation was deleted"):
            Shelf(pk=lone.pk, organisation_id=world.a.pk).delete()
        assert Shelf(pk=10**9, organisation_id=world.a.pk).delete()[0] == 0  # no such row: nothing to refuse
    with scoped(world.b):
        assert Shelf.objects.filter(pk=lone.pk).exists()


def test_an_upsert_cannot_overwrite_another_organisations_row(world):
    Shelf = world.Shelf
    with scoped(world.a):
        for row, unique in (
            (Shelf(pk=world.shelf_b.pk, name="taken"), ["id"]),
            (Shelf(name="taken", code="B"), ["code"]),
        ):
            with pytest.raises(UnscopedQuery, match="an upsert could overwrite another organisation's row"):
                Shelf.objects.bulk_create([row], update_conflicts=True, unique_fields=unique, update_fields=["name"])
        with pytest.raises(UnscopedQuery, match="an upsert could overwrite"):
            Shelf.objects.bulk_create([Shelf(name="x", code="B")], None, False, True, ["name"], ["code"])
    with unscoped("the test upserts across shops"), pytest.raises(UnscopedQuery, match="an upsert could overwrite"):
        Shelf.objects.bulk_create(
            [Shelf(name="taken", code="B", organisation=world.a)],
            update_conflicts=True,
            unique_fields=["code"],
            update_fields=["name"],
        )
    shop_b_is_untouched(world)
    with scoped(world.a):  # conflicts left alone are fine: nothing is overwritten
        Shelf.objects.bulk_create([Shelf(name="x", code="B")], ignore_conflicts=True)
    shop_b_is_untouched(world)


def test_a_related_manager_cannot_take_or_give_another_organisations_row(world):
    with scoped(world.a):
        with pytest.raises(UnscopedQuery), transaction.atomic():
            world.shelf_b.boxes.add(world.box_a)  # my box onto their shelf
        world.shelf_a.boxes.add(world.box_b)  # their box isn't one of this scope's rows: nothing changes
        world.shelf_a.boxes.set([world.box_a, world.box_b])
        assert [b.pk for b in world.shelf_a.boxes.all()] == [world.box_a.pk]
        with pytest.raises(UnscopedQuery), transaction.atomic():
            world.shelf_a.boxes.add(world.box_b, bulk=False)
    shop_b_is_untouched(world)
    with scoped(world.a):
        assert world.Box.objects.get(pk=world.box_a.pk).shelf_id == world.shelf_a.pk


def test_get_or_create_with_another_organisations_key_is_refused(world):
    Box = world.Box
    with scoped(world.a):
        for theirs in ({"shelf": world.shelf_b}, {"shelf_id": world.shelf_b.pk}):
            with pytest.raises(UnscopedQuery, match="another organisation's core.ScopeShelf row"):
                Box.objects.get_or_create(label="new", **theirs)
            with pytest.raises(UnscopedQuery, match="another organisation's core.ScopeShelf row"):
                Box.objects.update_or_create(label="a-box", defaults=theirs)
        assert Box.objects.get_or_create(label="b-box", defaults={"shelf": world.shelf_a})[1]  # theirs isn't found
        Box.objects.update(spare=F("shelf"))
        Box.objects.update(spare_id=Subquery(world.Shelf.objects.filter(name="b-shelf").values("pk")[:1]))
        assert set(Box.objects.values_list("spare_id", flat=True)) == {None}  # a scoped subquery finds mine only
    shop_b_is_untouched(world)


def test_a_link_to_another_organisations_user_is_refused(world):
    """Users are shared, but each belongs to an organisation (or to none: support staff)."""
    Box = world.Box
    refused = pytest.raises(UnscopedQuery, match="links to another organisation's accounts.User row")
    with scoped(world.a):
        with refused:
            Box.objects.create(shelf=world.shelf_a, buyer=world.user_b)
        with refused:
            Box.objects.filter(pk=world.box_a.pk).update(buyer=world.user_b)
        with refused:
            Box.objects.bulk_create([Box(shelf=world.shelf_a, buyer_id=world.user_b.pk)])
        with pytest.raises(UnscopedQuery, match="another organisation's accounts.User row"), transaction.atomic():
            world.box_a.watchers.add(world.user_b)
        world.box_a.watchers.add(world.user_a, world.nobody)
        assert Box.objects.filter(pk=world.box_a.pk).update(buyer=world.nobody) == 1
        assert Box.objects.create(shelf=world.shelf_a, buyer=world.user_a).buyer_id == world.user_a.pk


def test_many_to_many_links_change_only_in_their_rows_scope(world):
    with scoped(world.b):
        world.box_b.spare_shelves.add(world.shelf_b)
    for change in (
        lambda: world.box_b.spare_shelves.clear(),
        lambda: world.box_b.spare_shelves.remove(world.shelf_b),
        lambda: world.box_b.watchers.add(world.user_b),
        lambda: world.shelf_b.spare_boxes.clear(),
        lambda: world.Box(pk=world.box_b.pk, organisation_id=world.a.pk).spare_shelves.clear(),  # a forged row
    ):
        with pytest.raises(UnscopedQuery), transaction.atomic():
            change()  # outside every scope
        with scoped(world.a), pytest.raises(UnscopedQuery), transaction.atomic():
            change()  # in another organisation's scope
    with pytest.raises(UnscopedQuery), transaction.atomic():
        world.box_b.spare_shelves.set([])
    with scoped(world.a):
        world.box_b.spare_shelves.set([])  # their links aren't among this scope's rows: nothing changes
    with scoped(world.b):
        assert list(world.box_b.spare_shelves.all()) == [world.shelf_b]
        assert list(world.box_b.watchers.all()) == []
        world.box_b.spare_shelves.clear()
        assert list(world.box_b.spare_shelves.all()) == []


def test_the_scope_ends_when_its_block_raises(world):
    with pytest.raises(RuntimeError), scoped(world.a):
        raise RuntimeError("stop")
    with pytest.raises(RuntimeError), unscoped("the test stops half way"):
        raise RuntimeError("stop")
    assert organisation_in_scope() is None
    with pytest.raises(UnscopedQuery):
        world.Shelf.objects.count()


def test_another_thread_starts_outside_every_scope(world):
    seen: list[Any] = []

    def work() -> None:
        try:
            world.Shelf.objects.all()
            seen.append("ran")
        except UnscopedQuery:
            seen.append("refused")

    def scope_here() -> Any:
        with scoped(world.a):
            return organisation_in_scope()

    with scoped(world.a), ThreadPoolExecutor(1) as pool:
        thread = threading.Thread(target=work)
        thread.start()
        thread.join()
        pool.submit(work).result()
        assert pool.submit(scope_here).result() == world.a.pk
        assert pool.submit(organisation_in_scope).result() is None  # nothing stays behind in the pool's thread
    assert seen == ["refused", "refused"]


def test_tasks_running_side_by_side_keep_their_own_scope(world):
    async def as_shop(shop: Any, wait: float) -> Any:
        with scoped(shop):
            await asyncio.sleep(wait)
            return organisation_in_scope()

    async def together() -> list[Any]:
        return list(await asyncio.gather(as_shop(world.a, 0.02), as_shop(world.b, 0.01), as_shop(world.a, 0)))

    assert asyncio.run(together()) == [world.a.pk, world.b.pk, world.a.pk]
    assert organisation_in_scope() is None


@contextmanager
def a_request() -> Iterator[None]:
    """What the server does around each request. As Django's test client does it: without closing the
    test's own database connection."""
    for signal in (request_started, request_finished):
        signal.disconnect(close_old_connections)
    try:
        request_started.send(sender=None, environ={})
        yield
        request_finished.send(sender=None)
    finally:
        for signal in (request_started, request_finished):
            signal.connect(close_old_connections)


def test_a_request_starts_outside_every_scope(world):
    """A generator paused inside `with scoped(...)` (a streamed export the reader dropped) leaves its scope
    behind in the worker thread. The next request must not start inside it."""

    def export(shop: Any) -> Iterator[int]:
        with scoped(shop):
            yield 1
            yield 2

    seen: dict[str, Any] = {}

    def worker_thread() -> None:
        seen["dropped"] = export(world.a)
        next(seen["dropped"])  # paused inside the scope, never finished
        seen["left behind"] = organisation_in_scope()
        with a_request():
            seen["next request"] = organisation_in_scope()
            try:
                world.Shelf.objects.all()
            except UnscopedQuery:
                seen["refused"] = True

    thread = contextvars.copy_context()
    thread.run(worker_thread)
    thread.run(seen["dropped"].close)
    assert seen["left behind"] == world.a.pk  # what Python does: the generator's scope is its caller's too
    assert seen["next request"] is None and seen["refused"]


def test_a_request_made_inside_a_scope_does_not_inherit_it(world, client):
    """A test that calls the API from inside `with scoped(...)` must not hide an endpoint that forgot its
    own scope; the test's scope is back once the request is over."""
    during: list[Any] = []

    def note(**kwargs: Any) -> None:
        during.append(organisation_in_scope())

    with scoped(world.a):
        with a_request():
            assert organisation_in_scope() is None
        assert organisation_in_scope() == world.a.pk
        request_started.connect(note)
        try:
            client.get("/no-such-page")
        finally:
            request_started.disconnect(note)
        assert during == [None]
        assert organisation_in_scope() == world.a.pk and world.Shelf.objects.count() == 1
    assert organisation_in_scope() is None


# An API made up here: each way to another organisation's rows, on a route that may read across and on one that may not.
made = NinjaAPI(urls_namespace="whose-data-opens")
OTHER: list[Any] = []


def everyones(open_all: Any = unscoped) -> list[str]:
    with open_all("a helper in any file"):
        return ["opened"]


def another() -> list[str]:
    with scoped(OTHER[0]):
        return ["opened"]


def people() -> list[str]:
    return sorted(get_user_model().objects.values_list("email", flat=True))


def organisations() -> list[str]:
    return sorted(Organisation.objects.values_list("name", flat=True))


WAYS = {way.__name__: way for way in (everyones, another, people, organisations)}


def add(name: str, way: Any) -> None:
    def answer(request: Any) -> list[str]:
        return way()

    made.post(f"/{name}", auth=require_role(*Role), operation_id=name)(answer)
    made.post(f"/across/{name}", auth=require_role(*Role, across=True), operation_id=f"across_{name}")(answer)
    made.post(f"/open/{name}", auth=None, operation_id=f"open_{name}")(answer)


for each in WAYS:
    add(each, WAYS[each])

urlpatterns = [path("made/", made.urls)]


@pytest.mark.urls(__name__)
def test_whoever_is_signed_in_opens_their_own_organisation_only_however_the_code_goes_there():
    ours, theirs = organisation("Ours"), organisation("Theirs")
    OTHER[:] = [theirs]
    role = next(iter(Role))
    signed_in = Client(raise_request_exception=False)
    signed_in.force_login(create_user("ours@example.test", role, organisation=ours))
    create_user("theirs@example.test", role, organisation=theirs)

    def answers(where: str) -> list[Any]:
        found = [signed_in.post(f"/made/{where}{name}") for name in WAYS]
        return [got.json() if got.status_code == 200 else got.status_code for got in found]

    assert answers("") == [500, 500, ["ours@example.test"], ["Ours"]]
    both = [["opened"], ["opened"], ["ours@example.test", "theirs@example.test"], ["Ours", "Theirs"]]
    assert answers("across/") == both
    assert answers("open/") == both  # nobody to hold it to: the owner opened it
    assert everyones() and organisations() == ["Ours", "Theirs"]  # nothing is left behind for what runs next


@pytest.mark.urls(__name__)
@pytest.mark.django_db(transaction=True)
def test_the_same_holds_for_an_asynchronous_server():
    ours = organisation("Ours")
    organisation("Theirs")
    signed_in = AsyncClient(raise_request_exception=False)
    signed_in.force_login(create_user("ours@example.test", next(iter(Role)), organisation=ours))

    async def answers() -> list[Any]:
        found = [await signed_in.post(f"/made/{name}") for name in ("everyones", "organisations")]
        return [got.json() if got.status_code == 200 else got.status_code for got in found]

    assert async_to_sync(answers)() == [500, ["Ours"]]


def test_signal_handlers_run_in_the_callers_scope(world):
    Shelf = world.Shelf
    seen: list[Any] = []

    def on_shelf(sender: Any, **kwargs: Any) -> None:
        seen.append(sorted(Shelf.objects.values_list("name", flat=True)))

    def on_user(sender: Any, **kwargs: Any) -> None:
        Shelf.objects.count()

    post_save.connect(on_shelf, sender=Shelf)
    post_save.connect(on_user, sender=get_user_model())
    try:
        with scoped(world.a):
            Shelf.objects.create(name="a-two")
        with pytest.raises(UnscopedQuery):  # a handler on a shared table has no scope of its own
            create_user("new@a.example.test", next(iter(Role)), organisation=world.a)
    finally:
        post_save.disconnect(on_shelf, sender=Shelf)
        post_save.disconnect(on_user, sender=get_user_model())
    assert seen == [["a-shelf", "a-two"]]


def test_one_scope_inside_another(world):
    Shelf, Box = world.Shelf, world.Box
    with scoped(world.a):
        mine = Shelf.objects.get(pk=world.shelf_a.pk)
        with scoped(world.b):
            assert [s.name for s in Shelf.objects.all()] == ["b-shelf"]
            mine.name = "moved"
            with pytest.raises(UnscopedQuery, match="a row of another organisation was written"):
                mine.save()
            with pytest.raises(UnscopedQuery, match="another organisation's core.ScopeShelf row"):
                Box.objects.create(shelf=mine)
            with pytest.raises(UnscopedQuery, match="a row of another organisation was deleted"):
                mine.delete()
        assert [s.name for s in Shelf.objects.all()] == ["a-shelf"]
