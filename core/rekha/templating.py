"""The one Jinja setup every template and expression uses: sandboxed, undefined is an error,
no autoescape (output isn't HTML), block tags take their own line's newline and indent
(trim_blocks, lstrip_blocks), and filters that write owner text safely as data."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from jinja2 import BaseLoader, StrictUndefined
from jinja2.sandbox import SandboxedEnvironment


def make_env(loader: BaseLoader | None = None) -> SandboxedEnvironment:
    env = SandboxedEnvironment(
        loader=loader,
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
    )
    env.filters.update(tojson=tojson, toml_str=toml_str, md_escape=md_escape, md_code=md_code, slug=slug)
    return env


def tojson(value: Any, indent: int | None = None) -> str:
    """JSON text, Unicode kept as is (Jinja's own tojson escapes for HTML)."""
    return json.dumps(value, ensure_ascii=False, indent=indent)


_TOML_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}


def toml_str(value: Any) -> str:
    """A TOML basic string, quotes included, for any text."""
    out = []
    for ch in str(value):
        if ch in _TOML_ESCAPES:
            out.append(_TOML_ESCAPES[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


_LINE_START = re.compile(r"^(\s*)(#|>|[-+*](?=\s|$)|=+\s*$|-+\s*$|\*{3,}\s*$|_{3,}\s*$|\d+[.)](?=\s|$)|~~~|```)")


def md_escape(value: Any) -> str:
    """Owner text as Markdown text: word for word, but it can't open a heading, list, quote,
    table, code block, code span or HTML tag."""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\\", "\\\\").replace("`", "\\`").replace("<", "\\<")
    lines = []
    for line in text.split("\n"):
        m = _LINE_START.match(line)
        if m:
            line = m.group(1) + "\\" + line[len(m.group(1)) :]
        lines.append(line.replace("|", "\\|"))
    return "\n".join(lines)


def md_code(value: Any) -> str:
    """Any value as one Markdown code span, on one line: text as is, anything else as JSON. A value
    holding backticks gets a longer fence, so it can't close the span early."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = " ".join(text.replace("\r", "\n").split("\n"))
    fence = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    if text.startswith("`") or text.endswith("`") or not text.strip():
        text = f" {text} "
    return f"{fence}{text}{fence}"


def slug(value: Any) -> str:
    """An identifier: `R-NEVER-1` -> `r_never_1`."""
    folded = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")
