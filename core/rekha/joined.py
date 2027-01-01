"""Rekha's part in a file that is the app's own (`kind = "joined"` in files.toml; section 04, "An app that exists").

An app that exists has its own AGENTS.md, its own settings for Claude Code, its own Makefile. Rekha needs a few lines
in them and never the whole file, so it joins: a marked block in a text file, or the entries a JSON file lacks. Doing it
again changes nothing, and `part` can be taken out as it was put in.

    join(rel, current, part) -> bytes     the app's file with Rekha's part in it (`current` None: there is none yet)
    holds(rel, current, part) -> bool     whether the part is there just so
    leave(rel, current, part) -> bytes | None     the app's file without it; None when nothing else is in it
"""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import Any

START, END = "rekha:start", "rekha:end"
GUARD = ".claude/guard/guard"  # a hook that runs it is Rekha's, in every program's settings
NOTE = "written by Rekha; `/rekha:adopt` updates it"


class JoinError(Exception):
    """The app's file can't take Rekha's part as it is. The message names the fix."""


def _marks(rel: str) -> tuple[str, str]:
    if PurePosixPath(rel).suffix.lower() == ".md":
        return f"<!-- {START} ({NOTE}) -->", f"<!-- {END} -->"
    return f"# {START} ({NOTE})", f"# {END}"


def _block(rel: str) -> re.Pattern[str]:
    start, end = (re.escape(m) for m in (START, END))
    return re.compile(rf"(?m)^[^\n\w]*{start}[^\n]*\n.*?^[^\n\w]*{end}[^\n]*(?:\n|\Z)", re.DOTALL)


def _is_json(rel: str) -> bool:
    return PurePosixPath(rel).suffix == ".json"


def _decoded(rel: str, data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise JoinError(f"{rel} isn't UTF-8 text, so nothing can be added to it. Fix: save it as UTF-8.") from None


def join(rel: str, current: bytes | None, part: bytes) -> bytes:
    if _is_json(rel):
        return _join_json(rel, current, part)
    text = _decoded(rel, current) if current is not None else ""
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    start, end = _marks(rel)
    gap = "\n" if start.startswith("<!--") else ""  # as the usual formatters leave Markdown
    block = f"{start}\n{gap}{part.decode('utf-8').strip(chr(10))}\n{gap}{end}\n"
    found = list(_block(rel).finditer(text))
    if len(found) > 1 or len(re.findall(START, text)) != len(found):
        raise JoinError(
            f"{rel}: Rekha's part must be there once, from `{START}` to `{END}`. Fix: take every such line out, "
            "with what is between them, and run this again."
        )
    if found:
        out = text[: found[0].start()] + block + text[found[0].end() :]
    elif text.strip():
        out = text.rstrip("\n") + "\n\n" + block
    else:
        out = f"#!/bin/sh\n{block}" if rel.startswith((".husky/", ".githooks/")) and current is None else block
    return (out.replace("\n", "\r\n") if crlf else out).encode("utf-8")


def holds(rel: str, current: bytes | None, part: bytes) -> bool:
    try:
        return current is not None and join(rel, current, part) == current
    except JoinError:
        return False


def leave(rel: str, current: bytes, part: bytes) -> bytes | None:
    if _is_json(rel):
        data = _without(_json(rel, current), json.loads(part))
        return _dumped(data, _decoded(rel, current)) if data else None
    text = _decoded(rel, current)
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    out = re.sub(r"\n\n\Z", "\n", _block(rel).sub("", text))
    if not out.strip() or out.strip() == "#!/bin/sh":
        return None
    return (out.replace("\n", "\r\n") if crlf else out).encode("utf-8")


# --- JSON: what the app's file lacks is added; a value it has is never changed ---


def _json(rel: str, data: bytes) -> dict[str, Any]:
    try:
        found = json.loads(_decoded(rel, data) or "{}")
    except (ValueError, RecursionError) as e:
        raise JoinError(f"{rel} isn't plain JSON ({e}), so nothing can be added to it. Fix: correct it.") from None
    if not isinstance(found, dict):
        raise JoinError(f"{rel} isn't a JSON object, so nothing can be added to it. Fix: correct it.")
    return found


def _dumped(data: dict[str, Any], like: str) -> bytes:
    """The JSON in the indent of the text it came from."""
    m = re.search(r"\n([ \t]+)\"", like)
    indent: str | int = m.group(1) if m else 2
    end = "\n" if not like or like.endswith("\n") else ""
    return (json.dumps(data, indent=indent, ensure_ascii=False) + end).encode("utf-8")


def _without_old_hooks(theirs: Any, mine: Any) -> Any:
    """An older Rekha's hook goes, so that the guard runs once for a call; one that is as it should be stays put."""
    if isinstance(theirs, dict):
        return {k: _without_old_hooks(v, mine.get(k) if isinstance(mine, dict) else None) for k, v in theirs.items()}
    if not isinstance(theirs, list):
        return theirs
    kept: list[Any] = []
    for item in theirs:
        if not isinstance(item, dict) or (isinstance(mine, list) and item in mine):
            kept.append(item)
        elif GUARD not in str(item.get("command", "")):
            left = _without_old_hooks(item, None)
            if left == item or left.get("hooks") != []:
                kept.append(left)
    return kept


def _with(rel: str, where: str, mine: Any, theirs: Any) -> Any:
    if isinstance(mine, dict) and isinstance(theirs, dict):
        out = dict(theirs)
        for key, value in mine.items():
            out[key] = _with(rel, f"{where}.{key}".lstrip("."), value, theirs[key]) if key in theirs else value
        return out
    if where == "context.fileName" and isinstance(theirs, str):  # Gemini CLI takes one name or a list
        theirs = [theirs]
    if isinstance(mine, list) and isinstance(theirs, list):
        return [*theirs, *(item for item in mine if item not in theirs)]
    if isinstance(mine, (dict, list)) or isinstance(theirs, (dict, list)):
        raise JoinError(f"{rel}: `{where}` isn't of the kind that belongs there. Fix: correct it.")
    return theirs


def _join_json(rel: str, current: bytes | None, part: bytes) -> bytes:
    mine = json.loads(part)
    if current is None or not current.strip():
        return _dumped(mine, "")
    theirs = _json(rel, current)
    out = _with(rel, "", mine, _without_old_hooks(theirs, mine))
    return current if out == theirs else _dumped(out, _decoded(rel, current))


def _without(theirs: Any, mine: Any) -> Any:
    if isinstance(theirs, dict) and isinstance(mine, dict):
        out = {}
        for key, value in theirs.items():
            left = _without(value, mine[key]) if key in mine else value
            if key not in mine or (left != value and left not in ({}, [])) or (left == value and left != mine[key]):
                out[key] = left
        return out
    if isinstance(theirs, list) and isinstance(mine, list):
        return [item for item in theirs if item not in mine]
    return theirs
