"""Plan 03 T5: the data rules. R-APPEND and immutable-record nevers (a Postgres trigger, AppendOnly),
R-TENANT and scoped-data nevers (ScopedModel), and R-AI's go-live half (ai-gate). The static checks
run with Rekha's Python on copies of rendered repos; the database guards run in a sample repo with
its own Postgres."""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path

import pytest

from tests.checks import helpers
from tests.checks.helpers import copy_of, in_repo, planted_test, planting, pytest_in, run_checks
from tests.pack.conftest import compose_down, make_setup, render_variant, run

DATA = {"immutable-record": "immutable_record", "scoped-data": "scoped_data", "ai-gate": "ai_gate"}
OWNED_TESTS = ("test_append_only.py", "test_tenant_leak.py", "test_ai_gate.py")

MODELS = '''"""The orders module's tables. Only this module reads or writes them; others go through `api.py`."""

from django.conf import settings
from django.db import models

from modules.core.api import ScopedModel


class Receipt(ScopedModel):
    cents = models.IntegerField()
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")


class PackedOrder(ScopedModel):
    receipt = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="packings")
'''
GUARDS = '        AppendOnly("orders.Receipt"),\n        AppendOnly("orders.PackedOrder", rule="R-NEVER-2"),\n'
MIGRATION = (
    "from django.db import migrations\n\nfrom modules.core.api import AppendOnly\n\n\n"
    "class Migration(migrations.Migration):\n    dependencies = []\n    operations = [\n" + GUARDS + "    ]\n"
)


def instances(repo: Path, capability: str) -> list[dict]:
    path = repo / f"tools/checks/{DATA[capability]}.toml"
    return tomllib.loads(path.read_text())["instance"] if path.is_file() else []


def broken(done, rule: str) -> list[str]:
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


def slug(rule: str) -> str:
    return rule.lower().replace("-", "_")


def activate(repo: Path, rule: str, target: str) -> None:
    """A pending rule whose model is written becomes active (plan 08 T0: the `activated` row in the profile and a
    re-render, which writes its planted test; before T0 this edited rules.json by hand)."""
    helpers.activate(repo, rule, target)


def with_models(tmp_path: Path, rendered, guarded: bool = True) -> Path:
    """full-high with orders.Receipt and orders.PackedOrder written, their AppendOnly migration, and
    R-APPEND and R-NEVER-2 active."""
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/modules/orders/models.py").write_text(MODELS)
    (repo / "backend/modules/orders/migrations/0001_initial.py").write_text(
        MIGRATION if guarded else MIGRATION.replace(GUARDS, "")
    )
    activate(repo, "R-APPEND", "orders.Receipt")
    activate(repo, "R-NEVER-2", "orders.PackedOrder")
    return repo


# --- what is rendered --------------------------------------------------------------------------------------------


def test_full_high_data(rendered):
    repo = rendered("full-high")
    assert [(i["rule"], i["table"]) for i in instances(repo, "immutable-record")] == [
        ("R-APPEND", "orders.Receipt"),
        ("R-NEVER-2", "orders.PackedOrder"),
    ]
    assert [(i["rule"], i["exempt"]) for i in instances(repo, "scoped-data")] == [("R-TENANT", ["ai.AiSpend"])]
    [gate] = instances(repo, "ai-gate")
    assert gate["rule"] == "R-AI" and gate["min_runs"] == 3 and "backend/modules/ai/live.toml" in gate["live"]
    planted = repo / "backend/tests/rules/planted"
    assert (planted / "r_tenant.py").read_text() == planted_test("scoped-data", "R-TENANT")
    assert (planted / "r_ai_gate.py").read_text() == planted_test("ai-gate", "R-AI")
    assert not (planted / "r_append.py").exists() and not (planted / "r_never_2.py").exists()  # pending
    for name in OWNED_TESTS:
        assert (repo / "backend/tests/rules" / name).is_file(), name
    core = repo / "backend/modules/core"
    for name in ("append_only.py", "scoping.py", "tests/test_append_only.py", "../../tests/test_scoping.py"):
        assert (core / name).is_file(), name
    api = (core / "api.py").read_text()
    assert "from modules.core.append_only import AppendOnly" in api and "from modules.core.scoping import (" in api


def test_rules_absent_without_their_answers(tmp_path, rendered):
    def edit(data):
        data["answers"].update(E3=False, B4=False, B5=[])
        data["nevers"] = [n for n in data["nevers"] if n["capability"] != "immutable-record"]
        for n, never in enumerate(data["nevers"], 1):
            never["id"] = f"R-NEVER-{n}"

    for repo in (rendered("min-low"), render_variant(tmp_path, "none", edit, profile="full-high")):
        for capability, name in DATA.items():
            assert not (repo / f"tools/checks/{name}.toml").exists(), (repo.name, capability)
        for name in OWNED_TESTS:
            assert not (repo / "backend/tests/rules" / name).exists(), (repo.name, name)
        assert not (repo / "backend/modules/core/scoping.py").exists()
        assert not (repo / "backend/tests/test_scoping.py").exists()
        assert "ScopedModel" not in (repo / "backend/modules/core/api.py").read_text()
        assert (repo / "backend/modules/core/append_only.py").is_file()  # the guard is there for a later rule
        assert not list((repo / "backend/tests/rules/planted").glob("r_*_gate.py"))
        rules = (repo / "docs/rules.md").read_text()
        assert "### R-APPEND:" not in rules and "### R-TENANT:" not in rules and "### R-AI:" not in rules


def test_fresh_renders_break_none_of_these_rules(repo):
    for capability in DATA:
        done = run_checks(repo, capability)
        assert done.returncode == 0, done.stdout + done.stderr
    done = run_checks(repo, "empty")
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_scaffolds_write_what_the_rules_accept(tmp_path, rendered):
    import subprocess
    import sys

    repo = copy_of(rendered("full-high"), tmp_path)
    for cmd in (
        ["tools/scaffold/new_module.py", "billing"],
        ["tools/scaffold/new_feature.py", "billing", "send_invoice"],
        ["tools/scaffold/new_screen.py", "invoices", "--roles", "owner,staff"],
        ["tools/scaffold/new_ai_job.py", "summarise_order"],
    ):
        done = subprocess.run([sys.executable, *cmd], cwd=repo, text=True, capture_output=True)
        # Without the frontend installed, new_screen writes its files and says to rebuild the route tree.
        assert done.returncode == 0 or "route tree wasn't rewritten" in done.stderr, done.stdout + done.stderr
    models = repo / "backend/modules/billing/models.py"
    models.write_text(models.read_text() + SCOPED.split("\n\n", 1)[1] + "class Invoice(ScopedModel):\n    pass\n")
    for capability in DATA:
        done = run_checks(repo, capability)
        assert done.returncode == 0, done.stdout + done.stderr


