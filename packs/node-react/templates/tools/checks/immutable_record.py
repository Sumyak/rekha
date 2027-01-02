"""The immutable-record check: named records are never changed or deleted (section 05: R-APPEND and the owner's "never
change or delete a record" rules).

The guard is the database's: `select app_append_only('receipts');` in a migration puts triggers on the table that refuse
UPDATE, DELETE and TRUNCATE, whatever the code does (backend/tests/database.test.ts proves that they do). This says so
earlier, in the code and the migrations:
- the table is there, and a migration gives it its triggers;
- nothing switches a trigger off: DISABLE, DROP or ALTER TRIGGER, `session_replication_role`, or another
  `app_append_only` or `app_refuse_change`;
- no query changes its rows: `.update(receipts)`, `.delete(receipts)`, `.onConflictDoUpdate(...)` on an insert into it;
- no raw SQL or migration does, or changes the table under its triggers (a column dropped, retyped or renamed);
- none of its own links would: `onDelete: "cascade"`, "set null" or "set default" on one of its columns.
Adding a column, an index or a constraint is fine, and so is a new row. SQL built at run time isn't seen here; the
triggers stop it.

The [[instance]] in tools/checks/immutable_record.toml: `table` (module.Model, as the owner's rule names it:
`orders.Receipt` is the table `receipts` of orders), `message`, `fix`. Written by Rekha; standard library only, plus the
repo's own TypeScript."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import checklib
import tsfacts
from report import Violation

sys.path.append(str(Path(__file__).resolve().parents[1]))
import context_stack  # noqa: E402 (tools/context_stack.py)

CAPABILITY = "immutable-record"
MODULES, MIGRATIONS = tsfacts.MODULES, f"{tsfacts.BACKEND}/migrations"
LABEL = re.compile(r"([a-z][a-z0-9_]*)\.([A-Z][A-Za-z0-9]*)")
START = re.compile(r"(?i)create function (?:app_append_only|app_refuse_change)\b")  # the migration that makes the guard
SWITCH_OFF = re.compile(
    r"(?i)\b(?:(?:disable|enable(?:\s+(?:replica|always))?|drop|alter)\s+trigger|session_replication_role"
    r"|(?:drop|alter|replace)\s+function\s+(?:if\s+exists\s+)?(?:app_append_only|app_refuse_change))\b"
)
CASCADE = re.compile(r"\bon(?:Delete|Update):\s*[\"'](cascade|set null|set default)[\"']")


def validate(instance: dict[str, Any]) -> None:
    if not isinstance(instance.get("table"), str) or not LABEL.fullmatch(instance["table"]):
        raise checklib.DataError(
            f"{checklib.data_path(CAPABILITY)}: {instance['rule']}: `table` names it as module.Model. "
            'Fix: table = "orders.Receipt".'
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [f"{MODULES}/{instance['table'].split('.')[0]}/**"]


def find(root: Path, label: str) -> tuple[str, int, str, str, str] | None:
    """(file, line, its name in the code, its name in the database, its code) of the table `label`, or None."""
    module = label.partition(".")[0]
    where = context_stack.model_at(label, root)
    for name, (rel, line, value) in context_stack.tables(root, module).items():
        if where == (rel, line) and value["args"] and "text" in value["args"][0]:
            const = name.partition(".")[2]
            text = tsfacts.read(root, [rel])[rel]["defines"][const]["text"]
            return rel, line, const, value["args"][0]["text"], text
    return None


def raw_sql(table: str, names: list[str]) -> re.Pattern[str]:
    """SQL that changes or deletes the table's rows, or the table under its triggers."""
    written = [re.escape(table), *(rf"\$\{{\s*{re.escape(name)}\s*\}}" for name in names)]
    target = rf"(?:\"?public\"?\.)?\"?(?:{'|'.join(written)})(?![\w$])\"?"
    verbs = (
        r"update(?:\s+only)?|delete\s+from(?:\s+only)?|truncate(?:\s+table)?(?:\s+only)?|merge\s+into"
        r"|drop\s+table(?:\s+if\s+exists)?|inherits\s*\(|partition\s+of"
        r"|create\s+(?:or\s+replace\s+)?rule\s+\S+\s+as\s+on\s+\w+\s+to"
    )
    alters = (
        rf"alter\s+table(?:\s+if\s+exists)?(?:\s+only)?\s+{target}[^;]*?"
        r"\b(?:drop\s+column|rename|type|set\s+schema|no\s+force|disable)\b"
    )
    upsert = rf"insert\s+into\s+{target}[^;]*?on\s+conflict[^;]*?do\s+update"
    return re.compile(rf"(?is)\b(?:(?:{verbs})\s*{target}|{alters}|{upsert})")


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _names(facts: tsfacts.Facts) -> set[str]:
    return {here for each in facts["imports"] for _, here in each["names"]} | {b["name"] for b in facts["binds"]}


