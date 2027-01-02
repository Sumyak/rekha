"""Every query is scoped to one organisation (R-TENANT).

A table whose rows belong to an organisation is a `ScopedModel`. Its managers (the base manager Django
itself follows keys with, and related managers, included) refuse to run outside
`scoped(organisation)`, and inside it they see that organisation's rows only:

    with scoped(request.user.organisation):
        orders = list(Order.objects.filter(status="open"))    # this organisation's orders, nothing else

Work that must cross organisations (a nightly total, a data fix) says why, and is logged:

    with unscoped("nightly totals across every shop"):
        ...

What holds, whatever the code does through the ORM:
- A query runs only inside the scope that made it: read the rows (`list(...)`, `.count()`) inside the
  block. A key followed later (`order.customer`) needs the scope too.
- A row is written for the organisation in scope (filled in when left empty), and may link only to
  rows of its own organisation: on save, in `update()`, `bulk_create()`, `bulk_update()`, and in a
  related manager's or a many-to-many's `add()`. A user (a table every organisation shares) may be
  linked when they belong to the same organisation, or to none.
- A row can't be reached by its key from another scope: `Order(pk=theirs).save()`, `.delete()` and
  `.refresh_from_db()` find no row; an upsert names `organisation` in its `unique_fields`.
- Rows can't be moved to another organisation. Raw SQL can't be scoped, so `raw()` and `extra()` are
  refused.
- A key to a shared table (users) is hidden, `related_name="+"`, so no query on the shared table can
  join to an organisation's rows (`ScopedModel.check`, and the leak test).
- While the app answers somebody who is signed in, only their organisation opens, whichever way the code goes
  there: `scoped(another)` and `unscoped()` are refused, and `User.objects` and `Organisation.objects` give their
  own. Only a route with `auth=require_screen(..., across=True)` may read across, and the owner decides which
  (docs/decisions/README.md). A thread of its own would not know whom the app is answering, so the scoped-data check
  refuses one; and nothing holds what a cache keeps: put the organisation in its key.
- A request starts outside every scope, whatever an earlier one left behind in its thread. Never
  `yield` inside `with scoped(...)`: a generator's scope is its caller's too while it is paused.
"""

import contextvars
import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any, ClassVar

from django.apps import apps
from django.core import checks
from django.core.exceptions import FieldDoesNotExist
from django.core.handlers.asgi import ASGIRequest
from django.core.signals import request_finished, request_started
from django.db import models
from django.db.models import Value
from django.db.models.expressions import Combinable
from django.db.models.signals import m2m_changed

logger = logging.getLogger(__name__)

WHY = "Why: docs/rules.md#r-tenant"
ORGANISATION = ("organisation", "organisation_id")
ORGANISATION_MODEL = "accounts.Organisation"  # by label: core imports no other module
_ALL = object()  # inside unscoped(): every organisation
_current: contextvars.ContextVar[Any] = contextvars.ContextVar("organisation_in_scope", default=None)
# (their organisation's id, may the route read across) while the app answers somebody who is signed in
_answering: contextvars.ContextVar[tuple[Any, bool] | None] = contextvars.ContextVar("answering", default=None)
_before_request: contextvars.ContextVar[Any] = contextvars.ContextVar("scope_before_request", default=None)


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


def answer_for(request: Any, organisation_id: Any, *, across: bool) -> None:
    """Until this request ends, only this organisation opens. For accounts' guard of a route (RoleAuth)."""
    # A guard called by hand, outside a request, holds nobody. An asynchronous request has a context of its own, which
    # ends with it and which `request_started` doesn't reach.
    if _before_request.get() is not None or isinstance(request, ASGIRequest):
        _answering.set((organisation_id, across))


