"""Which new migrations wait for the owner's yes: those that can change or delete what is stored, and no others."""

from __future__ import annotations

import importlib.util
import sys

import pytest

import rekha
from tests.pack.conftest import TEMPLATES

SPEC = importlib.util.spec_from_file_location("stored_data", TEMPLATES / "tools/checks/stored_data.py")
assert SPEC and SPEC.loader
stored_data = importlib.util.module_from_spec(SPEC)
sys.path.insert(0, str(rekha.ROOT / "core/templates/tools/checks"))  # sql_changes.py, beside it in a repo
SPEC.loader.exec_module(stored_data)
sys.path.pop(0)


def migration(*operations: str) -> bytes:
    body = "".join(f"        {o},\n" for o in operations)
    head = "from django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n"
    return f"{head}    operations = [\n{body}    ]\n".encode()


BEFORE = [
    migration(
        "migrations.CreateModel(name='Order', fields=[('id', models.BigAutoField(primary_key=True)), "
        "('state', models.CharField(max_length=10, choices=[('a', 'A')])), ('note', models.CharField(max_length=80)), "
        "('shop', models.OneToOneField(on_delete=models.CASCADE, to='shops.shop'))])"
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
    ALTER.format("'shop'", "ForeignKey(on_delete=models.PROTECT, to='shops.shop')"),
    ALTER.format("'cents'", "IntegerField(default=0, db_default=0)"),
    "migrations.RunSQL(\"SET LOCAL lock_timeout = '5s';\")",
    "migrations.RunSQL(RULE, migrations.RunSQL.noop)",
    "migrations.RunSQL(ALL)",
    "migrations.RunSQL(textwrap.dedent(RULE).strip())",
    "TrigramExtension()",
    "migrations.RunSQL(RULE + f'COMMENT ON {KIND} orders IS NULL')",
    "migrations.RunSQL(migrations.RunSQL.noop, reverse_sql='DROP TABLE orders')",
    "migrations.RunSQL(sql=[RULE, ('COMMENT ON TABLE orders IS %s', ['x'])], state_operations=[])",
    "migrations.RunSQL('DROP TRIGGER t ON orders'), migrations.RunSQL('CREATE TRIGGER t BEFORE DELETE ON orders "
    "EXECUTE FUNCTION f()')",
    "migrations.SeparateDatabaseAndState(state_operations=[migrations.DeleteModel(name='Order')])",
    "migrations.SeparateDatabaseAndState([migrations.RunSQL('CREATE INDEX n ON orders (note)')], "
    "[migrations.AddIndex(model_name='order', index=models.Index(fields=['note'], name='n'))])",
]
RULE = """
RULE = '''
CREATE OR REPLACE FUNCTION f() RETURNS trigger AS $$ BEGIN DELETE FROM kept; RETURN NULL; END $$ LANGUAGE plpgsql;
'''
KIND = 'TABLE'
ALL = [RULE, f'COMMENT ON {KIND} orders IS NULL']
BOTH = f'DROP {KIND} ' + 'orders'
GONE = (BOTH,)
GREW = [RULE]
GREW.append(more)
LOOP = LOOP_2
LOOP_2 = LOOP
"""
ASKS = {
    "migrations.RemoveField(model_name='order', name='note')": "`RemoveField` can change or delete stored data, line 7",
    "migrations.DeleteModel(name='Order')": "`DeleteModel`",
    "migrations.RunPython(fill)": "`RunPython`",
    "migrations.RunSQL('update orders set cents = 0')": "`RunSQL`: `UPDATE` can change or delete stored data, line 7",
    "migrations.RunSQL(['SELECT 1', ('DELETE FROM orders WHERE id = %s', [1])])": "`DELETE FROM`",
    "migrations.RunSQL('SELECT 1;\\n-- migrate:down\\nDELETE FROM orders')": "`DELETE FROM`",
    "migrations.RunSQL('SELECT 1 -- x'), migrations.RunSQL('DROP TABLE orders')": "`DROP TABLE`",
    "migrations.RunSQL('DROP TRIGGER t ON orders')": "takes away a protection",
    "migrations.RunSQL(SHARED)": "isn't written out in this file",
    "migrations.RunSQL(RULE + BOTH)": "`DROP TABLE`",
    "migrations.RunSQL(LOOP)": "isn't written out in this file",
    "migrations.RunSQL(f'DROP {KIND} orders')": "`DROP TABLE`",
    "migrations.RunSQL(f'DROP {kind} orders')": "isn't written out in this file",
    "migrations.RunSQL(GONE)": "`DROP TABLE`",
    "migrations.RunSQL(GREW)": "isn't written out in this file",
    "migrations.RunSQL(RULE + more)": "isn't written out in this file",
    "migrations.RunSQL(RULE.replace('a', 'b'))": "isn't written out in this file",
    "migrations.RunSQL([RULE, *more])": "isn't written out in this file",
    "migrations.RunSQL(**given)": "isn't written out in this file",
    "migrations.SeparateDatabaseAndState([migrations.RunSQL('DROP TABLE orders')], [])": "`DROP TABLE`",
    "migrations.SeparateDatabaseAndState(more)": "nobody can tell from the file",
    "migrations.SeparateDatabaseAndState([], [], **more)": "nobody can tell from the file",
    "keep_rows('shop_order')": "`keep_rows`",
    "migrations.RemoveConstraint(model_name='order', name='u')": "takes away a protection",
    "*more()": "`an operation`",
    ALTER.format("'note'", "CharField(max_length=20)"): "changes the column's `max_length`",
    ALTER.format("'cents'", "TextField()"): "turns a IntegerField into a TextField",
    ALTER.format("'cents'", "IntegerField(default=0, db_column='c')"): "changes the column's `db_column`",
    ALTER.format("'other'", "IntegerField()"): "whose earlier form it can't find",
}


@pytest.mark.parametrize("operation", FREE)
def test_what_leaves_the_stored_data_alone_asks_nothing(operation):
    assert stored_data.why_ask(migration(operation) + RULE.encode(), BEFORE) is None


@pytest.mark.parametrize("operation", ASKS)
def test_what_can_change_or_delete_it_asks(operation):
    assert ASKS[operation] in (stored_data.why_ask(migration(FREE[0], operation) + RULE.encode(), BEFORE) or "")


@pytest.mark.parametrize(
    "more",
    ["RULE = 'x'", "RULE += 'x'", "from a import RULE", "from a import *", "def RULE(): pass", "RULE: str = 'x'"],
)
def test_a_name_the_file_gives_twice_is_no_written_out_sql(more):
    text = migration("migrations.RunSQL(RULE)") + RULE.encode()
    assert stored_data.why_ask(text) is None
    assert "isn't written out" in (stored_data.why_ask(text + more.encode()) or "")


def test_a_triggers_function_made_anew_asks():
    """The trigger stays, and its new function may let every row go (found on a live app, 2 Jan 2027)."""
    made = migration(f"migrations.RunSQL({KEEP.format('RAISE EXCEPTION %s;')!r})")
    emptied = migration(f"migrations.RunSQL({KEEP.format('RETURN OLD;')!r})")
    assert stored_data.why_ask(made) is None
    assert "makes `keep_rows_fn` anew" in (stored_data.why_ask(emptied, [BEFORE[0], made]) or "")
    assert stored_data.why_ask(emptied.replace(b"keep_rows_fn", b"other_fn"), [made]) is None


KEEP = "CREATE OR REPLACE FUNCTION public.keep_rows_fn() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN {} END; $$;"


def test_a_column_is_followed_through_its_new_name_and_what_sql_did_to_it():
    renamed = [*BEFORE, migration("migrations.RenameField(model_name='order', old_name='note', new_name='remark')")]
    renamed.append(migration("migrations.RenameModel(old_name='Order', new_name='Sale')"))
    alter = "migrations.AlterField(model_name='sale', name='remark', field=models.CharField('Remark', max_length={}))"
    assert stored_data.why_ask(migration(alter.format(90)), renamed) is None
    assert "max_length" in (stored_data.why_ask(migration(alter.format(70)), renamed) or "")
    wider = f"migrations.RunSQL('ALTER TABLE s ADD x int', state_operations=[{alter.format(200)}])"
    assert "max_length" in (stored_data.why_ask(migration(alter.format(100)), [*renamed, migration(wider)]) or "")


def test_what_is_nested_too_deep_gets_an_answer():
    deep = migration(ALTER.format("'note'", "TextField(help_text=" + "+".join(["'x'"] * 5000) + ")"))
    assert "too deep" in (stored_data.why_ask(deep, BEFORE) or "")
    assert "too deep" in (stored_data.why_ask(migration("migrations.RunSQL('DELETE FROM a')"), [deep]) or "")


def test_an_operation_of_the_apps_own_that_the_owner_knows():
    text = migration("keep_rows('shop_order')", "ops.keep_rows('shop_line')")
    known = b"from shop.db import keep_rows, ops\n" + text
    assert stored_data.why_ask(known, own=["keep_rows"]) is None
    assert "`keep_rows`" in (stored_data.why_ask(known) or "")
    assert "`keep_rows`" in (stored_data.why_ask(text, own=["keep_rows"]) or "")
    assert "`keep_rows`" in (stored_data.why_ask(known + b"def keep_rows(x): ...\n", own=["keep_rows"]) or "")


def test_a_protection_may_be_replaced():
    swap = ("migrations.RemoveConstraint(model_name='order', name='u')", FREE[5])
    assert stored_data.why_ask(migration(*swap), BEFORE) is None


@pytest.mark.parametrize("text", [b"class Migration(", b"x = 1\n", b"class Migration(M):\n    operations = make()\n"])
def test_a_file_it_cant_read_asks(text):
    assert "nobody can tell from the file" in (stored_data.why_ask(text) or "")
