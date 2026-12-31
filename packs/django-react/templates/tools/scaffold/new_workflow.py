#!/usr/bin/env python3
"""make new-workflow MODULE=orders NAME=cancel_order KIND=later STEPS=payments.refund,stock.put_back

A flow across modules, in one of the three kinds (`core`'s AGENTS.md has them):
  transaction  every step is a local write in a lower module: one function, one `transaction.atomic()`;
  later        something local must happen after the change commits, reliably: a later action per step;
  external     a step calls an outside service: the same, and that step's handler passes its `key` on as the
               provider's idempotency key. A step whose function takes `idempotency_key` is such a step.

Where each thing lives, one answer:
  <feature>/endpoint.py   per feature: parse the request, check who is asking, return the answer
  <feature>/service.py    per feature: the entry point of the use case; it calls workflow.py
  <feature>/logic.py      per feature: pure business decisions
  <feature>/workflow.py   per feature, only when needed: coordinates several modules, or records later actions
  adapters.py             per module: outside services
  tasks.py                per module: background jobs
  handlers.py             per module: subscribers to other modules' events

Writes backend/modules/<module>/<name>/workflow.py and tests/test_workflow.py, whose tests start red and say
what to fill in. If the feature isn't there it is made first, exactly as `make new-feature` makes it; if it is,
nothing else in it changes. A line for the flow goes into docs/spec/<module>.md. A flow's owner sits above every
module it calls (R043): a step in a peer module, or one above, is refused with both ways out.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import ast
import importlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent))
from new_feature import create as create_feature  # noqa: E402
from scaffold_common import (  # noqa: E402
    API_FILE,
    MODULES,
    RESERVED_FEATURES,
    ROOT,
    ROUTERS_BEGIN,
    ROUTERS_END,
    ScaffoldError,
    check_block,
    check_free,
    check_name,
    fail,
    fill,
    has_jobs,
    is_below,
    layer_of,
    module_names,
    shape_text,
    text_bytes,
    title,
    write_new,
)

KINDS = ("transaction", "later", "external")
KEY_ARGUMENT = "idempotency_key"
STEP = re.compile(r"^([a-z][a-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$")
NAME_LENGTH = 100  # core/later.py's limit for `<module>.<feature>.<handler>`
LINE = 120
# Annotations copied from a step's function onto the flow's: plain values, the kind a later action may keep.
PLAIN = {"int", "str", "bool", "float", "None"}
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
    arguments: tuple[Argument, ...]  # the ones without a default, `idempotency_key` aside
    outside: bool  # it takes `idempotency_key`

    @property
    def dotted(self) -> str:
        return f"{self.module}.{self.function}"


def _context_stack(root: Path) -> Any:
    """tools/context_stack.py, the one reader of a module's public names. By name: it sits one folder up."""
    tools = str(root / "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    return importlib.import_module("context_stack")


def _function(root: Path, entry: dict[str, Any]) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """The definition a public name points at (followed one hop when api.py re-exports it), or None."""
    if not entry.get("sure"):
        return None
    try:
        tree = ast.parse((root / str(entry["source"])).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return None
    real = entry.get("real") or entry["name"]
    return next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == real), None
    )


def _arguments(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[list[Argument], bool]:
    """The arguments a call must give (no default), and whether the function takes an idempotency key."""
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    found: list[Argument] = []
    named = [(a, d, i < len(args.posonlyargs)) for i, (a, d) in enumerate(zip(positional, defaults, strict=True))]
    named += [(a, d, False) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)]
    takes_key = False
    for arg, default, by_position in named:
        if arg.arg == KEY_ARGUMENT:
            takes_key = True
            continue
        if default is not None or arg.arg in ("self", "cls"):
            continue
        annotation = ast.unparse(arg.annotation) if arg.annotation is not None else ""
        if not set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", annotation)) <= PLAIN or not annotation:
            annotation = ""
        found.append(Argument(arg.arg, annotation, by_position))
    return found, takes_key


