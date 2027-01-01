"""`tools/plan.py`, copied into every rendered repo (plan 08 T10, R046, R050, R069, R070, R071): a feature of more
than one PR has one plan file; its shape is checked (the `plans` verify step); a fresh session resumes it from
evidence that was really run; a clarify step turns its open points into one batch of questions or into recorded
agent defaults, and asks for its approvals once, apart. Tested as a plain script against small hand-built trees of
a made-up shop; the evidence runner (`tools/verify.py --evidence`) is a stand-in here and is tested itself in
tests/pack/test_verify.py."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.layers import templates

CORE_TOOLS = templates() / "tools"
GIT = ["git", "-c", "user.email=agent@example.com", "-c", "user.name=agent"]
PLAN = "docs/plans/active/cancel-order.md"
TODAY = "2027-02-10"

# The evidence runner's stand-in: it reads what each test id "does" from .fake-evidence.json and answers in
# tools/verify.py's own `--evidence` shape. An id it isn't told about is "not found", as with the real runner.
FAKE_VERIFY = """\
import json, sys
from pathlib import Path
ids = sys.argv[sys.argv.index("--evidence") + 1:]
Path(".evidence-ran.json").write_text(json.dumps(ids))
told = json.loads(Path(".fake-evidence.json").read_text()) if Path(".fake-evidence.json").exists() else {}
for i in ids:
    print(f"{told.get(i, 'not found'):<10} {i}")
raise SystemExit(0 if all(told.get(i) == "passed" for i in ids) else 1)
"""

FACTS = """\
# Setup facts

Written from `.rekha/profile.json`: change the answer there and render again, never this file.

## Decides
- The owner decides what the product does; ask them in the session. {gaps} Work comes from GitHub issues.

## Ask first, and wait for a yes
- a change that alters or deletes data already stored
"""
GAPS = {
    "ask": "Spec gaps that add or change behaviour: ask, with your pick.",
    "decide": "Spec gaps that add or change behaviour: decide, and say so on the spec page and in your report.",
}


def spec(module: str, purpose: str = "unknown") -> str:
    return (
        f"---\nlast_verified: 2027-01-01\n---\n\n# {module.capitalize()}\n\nPurpose: {purpose}\n\n"
        f"The source of truth for how the {module} module behaves.\n\n## What it does\n\n- Something.\n\n"
        "## Rules\n\nNone yet.\n\n## Current behaviour set by agents\n\n"
        "Where this page didn't say and an agent chose (R068), one line each: \"Current behaviour (agent default, "
        'YYYY-MM-DD, PR #n): what it does, and why". A line here grants nothing.\n\nNone yet.\n\n'
        "## Additions\n\nA dated line for each change, with its decision number.\n"
    )


def decision(number: str, title: str, modules: str, features: str | None = None, supersedes: str | None = None) -> str:
    lines = [f"# {number} · {title}", "- Date: 2027-01-09", f"- Modules: {modules}"]
    if features:
        lines.append(f"- Features: {features}")
    if supersedes:
        lines.append(f"- Supersedes: {supersedes}")
    lines += ['- The owner\'s words: "yes, do it"', "- What changed: docs/spec/orders.md Addition"]
    return "\n".join(lines) + "\n"


TEST_FILE = """\
import pytest


def test_customer_cancels_a_paid_order():
    assert True


def test_refund_once():
    assert True


@pytest.mark.parametrize("who", ["customer", "staff"])
def test_who_may_cancel(who):
    assert who


class TestShipped:
    def test_shows_return(self):
        assert True
