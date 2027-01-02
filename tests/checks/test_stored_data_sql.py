"""Which SQL, and which migration script, can change what is stored (core/templates/tools/checks/sql_changes.py and
script_changes.py). The samples follow the shapes of real migrations of open-source apps."""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType

import pytest

import rekha


def _load(name: str) -> ModuleType:
    folder = rekha.ROOT / "core" / "templates" / "tools" / "checks"
    sys.path.insert(0, str(folder))
    try:
        spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(folder))
    return module


sql, script, alembic = _load("sql_changes"), _load("script_changes"), _load("alembic_changes")

LEAVES = [
    "SELECT setval('a', (SELECT max(id) FROM a))",
    'DO $$ BEGIN\n ALTER TABLE "a" ADD CONSTRAINT "f" FOREIGN KEY ("x") REFERENCES "b"("id");\n'
    "EXCEPTION\n WHEN duplicate_object THEN null;\nEND $$;",
    "-- migrate:up\nALTER TABLE a ADD COLUMN b int;\n-- migrate:down\nALTER TABLE a DROP COLUMN b;",
    "",
    "-- drop table a\n/* delete */ CREATE INDEX i ON a (b);",
    "ALTER TABLE \"a\" ADD COLUMN b text NOT NULL DEFAULT 'x; drop table y';",
    "ALTER TABLE ONLY public.a ADD CONSTRAINT x FOREIGN KEY (b, c) REFERENCES d (e, f) ON DELETE CASCADE,"
    " ALTER COLUMN b SET NOT NULL",
    'ALTER TABLE "a" ALTER COLUMN "b" SET DEFAULT now();--> statement-breakpoint\nALTER TABLE a RENAME COLUMN b TO c;',
    "ALTER TABLE a ALTER COLUMN b DROP NOT NULL;",
    "ALTER TABLE a ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE a DROP CONSTRAINT x; ALTER TABLE a ADD CONSTRAINT x CHECK (b > 0)",
    "CREATE TABLE a (x int); UPDATE a SET x = 1; DROP TABLE a",
    "CREATE FUNCTION f() RETURNS trigger AS $$ BEGIN DELETE FROM a; RETURN NEW; END $$ LANGUAGE plpgsql;",
    "DROP TRIGGER IF EXISTS t ON a; CREATE TRIGGER t BEFORE UPDATE ON a FOR EACH ROW EXECUTE FUNCTION f();",
    "INSERT INTO a SELECT * FROM b ON CONFLICT DO NOTHING",
    "ALTER TYPE mood ADD VALUE 'x'",
    "DROP INDEX CONCURRENTLY IF EXISTS i; DROP VIEW IF EXISTS v; CREATE VIEW v AS SELECT 1",
    "CREATE EXTENSION IF NOT EXISTS vector; BEGIN TRANSACTION; COMMIT;",
]
ASKS = [
    ("ALTER TABLE a DROP COLUMN b", 1),
    ("ALTER TABLE a DROP b", 1),
    ("ALTER TABLE a ADD b int, DROP c", 1),
    ('ALTER TABLE "a" ALTER COLUMN "b" SET DATA TYPE text;', 1),
    ("ALTER TABLE a ALTER b TYPE int USING b::int", 1),
    ("ALTER TABLE `a` MODIFY COLUMN b int", 1),
    ("ALTER TABLE a DROP CONSTRAINT x", 1),
    ("ALTER TABLE a DISABLE ROW LEVEL SECURITY", 1),
    ("DROP TRIGGER t ON a", 1),
    ("DROP TABLE a, b", 1),
    ("TRUNCATE a", 1),
    (r"SELECT 1 WHERE b LIKE 'x' ESCAPE '\'; DELETE FROM a", 1),
    ("CREATE PROCEDURE p() BEGIN CASE WHEN 1 THEN SELECT 1; END CASE; END;\nDELETE FROM a", 2),
    ("CREATE FUNCTION f(begin date) RETURNS int AS $$ SELECT 1 $$ LANGUAGE sql;\nDELETE FROM a", 2),
    ("CREATE PROCEDURE p() BEGIN SELECT 1;\nDELETE FROM a", 1),
    ("/*!50001 DROP TABLE a */", 1),
    ("/* a; DROP TABLE a", 1),
    ("CREATE TABLE old.a (x int);\nDROP TABLE a", 2),
    ("CREATE TABLE IF NOT EXISTS a (x int);\nDROP TABLE a", 2),
    ("CREATE TABLE a (x int);\nDROP TABLE a, b", 2),
    # the usual way round in SQLite: the old table goes, and a new one takes its name
    ("CREATE TABLE t (x int);\nINSERT INTO t SELECT x FROM a;\nDROP TABLE a;\nCREATE TABLE a (x int);", 3),
    ("CREATE TRIGGER t AFTER INSERT ON a BEGIN UPDATE b SET c = CASE WHEN 1 THEN 2 END; END;\nDROP TABLE q;", 2),
    ("\n\nUPDATE a SET b = 1", 3),
    ("WITH x AS (DELETE FROM a RETURNING *) SELECT 1", 1),
    ("CREATE TABLE z AS WITH x AS (DELETE FROM a RETURNING *) SELECT 1", 1),
    ("DO $$ BEGIN DELETE FROM a; END $$;", 1),
    ("INSERT INTO a VALUES (1) ON CONFLICT (b) DO UPDATE SET c = 1", 1),
    ("SELECT wipe('a', 1)", 1),
    ("DO $$ BEGIN\nIF a THEN\nUPDATE a SET b = 1;\nEND IF;\nEND $$", 1),
    ("SELECT a # b; DROP TABLE c", 1),
    ("'unclosed", 1),
]


