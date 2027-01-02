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
# A string that is SQL wherever it stands: a whole statement's beginning, and not a word such as `'delete'`.
SQL = re.compile(
    r"\s*(?:(?:--[^\n]*\n|/\*.*?\*/)\s*)*(?:UPDATE\s+\S+\s+SET|DELETE\s+FROM|(?:INSERT|MERGE|REPLACE)\s+INTO|TRUNCATE\s"
    r"|(?:ALTER|DROP|CREATE(?:\s+OR\s+REPLACE)?)\s+(?:TABLE|TYPE|SCHEMA|INDEX|VIEW|MATERIALIZED|FUNCTION|PROCEDURE|TRIGGER"
    r"|POLICY|RULE|SEQUENCE|UNIQUE|EXTENSION|COLUMN|CONSTRAINT|DATABASE|DOMAIN)\b|WITH\s+\S+.*?\bAS\b|DO\s+\$|CALL\s)",
    re.I | re.S,
)
CHANGES = {
    "changes a column": ("changeColumn", "alter", "alterColumn", "changeColumns"),
    "deletes a column": ("removeColumn", "dropColumn", "dropColumns", "dropTimestamps"),
    "deletes a table": ("dropTable", "dropTableIfExists", "dropAllTables", "dropSchema", "clearTable", "clearDatabase"),
    "changes or deletes rows": ("bulkUpdate", "bulkDelete", "update", "updateMany", "upsert", "del", "delete",
                                "deleteMany", "truncate", "destroy", "increment", "decrement", "save", "merge",
                                "remove", "softDelete", "softRemove", "clear"),
    "takes away a protection": ("removeConstraint", "dropForeign", "dropUnique", "dropPrimary", "dropChecks",
                                "dropForeignKey", "dropUniqueConstraint", "dropCheckConstraint", "dropPrimaryKey"),
}  # fmt: skip
CALL = re.compile(r"\.\s*(\w+)\s*(?:<[^<>()]*>)?\s*\(")
WHY = {name: why for why, names in CHANGES.items() for name in names}
# A call that runs SQL: when none of it is written out in the file, nobody can tell what it does.
RUNS = re.compile(r"\.\s*(?:query|raw|exec|execQuery|execute|executeSql|run|mutate|runSql)\s*(?:<[^<>()]*>)?\s*\(")


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


NEXT = re.compile(r"\n\s*(?:exports|module|export|const|let|var|function|async|class)\b")


def _end(text: str, at: int, block: bool) -> int:
    """Where the block that holds `at` closes; for an expression, its end (`;`, `,`, the closing bracket, the end of a
    function's body, or a line that begins the next thing)."""
    depth = 0
    for i in range(at, len(text)):
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            depth -= 1
            if depth < 0:
                return i
            if not block and depth == 0 and text[i] == "}" and re.search(r"=>|\bfunction\b", text[at:i]):
                return i + 1
        elif not block and depth == 0 and (text[i] in ";," or (text[i] == "\n" and NEXT.match(text, i))):
            return i
    return len(text)


def _written(text: str, given: str) -> bool:
    """Whether what a call runs is a name that this file gives a string, or takes from a list of them."""
    name = re.match(r"\s*(\w+)\s*(?:,|\Z)", given)
    return bool(name) and bool(
        re.search(rf"\b(?:const|let|var)\s+{name[1]}\s*(?::[^=\n]+)?(?:=\s*[\"'`\[]|\bof\b)", text)
    )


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
    spoken = {
        s.start(): s.group()[1:-1]
        for s in strings
        if SQL.match(s.group()[1:]) or re.search(r"\bsql(?:<[^<>]*>)?\Z", bare[max(0, s.start() - 80) : s.start()])
    }
    for call in RUNS.finditer(bare):
        end = _end(bare, call.end(), block=False)
        told = [s for s in strings if call.end() <= s.start() < end]
        first = told and not bare[call.end() : told[0].start()].strip()
        if first:  # its parts put together, with an `x` for what stands between them
            for s in told:
                spoken.pop(s.start(), None)
            spoken[told[0].start()] = " x ".join(s.group()[1:-1] for s in told)
        elif text[: call.start()].rstrip().endswith("`"):  # `sql`...`.execute(db)`: what it runs stands before it
            continue
        elif not any(s.start() in spoken for s in told) and not (spoken and _written(text, bare[call.end() : end])):
            add(call.start(), "it runs SQL that isn't written out in this file, so nobody can tell what it does")
    if reads := re.search(r"\breadFile(?:Sync)?\s*\(", bare):
        add(reads.start(), "it runs what another file says, so nobody can tell from this one what it does")
    # All of its SQL in one piece, so that a trigger dropped in one string and made again in the next is seen as such.
    pieces, starts = "", []
    for at, said in sorted(spoken.items()):
        starts.append((pieces.count("\n") + 1, at))
        pieces += re.sub(r"\$\{[^{}]*\}", "x", said) + "\n;\n"
    for line, why in sql_changes.changes(pieces, one_way=True):
        add(next(at for first, at in reversed(starts) if first <= line), why)
    return sorted(found)
