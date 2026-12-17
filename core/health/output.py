"""The report, as text for a person and as JSON (the overview's shape) for the skills and the samples.

Text: the level and its name, "Level 4: not checked in v0", one line per area (`Guards 7/8`), then the
findings worst first, each as `what — where. Fix: …`, under a heading per kind.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import json

from health.model import AREA_NAMES, LEVEL_NAMES, Finding, Report, area_scores, level_of

SCHEMA_VERSION = 1
HEADINGS = {"fail": "Failing", "pending": "Pending", "info": "For your information", "na": "Not applicable"}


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
    return "\n".join(lines) + "\n"


def as_json(report: Report) -> str:
    data = {
        "schema_version": SCHEMA_VERSION,
        "level": level_or_none(report),
        "areas": {area: {"passed": p, "applicable": a} for area, (p, a) in area_scores(report).items()},
        "findings": [f.as_dict() for f in report.findings],
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