@pytest.mark.parametrize("text", LEAVES)
def test_sql_that_leaves_what_is_stored_alone(text):
    assert sql.changes(text) == []


@pytest.mark.parametrize(("text", "line"), ASKS)
def test_sql_that_can_change_what_is_stored(text, line):
    assert sql.changes(text)[0][0] == line


SEQUELIZE = """module.exports = {{
  async up(queryInterface, Sequelize) {{
    await queryInterface.sequelize.transaction(async (transaction) => {{
      {up}
    }});
  }},

  async down(queryInterface) {{
    await queryInterface.removeColumn("notes", "pinned");
    await queryInterface.sequelize.query(`DELETE FROM notes`);
  }},
}};
"""


@pytest.mark.parametrize(
    "up",
    [
        'await queryInterface.addColumn("notes", "pinned", { type: Sequelize.BOOLEAN, onDelete: "SET NULL" });',
        'await queryInterface.sequelize.query(`CREATE INDEX "a" ON "b" ("c") WHERE "c" <> \'{}\';`);',
        "// dropTable('x')\n      await queryInterface.createTable('x', {});",
        "await queryInterface.createTable('x', { action: { type: Sequelize.ENUM('create', 'update', 'delete') } });",
        "await queryInterface.bulkInsert('permissions', [{ name: 'Delete users' }]);",
    ],
)
def test_a_script_is_read_on_its_way_up_only(up):
    assert script.changes(SEQUELIZE.format(up=up)) == []


@pytest.mark.parametrize(
    "up",
    [
        'await queryInterface.removeColumn("notes", "old");',
        'await queryInterface.changeColumn("notes", "old", {});',
        "await queryInterface.sequelize.query(`\nWITH rows AS (SELECT 1)\nUPDATE notes SET a = ${n}`);",
        "await queryInterface.sequelize.query(schema, { transaction });",
        "await queryInterface.sequelize.query(fs.readFileSync(path.join(dir, 'x.sql'), 'utf8'));",
        "await queryInterface.sequelize.query('SELECT wipe_users()');",
        "await queryInterface.sequelize.query('/* all */ CALL wipe()');",
        "await queryInterface.sequelize.query('ALTER TABLE ' + name + ' DROP COLUMN b');",
        "await knex('a').insert(r).onConflict('id').merge();",
        "await queryRunner.manager.softDelete(User, {});",
    ],
)
def test_a_script_that_can_change_what_is_stored(up):
    assert {line for line, _ in script.changes(SEQUELIZE.format(up=up))} == {4}


def test_other_ways_to_write_one():
    knex = "exports.up = (knex) => knex.schema.alterTable('a', (t) => { t.dropColumn('b'); });\n"
    knex_down = "exports.down = (knex) => knex.schema.alterTable('a', (t) => { t.dropColumn('b'); });\n"
    assert script.changes(knex)
    assert not script.changes("exports.up = (knex) => knex.schema.table('a', (t) => { t.text('b'); });\n" + knex_down)
    first = "exports.down = async (knex) => {\n  await knex.schema.createTable('a')\n}\n\n"
    assert script.changes(first + "exports.up = async (knex) => {\n  await knex.schema.dropTable('a')\n}\n")[0][0] == 6
    assert script.changes("export async function up(db) {\n  await sql`SELECT wipe()`.execute(db);\n}\n")
    typeorm = "class A1 { public async %s(queryRunner: QueryRunner): Promise<void> { await queryRunner.query(`%s`); } }"
    assert script.changes(typeorm % ("up", 'ALTER TABLE "a" DROP COLUMN "b"'))
    assert not script.changes(typeorm % ("down", 'ALTER TABLE "a" DROP COLUMN "b"'))
    assert script.changes("export const up = async function () {\n  db().mutate('UPDATE a SET b = 1');\n};")[0][0] == 2


