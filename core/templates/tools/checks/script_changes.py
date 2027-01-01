"""Can a migration written in JavaScript or TypeScript change or delete data that is already stored? The same question
sql_changes.py answers for SQL, for the migrations of Sequelize, Knex, TypeORM and Umzug.

    changes(text) -> [(line, why)]    empty when what it does on the way up leaves what is stored alone

The text is read, never run. Only the way up counts (`down` takes back what `up` made). It names the calls that change
or delete, the SQL in its strings, and SQL it takes from elsewhere. What a script works out while it runs can't be seen
here. Written by Rekha; standard library only.
"""

from __future__ import annotations

import re

import sql_changes  # pyright: ignore[reportMissingImports]  # beside this file

PLANTED = 'export async function up(db) {\n  await db.dropTable("planted");\n}\n'  # a planted test adds it

TOKEN = re.compile(
    r"(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))"
    r"|(?P<text>'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`)",
    re.DOTALL,
)
# `up` and `down` as a method, a property, an export or a function.
WAY = re.compile(
    r"(?m)(?:^|[\s,{.;])(?:(?:async|public|static|const|let|var|function|export|override)\s+)*"
    r"(up|down)\s*(?:[:=]|\([^)]*\)\s*(?::\s*[\w<>\[\]. ]+)?\s*\{)"
)
SQL = re.compile(
    r"\s*(?:--[^\n]*\n\s*)*(?:UPDATE|DELETE|INSERT|ALTER|DROP|CREATE|TRUNCATE|WITH|DO|MERGE|REPLACE)\b", re.I
)
CHANGES = {
    "changes a column": ("changeColumn", "alter", "alterColumn", "changeColumns"),
    "deletes a column": ("removeColumn", "dropColumn", "dropColumns", "dropTimestamps"),
    "deletes a table": ("dropTable", "dropTableIfExists", "dropAllTables", "dropSchema", "clearTable", "clearDatabase"),
    "changes or deletes rows": ("bulkUpdate", "bulkDelete", "update", "updateMany", "upsert", "del", "delete",
                                "deleteMany", "truncate", "destroy", "remove", "clear", "increment", "decrement",
                                "save"),
    "takes away a protection": ("removeConstraint", "dropForeign", "dropUnique", "dropPrimary", "dropChecks",
                                "dropForeignKey", "dropUniqueConstraint", "dropCheckConstraint", "dropPrimaryKey"),
}  # fmt: skip
CALL = re.compile(r"\.\s*(\w+)\s*(?:<[^<>()]*>)?\s*\(")
WHY = {name: why for why, names in CHANGES.items() for name in names}
# A call that runs SQL: when its SQL isn't written out in the call itself, nobody can tell what it does.
RUNS = re.compile(r"\.\s*(?:query|raw|exec|execQuery|execute|executeSql|run|mutate|runSql)\s*(?:<[^<>()]*>)?\s*\(")


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def _end(text: str, at: int, block: bool) -> int:
    """Where the block that holds `at` closes; for an expression, its end (`;`, `,` or the closing bracket)."""
    depth = 0
    for i in range(at, len(text)):
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            depth -= 1
            if depth < 0:
                return i
        elif not block and depth == 0 and text[i] in ";,":
            return i
    return len(text)


def changes(text: str) -> list[tuple[int, str]]:
    strings = [m for m in TOKEN.finditer(text) if m.lastgroup == "text"]
    bare = TOKEN.sub(lambda m: _blank(m.group()), text)  # the code alone, every character at its place
    for m in reversed([m for m in WAY.finditer(bare) if m.group(1) == "down"]):
        end = _end(bare, m.end(), block=bare[m.end() - 1] == "{")
        bare = bare[: m.start()] + _blank(bare[m.start() : end]) + bare[end:]
        strings = [s for s in strings if not m.start() <= s.start() < end]
    found: dict[tuple[int, str], None] = {}

    def add(at: int, why: str) -> None:
        found[(text.count("\n", 0, at) + 1, why)] = None

    for call in CALL.finditer(bare):
        if call.group(1) in WHY:
            add(call.start(1), f"`{call.group(1)}` {WHY[call.group(1)]}")
    spoken = [s for s in strings if SQL.match(s.group()[1:])]
    # All of its SQL in one piece, so that a trigger dropped in one string and made again in the next is seen as such.
    pieces, starts = "", []
    for s in spoken:
        starts.append((pieces.count("\n") + 1, s.start()))
        pieces += re.sub(r"\$\{[^{}]*\}", "x", s.group()[1:-1]) + "\n;\n"
    for line, why in sql_changes.changes(pieces):
        add(next(at for first, at in reversed(starts) if first <= line), why)
    for call in RUNS.finditer(bare):
        told = [s for s in spoken if call.end() <= s.start() < _end(bare, call.end(), block=True)]
        if not told:
            add(call.start(), "it runs SQL that isn't written out in this file, so nobody can tell what it does")
    return sorted(found)
