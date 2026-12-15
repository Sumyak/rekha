#!/usr/bin/env python3
"""One read-only production query (Low and Medium only, SQ17; the production reader role, section 07):

    python tools/guard/wrappers/prod_query.py --file <query.sql> --decision NNNN

The database address comes from the PROD_READONLY_DATABASE_URL environment variable (a read-only
role's postgres:// URL, set by the owner; never a file in the repo). It is handed to psql as PG*
variables, so it never appears in a command line, the output or the log.

- One plain SELECT (or WITH, VALUES, TABLE): no `;` between statements, no comments, no word that
  writes or changes settings, no function with side effects.
- Read-only transaction (default_transaction_read_only=on), 5 s statement timeout, 100 rows at most.
- It prints only numbers, booleans, dates, UUIDs and values matching ^[A-Z0-9_-]{1,32}$ (ids, counts
  and codes); anything else shows as <hidden>. An error is shown with its quoted values hidden.
- The log records the file and a hash of the query, never its text (it can quote data).

At High it refuses: agents get no production access there. Every use is logged (section 07).
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))

from guard.wrappers._common import Parser, Runner, Use, call, config, refuse, require_decision, script_names  # noqa: E402

URL_ENV = "PROD_READONLY_DATABASE_URL"
ROWS = 100
STATEMENT_TIMEOUT_MS = 5000
TIMEOUT_S = 20
MAX_QUERY = 20_000
HIDDEN = "<hidden>"
URL = re.compile(
    r"postgres(?:ql)?://(?:(?P<user>[^:@/?#]*)(?::(?P<password>[^@/?#]*))?@)?"
    r"(?P<host>[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::(?P<port>[0-9]{1,5}))?"
    r"/(?P<db>[^?#/]+)(?:\?(?P<query>[^#]*))?"
)
STARTS = {"select", "with", "values", "table"}
WRITES = re.compile(
    r"\b(insert|update|delete|merge|truncate|drop|alter|create|grant|revoke|copy|call|do|set|reset|lock|"
    r"vacuum|analyze|refresh|comment|security|listen|notify|unlisten|prepare|execute|deallocate|discard|"
    r"load|import|cluster|reindex|begin|commit|rollback|savepoint|release|start|abort|checkpoint|into)\b",
    re.IGNORECASE,
)
SIDE_EFFECTS = re.compile(
    r"\b(set_config|nextval|setval|lo_\w+|dblink\w*|txid_current\w*|"
    # functions that run the SQL text they are given, or read the server's files and settings
    r"query_to_xml\w*|table_to_xml\w*|schema_to_xml\w*|database_to_xml\w*|cursor_to_xml\w*|xpath_table|ts_stat|"
    r"inet_server_\w+|inet_client_\w+|current_setting)\s*\(",
    re.IGNORECASE,
)
# Every pg_* function is refused except these read-only size and type helpers: pg_read_file, pg_ls_dir,
# pg_terminate_backend, pg_advisory_lock, pg_sleep, pg_create_restore_point, pg_logical_* and the rest write,
# read the server's disk, or change its state.
LOCKING = re.compile(r"\bfor\s+(?:no\s+key\s+)?(?:key\s+)?(?:update|share)\b", re.IGNORECASE)
PG_FUNCTION = re.compile(r"\b(pg_\w+)\s*\(", re.IGNORECASE)
PG_SAFE = frozenset(
    {
        "pg_typeof",
        "pg_size_pretty",
        "pg_database_size",
        "pg_table_size",
        "pg_relation_size",
        "pg_total_relation_size",
        "pg_indexes_size",
        "pg_column_size",
        "pg_is_in_recovery",
    }
)
# tables and views that hold password hashes or the server's own files
PG_SECRETS = re.compile(
    r"\b(pg_authid|pg_shadow|pg_user_mappings?|pg_file_settings|pg_hba_file_rules|pg_ident_file_mappings|"
    r"pg_replication_origin\w*|pg_subscription|pg_stat_ssl|pg_stat_gssapi)\b",
    re.IGNORECASE,
)
SHOWN = (
    re.compile(r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?"),  # numbers
    re.compile(r"t|f|true|false"),  # booleans
    re.compile(  # dates and times
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
        r"(?:[ T][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}(?::?[0-9]{2})?)?)?"
    ),
    re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"),  # UUIDs
    re.compile(r"[A-Z0-9_-]{1,32}"),  # codes
)
COLUMN = re.compile(r"[A-Za-z0-9_ ?.-]{1,63}")
FIX_QUERY = "write one plain SELECT that counts or lists ids and codes, in a .sql file, then run this again"

PARSER = Parser("prod_query.py", "Run one read-only production query; prints only ids, counts and codes.")
PARSER.add_argument("--file", required=True, help="a .sql file holding one SELECT")
PARSER.add_argument("--decision", required=True, help="the owner's grant for production reads")


def shown(value: str) -> str:
    if value == "" or any(p.fullmatch(value) for p in SHOWN):
        return value
    return HIDDEN


def _unquote(text: str) -> str:
    raw = re.sub(rb"%([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), text.encode("utf-8"))
    return raw.decode("utf-8", errors="strict")


def psql_env(env: Mapping[str, str], url: str) -> dict[str, str]:
    """The environment psql runs with: the address as PG* variables (never on the command line), a
    read-only transaction and the statement timeout. Inherited PG* variables are dropped."""
    m = URL.fullmatch(url.strip())
    if m is None:
        refuse(
            f"{URL_ENV} isn't a postgres:// URL with a host and a database",
            f"set {URL_ENV} to the read-only role's URL",
        )
    try:
        parts = {k: _unquote(v) for k, v in m.groupdict().items() if v is not None}
    except UnicodeDecodeError:
        refuse(f"{URL_ENV} has an unreadable %-escape", f"set {URL_ENV} to the read-only role's URL")
    out = {k: v for k, v in env.items() if not k.startswith("PG") and k != URL_ENV}
    out.update(
        {
            "PGHOST": parts["host"].strip("[]"),
            "PGDATABASE": parts["db"],
            "PGCONNECT_TIMEOUT": "5",
            "PGAPPNAME": "rekha-prod-query",
            "PGOPTIONS": (
                f"-c default_transaction_read_only=on -c statement_timeout={STATEMENT_TIMEOUT_MS} "
                "-c idle_in_transaction_session_timeout=10000"
            ),
        }
    )
    for key, var in (("port", "PGPORT"), ("user", "PGUSER"), ("password", "PGPASSWORD")):
        if parts.get(key):
            out[var] = parts[key]
    for pair in parts.get("query", "").split("&"):
        name, _, value = pair.partition("=")
        if name == "sslmode" and re.fullmatch(r"[a-z-]{1,20}", value):
            out["PGSSLMODE"] = value
    return out


def read_query(root: Path, raw: str) -> str:
    path = Path(raw) if Path(raw).is_absolute() else root / raw
    if path.suffix != ".sql" or path.is_symlink() or not path.is_file():
        refuse(f"{raw} isn't a .sql file", FIX_QUERY)
    try:
        text = path.read_text(encoding="utf-8")[: MAX_QUERY + 1]
    except (OSError, UnicodeDecodeError) as e:
        refuse(f"{raw} can't be read ({type(e).__name__})", FIX_QUERY)
    text = text.strip().rstrip(";").strip()
    if not text or len(text) > MAX_QUERY:
        refuse(f"{raw} holds no query, or one over {MAX_QUERY:,} characters", FIX_QUERY)
    bare = re.sub(r"'(?:[^']|'')*'", "''", text)  # string literals out of the way
    if re.search(r"\bU&\s*\"", bare, re.IGNORECASE):
        refuse("the query writes a name with a unicode escape, which hides what it does", FIX_QUERY)
    # a quoted name is read as the name it holds (`"pg_read_file"(...)` is pg_read_file)
    bare = re.sub(r'"((?:[^"]|"")*)"', lambda m: " " + m.group(1).replace('""', '"') + " ", bare)
    if ";" in bare:
        refuse("the file holds more than one statement", FIX_QUERY)
    if "--" in bare or "/*" in bare or "\\" in text or "$" in bare:
        refuse("the query has comments, backslashes or $-quoting, which hide what it does", FIX_QUERY)
    first = re.match(r"\(*\s*([A-Za-z]+)", bare)
    if first is None or first.group(1).lower() not in STARTS:
        refuse("the query isn't a SELECT", FIX_QUERY)
    if LOCKING.search(bare):
        refuse("the query locks rows (FOR UPDATE or FOR SHARE), which can block the app", FIX_QUERY)
    for pattern, what in ((WRITES, "word"), (SIDE_EFFECTS, "function"), (PG_SECRETS, "table")):
        found = pattern.search(bare)
        if found:
            refuse(f"the query uses the {what} `{found.group(1)}`, which writes or has side effects", FIX_QUERY)
    for found in PG_FUNCTION.finditer(bare):
        if found.group(1).lower() not in PG_SAFE:
            refuse(f"the query calls `{found.group(1)}`, which isn't a read-only size or type helper", FIX_QUERY)
    return text


def safe_error(stderr: str) -> str:
    """psql's error and hint lines, with every quoted value and key=value detail hidden."""
    lines = []
    for line in stderr.splitlines():
        if line.startswith("psql:") and "connect" in line:
            # "connection to server at "host" (10.0.0.5), port 5432 failed: …" names the database's address
            lines.append("psql: couldn't connect to the production database (the address is hidden)")
        elif line.startswith(("ERROR:", "HINT:", "FATAL:", "psql:")):
            line = re.sub(r'"[^"]*"', f'"{HIDDEN}"', line)
            line = re.sub(r"'[^']*'", f"'{HIDDEN}'", line)
            line = re.sub(r"\([^)]*\)=\([^)]*\)", HIDDEN, line)
            lines.append(line.strip()[:300])
    return " / ".join(lines[:4]) or "no message"


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    run: Runner = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> int:
    env = os.environ if env is None else env
    with Use("prod_query", argv, root, env=env) as use:
        args = PARSER.parse_args(use.argv)
        use.decision_id = args.decision
        if config(use.root).level == "high":
            refuse(
                "this repo is at High, where agents get no production access",
                "ask the owner to run the query, or to record a decision that lowers the level",
            )
        require_decision(use.root, args.decision, script_names("prod_query"))
        query = read_query(use.root, args.file)
        use.logged_args = [*use.argv, "query-sha256:" + hashlib.sha256(query.encode()).hexdigest()[:16]]
        url = env.get(URL_ENV)
        if not url:
            refuse(
                f"{URL_ENV} isn't set, so there's no read-only production address",
                f"ask the owner to set {URL_ENV} in the environment (a read-only role's URL; never in a file here)",
            )
        sql = f"SELECT * FROM (\n{query}\n) AS rekha_query LIMIT {ROWS + 1}"
        cmd = ["psql", "--no-psqlrc", "--csv", "--quiet", "--set", "ON_ERROR_STOP=1", "--command", sql]
        done = call(run, cmd, cwd=use.root, timeout=TIMEOUT_S, env=psql_env(env, url))
        if done.returncode != 0:
            refuse(f"the query failed: {safe_error(done.stderr or '')}", FIX_QUERY)

        rows = list(csv.reader(io.StringIO(done.stdout or "")))
        if not rows:
            refuse("psql returned nothing", "check the query, then run this again")
        header = [name if COLUMN.fullmatch(name) else HIDDEN for name in rows[0]]
        print(" | ".join(header))
        for row in rows[1 : ROWS + 1]:
            print(" | ".join(shown(cell) for cell in row))
        count = len(rows) - 1
        if count > ROWS:
            print(f"(more than {ROWS} rows; only the first {ROWS} are shown. Count or filter in the query instead.)")
        else:
            print(f"({count} row{'s' if count != 1 else ''})")
        use.result = "rows"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
