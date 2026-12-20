"""The append-only guard (R-APPEND): a table with `AppendOnly` refuses every change and delete, however
it is tried, and reversing the migration step takes the guard away. Run on a table made for the test
(the test's transaction removes it)."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from django.db import DatabaseError, connection, models, transaction

from modules.core.api import AppendOnly

pytestmark = pytest.mark.django_db
REFUSED = r"R-APPEND broken in table core_appendprobe: (UPDATE|DELETE|TRUNCATE) refused"


class AppendProbe(models.Model):
    cents = models.IntegerField()

    class Meta:
        app_label = "core"
        managed = False  # made by the test itself, inside its transaction


class AppendNote(models.Model):
    """A second guarded table, whose keys cascade from a table that isn't guarded."""

    class Meta:
        app_label = "core"
        managed = False
        db_table = "core_appendnote"


def state() -> Any:
    """The migration state AppendOnly reads its table from."""
    return SimpleNamespace(apps=SimpleNamespace(get_model=lambda label: AppendProbe))


def triggers() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = 'core_appendprobe'::regclass AND NOT tgisinternal "
            "ORDER BY tgname"
        )
        return [row[0] for row in cursor.fetchall()]


@pytest.fixture
def guarded() -> Iterator[AppendProbe]:
    with connection.schema_editor() as editor:
        editor.create_model(AppendProbe)
        AppendOnly("core.AppendProbe").database_forwards("core", editor, state(), state())
    yield AppendProbe.objects.create(cents=100)


def refused() -> Any:
    return pytest.raises(DatabaseError, match=REFUSED)


def test_new_rows_and_reads_are_fine(guarded):
    AppendProbe.objects.create(cents=5)
    AppendProbe.objects.bulk_create([AppendProbe(cents=6), AppendProbe(cents=7)])
    assert sorted(AppendProbe.objects.values_list("cents", flat=True)) == [5, 6, 7, 100]


def test_trigger_blocks_update_delete_and_queryset_bulk_update(guarded):
    with refused(), transaction.atomic():
        AppendProbe.objects.filter(pk=guarded.pk).update(cents=1)
    with refused(), transaction.atomic():
        AppendProbe.objects.update(cents=models.F("cents") + 1)
    guarded.cents = 1
    with refused(), transaction.atomic():
        AppendProbe.objects.bulk_update([guarded], ["cents"])
    with refused(), transaction.atomic():
        AppendProbe.objects.filter(pk=guarded.pk).delete()
    with refused(), transaction.atomic():
        AppendProbe.objects.update_or_create(pk=guarded.pk, defaults={"cents": 2})
    assert AppendProbe.objects.get(pk=guarded.pk).cents == 100


def test_trigger_blocks_a_row_saved_again_or_deleted(guarded):
    row = AppendProbe.objects.get(pk=guarded.pk)
    row.cents = 3
    with refused(), transaction.atomic():
        row.save()
    with refused(), transaction.atomic():
        row.delete()
    assert AppendProbe.objects.get(pk=guarded.pk).cents == 100


def test_trigger_blocks_raw_sql_and_truncate(guarded):
    for sql in (
        "UPDATE core_appendprobe SET cents = 0",
        "DELETE FROM core_appendprobe",
        "TRUNCATE core_appendprobe",  # the test database may empty tables only with the switch on
    ):
        with refused(), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL rekha.truncate_ok = 'off'")
            cursor.execute(sql)
    assert AppendProbe.objects.count() == 1


