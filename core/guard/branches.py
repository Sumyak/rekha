"""Which branches are protected (R054): the one matcher push.py and the git guard (rules/git_guard.py) both
call, so a pattern in tools/guard/config.toml `protected_branches` (`main`, `release/*`) means the same to
the agent's push and to the hook on a raw `git push`.

A name matches a pattern in any letter case: on a Mac `Main` and `main` are one file under .git/refs, and
a branch that differs from `main` only in case is never the agent's to push. Patterns are fnmatch globs
(`*` takes in `/` too). A name that is itself a glob (`refs/heads/*` in a refspec) is protected when it
takes in a protected name. Standard library only.
"""

from __future__ import annotations

from collections.abc import Sequence
from fnmatch import fnmatchcase


def is_protected(name: str, patterns: Sequence[str]) -> bool:
    """Whether the branch `name` is one of `patterns`, either way round, in any letter case."""
    if not name:
        return False
    folded = name.casefold()
    return any(fnmatchcase(folded, p.casefold()) or fnmatchcase(p.casefold(), folded) for p in patterns)


def takes_in(glob: str, patterns: Sequence[str]) -> bool:
    """Whether a ref glob such as `refs/*` or `refs/heads/*` takes in a protected branch's full name."""
    folded = glob.casefold()
    return any(
        fnmatchcase(f"refs/heads/{p}".casefold(), folded) or fnmatchcase(f"heads/{p}".casefold(), folded)
        for p in patterns
    )
