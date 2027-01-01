"""Which statements of a SQL migration can change or delete data that is already stored? Those wait for the owner's yes
(docs/facts.md, "Ask first"); adding a table, a column, an index or a protection needs no question.

    changes(text) -> [(line, why)]    empty when the file leaves what is stored alone

The text is read, never run. A statement passes only when it is known to leave stored values as they are; everything
else is named, one this can't read too. Postgres, SQLite and MySQL spellings. Written by Rekha; standard library only.
"""

from __future__ import annotations

import re

PLANTED = "DELETE FROM planted;\n"  # the migration that a planted test adds (ask_gate.py)

# One token: a comment, a string, a quoted name, a dollar-quoted body, a word, or a single character.
TOKEN = re.compile(
    r"(?P<skip>\s+|--[^\n]*|(?<![^\n])\#[^\n]*|/\*.*?(?:\*/|\Z))"
    r"|(?P<body>\$(?P<tag>\w*)\$.*?(?:\$(?P=tag)\$|\Z))"
    r"|(?P<string>[eE]'(?:[^'\\]|''|\\.)*(?:'|\Z)|[nNbBxX]?'(?:[^']|'')*(?:'|\Z))"
    r'|(?P<name>"(?:[^"]|"")*(?:"|\Z)|`[^`]*(?:`|\Z)|\[[^\]\n]*\])'
    r"|(?P<word>\w+)"
    r"|(?P<other>.)",
    re.DOTALL,
)
Token = tuple[str, str, int]  # its kind, its text (a word in capitals), its line

# Statements that leave every stored row as it is, by their first words.
LEAVES_DATA = re.compile(
    r"(?:BEGIN|START TRANSACTION|COMMIT|END|SAVEPOINT|RELEASE|ROLLBACK"
    r"|SET|RESET|SHOW|USE|ANALYZE|VACUUM|REINDEX|COMMENT ON|GRANT|LOCK"
    r"|PRAGMA (?!WRITABLE_SCHEMA)"
    r"|CREATE(?! OR REPLACE TABLE)|REFRESH MATERIALIZED VIEW"
    r"|DROP (?:INDEX|VIEW|MATERIALIZED VIEW|FUNCTION|PROCEDURE|AGGREGATE|OPERATOR|STATISTICS)"
    r"|ALTER (?:INDEX|VIEW|MATERIALIZED VIEW|FUNCTION|PROCEDURE|SEQUENCE|EXTENSION|DEFAULT PRIVILEGES|ROLE|USER))\b"
)
# What one part of an ALTER TABLE may do. A protection that goes is looked at apart.
ALTER_LEAVES_DATA = re.compile(
    r"(?:ADD|VALIDATE CONSTRAINT|RENAME|ENABLE|FORCE ROW LEVEL SECURITY|OWNER TO|SET SCHEMA|ATTACH PARTITION"
    r"|DROP (?:INDEX|KEY)|ALTER INDEX|CLUSTER ON|REPLICA IDENTITY|SET \(|RESET \("
    r"|(?:ALTER (?:COLUMN )?NAME|ALTER COLUMN \w+|ALTER \w+) (?:SET DEFAULT|DROP DEFAULT|SET NOT NULL|DROP NOT NULL"
    r"|SET STATISTICS|SET STORAGE|SET COMPRESSION|ADD GENERATED|SET GENERATED|DROP IDENTITY|RESTART))(?:\b|(?<=\())"
)
PROTECTION = re.compile(
    r"(DROP (?:CONSTRAINT|CHECK|FOREIGN KEY|PRIMARY KEY)|DISABLE (?:TRIGGER|ROW|RULE)|NO FORCE ROW)\b"
)
ADDS_PROTECTION = re.compile(r"ADD (?:CONSTRAINT|CHECK|FOREIGN|PRIMARY|UNIQUE)\b")


def tokens(text: str) -> list[Token]:
    out: list[Token] = []
    line = 1
    for m in TOKEN.finditer(text):
        kind, raw = m.lastgroup or "other", m.group()
        if kind == "tag":
            kind = "body"
        if kind != "skip":
            out.append((kind, raw.upper() if kind == "word" else raw, line))
        line += raw.count("\n")
    return out