def test_planted_tests_prove_their_rules(tmp_path, rendered):
    repo = rendered("full-high")
    done = pytest_in(repo, "backend/tests/rules/planted/r_tenant.py", "backend/tests/rules/planted/r_ai_gate.py")
    assert done.returncode == 0 and "2 passed" in done.stdout, done.stdout[-3000:]
    repo = with_models(tmp_path, rendered)
    done = pytest_in(repo, "backend/tests/rules/planted/r_append.py", "backend/tests/rules/planted/r_never_2.py")
    assert done.returncode == 0 and "2 passed" in done.stdout, done.stdout[-3000:]
    assert not [p for p in repo.rglob("_planted_*") if ".venv" not in p.parts]


# --- R-APPEND: the code ----------------------------------------------------------------------------------------------


def test_a_written_model_with_its_trigger_passes(tmp_path, rendered):
    repo = with_models(tmp_path, rendered)
    done = run_checks(repo, "immutable-record")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_written_model_without_its_trigger_fails(tmp_path, rendered):
    repo = with_models(tmp_path, rendered, guarded=False)
    done = run_checks(repo, "immutable-record")
    assert done.returncode == 1, done.stdout
    assert broken(done, "R-APPEND") == ["backend/modules/orders/models.py:9"]
    assert broken(done, "R-NEVER-2") == ["backend/modules/orders/models.py:14"]
    assert 'Fix: add `AppendOnly("orders.Receipt")` (from modules.core.api)' in done.stdout


def test_a_renamed_model_fails_its_rule(tmp_path, rendered):
    repo = with_models(tmp_path, rendered)
    models = repo / "backend/modules/orders/models.py"
    models.write_text(models.read_text().replace("class Receipt(", "class Till(").replace("(Receipt,", "(Till,"))
    done = run_checks(repo, "immutable-record")
    assert broken(done, "R-APPEND") == ["tools/checks/immutable_record.toml"], done.stdout
    assert "orders.Receipt isn't a model in backend/modules/orders" in done.stdout


IMPORT = "from modules.orders.models import Receipt\n\n\n"


def sql(statement: str) -> str:
    return f'def run(cursor):\n    cursor.execute("{statement}")\n'


@pytest.mark.parametrize(
    "text",
    [
        IMPORT + "def run():\n    Receipt.objects.filter(cents=1).update(cents=2)\n",
        IMPORT + "def run(rows):\n    Receipt.objects.bulk_update(rows, ['cents'])\n",
        IMPORT + "def run():\n    Receipt.objects.update_or_create(pk=1, defaults={'cents': 2})\n",
        IMPORT + "def run(rows):\n    Receipt.objects.bulk_create(rows, update_conflicts=True, unique_fields=['id'])\n",
        IMPORT + "def run():\n    Receipt.objects.all().delete()\n",
        IMPORT + "def run():\n    row = Receipt.objects.get(pk=1)\n    row.cents = 2\n    row.save()\n",
        IMPORT + "def run():\n    for row in Receipt.objects.filter(cents=1):\n        row.delete()\n",
        IMPORT + "def run():\n    row = Receipt.objects.create(cents=1)\n    row.cents = 2\n    row.save()\n",
        "from .models import Receipt as Till\n\n\ndef run():\n    Till.objects.filter(cents=1).update(cents=2)\n",
        "from django.apps import apps\n\n\ndef run():\n    Model = apps.get_model('orders', 'Receipt')\n"
        "    Model.objects.update(cents=1)\n",
        "def run(receipt):\n    receipt.packings.update(receipt=None)\n",
        "def run(order):\n    order.receipt_set.all().delete()\n",
        sql("UPDATE orders_receipt SET cents = 2"),
        "def run(cursor):\n    cursor.execute('delete from \"orders_receipt\" where id = 1')\n",
        sql("TRUNCATE TABLE orders_receipt"),
        sql("ALTER TABLE orders_packedorder DISABLE TRIGGER ALL"),
        sql("SET session_replication_role = replica"),
        sql("DROP TRIGGER rekha_append_only_row ON orders_receipt"),
        sql("SET rekha.truncate_ok = on"),
        sql("ALTER TABLE orders_receipt ENABLE REPLICA TRIGGER rekha_append_only_row"),
        "from modules.orders import models as m\n\n\ndef run():\n    m.Receipt.objects.update(cents=2)\n",
        IMPORT + "def run():\n    row = Receipt(pk=1, cents=2)\n    row.save()\n",
        IMPORT + "def run(row: Receipt):\n    row.save()\n",
        IMPORT + "def run():\n    rows = Receipt.objects.filter(cents=1)\n    rows.update(cents=2)\n",
        IMPORT + "def run():\n    [row.delete() for row in Receipt.objects.all()]\n",
        IMPORT + 'def run(cursor):\n    cursor.execute(f"UPDATE {Receipt._meta.db_table} SET cents = 2")\n',
        sql("UPDATE public.orders_receipt SET cents = 2"),
        sql("DELETE FROM ONLY orders_receipt"),
        sql("MERGE INTO orders_receipt r USING x ON true WHEN MATCHED THEN DELETE"),
        sql("DROP TABLE IF EXISTS orders_receipt"),
        'def run(cursor):\n    cursor.execute(\n        "INSERT INTO orders_receipt (id, cents) VALUES (1, 2) "\n'
        '        "ON CONFLICT (id) DO UPDATE SET cents = 2"\n    )\n',
        # The table's owner (the app's own role) can change the table under the trigger:
        sql("ALTER TABLE orders_receipt ALTER COLUMN cents TYPE integer USING 0"),
        sql("ALTER TABLE orders_receipt RENAME TO orders_receipt_old"),
        sql("ALTER TABLE IF EXISTS ONLY public.orders_receipt DROP COLUMN cents"),
        sql("CREATE TABLE orders_receipt_copy () INHERITS (orders_receipt)"),
        sql("CREATE TABLE p PARTITION OF orders_receipt FOR VALUES IN (1)"),
        sql("CREATE RULE quiet AS ON UPDATE TO orders_receipt DO INSTEAD NOTHING"),
        sql("CREATE OR REPLACE RULE quiet AS ON DELETE TO public.orders_receipt DO INSTEAD NOTHING"),
        "from modules.core.append_only import uninstall\n\n\ndef run(editor):\n    uninstall(editor, 'x')\n",
        "from modules.core import append_only\n\n\ndef run(editor):\n    append_only.uninstall(editor, 'x')\n",
        "from modules.core.api import AppendOnly\n\n\ndef run(e, s):\n"
        "    AppendOnly('orders.Receipt').database_backwards('orders', e, s, s)\n",
        IMPORT + "def run():\n    Receipt.objects.filter(cents=1)._raw_delete('default')\n",
        IMPORT + "def run(row: Receipt):\n    row.save_base(raw=True)\n",
    ],
)
def test_r_append_catches_each_way_to_change_or_delete_a_row(tmp_path, rendered, text):
    repo = with_models(tmp_path, rendered)
    with planting(repo, {"backend/modules/orders/zz_write.py": text}):
        done = run_checks(repo, "immutable-record")
    places = broken(done, "R-APPEND") + broken(done, "R-NEVER-2")
    assert done.returncode == 1 and any(p.startswith("backend/modules/orders/zz_write.py:") for p in places), (
        done.stdout
    )
    assert "Fix: " in done.stdout