def _allowed(organisation_id: Any) -> None:
    """Refuses to open an organisation, or (_ALL) every one, that isn't for whom the app is answering."""
    who = _answering.get()
    if who is None or who[1] or (organisation_id is not _ALL and organisation_id == who[0]):
        return
    raise _refuse(
        "a request",
        ("every organisation's rows were" if organisation_id is _ALL else "another organisation than theirs was")
        + " opened while answering somebody who is signed in",
        "work in `scoped(current_user(request).organisation)`. Is this page meant to read across organisations, like a "
        "head office's totals? Ask the owner; on a yes, `auth=require_screen(..., across=True)` on the route and a "
        "decision (docs/decisions/README.md)",
    )


def only_theirs(rows: models.QuerySet, field: str) -> models.QuerySet:
    """Of a table every organisation shares (users, the organisations themselves): while the app answers somebody who
    is signed in, the rows of their own organisation."""
    who = _answering.get()
    return rows if who is None or who[1] else rows.filter(**{field: who[0]})


@contextmanager
def scoped(organisation: Any) -> Iterator[None]:
    """Inside this block, scoped tables read and write `organisation`'s rows only."""
    # Only an organisation: `scoped(request.user)` would scope to whichever organisation has the user's id.
    if not isinstance(organisation, apps.get_model(ORGANISATION_MODEL)) or organisation.pk is None:
        raise ValueError(
            "scoped() needs a saved organisation, not a user or an id. "
            "Fix: pass the signed-in user's organisation, like scoped(request.user.organisation)."
        )
    _allowed(organisation.pk)
    token = _current.set(organisation.pk)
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
    _allowed(_ALL)
    logger.warning("Data used across organisations: %s", reason.strip())
    token = _current.set(_ALL)
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def whole_product(reason: str) -> Iterator[None]:
    """`unscoped` for what belongs to the whole product and is shown to nobody, whoever is being answered: old AI
    answers that go. For Rekha's own modules."""
    token = _answering.set(None)
    try:
        with unscoped(reason):
            yield
    finally:
        _answering.reset(token)


def organisation_in_scope() -> Any:
    """The organisation id in scope (None outside scoped(), and inside unscoped())."""
    value = _current.get()
    return None if value is None or value is _ALL else value


def _request_starts(**kwargs: Any) -> None:
    """A request starts outside every scope: a generator paused inside `with scoped(...)` (a streamed
    export the reader dropped) leaves its scope in the worker's thread, and a test may call the API from
    inside a scope. Neither may stand in for the endpoint's own `scoped(...)`."""
    _before_request.set(_current.set(None))
    _answering.set(None)


def _request_ends(**kwargs: Any) -> None:
    """Give the caller (a test's `with scoped(...)`) its scope back."""
    token = _before_request.get()
    _answering.set(None)
    if token is not None:
        _before_request.set(None)
        try:
            _current.reset(token)
        except (ValueError, RuntimeError):  # the response was closed somewhere else: nothing to give back
            _current.set(None)


request_started.connect(_request_starts, dispatch_uid="rekha_scope_request_starts")
request_finished.connect(_request_ends, dispatch_uid="rekha_scope_request_ends")


class _MadeFor(Value):
    """The organisation a query was made for, as the value its rows are matched against. The query runs
    only inside that organisation's scope (or unscoped()), however long it was kept before it ran."""

    def __init__(self, organisation_id: Any, label: str):
        super().__init__(organisation_id)
        self.label = label

    def as_sql(self, compiler: Any, connection: Any) -> Any:
        now = _current.get()
        if now is not _ALL and now != self.value:
            raise _refuse(
                self.label,
                "a query made inside scoped(organisation) ran outside the scope that made it",
                "read the rows (`list(...)`, `.count()`) inside the `with scoped(organisation):` block that makes "
                "the query, and never keep a query for another request",
            )
        return super().as_sql(compiler, connection)


def _every(model: Any) -> Any:
    """Every organisation's rows of `model`: for this file's own checks, never for the product's code."""
    return models.QuerySet(model)


