"""What the `plan08` step does in a copy of an installed sample (plan 08 T13), with the scenarios' own helpers:
flows across modules, a behaviour rule switched on, and a feature plan. Each walk adds a line to `did`."""

from __future__ import annotations

import re
import shutil
from collections.abc import Mapping

from tests.checks.test_backend_rules import optional_lines, way
from tests.pack.growth import with_rekha
from tests.pack.test_scaffolds import FILLED as FLOWS
from tests.pack.test_scaffolds import SAMPLE_FLOWS
from tests.samples.run_sample import Sample
from tests.samples.steps import FILLED, answer, lay_over, need
from tests.scenarios import cancel
from tests.scenarios.reminders import Reminders
from tests.scenarios.walk import Done, Shop

RULE = "R-NEVER-3"  # the behaviour rule of both samples
WROTE = "backend/modules/{module}/cancel/logic.py"  # written by `plan`, on the branch `make context CHANGED=1` reads
LOW = FILLED / "prototype-low"


class Room(Shop):
    """A copy of a sample, worked in as the scenarios work in theirs, with everything in the sample's log."""

    def __init__(self, sample: Sample):
        path = with_rekha(sample.work / "plugin-bin")["PATH"]  # the plugin's command, as Claude Code puts it on PATH
        super().__init__(sample.repo, sample.repo, {**sample.env, "PATH": path})
        self.sample = sample

    def run(self, *argv: str, timeout: int = 900, env: Mapping[str, str] | None = None) -> Done:
        return self.sample.ask(*argv, timeout=timeout, env={**self.env, **(env or {})})


# --- flows across modules --------------------------------------------------------------------------------------------


def flow(repo: Room, module: str, kind: str, feature: str, steps: str) -> None:
    """`make new-workflow`: its tests start red, and every one says what to fill in."""
    repo.make("new-workflow", f"MODULE={module}", f"NAME={feature}", f"KIND={kind}", f"STEPS={steps}")
    tests = f"backend/modules/{module}/{feature}/tests/test_workflow.py"
    red = repo.run("uv", "run", "pytest", tests, "-q", "-p", "no:cacheprovider", "-rf")
    failed = re.findall(r"^FAILED ", red.stdout, re.M)
    need(
        red.returncode == 1 and failed and red.stdout.count("Failed: Fill in: ") == len(failed),
        f"the generated tests of `{feature}` should each fail with what to fill in",
    )


def refused_flow(repo: Room, module: str, kind: str, steps: str, says: str) -> None:
    before = repo.files()
    said = repo.refused("new-workflow", f"MODULE={module}", "NAME=refused", f"KIND={kind}", f"STEPS={steps}")
    need(says in said and "Fix:" in said, f"KIND={kind} STEPS={steps} was refused without saying `{says}`: {said}")
    need(repo.files() == before, f"KIND={kind} STEPS={steps} was refused and still wrote something")


def flows_at_high(repo: Room, did: list[str]) -> None:
    """The three kinds, in `orders`. A step in a module above it is refused (R043)."""
    refused_flow(repo, "orders", "transaction", "reports.total", "`reports` (above")
    repo.make("new-module", "NAME=billing")
    repo.make("new-adapter", "MODULE=billing", "NAME=card_gateway")
    for path in (FLOWS / "billing").iterdir():
        shutil.copy(path, repo.path / "backend/modules/billing" / path.name)
    repo.make("new-migration", "MODULE=billing")
    for kind, (feature, steps) in SAMPLE_FLOWS.items():
        flow(repo, "orders", kind, feature, steps)
        lay_over(repo.path / "backend/modules/orders" / feature, FLOWS / feature)
        did.append(f"flow: {kind}")
    did.append("flow refused: a step in a higher module")


def flows_without_jobs(repo: Room, did: list[str]) -> None:
    """One kind, in `bookings`. The other two need background jobs, which this product has none of."""
    repo.make("new-module", "NAME=billing")
    shutil.copytree(LOW / "flow/backend/modules/billing", repo.path / "backend/modules/billing", dirs_exist_ok=True)
    repo.make("new-migration", "MODULE=billing")
    steps = "billing.charge,billing.fee"
    for kind in ("later", "external"):
        refused_flow(repo, "bookings", kind, steps, "This flow needs background jobs. Ask the owner.")
        did.append(f"flow refused: {kind}")
    flow(repo, "bookings", "transaction", "close_booking", steps)
    lay_over(repo.path, LOW / "flow")
    did.append("flow: transaction")


