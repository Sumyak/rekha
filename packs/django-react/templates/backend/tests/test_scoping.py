# ruff: noqa: I001  (the sample repo orders `modules` as first-party; Rekha's own lint does not know it)
"""Organisation scoping (R-TENANT): a scoped table refuses to be used outside `scoped(organisation)`, and
inside it sees and writes one organisation's rows only, through its related managers too. Run on two
tables made for each test (the test's transaction removes them). It is here, not in core's tests,
because it needs accounts' organisations, and core imports no other module."""

import logging
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from django.apps import apps
from django.db import connection, models, transaction
from django.db.models import ProtectedError

from modules.accounts.api import Organisation
from modules.core.api import ScopedManager, ScopedModel, UnscopedQuery, organisation_in_scope, scoped, unscoped

pytestmark = pytest.mark.django_db


def organisation(name: str) -> Any:
    return Organisation.objects.create(name=name)


def probe_models() -> tuple[Any, Any]:
    """Two scoped tables, defined for one test and taken out of the app registry after it, so no other
    test (one deleting an organisation, say) looks for their rows."""

    class ScopeShelf(ScopedModel):
        name = models.CharField(max_length=40)

        class Meta(ScopedModel.Meta):
            app_label = "core"
            managed = False  # made by the test itself, inside its transaction

    class ScopeBox(ScopedModel):
        shelf = models.ForeignKey(ScopeShelf, on_delete=models.CASCADE, related_name="boxes")
        spare_shelves = models.ManyToManyField(ScopeShelf, related_name="spare_boxes")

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
        for name in [n for n in apps.all_models["core"] if n.startswith("scope")]:  # the tables and the link table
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
    with pytest.raises(ProtectedError):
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
