"""Records that are never changed or deleted (R-APPEND): a Postgres trigger refuses it, whatever the
code does (the ORM, `QuerySet.update()`, `bulk_update`, raw SQL, a cascade, another program).

Add it in the model's own migration, after the table is made (`make new-migration` writes the file):

    from modules.core.api import AppendOnly

    operations = [
        migrations.CreateModel(name="Receipt", fields=[...]),
        AppendOnly("orders.Receipt"),
    ]

A correction is a new row that points to the one it corrects. The trigger refuses UPDATE, DELETE and
TRUNCATE; only the test database may empty the table (the tests' settings turn `rekha.truncate_ok`
on, and the trigger allows it only in a database whose name starts with `test`). Reversing the
migration removes the trigger.

What the trigger can't refuse: the database role that owns the table may drop or disable the trigger,
replace its function, or change the table under it (`ALTER TABLE ... TYPE ... USING`), and the app
connects as that role. The immutable-record check reads the code and the migrations for each of
those, and the rule test reads the database's catalog, so a migration that takes the guard away fails
`make verify`. Where the database is hosted, run the app as a second role that owns nothing and has
INSERT and SELECT on these tables only: then the database refuses that too.
"""

from typing import Any

from django.db.migrations.operations.base import Operation

FUNCTION = "rekha_append_only"
ROW_TRIGGER = "rekha_append_only_row"
TRUNCATE_TRIGGER = "rekha_append_only_truncate"

FUNCTION_SQL = f"""
CREATE OR REPLACE FUNCTION {FUNCTION}() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'TRUNCATE' AND current_setting('rekha.truncate_ok', true) = 'on'
            AND current_database() LIKE 'test%' THEN
        RETURN NULL;
    END IF;
    RAISE EXCEPTION USING MESSAGE = format(
        E'%s broken in table %s: %s refused; its rows are never changed or deleted.\\n'
        'Fix: record the change as a new row that points to this one. Why: docs/rules.md#%s',
        TG_ARGV[0], TG_TABLE_NAME, TG_OP, lower(TG_ARGV[0])
    );
END
$$;
"""


def install(schema_editor: Any, table: str, rule: str = "R-APPEND") -> None:
    """Put the append-only triggers on `table`. They fire in every session, replicas included."""
    quote = schema_editor.quote_name
    rule_text = rule.replace("'", "''")
    schema_editor.execute(FUNCTION_SQL, params=None)
    for name, when in ((ROW_TRIGGER, "BEFORE UPDATE OR DELETE"), (TRUNCATE_TRIGGER, "BEFORE TRUNCATE")):
        level = "FOR EACH ROW" if name == ROW_TRIGGER else "FOR EACH STATEMENT"
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {name} ON {quote(table)}", params=None)
        schema_editor.execute(
            f"CREATE TRIGGER {name} {when} ON {quote(table)} {level} EXECUTE FUNCTION {FUNCTION}('{rule_text}')",
            params=None,
        )
        schema_editor.execute(f"ALTER TABLE {quote(table)} ENABLE ALWAYS TRIGGER {name}", params=None)


def uninstall(schema_editor: Any, table: str) -> None:
    quote = schema_editor.quote_name
    for name in (ROW_TRIGGER, TRUNCATE_TRIGGER):
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {name} ON {quote(table)}", params=None)


class AppendOnly(Operation):
    """A migration step: the model's rows are never changed or deleted (see the module's docstring)."""

    reversible = True
    reduces_to_sql = True

    def __init__(self, model_label: str, rule: str = "R-APPEND"):
        if model_label.count(".") != 1:
            raise ValueError(
                f"{model_label!r} isn't a model label. Fix: write it as module.Model, like orders.Receipt."
            )
        self.model_label = model_label
        self.rule = rule

    def deconstruct(self) -> tuple[str, list[Any], dict[str, Any]]:
        kwargs: dict[str, Any] = {"model_label": self.model_label}
        if self.rule != "R-APPEND":
            kwargs["rule"] = self.rule
        return self.__class__.__name__, [], kwargs

    def state_forwards(self, app_label: str, state: Any) -> None:
        pass  # the tables don't change shape

    def _table(self, state: Any) -> str:
        return state.apps.get_model(self.model_label)._meta.db_table

    def database_forwards(self, app_label: str, schema_editor: Any, from_state: Any, to_state: Any) -> None:
        install(schema_editor, self._table(to_state), self.rule)

    def database_backwards(self, app_label: str, schema_editor: Any, from_state: Any, to_state: Any) -> None:
        uninstall(schema_editor, self._table(from_state))

    def describe(self) -> str:
        return f"Refuse changes and deletes on {self.model_label} ({self.rule})"

    @property
    def migration_name_fragment(self) -> str:
        return f"append_only_{self.model_label.split('.')[1].lower()}"
