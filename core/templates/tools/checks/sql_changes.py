"""Which statements of a SQL migration can change or delete data that is already stored? Those wait for the owner's yes
(docs/facts.md, "Ask first"); adding a table, a column, an index or a protection needs no question.

    changes(text) -> [(line, why)]    empty when the file leaves what is stored alone

The text is read, never run. A statement passes only when it is known to leave stored values as they are; everything
else is named, one this can't read too. Postgres, SQLite and MySQL spellings. Written by Rekha; standard library only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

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
    r"|SET|RESET|SHOW|USE|ANALYZE|VACUUM|REINDEX|COMMENT ON|GRANT|REVOKE|LOCK"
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
# The way down, in a tool that keeps both ways in one file: goose, sql-migrate, dbmate, Rambler and node-pg-migrate.
WAY = r"^--[ \t]*(?:\+goose|\+migrate|migrate:|rambler)[ \t]*"
DOWN = re.compile(rf"(?:{WAY}down\b|^-- Down Migration\b).*?(?={WAY}up\b|^-- Up Migration\b|\Z)", re.I | re.M | re.S)
# A SELECT reads, unless a function it calls does more: these are known to change no row.
READS = frozenset(
    "ABS ALL ANY ARRAY_AGG AS AVG CAST COALESCE CONCAT COUNT CURRVAL DATE_TRUNC EXISTS EXTRACT FILTER FORMAT FROM "
    "GREATEST IN JSON_AGG JSON_BUILD_OBJECT JSONB_AGG JSONB_BUILD_OBJECT LEAST LENGTH LOWER MAX MIN NEXTVAL NOT NOW "
    "NULLIF ON OR AND OVER PG_GET_SERIAL_SEQUENCE ROUND ROW_NUMBER SELECT SET_CONFIG SETVAL STRING_AGG SUBSTRING SUM "
    "TO_CHAR TRIM UPPER USING VALUES WHEN WHERE THEN ELSE "
    "ARRAY ARRAY_TO_STRING BTRIM CEIL CHAR_LENGTH CONCAT_WS CURRENT_SETTING DATE DECODE DENSE_RANK DIGEST ENCODE EVERY "
    "FIRST_VALUE FLOOR GEN_RANDOM_UUID GENERATE_SERIES HAVING IFNULL INITCAP JSON_OBJECT JSONB_SET JSONB_TYPEOF "
    "JSONB_ARRAY_ELEMENTS JSONB_OBJECT_AGG LAG LAST_VALUE LEAD LEFT LPAD LTRIM MAKE_DATE MAKE_INTERVAL MD5 MOD NUMERIC "
    "PARTITION POSITION POWER RANK REGEXP_REPLACE REPEAT REPLACE REVERSE RIGHT RPAD RTRIM SIGN SOME SPLIT_PART STRPOS "
    "SUBSTR TO_DATE TO_JSONB TO_NUMBER TO_TIMESTAMP TO_TSVECTOR TRANSLATE TRUNC UNNEST UUID UUID_GENERATE_V4 VARCHAR "
    "PG_ADVISORY_LOCK PG_ADVISORY_XACT_LOCK "
    "APP_APPEND_ONLY".split()  # Rekha's own, where a pack's first migration makes it: a table's rows then never change
)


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


def _remade(statement: list[Token]) -> tuple[str, str, str] | None:
    """(`TRIGGER` or the like, its name, its table) for a statement that makes or drops one: two tables may each have
    one of the same name. MySQL drops a trigger without naming the table, which is then empty."""
    words = [t[1] for t in statement]
    for at, word in enumerate(words[1:7], 1):
        if word in ("TRIGGER", "POLICY", "RULE"):
            at += 1
            while at < len(words) and words[at] in ("IF", "NOT", "EXISTS"):
                at += 1
            if at >= len(words):
                return None
            on = "TO" if word == "RULE" and words[0] == "CREATE" else "ON"
            table = next((n for n in range(at + 1, len(words)) if words[n] == on), len(words)) + 1
            return word, _plain_name(statement[at]), _name_at(statement, table)[0]
    return None


def _made_again(statement: list[Token], remade: Remade) -> bool:
    wanted = _remade(statement)
    return bool(wanted) and any(r and r[:2] == wanted[:2] and wanted[2] in ("", r[2]) for r in remade)


# --- a protection made again ------------------------------------------------------------------------------------------
# A migration in any language, as text: what its strings hold is SQL, and only the names and the bodies are looked for.

SEAM = re.compile(r"""(["'`])\s*\+?\s*[fFrRbB]{0,2}\1""")
GIVEN = re.compile(r"""\b(\w+)\s*(?::[^=\n"']+)?=\s*["'`]([\w.]+)["'`]""")
WAY_DOWN = re.compile(r"\bdef downgrade\b|\bexports\.down\b|\b(?:function|const|async)\s+down\b|\bdown\s*[(:]")
WAY_UP = re.compile(r"\bdef upgrade\b|\bexports\.up\b|\b(?:function|const|async)\s+up\b|\bup\s*[(:]")
FUNCTION = re.compile(
    r"\bCREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+([\w.\"{}$]+)\s*\([^;$]{0,300}?\bRETURNS\s+(?:pg_catalog\.)?TRIGGER\b"
    r"(?:[^;$]{0,200}?\$(\w*)\$(.*?)\$\2\$|([^;]{0,2000}))",
    re.I | re.S,
)
TRIGGER = re.compile(
    r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:CONSTRAINT\s+|TEMP(?:ORARY)?\s+)?TRIGGER\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    r"([\w.\"`]+)\s([^;]{0,300}?\bON\s+([\w.\"`]+)[^;`]{0,1000}?(?:\bBEGIN\b.{0,4000}?\bEND\b|(?=[;`]|\"\"\"|\"\s*[,)]|\Z)))",
    re.I | re.S,
)


