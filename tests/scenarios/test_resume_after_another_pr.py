"""Scenario 5: a fresh agent resumes a feature after another pull request merged.

Slice 1 was squash-merged and its branch deleted, so the commit the plan calls its last verified one exists nowhere a
new clone can see. Then somebody else's pull request broke what A1's test proves. The next agent starts from a new
clone and one command."""

from __future__ import annotations

import re

import pytest

from tests.pack.conftest import compose_down, make_setup
from tests.pack.growth import with_rekha
from tests.scenarios.walk import Shop, clone, github, said

pytestmark = pytest.mark.sample

LOGIC = '''"""Cancel: until when an order can be cancelled."""


def can_cancel(shipped: bool) -> bool:
    return not shipped
'''
TEST = '''"""Cancel: the rule as a table, beside a row in the database (the evidence run has the real one)."""

import pytest
from django.contrib.auth import get_user_model

from modules.{module}.cancel import logic


@pytest.mark.django_db
def test_until_it_ships():
    assert get_user_model().objects.count() == 0
    assert logic.can_cancel(shipped=False) is True


def test_not_after():
    assert logic.can_cancel(shipped=True) is False
'''


def fill_plan(repo: Shop, plan: str, a1: str) -> None:
    text = re.sub(r"\(to write[^)]*\)", "Written", repo.read(plan))
    rows = (
        f"| A1 | It can be cancelled until it ships | passing | test: {a1} |\n"
        "| A2 | The money goes back once | not started | |"
    )
    text = re.sub(r"^\| A1 \|.*$", lambda _: rows, text, flags=re.M)
    slices = "| 1 | Cancel | A1 | merged | 1 |\n| 2 | The refund | A2 | open | |"
    text = re.sub(r"^\| 1 \|.*$", slices, text, flags=re.M)
    repo.write(plan, text)


@pytest.mark.parametrize(("profile", "module"), [("full-high", "orders"), ("min-low", "stock")])
def test_a_fresh_agent_resumes_after_another_pr_merged(open_shop, tmp_path, profile, module):
    first: Shop = open_shop("plan", profile)
    feature = f"backend/modules/{module}/cancel"
    a1 = f"{feature}/tests/test_logic.py::test_until_it_ships"
    plan = "docs/plans/active/cancel.md"

    # The first agent: the plan, slice 1, and the line `make plan-resume` prints for a clean tree whose test passed.
    first.branch("cancel-1")
    first.make("new-feature", f"MODULE={module}", "NAME=cancel", "ENDPOINT=no")
    first.write(f"{feature}/logic.py", LOGIC)
    first.write(f"{feature}/tests/test_logic.py", TEST.format(module=module))
    first.make("plan", "NAME=cancel", f"MODULES={module}", f"FEATURES={module}/cancel")
    fill_plan(first, plan, a1)
    first.commit("Cancel, slice 1")
    out = first.make("plan-resume", "NAME=cancel")
    assert "Verified automatically: A1\n" in out and "Continue from: A2\n" in out, out
    line = re.search(r"^- Last verified commit: ([0-9a-f]{7,40}) \(checked: A1; .*\)$", out, re.M)
    assert line, out
    first.swap(plan, "- Last verified commit: none yet", line[0])
    first.commit("The plan's last verified commit")

    # Merged as one new commit, the branch deleted. Then another pull request turns the rule round.
    first.merge("cancel-1", squash=True)
    with clone(first.origin) as desk:
        logic = desk / feature / "logic.py"
        logic.write_text(logic.read_text().replace("return not shipped", "return shipped"))
        github(desk, "commit", "-q", "-a", "-m", "Somebody else's change (#2)")
        github(desk, "push", "-q", "origin", "main")
    compose_down(first.path)

    # A fresh agent: a new clone, set up, and one command.
    fresh = Shop(tmp_path / f"{first.path.name}-b", first.origin, with_rekha(tmp_path / "bin"))
    # file://, as over the network: only what the branches reach comes along, not whatever else is on the server
    github(tmp_path, "clone", "-q", f"file://{first.origin}", str(fresh.path))
    try:
        make_setup(fresh.path)
        resumed = fresh.run("make", "--no-print-directory", "plan-resume")
        out = resumed.stdout
        assert resumed.returncode != 0, said(resumed)
        assert f"The last verified commit {line[1]} isn't in this repository (the branch was squash-merged" in out, out
        assert "Changed since" not in out, out  # it says so, and goes on without a diff
        assert "Verified automatically: none\n" in out, out
        assert "Failed: A1 (test_until_it_ships: failed)   <- claimed passing\n" in out, out
        assert "Pending: A2\n" in out and "Continue from: A1\n" in out, out
        assert "No baseline line to record: A1 failed." in out
        assert "- Last verified commit: " not in out.split("Failed: ")[1]

        # It puts A1 right, and now the line it is given names a commit that stays.
        fresh.git("switch", "-q", "-c", "cancel-again")
        fresh.swap(f"{feature}/logic.py", "return shipped", "return not shipped")
        sha = fresh.commit("Cancel works again")
        out = fresh.make("plan-resume", "NAME=cancel")
        assert "Verified automatically: A1\n" in out and "Continue from: A2\n" in out, out
        line = re.search(r"^- Last verified commit: ([0-9a-f]{7,40}) ", out.split("Put this line")[1], re.M)
        assert line and sha.startswith(line[1]), out
    finally:
        compose_down(fresh.path)
