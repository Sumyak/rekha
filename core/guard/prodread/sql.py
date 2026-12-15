"""The query gate: one plain SELECT, read from a .sql file (plan 09; moved unchanged from the old
prod_query.py by Task 1, R057). Nothing calls it while production reads are off; the production reader
(Task 3) will, on the requests the builder sends it.

- One plain SELECT (or WITH, VALUES, TABLE): no `;` between statements, no comments, no backslashes, no
  $-quoting, no word that writes or changes settings, no function with side effects or that reads the
  server's files, no table that holds password hashes.
- A refusal says why, with the fix. Standard library only.
"""

from __future__ import annotations

import re
from pathlib import Path

from guard.wrappers._common import refuse

MAX_QUERY = 20_000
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
FIX_QUERY = "write one plain SELECT that counts or lists ids and codes, in a .sql file, then run this again"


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
