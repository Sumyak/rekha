#!/usr/bin/env python3
"""make new-workflow MODULE=orders NAME=cancel_order KIND=later STEPS=payments.refund,stock.putBack

A flow across modules, in one of the three kinds (`core`'s AGENTS.md has them):
  transaction  every step is a local write in a lower module: one function, in its caller's transaction;
  later        something local must happen after the change commits, reliably: a later action per step;
  external     a step calls an outside service: the same, and that step's handler passes its `key` on as the
               provider's idempotency key. A step whose function takes `idempotencyKey` is such a step.

Where each thing lives, one answer:
  <feature>/endpoint.ts   per feature: parse the request, check who is asking, return the answer
  <feature>/service.ts    per feature: the entry point of the use case; it calls workflow.ts
  <feature>/logic.ts      per feature: pure business decisions
  <feature>/workflow.ts   per feature, only when needed: coordinates several modules, or records later actions
  adapters.ts             per module: outside services
  tasks.ts                per module: background jobs
  handlers.ts             per module: subscribers to other modules' events

Writes backend/modules/<module>/<name>/workflow.ts and tests/workflow.test.ts, whose tests start red and say what to
fill in. If the feature isn't there it is made first, as `make new-feature` makes it. A line for the flow goes into
docs/spec/<module>.md. A flow's owner sits above every module it calls (R043): a step in a peer module, or one above, is
refused with both ways out.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from flow_rules import (  # noqa: E402
    KINDS,
    NAME_LENGTH,
    Argument,
    Step,
    add_spec_line,
    check_kind,
    named_steps,
    spec_line,
)
from new_feature import create as create_feature  # noqa: E402
from scaffold_common import (  # noqa: E402
    APP_FILE,
    KEYWORDS,
    MODULES,
    RESERVED_FEATURES,
    ROOT,
    ROUTES_BEGIN,
    ROUTES_END,
    ScaffoldError,
    check_block,
    check_free,
    check_name,
    const,
    fail,
    fill,
    has_jobs,
    module_names,
    shape_text,
    text_bytes,
    tidy,
    title,
    write_new,
)

sys.path.append(str(Path(__file__).resolve().parents[1]))
import context_stack  # noqa: E402
import tsfacts  # noqa: E402  (tools/checks, which context_stack.py adds to the path)

KEY_ARGUMENT = "idempotencyKey"
PLAIN = re.compile(r"(?:number|string|boolean)(?:\s*\|\s*(?:number|string|boolean))*")  # what a later action may keep
OUTSIDE = """

 *
 * A step that calls an outside service (`outside: true`) passes the action's `key` on as the provider's idempotency
 * key, as it is, so a call made again after a crash acts once. For a provider that takes no such key add
 * `idempotent: false`: an unclear result then waits for a person, and nothing calls the provider again."""


def read_steps(root: Path, module: str, kind: str, given: list[str]) -> list[Step]:
    """Each step checked against the layer map and the module's public names. Every refusal comes before a file is
    written. A step's `db` is an argument called `db`, by its type, whatever the function calls it."""
    steps: list[Step] = []
    for step_module, function in named_steps(root, module, given, "service.ts", "api.ts"):
        public = {str(e["name"]): e for e in context_stack.public_api(root, step_module)}
        if function not in public:
            raise ScaffoldError(
                f"`{function}` isn't a public name of `{step_module}` (its api.ts offers: {', '.join(public) or 'none yet'}). "  # noqa: E501
                f"Fix: name one of those, or export `{function}` from backend/modules/{step_module}/api.ts first."
            )
        entry = public[function]
        made = tsfacts.read(root, [str(entry["source"])]).get(str(entry["source"]), tsfacts.NOTHING)["defines"]
        params = made.get(str(entry["real"]), {}).get("params")
        if params is None:
            raise ScaffoldError(
                f"`{step_module}.{function}` isn't a function this can read. Fix: define it in "
                f"backend/modules/{step_module}/api.ts, or export it there straight from the file that defines it."
            )
        arguments, outside = [], False
        for each in params:
            if KEY_ARGUMENT in each["name"] + each["type"]:
                outside = True
            elif each["type"] == "Db":
                arguments.append(Argument("db", "Db", True))
            elif not each["optional"]:
                plain = PLAIN.fullmatch(each["type"])
                name = each["name"] if re.fullmatch(r"[\w$]+", each["name"]) else "given"
                arguments.append(Argument(name, each["type"] if plain else "", True))
        steps.append(Step(step_module, function, tuple(arguments), outside))
    try:
        check_kind(kind, steps, KEY_ARGUMENT)
    except tsfacts.NoTypeScript as e:
        raise ScaffoldError(str(e)) from None
    return steps


def fields(step: Step) -> list[Argument]:
    """What a step is given, its `db` aside."""
    return [a for a in step.arguments if a.annotation != "Db"]


