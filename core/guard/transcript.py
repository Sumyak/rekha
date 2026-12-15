"""The session's transcript as the guard reads it (R056): the one place that knows the lines' shape.

Claude Code gives every hook `transcript_path`, the "path to conversation JSON", and says the file "is
written asynchronously and may lag the in-memory conversation" (hooks docs). It doesn't document the
lines, so this module reads only the few keys it needs, as Claude Code 2.1.3xx writes them (one JSON
object a line; a fixture per supported version is in tests/fixtures/transcripts/):

- `type`: "user" or "assistant" for messages; every other type (attachments, titles, records) is skipped;
- `sessionId`: the session the line belongs to. Only lines of the session the hook runs in count, so
  words from another session never do, however recent;
- `isSidechain`: a subagent's line (never the owner's);
- `isMeta`, `isCompactSummary`, `isVisibleInTranscriptOnly`: lines Claude Code wrote itself;
- `origin.kind`: "human" on a prompt the owner typed or pasted. Prompts Claude Code starts on its own
  carry another kind (a background task's report, a scheduled task, another session's message), and a
  tool's result carries none: only "human" is the owner's;
- `message.content`: text, or a list of blocks; only `text` blocks are read, and a line with a
  `tool_result` block is a tool's output, never the owner's.

owner_typed() returns the conversation as the owner and the agent said it: the owner's typed messages,
and between them the agent's text, one turn each. Anything it can't read, or a line in a shape it
doesn't know, raises Unreadable: the go-ahead doesn't count (fail closed). Standard library only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

MAX_BYTES = 50_000_000  # a longer transcript is read from its end, where this session's latest lines are
MESSAGE_TYPES = ("user", "assistant")
WRITTEN_BY_CLAUDE_CODE = ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly")
FIX = (
    "ask the owner to type their yes again in this conversation, in answer to your question that names "
    "the decision's operation and paths; or ask them to run the command in their own terminal"
)


class Unreadable(Exception):
    """The transcript can't be read, or a line isn't in a shape this module knows."""


@dataclass(frozen=True)
class Said:
    who: Literal["owner", "agent"]
    text: str


def _text(content: Any) -> str | None:
    """The text of a message's content: a string, or the `text` blocks of a list. None when the list
    holds a tool's result."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        raise Unreadable("a message's content is neither text nor a list of blocks")
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            raise Unreadable("a message's content holds something that isn't a block")
        kind = block.get("type")
        if kind == "tool_result":
            return None
        if kind == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "\n".join(parts)


def _lines(path: Path) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - MAX_BYTES))
            data = f.read()
    except OSError as e:
        raise Unreadable(f"the transcript can't be read ({type(e).__name__})") from None
    text = data.decode("utf-8", errors="replace")
    lines = text.split("\n")
    if size > MAX_BYTES:
        lines = lines[1:]  # the first line read is cut
    if lines and lines[-1] != "":
        lines = lines[:-1]  # the last line is still being written (the file lags)
    return [line for line in lines if line.strip()]


def owner_typed(path: Path | str | None, session: str) -> list[Said]:
    """The owner's typed messages and the agent's turns between them, in order, for `session` only."""
    if not path or not session or session == "unknown":
        raise Unreadable("the hook's input names no transcript or no session")
    path = Path(path)
    if not path.is_file():
        raise Unreadable("the transcript isn't there (yet)")
    out: list[Said] = []
    seen = False
    for line in _lines(path):
        try:
            d = json.loads(line)
        except ValueError:
            raise Unreadable("a transcript line isn't JSON") from None
        if not isinstance(d, dict):
            raise Unreadable("a transcript line isn't a JSON object")
        if d.get("type") not in MESSAGE_TYPES:
            continue
        if d.get("sessionId") != session:
            continue
        seen = True
        message = d.get("message")
        if not isinstance(message, dict):
            raise Unreadable("a message line has no message object")
        if d.get("isSidechain") is not False and d.get("isSidechain") is not None:
            continue  # a subagent's line
        if any(d.get(key) for key in WRITTEN_BY_CLAUDE_CODE):
            continue
        text = _text(message.get("content"))
        if text is None:
            continue  # a tool's result
        if d["type"] == "assistant":
            if not text.strip():
                continue  # a tool call or thinking, no words
            if out and out[-1].who == "agent":
                out[-1] = Said("agent", f"{out[-1].text}\n{text}")
            else:
                out.append(Said("agent", text))
            continue
        origin = d.get("origin")
        if isinstance(origin, dict) and origin.get("kind") == "human" and message.get("role") == "user":
            out.append(Said("owner", text))
    if not seen:
        raise Unreadable("this session isn't in the transcript (yet)")
    return out