def _as_sql(text: str) -> str:
    """A file's text, near enough to SQL to find a trigger in it: no comment, no way back down, no seam between two
    strings, and the names that it gives a text put in their place."""
    if (down := WAY_DOWN.search(text)) and (up := WAY_UP.search(text)):
        text = text[: down.start()] if up.start() < down.start() else text[up.start() :]
    text = DOWN.sub("", text).replace("\\n", "\n").replace('\\"', '"')
    text = re.sub(r"/\*.*?\*/|--[^\n]*", " ", text, flags=re.S)
    named = dict(GIVEN.findall(text))
    text = re.sub(r"\$?\{(\w+)\}", lambda m: named.get(m[1], m[0]), text)
    return SEAM.sub("", text)


def _bare(name: str) -> tuple[str, str]:
    """(its schema, or nothing; its name)"""
    schema, _, last = re.sub(r"[\"`]", "", name).lower().rpartition(".")
    return "" if schema == "public" else schema, last


def _protections(text: str) -> list[tuple[str, tuple[str, str], str, str]]:
    """What a migration makes that can keep a row from being changed: (`function` or `trigger`, its name, its table,
    what it does)."""
    if "trigger" not in text.lower():
        return []
    sql = _as_sql(text)
    found = [("function", _bare(m[1]), "", m[3] or m[4] or "") for m in FUNCTION.finditer(sql)]
    found += [("trigger", _bare(m[1]), _bare(m[3])[1], m[2]) for m in TRIGGER.finditer(sql)]
    plain = str.maketrans("", "", "\"`'")
    does = [re.sub(r"\bexecute procedure\b", "execute function", " ".join(f[3].lower().split())) for f in found]
    return [(kind, name, on, what.translate(plain)) for (kind, name, on, _), what in zip(found, does, strict=True)]


def made_anew(text: str, earlier: Iterable[str], steps: Iterable[str] = ()) -> str | None:
    """Why this waits when it makes a trigger, or a trigger's function, that a migration before it made, and makes it
    do something else: the name stays, and what it refuses may be less. `text`: the whole file, in any language.
    `steps`: files with the app's own migration steps, which make a trigger under a name that nobody can read there."""
    mine = _protections(text)
    if not mine:
        return None
    steps = list(steps)
    by_steps = [one for other in steps for one in _protections(other)]
    there = [*by_steps, *(one for other in earlier for one in _protections(other))]
    for kind, (schema, name), on, what in mine:
        for its_kind, (its_schema, its_name), its_on, its_what in there:
            same = (kind, name, on) == (its_kind, its_name, its_on) and (
                schema == its_schema or not (schema and its_schema)
            )
            if same and what != its_what:
                which = "a trigger's function" if kind == "function" else "the trigger"
                return f"it makes {which} `{name}` do something else, which may protect less than before"
    return _replaced(text, {one[1][1] for one in by_steps}, _filled_in(steps), {one[1:3] for one in there})


