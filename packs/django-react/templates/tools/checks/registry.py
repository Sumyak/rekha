"""The parser of docs/rules.md, the rule registry (section 13). R-RULES reads it here, and `make health`
(tools/health) imports it.

Each entry is a heading and four bullets, in this order:

    ### R-NEVER-3: Never send an order reminder after 9 pm
    - Capability: rule-test (module `orders`)
    - Check: tools/checks/run.py rule-test: ...
    - Planted violation: backend/tests/rules/planted/r_never_3.py
    - Why: the owner, decision 0001

`Capability` is `none`, `prose only (<reason>)`, or capabilities separated by `, `, each with its
parameters in brackets: `banned-api (pattern `stripe`; allowed `a/**`, `b/**`)`. A value is a code
span; a parameter with several values lists them with `, `. `Planted violation` is `none`,
`none (prose only)`, `pending (<what it waits for>)`, or the planted test files separated by `, `.

A behaviour rule (`rule-test (module ...)`) may have three more lines after `Why`, in any order, each once
(plan 08 T9; the add-check skill writes them):

    - Entry points: job `reminders.send_due`; endpoint `POST /api/reminders/{id}/send`
    - Not applicable: endpoint `GET /api/reminders` (read-only: it sends nothing)
    - Boundary: 21:00 exactly

`Entry points` names the module's ways in the rule applies to (each `endpoint`, `job`, `later`, `event` or
`command` with its name, as `tools/context_stack.py`'s `ways_in` gives it, the name in a code span or not,
separated by `; ` or `, `), or says `none yet`, or `none apply yet (checked: <the ways in looked at>)`.
`Not applicable` names ways in the rule doesn't apply to, each with why in brackets. `Boundary` says where the
rule's edge is, or `none (<why the rule has none>)`.

    parse(text) -> list[Entry]        raises RegistryError(line, message) at the first malformed line

Written by Rekha; standard library only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# A rule id: the one grammar every parser imports (plan 08 T0). R-A11Y, R-NEVER-12.
RULE_ID = re.compile(r"R-[A-Z0-9]+(?:-[A-Z0-9]+)*")
HEADING = re.compile(rf"### ({RULE_ID.pattern}): (\S.*)")
BULLETS = ("Capability", "Check", "Planted violation", "Why")
# The optional lines a behaviour rule may have after `Why` (plan 08 T9).
OPTIONAL = ("Entry points", "Not applicable", "Boundary")
# The kinds of way in, as tools/context_stack.py's ways_in() names them: `job:orders.expire_unpaid`.
WAYS_IN = ("endpoint", "job", "later", "event", "command")
NONE_APPLY = re.compile(r"none apply yet \(checked: (.*\S.*)\)")
CAPABILITY = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
PARAM_KEY = re.compile(r"[a-z_][a-z0-9_]*")
PROSE = re.compile(r"prose only \((.*\S.*)\)")
PENDING = re.compile(r"pending \((.*\S.*)\)")


class RegistryError(Exception):
    """docs/rules.md has an entry this parser can't read. `line` is 1-based."""

    def __init__(self, line: int, message: str):
        super().__init__(f"docs/rules.md:{line}: {message}")
        self.line = line
        self.message = message


@dataclass(frozen=True)
class Entry:
    """One rule. `capability` and `params` are its first capability (the only one, for most rules);
    `checks` has every capability with its parameters. A prose-only rule has capability `prose-only`
    and its reason in `reason`; a pending one has what it waits for in `pending`."""

    id: str
    text: str
    capability: str | None
    params: dict[str, Any]
    check: str
    planted: list[str]
    why: str
    line: int
    checks: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    reason: str | None = None
    pending: str | None = None
    # The optional lines after `Why` (plan 08 T9). `entry_points`: the ways in named, as ways_in() names them
    # (`job:orders.send_due`), [] for `none yet` and `none apply yet`, None with no line; `checked`: the ways
    # in a `none apply yet (checked: ...)` line names; `not_applicable`: way in -> why; `lines`: each line's
    # number.
    entry_points: list[str] | None = None
    checked: list[str] | None = None
    not_applicable: dict[str, str] = field(default_factory=dict)
    boundary: str | None = None
    lines: dict[str, int] = field(default_factory=dict)

    @property
    def no_boundary(self) -> bool:
        """`- Boundary: none (<reason>)`: the rule has no edge, so no boundary case is asked for."""
        return self.boundary is not None and self.boundary.startswith("none (")


