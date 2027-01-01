"""What every stack's `make new-workflow` keeps to: the three kinds of a flow across modules, which steps one may have,
and the line it gets in the module's spec page. How a flow is written is the pack's new_workflow.py. Written by Rekha;
standard library only."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import MODULES, ScaffoldError, is_below, layer_of, module_names  # noqa: E402  # pyright: ignore[reportMissingImports]

KINDS = ("transaction", "later", "external")
STEP = re.compile(r"^([a-z][a-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$")
NAME_LENGTH = 100  # core/later.py's limit for `<module>.<feature>.<handler>`
KIND_WORDS = {
    "transaction": "one transaction: every step commits together, or none does",
    "later": "after the change commits, as later actions",
    "external": "after the change commits, calling an outside service with an idempotency key",
}


@dataclass(frozen=True)
class Argument:
    name: str
    annotation: str  # "" when it isn't a plain value
    positional: bool  # positional-only: passed by position


@dataclass(frozen=True)
class Step:
    module: str
    function: str
    arguments: tuple[Argument, ...]  # the ones without a default, the idempotency key aside
    outside: bool  # it takes an idempotency key

    @property
    def dotted(self) -> str:
        return f"{self.module}.{self.function}"


def named_steps(root: Path, module: str, given: list[str], where: str, public: str) -> list[tuple[str, str]]:
    """(module, function) of each step: each one named once, in a module below the flow's own. `where` and `public`:
    the file a flow inside one module goes in, and the one a module's public functions are in, for the messages."""
    if not given:
        raise ScaffoldError(
            "A flow needs its steps: the lower modules' functions it calls, in order. "
            "Fix: add STEPS=payments.refund,stock.put_back (a flow inside one module needs none: "
            f"write it in the feature's {where})."
        )
    parsed: list[tuple[str, str]] = []
    for text in given:
        match = STEP.match(text)
        if not match:
            raise ScaffoldError(
                f"{text!r} isn't a step. A step is <module>.<function>, a public function of a lower module. "
                "Fix: write it like payments.refund."
            )
        parsed.append((match.group(1), match.group(2)))
    if len(set(parsed)) != len(parsed):
        raise ScaffoldError("A step is named twice. Fix: name each step once.")
    known = module_names(root)
    for step_module, _ in parsed:
        if step_module not in known or not (root / MODULES / step_module).is_dir():
            raise ScaffoldError(
                f"There's no module `{step_module}`. Fix: use one of the modules in architecture/layers.toml."
            )
        if step_module == module:
            raise ScaffoldError(
                f"`{step_module}` is the flow's own module: a step calls a lower module through its {public}. "
                "Fix: call the module's own code from the workflow directly, and name only lower modules in STEPS."
            )
    not_below = sorted({m for m, _ in parsed if not is_below(root, m, module)}, key=lambda m: layer_of(root, m))
    if not_below:
        where = ", ".join(
            f"`{m}` ({'beside' if layer_of(root, m) == layer_of(root, module) else 'above'} `{module}`)"
            for m in not_below
        )
        top = min([module, *not_below], key=lambda m: layer_of(root, m))  # the highest of them: the owner goes above it
        raise ScaffoldError(
            f"A flow's owner sits above every module it calls (R043), and {where} isn't below `{module}`: neither "
            "of two modules in one row may import the other, and a lower one never imports a higher one. "
            f"Fix: name a module above them all (`make new-module NAME={module.removesuffix('s')}_flows ABOVE={top}`) "
            "and make the flow there, or move a module in architecture/layers.toml with a decision."
        )
    return parsed


def check_kind(kind: str, steps: list[Step], key: str) -> None:
    """`key`: the argument a function of an outside service takes, as this stack writes it."""
    outside = [s.dotted for s in steps if s.outside]
    if kind != "external" and outside:
        raise ScaffoldError(
            f"{', '.join(outside)} takes `{key}`, so it calls an outside service, and a call made again "
            "must not act twice. Fix: KIND=external, whose handler passes its key on."
        )
    if asked := [s.dotted for s in steps if s.module == "ai"]:
        raise ScaffoldError(
            f"{', '.join(asked)} asks an AI, which has no kind here: it is asked outside a transaction, and what comes "
            "back is saved after. Fix: write that later action by hand, as the add-ai-job skill shows."
        )
    if kind == "external" and not outside:
        names = ", ".join(s.dotted for s in steps)
        raise ScaffoldError(
            f"KIND=external is for a step that calls an outside service, and none of {names} takes "
            f"`{key}`, the key that makes a call made again act once. Fix: give the step that calls the "
            f"service the argument `{key}` and pass it to its adapter, or use KIND=later if every step is local."
        )


def spec_line(kind: str, module: str, feature: str, steps: list[Step], file: str) -> str:
    return (
        f"- Flow `{feature}` ({KIND_WORDS[kind]}; `{MODULES.as_posix()}/{module}/{feature}/{file}`). "
        f"Steps: {', '.join(s.dotted for s in steps)}. Fill in: what it does, in plain words, and what happens "
        "when a step keeps failing."
    )


def add_spec_line(text: str, line: str) -> str:
    """The line at the end of the page's "What it does" part (at the end of the page if it has none)."""
    lines = text.rstrip("\n").split("\n")
    start = next((i for i, x in enumerate(lines) if x.strip() == "## What it does"), None)
    if start is None:
        return "\n".join([*lines, "", line]) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    at = end
    while at - 1 > start and not lines[at - 1].strip():
        at -= 1
    added = [line] if lines[at - 1].startswith("- ") else ["", line]
    after = [""] if at < len(lines) else []
    return "\n".join([*lines[:at], *added, *after, *lines[end:]]) + "\n"