"""
TESTS = "backend/modules/orders/cancel_order/tests/test_endpoint.py"


def plan_text(
    *,
    status: str = "active",
    modules: str = "orders, payments",
    features: str = "orders/cancel_order",
    last: str = "none yet",
    next_step: str = "PR 2: write the interruption test for the refund, then the refund action.",
    rows: list[str] | None = None,
    questions: list[str] | None = None,
    notes: list[str] | None = None,
) -> str:
    rows = (
        rows
        if rows is not None
        else [
            f"| A1 | A paid order that hasn't shipped can be cancelled | passing | test: {TESTS}::test_customer_cancels_a_paid_order · pr: 231 |",  # noqa: E501
            "| A2 | The refund reaches the card once, even when cancel is sent twice | not started | |",
            "| A3 | A shipped order shows return and no cancel | not started | |",
        ]
    )
    lines = [
        "# Plan: cancel an order",
        "- Task: #212",
        f"- Status: {status}",
        f"- Modules: {modules}",
        f"- Features: {features}",
        f"- Last verified commit: {last}",
        f"- Next step: {next_step}",
        "",
        "## Goal",
        "A customer or staff member can cancel an order before it ships, and the money goes back.",
        "",
        "## Acceptance",
        "| Id | Item | Status | Evidence |",
        "|---|---|---|---|",
        *rows,
        "",
        "## Slices",
        "| # | Slice | Covers | Status | PR |",
        "|---|---|---|---|---|",
        "| 1 | The cancel endpoint and its rule | A1 | merged | 231 |",
        "| 2 | The refund | A2 | open | 236 |",
        "",
        "## Open questions",
        "| Id | Kind | Module | Point | Pick | Files | Status |",
        "|---|---|---|---|---|---|---|",
        *(questions or []),
        "",
        "## Notes",
        *(notes or []),
    ]
    return "\n".join(lines) + "\n"


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def git(root: Path, *args: str) -> str:
    return subprocess.run([*GIT, *args], cwd=root, check=True, text=True, capture_output=True).stdout


def commit(root: Path, message: str = "work") -> str:
    git(root, "add", "-A")
    git(root, "commit", "-qm", message)
    return git(root, "rev-parse", "--short", "HEAD").strip()


def shop(root: Path, *, mode: str = "decide", plan: str | None = None) -> Path:
    """A made-up shop: three modules, decisions, a test file, a plan, facts and spec pages."""
    (root / "tools").mkdir(parents=True, exist_ok=True)
    for name in (
        "plan.py",
        "decision.py",
        "context.py",
        "context_repo.py",
        "context_stack.py",
        "stack.py",
        "stack.toml",
    ):
        if (CORE_TOOLS / name).exists():
            shutil.copy(CORE_TOOLS / name, root / "tools" / name)
    write(
        root,
        {
            "tools/verify.py": FAKE_VERIFY,
            "architecture/layers.toml": 'layers = [["reports"], ["orders", "payments"], ["core"]]\ncritical = []\n',
            "docs/facts.md": FACTS.format(gaps=GAPS[mode]),
            "docs/spec/orders.md": spec("orders", "Customers place, change and cancel orders."),
            "docs/spec/payments.md": spec("payments", "Takes and refunds card payments."),
            "docs/spec/reports.md": spec("reports"),
            TESTS: TEST_FILE,
            "docs/decisions/0147-refund-on-cancel.md": decision(
                "0147", "Refund in full when a paid order is cancelled", "orders, payments", "orders/cancel_order"
            ),
            "docs/decisions/0148-orders-are-kept.md": decision("0148", "Orders are kept for seven years", "orders"),
            "docs/decisions/0149-old-cancel.md": decision(
                "0149", "Cancel only by staff", "orders", "orders/cancel_order"
            ),
            "docs/decisions/0150-anyone-cancels.md": decision(
                "0150", "Customers may cancel too", "orders", "orders/cancel_order", supersedes="0149"
            ),
            "docs/decisions/0151-place-limit.md": decision(
                "0151", "At most 50 items in an order", "orders", "orders/place_order"
            ),
            "docs/decisions/0152-report-split.md": decision("0152", "Reports count cancels apart", "reports"),
            "docs/handoffs/learned.md": "# Learned, not yet a rule\n",
            ".gitignore": "__pycache__/\n.fake-evidence.json\n.evidence-ran.json\n",
        },
    )
    if plan is not None:
        write(root, {PLAN: plan})
    return root


def tool(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/plan.py", *args], cwd=root, text=True, capture_output=True, timeout=60
    )


def evidence(root: Path, told: dict[str, str]) -> None:
    (root / ".fake-evidence.json").write_text(json.dumps(told))


def ok(done: subprocess.CompletedProcess[str]) -> str:
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def failed(done: subprocess.CompletedProcess[str]) -> str:
    assert done.returncode == 1, done.stdout + done.stderr
    return done.stdout + done.stderr


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return shop(tmp_path / "shop", plan=plan_text())


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """The shop as a git repository on a task branch, with `main` and `origin/main` at the first commit."""
    r = shop(tmp_path / "shop", plan=plan_text())
    git(r, "init", "-q", "-b", "main")
    commit(r, "base")
    git(r, "update-ref", "refs/remotes/origin/main", "main")
    git(r, "checkout", "-qb", "cancel-order")
    return r


A1 = f"{TESTS}::test_customer_cancels_a_paid_order"


# --- make plan: the file ---------------------------------------------------------------------------------------------


def test_new_plan_has_the_header_lines_and_sections_in_order(tmp_path):
    r = shop(tmp_path / "shop")
    out = ok(tool(r, "new", "cancel-order", "--modules", "orders,payments", "--features", "orders/cancel_order",
                  "--task", "212"))  # fmt: skip
    assert PLAN in out
    text = (r / PLAN).read_text()
    lines = text.splitlines()
    assert lines[0] == "# Plan: cancel order"
    assert [line.split(":", 1)[0] for line in lines[1:7]] == [
        "- Task", "- Status", "- Modules", "- Features", "- Last verified commit", "- Next step",
    ]  # fmt: skip
    assert lines[1:6] == [
        "- Task: #212",
        "- Status: active",
        "- Modules: orders, payments",
        "- Features: orders/cancel_order",
        "- Last verified commit: none yet",
    ]
    assert lines[6].startswith("- Next step: ") and len(lines[6]) > len("- Next step: ")
    headings = [line for line in lines if line.startswith("## ")]
    assert headings == ["## Goal", "## Acceptance", "## Slices", "## Open questions", "## Notes"]
    assert "| Id | Item | Status | Evidence |" in text and "| # | Slice | Covers | Status | PR |" in text
    assert "| Id | Kind | Module | Point | Pick | Files | Status |" in text
    assert "Decisions:" not in text  # a decision's own tags are its one home (T1)
    # what `make plan` writes is a skeleton: the check names the parts still to write, and passes once they are
    first = failed(tool(r, "check"))
    assert "(to write" in first and "Goal" in first
    write(r, {PLAN: plan_text()})
    ok(tool(r, "check"))
    # a second plan of the same name, here or finished, is refused; so is a name that isn't a short name
    assert tool(r, "new", "cancel-order", "--modules", "orders").returncode == 2
    write(r, {"docs/plans/done/refunds.md": plan_text(status="done")})
    assert "docs/plans/done/refunds.md" in tool(r, "new", "refunds", "--modules", "payments").stderr
    assert tool(r, "new", "Cancel Order", "--modules", "orders").returncode == 2
    no_task = ok(tool(r, "new", "notes", "--modules", "orders"))
    assert "docs/plans/active/notes.md" in no_task
    head = (r / "docs/plans/active/notes.md").read_text().splitlines()[1:5]
    assert head == ["- Task: none", "- Status: active", "- Modules: orders", "- Features: none"]


def test_plan_refuses_without_modules_or_with_an_unknown_module_or_feature_module(tmp_path):
    r = shop(tmp_path / "shop")
    done = tool(r, "new", "cancel-order")
    assert done.returncode == 2 and "--modules" in done.stderr
    done = tool(r, "new", "cancel-order", "--modules", "orders,shipping")
    assert done.returncode == 2 and "shipping" in done.stderr and "orders, payments" in done.stderr
    done = tool(r, "new", "cancel-order", "--modules", "orders", "--features", "shipping/track")
    assert done.returncode == 2 and "shipping/track" in done.stderr
    done = tool(r, "new", "cancel-order", "--modules", "orders", "--features", "cancel_order")
    assert done.returncode == 2 and "module/feature" in done.stderr
    assert not (r / PLAN).exists()
    # and the shape check says the same of a file written by hand
    write(r, {PLAN: plan_text(modules="orders, shipping")})
    assert "shipping" in failed(tool(r, "check"))
    write(r, {PLAN: plan_text(features="shipping/track")})
    assert "shipping/track" in failed(tool(r, "check"))


def test_a_header_line_or_section_missing_or_out_of_order_fails(root):
    text = plan_text()
    write(root, {PLAN: text.replace("- Features: orders/cancel_order\n", "")})
    assert "Features" in failed(tool(root, "check"))
    swapped = text.replace("- Task: #212\n- Status: active\n", "- Status: active\n- Task: #212\n")
    write(root, {PLAN: swapped})
    assert "Task" in failed(tool(root, "check"))
    goal = "## Goal\nA customer or staff member can cancel an order before it ships, and the money goes back.\n\n"
    moved = text.replace(goal, "").replace("## Notes\n", "## Notes\n\n" + goal)
    write(root, {PLAN: moved})
    assert "Goal" in failed(tool(root, "check"))
    write(root, {PLAN: text.replace("## Slices", "## Pieces")})
    assert "Slices" in failed(tool(root, "check"))


def test_passing_item_without_evidence_fails_the_shape_check(root):
    write(root, {PLAN: plan_text(rows=["| A1 | Cancel a paid order | passing | |"])})
    out = failed(tool(root, "check"))
    assert "A1" in out and "evidence" in out
    # a PR alone is no evidence: it says where, not what proves it
    write(root, {PLAN: plan_text(rows=["| A1 | Cancel a paid order | passing | pr: 231 |"])})
    assert "A1" in failed(tool(root, "check"))
    write(root, {PLAN: plan_text(rows=["| A1 | Cancel a paid order | done | test: x.py::y |"])})
    out = failed(tool(root, "check"))
    assert "`done`" in out and "not started, failing, passing, dropped" in out
    write(root, {PLAN: plan_text(rows=["| | Cancel a paid order | not started | |"])})
    assert "id" in failed(tool(root, "check"))
    write(root, {PLAN: plan_text(rows=["| A1 | One | not started | |", "| A1 | Two | not started | |"])})
    assert "A1" in failed(tool(root, "check"))
    write(root, {PLAN: plan_text(rows=["| A1 | Shows return | passing | e2e: frontend/e2e/cancel.spec.ts |"])})
    ok(tool(root, "check"))


def test_evidence_naming_a_missing_test_fails_at_verify_level(root):
    """Found by parsing the file, not by collecting: a test function, a method of a test class, a parametrized
    test with or without its case."""
    for good in (A1, f"{TESTS}::TestShipped::test_shows_return", f"{TESTS}::test_who_may_cancel",
                 f"{TESTS}::test_who_may_cancel[staff]"):  # fmt: skip
        write(root, {PLAN: plan_text(rows=[f"| A1 | Cancel | passing | test: {good} |"])})
        ok(tool(root, "check"))
    for bad in (f"{TESTS}::test_gone", f"{TESTS}::TestShipped::test_gone", "backend/missing/test_x.py::test_y",
                f"{TESTS}", "../outside.py::test_y", f"{TESTS}::TestGone::test_shows_return",
                "--junitxml=x.py::test_y"):  # fmt: skip
        write(root, {PLAN: plan_text(rows=[f"| A1 | Cancel | passing | test: {bad} |"])})
        out = failed(tool(root, "check"))
        assert "A1" in out and "test" in out, bad


def test_empty_next_step_fails(root):
    write(root, {PLAN: plan_text(next_step="")})
    assert "Next step" in failed(tool(root, "check"))


def test_status_done_or_dropped_under_plans_active_fails(root):
    for status in ("done", "dropped", "finished"):
        write(root, {PLAN: plan_text(status=status)})
        out = failed(tool(root, "check"))
        assert "Status" in out and "active" in out and "paused" in out, status
    write(root, {PLAN: plan_text(status="paused")})
    ok(tool(root, "check"))


def test_dropped_item_needs_a_decision_id_that_exists(root):
    write(root, {PLAN: plan_text(rows=["| A1 | Cancel by phone | dropped | |"])})
    assert "decision" in failed(tool(root, "check"))
    write(root, {PLAN: plan_text(rows=["| A1 | Cancel by phone | dropped | decision: 0999 |"])})
    assert "0999" in failed(tool(root, "check"))
    write(root, {PLAN: plan_text(rows=["| A1 | Cancel by phone | dropped | decision: 0148 |"])})
    ok(tool(root, "check"))


def test_notes_and_the_file_have_a_length_limit(root):
    write(root, {PLAN: plan_text(notes=[f"- note {n}" for n in range(21)])})
    assert "Notes" in failed(tool(root, "check"))
    write(root, {PLAN: plan_text(notes=[f"- note {n}" for n in range(20)])})
    ok(tool(root, "check"))
    rows = [f"| A{n} | Item {n} | not started | |" for n in range(1, 100)]
    write(root, {PLAN: plan_text(rows=rows)})
    assert "120" in failed(tool(root, "check"))


def test_only_files_under_plans_active_are_checked(root):
    write(
        root,
        {
            "docs/plans/done/refunds.md": "# Plan: refunds\n- Status: done\n",  # history, never checked
            "docs/plans/README.md": "# Plans\n",
            "docs/plans/notes.txt": "anything",
        },
    )
    ok(tool(root, "check"))
    write(root, {"docs/plans/active/broken.md": "# Plan: broken\n"})
    assert "docs/plans/active/broken.md" in failed(tool(root, "check"))


def test_the_last_verified_line_has_its_shape(root):
    for good in ("none yet", "3f2a9c1 (checked: A1; to recheck by hand: none)",
                 "3f2a9c1aa0 (checked: none; to recheck by hand: A3, A4)"):  # fmt: skip
        write(root, {PLAN: plan_text(last=good)})
        ok(tool(root, "check"))
    for bad in ("yesterday", "3f2a9c1", "zz2a9c1 (checked: A1; to recheck by hand: none)"):
        write(root, {PLAN: plan_text(last=bad)})
        assert "Last verified commit" in failed(tool(root, "check")), bad


# --- make plan-resume ------------------------------------------------------------------------------------------------


def test_resume_prints_feature_decisions_and_module_wide_ones(root):
    evidence(root, {A1: "passed"})
    out = ok(tool(root, "resume", "cancel-order"))
    assert "- Next step: PR 2: write the interruption test" in out
    # the plan's feature: in full, current only (0149 is replaced by 0150)
    assert decision("0147", "Refund in full when a paid order is cancelled", "orders, payments",
                    "orders/cancel_order") in out  # fmt: skip
    assert decision("0150", "Customers may cancel too", "orders", "orders/cancel_order", supersedes="0149") in out
    assert "Cancel only by staff" not in out
    # module-wide (no Features line): one line each, so a decision tagged only with the module isn't missed
    assert re.search(r"^  0148 · Orders are kept for seven years +docs/decisions/0148-orders-are-kept\.md$", out, re.M)
    # another feature's decision and another module's are `make context`'s, not resume's
    assert "At most 50 items" not in out and "Reports count cancels apart" not in out


def test_resume_without_a_name_takes_the_one_active_plan_or_lists_them(root):
    evidence(root, {A1: "passed"})
    assert "# Plan: cancel an order" in ok(tool(root, "resume"))
    write(root, {"docs/plans/active/refunds.md": plan_text(modules="payments", features="none")})
    done = tool(root, "resume")
    assert done.returncode == 2 and "cancel-order" in done.stderr and "refunds" in done.stderr
    (root / PLAN).unlink()
    (root / "docs/plans/active/refunds.md").unlink()
    done = tool(root, "resume")
    assert done.returncode == 0 and "No active plan" in done.stdout
    assert tool(root, "resume", "nothing-here").returncode == 2


def test_resume_prints_what_changed_since_the_last_verified_commit(git_repo):
    r = git_repo
    sha = git(r, "rev-parse", "--short", "HEAD").strip()
    write(r, {PLAN: plan_text(last=f"{sha} (checked: A1; to recheck by hand: none)")})
    write(r, {"backend/modules/payments/refund.py": "def refund():\n    return None\n"})
    commit(r, "the refund")
    evidence(r, {A1: "passed"})
    out = ok(tool(r, "resume", "cancel-order"))
    assert f"Changed since {sha}" in out
    assert "backend/modules/payments/refund.py" in out


def test_resume_says_when_the_baseline_commit_is_gone_and_goes_on(git_repo, tmp_path):
    r = git_repo
    # squash-merged: the branch's own commit is unreachable once the branch is gone
    write(r, {"backend/modules/payments/refund.py": "def refund():\n    return None\n"})
    gone = commit(r, "on a branch that was squash-merged")
    git(r, "checkout", "-q", "main")
    git(r, "branch", "-D", "cancel-order")
    git(r, "reflog", "expire", "--expire=now", "--all")
    git(r, "gc", "-q", "--prune=now")
    write(r, {PLAN: plan_text(last=f"{gone} (checked: A1; to recheck by hand: none)")})
    evidence(r, {A1: "passed"})
    out = ok(tool(r, "resume", "cancel-order"))
    assert gone in out and "squash-merged" in out and "evidence run below is the baseline" in out
    assert "Changed since" not in out and "Verified automatically: A1" in out
    # shallow: the commit is older than the clone goes back
    git(r, "add", "-A")
    git(r, "commit", "-qm", "one")
    old = git(r, "rev-parse", "--short", "HEAD").strip()
    write(r, {"x.txt": "x"})
    commit(r, "two")
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{r}", str(shallow)], check=True)
    shutil.copy(r / "tools/plan.py", shallow / "tools/plan.py")
    write(shallow, {PLAN: plan_text(last=f"{old} (checked: A1; to recheck by hand: none)")})
    evidence(shallow, {A1: "passed"})
    out = ok(tool(shallow, "resume", "cancel-order"))
    assert old in out and "shallow" in out and "evidence run below is the baseline" in out
    # no git at all says so too, and goes on
    plain = shop(tmp_path / "plain", plan=plan_text(last="3f2a9c1 (checked: A1; to recheck by hand: none)"))
    evidence(plain, {A1: "passed"})
    out = ok(tool(plain, "resume", "cancel-order"))
    assert "evidence run below is the baseline" in out


def test_resume_lists_a_passing_item_whose_test_now_fails_and_exits_1(root):
    """The stand-in runner says the claimed test fails: the row is under Failed, never Verified, and resume
    exits 1. The same through the real runner, in a rendered repo: tests/pack/test_verify.py (sample)."""
    rows = [
        f"| A1 | Cancel a paid order | passing | test: {A1} |",
        f"| A2 | Refund once | passing | test: {TESTS}::test_refund_once |",
    ]
    write(root, {PLAN: plan_text(rows=rows)})
    evidence(root, {A1: "passed", f"{TESTS}::test_refund_once": "failed"})
    out = failed(tool(root, "resume", "cancel-order"))
    assert "Verified automatically: A1" in out
    assert "Failed: A2 (test_refund_once: failed)" in out and "claimed passing" in out
    assert "Continue from: A2" in out


def test_zero_collected_or_a_missing_runner_never_counts_as_evidence(root):
    """Whatever the runner can't confirm is not a pass: an id it didn't report, or no runner at all."""
    evidence(root, {})
    out = failed(tool(root, "resume", "cancel-order"))
    assert "Failed: A1 (test_customer_cancels_a_paid_order: not found)" in out
    assert "Verified automatically: none" in out
    (root / "tools/verify.py").unlink()
    out = failed(tool(root, "resume", "cancel-order"))
    assert "Failed: A1" in out and "tools/verify.py" in out


def test_a_test_missing_from_its_file_is_not_found_without_running_it(root):
    write(root, {PLAN: plan_text(rows=[f"| A1 | Cancel | passing | test: {TESTS}::test_gone |"])})
    evidence(root, {f"{TESTS}::test_gone": "passed"})  # a runner that would say passed isn't even asked
    out = failed(tool(root, "resume", "cancel-order"))
    assert "Failed: A1 (test_gone: not found)" in out
    assert not (root / ".evidence-ran.json").exists()


def test_resume_groups_items_by_what_was_really_checked(root):
    rows = [
        f"| A1 | Cancel a paid order | passing | test: {A1} · pr: 231 |",
        "| A2 | The refund | not started | |",
        "| A3 | Shows return | passing | e2e: frontend/e2e/cancel.spec.ts |",
        "| A4 | The spec says so | passing | file: docs/spec/orders.md |",
        f"| A5 | Staff and customers | passing | test: {TESTS}::test_who_may_cancel · e2e: frontend/e2e/who.spec.ts |",
        "| A6 | Cancel by phone | dropped | decision: 0148 |",
        "| A7 | Cancel twice | failing | |",
    ]
    write(root, {PLAN: plan_text(rows=rows)})
    evidence(root, {A1: "passed", f"{TESTS}::test_who_may_cancel": "passed"})
    out = ok(tool(root, "resume", "cancel-order"))
    assert json.loads((root / ".evidence-ran.json").read_text()) == [A1, f"{TESTS}::test_who_may_cancel"]
    assert "Verified automatically: A1\n" in out  # a browser-only item is never "verified automatically"
    recheck = re.search(r"^Requires recheck \(not run here\): (.*)$", out, re.M)
    assert recheck, out
    assert "A3 (e2e: frontend/e2e/cancel.spec.ts: run make e2e)" in recheck.group(1)
    assert "A4 (file: docs/spec/orders.md)" in recheck.group(1)
    assert "A5 (its tests passed; e2e: frontend/e2e/who.spec.ts: run make e2e)" in recheck.group(1)
    assert "Failed: none" in out
    assert "Pending: A2, A7" in out and "A6" not in out.split("Pending:")[1].splitlines()[0]


def test_resume_names_the_first_failed_or_unfinished_item(root):
    rows = [
        f"| A1 | Cancel | passing | test: {A1} |",
        "| A2 | Drop it | dropped | decision: 0148 |",
        "| A3 | Refund | failing | |",
        "| A4 | Return | not started | |",
    ]
    write(root, {PLAN: plan_text(rows=rows)})
    evidence(root, {A1: "passed"})
    assert "Continue from: A3" in ok(tool(root, "resume", "cancel-order"))
    write(root, {PLAN: plan_text(rows=[rows[0], rows[1]])})
    out = ok(tool(root, "resume", "cancel-order"))
    assert "Continue from: nothing" in out and "make plan-done NAME=cancel-order" in out


def test_resume_prints_a_baseline_line_only_on_a_clean_committed_green_tree(git_repo):
    r = git_repo
    rows = [f"| A1 | Cancel | passing | test: {A1} |", "| A3 | Return | passing | e2e: frontend/e2e/c.spec.ts |"]
    write(r, {PLAN: plan_text(rows=rows)})
    commit(r, "plan")
    evidence(r, {A1: "passed"})
    out = ok(tool(r, "resume", "cancel-order"))
    sha = git(r, "rev-parse", "--short", "HEAD").strip()
    assert f"Last verified commit: {sha} (checked: A1; to recheck by hand: A3)" in out
    # uncommitted work: no line, and it says why
    write(r, {"backend/modules/orders/new.py": "x = 1\n"})
    out = ok(tool(r, "resume", "cancel-order"))
    assert "Last verified commit: " + sha not in out and "uncommitted" in out
    commit(r, "more")
    # a failed claim: no line either
    evidence(r, {A1: "failed"})
    out = failed(tool(r, "resume", "cancel-order"))
    assert "(checked:" not in out.split("Continue from")[1] and "No baseline line" in out


def test_there_is_no_stamp_switch(root):
    """The agent writes the baseline line itself, in the PR that updates the rows: nothing stamps the file."""
    evidence(root, {A1: "passed"})
    before = (root / PLAN).read_bytes()
    done = tool(root, "resume", "cancel-order", "--stamp")
    assert done.returncode == 2
    ok(tool(root, "resume", "cancel-order"))
    assert (root / PLAN).read_bytes() == before
    assert "STAMP" not in (CORE_TOOLS / "plan.py").read_text()


# --- make plan-done --------------------------------------------------------------------------------------------------


def test_done_moves_the_file_only_when_every_item_is_passing_or_dropped(root):
    done = tool(root, "done", "cancel-order")
    assert done.returncode == 1 and "A2" in done.stderr and "A3" in done.stderr
    assert (root / PLAN).exists()
    rows = [f"| A1 | Cancel | passing | test: {A1} |", "| A2 | Phone | dropped | decision: 0148 |"]
    write(root, {PLAN: plan_text(rows=rows)})
    out = ok(tool(root, "done", "cancel-order"))
    assert "docs/plans/done/cancel-order.md" in out
    assert not (root / PLAN).exists()
    moved = (root / "docs/plans/done/cancel-order.md").read_text()
    assert "- Status: done" in moved and "| A2 | Phone | dropped | decision: 0148 |" in moved
    ok(tool(root, "check"))  # history isn't checked
    assert tool(root, "done", "cancel-order").returncode == 2  # nothing active by that name any more


# --- handoffs --------------------------------------------------------------------------------------------------------


def test_open_handoffs_are_listed_and_need_their_four_lines(root):
    write(
        root,
        {
            "docs/handoffs/2027-02-04-order-notes.md": (
                "- Task: #215\n- Branch: order-notes\n- Status: open\n- Next step: the notes screen\n\nMore.\n"
            ),
            "docs/handoffs/2027-01-20-old.md": "Written before the four lines.\n- Status: done\n",  # history
        },
    )
    out = ok(tool(root, "handoffs"))
    assert "docs/handoffs/2027-02-04-order-notes.md" in out and "the notes screen" in out
    assert "2027-01-20-old" not in out and "learned.md" not in out
    ok(tool(root, "check"))
    write(root, {"docs/handoffs/2027-02-05-refund.md": "- Task: #216\n- Status: open\n- Next step: refund\n"})
    out = failed(tool(root, "check"))
    assert "docs/handoffs/2027-02-05-refund.md" in out and "Branch" in out
    write(root, {"docs/handoffs/2027-02-05-refund.md": "Some notes, no lines.\n"})
    assert "docs/handoffs/2027-02-05-refund.md" in failed(tool(root, "check"))
    write(root, {"docs/handoffs/2027-02-05-refund.md": "- Task: #216\n- Branch: r\n- Status: open\n- Next step:\n"})
    assert "Next step" in failed(tool(root, "check"))
    (root / "docs/handoffs/2027-02-05-refund.md").unlink()
    (root / "docs/handoffs/2027-02-04-order-notes.md").unlink()
    assert "No open handoff" in ok(tool(root, "handoffs"))


# --- the clarify step (R069, R070 1c, 2a, 3d; R071 3) ----------------------------------------------------------------

GAP_ROWS = [
    "| Q1 | gap | orders | Can staff cancel after packing? | No: only before packing | | open |",
    "| Q2 | gap | orders | Does the customer get an email? | Yes, the order email with a cancelled line | | open |",
    "| Q3 | gap | payments | Refund delivery too? | Yes, all of it | | open |",
    "| Q4 | gap | payments | Refund to a gift card? | To the card paid with | | open |",
    "| Q5 | gap | orders | Undo a cancel? | No undo; order again | | open |",
]
APPROVAL = (
    "| Q6 | approval | orders | A new migration: the cancelled-at column | Add it | "
    "backend/modules/orders/migrations/0004_cancelled_at.py | open |"
)
APPROVAL_2 = "| Q7 | approval | payments | A new package for card refunds | Add it | pyproject.toml, uv.lock | open |"


def clarify(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return tool(root, "clarify", "cancel-order", "--today", TODAY, *args)


def statuses(root: Path) -> dict[str, str]:
    rows = re.findall(r"^\| (Q\d+) \|.*\| ([^|]+?) \|$", (root / PLAN).read_text(), re.M)
    return dict(rows)


def test_clarify_under_decide_records_the_five_as_agent_defaults_and_asks_only_for_the_approval(tmp_path):
    r = shop(tmp_path / "shop", mode="decide", plan=plan_text(questions=[*GAP_ROWS, APPROVAL]))
    out = ok(clarify(r, "--pr", "236"))
    orders = (r / "docs/spec/orders.md").read_text()
    payments = (r / "docs/spec/payments.md").read_text()
    for line in (
        "- Current behaviour (agent default, 2027-02-10, PR #236): No: only before packing",
        "- Current behaviour (agent default, 2027-02-10, PR #236): Yes, the order email with a cancelled line",
        "- Current behaviour (agent default, 2027-02-10, PR #236): No undo; order again",
    ):
        assert line in orders.split("## Current behaviour set by agents")[1].split("## Additions")[0]
    assert "- Current behaviour (agent default, 2027-02-10, PR #236): Yes, all of it" in payments
    assert "None yet.\n\n## Additions" not in orders  # the placeholder goes once a line is there
    # the PR's section, ready to paste
    picks = out.split("## Picks made for you", 1)[1]
    assert "No: only before packing" in picks and "docs/spec/orders.md" in picks and "To the card paid with" in picks
    # one question only: the approval, apart, never as a default
    assert "Questions for the owner" not in out
    ask = out.split("Approvals", 1)[1]
    assert "A new migration: the cancelled-at column" in ask
    assert "backend/modules/orders/migrations/0004_cancelled_at.py" in ask
    assert "cancelled-at" not in orders + payments  # never written as an agent default
    assert statuses(r) == {f"Q{n}": "agent default" for n in range(1, 6)} | {"Q6": "asked"}
    ok(tool(r, "check"))
    # run again: nothing is open, nothing is written twice
    again = ok(clarify(r, "--pr", "236"))
    assert "Nothing open" in again
    assert (r / "docs/spec/orders.md").read_text() == orders


def test_clarify_under_ask_puts_the_five_in_one_batch_and_asks_the_approval_separately(tmp_path):
    r = shop(tmp_path / "shop", mode="ask", plan=plan_text(questions=[*GAP_ROWS, APPROVAL]))
    before = {m: (r / f"docs/spec/{m}.md").read_text() for m in ("orders", "payments")}
    out = ok(clarify(r))
    batch = out.split("Questions for the owner", 1)[1].split("Approvals", 1)[0]
    assert len(re.findall(r"^\d+\. ", batch, re.M)) == 5
    assert "Can staff cancel after packing? My pick: No: only before packing" in batch
    assert "migration" not in batch  # the approval is never one of the questions
    ask = out.split("Approvals", 1)[1]
    assert "A new migration: the cancelled-at column" in ask and "0004_cancelled_at.py" in ask
    # R078: one reply to the questions and the approval together could never be a plain yes
    assert "apart from any question" in " ".join(ask.split()) and "Ask the owner in one message" in ask
    assert {m: (r / f"docs/spec/{m}.md").read_text() for m in ("orders", "payments")} == before
    assert "agent default" not in (r / PLAN).read_text()
    assert statuses(r) == {f"Q{n}": "asked" for n in range(1, 7)}


def test_an_approval_is_asked_even_when_the_spec_answers_everything(tmp_path):
    for mode in ("ask", "decide"):
        r = shop(tmp_path / mode, mode=mode, plan=plan_text(questions=[APPROVAL]))
        out = ok(clarify(r))  # no gap, so no PR number is needed to write one
        assert "Approvals" in out and "0004_cancelled_at.py" in out
        assert "Questions for the owner" not in out and "Picks made for you" not in out


def test_two_approvals_are_one_batched_ask_naming_both_files(tmp_path):
    r = shop(tmp_path / "shop", mode="decide", plan=plan_text(questions=[APPROVAL, APPROVAL_2]))
    out = ok(clarify(r))
    assert out.count("Approvals") == 1
    ask = out.split("Approvals", 1)[1]
    assert "0004_cancelled_at.py" in ask and "pyproject.toml, uv.lock" in ask
    assert "one message" in ask and "make decision" in ask and "What changed" in ask


def test_an_approval_is_never_defaulted_or_counted_in_the_five(tmp_path):
    r = shop(tmp_path / "shop", plan=plan_text(questions=[*GAP_ROWS, APPROVAL, APPROVAL_2]))
    ok(tool(r, "check"))  # 5 points and 2 approvals: within the cap
    defaulted = APPROVAL.replace("| open |", "| agent default |")
    write(r, {PLAN: plan_text(questions=[defaulted])})
    out = failed(tool(r, "check"))
    assert "Q6" in out and "never" in out
    write(r, {PLAN: plan_text(questions=[APPROVAL.replace("backend/modules/orders/migrations/0004_cancelled_at.py",
                                                          "")])})  # fmt: skip
    assert "files" in failed(tool(r, "check")).lower()


def test_more_than_five_open_points_is_refused(tmp_path):
    sixth = "| Q8 | gap | orders | Cancel a gift order? | Yes | | open |"
    r = shop(tmp_path / "shop", plan=plan_text(questions=[*GAP_ROWS, sixth]))
    out = failed(tool(r, "check"))
    assert "5" in out and "Defaulted" in out
    assert clarify(r, "--pr", "236").returncode == 1


def test_decide_needs_the_pr_number_for_the_agent_default_line(tmp_path):
    r = shop(tmp_path / "shop", mode="decide", plan=plan_text(questions=GAP_ROWS[:1]))
    done = clarify(r)
    assert done.returncode == 2 and "PR=" in done.stderr
    assert statuses(r) == {"Q1": "open"}


def test_an_unknown_purpose_is_a_point_only_on_the_module_that_owns_the_plan(tmp_path):
    # reports' purpose is unknown, and the plan doesn't touch it: no question
    r = shop(tmp_path / "quiet", mode="ask", plan=plan_text(questions=GAP_ROWS[:1]))
    out = ok(clarify(r))
    assert "reports" not in out
    # the owning module (the first in Modules) with an unknown purpose, raised because it blocks choosing the
    # owner: one of the at most 5 points (never demanded: test_a_purpose_point_is_never_demanded)
    r = shop(tmp_path / "owner", mode="ask", plan=plan_text(modules="reports, orders", questions=GAP_ROWS[:1]))
    row = "| Q9 | purpose | reports | What is reports for? | Daily counts of orders for the owner | | open |"
    write(r, {PLAN: plan_text(modules="reports, orders", questions=[*GAP_ROWS[:4], row])})
    out = ok(clarify(r))
    batch = out.split("Questions for the owner", 1)[1]
    assert len(re.findall(r"^\d+\. ", batch, re.M)) == 5 and "What is reports for?" in batch
    write(r, {PLAN: plan_text(modules="reports, orders", questions=[*GAP_ROWS, row])})
    assert "5" in failed(tool(r, "check"))  # it counts in the 5
    # a purpose point on a module that doesn't own the plan is not a question
    write(r, {PLAN: plan_text(modules="orders, reports", questions=[row])})
    out = failed(tool(r, "check"))
    assert "Q9" in out and "owns" in out


def test_decide_sets_an_unknown_purpose_on_its_spec_page(tmp_path):
    row = "| Q1 | purpose | reports | What is reports for? | Daily counts of orders for the owner | | open |"
    r = shop(tmp_path / "shop", mode="decide", plan=plan_text(modules="reports, orders", questions=[row]))
    ok(clarify(r, "--pr", "240"))
    page = (r / "docs/spec/reports.md").read_text()
    assert "\nPurpose: Daily counts of orders for the owner\n" in page and "Purpose: unknown" not in page
    assert "- Current behaviour (agent default, 2027-02-10, PR #240): Purpose: Daily counts" in page


def test_the_mode_comes_from_the_facts_file(tmp_path):
    r = shop(tmp_path / "shop", plan=plan_text(questions=GAP_ROWS[:1]))
    write(r, {"docs/facts.md": "# Facts\n\n## Product\nA shop.\n"})
    done = clarify(r, "--pr", "1")
    assert done.returncode == 2 and "docs/facts.md" in done.stderr and "Decides" in done.stderr


# --- the review's findings (second pass) -----------------------------------------------------------------------------


def test_printed_text_is_plain(root):
    """A plan, a decision or a handoff note is text anyone can write: an escape or a reordering mark in it never
    reaches the terminal as one."""
    write(
        root,
        {
            PLAN: plan_text(
                next_step="go\x1b[2J on",
                questions=["| Q1 | gap | orders | Ask ‮evil? | Yes\x1b]0;x\x07 | | open |"],
            ),
            "docs/handoffs/2027-02-04-x.md": "- Task: #1\n- Branch: x\n- Status: open\n- Next step: a\x1b[31mred\n",
        },
    )
    evidence(root, {A1: "passed"})
    for args in (("resume", "cancel-order"), ("handoffs",)):
        done = tool(root, *args)
        said = done.stdout + done.stderr
        assert "\x1b" not in said and "‮" not in said and "\x07" not in said, args
        assert "\\x1b" in said, args


def test_a_module_name_that_isnt_a_name_never_becomes_a_path(tmp_path):
    """architecture/layers.toml names the modules; one that isn't a plain name is no module here, so nothing
    reads or writes `docs/spec/<it>.md` outside docs/spec."""
    r = shop(tmp_path / "shop")
    write(r, {"architecture/layers.toml": 'layers = [["../../outside", "orders"], ["payments"]]\ncritical = []\n'})
    write(r, {"outside.md": "Purpose: unknown\n"})
    row = "| Q1 | gap | ../../outside | Anything? | Yes | | open |"
    write(r, {PLAN: plan_text(modules="orders, ../../outside", questions=[row])})
    assert "../../outside" in failed(tool(r, "check"))
    assert clarify(r, "--pr", "1").returncode == 1
    assert (r / "outside.md").read_text() == "Purpose: unknown\n"


def test_a_link_never_takes_a_write_outside_docs(tmp_path):
    """A plan file or a spec page that is a link to somewhere else is not written through: clarify and done
    write only inside docs/."""
    r = shop(tmp_path / "shop", mode="decide")
    outside = tmp_path / "outside.md"
    outside.write_text(plan_text(questions=GAP_ROWS[:1]))
    before = outside.read_text()
    (r / PLAN).parent.mkdir(parents=True, exist_ok=True)
    (r / PLAN).symlink_to(outside)
    assert clarify(r, "--pr", "1").returncode == 2
    assert tool(r, "done", "cancel-order").returncode == 2
    assert outside.read_text() == before and (r / PLAN).is_symlink()
    (r / PLAN).unlink()
    write(r, {PLAN: plan_text(questions=GAP_ROWS[:1])})
    page = tmp_path / "orders.md"
    page.write_text((r / "docs/spec/orders.md").read_text())
    (r / "docs/spec/orders.md").unlink()
    (r / "docs/spec/orders.md").symlink_to(page)
    done = clarify(r, "--pr", "1")
    assert done.returncode == 2 and "docs/spec/orders.md" in done.stderr
    assert "PR #1" not in page.read_text() and statuses(r) == {"Q1": "open"}


def test_resume_never_verifies_a_passing_item_that_names_no_proof(git_repo):
    """A `pr:` says where, a `decision:` why; neither shows the item works. Nor does an empty cell or a kind the
    plan doesn't know. Resume ran nothing for these, so none is "verified", and no baseline line names it."""
    r = git_repo
    rows = [
        f"| A1 | Cancel | passing | test: {A1} |",
        "| A2 | Refund | passing | pr: 236 |",
        "| A3 | Return | passing | |",
        "| A4 | Notes | passing | tests: backend/x.py::test_y |",
        "| A5 | Phone | passing | decision: 0148 |",
    ]
    write(r, {PLAN: plan_text(rows=rows)})
    commit(r, "plan")
    evidence(r, {A1: "passed"})
    out = failed(tool(r, "resume", "cancel-order"))
    assert "Verified automatically: A1\n" in out
    for rid in ("A2", "A3", "A4", "A5"):
        assert re.search(rf"^Failed: .*\b{rid} \(no test, e2e or file evidence\)", out, re.M), out
    assert "(checked:" not in out.split("Continue from")[1]


