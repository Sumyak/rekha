"""Who looked at which sensitive record (modules/core/seen/sensitive.py), through real requests. Written by Rekha."""

from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from django.apps import apps
from django.contrib.auth import SESSION_KEY
from django.core.management import CommandError, call_command
from django.db import IntegrityError, ProgrammingError, connection, models, transaction
from django.db.models import Count, F, Max, Min, OuterRef, Q, Subquery, Sum, Window
from django.db.models.functions import Lag, RowNumber
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory
from django.test.utils import isolate_apps
from psycopg import sql

from modules.accounts.api import Organisation
from modules.core.api import SensitiveManager, SensitiveModel, unnamed, unscoped, who_saw
from modules.core.seen import check, sensitive
from modules.core.seen.models import Seen
from modules.core.seen.sensitive import ReadUnnamed, SeenMiddleware

pytestmark = pytest.mark.django_db


def test_every_table_about_a_person_records_who_looks():
    found = [error.msg for error in check.every_sensitive_table_is_marked()]
    assert not found, "\n".join(found)


@pytest.fixture
def clinic(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Two made-up patients with a visit each, and a room that is about nobody."""
    with isolate_apps("modules.core.seen", "modules.accounts") as made_up:
        assert made_up is not None
        made_up.register_model("accounts", Organisation)

        class Room(models.Model):
            name = models.CharField(max_length=20)

            class Meta:
                app_label = "core_seen"

        class Active(SensitiveManager):
            def get_queryset(self) -> Any:
                return super().get_queryset().filter(left=False)

        class Patient(SensitiveModel):
            name = models.CharField(max_length=20)
            ward = models.CharField(max_length=20, default="A")
            room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="patients")
            mother = models.ForeignKey("self", null=True, on_delete=models.CASCADE, related_name="children")
            age = models.IntegerField(default=30)
            left = models.BooleanField(default=False)
            staying = Active()

            class Meta(SensitiveModel.Meta):
                app_label = "core_seen"

        class Visit(SensitiveModel):
            patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="visits")
            note = models.CharField(max_length=20)

            class Meta(SensitiveModel.Meta):
                app_label = "core_seen"

        class Inpatient(Patient):
            bed = models.CharField(max_length=20)

            class Meta(SensitiveModel.Meta):  # pyright: ignore[reportIncompatibleVariableOverride]
                app_label = "core_seen"

    tables = {m._meta.db_table: sensitive._about(m) for m in (Patient, Visit, Inpatient)}
    monkeypatch.setattr(sensitive, "_tables", lambda: tables)
    ours = {"organisation_id": Organisation.objects.create(name="Clinic").pk}
    with connection.schema_editor() as editor:
        for model in (Room, Patient, Visit, Inpatient):
            editor.create_model(model)
    room = Room.objects.create(name="1")
    with unscoped("a test"):
        people = [Patient.objects.create(name=n, room=room, **ours) for n in ("Ann", "Ben")]
        visits = [Visit.objects.create(patient=p, note="made up", **ours) for p in people]
    yield SimpleNamespace(
        Room=Room,
        Patient=Patient,
        Visit=Visit,
        Inpatient=Inpatient,
        ann=people[0],
        ben=people[1],
        visits=visits,
        ours=ours,
    )
    apps.clear_cache()  # else Organisation still knows the made-up tables, and deleting one in a later test looks there


def ask(view: Callable[[], Any], user: Any = 7) -> Any:
    """What `view` answers, asked by a user through the middleware."""

    def answer(request: Any) -> Any:
        with unscoped("a test"):
            got = view()
        return got if isinstance(got, HttpResponse | StreamingHttpResponse) else HttpResponse(str(got))

    request = RequestFactory().get("/api/patients/12")
    request.user = SimpleNamespace(pk=user)  # pyright: ignore[reportAttributeAccessIssue]
    request.resolver_match = SimpleNamespace(route="api/patients/{id}")  # pyright: ignore[reportAttributeAccessIssue]
    return SeenMiddleware(answer)(request)


def lines() -> list[tuple[str, str, str]]:
    return [(s.table.split(".")[1], s.record, s.why) for s in Seen.objects.order_by("table", "pk")]


def test_each_row_a_request_reads_is_written_down_once(clinic: Any):
    ask(lambda: [clinic.Patient.objects.get(pk=clinic.ann.pk).name for _ in range(2)])
    seen = Seen.objects.get()
    assert (seen.user, seen.record, seen.route, seen.status) == ("7", str(clinic.ann.pk), "GET api/patients/{id}", 200)
    assert "Ann" not in f"{seen} {vars(seen)}"


@pytest.mark.parametrize(
    "read",
    [
        lambda c: [v.patient.name for v in c.Visit.objects.filter(patient=c.ann)],
        lambda c: [v.patient.name for v in c.Visit.objects.select_related("patient").filter(patient=c.ann)],
        lambda c: [
            v.note for p in c.Patient.objects.prefetch_related("visits").filter(pk=c.ann.pk) for v in p.visits.all()
        ],
        lambda c: [
            p.name for p in c.Patient.objects.only("name").filter(pk=c.ann.pk).iterator() for _ in p.visits.all()
        ],
    ],
)
def test_a_row_reached_through_another_is_written_down_too(clinic: Any, read: Any):
    ask(lambda: read(clinic))
    assert lines() == [("Patient", str(clinic.ann.pk), ""), ("Visit", str(clinic.visits[0].pk), "")]


LOOSE = {
    "values": lambda c: list(c.Patient.objects.values("name")),
    "values with the id": lambda c: list(c.Patient.objects.values("pk", "name")),
    "values_list, streamed": lambda c: list(c.Patient.objects.values_list("id", "name").iterator()),
    "every column": lambda c: c.Patient.objects.values().first(),
    "another name for it": lambda c: list(c.Patient.objects.annotate(who=F("name")).values("pk", "who")),
    "from another table": lambda c: list(c.Visit.objects.values("patient__name")),
    "a column joined on": lambda c: [v.who for v in c.Visit.objects.annotate(who=F("patient__name"))],
    "a subquery": lambda c: list(c.Room.objects.annotate(who=c.Patient.objects.values("name")[:1])),
    "the latest of each": lambda c: list(latest(c).values("patient__name", "note")),
    "the latest of each, with ids": lambda c: list(latest(c).values("pk", "note")),
    "another row of the same table": lambda c: list(c.Patient.objects.annotate(mum=F("mother__name"))),
    "a visit's other visits": lambda c: list(
        c.Visit.objects.annotate(
            first=Subquery(c.Visit.objects.filter(patient=OuterRef("patient")).order_by("pk").values("note")[:1])
        )
    ),
    "the row before": lambda c: list(c.Visit.objects.annotate(before=Window(Lag("note"), order_by="pk"))[:5]),
    "the greatest": lambda c: list(c.Patient.objects.values("pk").annotate(who=Max("name"))),
    "the least of a room": lambda c: list(c.Room.objects.annotate(who=Min("patients__name"))),
    "names, counted": lambda c: list(c.Visit.objects.values("patient__name").annotate(n=Count("pk"))),
}


def latest(clinic: Any) -> Any:
    """The usual query for the last visit of each patient."""
    nth = Window(RowNumber(), partition_by="patient", order_by="-pk")
    return clinic.Visit.objects.annotate(nth=nth).filter(nth=1)


def raw(query: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(query)
        return cursor.fetchall()


@pytest.mark.parametrize("read", LOOSE.values(), ids=LOOSE)
def test_columns_without_their_row_are_refused(clinic: Any, read: Any):
    with pytest.raises(ReadUnnamed, match="Fix: read rows"):
        ask(lambda: read(clinic))
    ask(lambda: [read_unnamed(clinic, read)])
    assert {why for _, record, why in lines() if not record} == {"a total"}


def read_unnamed(clinic: Any, read: Any) -> Any:
    with unnamed("a total"):
        return read(clinic)


@pytest.mark.parametrize(
    "query",
    [
        "select name from core_seen_patient",
        "/* all of them */ SELECT NAME FROM CORE_SEEN_PATIENT",
        "-- all of them\nselect name from core_seen_patient",
        sql.SQL("select name from core_seen_patient"),
        "update core_seen_patient set ward = 'B' returning name",
    ],
)
def test_raw_sql_is_refused(clinic: Any, query: Any):
    with pytest.raises(ReadUnnamed):
        ask(lambda: raw(query))


@pytest.mark.parametrize(
    "read",
    [
        lambda c: c.Patient.objects.filter(name="Ann").count(),
        lambda c: c.Patient.objects.filter(visits__note="made up").exists(),
        lambda c: c.Patient.objects.aggregate(n=Max("pk")),
        lambda c: list(c.Patient.objects.values_list("pk", flat=True)),
        lambda c: list(c.Visit.objects.values("patient").annotate(n=Count("pk", filter=Q(note="x")))),
        lambda c: c.Patient.objects.aggregate(n=Sum("age")),
        lambda c: list(c.Room.objects.filter(patients__name="Ann").order_by("patients__name")),
        lambda c: c.Patient.objects.filter(pk=c.ann.pk).update(ward="B"),
    ],
)
def test_what_shows_nobodys_details_is_let_through(clinic: Any, read: Any):
    ask(lambda: read(clinic))
    assert lines() == []


@pytest.mark.parametrize(
    "read",
    [
        lambda c: list(latest(c)),
        lambda c: list(c.Visit.objects.annotate(n=Count("patient__visits", filter=Q(note="x"))).filter(pk__gt=0)),
        lambda c: [v.patient.mother for v in c.Visit.objects.select_related("patient__mother")],
        lambda c: list(c.Visit.objects.filter(note="nothing").iterator()),
    ],
)
def test_reading_rows_leaves_no_line_without_a_name(clinic: Any, read: Any):
    ask(lambda: read(clinic))
    assert not any(why for _, _, why in lines())


def test_a_row_of_a_table_built_on_another_names_both(clinic: Any):
    with unscoped("a test"):
        clinic.Inpatient.objects.create(name="Cat", room=clinic.ann.room, bed="1", **clinic.ours)
    ask(lambda: [p.name for p in clinic.Inpatient.objects.all()])
    assert [(table, why) for table, _, why in lines()] == [("Inpatient", ""), ("Patient", "")]


def test_a_manager_that_hides_rows_does_not_stop_a_save(clinic: Any):
    def bring_back() -> Any:
        patient = clinic.Patient.objects.get(pk=clinic.ann.pk)
        patient.left = True
        patient.save()
        patient.left = False
        patient.save()
        return clinic.Patient.staying.count()

    ask(bring_back)
    assert lines() == [("Patient", str(clinic.ann.pk), "")]


def test_an_id_with_a_count_is_fine(clinic: Any):
    ask(lambda: list(clinic.Patient.objects.annotate(n=Count("visits")).values("pk", "n")))
    assert lines() == []


def test_a_way_round_through_an_open_table_still_leaves_a_line(clinic: Any):
    ask(lambda: list(clinic.Room.objects.values("patients__id", "patients__name")))
    assert lines() == [("Patient", "", "columns were read without their rows")]


def test_a_row_read_later_does_not_hide_that_line(clinic: Any):
    def view() -> Any:
        list(clinic.Room.objects.values("patients__id", "patients__name"))
        return clinic.Patient.objects.get(pk=clinic.ben.pk)

    ask(view)
    assert ("Patient", "", "columns were read without their rows") in lines() and len(lines()) == 2


def test_the_line_names_who_asked_not_who_is_signed_in_afterwards(clinic: Any, settings: Any):
    def answer(request: Any) -> Any:
        with unscoped("a test"):
            clinic.Patient.objects.get(pk=clinic.ann.pk)
        request.user = SimpleNamespace(pk=None)  # they signed out
        return HttpResponse("bye")

    request: Any = RequestFactory().get("/")
    request.COOKIES[settings.SESSION_COOKIE_NAME] = "made up"
    request.session, request.resolver_match = {SESSION_KEY: "7"}, None
    SeenMiddleware(answer)(request)
    assert Seen.objects.get().user == "7"


def test_the_answer_is_written_down_with_what_it_was(clinic: Any):
    ask(lambda: HttpResponse(clinic.Patient.objects.get(pk=clinic.ann.pk).name, status=403), user=None)
    assert Seen.objects.get().status == 403 and Seen.objects.get().user == ""


def test_nothing_is_shown_when_it_cannot_be_written_down(clinic: Any, monkeypatch: pytest.MonkeyPatch):
    def fails(*args: Any, **kwargs: Any) -> Any:
        raise IntegrityError("made up")

    monkeypatch.setattr(models.QuerySet, "bulk_create", fails)
    with pytest.raises(IntegrityError):
        ask(lambda: clinic.Patient.objects.get(pk=clinic.ann.pk).name)


@pytest.mark.parametrize(("limit", "written"), [(1, [1, 2]), (500, [2, 2])])
def test_a_streamed_answer_is_written_down_before_it_leaves(
    clinic: Any, monkeypatch: pytest.MonkeyPatch, limit: int, written: list[int]
):
    monkeypatch.setattr(sensitive, "PIECES", limit)

    def pieces() -> Iterator[str]:
        for person in (clinic.ann, clinic.ben):
            with unscoped("a test"):
                name = clinic.Patient.objects.get(pk=person.pk).name
            yield name
        raise ValueError("made up")

    sent = iter(ask(lambda: StreamingHttpResponse(pieces())))
    for name, count in zip((b"Ann", b"Ben"), written, strict=True):
        assert next(sent) == name and Seen.objects.count() == count
    with pytest.raises(ValueError, match="made up"):
        next(sent)


def test_work_outside_a_request_is_nobodys_look(clinic: Any):
    with unscoped("a test"):
        list(clinic.Patient.objects.values("name"))
    assert lines() == []


def test_a_line_is_never_changed_or_deleted(clinic: Any):
    ask(lambda: clinic.Patient.objects.get(pk=clinic.ann.pk))
    for spoil in (lambda: Seen.objects.update(user="8"), lambda: Seen.objects.all().delete()):
        with pytest.raises(ProgrammingError, match="refused"), transaction.atomic():
            spoil()


def test_it_is_read_back(clinic: Any, capsys: pytest.CaptureFixture[str]):
    ask(lambda: clinic.Patient.objects.get(pk=clinic.ann.pk))
    ask(lambda: clinic.Patient.objects.get(pk=clinic.ben.pk), user=8)
    ask(lambda: read_unnamed(clinic, LOOSE["values"]), user=9)
    assert [line.user for line in who_saw(clinic.ann)] == ["7"] and who_saw(clinic.ann, days=0) == []
    call_command("seen", record=f"{clinic.Patient._meta.label}:{clinic.ann.pk}")
    out = capsys.readouterr().out
    assert "user 7" in out and "user 8" not in out and "user 9" in out and "2 in the last 30 days" in out
    call_command("seen", user="8")
    assert "user 8" in capsys.readouterr().out
    for wrong in ({"record": "core_seen.Pateint:1"}, {"user": "a@example.test"}, {"user": "123456"}, {}):
        with pytest.raises(CommandError, match="Fix"):  # "0" would read as "nobody looked"
            call_command("seen", **wrong)


def test_the_check_finds_a_table_about_a_person():
    with isolate_apps("modules.core.seen"):

        class Child(SensitiveModel):
            class Meta(SensitiveModel.Meta):
                app_label = "core_seen"

        class Note(models.Model):
            child = models.ForeignKey(Child, on_delete=models.CASCADE)

            class Meta:
                app_label = "core_seen"

        class Person(models.Model):
            date_of_birth = models.DateField()

            class Meta:
                app_label = "core_seen"

        class Holiday(models.Model):
            birthday = models.DateField()
            not_sensitive = "public holidays"

            class Meta:
                app_label = "core_seen"

    signs = {m.__name__: check._signs(m) for m in (Child, Note, Person)}
    assert signs["Note"] == ["`child` links to core_seen.Child"] and signs["Person"] == ["it has `date_of_birth`"]
    assert signs["Child"] == []
