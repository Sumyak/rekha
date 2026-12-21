"""The session's transcript as the guard reads it (R056): the one place that knows the lines' shape.

Claude Code gives every hook `transcript_path`, the "path to conversation JSON", and says the file "is
written asynchronously and may lag the in-memory conversation" (hooks docs). It doesn't document the
lines, so this module reads only the few keys it needs, as Claude Code 2.1.3xx writes them (one JSON
object a line; a fixture per supported version is in tests/fixtures/transcripts/):

- `type`: "user" or "assistant" for messages; every other type (attachments, titles, records) is skipped;
- `sessionId`: the session the line belongs to. Only lines of the session the hook runs in count, so
  words from another session never do, however recent;
- `isSidechain`: false on the main conversation's lines. A line where it is anything else (a subagent's
  line, or a line without the key) is never the owner's;
- `isMeta`, `isCompactSummary`, `isVisibleInTranscriptOnly`: lines Claude Code wrote itself;
- `origin` and `promptSource`, which say where a prompt came from. Two shapes are the owner's (measured
  on 2.1.329 and 2.1.337):
  - typed (or pasted) in the terminal: no `origin`, and `promptSource` "typed";
  - typed in an app that drives Claude Code (the editor's panel): `origin.kind` "human".
  Everything else isn't: prompts Claude Code starts on its own carry another kind (a background task's
  report, a scheduled task, another session's message), a prompt given to `claude -p` carries no origin
  and promptSource "sdk", and a tool's result carries neither;
- text marked as pasted doesn't count as typed (the owner's answer to plan 08 OQ13). 2.1.329 and 2.1.337 mark no
  paste, so there pasted text counts (a known limit). A line whose own keys, its message's or a content block's (with
  a value that says something), or a block's type, name a paste is never the owner's typing: like a message sent
  meanwhile, it can take a yes back and never give one;
- a line sent in through the SDK's input (`--input-format stream-json`) is written with the origin it
  claims, so in a session that has a terminal-typed prompt only terminal-typed prompts count. (In the
  editor's panel the two can't be told apart from the file: what stops a forged line there is the hook,
  which blocks a command that joins a session, and the block on writes to the transcript folder);
- `message.content`: text, or a list of blocks; only `text` blocks are read, and a line with a
  `tool_result` block is a tool's output, never the owner's. An answer the owner picks or types in Claude's
  question box (the AskUserQuestion tool) is written as such a line, with no origin and no promptSource
  (measured on 2.1.332), and the box's question is a `tool_use` block, not text: so neither counts here, and a
  yes has to be typed as a message;
- in the editor's panel, a message's first `text` block may be the panel's own note, `<ide_opened_file>…` or
  `<ide_selection>…` (measured on 2.1.3xx): it is left out. But a selection stays when the message points at
  something ("yes to this"): what is marked may be the part they mean. An image or a document is a block of its own, and
  shows as `[image]` in the owner's message.

What the owner does while the agent works can take a yes back and never give one (R079), so it is kept apart, in
`Said.meanwhile`:

- a message typed then is no user line. Claude Code hands it over before the agent's next step as an `attachment`
  line whose `attachment` has `type` "queued_command", `commandMode` "prompt" and the text in `prompt` (a string, or
  blocks as above), with `origin.kind` "human" in the editor's panel (measured on 2.1.2xx and 2.1.3xx). Reports of
  background tasks come the same way with commandMode "task-notification", and other sessions' messages with
  `isMeta`. Until it is handed over there is only a `queue-operation` line, mostly without the text: not read;
- in the terminal, a message that waited until the turn ended is a user line with promptSource "queued", and a
  suggested one the owner sent has "suggestion_accepted" (read in the program of 2.1.337, not recorded);
- Esc is a user line of one text block, `[Request interrupted by user]` or `… for tool use]`, with neither origin nor
  promptSource (measured on 2.1.3xx). It is kept as ESC.

owner_typed() returns the conversation as the owner and the agent said it: the owner's typed messages,
and between them the agent's text, one turn each. Anything it can't read, or a line in a shape it
doesn't know, raises Unreadable: the go-ahead doesn't count (fail closed). Standard library only.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

MAX_BYTES = 50_000_000  # a longer transcript is read from its end, where this session's latest lines are
# What the editor's panel puts before the owner's text: a block of its own, one tag around all of it.
EDITOR_NOTE = re.compile(r"<(ide_opened_file|ide_selection)>(?:(?!</?\1>).)*</\1>", re.DOTALL)
POINTS = re.compile(r"\b(?:this|that|these|those|above)\b", re.IGNORECASE)
MESSAGE_TYPES = ("user", "assistant")
TERMINAL, APP = "terminal", "app"
SENT_LATER = ("queued", "suggestion_accepted")  # the owner's in the terminal, though not typed in answer
INTERRUPTED = "[Request interrupted by user"
ESC = "[Esc]"  # in Said.meanwhile: the owner pressed Esc
WRITTEN_BY_CLAUDE_CODE = ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly")
FIX = (
    "check that `- The owner's words:` quotes the owner's whole reply, word for word, with nothing after the "
    "quotes; if it does, ask the owner to type their yes again in this conversation, in answer to your question that "
    "names the decision's operation and paths (an answer picked in Claude's question box doesn't count: it isn't a "
    "typed message); or ask them to run the command in their own terminal"
)
# A prompt given to `claude -p` is written without saying who typed it, so a yes there can't count (R056).
PRINT_MODE = "this session was started with claude -p, where the guard can't tell who typed the yes"
FIX_PRINT_START = (
    "ask the owner to start claude in this folder themselves, without -p, and to say yes there in answer to the "
    "same question; or, for a command, to run it in their own terminal"
)
FIX_PRINT_MODE = f"leave the decision file as it is, it isn't the cause; {FIX_PRINT_START}"


class Unreadable(Exception):
    """The transcript can't be read, or a line isn't in a shape this module knows."""


@dataclass(frozen=True)
class Said:
    who: Literal["owner", "agent", "print"]  # "print": with_print_prompts() only, never owner_typed()
    text: str
    # what the owner sent without it being an answer, after this began and before the next, and ESC (R079)
    meanwhile: tuple[str, ...] = ()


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


def _typed_text(content: Any) -> str:
    """The whole of what the owner sent, of a content _text() could read. The editor's own note (which file is open,
    what is selected) isn't theirs, unless they point at the selection. Anything else that isn't text is, and shows
    as `[image]`, so a message that holds more than its words never reads as only its words."""
    if isinstance(content, str):
        return content
    texts = [b["text"] if isinstance(b.get("text"), str) else f"[{b.get('type')}]" for b in content]
    notes: list[str] = []
    while len(texts) > 1 and EDITOR_NOTE.fullmatch(texts[0]):
        notes.append(texts.pop(0))
    typed = "\n".join(texts)
    selected = [n for n in notes if n.startswith("<ide_selection>")] if POINTS.search(typed) else []
    return "\n".join([*selected, typed])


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


def _marked_pasted(d: dict[str, Any], message: dict[str, Any]) -> bool:
    """True when the line, its message or one of its content blocks says it was pasted (plan 08 OQ13): a key named
    for a paste with a value that says something (`"isPasted": false` or `"pastedContents": {}` doesn't), or a block
    whose type is named for one."""
    blocks = message.get("content")
    blocks = [b for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else []
    marks = [*d.items(), *message.items(), *(kv for b in blocks for kv in b.items())]
    return any("paste" in str(k).lower() and v for k, v in marks) or any(
        "paste" in str(b.get("type")).lower() for b in blocks
    )


def _typed_how(d: dict[str, Any], message: dict[str, Any]) -> str | None:
    """TERMINAL or APP when the user line `d` is a prompt the owner typed, else None. A line marked as pasted is
    the owner's but not typed: _conversation() keeps it as sent meanwhile, so it can take a yes back, never give one."""
    if message.get("role") != "user":
        return None
    origin = d.get("origin")
    if origin is None and "origin" not in d:
        return TERMINAL if d.get("promptSource") == "typed" else None
    if isinstance(origin, dict) and origin.get("kind") == "human":
        return APP
    return None


def _sent_meanwhile(d: dict[str, Any]) -> str | None:
    """What the owner sent while the agent worked, or ESC, when the line `d` is one of those; else None."""
    if d.get("type") == "attachment":
        queued = d.get("attachment")
        if not isinstance(queued, dict) or queued.get("type") != "queued_command":
            return None
        if queued.get("commandMode") != "prompt" or queued.get("isMeta"):
            return None  # whatever its origin says: this can only take a yes back
        return _typed_text(queued.get("prompt")) if _text(queued.get("prompt")) is not None else None
    if d.get("type") != "user" or "origin" in d:
        return None
    content = d["message"].get("content")
    if d.get("promptSource") in SENT_LATER:
        return _typed_text(content)
    return ESC if "promptSource" not in d and (_text(content) or "").startswith(INTERRUPTED) else None


def _add(out: list[Said], *sent: str) -> None:
    """Keep `sent` with the last of `out`. Before the first there is no yes to take back."""
    if out:
        out[-1] = replace(out[-1], meanwhile=(*out[-1].meanwhile, *sent))


def _say(out: list[Said], s: Said) -> None:
    """Add `s` to `out`: the agent's text goes on with the turn it is in."""
    if s.who == "agent" and out and out[-1].who == "agent":
        out[-1] = Said("agent", f"{out[-1].text}\n{s.text}", (*out[-1].meanwhile, *s.meanwhile))
    else:
        out.append(s)


def owner_typed(path: Path | str | None, session: str) -> list[Said]:
    """The owner's typed messages and the agent's turns between them, in order, for `session` only."""
    return _conversation(path, session, prompts=False)


def with_print_prompts(path: Path | str | None, session: str) -> list[Said]:
    """owner_typed() with the prompts `claude -p` was given in their places, as "print". Only for saying why a
    yes didn't count: nothing here makes one count. [] when it can't be read."""
    try:
        return _conversation(path, session, prompts=True)
    except Unreadable:
        return []


def _conversation(path: Path | str | None, session: str, *, prompts: bool) -> list[Said]:
    if not path or not session or session == "unknown":
        raise Unreadable("the hook's input names no transcript or no session")
    path = Path(path)
    if not path.is_file():
        raise Unreadable("the transcript isn't there (yet)")
    out: list[Said] = []
    hows: list[str | None] = []  # how each prompt line came in (None: not the owner's)
    seen = False
    for line in _lines(path):
        try:
            d = json.loads(line)
        except ValueError:
            raise Unreadable("a transcript line isn't JSON") from None
        if not isinstance(d, dict):
            raise Unreadable("a transcript line isn't a JSON object")
        if d.get("type") not in (*MESSAGE_TYPES, "attachment"):
            continue
        if d.get("sessionId") != session:
            continue
        if d["type"] == "attachment":
            if d.get("isSidechain") is False and (sent := _sent_meanwhile(d)) is not None:
                _add(out, sent)
            continue
        seen = True
        message = d.get("message")
        if not isinstance(message, dict):
            raise Unreadable("a message line has no message object")
        if d.get("isSidechain") is not False:
            continue  # a subagent's line, or a line that doesn't say
        if any(d.get(key) for key in WRITTEN_BY_CLAUDE_CODE):
            continue
        text = _text(message.get("content"))
        if text is None:
            continue  # a tool's result
        if d["type"] == "assistant":
            if not text.strip():
                continue  # a tool call or thinking, no words
            _say(out, Said("agent", text))
            continue
        how = _typed_how(d, message)
        if how is not None and _marked_pasted(d, message):
            _add(out, _typed_text(message.get("content")))  # pasted: it can take a yes back, never give one
            hows.append(None)
            continue
        if how is not None:
            out.append(Said("owner", _typed_text(message.get("content"))))
            hows.append(how)
            continue
        hows.append(None)
        if (sent := _sent_meanwhile(d)) is not None:
            _add(out, sent)
        if prompts and "origin" not in d and d.get("promptSource") == "sdk" and message.get("role") == "user":
            out.append(Said("print", _typed_text(message.get("content"))))
    if not seen:
        raise Unreadable("this session isn't in the transcript (yet)")
    if TERMINAL in hows:  # a terminal session: a line sent in through the SDK's input gives no yes
        owners = iter(h for h in hows if h is not None)
        every, out = out, []
        for s in every:
            if s.who == "owner" and next(owners) != TERMINAL:
                _add(out, s.text, *s.meanwhile)
            else:
                _say(out, s)
    return out