def _has_organisation(model: Any) -> bool:
    """Whether the rows of `model` belong to an organisation: a scoped table, or a shared one with an
    `organisation` key of its own (users)."""
    if not isinstance(model, type) or not issubclass(model, models.Model):
        return False
    if issubclass(model, ScopedModel):
        return True
    field = next((f for f in model._meta.concrete_fields if f.attname == "organisation_id"), None)
    target = getattr(field, "related_model", None)
    return target is not None and target._meta.label == ORGANISATION_MODEL


def _other_organisations(target: Any, key: Any, values: set[Any], organisation_id: Any) -> bool:
    """Whether any `target` row whose `key` is in `values` can't be linked from `organisation_id`'s rows. A
    scoped row must be that organisation's; a shared row (a user) may also belong to no organisation."""
    if len(values) == 1:  # it may be an expression, which `in` doesn't take on every kind of key
        named = _every(target).filter(**{key.attname: next(iter(values))})
    else:
        named = _every(target).filter(**{f"{key.attname}__in": values})
    if issubclass(target, ScopedModel):
        return named.filter(organisation_id=organisation_id).count() < len(values)
    return named.exclude(organisation_id=organisation_id).exclude(organisation_id__isnull=True).exists()


def _stamp(objs: list[Any], org: Any) -> None:
    """Fill in the organisation in scope on rows of one table; refuse another organisation's row, or a link to
    one. One query for each link of the table, however many rows there are."""
    links: dict[Any, set[Any]] = {}  # (the link, the organisation of the rows) -> the keys named
    for obj in objs:
        if org is not _ALL:
            if obj.organisation_id is None:
                obj.organisation_id = org
            elif obj.organisation_id != org:
                raise _refuse(obj._meta.label, "a row of another organisation was written", "write it in its own scope")
        if obj.organisation_id is None:
            continue  # unscoped() without an organisation: the database refuses the empty column
        for field in obj._meta.concrete_fields:
            value = getattr(obj, field.attname)
            if value is None or field.attname == "organisation_id":
                continue
            if (field.many_to_one or field.one_to_one) and _has_organisation(field.related_model):
                if hasattr(value, "resolve_expression"):  # F(), a subquery: only the database knows, so on its own
                    links[field, obj.organisation_id, len(links)] = {value}
                else:
                    key = field.target_field.get_prep_value(value)  # "7" and 7 name one row
                    links.setdefault((field, obj.organisation_id, None), set()).add(key)
    for (field, organisation_id, _), values in links.items():
        if _other_organisations(field.related_model, field.target_field, values, organisation_id):
            raise _refuse(
                objs[0]._meta.label,
                f"`{field.name}` links to another organisation's {field.related_model._meta.label} row",
                "link only rows of the same organisation",
            )


