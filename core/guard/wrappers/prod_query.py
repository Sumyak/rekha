#!/usr/bin/env python3
"""Production reads are switched off until plan 09's production reader is in (R057):

    python3 tools/guard/wrappers/prod_query.py …

The reader this script used to be leaked: phone numbers, dates and upper-case names passed its filter, any
text passed once encoded, and the database address sat in the agent's own session. So it refuses at once,
at every level, before it reads any argument, and starts nothing. It holds no address, runs no database
program and takes no decision: no grant turns it back on, and nothing else stands in for it. Settings deny
it at every level too.

Its query gate and cell filter wait, unchanged, in tools/guard/prodread/ for the new reader. Every use is
still logged (section 07), with no argument: one could quote data or name an address.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

from guard.wrappers._common import Refused, Use, refuse  # noqa: E402

OFF = "production reads are switched off while the production reader is rebuilt (R057)"
FIX = "ask the owner for the count or the id you need"


def main(argv: Sequence[str] | None = None, *, root: Path | None = None, env: Mapping[str, str] | None = None) -> int:
    del argv  # never read: the answer is the same whatever was asked
    try:
        use = Use("prod_query", [], root, env=env)
    except Refused:  # outside a repo there is no log to write to; the answer is the same
        refuse(OFF, FIX)
    with use:
        refuse(OFF, FIX)
    return 1  # not reached: Use logs the refusal and passes it on


if __name__ == "__main__":
    raise SystemExit(main())