def test_resume_records_no_baseline_for_a_plan_that_fails_its_shape_check(git_repo):
    """A row whose status isn't one of the four is in no group: resume must not then say every item is finished,
    nor print a baseline line for a plan `make verify` refuses."""
    r = git_repo
    rows = [f"| A1 | Cancel | passing | test: {A1} |", "| A2 | Refund | passed | |"]
    write(r, {PLAN: plan_text(rows=rows)})
    commit(r, "plan")
    evidence(r, {A1: "passed"})
    out = tool(r, "resume", "cancel-order")
    said = out.stdout + out.stderr
    assert "Continue from: nothing" not in said and "Continue from: A2" in said
    assert "`passed` isn't a status" in said
    assert "- Last verified commit: " not in said.split("Continue from")[1] and "No baseline line" in said


def test_the_evidence_runner_must_agree_with_itself(root):
    """Only the runner's own result lines count, the first for each id, and a runner that exits non-zero while
    every line says passed has proved nothing."""
    lying = 'import sys\nids = sys.argv[sys.argv.index("--evidence") + 1:]\n'
    write(root, {"tools/verify.py": lying + 'for i in ids:\n    print(f"passed     {i}")\nraise SystemExit(1)\n'})
    out = failed(tool(root, "resume", "cancel-order"))
    assert "Verified automatically: none" in out and "Failed: A1" in out
    write(
        root,
        {
            "tools/verify.py": lying
            + 'for i in ids:\n    print(f"failed     {i}")\nfor i in ids:\n    print(f"passed     {i}")\n'
            + "raise SystemExit(1)\n"
        },
    )
    out = failed(tool(root, "resume", "cancel-order"))
    assert "Failed: A1 (test_customer_cancels_a_paid_order: failed)" in out


