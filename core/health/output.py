"""The report, as text for a person and as JSON (the overview's shape) for the skills and the samples.

Text: the level and its name, "Level 4: not checked in v0", one line per area (`Guards 7/8`), then the
findings worst first, each as `what — where. Fix: …`, under a heading per kind.

A finding quotes the repo: a file's name, a line of a document, a command's output. So every printed line
goes through `plain`, which writes out any character that could start a line, move the cursor or reorder
the text (the same set as `make context`). The JSON keeps each text exactly, with those characters as
`\\uXXXX` escapes, so it can always be written and read back.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import re

from health.model import AREA_NAMES, LEVEL_NAMES, Finding, Report, area_scores, level_of

SCHEMA_VERSION = 1
HEADINGS = {"fail": "Failing", "pending": "Pending", "info": "For your information", "na": "Not applicable"}

# What a printed line may not hold: control characters (a newline, a tab, an escape), the line and paragraph
# separators, the marks that reorder text, and the halves a file name that isn't UTF-8 decodes to. Every
# script stays: people write in their own language. The same set as tools/context.py's `plain`.
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]")
_UNSAFE_IN_JSON = re.compile(
    "[\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]"
)  # json has escaped the rest already
_SHORT = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


def plain(line: str) -> str:
    """One printed line, with every character that could start a line, move the cursor or reorder the text
    written out (`\\n`, `\\x1b`, `\\u202e`)."""

    def written(m: re.Match[str]) -> str:
        char = m.group()
        return _SHORT.get(char) or (f"\\x{ord(char):02x}" if ord(char) < 0x100 else f"\\u{ord(char):04x}")

    return _UNSAFE.sub(written, line)


def level_or_none(report: Report) -> int | None:
    """One check run alone (`ONLY=`) says nothing about the levels, so it gives none."""
    return None if report.only is not None else level_of(report)


def _clause(text: str) -> str:
    return " ".join(text.split()).rstrip(".")


def line(f: Finding) -> str:
    return f"{_clause(f.what)} — {_clause(f.where)}. Fix: {_clause(f.fix)}."


def as_text(report: Report) -> str:
    level = level_or_none(report)
    if level is None:
        lines = [f"Only {report.ran_ids[0] if report.ran_ids else report.only} ran, so no level is given."]
    else:
        lines = [f"Level {level}: {LEVEL_NAMES[level]}"]
    lines.append("Level 4: not checked in v0")
    scores = area_scores(report)
    if not report.results and not report.findings:
        lines += ["", "No checks ran."]
    if scores:
        lines.append("")
        for area, (passed, applicable) in scores.items():
            name = AREA_NAMES[area]
            lines.append(f"{name} {passed}/{applicable}" if applicable else f"{name}: not applicable")
    status = None
    for f in report.findings:
        if f.status != status:
            status = f.status
            lines += ["", HEADINGS[status]]
        lines.append(line(f))
    return "\n".join(plain(text) for text in lines) + "\n"


def as_json(report: Report) -> str:
    data = {
        "schema_version": SCHEMA_VERSION,
        "level": level_or_none(report),
        "areas": {area: {"passed": p, "applicable": a} for area, (p, a) in area_scores(report).items()},
        "findings": [f.as_dict() for f in report.findings],
    }
    text = json.dumps(data, indent=2, ensure_ascii=False)
    return _UNSAFE_IN_JSON.sub(lambda m: f"\\u{ord(m.group()):04x}", text) + "\n"
