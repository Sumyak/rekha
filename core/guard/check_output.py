"""What a failed fast check said, for the Stop hook (R-DONE, 2026-12-19, try 3): the step that failed first,
then the end of what that step printed, without the lines the stack calls noise.

It reads the ladder's own lines (`running  <step>: …`, `ok  <step>`, `skipped  <step>`, `FAILED  <step>  1.2s
(exit 1)`, and for a step that couldn't start `FAILED  <step>: …` or `NOT RUN  <step>: …`). Output in
another shape is shown as its last lines."""

from __future__ import annotations

import re
from dataclasses import dataclass

TAIL_LINES = 40
TAIL_CHARS = 4000

# a step that ran may have left the line before it open (no newline), so its line may start further in
_STOPPED = re.compile(r"(?:FAILED|NOT RUN)\s+([\w.-]+)\s+[\d.]+s\s+\(exit .*|^(?:FAILED|NOT RUN)\s+([\w.-]+):\s.*")
_DONE = re.compile(r"^(?:ok|skipped)\s{2,}[\w.-]+")


@dataclass(frozen=True)
class Failure:
    """`step`: the ladder's line naming the step that stopped the run ("" when there is none), `name`: that step.
    `ran`: whether it started, so its failure is its own. `shown`: the end of what it printed."""

    step: str
    ran: bool
    shown: str
    name: str = ""


def _quiet(lines: list[str], noise: tuple[str, ...]) -> list[str]:
    """`lines` without the noise: each line holding one of its texts, the file name printed right above it
    (a linter's heading), and the blank lines that leaves in a row."""
    out: list[str] = []
    for line in lines:
        if any(text in line for text in noise):
            if out and out[-1].startswith("/"):
                out.pop()
        elif line.strip() or (out and out[-1].strip()):
            out.append(line)
    return out


def _tail(lines: list[str]) -> str:
    return "\n".join("\n".join(lines).strip("\n").splitlines()[-TAIL_LINES:])[-TAIL_CHARS:]


def read(output: str, noise: tuple[str, ...] = ()) -> Failure:
    lines = _quiet(output.splitlines(), tuple(n for n in noise if n))
    # the last such line is the ladder's: it stops there, so a check that prints one like it came before
    for at in range(len(lines) - 1, -1, -1):
        m = _STOPPED.search(lines[at])
        if m is None:
            continue
        body = [*lines[:at], lines[at][: m.start()]]
        name = m.group(1) or m.group(2)
        began = f"running  {name}:"
        start = next((i + 1 for i in range(at - 1, -1, -1) if lines[i].startswith(began)), None)
        if start is not None:
            return Failure(m.group(), True, _tail(body[start:]), name)
        start = next((i + 1 for i in range(at - 1, -1, -1) if _DONE.match(lines[i])), 0)
        return Failure(m.group(), m.group(1) is not None, _tail(body[start:]), name)  # an exit code: it ran
    return Failure("", True, _tail(lines))