def test_a_trigger_made_again_in_the_next_string_is_no_loss():
    drop, make = "await sql`DROP TRIGGER \"t\" ON \"a\";`.execute(db);", "await sql`CREATE TRIGGER \"t\" AFTER INSERT ON \"a\" EXECUTE FUNCTION f();`.execute(db);"  # fmt: skip  # noqa: E501
    up = "export async function up(db) {\n%s\n}\n"
    assert script.changes(up % f"{drop}\n{make}") == []
    assert [line for line, _ in script.changes(up % f"await sql`SELECT 1`;\n{drop}")] == [3]


@pytest.mark.parametrize(
    "call",
    ['db.runSql(readFileSync("up.sql"))', 'db.query(other); db.query("CREATE INDEX i ON a (b)")', "rows.clear()"],
)
def test_sql_that_a_script_takes_from_elsewhere_waits(call):
    assert script.changes("export async function up(db) { " + call + "; }")


def test_each_readers_own_example_waits():
    """The one a planted test adds (ask_gate.py): a reader that lets it pass lets everything pass."""
    assert sql.changes(sql.PLANTED) and script.changes(script.PLANTED)


ALEMBIC = (
    "import sqlalchemy as sa\nfrom alembic import op\n\n\n"
    "def upgrade():\n    {up}\n\n\ndef downgrade():\n    op.drop_table('a')\n"
)


@pytest.mark.parametrize(
    "up",
    [
        "pass",
        "op.add_column('a', sa.Column('b', sa.Text(), nullable=True))",
        "op.alter_column('a', 'b', existing_type=sa.Text(), nullable=False)",
        "op.drop_constraint('x', 'a'); op.create_foreign_key('x', 'a', 'b', ['c'], ['id'], ondelete='CASCADE')",
        "op.execute('CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\"')",
        "with op.batch_alter_table('a') as batch:\n        batch.add_column(sa.Column('b', sa.Text()))",
        "op.create_table('a', Column('id', UUID(as_uuid=True)), sa.Column('b', JSONB()))",
        "if 'b' not in [c['name'] for c in sa.inspect(op.get_bind()).get_columns('a')]:\n        op.add_column('a', b)",
        "sa.Enum('a', 'b', name='c').create(op.get_bind(), checkfirst=True)",
    ],
)
def test_an_alembic_migration_that_leaves_what_is_stored_alone(up):
    assert alembic.changes(ALEMBIC.format(up=up)) == []


@pytest.mark.parametrize(
    "up",
    [
        "op.drop_column('a', 'b')",
        "op.alter_column('a', 'b', type_=sa.String(255))",
        "op.drop_constraint('x', 'a')",
        'op.execute("UPDATE a SET b = 1")',
        "op.execute(sa.text(f'DELETE FROM {t}'))",
        "op.execute(statement)",
        "move_rows(op.get_bind())",
        "helpers.move_rows(op.get_bind())",
        "s = orm.Session(bind=op.get_bind())\n    s.query(User).filter(User.a == 1).update({'a': 2})",
        "s = Session(bind=op.get_bind())\n    for u in s.query(User):\n        u.email = None\n    s.commit()",
        "with op.batch_alter_table('a') as batch:\n        batch.drop_column('b')",
    ],
)
def test_an_alembic_migration_that_can_change_what_is_stored(up):
    assert alembic.changes(ALEMBIC.format(up=up))


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("DROP FUNCTION IF EXISTS block_delete() CASCADE", "each trigger that uses it"),
        ("ALTER TYPE order_state RENAME VALUE 'draft' TO 'paid'", "`ALTER TYPE`"),
        ("CREATE TRIGGER keep BEFORE DELETE ON b EXECUTE FUNCTION f(); DROP TRIGGER keep ON orders", "protection"),
        ("DROP POLICY p ON orders; CREATE POLICY p ON b USING (true)", "protection"),
        ("INSERT INTO b (x) SELECT merge_dupes()", "calls `merge_dupes`"),
        ("CREATE TABLE gone AS SELECT * FROM purge_old()", "calls `purge_old`"),
        ("DROP INDEX orders_email_uniq", "unique rule"),
        ("SET search_path TO a; CREATE TABLE t AS SELECT * FROM p.t; SET search_path TO p; DELETE FROM t", "DELETE"),
    ],
)
def test_a_loss_that_hides_behind_something_harmless(text, why):
    assert why in str(sql.changes(text))


