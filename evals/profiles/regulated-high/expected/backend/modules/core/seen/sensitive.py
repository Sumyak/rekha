"""Who looked at which sensitive record: kept by itself, for every table that is a `SensitiveModel`.

    class Patient(SensitiveModel):          # the person, and every table that says something about them
        name = models.CharField(max_length=200)

        class Meta(SensitiveModel.Meta): ...

Nothing else to do: each of its rows that a request reads is written down (who, which record, when, which
route) before the answer leaves. If that can't be written, nothing is shown. `make seen` reads it back.

- Read rows, not loose columns: `Patient.objects.only("name")` and `Visit.objects.select_related("patient")`,
  never `.values("name")` or `.values("patient__name")`. A column without its row can't be written down by
  name, so it is refused, and so are the least and the greatest of a column: they are somebody's own. A count,
  a sum and an average pass, and so do ids, so `filter(diagnosis="flu")` with ids only leaves no line.
- Where you need loose columns, `with unnamed("patients a ward"):` around the query and the use of it leaves
  one line with that reason. Never use it to show a person's own details.
- Who saw a record: `who_saw(patient)`, for a screen or a test.
- What it can't see: work outside a request (a job, a command, the database's own console) or in a thread that a
  request starts; rows kept in a cache for the next request; raw SQL that puts the table's name in quotes, a
  RawSQL() part of a query, a database view; an answer streamed by an `async` generator. A file that a job
  makes for somebody (an export): make its table a SensitiveModel, so who fetched it is written down.
- A line that can't be written stops the answer, not what the request already saved.
- A table about nobody that the check stops: `not_sensitive = "the clinic's rooms"` in the class.

Written by Rekha.
"""

import re
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, ClassVar

from django.apps import apps
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.db import connection
from django.db.backends.signals import connection_created
from django.http import FileResponse, HttpRequest, HttpResponseBase, StreamingHttpResponse

from modules.core.clock import now
from modules.core.scoping import ScopedManager, ScopedModel, ScopedQuerySet

WHY = "Why: docs/data-safety.md"


class ReadUnnamed(Exception):
    """Columns of a sensitive table were read without the rows they belong to."""

    def __init__(self, label: str, columns: Iterable[str]):
        what = ", ".join(sorted(columns)) or "raw SQL"
        super().__init__(
            f"Columns of {label} ({what}) were read without its rows, so who saw whose details can't be written "
            f'down.\nFix: read rows ({label.split(".")[1]}.objects.only("name"), or .select_related() from another '
            "table) instead of .values(), Min(), Max() or raw SQL. For numbers about a whole group, run the query "
            f'inside `with unnamed("patients a ward"):` (modules.core.api), like list(...) there. {WHY}'
        )


class _Notes:
    """What one request has read so far."""

    def __init__(self) -> None:
        self.records: set[tuple[str, str]] = set()  # table and id
        self.unnamed: set[tuple[str, str]] = set()  # table and why
        self.waiting: set[str] = set()  # tables whose ids and columns a query gave back, and no row was made yet

    def settle(self, labels: Iterable[str]) -> None:
        """No row was made of these: whoever asked got the columns and the ids."""
        for label in self.waiting & set(labels):
            self.unnamed.add((label, "columns were read without their rows"))
            self.waiting.discard(label)


_notes: ContextVar[_Notes | None] = ContextVar("seen_notes", default=None)
_reason: ContextVar[str | None] = ContextVar("seen_reason", default=None)
_loose: ContextVar[bool] = ContextVar("seen_loose", default=False)  # inside a .values() query: it makes no rows


@contextmanager
def unnamed(why: str) -> Iterator[None]:
    """Inside this block, columns of sensitive tables may be read without their rows: one line with `why` is
    written. Rows are still written down one by one."""
    if not isinstance(why, str) or not why.strip():
        raise ValueError('unnamed() needs the reason. Fix: write it, like unnamed("patients a ward").')
    token = _reason.set(why.strip()[:200])
    try:
        yield
    finally:
        _reason.reset(token)


class SensitiveQuerySet(ScopedQuerySet):
    def _fetch_all(self) -> None:
        token = _loose.set(self._fields is not None)  # pyright: ignore[reportAttributeAccessIssue]
        try:
            super()._fetch_all()  # pyright: ignore[reportAttributeAccessIssue]
        finally:
            _loose.reset(token)

    def iterator(self, chunk_size: int | None = None) -> Iterator[Any]:
        if self._fields is not None and _notes.get():  # pyright: ignore[reportAttributeAccessIssue]
            return iter(self)
        return super().iterator(chunk_size)


class SensitiveManager(ScopedManager):
    _queryset_class = SensitiveQuerySet


