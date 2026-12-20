"""R-APPEND and the owner's immutable-record rules, against the database: each named table has the
append-only triggers, enabled in every session, and the trigger function refuses UPDATE, DELETE and
TRUNCATE (section 05). A model that isn't written yet is pending: its test waits, and `make health`
lists it. Written by Rekha."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "tools" / "checks" / "immutable_record.toml"
INSTANCES: list[dict[str, Any]] = (
    tomllib.loads(DATA.read_text(encoding="utf-8")).get("instance", []) if DATA.is_file() else []
)
# Each trigger: the events it is made for, and how Postgres shows them (pg_get_triggerdef).
TRIGGERS = {"rekha_append_only_row": "BEFORE UPDATE OR DELETE", "rekha_append_only_truncate": "BEFORE TRUNCATE"}
SHOWN = {
    "rekha_append_only_row": r"BEFORE DELETE OR UPDATE ON (?:\w+\.)?{table} FOR EACH ROW EXECUTE FUNCTION",
    "rekha_append_only_truncate": r"BEFORE TRUNCATE ON (?:\w+\.)?{table} FOR EACH STATEMENT EXECUTE FUNCTION",
}

pytestmark = pytest.mark.django_db


def model_of(label: str) -> Any:
    try:
        return apps.get_model(label)
    except (LookupError, ValueError):
        return None


def written() -> list[dict[str, Any]]:
    return [i for i in INSTANCES if model_of(i["table"]) is not None]


@pytest.mark.parametrize("instance", INSTANCES, ids=[f"{i['rule']}-{i['table']}" for i in INSTANCES])
def test_each_named_table_has_its_append_only_triggers(instance):
    model = model_of(instance["table"])
    if model is None:
        pytest.skip(f"pending: the model {instance['table']} isn't written yet")
    table = model._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname, tgenabled, pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid = %s::regclass "
            "AND NOT tgisinternal",
            [table],
        )
        found = {name: (str(enabled), definition) for name, enabled, definition in cursor.fetchall()}
    rule = "" if instance["rule"] == "R-APPEND" else f', rule="{instance["rule"]}"'
    fix = (
        f'Fix: add AppendOnly("{instance["table"]}"{rule}) (from modules.core.api) to a migration of its module, '
        f"after the table is made. Why: docs/rules.md#{instance['rule'].lower()}"
    )
    for name, shown in SHOWN.items():
        assert name in found, f"{instance['rule']} broken in table {table}: it has no {name} trigger.\n{fix}"
        enabled, definition = found[name]
        assert enabled == "A", f"{instance['rule']} broken in table {table}: {name} isn't enabled always.\n{fix}"
        expected = shown.format(table=re.escape(table)) + r" rekha_append_only\("
        assert re.search(expected, definition), (
            f"{instance['rule']} broken in table {table}: {name} is `{definition}`.\n{fix}"
        )


def test_the_trigger_function_refuses_changes_deletes_and_truncates():
    """The function the triggers run, on a table made for the test (rolled back after it)."""
    if not written():
        pytest.skip("pending: none of the named models is written yet")
    with connection.cursor() as cursor:
        cursor.execute("CREATE TEMP TABLE rekha_probe (id int PRIMARY KEY, cents int)")
        for name, event in TRIGGERS.items():
            level = "ROW" if name.endswith("_row") else "STATEMENT"
            cursor.execute(
                f"CREATE TRIGGER {name} {event} ON rekha_probe FOR EACH {level} "
                "EXECUTE FUNCTION rekha_append_only('R-APPEND')"
            )
        cursor.execute("INSERT INTO rekha_probe VALUES (1, 100)")
        for sql in (
            "UPDATE rekha_probe SET cents = 1",
            "DELETE FROM rekha_probe",
            "SET LOCAL rekha.truncate_ok = 'off'; TRUNCATE rekha_probe",
        ):
            with pytest.raises(DatabaseError, match="R-APPEND broken in table rekha_probe"), transaction.atomic():
                cursor.execute(sql)
        cursor.execute("SELECT cents FROM rekha_probe")
        assert cursor.fetchall() == [(100,)]
