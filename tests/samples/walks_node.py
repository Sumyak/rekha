"""What the `plan08` step does in a copy of the Node sample: the same walk as walks.py's at High, in TypeScript. The
code an agent would write is in tests/fixtures/node-flows."""

from __future__ import annotations

import re

import rekha
from tests.checks.test_backend_rules import optional_lines, way
from tests.pack.test_scaffolds import SAMPLE_FLOWS
from tests.samples.steps import answer, lay_over, need
from tests.samples.walks import RULE, Room, Rule, refused_flow, switch_on
from tests.scenarios import cancel

FILLED = rekha.ROOT / "tests/fixtures/node-flows"
ORDERS = "backend/modules/orders"
WROTE = "backend/modules/{module}/cancel/logic.ts"  # written by `plan`, on the branch `make context CHANGED=1` reads
REMIND = "endpoint:POST /api/orders/remind/:orderId"
CANCEL = """/** Cancel: until when an order can be cancelled. */
export const canCancel = (shipped: boolean): boolean => !shipped;
"""
CANCEL_TEST = """import { expect, test } from "vitest";

import { canCancel } from "../logic.ts";

test("until it ships", () => {
  expect(canCancel(false)).toBe(true);
});

test("not after", () => {
  expect(canCancel(true)).toBe(false);
});
"""


def billing(repo: Room) -> None:
    """The module the flows call, with its table and its card gateway."""
    repo.make("new-module", "NAME=billing")
    repo.make("new-adapter", "MODULE=billing", "NAME=card_gateway")
    lay_over(repo.path / "backend/modules/billing", FILLED / "billing")
    repo.make("new-migration", "MODULE=billing")


def fill_flow(repo: Room, feature: str) -> None:
    """What the generated tests ask for: the payload, and what the flow's steps did."""
    rel = f"{ORDERS}/{feature}/tests/workflow.test.ts"
    effects = "const effects = () => inside(billing.allCharges);\n"
    if feature == "refund_order":
        effects = (
            "const gateway = () => billing.CardGateway.build() as billing.FakeCardGateway;\n"
            "const effects = async () => ({ charges: await inside(billing.allCharges), refunds: [...gateway().done] });\n"  # noqa: E501
        )
    text = repo.read(rel)
    text = re.sub(
        r"const given = .*?;\n", "const given = () => Promise.resolve({ orderId: 7 });\n", text, flags=re.S
    ).replace("given(db)", "given()")
    text = re.sub(r"const effects = .*?;\n", lambda _: effects, text, flags=re.S)
    text = text.replace("import { type Db", 'import * as billing from "#modules/billing/api.ts";\nimport { type Db', 1)
    repo.write(rel, text)


def flows(repo: Room, did: list[str]) -> None:
    """The three kinds, in `orders`. Each starts red, and every test says what to fill in."""
    refused_flow(repo, "orders", "transaction", "reports.total", "`reports` (above")
    billing(repo)
    for kind, (feature, steps) in SAMPLE_FLOWS.items():
        repo.make("new-workflow", "MODULE=orders", f"NAME={feature}", f"KIND={kind}", f"STEPS={steps}")
        red = repo.refused("test", f"ONLY={ORDERS}/{feature}")
        failed = re.findall(r"^ FAIL  ", red, re.M)
        need(
            failed and red.count("Error: Fill in: ") == len(failed),
            f"the generated tests of `{feature}` should each fail with what to fill in: {red[-3000:]}",
        )
        fill_flow(repo, feature)
        did.append(f"flow: {kind}")
    repo.make("fix")
    did.append("flow refused: a step in a higher module")


def rule(repo: Room, did: list[str]) -> Rule:
    """Tested by its table and through the route for each case. The flows' ways in are looked at and set aside."""
    repo.make("new-feature", "MODULE=orders", "NAME=remind")
    lay_over(repo.path / ORDERS / "remind", FILLED / "remind")
    repo.make("api")
    others = [w for w in answer(repo.sample, "ways-in", "orders") if w != REMIND]
    need(len(others) >= 3, f"the flows should have added ways in to orders: {others}")
    aside = "; ".join(f"{way(w)} (it sends no reminder)" for w in others)
    optional_lines(repo.path, RULE, entry_points=way(REMIND), not_applicable=aside)
    switch_on(repo, "orders")
    did.append("rule: in force with its wiring tests")
    wired = f"{ORDERS}/remind/tests/wired.test.ts"
    head, _, _ = repo.read(wired).rpartition("\ntest(")
    return Rule(repo, wired, head, f"no `boundary` case for {REMIND.replace(':', ' ', 1)}")


def plan(repo: Room, did: list[str]) -> None:
    """A plan says A1 passes. `make plan-resume` runs its test again, and doesn't believe the plan once it fails."""
    feature = f"{ORDERS}/cancel"
    repo.make("new-feature", "MODULE=orders", "NAME=cancel", "ENDPOINT=no")
    repo.write(f"{feature}/logic.ts", CANCEL)
    repo.write(f"{feature}/tests/logic.test.ts", CANCEL_TEST)
    repo.make("plan", "NAME=cancel", "MODULES=orders", "FEATURES=orders/cancel")
    cancel.fill_plan(repo, "docs/plans/active/cancel.md", f"{feature}/tests/logic.test.ts::until it ships")
    said = repo.make("plan-resume", "NAME=cancel")
    need("Verified automatically: A1\n" in said and "Continue from: A2\n" in said, f"plan-resume said: {said}")
    with repo.changed(f"{feature}/logic.ts"):
        repo.swap(f"{feature}/logic.ts", "=> !shipped", "=> shipped")
        said = repo.refused("plan-resume", "NAME=cancel")
    need("Failed: A1 (until it ships: failed)   <- claimed passing\n" in said, f"plan-resume said: {said}")
    did.append("plan: a broken claim is named")
