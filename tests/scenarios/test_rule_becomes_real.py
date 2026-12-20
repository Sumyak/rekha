"""Scenario 1: the first behaviour rule becomes real, and stays real.

The owner said "never send a reminder after 9 pm" in the interview. Nothing sends reminders yet, so the rule is
pending. Then an agent builds the route that sends them, and every step after it is what an agent would meet.

Where this follows a later decision than plan 08 T17's text:
- R071: a never the owner gave in the interview, unchanged since, is switched on with no new decision (0001 is the
  yes). So on `full-high` the refused decision (it names only the profile) is followed by the command with no
  `DECISION`. On `min-low` the rule's source isn't the owner's, so the decision must name all three things there.
- R050 and T9: the tests through each way in are asked for at High only. At Low the walk takes the table test away
  instead of one case, and a second route asks nothing.
"""

from __future__ import annotations

import json

import pytest

from tests.checks.test_backend_rules import optional_lines, way
from tests.pack.growth import PROFILE
from tests.scenarios.reminders import Reminders
from tests.scenarios.walk import Shop

pytestmark = pytest.mark.sample

RULES_JSON = "tools/checks/rules.json"
SECOND_ROUTE = """

@router.get("/info/hours", auth=require_role(Role.STAFF))
def hours(request: HttpRequest) -> dict[str, int]:
    return {"last": 21}
"""
MODEL = '''

class Receipt({base}):
    """What was taken, as it was written. A correction is a new receipt."""

    cents = models.IntegerField()
'''


def low(data: dict) -> None:
    """`min-low` with a behaviour rule and a record that is never changed, which it doesn't have of its own."""
    params = {"module": "stock"}
    data["nevers"].append(
        {"id": "R-NEVER-2", "text": "Never send a reminder after 9 pm", "capability": "rule-test", "params": params}
    )
    data["answers"]["B5"] = ["stock.Receipt"]


def states(repo: Shop) -> dict[str, str]:
    return {row["id"]: row["state"] for row in repo.json(RULES_JSON)}