GAP = re.compile(r"\$?\{[^{}]*\}|%s|%\(\w+\)s")
NAMED = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?TRIGGER\s+[\"`]?((?:[\w.]|\$?\{[^{}]*\}|%s|%\(\w+\)s)*)", re.I)


def _filled_in(steps: Iterable[str]) -> list[re.Pattern[str]]:
    """What the names of the triggers look like that a step makes for the table it is given: `{table}_keep`."""
    names = {m[1].rpartition(".")[2] for text in steps for m in NAMED.finditer(_as_sql(text))}
    return [
        re.compile(r"\w+".join(map(re.escape, GAP.split(n))) or ".*", re.I) for n in names if not n or GAP.search(n)
    ]


RUNS = re.compile(r"\bEXECUTE\s+(?:FUNCTION|PROCEDURE)\s+([\w.\"`]+)", re.I)


def _replaced(
    text: str, by_steps: set[str], filled_in: list[re.Pattern[str]], there: set[tuple[tuple[str, str], str]]
) -> str | None:
    """A trigger that was there before and is made again, when nobody can read what it did."""
    sql = _as_sql(text)
    for m in TRIGGER.finditer(sql):
        name, on = _bare(m[1]), _bare(m[3])[1]
        if any(name[1] == n[1] and on == t for n, t in there):
            continue  # compared above
        gone = re.search(rf"\bDROP\s+TRIGGER\s+(IF\s+EXISTS\s+)?[\"`]?{re.escape(name[1])}\b", sql[: m.start()], re.I)
        again = gone or re.match(r"CREATE\s+OR\s+REPLACE", m[0], re.I)
        runs = RUNS.search(m[2])
        a_steps = runs and _bare(runs[1])[1] in by_steps or any(p.fullmatch(name[1]) for p in filled_in)
        if (gone and not gone[1]) or (again and a_steps):
            return (
                f"it makes the trigger `{name[1]}` again, and what it did before can't be read, so it may protect less"
            )
    return None


Remade = set[tuple[str, str, str] | None]


def changes(text: str, one_way: bool = False) -> list[tuple[int, str]]:
    """`one_way`: all of the text runs, as SQL in a script does, where a tool's `-- migrate:down` is only a comment."""
    if not one_way:
        text = DOWN.sub(lambda m: re.sub(r"[^\n]", "", m.group()), text)
    if unsure := _unreadable(text):
        return [unsure]
    statements, ended = _statements(tokens(text))
    if not ended:
        return [(statements[-1][0][2], "Rekha can't tell where this routine ends, so what follows could be anything")]
    protected: set[str] = set()  # tables it gives a protection
    remade: Remade = set()  # triggers, policies and unique indexes it makes
    elsewhere = False  # a name may mean another schema's table further down
    for s in statements:
        plain = _plain(s)
        protected |= _given(s)
        if plain.startswith("CREATE"):
            remade.add(_remade(s) or _unique(s))
        elsewhere |= bool(re.match(r"SET (?:LOCAL |SESSION )?SEARCH_PATH\b", plain))
    found = []
    made: set[str] = set()  # tables made further up in this file: nothing was stored in them before
    for s in statements:
        plain = _plain(s)
        if why := _why(s, plain, made, protected, remade):
            found.append((s[0][2], why))
        elif not elsewhere and TABLE.match(plain) and " IF NOT " not in plain:
            made.add(_table(s[[t[1] for t in s].index("TABLE") - 1 :])[0])
    return found


def _unique(s: list[Token]) -> tuple[str, str, str] | None:
    return ("UNIQUE", "", "") if [t[1] for t in s[:3]] == ["CREATE", "UNIQUE", "INDEX"] else None