def handler_names(flow: str, steps: list[Step]) -> list[str]:
    """A step's handler is named after its function; by module and function where that name is taken in the file."""
    functions = [s.function for s in steps]
    taken = {flow, "later", "db", "key", "given", *(const(s.module) for s in steps)}
    return [
        const(f"{s.module}_{s.function}") if functions.count(s.function) > 1 or s.function in taken else s.function
        for s in steps
    ]


def typed(arguments: list[Argument]) -> str:
    return "; ".join(f"{a.name}: {a.annotation or 'unknown'}" for a in {a.name: a for a in arguments}.values())


def call(step: Step, source: str = "") -> str:
    """The step's call; `source`: where its values are, like `given.`."""
    given = [a.name if a.annotation == "Db" else f"{source}{a.name}" for a in step.arguments]
    if step.outside:
        given.append(f"{{ {KEY_ARGUMENT}: key }}")
    return f"await {const(step.module)}.{step.function}({', '.join(given)});"


def workflow_source(kind: str, module: str, feature: str, steps: list[Step]) -> str:
    flow = const(feature)
    names = ["type Db"] + ([] if kind == "transaction" else ["later"])
    imports = [f'import {{ {", ".join(names)} }} from "#modules/core/api.ts";']
    imports += [f'import * as {const(m)} from "#modules/{m}/api.ts";' for m in dict.fromkeys(s.module for s in steps)]
    every = typed([a for s in steps for a in fields(s)])
    given = f", given: {{ {every} }}" if every else ""
    tokens = {"TITLE": title(feature), "CONST": flow, "IMPORTS": "\n".join(sorted(imports))}
    if kind == "transaction":
        calls = "\n".join(f"  {call(s, 'given.')}" for s in steps)
        tokens["FLOW"] = f"export async function {flow}(db: Db{given}): Promise<void> {{\n{calls}\n}}"
        return fill(shape_text("workflow", "transaction.ts"), tokens)
    handlers, records = [], []
    for step, name in zip(steps, handler_names(flow, steps), strict=True):
        own = [a.name for a in fields(step)]
        taken = ", ".join([*(["key"] if step.outside else []), *own])
        types = "; ".join(["key: string", *([typed(fields(step))] if own else [])])
        unpacked = f"{{ {taken} }}: {{ {types} }}" if taken else f"_: {{ {types} }}"
        needs_db = any(a.annotation == "Db" for a in step.arguments)
        params = unpacked if step.outside else f"{'db' if needs_db else '_db'}, {unpacked}" if taken or needs_db else ""
        when = "after the commit; `key` is its idempotency key" if step.outside else "after the commit"
        handlers.append(
            f"/** `{step.dotted}`, {when}. */\n"
            f'export const {name} = later("{module}.{feature}.{name}", {{{" outside: true " if step.outside else ""}}}, '  # noqa: E501
            f"async ({params}) => {{\n  {call(step)}\n}});"
        )
        records.append(f"  await {name}.record(db, key, {{ {', '.join(f'{a}: given.{a}' for a in own)} }});")
    tokens["HANDLERS"] = "\n\n".join(handlers)
    tokens["FLOW"] = (
        f"export async function {flow}(db: Db, key: string{given}): Promise<void> {{\n" + "\n".join(records) + "\n}"
    )
    tokens["OUTSIDE"] = OUTSIDE.removeprefix("\n") if kind == "external" else ""
    return fill(shape_text("workflow", "later.ts"), tokens)


SCOPE = {
    True: "let own = 0;\nbeforeEach(async () => {\n  own = await organisation();\n});\n"
    "const inside = <T>(work: (db: Db) => Promise<T>) => scoped(own, work);\n",
    False: "const inside = transaction;\n",
}
ROLLED_BACK = """test("a change that fails leaves nothing of the flow", async () => {{
  const before = await effects();
  await expect(
    inside(async (db) => {{
      {start};
      throw new Error("the change failed");
    }}),
  ).rejects.toThrow("the change failed");
  {after}
}});"""
ONCE = """test("the same change twice, and every action run twice, does the work once", async () => {{
  const before = await effects();
  await inside(async (db) => {{
    {prepared}
    await {flow}(db, KEY{given});
    await {flow}(db, KEY{given});
  }});
  for (const name of NAMES) await runLater(name);
  const once = await effects();
  expect(once).not.toEqual(before);
  for (const name of NAMES) await runLater(name);
  expect(await effects()).toEqual(once);
  expect((await statuses()).flat()).toEqual(NAMES.map(() => "done"));
}});"""
CRASH = """test("an outside call made again after a crash passes the same key and acts once", async () => {{
  const before = await effects();
  await inside(async (db) => {start});
  for (const name of OUTSIDE) await runLater(name, {{ crash: true }});
  const once = await effects();
  expect(once).not.toEqual(before);
  for (const name of OUTSIDE) await runLater(name);
  expect(await effects()).toEqual(once);
}});"""