def test_resume_believes_a_test_named_by_its_words(git_repo):
    """A Vitest or Playwright test's name has spaces in it, and its result line is read whole."""
    r = git_repo
    a1 = "frontend/src/features/orders/logic.test.ts::an order > stays open until it ships"
    write(r, {a1.partition("::")[0]: 'test("stays open until it ships", () => {});\n'})
    write(r, {PLAN: plan_text(rows=[f"| A1 | Cancel | passing | test: {a1} |"])})
    commit(r, "plan")
    evidence(r, {a1: "passed"})
    assert "Verified automatically: A1\n" in ok(tool(r, "resume", "cancel-order"))
    evidence(r, {a1: "failed"})
    assert "Failed: A1 (an order > stays open until it ships: failed)" in failed(tool(r, "resume", "cancel-order"))


def test_a_purpose_point_is_never_demanded(tmp_path):
    """R070 3d: an unknown purpose is a clarify point only when it blocks choosing the module that owns the task.
    Every render writes `Purpose: unknown`, so demanding one on every first plan of a module would ask the owner
    a question nothing needed. The agent raises it when the owning module is in doubt; the tool never forces it."""
    r = shop(tmp_path / "shop", mode="ask", plan=plan_text(modules="reports, orders", questions=GAP_ROWS[:1]))
    out = ok(clarify(r))
    batch = out.split("Questions for the owner", 1)[1]
    assert len(re.findall(r"^\d+\. ", batch, re.M)) == 1 and "reports" not in batch.lower()
    # nothing open at all, and an unknown purpose on the owning module: nothing to ask either
    r = shop(tmp_path / "none", mode="ask", plan=plan_text(modules="reports, orders"))
    assert "Nothing open" in ok(clarify(r))