TABLE = re.compile(r"CREATE (?:GLOBAL |LOCAL )?(?:TEMP |TEMPORARY |UNLOGGED )?TABLE\b")


def _why(s: list[Token], plain: str, made: set[str], protected: set[str], remade: Remade) -> str | None:
    first = plain.split()[0] if plain.startswith("UPDATE") else " ".join(plain.split()[:2])
    if plain.startswith("ALTER TABLE"):
        table, rest = _table(s)
        return None if table in made else _why_altered(table, _parts(s[rest:]), protected)
    if re.match(r"DROP (?:TRIGGER|POLICY|RULE)\b", plain):
        return None if _made_again(s, remade) else f"`{first}` takes away a protection and puts none in its place"
    if re.match(r"DROP (?:FUNCTION|PROCEDURE|AGGREGATE|OPERATOR)\b.* CASCADE$", plain):
        return f"`{first}` with `CASCADE` also takes away each trigger that uses it"
    if plain.startswith("DROP INDEX") and ("UNIQUE", "", "") not in remade:
        if named := next((t[1] for t in s[2:] if re.search(r"uniq|_uq|uq_|_key\W*$", t[1], re.I)), None):
            return f"`DROP INDEX` of `{named.strip(chr(34) + '`[]').lower()}` seems to take away a unique rule"
    if plain.startswith("ALTER TYPE"):
        kept = re.search(r"ADD VALUE|RENAME (?!VALUE)|OWNER TO|SET SCHEMA", plain)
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
        return _why_called(s, "`INSERT`")
    if plain.startswith("DO $$"):
        return _why_body(s[1], made, protected, remade)
    if plain.startswith("SELECT") and not {"INTO", "DELETE", "UPDATE", "INSERT"} & {t[1] for t in s}:
        return _why_called(s, "`SELECT`")
    if (TABLE.match(plain) or plain.startswith("CREATE MATERIALIZED")) and " AS SELECT " in plain:
        return _why_called(s, f"`{first}`")
    return None if LEAVES_DATA.match(plain) else f"`{first}` can change or delete stored data"


def _why_called(s: list[Token], first: str) -> str | None:
    """What a query calls, from its SELECT on: a function of the app's own can do anything."""
    start = next((n for n, t in enumerate(s) if t[1] == "SELECT"), len(s))
    called = [a[1] for a, b in zip(s[start:], s[start + 1 :], strict=False) if b[1] == "(" and a[0] in ("word", "name")]
    unknown = next((name for name in called if name not in READS), None)
    return f"{first} calls `{unknown.lower()}`, and nobody can tell from here what that does" if unknown else None


def _why_body(body: Token, made: set[str], protected: set[str], remade: Remade) -> str | None:
    """What a `DO $$ ... $$` runs, statement by statement, behind its BEGIN, IF ... THEN and EXCEPTION WHEN ... THEN."""
    inner = tokens(re.sub(r"\A\$\w*\$|\$\w*\$\Z", "", body[1]))
    if inner and inner[0][1] == "DECLARE":
        return "`DO` runs code that nobody can tell from here"
    for s in _statements(inner)[0]:
        begun = next((n for n, t in enumerate(s) if t[1] == "CREATE"), 0)
        remade = remade | {_remade(s[begun:])} if s[begun][1] == "CREATE" else remade
    for s in _statements(inner)[0]:
        while s and s[0][1] in ("BEGIN", "EXCEPTION", "ELSE", "WHEN", "IF", "ELSIF"):
            then = next((n for n, t in enumerate(s) if t[1] == "THEN"), len(s) - 1)
            s = s[then + 1 :] if s[0][1] in ("WHEN", "IF", "ELSIF") else s[1:]
        if not s or s[0][1] in ("END", "NULL", "RAISE"):
            continue
        why = _why(s, _plain(s), made, protected | _given(s), remade)
        if why:
            return f"`DO`: {why}"
    return None


def _given(s: list[Token]) -> set[str]:
    """The table this statement gives a protection."""
    if not _plain(s).startswith("ALTER TABLE"):
        return set()
    table, rest = _table(s)
    return {table} if any(ADDS_PROTECTION.match(_plain(p)) for p in _parts(s[rest:])) else set()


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