class ScopedQuerySet(models.QuerySet):
    """The queries of a scoped table: no raw SQL, no row moved to another organisation, no upsert that
    could overwrite another organisation's row."""

    def raw(self, *args: Any, **kwargs: Any) -> Any:
        raise _refuse(
            self.model._meta.label,
            "raw SQL can't be scoped to an organisation",
            "use the ORM inside scoped(organisation)",
        )

    def extra(self, *args: Any, **kwargs: Any) -> Any:
        raise _refuse(
            self.model._meta.label,
            "extra() adds raw SQL, which can't be scoped to an organisation",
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

    def bulk_create(
        self,
        objs: Iterable[Any],
        batch_size: int | None = None,
        ignore_conflicts: bool = False,
        update_conflicts: bool = False,
        update_fields: Any = None,
        unique_fields: Any = None,
    ) -> list[Any]:
        objs = list(objs)
        label = self.model._meta.label
        org = _in_scope(label)
        # An upsert updates whichever row holds the conflicting key, in any organisation, unless the key
        # itself names the organisation.
        if update_conflicts and not set(ORGANISATION) & set(unique_fields or ()):
            raise _refuse(
                label,
                "an upsert could overwrite another organisation's row",
                "name `organisation` in unique_fields (a unique constraint on the organisation and the key), "
                "or change the rows with bulk_update()",
            )
        for obj in objs:  # a link to a row saved after it was set: its key is filled in now, so it is checked too
            obj._prepare_related_fields_for_save(operation_name="bulk_create")
        _stamp(objs, org)
        return super().bulk_create(
            objs,
            batch_size=batch_size,
            ignore_conflicts=ignore_conflicts,
            update_conflicts=update_conflicts,
            update_fields=update_fields,
            unique_fields=unique_fields,
        )

    def bulk_update(self, objs: Iterable[Any], fields: Iterable[str], *args: Any, **kwargs: Any) -> int:
        objs, fields = list(objs), list(fields)
        if set(ORGANISATION) & set(fields):
            raise _refuse(self.model._meta.label, "rows can't be moved to another organisation", "make new rows")
        org = _in_scope(self.model._meta.label)
        written = [self.model._meta.get_field(name) for name in fields]
        for obj in objs:
            obj._prepare_related_fields_for_save(operation_name="bulk_update", fields=written)
        _stamp(objs, org)
        return super().bulk_update(objs, fields, *args, **kwargs)


def _linked(model: Any, key: str, value: Any) -> tuple[Any, Any]:
    """For `update(key=value)` that sets a link to a row with an organisation: (its model, its
    organisation id). (None, None) when it isn't one, the row belongs to no organisation (a user who is
    support staff), or the value is an expression (F(), a subquery) of the rows' own."""
    if value is None or isinstance(value, Combinable):
        return None, None
    try:
        field = model._meta.get_field(key)
    except FieldDoesNotExist:
        field = next((f for f in model._meta.concrete_fields if f.attname == key), None)
    target = field.related_model if field is not None and (field.many_to_one or field.one_to_one) else None
    if not _has_organisation(target):
        return None, None
    pk = value.pk if isinstance(value, models.Model) else value
    row = _every(target).filter(pk=pk).values_list("organisation_id", flat=True).first()
    return (target, row) if row is not None else (None, None)  # a missing row: the database refuses the key


class ScopedManager(models.Manager):
    """Refuses outside scoped(); inside it, one organisation's rows. Related managers are made from it,
    so `shelf.boxes.all()` is scoped too. A custom manager of a scoped table subclasses this one; one that
    leaves rows out goes beside `objects`, under a name of its own (rekha.E004)."""

    _queryset_class = ScopedQuerySet

    def get_queryset(self) -> Any:
        label = self.model._meta.label
        org = _in_scope(label)
        queryset = super().get_queryset()
        return queryset if org is _ALL else queryset.filter(organisation_id=_MadeFor(org, label))


class ScopedModel(models.Model):
    """A table of one organisation's rows. Every model outside accounts and core subclasses it; a model
    that writes its own `class Meta` writes `class Meta(ScopedModel.Meta)`."""

    organisation = models.ForeignKey(ORGANISATION_MODEL, on_delete=models.PROTECT, related_name="+")
    organisation_id: Any

    objects: ClassVar[ScopedManager] = ScopedManager()  # pyright: ignore[reportIncompatibleVariableOverride]

    class Meta:
        abstract = True
        default_manager_name = "objects"
        # Django follows keys, refreshes, saves and deletes rows through the base manager: scoped too, so
        # `Order(pk=theirs).save()` and `Line(order_id=theirs).order` find no row of another organisation.
        base_manager_name = "objects"

    @classmethod
    def check(cls, **kwargs: Any) -> list[Any]:
        """Django's system check: a key to a table every organisation shares must be hidden, or a query
        on the shared table (`User.objects.values("orders__total")`) reads every organisation's rows."""
        errors = super().check(**kwargs)
        for field in [*cls._meta.local_fields, *cls._meta.local_many_to_many]:
            target = field.related_model
            if not isinstance(target, type) or not issubclass(target, models.Model) or issubclass(target, ScopedModel):
                continue
            if (field.remote_field.related_name or "").endswith("+"):
                continue
            errors.append(
                checks.Error(
                    f"R-TENANT broken in {cls._meta.label}: `{field.name}` links to {target._meta.label}, a table "
                    f"every organisation shares, so a query on it could join to every organisation's "
                    f'{cls._meta.label} rows.\nFix: give the key related_name="+", and find the rows from this side, '
                    f"like {cls.__name__}.objects.filter({field.name}=...) inside scoped(organisation). {WHY}",
                    obj=cls,
                    id="rekha.E001",
                )
            )
        # What a manager's get_queryset leaves out can't be read from it, so none of these may have its own.
        used = (cls._meta.base_manager, cls._meta.default_manager)
        for manager in {m.name: m for m in used if m is not None}.values():
            if getattr(type(manager), "get_queryset", None) is ScopedManager.get_queryset:
                continue
            name = type(manager).__name__
            errors.append(
                checks.Error(
                    f"{cls._meta.label}.{manager.name} has a get_queryset of its own ({name}), and it is the manager "
                    f"Django itself saves, refreshes and follows keys with: a row that it leaves out can't be saved, "
                    f"and a link to it fails.\nFix: leave `objects` as {cls.__name__} inherits it, give this one "
                    f"another name, like `active = {name}()`, and write `class Meta(ScopedModel.Meta)` with no "
                    f"manager named in it. Who uses `active` then sees that some rows are left out.",
                    obj=cls,
                    id="rekha.E004",
                )
            )
        return errors

    def save_base(self, *args: Any, **kwargs: Any) -> None:
        # Every save goes through here (save(), and a row saved without it).
        _stamp([self], _in_scope(self._meta.label))
        super().save_base(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        org = _in_scope(self._meta.label)
        if org is not _ALL:
            # The row as the database has it: `Order(pk=theirs, organisation=mine).delete()` deletes by key.
            owner = _every(type(self)).filter(pk=self.pk).values_list("organisation_id", flat=True).first()
            if self.organisation_id != org or (owner is not None and owner != org):
                raise _refuse(
                    self._meta.label, "a row of another organisation was deleted", "delete it in its own scope"
                )
        return super().delete(*args, **kwargs)


def _m2m_links_stay_in_one_organisation(
    sender: Any, instance: Any, action: str, model: Any, pk_set: Any, **kwargs: Any
) -> None:
    """A many-to-many's links are changed inside the scope of the row they hang on, and `add()` (and
    `set()`) links rows of one organisation only."""
    if action not in ("pre_add", "pre_remove", "pre_clear"):
        return
    here, there = type(instance), model
    scoped_here = issubclass(here, ScopedModel)
    if not scoped_here and not (isinstance(there, type) and issubclass(there, ScopedModel)):
        return  # neither side is a scoped table
    label = here._meta.label if scoped_here else there._meta.label
    org = _in_scope(label)
    # The row as the database has it, not as the object in hand says.
    mine = (
        _every(here).filter(pk=instance.pk).values_list("organisation_id", flat=True).first()
        if _has_organisation(here)
        else None
    )
    if scoped_here and org is not _ALL and mine != org:
        raise _refuse(label, "another organisation's row had its links changed", "change them in its own scope")
    if not pk_set or not _has_organisation(there):
        return
    others = _every(there).filter(pk__in=pk_set)
    if not scoped_here:  # from the shared side (a user): the scoped rows named are the scope's
        if org is not _ALL and others.exclude(organisation_id=org).exists():
            raise _refuse(label, "another organisation's row had its links changed", "change them in its own scope")
        if mine is None:
            return
    others = others.exclude(organisation_id=mine)
    if not issubclass(there, ScopedModel):
        others = others.exclude(organisation_id__isnull=True)  # a user of no organisation may be linked
    if action == "pre_add" and others.exists():
        raise _refuse(
            label,
            f"a link to another organisation's {there._meta.label} row was added",
            "link only rows of the same organisation",
        )


m2m_changed.connect(_m2m_links_stay_in_one_organisation, dispatch_uid="rekha_scoped_m2m")