def test_trigger_blocks_the_less_usual_ways_to_write(guarded):
    """Each of these changed or deleted a row somewhere once: an upsert, MERGE, a delete inside a WITH, the
    ONLY forms, a delete that cascades from another table, and a TRUNCATE that cascades from one."""
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE core_appendshelf (id int PRIMARY KEY)")
        cursor.execute("INSERT INTO core_appendshelf VALUES (1)")
        cursor.execute(
            "CREATE TABLE core_appendnote (id int PRIMARY KEY, "
            "shelf_id int REFERENCES core_appendshelf ON DELETE CASCADE, "
            "spare_id int REFERENCES core_appendshelf ON DELETE SET NULL)"
        )
    with connection.schema_editor() as editor:
        AppendOnly("core.AppendProbe").database_forwards(
            "core", editor, state(), SimpleNamespace(apps=SimpleNamespace(get_model=lambda label: AppendNote))
        )
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO core_appendnote VALUES (1, 1, 1)")
    probe, note = "core_appendprobe", "core_appendnote"
    for sql, table in (
        (f"INSERT INTO {probe} (id, cents) VALUES ({guarded.pk}, 0) ON CONFLICT (id) DO UPDATE SET cents = 0", probe),
        (f"MERGE INTO {probe} p USING (SELECT 1) s ON true WHEN MATCHED THEN UPDATE SET cents = 0", probe),
        (f"MERGE INTO {probe} p USING (SELECT 1) s ON true WHEN MATCHED THEN DELETE", probe),
        (f"WITH gone AS (DELETE FROM {probe} RETURNING id) SELECT count(*) FROM gone", probe),
        (f"UPDATE ONLY {probe} SET cents = 0", probe),
        (f"DELETE FROM ONLY {probe}", probe),
        ("DELETE FROM core_appendshelf", note),  # ON DELETE CASCADE, and SET NULL, reach the guarded rows
        ("UPDATE core_appendnote SET spare_id = NULL", note),
        ("TRUNCATE core_appendshelf CASCADE", note),
    ):
        refusal = pytest.raises(DatabaseError, match=rf"R-APPEND broken in table {table}: \w+ refused")
        with refusal, transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET LOCAL rekha.truncate_ok = 'off'")
            cursor.execute(sql)
    with connection.cursor() as cursor:
        cursor.execute("SELECT (SELECT cents FROM core_appendprobe), (SELECT spare_id FROM core_appendnote)")
        assert cursor.fetchone() == (100, 1)


def test_trigger_fires_for_every_session(guarded):
    """Enabled ALWAYS, so a replica session (what a bulk loader uses to skip triggers) is refused too."""
    with refused(), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL session_replication_role = 'replica'")
        cursor.execute("UPDATE core_appendprobe SET cents = 0")


def test_the_message_names_the_rule_and_the_fix(guarded):
    with pytest.raises(DatabaseError) as caught, transaction.atomic():
        AppendProbe.objects.update(cents=1)
    text = str(caught.value)
    assert "R-APPEND broken in table core_appendprobe: UPDATE refused" in text
    assert "\nFix: record the change as a new row that points to this one. Why: docs/rules.md#r-append" in text


def test_an_owners_rule_is_named_in_the_message():
    with connection.schema_editor() as editor:
        editor.create_model(AppendProbe)
        AppendOnly("core.AppendProbe", rule="R-NEVER-2").database_forwards("core", editor, state(), state())
    AppendProbe.objects.create(cents=1)
    with pytest.raises(DatabaseError, match="R-NEVER-2 broken in table core_appendprobe"), transaction.atomic():
        AppendProbe.objects.update(cents=2)


def test_trigger_is_removed_on_migration_reverse(guarded):
    assert triggers() == ["rekha_append_only_row", "rekha_append_only_truncate"]
    with connection.schema_editor() as editor:
        AppendOnly("core.AppendProbe").database_backwards("core", editor, state(), state())
    assert triggers() == []
    assert AppendProbe.objects.filter(pk=guarded.pk).update(cents=1) == 1


def test_the_step_is_written_into_migrations_as_given():
    assert AppendOnly("orders.Receipt").deconstruct() == ("AppendOnly", [], {"model_label": "orders.Receipt"})
    assert AppendOnly("orders.Packed", rule="R-NEVER-2").deconstruct()[2] == {
        "model_label": "orders.Packed",
        "rule": "R-NEVER-2",
    }
    assert "orders.Receipt" in AppendOnly("orders.Receipt").describe()
    with pytest.raises(ValueError, match="isn't a model label"):
        AppendOnly("Receipt")
