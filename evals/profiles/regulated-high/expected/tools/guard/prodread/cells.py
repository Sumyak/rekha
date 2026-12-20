"""Which cells are shown, errors with their data hidden, and the row cap (plan 09; moved unchanged from the
old prod_query.py by Task 1, R057). Nothing calls them while production reads are off; the production
reader (Task 3) will, on what psql returns.

- A cell is shown only when it is a number, true or false, a date or time, a UUID, or a code matching
  ^[A-Z0-9_-]{1,32}$ (ids, counts and codes); anything else shows as <hidden>.
- An error keeps psql's error and hint lines, with every quoted value and key=value detail hidden, and a
  failed connection never names the address.
- At most ROWS rows: the query asks for one more, so the answer can say when more exist.

A seat belt, not the wall: some personal data has the shape of a number, a date or a code. Plan 09's
database role, which sees only allow-listed views, is the wall. Standard library only.
"""

from __future__ import annotations

import csv
import io
import re

from guard.wrappers._common import refuse

ROWS = 100
HIDDEN = "<hidden>"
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


def shown(value: str) -> str:
    if value == "" or any(p.fullmatch(value) for p in SHOWN):
        return value
    return HIDDEN


def capped(query: str) -> str:
    """`query` asked for one row more than the cap, so the answer can say when more exist."""
    return f"SELECT * FROM (\n{query}\n) AS rekha_query LIMIT {ROWS + 1}"


def table(stdout: str) -> list[str]:
    """psql's --csv output as the lines to show: the column names, at most ROWS rows of shown cells, and
    the count (or that more rows exist)."""
    rows = list(csv.reader(io.StringIO(stdout or "")))
    if not rows:
        refuse("psql returned nothing", "check the query, then run this again")
    header = [name if COLUMN.fullmatch(name) else HIDDEN for name in rows[0]]
    lines = [" | ".join(header)]
    for row in rows[1 : ROWS + 1]:
        lines.append(" | ".join(shown(cell) for cell in row))
    count = len(rows) - 1
    if count > ROWS:
        lines.append(f"(more than {ROWS} rows; only the first {ROWS} are shown. Count or filter in the query instead.)")
    else:
        lines.append(f"({count} row{'s' if count != 1 else ''})")
    return lines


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
