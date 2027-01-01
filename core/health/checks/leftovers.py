"""That something is left over in the code, said in one line: `make cleanup` lists it. Never part of a level.

Written by Rekha; standard library only.
"""

from __future__ import annotations

from health import leftovers
from health.model import Finding
from health.registry import check
from health.repo import Repo

ID = "knowledge.leftovers"


@check(ID, "knowledge", None)
def left_over(repo: Repo) -> list[Finding]:
    n = sum(1 for left in (*leftovers.code(repo), *leftovers.packages(repo)) if left.kind == "out")
    if not n:
        return []
    what = f"{n} {'thing' if n == 1 else 'things'} in the code that nothing uses"
    return [Finding(ID, "knowledge", None, "info", what, "`make cleanup`", "ask your agent for a cleanup (`/cleanup`)")]