def test_r_append_catches_the_models_own_ways_to_change_its_rows(tmp_path, rendered):
    repo = with_models(tmp_path, rendered)
    models = repo / "backend/modules/orders/models.py"
    text = MODELS.replace("on_delete=models.PROTECT", "on_delete=models.CASCADE")
    models.write_text(text + "\n    def pack_again(self):\n        self.save()\n")
    done = run_checks(repo, "immutable-record")
    assert broken(done, "R-NEVER-2") == ["backend/modules/orders/models.py:15", "backend/modules/orders/models.py:18"]
    assert "`on_delete=CASCADE` would change or delete orders.PackedOrder rows" in done.stdout
    assert "Fix: use `on_delete=models.PROTECT`" in done.stdout
    assert "`self.save()` in pack_again() changes or deletes a row of orders.PackedOrder" in done.stdout
    models.write_text(MODELS + "\n    def save(self, *args, **kwargs):\n        super().save(*args, **kwargs)\n")
    assert run_checks(repo, "immutable-record").returncode == 0
    for database_rule in ("DB_CASCADE", "DB_SET_NULL", "DB_SET_DEFAULT"):  # the database's own cascades
        models.write_text(
            MODELS.replace('on_delete=models.PROTECT, related_name="packings"', f"on_delete=models.{database_rule}")
        )
        done = run_checks(repo, "immutable-record")
        assert f"`on_delete={database_rule}` would change or delete orders.PackedOrder rows" in done.stdout, done.stdout


@pytest.mark.parametrize(
    "operation",
    [
        "migrations.DeleteModel(name='Receipt')",
        "migrations.RemoveField(model_name='receipt', name='cents')",
        "migrations.RunSQL('ALTER TABLE orders_receipt DISABLE TRIGGER rekha_append_only_row')",
        "migrations.RunSQL('UPDATE orders_receipt SET cents = 0')",
        "migrations.RunSQL('ALTER TABLE orders_receipt ALTER COLUMN cents TYPE integer USING 0')",
        "migrations.RunSQL('DROP TRIGGER rekha_append_only_truncate ON orders_receipt')",
        "migrations.RunSQL('CREATE OR REPLACE FUNCTION rekha_append_only() RETURNS trigger AS $$ BEGIN END $$')",
        "migrations.RunPython(lambda a, e: __import__('modules.core.append_only').core.append_only.uninstall(e, 'x'))",
    ],
)
def test_r_append_catches_a_migration_that_undoes_the_guard(tmp_path, rendered, operation):
    repo = with_models(tmp_path, rendered)
    path = "backend/modules/orders/migrations/0002_zz.py"
    text = "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n"
    text += f"    operations = [{operation}]\n"
    with planting(repo, {path: text}):
        done = run_checks(repo, "immutable-record")
    assert done.returncode == 1 and any(p.startswith(path) for p in broken(done, "R-APPEND")), done.stdout


@pytest.mark.parametrize(
    "text",
    [
        IMPORT + "def run():\n    return Receipt.objects.create(cents=1)\n",
        IMPORT + "def run():\n    row = Receipt(cents=1)\n    row.save()\n    return row\n",
        IMPORT + "def run(rows):\n    return Receipt.objects.bulk_create(rows)\n",
        IMPORT + "def run():\n    return [r.cents for r in Receipt.objects.filter(cents__gt=1)]\n",
        "def run(order):\n    order.cents = 2\n    order.save()\n",
        sql("SELECT cents FROM orders_receipt"),
        sql("UPDATE orders_receiptnote SET body = 1"),
        sql("INSERT INTO orders_receipt (cents) VALUES (2) ON CONFLICT DO NOTHING"),
        IMPORT + "def run():\n    return Receipt.objects.get_or_create(cents=1)\n",
        IMPORT + "def run(receipt):\n    return receipt.packings.create()\n",
        sql("ALTER TABLE orders_receiptnote ADD COLUMN body text"),
        sql("CREATE TABLE notes () INHERITS (orders_receiptnote)"),
        "def run(editor, uninstall):\n    return uninstall  # another module's own name\n",
    ],
)
def test_r_append_allows_new_rows_and_reads(tmp_path, rendered, text):
    repo = with_models(tmp_path, rendered)
    with planting(repo, {"backend/modules/orders/zz_write.py": text}):
        done = run_checks(repo, "immutable-record")
    assert done.returncode == 0, done.stdout


# --- R-TENANT: the code -----------------------------------------------------------------------------------------------

