"""What the checks of an app that already existed share: globs, and the rules' settings in `.rekha/checks.json`. The
checks a new repo gets too (against_main.py, test_integrity.py and immutable_path.py) use the same names from it.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]  # the repo: this file is in .rekha/checks.pyz
SETTINGS = ".rekha/checks.json"
# Files no rule looks at: made by a tool, somebody else's, or an agent's own settings.
NOT_CHECKED = [
    *("**/node_modules/**", "**/vendor/**", "**/dist/**", "**/build/**", "**/generated/**", "**/__generated__/**"),
    *("**/*.gen.*", "**/*.min.js", "**/.yarn/**", ".rekha/**", ".claude/**"),
]


class DataError(Exception):
    """A check's settings are missing or malformed. The message says what and how to fix it."""


@functools.cache
def glob_regex(pattern: str) -> re.Pattern[str]:
    """`**` crosses folders, `*` and `?` stay inside one, `[0-9]` is one of them; `**/` may match nothing. `[slug]` is
    also a folder's own name, as Next.js and others write it."""
    out = ""
    for part in re.findall(r"\*\*/|\*\*|\*|\?|\[[^\]/]+\]|.", pattern):
        if part.startswith("[") and len(part) > 2:
            one = re.escape(part[1:-1].replace("!", "^", 1) if part[1] == "!" else part[1:-1])
            one = f"[{one.replace(chr(92) + '-', '-').replace(chr(92) + '^', '^')}]"
            out += f"(?:{one}|{re.escape(part)})"
        else:
            out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
    return re.compile(out + r"\Z")


def matches(path: str, patterns: list[str] | tuple[str, ...]) -> bool:
    return any(glob_regex(p).match(path) for p in patterns)


def checked(files: list[str]) -> list[str]:
    return [f for f in files if not matches(f, NOT_CHECKED)]


def data_path(capability: str) -> str:
    return SETTINGS


def strings(value: Any, where: str) -> list[str]:
    """A value that may be one text or a list of text, as a list."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise DataError(f"{where}: expected text or a list of text, found {value!r}. Fix: correct it.")


def settings(root: Path = ROOT) -> dict[str, Any]:
    fix = f"Fix: restore {SETTINGS} from git."
    try:
        data = json.loads((root / SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise DataError(f"{SETTINGS} can't be read ({e}). {fix}") from None
    if not isinstance(data, dict) or not isinstance(data.get("main"), str) or not isinstance(data.get("checks"), list):
        raise DataError(f"{SETTINGS} isn't what Rekha writes. {fix}")
    for check in data["checks"]:
        for key in ("check", "rule", "message", "fix"):
            if not isinstance(check, dict) or not isinstance(check.get(key), str):
                raise DataError(f"{SETTINGS}: a check has no `{key}`. {fix}")
    return data