class SensitiveModel(ScopedModel):
    """A table that says something private about a person. A `class Meta` of its own is
    `class Meta(SensitiveModel.Meta)`; a manager of its own subclasses SensitiveManager."""

    objects: ClassVar[SensitiveManager] = SensitiveManager()  # pyright: ignore[reportIncompatibleVariableOverride]

    class Meta(ScopedModel.Meta):
        abstract = True

    @classmethod
    def from_db(cls, *args: Any, **kwargs: Any) -> Any:
        """Django makes every row it reads here, whichever query or key led to it."""
        row = super().from_db(*args, **kwargs)
        notes = _notes.get()
        if notes is not None:
            own: Any = cls._meta.concrete_model
            for model in (own, *own._meta.get_parent_list()):
                if issubclass(model, SensitiveModel):
                    notes.waiting.discard(model._meta.label)
                    notes.records.add((model._meta.label, str(row.pk)[:255]))
        return row


# --- the queries that read columns and no rows -----------------------------------------------------------

_COMMENT = re.compile(r"/\*.*?\*/|--[^\n]*", re.S)
_TOKEN = re.compile(r"""'(?:[^']|'')*'|(?:"[^"]+"|\w+)\."[^"]+"|"[^"]+"|\w+|[()*]""")
_TOTALS = {"COUNT", "SUM", "AVG", "EXISTS", "FILTER", "STDDEV_POP", "STDDEV_SAMP", "VAR_POP", "VAR_SAMP"}
_ANOTHERS = {"MIN", "MAX", "LAG", "LEAD", "FIRST_VALUE", "LAST_VALUE", "NTH_VALUE"}  # the value of some other row


@dataclass
class _Bracket:
    shown: bool  # what is in it is part of what the query gives back
    now: bool  # and so is this part of it: a SELECT's list is, what follows its FROM isn't
    selects: bool = False  # it has a SELECT of its own
    values: bool = False  # the SELECT gives back more than totals
    another: bool = False  # the values are another row's


def _columns_shown(sql: str) -> dict[str, set[str]]:
    """The columns whose values a SELECT gives back, by the table's name in the query: not those it only filters,
    joins, sorts or groups by, nor those inside a total. A value of another row is under "<name> another"."""
    shown: dict[str, set[str]] = {}
    open_ = [_Bracket(True, True)]
    before = ""
    for part in _TOKEN.findall(sql):
        word, here = part.upper(), open_[-1]
        if part == "(":
            inside = here.now and before not in _TOTALS
            if before in ("FROM", "JOIN"):  # a query to select from: Django wraps one round a window's filter
                inside = here.shown and here.values
            open_.append(_Bracket(inside, inside, another=here.another or before in _ANOTHERS))
        elif part == ")" and len(open_) > 1:
            gone = open_.pop()
            open_[-1].values |= gone.shown and gone.values and not gone.selects and open_[-1].now
        elif word == "SELECT":
            here.now, here.selects, here.values = here.shown, True, False
        elif word == "FROM" and here.selects:  # not the FROM of EXTRACT(YEAR FROM ...)
            here.now = False
        elif here.now and before != "AS" and (part == "*" or '"' in part) and not part.startswith("'"):
            here.values = True
            table, dot, column = part.partition('."')
            if dot:
                name = table.strip('"') + (" another" if here.another else "")
                shown.setdefault(name, set()).add(column.rstrip('"'))
        before = word
    return shown


@dataclass(frozen=True)
class _Table:
    label: str
    key: frozenset[str]  # its id column, or columns
    ids: frozenset[str]  # and those of the rows it links to: an id says nothing about a person
    columns: frozenset[str]


def _about(model: Any) -> _Table:
    fields = model._meta.local_concrete_fields
    key = frozenset(f.column for f in model._meta.pk_fields)
    ids = key | {f.column for f in fields if f.is_relation}
    return _Table(model._meta.label, key, ids, frozenset(f.column for f in fields if f.column))


_TABLES: dict[str, _Table] = {}


def _tables() -> dict[str, _Table]:
    """The sensitive tables, by their name in the database."""
    if not _TABLES:
        for model in apps.get_models():
            if issubclass(model, SensitiveModel) and not model._meta.proxy:
                _TABLES[model._meta.db_table] = _about(model)
    return _TABLES


def _watch(execute: Any, sql: Any, params: Any, many: bool, context: Any) -> Any:
    """Around every query of a request: refuse one that gives back columns of a sensitive table, not its rows."""
    notes = _notes.get()
    if notes is None:
        return execute(sql, params, many, context)
    text = _COMMENT.sub(" ", sql.as_string(None) if hasattr(sql, "as_string") else str(sql))
    lower = text.lower()
    named = [(name, table) for name, table in _tables().items() if name.lower() in lower]
    notes.settle(table.label for _, table in named)
    loose, perhaps = _look(text, named) if named else ({}, set())
    why = _reason.get()
    for label, columns in loose.items():
        if why is None:
            raise ReadUnnamed(label, columns)
        notes.unnamed.add((label, why))
    result = execute(sql, params, many, context)
    if context["cursor"].rowcount:  # -1 when the rows are fetched bit by bit
        notes.waiting |= perhaps
    return result