def _unreadable(text: str) -> tuple[int, str] | None:
    """What makes it unsure where a string, a comment or a statement ends: then what follows could be anything."""
    for m in TOKEN.finditer(text):
        kind, raw = m.lastgroup, m.group()
        why = None
        if raw.startswith("/*!"):
            why = "a comment that MySQL runs"
        elif raw.startswith("/*") and not (raw.endswith("*/") and len(raw) > 3):
            why = "a comment that never ends"
        elif kind == "string" and raw[0] not in "eE" and "\\'" in raw:
            why = "a backslash before a quote, which databases read in two ways,"
        elif kind in ("string", "name") and raw != "[" and (len(raw.lstrip("eEnNbBxX")) < 2 or raw[-1] not in "'\"`]"):
            why = "a quote that never ends"
        elif kind in ("tag", "body") and (len(raw) < 4 or not raw.endswith(f"${m['tag']}$")):
            why = "a body that never ends"
        if why:
            return text.count("\n", 0, m.start()) + 1, f"{why} can hide what changes stored data"
    return None


def _statements(found: list[Token]) -> tuple[list[list[Token]], bool]:
    """The statements between semicolons, and whether the last one ended. A routine's `BEGIN ... END` in the open
    (SQLite, MySQL) stays in one piece."""
    out: list[list[Token]] = [[]]
    depth = 0
    for at, token in enumerate(found):
        kind, text, _ = token
        routine = bool(out[-1]) and out[-1][0][1] == "CREATE" and any(t[1] in ROUTINES for t in out[-1][1:6])
        if routine and kind == "word":
            after = found[at + 1][1] if at + 1 < len(found) else ";"
            before = found[at - 1][1] if at else ""
            if text in ("BEGIN", "CASE"):
                depth += before not in ("END", "(", ",")  # `END CASE`, and a parameter of that name
            elif text == "END" and after not in ("IF", "LOOP", "WHILE", "REPEAT"):
                depth = max(0, depth - 1)
        if text == ";" and kind == "other" and depth == 0:
            out.append([])
        else:
            out[-1].append(token)
    return [s for s in out if s], depth == 0


ROUTINES = {"TRIGGER", "FUNCTION", "PROCEDURE"}


def _plain(statement: list[Token]) -> str:
    """The statement in capitals with single spaces, each quoted name as NAME and each string as ''."""
    return " ".join({"name": "NAME", "string": "''", "body": "$$"}.get(kind, text) for kind, text, _ in statement)


def _parts(statement: list[Token]) -> list[list[Token]]:
    """The parts of an ALTER TABLE between its commas, brackets kept whole."""
    out: list[list[Token]] = [[]]
    depth = 0
    for token in statement:
        depth += {"(": 1, ")": -1}.get(token[1], 0) if token[0] == "other" else 0
        if token[:2] == ("other", ",") and depth == 0:
            out.append([])
        else:
            out[-1].append(token)
    return [p for p in out if p]


def _table(statement: list[Token]) -> tuple[str, int]:
    """The table an ALTER TABLE names, as written without quotes, and where the rest starts."""
    at = 2
    while at < len(statement) and statement[at][1] in ("IF", "EXISTS", "ONLY"):
        at += 1
    return _name_at(statement, at)


def _name_at(statement: list[Token], at: int) -> tuple[str, int]:
    """The name that starts there, with its schema, and where the rest starts."""
    name = _plain_name(statement[at]) if at < len(statement) else ""
    at += 1
    while at + 1 < len(statement) and statement[at][:2] == ("other", "."):
        name += "." + _plain_name(statement[at + 1])
        at += 2
    return name, at


def _plain_name(token: Token) -> str:
    return token[1].strip('"`[]').lower()


def _remade(statement: list[Token]) -> tuple[str, str] | None:
    """(`TRIGGER` or the like, its name) for a statement that makes or drops one."""
    words = [t[1] for t in statement]
    for at, word in enumerate(words[1:7], 1):
        if word in ("TRIGGER", "POLICY", "RULE"):
            at += 1
            while at < len(words) and words[at] in ("IF", "NOT", "EXISTS"):
                at += 1
            return (word, _plain_name(statement[at])) if at < len(words) else None
    return None