def queries(root: Path, rel: str, facts: tsfacts.Facts, table: tuple[str, str]) -> list[tuple[int, str]]:
    """(line, what) for each query in `rel` that changes or deletes the table's rows."""
    out = []

    def is_it(name: str | None) -> bool:
        return name is not None and tsfacts.table_of(root, rel, facts, name) == table

    for call in facts["calls"]:
        first = call["args"][0] if call["args"] else {}
        if call["method"] in ("update", "delete") and is_it(first.get("name") or first.get("path")):
            out.append((call["line"], f"`.{call['method']}({first.get('name') or first.get('path')})`"))
        elif call["method"] == "onConflictDoUpdate":
            into = re.search(r"\.insert\(([\w$.]+)\)", call["callee"])
            if into and is_it(into[1]):
                out.append((call["line"], "`.onConflictDoUpdate(...)`"))
    return out


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """The table and its migrations are read on every run; the code only in `files` (all, by default)."""
    every = checklib.all_files(root)
    migrations = [f for f in every if f.startswith(f"{MIGRATIONS}/") and f.endswith(".sql")]
    given = set(every if files is None else files)
    code = tsfacts.read(root, [f for f in tsfacts.code(root) if f in given])
    found: list[Violation] = []
    for instance in instances:
        validate(instance)
        label = instance["table"]

        def broken(path: str, line: int | None, what: str, fix: str | None = None, at: dict = instance) -> None:
            found.append(Violation(at["rule"], path, line, f"{at['message']}: {what}", fix or at["fix"]))

        table = find(root, label)
        if table is None:
            broken(
                checklib.data_path(CAPABILITY),
                None,
                f"{label} isn't a table in {MODULES}/{label.split('.')[0]}, so nothing guards it",
                "name the table as it is now (it may have been renamed), or take the rule out with a decision",
            )
            continue
        home, line, const, in_sql, text = table
        for m in CASCADE.finditer(text):
            broken(
                home,
                line + _line(text, m.start()) - 1,
                f"`{m[0]}` would change or delete {label} rows when the row it points to goes",
                "leave `onDelete` off (the row it points to then can't be deleted while this one exists)",
            )
        guard = re.compile(rf"(?i)\bapp_append_only\(\s*'(?:public\.)?\"?{re.escape(in_sql)}\"?'")
        texts = {rel: (root / rel).read_text(encoding="utf-8", errors="replace") for rel in migrations}
        if not any(guard.search(re.sub(r"--[^\n]*", "", each)) for each in texts.values()):
            broken(
                home,
                line,
                f"no migration calls app_append_only('{in_sql}'), so its rows can be changed",
                f"add `select app_append_only('{in_sql}');` to the migration that makes the table, or to a new one "
                "(`make new-migration`)",
            )
        texts |= {rel: (root / rel).read_text(encoding="utf-8", errors="replace") for rel in code}
        for rel, source in texts.items():
            facts = code.get(rel, tsfacts.NOTHING)
            names = [n for n in _names(facts) | {const} if tsfacts.table_of(root, rel, facts, n) == (home, const)]
            if not START.search(source):
                for m in SWITCH_OFF.finditer(source):
                    broken(rel, _line(source, m.start()), f"`{m[0]}` can switch the append-only triggers off")
            for m in raw_sql(in_sql, names).finditer(source):
                broken(
                    rel,
                    _line(source, m.start()),
                    f"SQL changes or deletes {label} rows, or the table under its triggers",
                )
            for at, what in queries(root, rel, facts, (home, const)):
                broken(rel, at, f"{what} changes or deletes {label} rows")
    return found


def unwritten(rule_id: str, target: str, root: Path = checklib.ROOT) -> str | None:
    """Why `make rule-activate` can't switch `rule_id` on for `target` yet: the table isn't written."""
    if checklib.model_at(target, root) is None:
        return f"{target} isn't a table in {MODULES}/{target.split('.')[0]} yet"
    return None


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """An update, a delete, an upsert, raw SQL in the code and in a migration, and the triggers switched off."""
    validate(instance)
    table = find(root, instance["table"])
    if table is None:
        raise checklib.DataError(f"{instance['rule']}: {instance['table']} isn't a table yet. Fix: write it first.")
    home, _, const, in_sql, _ = table
    module, tag = tsfacts.module_of(home), f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    at = f"{MODULES}/{module}/{tag}"
    head = (
        'import type { Db } from "#modules/core/api.ts";\n'
        + f'import {{ {const} }} from "#{home.removeprefix("backend/")}";\n\n'
    )
    sql = 'import { sql } from "drizzle-orm";\n' + head
    return {
        f"{at}_update.ts": f"{head}export const planted = (db: Db) => db.update({const}).set({{}});\n",
        f"{at}_delete.ts": f"{head}const rows = {const};\n\nexport const planted = (db: Db) => db.delete(rows);\n",
        f"{at}_upsert.ts": f"{head}export const planted = (db: Db) =>\n  db.insert({const}).values([])"
        f".onConflictDoUpdate({{ target: {const}.id, set: {{}} }});\n",
        f"{at}_sql.ts": f"{sql}export const planted = (db: Db) => db.execute(sql`delete from ${{{const}}}`);\n",
        f"{at}_off.ts": f"{sql}export const planted = (db: Db) =>\n  db.execute(sql`alter table {in_sql} disable trigger all`);\n",  # noqa: E501
        f"{MIGRATIONS}/9999{tag}.sql": f'ALTER TABLE "{in_sql}" DROP COLUMN "id";\n',
    }  # fmt: skip
