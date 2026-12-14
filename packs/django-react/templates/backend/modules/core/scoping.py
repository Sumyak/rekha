"""Every query is scoped to one organisation (R-TENANT).

A table whose rows belong to an organisation is a `ScopedModel`. Its managers, related managers
included, refuse to run outside `scoped(organisation)`, and inside it they see that organisation's
rows only:

    with scoped(request.user.organisation):
        orders = Order.objects.filter(status="open")      # this organisation's orders, nothing else

Work that must cross organisations (a nightly total, a data fix) says why, and is logged:

    with unscoped("nightly totals across every shop"):
        ...

A row is written for the organisation in scope (filled in when left empty), and may link only to rows
of its own organisation: on save, in `update()`, `bulk_create()` and `bulk_update()`, and in a
many-to-many `add()`. Raw SQL can't be scoped, so `raw()` is refused, and rows can't be moved to
another organisation. Django's own internals (following a foreign key, a cascade) use the plain base
manager: the links they follow were checked when the row was written.
"""

import contextvars
import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any, ClassVar

from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.db.models.expressions import Combinable
from django.db.models.signals import m2m_changed

logger = logging.getLogger(__name__)

WHY = "Why: docs/rules.md#r-tenant"
ORGANISATION = ("organisation", "organisation_id")
_ALL = object()  # inside unscoped(): every organisation
_current: contextvars.ContextVar[Any] = contextvars.ContextVar("organisation_in_scope", default=None)


class UnscopedQuery(Exception):
    """A scoped table was used outside `scoped(organisation)`, or across organisations."""


def _refuse(where: str, what: str, fix: str) -> UnscopedQuery:
    return UnscopedQuery(f"R-TENANT broken in {where}: {what}.\nFix: {fix}. {WHY}")


def _in_scope(where: str) -> Any:
    """The organisation id in scope, or _ALL inside unscoped(). Refuses outside both."""
    value = _current.get()
    if value is None:
        raise _refuse(
            where,
            "a table of one organisation's rows was used outside scoped(organisation)",
            "wrap the work in `with scoped(organisation):` (from modules.core.api), with the signed-in "
            'user\'s organisation; work that must cross organisations goes in `with unscoped("why"):`',
        )
    return value


