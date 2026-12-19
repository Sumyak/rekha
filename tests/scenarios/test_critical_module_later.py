"""Scenario 3: a module becomes critical long after `init`, with one command and no repair by hand.

tests/render/test_growth.py shows that the grown repo is what its new profile renders from scratch. This walk is what
comes after: a feature is built in the new module, the pull request merges, and the repo's own report (`make health`)
is asked whether the setup is still true.

Where this follows a later decision than plan 08 T17's text: health has levels now (spec 10, 2026-12-19). Level 3 with
no finding is what a repo fresh from `init` reports, so that is what "health agrees" means here. Health runs `make
verify` itself."""

from __future__ import annotations

import json
import tomllib

import pytest

from tests.checks.helpers import in_repo
from tests.pack.growth import PROFILE
from tests.scenarios.walk import VERIFY_S, Shop, said

pytestmark = pytest.mark.sample

LOGIC = '''"""Pay back: how much an order's refund is."""
{imports}

def amount(paid: int, kept: int) -> int:
    """What goes back, never below zero."""
    return max(paid - kept, 0)
'''
TEST = '''"""Pay back: the rule as a table."""

import pytest

from modules.refunds.pay_back import logic


@pytest.mark.parametrize(("paid", "kept", "back"), [(500, 0, 500), (500, 50, 450), (500, 900, 0)])
def test_rules_table(paid: int, kept: int, back: int) -> None:
    assert logic.amount(paid, kept) == back
'''


def test_a_critical_module_added_after_init_leaves_nothing_to_repair(open_shop, tmp_path):
    repo: Shop = open_shop("critical", "full-high")
    repo.env["CLAUDE_CONFIG_DIR"] = str(tmp_path / "claude-home")  # not the settings of the person running this
    (tmp_path / "claude-home").mkdir()

    # The owner's yes, then one command.
    repo.branch("refunds")
    changed = f"`refunds` is a critical module, in `{PROFILE}`"
    number = repo.decide("refunds-critical", "orders", '"yes, refunds is critical"', changed)
    repo.make("new-module", "NAME=refunds", "ABOVE=payments", "CRITICAL=1", f"DECISION={number}")

    # Each home of the list has it, and a reader is told.
    critical = ["orders", "payments", "refunds"]
    assert repo.json(PROFILE)["answers"]["H1"] == critical
    layers = tomllib.loads(repo.read("architecture/layers.toml"))
    assert layers["critical"] == critical and "refunds" in [m for layer in layers["layers"] for m in layer]
    assert "· critical ·" in repo.make("context", "MODULE=refunds").splitlines()[0]
    [level] = [line for line in repo.read("docs/facts.md").splitlines() if "Critical modules (extra review)" in line]
    assert all(f"`{m}`" in level for m in critical), level
    assert "named in `docs/facts.md` › Level" in repo.read(".claude/agents/safety-reviewer.md")
    _, entry = repo.read("docs/rules.md").split("### R-PURE: ")
    assert "(modules `orders`, `payments`, `refunds`)" in entry.split("\n### ")[0], entry
    assert "\n- Critical: yes." in repo.read("docs/spec/refunds.md")

    # The checks hold it to a critical module's rules from its first feature on.
    repo.make("new-feature", "MODULE=refunds", "NAME=pay_back", "ENDPOINT=no")
    logic = "backend/modules/refunds/pay_back/logic.py"
    repo.write("backend/modules/refunds/pay_back/tests/test_logic.py", TEST)
    repo.write(logic, LOGIC.format(imports="\nfrom django.db import connection\n\nTABLES = connection.introspection\n"))
    repo.red("checks", f"R-PURE broken in {logic}:", "`django.db` used in logic.py, which must stay pure")
    repo.write(logic, LOGIC.format(imports=""))

    # Merged, and the owner asks for the report: level 3, and nothing it found is wrong.
    repo.commit("Refunds, a critical module")
    repo.merge("refunds")
    repo.branch("after")
    argv = ("uv", "run", "python", "-I", "tools/health/run.py", "--json")
    done = repo.run(*argv, timeout=VERIFY_S)
    report = json.loads(done.stdout)
    wrong = {f["id"]: f["what"] for f in report["findings"] if f["status"] in ("fail", "unknown")}
    assert wrong == {} and report["level"] == 3, (wrong, said(done))
    assert "ran `make verify`" in next(f["what"] for f in report["findings"] if f["id"] == "verify.passes")
    assert repo.git("status", "--porcelain") == ""  # nothing was repaired on the way

    # And it would have said so: the layer map with the old list, as a hand edit that forgot the module leaves it.
    with repo.changed("architecture/layers.toml"):
        repo.swap("architecture/layers.toml", '"payments", "refunds"]\npublic', '"payments"]\npublic')
        report = json.loads(repo.run(*argv, timeout=VERIFY_S).stdout)
        failed = {f["id"]: f["what"] for f in report["findings"] if f["status"] == "fail"}
        assert report["level"] < 3 and "fails at its `unit-py` step" in failed["verify.passes"], failed
        done = in_repo(repo.path, "uv", "run", "pytest", "backend/tests/architecture/test_layers_match.py", "-q")
        assert done.returncode == 1 and "critical" in done.stdout, said(done)