SCOPED = "from django.db import models\n\nfrom modules.core.api import ScopedModel\n\n\n"
ABSTRACT = "from django.db import models\n\n\nclass Base(models.Model):\n    class Meta:\n        abstract = True\n"


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("from django.db import models\n\n\nclass Shelf(models.Model):\n    pass\n", "orders.Shelf isn't scoped"),
        ("from django.db.models import Model\n\n\nclass Shelf(Model):\n    pass\n", "orders.Shelf isn't scoped"),
        (ABSTRACT + "\n\nclass Shelf(Base):\n    pass\n", "orders.Shelf isn't scoped"),
        (SCOPED + "class Shelf(ScopedModel):\n    everything = models.Manager()\n", "a manager that isn't scoped"),
        (
            SCOPED + "class Shelf(ScopedModel):\n    everything: models.Manager = models.Manager()\n",
            "a manager that isn't scoped",
        ),
        (
            SCOPED + "class Shelf(ScopedModel):\n    everything = models.QuerySet.as_manager()\n",
            "a manager that isn't scoped",
        ),
        (
            SCOPED.replace("ScopedModel\n", "ScopedModel, ScopedQuerySet\n")
            + "class Shelf(ScopedModel):\n    everything = ScopedQuerySet.as_manager()\n",
            "a manager that isn't scoped",
        ),
        (
            SCOPED
            + "class Loose(models.Manager):\n    pass\n\n\nclass Shelf(ScopedModel):\n    everything = Loose()\n",
            "a manager that isn't scoped",
        ),
        (
            SCOPED + "class Shelf(ScopedModel):\n    everything = models.Manager.from_queryset(models.QuerySet)()\n",
            "a manager that isn't scoped",
        ),
        ("def run(Shelf):\n    return Shelf._base_manager.all()\n", "`_base_manager`"),
        ("def run(Shelf):\n    return Shelf._meta.base_manager.all()\n", "`base_manager`"),
        (
            "from django.db import models\n\n\ndef run(S):\n    return models.Manager.get_queryset(S.objects)\n",
            "a plain Manager's get_queryset()",
        ),
        ("import django.db as d\n\n\ndef run():\n    return d.connection.cursor()\n", "django.db.connection"),
        (
            "from django.db import transaction\n\n\ndef run():\n    return transaction.get_connection().cursor()\n",
            "a database connection",
        ),
        ("import psycopg\n", "the psycopg driver"),
        ("from sqlalchemy import create_engine\n", "the sqlalchemy driver"),
        (
            "from modules.core.api import ScopedQuerySet\n\n\ndef run(Shelf):\n    return ScopedQuerySet(Shelf)\n",
            "QuerySet built by hand",
        ),
        ("import django.db\n\n\ndef run():\n    return django.db.connection.cursor()\n", "django.db.connection"),
        (
            "from django.db.models import expressions\n\n\ndef run():\n    return expressions.RawSQL('1', [])\n",
            "RawSQL",
        ),
        ("from django.db import connection\n\n\ndef run():\n    return connection.cursor()\n", "django.db.connection"),
        (
            "from django.db import connections\n\n\ndef run():\n    return connections['default'].cursor()\n",
            "django.db.connection",
        ),
        ("from django.db import models\n\n\ndef run(Shelf):\n    return Shelf.objects.raw('SELECT 1')\n", "`.raw()`"),
        ("def run(Shelf):\n    return Shelf.objects.extra(where=['1=1'])\n", "`.extra()`"),
        ("from django.db.models.expressions import RawSQL\n", "RawSQL"),
        (
            "from django.db.models import QuerySet\n\n\ndef run(Shelf):\n    return QuerySet(model=Shelf)\n",
            "QuerySet built by hand",
        ),
        # A many-to-many's link table has a plain manager of its own.
        ("def run(Box):\n    return Box.shelves.through.objects.all()\n", "`.through`"),
        ("def run(Box, rows):\n    Box.shelves.through._default_manager.bulk_create(rows)\n", "`.through`"),
        # A generator paused inside a scope leaves the scope with whoever runs it.
        (
            "from modules.core.api import scoped\n\n\ndef rows(Shelf, org):\n    with scoped(org):\n"
            "        for shelf in Shelf.objects.all():\n            yield shelf.name\n",
            "`yield` inside `with scoped(...)`",
        ),
        (
            "from modules.core import api\n\n\nasync def rows(Shelf):\n    with api.unscoped('every shop'):\n"
            "        yield await Shelf.objects.acount()\n",
            "`yield` inside `with unscoped(...)`",
        ),
        (
            "from modules.core.api import scoped\n\n\ndef rows(Shelf, org, other):\n"
            "    with open('x') as f, scoped(org):\n        yield from Shelf.objects.all()\n",
            "`yield` inside `with scoped(...)`",
        ),
        # A key to a table every organisation shares, with a name a query on that table could join by.
        (
            SCOPED + "from django.conf import settings\n\n\nclass Shelf(ScopedModel):\n"
            "    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)\n",
            "`owner` links to a table every organisation shares",
        ),
        (
            SCOPED + "class Shelf(ScopedModel):\n"
            "    owner = models.ForeignKey('accounts.User', on_delete=models.PROTECT, related_name='shelves')\n",
            "`owner` links to a table every organisation shares",
        ),
        (
            SCOPED + "from django.contrib.auth import get_user_model\n\n\nclass Shelf(ScopedModel):\n"
            "    fans = models.ManyToManyField(get_user_model(), related_name='liked')\n",
            "`fans` links to a table every organisation shares",
        ),
        (
            SCOPED + "class Shelf(ScopedModel):\n"
            "    supplier = models.OneToOneField(to='accounts.Organisation', on_delete=models.PROTECT)\n",
            "`supplier` links to a table every organisation shares",
        ),
        # Every organisation's rows, where somebody is shown the answer (R137).
        (
            "from modules.core.api import unscoped\n\n\ndef listed(Shelf):\n    with unscoped('a list'):\n"
            "        return list(Shelf.objects.all())\n",
            "`listed` reads every organisation's rows",
        ),
        (
            "from modules.core import api\nfrom modules.core.api import unscoped as everyone\n\n\nclass Page:\n"
            "    def rows(self, Shelf):\n        with everyone('a list'), api.unscoped('a list'):\n"
            "            return list(Shelf.objects.all())\n",
            "add `orders/zz_scope.py:Page` to `across`",
        ),
        # The hidden key's own name, used as a lookup.
        ("def run(User):\n    return User.objects.values_list('+__cents')\n", "a lookup through a hidden key"),
        ("def run(User):\n    return User.objects.filter(**{'x__+__cents__gt': 1})\n", "a lookup through a hidden key"),
    ],
)
def test_r_tenant_catches_each_way_round_the_scope(tmp_path, rendered, text, words):
    repo = copy_of(rendered("full-high"), tmp_path)
    with planting(repo, {"backend/modules/orders/zz_scope.py": text}):
        done = run_checks(repo, "scoped-data")
    assert done.returncode == 1 and words in done.stdout, done.stdout
    assert all(p.startswith("backend/modules/orders/zz_scope.py:") for p in broken(done, "R-TENANT")), done.stdout


@pytest.mark.parametrize(
    ("path", "text"),
    [
        (
            "backend/modules/orders/zz_scope.py",
            SCOPED + "class Shelf(ScopedModel):\n    cents = models.IntegerField()\n",
        ),
        (
            "backend/modules/orders/zz_scope.py",
            SCOPED + "class Shelf(ScopedModel):\n    class Meta(ScopedModel.Meta):\n        ordering = ['id']\n",
        ),
        (
            "backend/modules/orders/zz_scope.py",
            SCOPED + "class Shelf(ScopedModel):\n    class Meta:\n        ordering = ['id']\n",
        ),
        (
            "backend/modules/orders/zz_scope.py",
            SCOPED.replace("ScopedModel\n", "ScopedManager, ScopedModel\n")
            + "class Open(ScopedManager):\n    pass\n\n\nclass Shelf(ScopedModel):\n    open = Open()\n"
            "    tidy = ScopedManager.from_queryset(models.QuerySet)()\n",
        ),
        (
            "backend/modules/orders/zz_scope.py",
            "from modules.core.api import scoped\n\n\ndef run(Shelf, org):\n    with scoped(org):\n"
            "        return Shelf.objects.filter(name='a').update(name='b')\n",
        ),
        (
            "backend/modules/orders/zz_scope.py",
            SCOPED + "class Stamped(ScopedModel):\n    class Meta(ScopedModel.Meta):\n        abstract = True\n\n\n"
            "class Shelf(Stamped):\n    pass\n",
        ),
        ("backend/modules/orders/zz_scope.py", ABSTRACT),
        (
            "backend/modules/accounts/zz_scope.py",
            "from django.db import models\n\n\nclass Team(models.Model):\n    pass\n",
        ),
        ("backend/modules/orders/tests/test_zz.py", "from django.db import connection\n"),
        (
            "backend/modules/orders/zz_scope.py",
            "from django.core import mail\n\n\ndef run():\n    return mail.get_connection()\n",
        ),
        ("backend/modules/orders/migrations/0099_zz.py", "from django.db import connection\n"),
        (
            "backend/modules/orders/zz_scope.py",
            "from django.db import transaction\n\n\ndef run():\n    return transaction.atomic()\n",
        ),
        (
            "backend/modules/orders/zz_scope.py",
            SCOPED + "from django.conf import settings\n\n\nclass Shelf(ScopedModel):\n"
            "    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')\n"
            "    fans = models.ManyToManyField('accounts.User', related_name='shelf_fans+')\n"
            "    above = models.ForeignKey('self', null=True, on_delete=models.PROTECT, related_name='below')\n"
            "    twin = models.ForeignKey('orders.Shelf', null=True, on_delete=models.PROTECT)\n",
        ),
        (  # the rows are read inside the scope, and given out after it
            "backend/modules/orders/zz_scope.py",
            "from modules.core.api import scoped\n\n\ndef rows(Shelf, org):\n    with scoped(org):\n"
            "        names = [shelf.name for shelf in Shelf.objects.all()]\n    yield from names\n",
        ),
        (  # a function defined inside the scope runs later; a test's fixture holds a scope on purpose
            "backend/modules/orders/zz_scope.py",
            "from modules.core.api import scoped\n\n\ndef run(org):\n    with scoped(org):\n"
            "        def later():\n            yield 1\n        return later\n",
        ),
        (
            "backend/modules/orders/tests/conftest.py",
            "import pytest\n\nfrom modules.core.api import scoped\n\n\n@pytest.fixture\ndef in_shop(shop):\n"
            "    with scoped(shop):\n        yield shop\n",
        ),
        ("backend/modules/orders/zz_scope.py", "def run(a, b):\n    return a.through_road + b + '+'\n"),
        (  # a job shows nobody what it reads
            "backend/modules/orders/zz/tasks.py",
            "from modules.core.api import unscoped\n\n\ndef nightly(Shelf):\n    with unscoped('totals'):\n"
            "        return Shelf.objects.count()\n",
        ),
    ],
)
def test_r_tenant_allows_scoped_models_and_the_places_left_out(tmp_path, rendered, path, text):
    repo = copy_of(rendered("full-high"), tmp_path)
    with planting(repo, {path: text}):
        done = run_checks(repo, "scoped-data")
    assert done.returncode == 0, done.stdout