def test_a_purpose_point_needs_an_unknown_purpose_and_never_overwrites_a_known_one(tmp_path):
    """The spec page answers what the module is for: no question, and under decide no agent default may write
    over the owner's `Purpose:` line."""
    row = "| Q1 | purpose | orders | What is orders for? | Orders and refunds | | open |"
    r = shop(tmp_path / "shop", mode="decide", plan=plan_text(questions=[row]))
    before = (r / "docs/spec/orders.md").read_text()
    out = failed(tool(r, "check"))
    assert "Q1" in out and "Purpose" in out
    assert clarify(r, "--pr", "236").returncode == 1
    assert (r / "docs/spec/orders.md").read_text() == before
    assert statuses(r) == {"Q1": "open"}


def test_a_granted_approval_names_a_decision_that_names_its_files(tmp_path):
    """R071 3: a yes is bound to its exact files. `granted <id>` naming a decision about something else is an
    inferred approval: the check refuses it."""
    granted = APPROVAL.replace("| open |", "| granted 0148 |")
    r = shop(tmp_path / "shop", plan=plan_text(questions=[granted]))
    out = failed(tool(r, "check"))
    assert "Q6" in out and "0004_cancelled_at.py" in out
    yes = decision("0153", "Add the cancelled-at column", "orders").replace(
        "- What changed: docs/spec/orders.md Addition",
        "- What changed: backend/modules/orders/migrations/0004_cancelled_at.py",
    )
    write(r, {"docs/decisions/0153-cancelled-at.md": yes})
    write(r, {PLAN: plan_text(questions=[APPROVAL.replace("| open |", "| granted 0153 |")])})
    ok(tool(r, "check"))
    two = APPROVAL_2.replace("| open |", "| granted 0153 |")  # 0153 names neither pyproject.toml nor uv.lock
    write(r, {PLAN: plan_text(questions=[two])})
    out = failed(tool(r, "check"))
    assert "Q7" in out and "pyproject.toml" in out