def code_spans(text: str, line: int) -> list[tuple[int, int, str]]:
    """(start, end, content) of each Markdown code span: a run of n backticks up to the next run of
    exactly n; one space is trimmed from each end when both are there (CommonMark)."""
    spans = []
    i = 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            i += 2
            continue
        if text[i] != "`":
            i += 1
            continue
        run = len(text[i:]) - len(text[i:].lstrip("`"))
        close = re.compile(r"(?<!`)" + "`" * run + r"(?!`)")
        m = close.search(text, i + run)
        if m is None:
            raise RegistryError(
                line, "a code span (`...`) isn't closed. Fix: close it with the same number of backticks."
            )
        content = text[i + run : m.start()]
        if len(content) >= 2 and content[0] == " " and content[-1] == " " and content.strip():
            content = content[1:-1]
        spans.append((i, m.end(), content))
        i = m.end()
    return spans


def _split_outside(text: str, sep: str, line: int) -> list[str]:
    """`text` split at each `sep` that isn't inside a code span or brackets."""
    spans = code_spans(text, line)
    parts, start, depth, i = [], 0, 0, 0
    while i < len(text):
        inside = next((end for s, end, _ in spans if s == i), None)
        if inside is not None:
            i = inside
            continue
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
        elif depth == 0 and text.startswith(sep, i):
            parts.append(text[start:i])
            start = i + len(sep)
            i = start
            continue
        i += 1
    parts.append(text[start:])
    return parts


def _values(text: str, line: int, where: str) -> str | list[str]:
    """One parameter's values: code spans separated by `, `."""
    spans = code_spans(text, line)
    rest = text
    for start, end, _ in reversed(spans):
        rest = rest[:start] + "\0" + rest[end:]
    if not spans or re.fullmatch(r"\0(?:, \0)*", rest) is None:
        raise RegistryError(
            line, f"{where}: its values aren't code spans. Fix: write each like `orders`, separated by `, `."
        )
    values = [content for _, _, content in spans]
    return values[0] if len(values) == 1 else values


def parse_capability(text: str, line: int) -> tuple[list[tuple[str, dict[str, Any]]], str | None]:
    """The Capability bullet: ([(capability, params)], the reason if prose only)."""
    if m := PROSE.fullmatch(text):
        return [("prose-only", {})], m.group(1)
    if text.startswith("prose only"):
        raise RegistryError(line, "a prose-only rule says why. Fix: write `prose only (<the reason>)`.")
    if text == "none":
        return [], None
    out: list[tuple[str, dict[str, Any]]] = []
    for part in _split_outside(text, ", ", line):
        m = re.fullmatch(r"([^ (]+)(?: \((.*)\))?", part)
        if m is None or not CAPABILITY.fullmatch(m.group(1)):
            raise RegistryError(
                line, f"`{part}` isn't a capability. Fix: write it as `rule-test (module `orders`)` or a plain id."
            )
        params: dict[str, Any] = {}
        if m.group(2) is not None:
            for item in _split_outside(m.group(2), "; ", line):
                key, _, value = item.partition(" ")
                if not PARAM_KEY.fullmatch(key) or not value:
                    raise RegistryError(line, f"`{item}` isn't a parameter. Fix: write it as `key `value``.")
                if key in params:
                    raise RegistryError(line, f"the parameter `{key}` is given twice. Fix: keep one.")
                params[key] = _values(value, line, f"the parameter `{key}`")
        out.append((m.group(1), params))
    return out, None


FIX_WAY = (
    "write each way in as its kind and its name: job `orders.send_due`, endpoint `POST /api/orders/{id}/send`, "
    "later `orders.cancel_order.refund`, event `payment.failed` or command `send_due_reminders` (make context "
    "MODULE=<module> lists them)"
)


def _way(text: str, line: int) -> str:
    """`job `orders.send_due`` (or without the backticks) -> `job:orders.send_due`."""
    given = re.fullmatch(rf"`?({'|'.join(sorted(WAYS_IN))}):([^`]+)`?", text.strip())  # as make context prints it
    kind, _, name = (given.group(1), "", given.group(2)) if given else text.strip().partition(" ")
    name = name.strip()
    spans = code_spans(name, line)
    if len(spans) == 1 and spans[0][0] == 0 and spans[0][1] == len(name):
        name = spans[0][2]
    if kind not in WAYS_IN or not name or "`" in name:
        raise RegistryError(line, f"`{text.strip()}` isn't a way in. Fix: {FIX_WAY}.")
    return f"{kind}:{name}"


def _ways(text: str, line: int) -> list[str]:
    """Ways in separated by `; ` or `, ` (outside code spans and brackets)."""
    return [
        _way(part, line) for chunk in _split_outside(text, "; ", line) for part in _split_outside(chunk, ", ", line)
    ]