def test_an_exempt_model_passes(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    data = repo / "tools/checks/scoped_data.toml"
    data.write_text(data.read_text().replace('exempt = ["ai.AiSpend"]', 'exempt = ["ai.AiSpend", "orders.Currency"]'))
    with planting(
        repo,
        {"backend/modules/orders/zz.py": "from django.db import models\n\n\nclass Currency(models.Model):\n    pass\n"},
    ):
        done = run_checks(repo, "scoped-data")
    assert done.returncode == 0, done.stdout


def test_work_across_organisations_passes_once_it_is_named(tmp_path, rendered):
    """One wrong line in an endpoint showed a branch another branch's customers, and every check stayed green (R137)."""
    repo = copy_of(rendered("full-high"), tmp_path)
    data = repo / "tools/checks/scoped_data.toml"
    text = "from modules.core.api import unscoped\n\n\ndef {0}():\n    with unscoped('totals'):\n        pass\n"
    with planting(repo, {"backend/modules/orders/zz.py": text.format("totals") + "\n\n" + text.format("rows")[39:]}):
        data.write_text(data.read_text().replace("across = []", 'across = ["orders/zz.py:totals"]'))
        done = run_checks(repo, "scoped-data")
        assert done.returncode == 1 and "`rows` reads" in done.stdout and "`totals`" not in done.stdout, done.stdout
        data.write_text(data.read_text().replace("zz.py:totals", "zz.py"))
        assert "isn't a file and its function" in run_checks(repo, "scoped-data").stderr
    assert done.returncode == 1


def test_a_scoped_data_never_names_its_models(tmp_path):
    never = {
        "id": "R-NEVER-5",
        "text": "Never show one shop's receipts to another",
        "capability": "scoped-data",
        "params": {"models": ["orders.Receipt"]},
    }
    repo = render_variant(tmp_path, "never", lambda d: d["nevers"].append(never), profile="full-high")
    mine = [i for i in instances(repo, "scoped-data") if i["rule"] == "R-NEVER-5"]
    assert [i["models"] for i in mine] == [["orders.Receipt"]]
    states = {r["id"]: r["state"] for r in json.loads((repo / "tools/checks/rules.json").read_text())}
    assert states["R-NEVER-5"] == "pending"  # until its models are written
    (repo / "backend/modules/orders/models.py").write_text(MODELS.replace("(ScopedModel)", "(models.Model)", 1))
    activate(repo, "R-NEVER-5", "orders.Receipt")
    done = run_checks(repo, "scoped-data", "--rule", "R-NEVER-5")
    assert done.returncode == 1 and broken(done, "R-NEVER-5") == ["backend/modules/orders/models.py:9"], done.stdout
    (repo / "backend/modules/orders/models.py").write_text(MODELS)
    assert run_checks(repo, "scoped-data", "--rule", "R-NEVER-5").returncode == 0
    done = pytest_in(repo, "backend/tests/rules/planted/r_never_5.py")
    assert done.returncode == 0, done.stdout[-3000:]


# --- R-AI: the go-live gate ------------------------------------------------------------------------------------------

SETTINGS = {"model": "model-a", "max_tokens": 500, "effort": "low"}
PROMPT, SHAPE, CASES = "Summarise the order in one line.\n", "# the shape\n", '{"cases": [1]}\n'
DIGEST, SHAPE_DIGEST, CASES_DIGEST = (hashlib.sha256(t.encode()).hexdigest() for t in (PROMPT, SHAPE, CASES))
LIMITS = "\n[limits]\nusd_per_day = 5\nkeep_answers_days = 30\n"
PRICES = "".join(f"\n[prices.{m}]\ninput = 2.0\noutput = 10.0\n" for m in ("model-a", "model-b"))


def go_live(repo: Path, record: dict | None, settings: dict | None = SETTINGS, prompt: bool = True) -> None:
    ai = repo / "backend/modules/ai"
    live = "[jobs]\nsummarise_order = 2\n"
    if settings is not None:
        lines = "".join(f"{key} = {json.dumps(value)}\n" for key, value in settings.items())
        live += f"\n[settings.summarise_order]\n{lines}"
    (ai / "live.toml").write_text(live + LIMITS + PRICES)
    (ai / "eval_cases/summarise_order.json").write_text(CASES)
    if prompt:
        (ai / "prompts/summarise_order").mkdir(parents=True, exist_ok=True)
        (ai / "prompts/summarise_order/v2.md").write_text(PROMPT)
        (ai / "answers/summarise_order_v2.py").write_text(SHAPE)
    if record is not None:
        (ai / "evals/summarise_order").mkdir(parents=True, exist_ok=True)
        (ai / "evals/summarise_order/v2.json").write_text(json.dumps(record, indent=2) + "\n")


def record(**changes) -> dict:
    base = {
        "job": "summarise_order", "version": 2, "settings": dict(SETTINGS), "runs_per_case": 3,
        "cases": 12, "passed": 12, "safety_failed": 0, "kind": "auto", "host": "api.example.test",
        "prompt_sha256": DIGEST,
        "answer_sha256": SHAPE_DIGEST, "cases_sha256": CASES_DIGEST,
    }  # fmt: skip
    return {key: value for key, value in (base | changes).items() if value is not ...}


def test_a_live_prompt_with_a_passing_record_at_its_settings_passes(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    go_live(repo, record())
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 0, done.stdout
    (repo / "docs/research/summarise-photos").mkdir(parents=True)
    (repo / "docs/research/summarise-photos/cases.md").write_text("Six made-up photos of shop receipts, checked.\n")
    go_live(repo, record(kind="manual", evidence="docs/research/summarise-photos", cases_sha256=...))
    assert run_checks(repo, "ai-gate").returncode == 0


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        (None, "is live with no eval record"),
        ({"safety_failed": 1}, "1 safety case(s) failed"),
        ({"passed": 11}, "11 of 12 cases passed"),
        ({"runs_per_case": 1}, "each case ran 1 time(s); going live needs 3"),
        ({"cases": 0, "passed": 0}, "the eval ran no cases"),
        ({"settings": SETTINGS | {"model": "model-b"}}, "the eval ran at model 'model-b'"),
        ({"settings": SETTINGS | {"temperature": 0.7}}, "the eval ran at temperature 0.7"),
        ({"settings": {"model": "model-a", "max_tokens": 500}}, "the eval ran at effort None"),
        ({"version": 1}, "the eval record is for summarise_order v1"),
        ({"kind": "manual"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "docs/research/missing"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "../outside"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "docs/empty"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "docs/linked"}, "a manual eval needs its evidence folder"),
        # any folder with files in it isn't evidence: it is kept where the personal-data check reads
        ({"kind": "manual", "evidence": "."}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "backend"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "docs"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "docs/research"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "docs/research/elsewhere"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": "docs/research/./../../backend"}, "a manual eval needs its evidence folder"),
        ({"kind": "manual", "evidence": ["docs/research/photos"]}, "a manual eval needs its evidence folder"),
        # an old record: it doesn't say which prompt text it ran, or it ran another
        ({"prompt_sha256": ...}, "doesn't say which prompt text it ran"),
        ({"prompt_sha256": ""}, "doesn't say which prompt text it ran"),
        ({"prompt_sha256": 7}, "doesn't say which prompt text it ran"),
        ({"job": "summarise_orders"}, "the eval record is for summarise_orders v2"),
        ({"version": True}, "the eval record is for summarise_order vTrue"),
        ({"settings": "model-a"}, "doesn't say the settings it ran at"),
        ({"settings": SETTINGS | {"max_tokens": True}}, "the eval ran at max_tokens True"),
        ({"passed": 13}, "13 of 12 cases passed"),
        ({"runs_per_case": 3.0}, "`runs_per_case` isn't a whole number"),
        ({"kind": "vibes"}, "not auto or manual"),
        ({"safety_failed": True}, "`safety_failed` isn't a whole number"),
        ({"prompt_sha256": "0" * 64}, "prompts/summarise_order/v2.md changed after its eval ran"),
        ({"answer_sha256": "0" * 64}, "answers/summarise_order_v2.py changed after its eval ran"),
        ({"answer_sha256": ...}, "doesn't say which answer shape it ran"),
        ({"cases_sha256": "0" * 64}, "eval_cases/summarise_order.json or a file it names changed after its eval ran"),
        ({"cases_sha256": ...}, "doesn't say which cases it ran"),
        ({"host": ""}, "doesn't say which provider's `host` answered"),
        ({"host": "http://127.0.0.1:8899"}, "is a trial server on this computer"),
        ({"host": "::1"}, "is a trial server on this computer"),
        ({"host": "localhost.:80"}, "is a trial server on this computer"),
    ],
)
def test_live_prompt_without_record_or_with_a_failed_safety_case_fails(tmp_path, rendered, changes, words):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "docs/empty").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.md").write_text("Not in the repo.\n")
    (repo / "docs/linked").symlink_to(outside)
    (repo / "docs/research").mkdir(exist_ok=True)
    (repo / "docs/research/elsewhere").symlink_to(repo / "backend", target_is_directory=True)
    go_live(repo, None if changes is None else record(**changes))
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and words in done.stdout, done.stdout
    assert broken(done, "R-AI") and "then run `make ai-eval NAME=<job>`" in done.stdout