# --- a behaviour rule, switched on -----------------------------------------------------------------------------------


class Rule:
    """A rule in force, and the file that proves it with its last proof taken out."""

    def __init__(self, repo: Room, rel: str, without: str, says: str):
        self.repo, self.rel, self.without, self.says = repo, rel, without, says

    def take_away_a_proof(self, did: list[str]) -> None:
        with self.repo.changed(self.rel):
            self.repo.write(self.rel, self.without)
            done = self.repo.run("uv", "run", "python", "tools/checks/run.py", "rule-test")
        said = " ".join(done.stdout.split())
        need(
            done.returncode == 1 and f"{RULE} " in said and self.says in said,
            f"rule-test should fail with `{self.says}`: {done.stdout}{done.stderr}",
        )
        did.append(f"rule: fails by name ({self.says})")


def state(repo: Room) -> str:
    return next(row["state"] for row in repo.json("tools/checks/rules.json") if row["id"] == RULE)


def switch_on(repo: Room, module: str) -> None:
    """The owner gave the rule in the interview, so decision 0001 is the yes (R071)."""
    need(state(repo) == "pending", f"{RULE} should wait for its first code")
    said = repo.make("rule-activate", f"RULE={RULE}", f"TARGET={module}")
    need("with decision 0001" in said and state(repo) == "active", f"{RULE} isn't switched on: {said}")


def rule_at_high(repo: Room, did: list[str]) -> Rule:
    """Tested by its table and through the route for each case. The flows' ways in are looked at and set aside."""
    reminders = Reminders(repo, "orders", RULE)
    reminders.build_route()
    reminders.write_table()
    reminders.write_wiring("blocked", "allowed")
    without = repo.read(reminders.wired)
    reminders.write_wiring("blocked", "allowed", "boundary")
    repo.make("api")
    others = [w for w in answer(repo.sample, "ways-in", "orders") if w != reminders.entry]
    need(len(others) >= 3, f"the flows should have added ways in to orders: {others}")
    aside = "; ".join(f"{way(w)} (it sends no reminder)" for w in others)
    optional_lines(repo.path, RULE, entry_points=way(reminders.entry), not_applicable=aside)
    switch_on(repo, "orders")
    did.append("rule: in force with its wiring tests")
    return Rule(repo, reminders.wired, without, f"no `boundary` case for {reminders.entry.replace(':', ' ', 1)}")


def rule_at_low(repo: Room, did: list[str]) -> Rule:
    """Its table test alone: no test through a way in is written, and none is asked for."""
    lay_over(repo.path, LOW / "rule")
    table = "backend/modules/bookings/tests/test_past_times.py"
    repo.make("api")
    switch_on(repo, "bookings")
    did.append("rule: in force with its table test alone")
    return Rule(
        repo, table, '"""The rule\'s table test, taken away."""\n', f"no `test_{RULE.lower().replace('-', '_')}_table`"
    )


# --- a feature plan --------------------------------------------------------------------------------------------------


def plan(repo: Room, module: str, did: list[str]) -> None:
    """A plan says A1 passes. `make plan-resume` runs its test again, and doesn't believe the plan once it fails."""
    feature = f"backend/modules/{module}/cancel"
    repo.make("new-feature", f"MODULE={module}", "NAME=cancel", "ENDPOINT=no")
    repo.write(WROTE.format(module=module), cancel.LOGIC)
    repo.write(f"{feature}/tests/test_logic.py", cancel.TEST.format(module=module))
    repo.make("plan", "NAME=cancel", f"MODULES={module}", f"FEATURES={module}/cancel")
    a1 = f"{feature}/tests/test_logic.py::test_until_it_ships"
    cancel.fill_plan(repo, "docs/plans/active/cancel.md", a1)
    said = repo.make("plan-resume", "NAME=cancel")
    need("Verified automatically: A1\n" in said and "Continue from: A2\n" in said, f"plan-resume said: {said}")
    with repo.changed(f"{feature}/logic.py"):
        repo.swap(f"{feature}/logic.py", "return not shipped", "return shipped")
        said = repo.refused("plan-resume", "NAME=cancel")
    need("Failed: A1 (test_until_it_ships: failed)   <- claimed passing\n" in said, f"plan-resume said: {said}")
    did.append("plan: a broken claim is named")