@pytest.mark.parametrize(
    "text",
    [
        "DROP FUNCTION old_name()",
        "ALTER TYPE order_state RENAME TO state",
        "DROP TRIGGER keep ON public.orders; CREATE TRIGGER keep BEFORE DELETE ON public.orders EXECUTE FUNCTION f()",
        "DO $$ BEGIN DROP TRIGGER t ON a; CREATE TRIGGER t BEFORE DELETE ON a EXECUTE FUNCTION f(); END $$",
        "CREATE RULE r AS ON DELETE TO a DO INSTEAD NOTHING; DROP RULE r ON a",
        "INSERT INTO b (x, y) SELECT md5(a.x), gen_random_uuid() FROM a",
        "DROP INDEX orders_email_uniq; CREATE UNIQUE INDEX orders_email_uniq ON orders (lower(email))",
        "REVOKE ALL ON orders FROM app; SELECT pg_advisory_xact_lock(1)",
    ],
)
def test_what_only_looks_like_one(text):
    assert sql.changes(text) == []


def keeps(
    body: str, name: str = "keep", head: str = "CREATE OR REPLACE FUNCTION", returns: str = "RETURNS trigger"
) -> str:
    return f"{head} {name}() {returns} LANGUAGE plpgsql AS $$ BEGIN {body}; END $$;"


HOLDS, EMPTY = keeps("RAISE EXCEPTION 'no'"), keeps("RETURN OLD")
TRIGGER = "CREATE TRIGGER t BEFORE DELETE ON orders FOR EACH ROW EXECUTE FUNCTION keep();"
LITE = "CREATE TRIGGER t BEFORE DELETE ON orders BEGIN SELECT {}; END;"
DJANGO = "from django.db import migrations\n{}\nclass Migration(migrations.Migration):\n    operations = [{}]\n"


@pytest.mark.parametrize(
    ("earlier", "new"),
    [
        (HOLDS, EMPTY),
        (HOLDS, "DROP FUNCTION IF EXISTS keep();" + keeps("RETURN OLD", '"public"."keep"', "CREATE FUNCTION")),
        (HOLDS, f"DO $x$ BEGIN {EMPTY} END $x$;"),
        (HOLDS, EMPTY.replace("keep()", "/* why; */ keep() -- as before; but\n")),
        (f"exports.up = (k) => k.raw(`{HOLDS}`)", f"export async function up(k) {{ await k.raw(`{EMPTY}`) }}"),
        (HOLDS, 'const F = "keep";\nexport const up = (k) => k.raw(`' + EMPTY.replace("keep", "${F}") + "`)"),
        (
            HOLDS,
            'export const up = (k) => k.raw("' + EMPTY.replace("() ", "()\\n").replace("keep", '\\"keep\\"') + '")',
        ),
        (f'def upgrade():\n    op.execute("""{HOLDS}""")\n', f'def upgrade():\n    op.execute("""{EMPTY}""")\n'),
        (
            DJANGO.format("FN = 'keep'", 'RunSQL(f"""' + HOLDS.replace("keep", "{FN}") + '""")'),
            DJANGO.format("", repr(EMPTY)),
        ),
        (DJANGO.format("", '"CREATE FUNCTION "\n  "keep()' + HOLDS.split("keep()")[1] + '"'), EMPTY),
        (TRIGGER, TRIGGER.replace("keep", "other").replace("CREATE", "CREATE OR REPLACE", 1)),
        (TRIGGER, f"DROP TRIGGER t ON orders; {TRIGGER.replace('keep', 'other')}"),
        (TRIGGER, TRIGGER.replace("DELETE", "INSERT")),
        (LITE.format("RAISE(ABORT, 'no')"), "DROP TRIGGER t;" + LITE.format("1")),
    ],
)
def test_a_protection_made_anew_asks(earlier: str, new: str):
    """The name stays, and every row may be deleted from then on (a large live app's copy, 2 January 2027)."""
    assert "may protect less than before" in (sql.made_anew(new, [earlier]) or "")


@pytest.mark.parametrize(
    ("earlier", "new"),
    [
        (HOLDS, HOLDS.replace("BEGIN", "BEGIN\n ")),
        (TRIGGER, TRIGGER.replace("FUNCTION", "PROCEDURE")),
        (HOLDS, "-- CREATE FUNCTION keep() RETURNS trigger AS $$ x $$ stays\nALTER TABLE a ADD b int;"),
        (HOLDS, keeps("RETURN OLD", "crm.keep").replace("x", "y") + keeps("RETURN OLD", "other")),
        (TRIGGER, TRIGGER.replace("orders", "refunds").replace("keep", "other")),
        (HOLDS, f"export const up = (k) => k.raw(`SELECT 1`);\nexport const down = (k) => k.raw(`{EMPTY}`);"),
        (HOLDS, keeps("RETURN 1", returns="RETURNS int")),
    ],
)
def test_a_protection_that_stays_or_another_one_does_not_ask(earlier: str, new: str):
    assert sql.made_anew(new, [earlier.replace(" keep", " billing.keep") if "crm." in new else earlier]) is None