def test_the_record_covers_the_cases_files_and_the_whole_shape(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    ai = repo / "backend/modules/ai"
    cases = b'{"cases": [{"files": ["a.png"]}]}'
    digest = hashlib.sha256(cases + b"a.png" + b"one picture").hexdigest()
    go_live(repo, record(cases_sha256=digest))
    (ai / "eval_cases/summarise_order.json").write_bytes(cases)
    (ai / "eval_cases/files/a.png").write_bytes(b"one picture")
    assert run_checks(repo, "ai-gate").returncode == 0
    (ai / "eval_cases/files/a.png").write_bytes(b"another picture")
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and "or a file it names changed after its eval ran" in done.stdout, done.stdout
    (ai / "eval_cases/files/a.png").write_bytes(b"one picture")
    shape = SHAPE + "\nfrom modules.ai.answers.shared import Line\nfrom . import more\n"
    (ai / "answers/summarise_order_v2.py").write_text(shape)
    go = record(cases_sha256=digest, answer_sha256=hashlib.sha256(shape.encode()).hexdigest())
    (ai / "evals/summarise_order/v2.json").write_text(json.dumps(go, indent=2))
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and "takes ., modules.ai.answers.shared from other files" in done.stdout, done.stdout


def test_live_settings_and_prompt_must_be_there(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    go_live(repo, record(), settings=None, prompt=False)
    done = run_checks(repo, "ai-gate")
    assert "is live with no [settings.summarise_order]" in done.stdout
    assert "prompts/summarise_order/v2.md isn't there" in done.stdout
    assert "answers/summarise_order_v2.py isn't there" in done.stdout
    assert broken(done, "R-AI")[:1] == ["backend/modules/ai/live.toml:2"], done.stdout


def test_settings_for_a_job_that_isnt_live_fail(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/modules/ai/live.toml").write_text('[jobs]\n\n[settings.later]\nmodel = "m"\nmax_tokens = 9\n')
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and "[settings.later] is for a job that isn't live" in done.stdout


def test_a_prompt_changed_after_its_eval_is_not_live(tmp_path, rendered):
    """The record names the prompt text it ran (its sha256), so an old record doesn't cover new words."""
    repo = copy_of(rendered("full-high"), tmp_path)
    go_live(repo, record())
    assert run_checks(repo, "ai-gate").returncode == 0
    prompt = repo / "backend/modules/ai/prompts/summarise_order/v2.md"
    prompt.write_text(PROMPT + "Add the buyer's name.\n")
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and "prompts/summarise_order/v2.md changed after its eval ran" in done.stdout
    assert broken(done, "R-AI") == ["backend/modules/ai/evals/summarise_order/v2.json:15"], done.stdout


def test_live_toml_changed_without_a_new_record_fails(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    go_live(repo, record())
    live = repo / "backend/modules/ai/live.toml"
    passing = live.read_text()
    for old, new, words in (
        ("summarise_order = 2", "summarise_order = 3", "summarise_order v3 is live with no eval record"),
        ('model = "model-a"', 'model = "model-b"', "the eval ran at model 'model-a', but summarise_order is live at"),
        ("max_tokens = 500", "max_tokens = 900", "the eval ran at max_tokens 500"),
        ("max_tokens = 500", "max_tokens = 500\ntemperature = 0.2", "the eval ran at temperature None"),
        ("max_tokens = 500", 'max_tokens = 500\nbackup = "model-b"', "with no eval record for its backup"),
        ("max_tokens = 500\n", "", "has no max_tokens"),
        ("usd_per_day = 5", "usd_per_day = 0", "[limits] has no usd_per_day above 0"),
        ("keep_answers_days = 30", "", "[limits] has no keep_answers_days"),
        ("[prices.model-a]", "[prices.model-c]", '[prices."model-a"] has no input and output price'),
        ("[jobs]\n", "[jobs]\nother_job = 2\n", "other_job v2 is live with no eval record"),
    ):
        assert old in passing
        live.write_text(passing.replace(old, new))
        if "= 3" in new:
            (repo / "backend/modules/ai/prompts/summarise_order/v3.md").write_text(PROMPT)
        done = run_checks(repo, "ai-gate")
        assert done.returncode == 1 and words in done.stdout, (new, done.stdout)


def test_a_record_reached_through_a_link_is_no_record(tmp_path, rendered):
    """The record of one job can't stand in for another's, and neither can a folder outside the repo."""
    repo = copy_of(rendered("full-high"), tmp_path)
    go_live(repo, record())
    evals = repo / "backend/modules/ai/evals"
    kept = tmp_path / "kept"
    (evals / "summarise_order").rename(kept)
    (evals / "summarise_order").symlink_to(kept, target_is_directory=True)
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and "summarise_order v2 is live with no eval record" in done.stdout, done.stdout
    (evals / "summarise_order").unlink()
    (evals / "summarise_order").mkdir()
    (evals / "summarise_order/v2.json").symlink_to(kept / "v2.json")
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and "summarise_order v2 is live with no eval record" in done.stdout, done.stdout


def test_a_backup_model_needs_its_own_record(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    go_live(repo, record(), settings=SETTINGS | {"backup": "model-b"})
    backup = repo / "backend/modules/ai/evals/summarise_order/v2.backup.json"
    backup.write_text(json.dumps(record()))
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 1 and "the eval ran at model 'model-a', but summarise_order is live at 'model-b'" in (
        done.stdout
    )
    backup.write_text(json.dumps(record(settings=SETTINGS | {"model": "model-b"})))
    done = run_checks(repo, "ai-gate")
    assert done.returncode == 0, done.stdout


# --- in installed repos (the sample tests) ---------------------------------------------------------------------------


@pytest.mark.sample
@pytest.mark.parametrize("test", ["r_tenant.py", "r_ai_gate.py"])
def test_planted_violation_is_caught(installed, test):
    """R-TENANT and R-AI are active at render; R-APPEND and R-NEVER-2 are pending until their models are
    written, so their planted tests run in test_the_database_guards_in_a_repo."""
    repo = installed("full-high")
    done = in_repo(repo, "uv", "run", "pytest", f"backend/tests/rules/planted/{test}", "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.mark.sample
def test_model_without_scoping_fails_the_leak_test_by_name(installed):
    repo = installed("full-high")
    models = repo / "backend/modules/orders/models.py"
    keep = models.read_text()
    test = "backend/tests/rules/test_tenant_leak.py::test_every_model_outside_accounts_and_core_is_scoped"
    try:
        done = in_repo(repo, "uv", "run", "pytest", test, "-q", "-p", "no:cacheprovider")
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
        models.write_text(
            keep + "\nfrom django.db import models\n\n\nclass Shelf(models.Model):\n    name = models.TextField()\n"
        )
        done = in_repo(repo, "uv", "run", "pytest", test, "-q", "-p", "no:cacheprovider")
        assert done.returncode == 1, done.stdout[-3000:] + done.stderr[-3000:]
        assert "R-TENANT broken in orders.Shelf: not scoped to an organisation" in done.stdout, done.stdout[-3000:]
        assert "Fix: subclass ScopedModel (from modules.core.api)" in done.stdout
        # A scoped model whose key to the shared users table has a name a query on users could join by.
        models.write_text(
            keep + "\nfrom django.conf import settings\nfrom django.db import models\n\n"
            "from modules.core.api import ScopedModel\n\n\nclass Shelf(ScopedModel):\n"
            "    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)\n"
        )
        test = "backend/tests/rules/test_tenant_leak.py::test_keys_to_shared_tables_are_hidden"
        done = in_repo(repo, "uv", "run", "pytest", test, "-q", "-p", "no:cacheprovider")
        assert done.returncode == 1, done.stdout[-3000:] + done.stderr[-3000:]
        assert "R-TENANT broken in orders.Shelf: `owner` links to accounts.User" in done.stdout, done.stdout[-3000:]
        assert 'Fix: give the key related_name="+"' in done.stdout
    finally:
        models.write_text(keep)


@pytest.mark.sample
def test_the_database_guards_in_a_repo(tmp_path, rendered):
    """make setup (its own Postgres); the core guards' own tests pass (the trigger refuses UPDATE,
    DELETE, bulk_update, a row saved again, raw SQL and TRUNCATE, and reversing its migration removes
    it; scoping refuses queries outside scoped(), unscoped() needs a reason). Then two append-only
    models with their migration: the rule tests and the four planted tests pass, and every check."""
    repo = copy_of(rendered("full-high"), tmp_path, "data-rules")
    try:
        make_setup(repo)
        core = ["backend/modules/core/tests/test_append_only.py", "backend/tests/test_scoping.py"]
        done = in_repo(repo, "uv", "run", "pytest", *core, "-v", "-p", "no:cacheprovider")
        assert done.returncode == 0 and "SKIPPED" not in done.stdout, done.stdout[-4000:] + done.stderr[-2000:]
        for name in (
            "test_trigger_blocks_update_delete_and_queryset_bulk_update",
            "test_trigger_blocks_the_less_usual_ways_to_write",
            "test_trigger_is_removed_on_migration_reverse",
            "test_unscoped_query_raises_with_the_fix_in_the_message",
            "test_unscoped_needs_a_reason",
            "test_rows_made_under_one_organisation_are_invisible_under_another",
            # The ways round the scope found in review: each was a leak, or a write to another organisation.
            "test_scoped_takes_an_organisation_not_a_user_or_an_id",
            "test_the_base_manager_is_scoped_too",
            "test_every_way_of_reading_sees_one_organisation",
            "test_a_shared_table_has_no_way_into_scoped_rows",
            "test_a_key_to_a_shared_table_must_be_hidden",
            "test_a_query_runs_only_in_the_scope_that_made_it",
            "test_a_row_cannot_be_overwritten_by_its_key",
            "test_a_row_cannot_be_deleted_by_its_key",
            "test_an_upsert_cannot_overwrite_another_organisations_row",
            "test_a_related_manager_cannot_take_or_give_another_organisations_row",
            "test_get_or_create_with_another_organisations_key_is_refused",
            "test_a_link_to_another_organisations_user_is_refused",
            "test_many_to_many_links_change_only_in_their_rows_scope",
            "test_another_thread_starts_outside_every_scope",
            "test_tasks_running_side_by_side_keep_their_own_scope",
            "test_a_request_starts_outside_every_scope",
            "test_a_request_made_inside_a_scope_does_not_inherit_it",
            "test_one_scope_inside_another",
        ):
            assert f"::{name} PASSED" in done.stdout, name

        (repo / "backend/modules/orders/models.py").write_text(MODELS)
        done = run(repo, "make", "new-migration", "MODULE=orders")
        assert done.returncode == 0, done.stdout + done.stderr
        [first] = (repo / "backend/modules/orders/migrations").glob("0001_*.py")
        lines = first.read_text().splitlines(keepends=True)
        last_import = max(n for n, line in enumerate(lines) if line.startswith(("import ", "from ")))
        lines.insert(last_import + 1, "\nfrom modules.core.api import AppendOnly\n")
        close = max(n for n, line in enumerate(lines) if line.rstrip() == "    ]")
        lines.insert(close, GUARDS)
        first.write_text("".join(lines))
        assert run(repo, "uv", "run", "ruff", "format", str(first)).returncode == 0
        activate(repo, "R-APPEND", "orders.Receipt")
        activate(repo, "R-NEVER-2", "orders.PackedOrder")
        done = in_repo(repo, "uv", "run", "python", "backend/manage.py", "migrate")
        assert done.returncode == 0, done.stdout + done.stderr

        # With the pack's own tests that delete shared rows (an organisation, a user): they must still pass
        # now that the product has scoped tables pointing to those rows.
        done = in_repo(
            repo,
            "uv",
            "run",
            "pytest",
            "backend/tests/rules",
            "backend/modules/ai/tests",
            "backend/modules/accounts/tests",
            "backend/tests/test_seed.py",
            # Activating a rule by hand edits owned files that .rekha/manifest.json records; the add-check
            # skill (plan 05) records them again. The registry test is the one that notices.
            "--ignore",
            "backend/tests/rules/test_registry.py",
            "-v",
            "-p",
            "no:cacheprovider",
        )
        assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
        # An app with no AI feature yet has no eval case to run: pytest shows that one test as skipped, by this name.
        skipped = [line for line in done.stdout.splitlines() if " SKIPPED" in line and "[NOTSET]" not in line]
        assert not skipped
        for planted in ("r_append.py", "r_never_2.py", "r_tenant.py", "r_ai_gate.py"):
            assert f"planted/{planted}::" in done.stdout, planted
        assert "test_each_named_table_has_its_append_only_triggers[R-NEVER-2-orders.PackedOrder] PASSED" in done.stdout
        for name in (
            "test_no_manager_reads_past_the_scope",
            "test_keys_to_shared_tables_are_hidden",
            "test_no_shared_table_links_into_an_organisations_rows",
            "test_an_organisation_with_people_cannot_be_deleted",
            "test_restore_brings_back_a_changed_or_removed_login",
        ):
            assert f"::{name} PASSED" in done.stdout, name
        done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "all")
        assert done.returncode == 0, done.stdout + done.stderr

        # Reversing the migration takes the triggers away.
        done = in_repo(
            repo, "uv", "run", "python", "backend/manage.py", "sqlmigrate", "orders", first.stem, "--backwards"
        )
        assert "DROP TRIGGER IF EXISTS rekha_append_only_row" in done.stdout, done.stdout + done.stderr
    finally:
        compose_down(repo)


# --- plan 08 T0: a rule's state lives in the profile; only a written target's instance runs ------------------------


def test_one_of_two_targets_activated_runs_only_that_instance(tmp_path):
    """B5 names two tables and only orders.Receipt is written: R-APPEND is active for it, and the check and the
    planted test skip orders.Refund, which still waits."""
    repo = render_variant(
        tmp_path, "two", lambda d: d["answers"].update(B5=["orders.Receipt", "orders.Refund"]), profile="full-high"
    )
    assert [i["table"] for i in instances(repo, "immutable-record") if i["rule"] == "R-APPEND"] == [
        "orders.Receipt",
        "orders.Refund",
    ]
    (repo / "backend/modules/orders/models.py").write_text(MODELS)
    (repo / "backend/modules/orders/migrations/0001_initial.py").write_text(MIGRATION)
    activate(repo, "R-APPEND", "orders.Receipt")
    rows = {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text())}
    assert (rows["R-APPEND"]["state"], rows["R-APPEND"]["waiting"]) == ("active", ["orders.Refund"])
    done = run_checks(repo, "immutable-record", "--rule", "R-APPEND")
    assert done.returncode == 0, done.stdout  # orders.Refund isn't a model yet, and isn't checked
    lib = load_checklib(repo)
    assert [i["table"] for i in lib.active_instances("immutable-record", repo, "R-APPEND")] == ["orders.Receipt"]
    done = pytest_in(repo, "backend/tests/rules/planted/r_append.py")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:]
    activate(repo, "R-APPEND", "orders.Refund")  # now both are checked, and the missing model is reported
    done = run_checks(repo, "immutable-record", "--rule", "R-APPEND")
    assert done.returncode == 1 and "orders.Refund isn't a model" in done.stdout, done.stdout


def test_a_scoped_data_never_waits_model_by_model(tmp_path):
    never = {
        "id": "R-NEVER-5",
        "text": "Never show one shop's receipts to another",
        "capability": "scoped-data",
        "params": {"models": ["orders.Receipt", "orders.Refund"]},
    }
    repo = render_variant(tmp_path, "models", lambda d: d["nevers"].append(never), profile="full-high")
    (repo / "backend/modules/orders/models.py").write_text(MODELS)
    activate(repo, "R-NEVER-5", "orders.Receipt")
    rows = {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text())}
    assert (rows["R-NEVER-5"]["state"], rows["R-NEVER-5"]["waiting"]) == ("active", ["orders.Refund"])
    [one] = load_checklib(repo).active_instances("scoped-data", repo, "R-NEVER-5")
    assert one["models"] == ["orders.Receipt"]
    assert run_checks(repo, "scoped-data", "--rule", "R-NEVER-5").returncode == 0


def test_an_instance_whose_rule_isnt_listed_still_runs(tmp_path):
    """As before plan 08 T0: only a pending or prose-only rule's instances are skipped. An instance added
    for a rule that rules.json doesn't list yet (a hand-added never) runs."""
    repo = render_variant(tmp_path, "unlisted", lambda d: None, profile="full-high")
    data = repo / "tools/checks/boundary.toml"
    data.write_text(
        data.read_text() + '\n[[instance]]\nrule = "R-NEVER-9"\nkind = "never"\nfrom = "reports"\nto = "payments"\n'
        'message = "`reports` imports `payments`"\nfix = "remove the import"\n'
    )
    [one] = load_checklib(repo).active_instances("boundary", repo, "R-NEVER-9")
    assert (one["from"], one["to"]) == ("reports", "payments")


def load_checklib(repo: Path):
    import importlib.util
    import sys

    sys.path.insert(0, str(repo / "tools/checks"))
    try:
        spec = importlib.util.spec_from_file_location(f"checklib_{repo.name}", repo / "tools/checks/checklib.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # its dataclasses look their module up while they are made
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(repo / "tools/checks"))
