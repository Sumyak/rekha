"""Which new migrations wait for the owner's yes: those that can change or delete what is stored, and no others."""

from __future__ import annotations

import importlib.util

import pytest

from tests.pack.conftest import TEMPLATES

SPEC = importlib.util.spec_from_file_location("stored_data", TEMPLATES / "tools/checks/stored_data.py")
assert SPEC and SPEC.loader
stored_data = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stored_data)


def migration(*operations: str) -> bytes:
    body = "".join(f"        {o},\n" for o in operations)
    head = "from django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n"
    return f"{head}    operations = [\n{body}    ]\n".encode()


BEFORE = [
    migration(
        "migrations.CreateModel(name='Order', fields=[('id', models.BigAutoField(primary_key=True)), "
        "('state', models.CharField(max_length=10, choices=[('a', 'A')])), ('note', models.CharField(max_length=80))])"
    ),
    migration("migrations.AddField(model_name='order', name='cents', field=models.IntegerField(default=0))"),
]
ALTER = "migrations.AlterField(model_name='order', name={}, field=models.{})"

FREE = [
    "migrations.CreateModel(name='Line', fields=[('id', models.BigAutoField(primary_key=True))])",
    "migrations.AddField(model_name='order', name='ref', field=models.SlugField(unique=True, null=True))",
    "migrations.AddField(model_name='order', name='made', field=models.DateTimeField(auto_now_add=True, default=now))",
    "migrations.AddIndex(model_name='order', index=GinIndex(fields=['note'], name='n'))",
    "AddIndexConcurrently(model_name='order', index=models.Index(Lower('note'), name='n'))",
    "migrations.AddConstraint(model_name='order', constraint=models.UniqueConstraint(fields=['ref'], name='u'))",
    "migrations.AlterModelOptions(name='order', options={'ordering': ['id']})",
    "migrations.RenameField(model_name='order', old_name='note', new_name='remark')",
    "AppendOnly('orders.Receipt')",
    ALTER.format("'state'", "CharField(max_length=10, choices=[('a', 'A'), ('b', 'B')])"),
    ALTER.format("'state'", "CharField(max_length=20, choices=[('a', 'A')], null=True)"),
    ALTER.format("'note'", "TextField(blank=True)"),
]
ASKS = {
    "migrations.RemoveField(model_name='order', name='note')": "`RemoveField` can change or delete stored data, line 7",
    "migrations.DeleteModel(name='Order')": "`DeleteModel`",
    "migrations.RunPython(fill)": "`RunPython`",
    "migrations.RunSQL('update orders set cents = 0')": "`RunSQL`",
    "migrations.SeparateDatabaseAndState(state_operations=[])": "`SeparateDatabaseAndState`",
    "migrations.RemoveConstraint(model_name='order', name='u')": "takes away a protection",
    "*more()": "`an operation`",
    ALTER.format("'note'", "CharField(max_length=20)"): "changes the column's `max_length`",
    ALTER.format("'cents'", "TextField()"): "turns a IntegerField into a TextField",
    ALTER.format("'cents'", "IntegerField(default=0, db_column='c')"): "changes the column's `db_column`",
    ALTER.format("'other'", "IntegerField()"): "whose earlier form it can't find",
}


@pytest.mark.parametrize("operation", FREE)
def test_what_leaves_the_stored_data_alone_asks_nothing(operation):
    assert stored_data.why_ask(migration(operation), BEFORE) is None


@pytest.mark.parametrize("operation", ASKS)
def test_what_can_change_or_delete_it_asks(operation):
    assert ASKS[operation] in (stored_data.why_ask(migration(FREE[0], operation), BEFORE) or "")


def test_a_protection_may_be_replaced():
    swap = ("migrations.RemoveConstraint(model_name='order', name='u')", FREE[5])
    assert stored_data.why_ask(migration(*swap), BEFORE) is None


@pytest.mark.parametrize("text", [b"class Migration(", b"x = 1\n", b"class Migration(M):\n    operations = make()\n"])
def test_a_file_it_cant_read_asks(text):
    assert "nobody can tell from the file" in (stored_data.why_ask(text) or "")