def changes(text: str) -> list[tuple[int, str]]:
    if unsure := _unreadable(text):
        return [unsure]
    statements, ended = _statements(tokens(text))
    if not ended:
        return [(statements[-1][0][2], "Rekha can't tell where this routine ends, so what follows could be anything")]
    protected: set[str] = set()  # tables it gives a protection
    remade: set[tuple[str, str] | None] = set()  # triggers and policies it makes
    for s in statements:
        plain = _plain(s)
        if plain.startswith("ALTER TABLE"):
            table, rest = _table(s)
            if any(ADDS_PROTECTION.match(_plain(p)) for p in _parts(s[rest:])):
                protected.add(table)
        elif plain.startswith("CREATE"):
            remade.add(_remade(s))
    found = []
    made: set[str] = set()  # tables made further up in this file: nothing was stored in them before
    for s in statements:
        plain = _plain(s)
        if why := _why(s, plain, made, protected, remade):
            found.append((s[0][2], why))
        elif TABLE.match(plain) and " IF NOT " not in plain:
            made.add(_table(s[[t[1] for t in s].index("TABLE") - 1 :])[0])
    return found


TABLE = re.compile(r"CREATE (?:GLOBAL |LOCAL )?(?:TEMP |TEMPORARY |UNLOGGED )?TABLE\b")


def _why(
    s: list[Token], plain: str, made: set[str], protected: set[str], remade: set[tuple[str, str] | None]
) -> str | None:
    first = plain.split()[0] if plain.startswith("UPDATE") else " ".join(plain.split()[:2])
    if plain.startswith("ALTER TABLE"):
        table, rest = _table(s)
        return None if table in made else _why_altered(table, _parts(s[rest:]), protected)
    if re.match(r"DROP (?:TRIGGER|POLICY|RULE)\b", plain):
        return None if _remade(s) in remade else f"`{first}` takes away a protection and puts none in its place"
    if plain.startswith("ALTER TYPE"):
        kept = re.search(r"ADD VALUE|RENAME|OWNER TO|SET SCHEMA", plain)
        return None if kept else "`ALTER TYPE` can change stored data"
    if target := re.match(r"(?:UPDATE|DELETE FROM|MERGE INTO|REPLACE INTO|DROP TABLE(?: IF EXISTS)?)(?= )", plain):
        at = len(target.group().split())
        alone = " , " not in plain or not plain.startswith("DROP")
        if alone and at < len(s) and _name_at(s, at)[0] in made:
            return None
    routine = any(t[1] in ROUTINES for t in s[:6])
    if not routine and re.search(r"[(] (?:DELETE FROM|UPDATE|INSERT INTO|MERGE INTO) ", plain):
        return f"`{first}` holds a statement that can change or delete stored data"
    if plain.startswith("INSERT INTO"):
        if re.search(r"\bON (?:CONFLICT\b.* DO UPDATE|DUPLICATE KEY UPDATE)\b", plain):
            return "`INSERT` that updates the rows already there can change stored data"
        return None
    return None if LEAVES_DATA.match(plain) else f"`{first}` can change or delete stored data"


VERBS = {"DROP", "ALTER", "COLUMN", "SET", "TYPE", "DATA", "MODIFY", "CHANGE", "CONVERT", "DETACH", "PARTITION"}


def _why_altered(table: str, parts: list[list[Token]], protected: set[str]) -> str | None:
    for part in parts:
        said = _plain(part)
        if gone := PROTECTION.match(said):
            if table not in protected or not said.startswith("DROP"):
                return f"`{gone.group()}` takes away a protection and puts none in its place"
        elif not ALTER_LEAVES_DATA.match(said):
            what = " ".join(t[1] if t[1] in VERBS else _plain_name(t) for t in part[:3])
            return f"`ALTER TABLE {table} {what}` can change or delete stored data"
    return None