def read_steps(root: Path, module: str, kind: str, given: list[str]) -> list[Step]:
    """Each step checked against the layer map and the module's public names. Every refusal is raised before a
    file is written."""
    if not given:
        raise ScaffoldError(
            "A flow needs its steps: the lower modules' functions it calls, in order. "
            "Fix: add STEPS=payments.refund,stock.put_back (a flow inside one module needs no workflow.py: "
            "write it in the feature's service.py)."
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
                f"`{step_module}` is the flow's own module: a step calls a lower module through its api.py. "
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
    stack = _context_stack(root)
    steps: list[Step] = []
    for step_module, function in parsed:
        public = {str(e["name"]): e for e in stack.public_api(root, step_module)}
        if function not in public or function.startswith("_"):
            names = ", ".join(sorted(n for n in public if not n.startswith("_"))) or "none yet"
            raise ScaffoldError(
                f"`{function}` isn't a public name of `{step_module}` (its api.py offers: {names}). "
                f"Fix: name one of those, or add `{function}` to backend/modules/{step_module}/api.py first."
            )
        node = _function(root, public[function])
        if not isinstance(node, ast.FunctionDef):
            # Its arguments, and whether it takes an idempotency key, come from its definition: without one the
            # call would be written with no arguments and an outside step taken for a local one.
            what = "an async function" if isinstance(node, ast.AsyncFunctionDef) else "a function this can read"
            raise ScaffoldError(
                f"`{step_module}.{function}` isn't {what}: a step is a plain function, defined in "
                f"backend/modules/{step_module}/api.py or imported there straight from the file that defines it. "
                f"Fix: import `{function}` in api.py from the file that defines it, or name a plain function."
            )
        arguments, outside = _arguments(node)
        steps.append(Step(step_module, function, tuple(arguments), outside))
    _check_kind(kind, steps)
    return steps


def _check_kind(kind: str, steps: list[Step]) -> None:
    outside = [s.dotted for s in steps if s.outside]
    if kind != "external" and outside:
        raise ScaffoldError(
            f"{', '.join(outside)} takes `{KEY_ARGUMENT}`, so it calls an outside service, and a call made again "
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
            f"`{KEY_ARGUMENT}`, the key that makes a call made again act once. Fix: give the step that calls the "
            f"service `*, {KEY_ARGUMENT}: str` and pass it to its adapter, or use KIND=later if every step is local."
        )


def _handler_names(feature: str, steps: list[Step]) -> list[str]:
    """A step's handler is named after its function; by module and function where two steps share a name, or
    where the name is taken in workflow.py (the flow's function, the decorator, a module it calls)."""
    functions = [s.function for s in steps]
    taken = {feature, "record", "later", *(s.module for s in steps)}
    return [
        f"{s.module}_{s.function}" if functions.count(s.function) > 1 or s.function in taken else s.function
        for s in steps
    ]


def _check_names(kind: str, feature: str, steps: list[Step]) -> None:
    """No name in workflow.py may hide another where the generated code uses it: the flow's function, a handler or
    an argument named like an import (`transaction`, `later`, a module the flow calls) or like a handler."""
    named = {"transaction": "django's `transaction`"} if kind == "transaction" else {"later": "core's `later`"}
    named |= {s.module: f"the `{s.module}` module's api" for s in steps}
    if feature in named:
        raise ScaffoldError(
            f"The flow's function would be called `{feature}`, which would hide {named[feature]} in workflow.py. "
            "Fix: choose another NAME for the feature."
        )
    named[feature] = "the flow's function"
    if kind != "transaction":
        for step, handler in zip(steps, _handler_names(feature, steps), strict=True):
            if handler in named:
                raise ScaffoldError(
                    f"`{step.dotted}`'s handler would be called `{handler}`, which is already {named[handler]} in "
                    "workflow.py. Fix: choose another NAME, or rename the step's function in its module."
                )
            named[handler] = f"the handler for `{step.dotted}`"
    for step in steps:
        for argument in step.arguments:
            if argument.name in named:
                raise ScaffoldError(
                    f"`{step.dotted}` takes an argument called `{argument.name}`, which would hide "
                    f"{named[argument.name]} inside workflow.py. Fix: rename that argument."
                )


def _check_test_names(source: str) -> None:
    """The generated tests' top-level names: a module the flow calls must not share one with what the file
    defines or imports (a module called `workflow`, say)."""
    seen: set[str] = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [(a.asname or a.name).split(".")[0] for a in node.names]
        elif isinstance(node, ast.FunctionDef | ast.ClassDef):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        else:
            names = []
        for name in names:
            if name in seen:
                raise ScaffoldError(
                    f"`{name}` would name two things in the flow's generated tests (a module the flow calls, and "
                    "a name the tests use). Fix: name the flow's steps from modules with other names, or write "
                    "the flow by hand."
                )
            seen.add(name)


# --- writing the code ----------------------------------------------------------------------------------------------


def import_block(lines: list[str]) -> str:
    """Import lines in the order the repo's linter keeps (isort's sections; `import x` before `from x import`)."""
    froms: dict[str, set[str]] = {}
    plain: set[str] = set()
    for line in lines:
        if line.startswith("from "):
            module, _, names = line[5:].partition(" import ")
            froms.setdefault(module, set()).update(n.strip() for n in names.split(","))
        else:
            plain.add(line[7:])

    def section(module: str) -> int:
        top = module.split(".")[0]
        return 0 if top in sys.stdlib_module_names else 2 if top in ("config", "modules", "seed") else 1

    def member_key(name: str) -> tuple[int, str]:
        bare = name.split(" as ")[0]
        kind = 0 if bare.isupper() else 1 if bare[:1].isupper() else 2
        return kind, bare.lower()

    blocks: list[str] = []
    for number in range(3):
        out = [f"import {m}" for m in sorted((m for m in plain if section(m) == number), key=str.lower)]
        for module in sorted((m for m in froms if section(m) == number), key=str.lower):
            out.append(f"from {module} import {', '.join(sorted(froms[module], key=member_key))}")
        if out:
            blocks.append("\n".join(out))
    return "\n\n".join(blocks)


def _wrapped(head: str, items: list[str], tail: str, indent: str = "") -> str:
    """`head(a, b)tail` on one line when it fits, else one item a line, as the formatter writes it."""
    one = f"{indent}{head}{', '.join(items)}{tail}"
    if len(one) <= LINE or not items:
        return one
    inner = indent + "    "
    return f"{indent}{head}\n" + "".join(f"{inner}{item},\n" for item in items) + f"{indent}{tail.lstrip()}"


def _parameters(arguments: list[Argument], key: bool) -> list[str]:
    params = ["*", "key: str"] if key else (["*"] if arguments else [])
    return params + [f"{a.name}: {a.annotation}" if a.annotation else a.name for a in arguments]


def _merged(steps: list[Step]) -> list[Argument]:
    seen: dict[str, Argument] = {}
    for step in steps:
        for argument in step.arguments:
            seen.setdefault(argument.name, argument)
    return list(seen.values())


def _call(step: Step, *, key: bool, indent: str) -> str:
    """The step's call, wrapped as the formatter writes it when it is longer than a line."""
    given = [a.name if a.positional else f"{a.name}={a.name}" for a in step.arguments]
    if key:
        given.append(f"{KEY_ARGUMENT}=key")
    return _wrapped(f"{step.dotted}(", given, ")", indent=indent)


def _api_imports(steps: list[Step]) -> list[str]:
    return [f"from modules.{m} import api as {m}" for m in dict.fromkeys(s.module for s in steps)]


def workflow_source(kind: str, module: str, feature: str, steps: list[Step]) -> str:
    tokens = {"TITLE": title(feature), "FEATURE": feature, "MODULE": module}
    arguments = _merged(steps)
    if kind == "transaction":
        tokens["IMPORTS"] = import_block(["from django.db import transaction", *_api_imports(steps)])
        tokens["FUNCTION"] = _wrapped(f"def {feature}(", _parameters(arguments, key=False), ") -> None:")
        tokens["CALLS"] = "\n".join(_call(s, key=False, indent="        ") for s in steps)
        return fill(shape_text("workflow", "transaction.py"), tokens)
    handlers = _handler_names(feature, steps)
    blocks = []
    for step, handler in zip(steps, handlers, strict=True):
        outside = ", outside=True" if step.outside else ""
        when = "after the commit; `key` is its idempotency key" if step.outside else "after the commit"
        blocks.append(
            f'\n\n@later("{module}.{feature}.{handler}"{outside})\n'
            + _wrapped(f"def {handler}(", _parameters(list(step.arguments), key=True), ") -> None:")
            + f'\n    """`{step.dotted}`, {when}."""\n{_call(step, key=step.outside, indent="    ")}\n'
        )
    tokens["IMPORTS"] = import_block(["from modules.core.api import later", *_api_imports(steps)])
    tokens["HANDLERS"] = "".join(blocks)
    tokens["FUNCTION"] = _wrapped(f"def {feature}(", _parameters(arguments, key=True), ") -> None:")
    records = []
    for step, handler in zip(steps, handlers, strict=True):
        given = ["key=key", *(f"{a.name}={a.name}" for a in step.arguments)]
        records.append(_wrapped(f"{handler}.record(", given, ")", indent="    "))
    tokens["RECORDS"] = "\n".join(records)
    return fill(shape_text("workflow", f"{kind}.py"), tokens)


ORGANISATION = '''

@pytest.fixture(autouse=True)
def organisation() -> Iterator[Organisation]:
    """Where organisations share the app, rows and later actions belong to one: each test runs inside its scope."""
    shop = Organisation.objects.create(name="Test organisation")
    with scoped(shop):
        yield shop
'''
ORGANISATION_IMPORTS = [
    "from collections.abc import Iterator",
    "from modules.accounts.api import Organisation",
    "from modules.core.api import scoped",
]


def _list(name: str, items: list[str]) -> str:
    return _wrapped(f"{name} = [", items, "]")


def test_source(root: Path, kind: str, module: str, feature: str, steps: list[Step]) -> str:
    organisations = (root / MODULES / "core" / "scoping.py").exists()
    tokens = {"TITLE": title(feature), "FEATURE": feature, "MODULE": module}
    tokens["ORGANISATION"] = ORGANISATION if organisations else ""
    imports = [
        "from typing import Any",
        "import pytest",
        f"from modules.{module}.{feature} import workflow",
        *_api_imports(steps),
        *(ORGANISATION_IMPORTS if organisations else []),
    ]
    if kind == "transaction":
        tokens["IMPORTS"] = import_block(imports)
        tokens["STEPS"] = _list("STEPS", [f'({s.module}, "{s.function}")' for s in steps])
        tokens["NAMES"] = _list("NAMES", [f'"{s.dotted}"' for s in steps])
        return fill(shape_text("workflow", "test_transaction.py"), tokens)
    imports += [
        "from datetime import timedelta",
        "import time_machine",
        "from django.db import transaction",
        "from modules.core.api import now",
    ]
    if kind == "external":
        imports.append("from modules.core.api import Permanent")
        # The key a handler is given (core/later.py): `<name>:<key>`, with the organisation in front where
        # organisations share the app. The test expects all of it.
        prefix = "org{organisation.pk}:" if organisations else ""
        tokens["ORGANISATION_ARGUMENT"] = ", organisation" if organisations else ""
        tokens["SENT_KEY"] = 'f"' + prefix + '{handler.name}:{KEY}"'
    tokens["IMPORTS"] = import_block(imports)
    handlers = _handler_names(feature, steps)
    rows = {s.dotted: f'(workflow.{h}, {s.module}, "{s.function}")' for s, h in zip(steps, handlers, strict=True)}
    tokens["ACTIONS"] = _list("ACTIONS", list(rows.values()))
    text = shape_text("workflow", f"test_{kind}.py")
    if kind == "external":
        local = [rows[s.dotted] for s in steps if not s.outside]
        split = [_list("OUTSIDE", [rows[s.dotted] for s in steps if s.outside])]
        if local:
            split.append(_list("LOCAL", local))
            text = text.replace("@LOCAL_BEGIN@\n", "\n\n").replace("@LOCAL_END@\n", "\n")
        else:  # an empty parameter list is a skipped test, and a skip is refused: the test isn't written
            text = re.sub(r"@LOCAL_BEGIN@\n.*?@LOCAL_END@", "", text, flags=re.S)
        tokens["SPLIT"] = "\n".join(split)
    return fill(text, tokens)


def spec_line(kind: str, module: str, feature: str, steps: list[Step]) -> str:
    return (
        f"- Flow `{feature}` ({KIND_WORDS[kind]}; `backend/modules/{module}/{feature}/workflow.py`). "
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


def create(root: Path, module: str, name: str, kind: str, given: list[str]) -> list[Path]:
    """Write the flow (and its feature, if it isn't there). Everything that could refuse is checked first."""
    if kind not in KINDS:
        raise ScaffoldError(f"KIND={kind} isn't one of the three kinds. Fix: KIND={', KIND='.join(KINDS)}.")
    if module not in module_names(root) or not (root / MODULES / module).is_dir():
        raise ScaffoldError(
            f"There's no module `{module}`. Fix: make it first with `make new-module NAME={module}`, "
            "or use one of the modules in architecture/layers.toml."
        )
    check_name(name, "feature", reserved=RESERVED_FEATURES)
    if kind != "transaction" and not has_jobs(root):
        raise ScaffoldError(
            f"KIND={kind} records later actions, which run on background jobs, and this product has none. "
            "This flow needs background jobs. Ask the owner. Fix: if every step is a local write, use "
            "KIND=transaction; if a step must happen after the change, or calls an outside service, the owner "
            "decides whether the product gets background jobs."
        )
    steps = read_steps(root, module, kind, given)
    for step, handler in zip(steps, _handler_names(name, steps), strict=True):
        if kind != "transaction" and len(f"{module}.{name}.{handler}") > NAME_LENGTH:
            raise ScaffoldError(
                f"The later action `{module}.{name}.{handler}` would be longer than {NAME_LENGTH} characters, the "
                "limit for a name (it is part of the key sent to a provider). Fix: a shorter feature name."
            )
        if any(a.name == "key" for a in step.arguments):
            raise ScaffoldError(
                f"`{step.dotted}` takes an argument called `key`, which a flow's handler already takes. "
                "Fix: rename that argument."
            )
    folder = MODULES / module / name
    spec = Path("docs/spec") / f"{module}.md"
    if not (root / spec).is_file():
        raise ScaffoldError(f"{spec.as_posix()} is missing. Fix: restore the module's spec page first.")
    flow_files = [folder / "workflow.py", folder / "tests" / "test_workflow.py"]
    exists = (root / folder).exists()
    if exists:
        check_free(root, flow_files)
    else:
        check_block(root, API_FILE, ROUTERS_BEGIN, ROUTERS_END)
    _check_names(kind, name, steps)
    workflow = workflow_source(kind, module, name, steps)
    tests = test_source(root, kind, module, name, steps)
    _check_test_names(tests)
    written = [] if exists else create_feature(root, module, name)
    written.append(write_new(root, flow_files[0], workflow))
    written.append(write_new(root, flow_files[1], tests))
    page = root / spec
    page.write_bytes(text_bytes(add_spec_line(page.read_text(encoding="utf-8"), spec_line(kind, module, name, steps))))
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a flow across modules in one of the three kinds.")
    parser.add_argument("module", help="the module that owns the flow, above every module it calls")
    parser.add_argument("name", help="the feature it belongs to, like cancel_order (made if it isn't there)")
    parser.add_argument("--kind", required=True, help="transaction, later or external")
    parser.add_argument("--steps", default="", help="the lower modules' functions it calls, like payments.refund")
    args = parser.parse_args(argv)
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    try:
        files = create(ROOT, args.module, args.name, args.kind, steps)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    print(f"Added a line for the flow to docs/spec/{args.module}.md.")
    print(
        "Next: fill in the generated tests and see them fail (pytest names what each needs), then call "
        f"workflow.{args.name} from the feature's service.py."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