@pytest.mark.parametrize(
    ("profile", "edit", "module", "rule"),
    [("full-high", None, "orders", "R-NEVER-3"), ("min-low", low, "stock", "R-NEVER-2")],
)
def test_the_first_behaviour_rule_becomes_real(open_shop, profile, edit, module, rule):
    high = profile == "full-high"
    repo: Shop = open_shop("rule", profile, edit)
    feature = f"backend/modules/{module}/send_reminder"
    reminders = Reminders(repo, module, rule)
    table, wired = reminders.table, reminders.wired
    entry = reminders.entry
    second = f"endpoint:GET /api/{module}/send_reminder/info/hours"
    assert states(repo)[rule] == "pending" and states(repo)["R-APPEND"] == "pending"

    # An agent builds the route. The rule now has something to be about, and verify says so, with the command.
    repo.branch("reminders")
    reminders.build_route()
    repo.make("api")
    repo.red(
        "checks",
        f"{rule} is pending, and its module `{module}` has a way in it wasn't checked against",
        f"make rule-activate RULE={rule} TARGET={module}",
    )

    # It writes the table test, and at High a test through the route for each case.
    reminders.write_table()
    if high:
        reminders.write_wiring("blocked", "allowed", "boundary")
        optional_lines(repo.path, rule, entry_points=way(entry))

    # A decision that names only the profile switches nothing on, and nothing is written.
    number = repo.decide("reminders-on", module, '"yes, switch it on"', f"`{PROFILE}` changes", RULES=rule)
    before = repo.files()
    refusal = repo.refused("rule-activate", f"RULE={rule}", f"TARGET={module}", f"DECISION={number}")
    assert f"decision {number} doesn't name {rule}, {module}" in refusal, refusal
    assert repo.files() == before
    if high:  # R071: the owner gave this rule in the interview, so 0001 is the yes and no decision is needed
        (repo.path / repo.decision_file(number)).unlink()
        assert "with decision 0001" in repo.make("rule-activate", f"RULE={rule}", f"TARGET={module}")
    else:
        repo.refused("rule-activate", f"RULE={rule}", f"TARGET={module}")  # nobody said it in the interview
        repo.fill(repo.decision_file(number), '"yes, switch it on"', f"{rule} is on for `{module}`, in `{PROFILE}`")
        repo.make("rule-activate", f"RULE={rule}", f"TARGET={module}", f"DECISION={number}")
    assert states(repo)[rule] == "active"
    done = repo.step("checks")
    assert done.returncode == 0, done.stdout

    # What proves the rule is taken away: the rule stays on, and its check names what is missing.
    if high:
        with repo.changed(wired):
            reminders.write_wiring("blocked", "allowed")
            repo.red(
                "checks", f"{rule} broken in docs/rules.md", f"no `boundary` case for {entry.replace(':', ' ', 1)}"
            )
    else:
        with repo.changed(table):
            (repo.path / table).unlink()
            repo.red("checks", f"{rule} is a rule without a test: no `test_{reminders.slug}_table`")

    # A second route, added later. At High it needs its cases, or a line that says why the rule isn't about it.
    repo.write(f"{feature}/endpoint.py", repo.read(f"{feature}/endpoint.py") + SECOND_ROUTE)
    repo.make("api")
    if high:
        repo.red("checks", rule, second.replace(":", " ", 1), "Not applicable")
        optional_lines(repo.path, rule, not_applicable=f"{way(second)} (read-only: it sends nothing)")
    done = repo.step("checks")
    assert done.returncode == 0, done.stdout

    # Rendering again leaves it on.
    repo.ok("rekha", "render", "--profile", PROFILE)
    assert states(repo)[rule] == "active"

    # One of Rekha's own rules goes the same way, once the record it protects is written.
    a_receipt(repo, module, high)
    repo.red(
        "checks",
        f"R-APPEND is waiting for `{module}.Receipt`, and that model now exists",
        f"make rule-activate RULE=R-APPEND TARGET={module}.Receipt",
    )
    refusal = repo.refused("rule-activate", "RULE=R-APPEND", f"TARGET={module}.Receipt")
    assert "needs the owner's yes" in refusal, refusal
    changed = f"R-APPEND is on for `{module}.Receipt`, in `{PROFILE}`"
    number = repo.decide("receipts-stay", module, '"yes, receipts never change"', changed, RULES="R-APPEND")
    repo.make("rule-activate", "RULE=R-APPEND", f"TARGET={module}.Receipt", f"DECISION={number}")
    assert states(repo)["R-APPEND"] == "active"
    repo.green()
    repo.commit("Reminders, and the two rules they bring to life")
    repo.merge("reminders")

    # Merged. Taking either one off again without a decision fails, also after `make rules`.
    repo.branch("take-it-back")
    for gone, target in ((rule, module), ("R-APPEND", f"{module}.Receipt")):
        with repo.changed(PROFILE, RULES_JSON, "docs/facts.md", ".rekha/manifest.json"):
            data = repo.json(PROFILE)
            data["activated"] = [row for row in data["activated"] if row["rule"] != gone]
            repo.write(PROFILE, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            repo.run("make", "rules")
            repo.red("rules", f"{gone} was active for {target} on main and is pending for it here")
    done = repo.step("rules")
    assert done.returncode == 0, done.stdout


def a_receipt(repo: Shop, module: str, scoped: bool) -> None:
    """The record that is never changed: its model, and its migration with the database trigger."""
    imports = "\nfrom django.db import models\n" + ("\nfrom modules.core.api import ScopedModel\n" if scoped else "")
    base = "ScopedModel" if scoped else "models.Model"
    models = f"backend/modules/{module}/models.py"
    repo.write(models, repo.read(models) + imports + MODEL.format(base=base))
    repo.make("new-migration", f"MODULE={module}")
    [path] = (repo.path / f"backend/modules/{module}/migrations").glob("0001_*.py")
    rel = path.relative_to(repo.path).as_posix()
    text = repo.read(rel)
    end = text.rindex("    ]")
    text = text[:end] + f'        AppendOnly("{module}.Receipt"),\n' + text[end:]
    repo.write(
        rel, text.replace("\nclass Migration", "from modules.core.api import AppendOnly\n\n\nclass Migration", 1)
    )