def test_source(root: Path, kind: str, module: str, feature: str, steps: list[Step]) -> str:
    flow = const(feature)
    many = "export function scoped" in (root / MODULES / "core" / "db.ts").read_text(encoding="utf-8")
    takes = any(fields(s) for s in steps)
    names = handler_names(flow, steps)
    setup = [*(["organisation"] if many else []), *(["laterActions", "runLater"] if kind != "transaction" else [])]
    imports = [
        f'import {{ {"beforeEach, " if many else ""}expect, test }} from "vitest";\n',
        f'import {{ type Db, {"scoped" if many else "transaction"} }} from "#modules/core/api.ts";',
        *([f'import {{ {", ".join(sorted(setup))} }} from "#tests/setup.ts";'] if setup else []),
        f'\nimport {{ {flow} }} from "../workflow.ts";',
    ]
    key = "" if kind == "transaction" else ", KEY"
    outside = [f'"{module}.{feature}.{n}"' for s, n in zip(steps, names, strict=True) if s.outside]
    start = f"await {flow}(db{key}{', await given(db)' if takes else ''})"
    scope = SCOPE[many]
    if kind == "transaction":
        tests = [ROLLED_BACK.format(start=start, after="expect(await effects()).toEqual(before);")]
    else:
        listed = ", ".join(f'"{module}.{feature}.{n}"' for n in names)
        scope += f'\nconst NAMES = [{listed}];\nconst KEY = "test:1"; // the key the change records them under, like `order:${{order.id}}`\n'  # noqa: E501
        scope += "const statuses = () =>\n  Promise.all(NAMES.map(async (name) => (await laterActions(name)).map(({ status }) => status)));\n"  # noqa: E501
        tests = [
            ROLLED_BACK.format(
                start=start,
                after="expect(await effects()).toEqual(before);\n  expect((await statuses()).flat()).toEqual([]);",
            ),
            ONCE.format(
                flow=flow,
                prepared="const values = await given(db);" if takes else "",
                given=", values" if takes else "",
            ),
        ]
        if outside:
            scope += f"const OUTSIDE = [{', '.join(outside)}];\n"
            tests.append(CRASH.format(start=start.removeprefix("await ")))
    text = shape_text("workflow", "workflow.test.ts")
    if not takes:
        text = re.sub(r"/\*\* The rows the flow needs.*?\n(?=/\*\*)", "", text, flags=re.DOTALL)
    seen = (
        " For an\n * outside service, what its fake did is part of it: `[...(Provider.build() as FakeProvider).done]`."
        if outside
        else ""
    )
    return fill(text, {
        "SEEN": seen,
        "TITLE": title(feature), "IMPORTS": "\n".join(imports), "SCOPE": scope, "CONST": flow,
        "GIVEN": "1" if kind == "transaction" else "2", "TESTS": "\n\n".join(tests),
    })  # fmt: skip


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
    try:
        steps = read_steps(root, module, kind, given)
    except tsfacts.NoTypeScript as e:
        raise ScaffoldError(str(e)) from None
    flow = const(name)
    if flow in {"later", "db", "key", "given", *(const(s.module) for s in steps)}:
        raise ScaffoldError(
            f"The flow's function would be called `{flow}`, which workflow.ts needs. Fix: choose another NAME."
        )
    for step, handler in zip(steps, handler_names(flow, steps), strict=True):
        if kind != "transaction" and len(f"{module}.{name}.{handler}") > NAME_LENGTH:
            raise ScaffoldError(
                f"The later action `{module}.{name}.{handler}` would be longer than {NAME_LENGTH} characters. "
                "Fix: a shorter feature name."
            )
        if clash := next((a.name for a in fields(step) if a.name in {"key", "db", *KEYWORDS}), None):
            raise ScaffoldError(
                f"`{step.dotted}` takes an argument called `{clash}`, which the flow needs. Fix: rename it."
            )
        if kind != "transaction" and (odd := next((a.name for a in fields(step) if not a.annotation), None)):
            raise ScaffoldError(
                f"`{step.dotted}` takes `{odd}`, which a later action can't keep: it keeps ids, numbers, yes or no and short "  # noqa: E501
                f"codes. Fix: let `{step.function}` take the id of the row that holds it."
            )
    folder = MODULES / module / name
    spec = root / "docs/spec" / f"{module}.md"
    if not spec.is_file():
        raise ScaffoldError(f"docs/spec/{module}.md is missing. Fix: restore the module's spec page first.")
    flow_files = [folder / "workflow.ts", folder / "tests" / "workflow.test.ts"]
    exists = (root / folder).exists()
    if exists:
        check_free(root, flow_files)
    else:
        check_block(root, APP_FILE, ROUTES_BEGIN, ROUTES_END)
    texts = [workflow_source(kind, module, name, steps), test_source(root, kind, module, name, steps)]
    written = [] if exists else create_feature(root, module, name)
    written += [write_new(root, rel, text) for rel, text in zip(flow_files, texts, strict=True)]
    line = spec_line(kind, module, name, steps, "workflow.ts")
    spec.write_bytes(text_bytes(add_spec_line(spec.read_text(encoding="utf-8"), line)))
    tidy(root, written)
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
        "Next: fill in the generated tests and see them fail, then call "
        f"{const(args.name)} (workflow.ts) from the feature's service.ts."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