def _look(sql: str, named: list[tuple[str, _Table]]) -> tuple[dict[str, set[str]], set[str]]:
    """The sensitive tables whose columns this query gives back without the row's id, with those columns; and the
    tables where it gives back the id and only some columns: rows (`.only()`), or loose columns with an id."""
    loose: dict[str, set[str]] = {}
    perhaps: set[str] = set()
    selects = sql.lstrip("( \n\t")[:6].upper().startswith(("SELECT", "WITH"))
    if not selects and "returning" not in sql.lower():
        return loose, perhaps
    shown = _columns_shown(sql) if selects else {}
    for name, table in named:
        if re.search(rf'(?<!["\w]){name}(?!["\w])', sql, re.I):  # written by hand: Django puts it in quotes
            loose[table.label] = set()
            continue
        for alias in {name, *re.findall(rf'"{name}" (?:AS )?"?(\w+)"?', sql)}:
            columns, another = shown.get(alias, set()), shown.get(f"{alias} another", set()) - table.ids
            if another or (columns - table.ids and (_loose.get() or not table.key <= columns)):
                loose.setdefault(table.label, set()).update(another | (columns - table.ids))
            elif columns - table.ids and not table.columns <= columns:
                perhaps.add(table.label)
    return loose, perhaps


# --- writing it down -------------------------------------------------------------------------------------


@contextmanager
def _noting() -> Iterator[_Notes]:
    notes = _Notes()
    token = _notes.set(notes)
    try:
        yield notes
    finally:
        _notes.reset(token)


def watch_queries(connection: Any, **kwargs: Any) -> None:
    """Every connection has _watch around its queries, one that an async view opens too. First in the list:
    Django's own execute_wrapper() takes the last one off."""
    if _watch not in connection.execute_wrappers:
        connection.execute_wrappers.insert(0, _watch)


connection_created.connect(watch_queries, dispatch_uid="rekha_seen_watch_queries")


def _signed_in(request: HttpRequest) -> str:
    """The id of whoever asks, before the view: it may sign them out, sign in somebody else, or delete them."""
    session = getattr(request, "session", None) if settings.SESSION_COOKIE_NAME in request.COOKIES else None
    return str(session.get(SESSION_KEY, "")) if session is not None else ""


def _write(notes: _Notes, request: HttpRequest, viewer: str, status: int) -> None:
    notes.settle(notes.waiting)
    lines = [{"table": table, "record": record} for table, record in sorted(notes.records)]
    lines += [{"table": table, "why": why} for table, why in sorted(notes.unnamed)]
    if not lines:
        return
    match = request.resolver_match
    route = f"{request.method} {match.route if match else '(no route)'}"[:300]
    user = getattr(request, "user", None)
    if not viewer and user is not None and user.pk is not None:
        viewer = str(user.pk)
    table = apps.get_model("core_seen.Seen")
    table.objects.bulk_create([table(user=viewer, route=route, status=status, **line) for line in lines], 1000)


def who_saw(row: Any, days: int | None = None) -> list[Any]:
    """The lines about this record, newest first: `.at`, `.user` (an id), `.route`, `.status`."""
    lines = apps.get_model("core_seen.Seen").objects.filter(table=row._meta.concrete_model._meta.label)
    if days is not None:
        lines = lines.filter(at__gte=now() - timedelta(days=days))
    return list(lines.filter(record=str(row.pk)[:255]).order_by("-at", "-pk"))


class SeenMiddleware:
    """Last in settings.MIDDLEWARE: notes what a request reads, and writes it down before the answer leaves."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        viewer = _signed_in(request)
        watch_queries(connection)
        with _noting() as notes:
            response = self.get_response(request)
        _write(notes, request, viewer, response.status_code)
        if isinstance(response, FileResponse) or not isinstance(response, StreamingHttpResponse) or response.is_async:
            return response
        chunks: Any = response.streaming_content
        response.streaming_content = _streamed(chunks, request, viewer, response.status_code)
        return response


PIECES = 500  # of a streamed answer written down at once: one by one made an export a hundred times slower


def _streamed(chunks: Iterable[Any], request: HttpRequest, viewer: str, status: int) -> Iterator[Any]:
    """A streamed answer reads its rows after the view is done: they are written down before the pieces they are
    in are sent. Pieces that come quickly are held and sent together; one that took long is sent at once."""
    pieces, held, notes, failed = iter(chunks), [], _Notes(), None
    while True:
        started = time.monotonic()
        token = _notes.set(notes)
        try:
            held.append(next(pieces))
            more = True
        except StopIteration:
            more = False
        except Exception as error:  # what it made until then goes out, as it would have
            more, failed = False, error
        finally:
            _notes.reset(token)
        if more and len(held) < PIECES and time.monotonic() - started < 0.05 and (notes.records or notes.unnamed):
            continue
        _write(notes, request, viewer, status)
        yield from held
        if failed is not None:
            raise failed
        if not more:
            return
        held, notes = [], _Notes()
