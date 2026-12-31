"""What goes to an AI provider and what comes back, the same whichever provider it is.

`adapters.py` turns a `Question` into the provider's request and its response into a `Reply`, and raises
one of the errors below. Everything else (which version is live, the check of the answer, tries, the
backup model, the record, the limits) is done around it, in `runs.py`. Written by Rekha.
"""

import hashlib
import json
import logging
import re
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from modules.core.api import mask, read_only

logger = logging.getLogger(__name__)
TOOL_RESULT_CHARS = 20_000
PDF_PAGES = re.compile(rb"/Count\s+(\d{1,6})")
type Finders = Mapping[str, Callable[..., Any]]  # the function behind each tool, by its name


class ProviderError(Exception):
    """The provider gave no answer. Raise one of the four below, never with the text that was sent."""

    code = "failed"


class NotConnected(ProviderError):
    """No provider is connected here, or it has no key."""

    code = "not_connected"


class Busy(ProviderError):
    """Too many requests, or the provider is overloaded (429, 529): the backup model is asked at once."""

    code = "busy"


class Unavailable(ProviderError):
    """A time-out, a lost connection or the provider's own error (5xx): asked again, then the backup model."""

    code = "unavailable"


class Refused(ProviderError):
    """The provider rejects the request itself (400, 401, 403, 404): asking again changes nothing."""

    code = "refused_request"


class StrictAnswer(BaseModel):
    """The shape of a job's answer: every field named, nothing extra, no value bent into another type.
    `EXAMPLE` is a made-up answer that fits; the fake model gives it in tests and local runs."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    EXAMPLE: ClassVar[dict[str, Any]] = {}


@dataclass(frozen=True)
class LiveSettings:
    """What a job runs at: live.toml's `[settings.<job>]`, the settings its evals passed at."""

    model: str
    max_tokens: int
    effort: str | None = None
    temperature: float | None = None  # many models refuse it: leave it out for those
    send_contacts: bool = False  # email addresses and phone numbers are masked unless a job needs them
    max_chars: int = 100_000
    max_tool_calls: int = 8


@dataclass(frozen=True)
class InputFile:
    """A picture, a PDF or a recording that goes with the text. Only its checksum is kept in the record."""

    name: str
    media_type: str
    data: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @property
    def most_tokens(self) -> int:
        """About the most it is read as: a picture by its kind, the rest by its size, a PDF by its pages too."""
        if self.media_type.startswith("image/"):
            return 6_000
        pages = [int(n) for n in PDF_PAGES.findall(self.data)] if self.media_type == "application/pdf" else []
        return max(6_000, len(self.data) // 60, 3_000 * min(max(pages, default=0), 1_000))


@dataclass(frozen=True)
class Tool:
    """Something the model may look up while it answers, as the model is told about it. It is part of the
    version, in `TOOLS` of its answers file, so its evals cover it. The function behind it comes with the
    call: `run(..., tools={"find_order": find_order})`."""

    name: str
    description: str
    arguments: type[StrictAnswer]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON, as the model wrote it


@dataclass(frozen=True)
class ToolResult:
    id: str
    text: str
    failed: bool = False


@dataclass(frozen=True)
class Reply:
    """One response. `stop`: `done`; `tools` (it asks for `calls`); `cut_off` (it reached max_tokens);
    `refused` (the model declined). `raw` is the provider's own message, given back as it was in `Turn`."""

    text: str
    stop: Literal["done", "tools", "cut_off", "refused"] = "done"
    tokens_in: int = 0
    tokens_out: int = 0
    calls: tuple[ToolCall, ...] = ()
    raw: Any = None


@dataclass(frozen=True)
class Turn:
    """An earlier response that asked for tools, and what they gave."""

    reply: Reply
    results: tuple[ToolResult, ...]


@dataclass(frozen=True)
class Question:
    """One request: the prompt is the instructions, `text` and `files` are the material to work on."""

    prompt: str
    text: str
    settings: LiveSettings
    shape: type[StrictAnswer]
    files: tuple[InputFile, ...] = ()
    tools: tuple[Tool, ...] = ()
    turns: tuple[Turn, ...] = ()

    @property
    def schema(self) -> dict[str, Any]:
        """The answer's JSON schema, for a provider that can hold its model to one."""
        return self.shape.model_json_schema()


def where_it_failed(error: BaseException) -> str:
    """An error for the log: its type and the line, never its message, which may repeat a customer's words."""
    frames = traceback.extract_tb(error.__traceback__)
    return f"{type(error).__name__}{f' at {frames[-1].filename}:{frames[-1].lineno}' if frames else ''}"


def use_tool(call: ToolCall, tools: tuple[Tool, ...], finders: Finders, *, send_contacts: bool) -> ToolResult:
    """Run one tool the model asked for. Its function takes the arguments as the shape checked them, and
    returns text, or data that can be written as JSON. It runs inside `read_only()`: a
    change or a queued job is refused. It must not send anything either: an answer is a proposal, and code
    acts on it. What goes wrong is told to the model in a few plain words."""
    tool = next((t for t in tools if t.name == call.name), None)
    if tool is None:
        return ToolResult(call.id, "There is no such tool.", failed=True)
    try:
        arguments = tool.arguments.model_validate_json(call.arguments or "{}")
    except ValidationError as e:
        wrong = ", ".join(sorted({".".join(str(p) for p in x["loc"]) or "the whole" for x in e.errors()}))
        return ToolResult(call.id, f"The arguments don't fit the tool: {wrong}.", failed=True)
    text, failed = "", None
    try:
        with read_only():
            found = finders[tool.name](**{name: getattr(arguments, name) for name in type(arguments).model_fields})
            text = found if isinstance(found, str) else json.dumps(found, default=str, ensure_ascii=False)
    except Exception as e:  # whatever it is, the model gets no details and the run goes on
        failed = where_it_failed(e)
    if failed:
        logger.warning("The AI tool %s failed: %s", tool.name, failed)
        return ToolResult(call.id, "The tool failed.", failed=True)
    if len(text) > TOOL_RESULT_CHARS:
        text = text[:TOOL_RESULT_CHARS] + "\n[cut: the rest is left out]"
    return ToolResult(call.id, text if send_contacts else mask(text))
