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

from rekha.shared import rules_tool


def make_env(loader: BaseLoader | None = None) -> SandboxedEnvironment:
    env = SandboxedEnvironment(
        loader=loader,
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
    )
    env.filters.update(
        tojson=tojson,
        toml_str=toml_str,
        md_escape=md_escape,
        md_code=md_code,
        one_line=one_line,
        sentence=sentence,
        clause=clause,
        slug=slug,
        rules_json=rules_json,
        never_block=never_block,
        waiting_nevers=waiting_nevers,
        banned_entries=banned_entries,
    )
    return env


def banned_entries(params: dict[str, Any], layout: dict[str, Any]) -> list[dict[str, Any]]:
    """The side, pattern and allowed places of each entry a banned-api never has in the check's data, from the
    repo's own `tools/rules.py`, which compares the file to the same."""
    return rules_tool().derived_instances({"capability": "banned-api", "params": params}, layout["sides"])


def rules_json(rules: list[dict[str, Any]]) -> str:
    """`tools/checks/rules.json` from the render context's `rules`, written by the repo's own `tools/rules.py`
    (its rows and its JSON), so `make rules` writes the same bytes as a render (plan 08 T0)."""
    tool = rules_tool()
    rows = []
    for rule in rules:
        capabilities: list[str] = []
        for check in rule["checks"]:
            if check["capability"] not in capabilities:
                capabilities.append(check["capability"])
        rows.append(
            tool.row(
                rule["id"],
                rule["slug"],
                rule["text"],
                rule["source"],
                rule["state"],
                capabilities,
                rule["waiting"],
                rule["fingerprint"],
                rule["warn"],
            )
        )
    return tool.dumps(rows)


def tojson(value: Any, indent: int | None = None) -> str:
    """JSON text, Unicode kept as is (Jinja's own tojson escapes for HTML). For text and lists of
    text the result is also a valid TOML value and a valid Python literal, so it is the filter for
    owner text in `.toml` lists and in `.py` strings (DEL is escaped: TOML refuses it raw)."""
    return json.dumps(value, ensure_ascii=False, indent=indent).replace("\x7f", "\\u007f")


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


# Owner text as Markdown has one home: the repo's tools/rules.py, which `make rules` runs to rebuild the facts
# file's Never block (plan 08 T3). The render uses the same functions, so the two can't escape differently.
_TOOL = rules_tool()
_LINE_BREAKS = _TOOL.LINE_BREAKS
one_line = _TOOL.one_line
md_escape = _TOOL.md_escape


# How a sentence ends, with the quote mark that may close it. An ellipsis and the full stops of other scripts count.
_ENDED = re.compile(r"""[.?!…。！？।]["'”’»]*\Z""")


def sentence(value: Any) -> str:
    """Owner text as a sentence more text follows: with a full stop, unless it ends like one already."""
    text = str(value).rstrip()
    return text if _ENDED.search(text) else text + "."


def clause(value: Any) -> str:
    """Owner text a colon or a bracket follows: without the one full stop it may end in ("the rule: what broke it")."""
    text = str(value).rstrip()
    return text[:-1].rstrip() if text.endswith(".") and not text.endswith("..") else text


def never_block(rules: list[dict[str, Any]]) -> str:
    """docs/facts.md's `## Never` section, from its heading to the end of the file (tools/rules.py)."""
    return _TOOL.never_block(rules)


def waiting_nevers(profile: dict[str, Any]) -> list[dict[str, str]]:
    """The profile's nevers that wait for code, each with its id and fingerprint (tools/rules.py): what decision
    0001 records, so an unchanged one is switched on with no new yes (R071.1)."""
    return [
        {"id": never["id"], "fingerprint": _TOOL.fingerprint(never)}
        for never in profile["nevers"]
        if _TOOL.targets_of(never["capability"], never.get("params") or {})
    ]


def md_code(value: Any) -> str:
    """Any value as one Markdown code span, on one line: text as is, anything else as JSON. A value
    holding backticks gets a longer fence, so it can't close the span early."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = " ".join(_LINE_BREAKS.sub("\n", text).split("\n"))
    fence = "`" * (max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    if text.startswith("`") or text.endswith("`") or not text.strip():
        text = f" {text} "
    return f"{fence}{text}{fence}"


def slug(value: Any) -> str:
    """An identifier: `R-NEVER-1` -> `r_never_1`."""
    folded = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")