def _optional(lines: list[str], start: int, rule_id: str) -> tuple[dict[str, Any], int]:
    """The optional lines from `start` (0-based) on: (Entry's fields, how many lines they take)."""
    out: dict[str, Any] = {"not_applicable": {}, "lines": {}}
    j = start
    while j < len(lines):
        name = next((n for n in OPTIONAL if lines[j].startswith(f"- {n}: ")), None)
        if name is None:
            break
        number = j + 1
        if name in out["lines"]:
            raise RegistryError(
                number,
                f"{rule_id}'s `- {name}:` line is given twice (first on line {out['lines'][name]}). Fix: keep one.",
            )
        out["lines"][name] = number
        value = lines[j][len(f"- {name}: ") :].strip()
        if not value:
            raise RegistryError(number, f"{rule_id}'s `- {name}:` line is empty. Fix: write it, or take it out.")
        if name == "Entry points":
            if value == "none yet":
                out["entry_points"] = []
            elif m := NONE_APPLY.fullmatch(value):
                out["entry_points"], out["checked"] = [], _ways(m.group(1), number)
            elif value.startswith("none apply yet"):
                raise RegistryError(
                    number,
                    "`none apply yet` says which ways in were checked. Fix: write `none apply yet (checked: job "
                    "`orders.send_due`, endpoint `POST /api/orders`)`, naming every way in the module has.",
                )
            else:
                out["entry_points"] = _ways(value, number)
        elif name == "Not applicable":
            for part in _split_outside(value, "; ", number):
                m = re.fullmatch(r"(.*?) \((.*)\)", part.strip())
                if m is None or not m.group(2).strip():
                    raise RegistryError(
                        number,
                        f"`{part.strip()}`: a way in the rule doesn't apply to says why. Fix: write it as "
                        "endpoint `GET /api/orders` (read-only: it sends nothing).",
                    )
                out["not_applicable"][_way(m.group(1), number)] = m.group(2).strip()
        elif value == "none" or re.fullmatch(r"none \(\s*\)", value):
            raise RegistryError(
                number,
                "a rule with no boundary says why. Fix: write `none (<why the rule has no edge>)`, or the boundary.",
            )
        else:
            out["boundary"] = value
        j += 1
    return out, j - start


def parse(text: str) -> list[Entry]:
    """Every entry in docs/rules.md, in order. Raises RegistryError at the first line it can't read."""
    lines = text.splitlines()
    entries: list[Entry] = []
    seen: dict[str, int] = {}
    i = 0
    in_fence = False
    while i < len(lines):
        raw = lines[i]
        if raw.startswith("```") or raw.startswith("~~~"):
            in_fence = not in_fence
        if in_fence or not raw.startswith("### "):
            i += 1
            continue
        number = i + 1
        m = HEADING.fullmatch(raw.rstrip())
        if m is None:
            raise RegistryError(
                number, "a `###` heading here is a rule entry, written `### R-ID: the rule`. Fix: write it so."
            )
        rule_id, rule_text = m.group(1), m.group(2)
        if rule_id in seen:
            raise RegistryError(
                number, f"{rule_id} has a second entry (the first is line {seen[rule_id]}). Fix: keep one."
            )
        seen[rule_id] = number
        found: dict[str, str] = {}
        for n, name in enumerate(BULLETS):
            j = i + 1 + n
            prefix = f"- {name}: "
            if j >= len(lines) or not lines[j].startswith(prefix) or not lines[j][len(prefix) :].strip():
                raise RegistryError(
                    j + 1,
                    f"{rule_id}'s entry needs `{prefix.strip()} ...` here (its bullets are "
                    f"{', '.join(BULLETS)}, in that order). Fix: write it, like the entries around it.",
                )
            found[name] = lines[j][len(prefix) :].strip()
        checks, reason = parse_capability(found["Capability"], i + 2)
        planted_text = found["Planted violation"]
        pending = None
        planted: list[str] = []
        if m2 := PENDING.fullmatch(planted_text):
            pending = m2.group(1)
        elif planted_text.startswith("pending"):
            raise RegistryError(i + 4, "a pending rule says what it waits for. Fix: write `pending (<what>)`.")
        elif planted_text not in ("none", "none (prose only)"):
            planted = [p.strip() for p in planted_text.split(", ")]
            bad = [p for p in planted if not re.fullmatch(r"[\w./-]+\.py", p)]
            if bad:
                raise RegistryError(
                    i + 4, f"`{bad[0]}` isn't a planted test's path. Fix: name the file, or write none."
                )
        first = checks[0] if checks else (None, {})
        extra, taken = _optional(lines, i + 1 + len(BULLETS), rule_id)
        entries.append(
            Entry(
                id=rule_id,
                text=rule_text,
                capability=first[0],
                params=first[1],
                check=found["Check"],
                planted=planted,
                why=found["Why"],
                line=number,
                checks=checks,
                reason=reason,
                pending=pending,
                **extra,
            )
        )
        i += 1 + len(BULLETS) + taken
    return entries