@contextmanager
def scoped(organisation: Any) -> Iterator[None]:
    """Inside this block, scoped tables read and write `organisation`'s rows only."""
    pk = getattr(organisation, "pk", None)
    if pk is None:
        raise ValueError("scoped() needs a saved organisation. Fix: pass the signed-in user's organisation.")
    token = _current.set(pk)
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def unscoped(reason: str) -> Iterator[None]:
    """Inside this block, scoped tables see every organisation. Logged, with the reason."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(
            "unscoped() needs the reason the work crosses organisations. "
            'Fix: write it, like unscoped("nightly totals across every shop").'
        )
    logger.warning("Data used across organisations: %s", reason.strip())
    token = _current.set(_ALL)
    try:
        yield
    finally:
        _current.reset(token)


def organisation_in_scope() -> Any:
    """The organisation id in scope (None outside scoped(), and inside unscoped())."""
    value = _current.get()
    return None if value is None or value is _ALL else value


class ScopedQuerySet(models.QuerySet):
    """The queries of a scoped table: no raw SQL, and no row moved to another organisation."""

    def raw(self, *args: Any, **kwargs: Any) -> Any:
        raise _refuse(
            self.model._meta.label,
            "raw SQL can't be scoped to an organisation",
            "use the ORM inside scoped(organisation)",
        )

    def update(self, **kwargs: Any) -> int:
        label = self.model._meta.label
        if set(ORGANISATION) & set(kwargs):
            raise _refuse(label, "rows can't be moved to another organisation", "make new rows")
        org = _in_scope(label)
        for key, value in kwargs.items():
            target, owner = _linked(self.model, key, value)
            if target is None or owner is None:
                continue
            # In scope, the rows are the scope's; across organisations, every row must be the linked row's.
            if (org is not _ALL and owner != org) or (org is _ALL and self.exclude(organisation_id=owner).exists()):
                raise _refuse(
                    label,
                    f"`{key}` links to another organisation's {target._meta.label} row",
                    "link only rows of the same organisation",
                )
        return super().update(**kwargs)

    def bulk_create(self, objs: Iterable[Any], *args: Any, **kwargs: Any) -> list[Any]:
        objs = list(objs)
        org = _in_scope(self.model._meta.label)
        for obj in objs:
            obj.stamp(org)
        return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs: Iterable[Any], fields: Iterable[str], *args: Any, **kwargs: Any) -> int:
        objs, fields = list(objs), list(fields)
        if set(ORGANISATION) & set(fields):
            raise _refuse(self.model._meta.label, "rows can't be moved to another organisation", "make new rows")
        org = _in_scope(self.model._meta.label)
        for obj in objs:
            obj.stamp(org)
        return super().bulk_update(objs, fields, *args, **kwargs)


def _linked(model: Any, key: str, value: Any) -> tuple[Any, Any]:
    """For `update(key=value)` that sets a link to a scoped row: (its model, its organisation id).
    (None, None) when it isn't one, or the value is an expression (F(), a subquery) of the rows' own."""
    if value is None or isinstance(value, Combinable):
        return None, None
    try:
        field = model._meta.get_field(key)
    except FieldDoesNotExist:
        field = next((f for f in model._meta.concrete_fields if f.attname == key), None)
    target = field.related_model if field is not None and (field.many_to_one or field.one_to_one) else None
    if not isinstance(target, type) or not issubclass(target, ScopedModel):
        return None, None
    pk = value.pk if isinstance(value, models.Model) else value
    row = target._base_manager.filter(pk=pk).values_list("organisation_id", flat=True).first()
    return (target, row) if row is not None else (None, None)  # a missing row: the database refuses the key


class ScopedManager(models.Manager):
    """Refuses outside scoped(); inside it, one organisation's rows. Related managers are made from it,
    so `shelf.boxes.all()` is scoped too. A custom manager of a scoped table subclasses this one."""

    _queryset_class = ScopedQuerySet

    def get_queryset(self) -> Any:
        org = _in_scope(self.model._meta.label)
        queryset = super().get_queryset()
        return queryset if org is _ALL else queryset.filter(organisation_id=org)


class ScopedModel(models.Model):
    """A table of one organisation's rows. Every model outside accounts and core subclasses it; a model
    that writes its own `class Meta` writes `class Meta(ScopedModel.Meta)`."""

    organisation = models.ForeignKey("accounts.Organisation", on_delete=models.PROTECT, related_name="+")
    organisation_id: Any

    objects: ClassVar[ScopedManager] = ScopedManager()  # pyright: ignore[reportIncompatibleVariableOverride]

    class Meta:
        abstract = True
        default_manager_name = "objects"

    def stamp(self, org: Any) -> None:
        """Fill in the organisation in scope; refuse another organisation's row, or a link to one."""
        if org is not _ALL:
            if self.organisation_id is None:
                self.organisation_id = org
            elif self.organisation_id != org:
                raise _refuse(
                    self._meta.label, "a row of another organisation was written", "write it in its own scope"
                )
        if self.organisation_id is None:
            return  # unscoped() without an organisation: the database refuses the empty column
        for field in self._meta.concrete_fields:
            target = field.related_model if field.many_to_one or field.one_to_one else None
            value = getattr(self, field.attname)
            if value is None or not isinstance(target, type) or not issubclass(target, ScopedModel):
                continue
            key = getattr(field, "target_field", None)
            lookup = {key.attname if key is not None else "pk": value, "organisation_id": self.organisation_id}
            if not target._base_manager.filter(**lookup).exists():
                raise _refuse(
                    self._meta.label,
                    f"`{field.name}` links to another organisation's {target._meta.label} row",
                    "link only rows of the same organisation",
                )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.stamp(_in_scope(self._meta.label))
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        org = _in_scope(self._meta.label)
        if org is not _ALL and self.organisation_id != org:
            raise _refuse(self._meta.label, "a row of another organisation was deleted", "delete it in its own scope")
        return super().delete(*args, **kwargs)


def _m2m_links_stay_in_one_organisation(
    sender: Any, instance: Any, action: str, model: Any, pk_set: Any, **kwargs: Any
) -> None:
    """A many-to-many `add()` (and `set()`) between scoped rows links rows of one organisation only."""
    if action != "pre_add" or not pk_set or not isinstance(instance, ScopedModel):
        return
    if not (isinstance(model, type) and issubclass(model, ScopedModel)):
        return
    if model._base_manager.filter(pk__in=pk_set).exclude(organisation_id=instance.organisation_id).exists():
        raise _refuse(
            instance._meta.label,
            f"a link to another organisation's {model._meta.label} row was added",
            "link only rows of the same organisation",
        )


m2m_changed.connect(_m2m_links_stay_in_one_organisation, dispatch_uid="rekha_scoped_m2m")
