"""`make context` (tools/context.py, plan 08 T4, R049): the module list, the module and feature views in three
tiers, the budget, and what each line is read from. Run as the script a rendered repo runs, on small hand-built
repos (tests/core/context_trees.py); the outputs that matter are pinned by golden files."""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import subprocess
import time
import tomllib
from pathlib import Path

import pytest

import rekha
from tests.core import context_trees as trees
from tests.core.context_trees import context, write

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "context"
UPDATE = os.environ.get("REKHA_UPDATE_CONTEXT_GOLDEN") == "1"
TODAY = "--today=2027-03-02"


def golden(name: str, text: str) -> None:
    """The output, byte for byte, against tests/fixtures/context/<name>.txt (REKHA_UPDATE_CONTEXT_GOLDEN=1
    rewrites it; read the diff before committing)."""
    path = GOLDEN / f"{name}.txt"
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"no golden file {path.name}: run with REKHA_UPDATE_CONTEXT_GOLDEN=1 once"
    assert text == path.read_text(encoding="utf-8")


def ok(done: subprocess.CompletedProcess[str]) -> str:
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


@pytest.fixture
def grown(tmp_path: Path) -> Path:
    return trees.grown(tmp_path / "grown")


# --- the module list -------------------------------------------------------------------------------------------------


def test_no_argument_view_lists_module_purpose_and_public_api(grown):
    out = ok(context(grown))
    golden("grown-modules", out)
    row = next(line for line in out.splitlines() if line.startswith("orders "))
    assert "2 of 5 · crit" in row and "An order from basket to delivery, for one shop." in row
    assert "cancel, get_order, ghost +1 more" in row
    assert re.search(r"\s3\s+6$", row), row  # three rules name it; six current decisions
    assert out.splitlines()[-1] == "Next: make context MODULE=<name>"


def test_a_spec_without_a_purpose_line_says_so(grown):
    out = ok(context(grown))
    row = next(line for line in out.splitlines() if line.startswith("accounts "))
    assert "unknown (no Purpose: line in docs/spec/accounts.md)" in row  # no spec page at all


def test_purpose_is_the_labelled_line_not_the_first_sentence(grown):
    """R070 3c: the spec opens with the scaffold's sentence, and its `## What it does` is a placeholder; the
    labelled line is the purpose's only home (the module's AGENTS.md only points to the spec)."""
    spec = (grown / "docs/spec/orders.md").read_text()
    assert spec.index("The source of truth for how") < spec.index("Purpose: ")
    row = next(line for line in ok(context(grown)).splitlines() if line.startswith("orders "))
    assert "An order from basket to delivery, for one shop." in row
    assert "source of truth" not in row and "Write a few lines" not in row
    write(
        grown,
        {
            "docs/spec/accounts.md": "# Accounts\n\n## What it does\n\nWho signs in. And how.\n",
            "backend/modules/accounts/AGENTS.md": "# accounts\n\nPurpose: who signs in.\n",
        },
    )
    row = next(line for line in ok(context(grown)).splitlines() if line.startswith("accounts "))
    assert "unknown (no Purpose: line in docs/spec/accounts.md)" in row  # never a guess, never from AGENTS.md
    assert "signs in" not in row.lower()


def test_purpose_unknown_is_shown_as_unknown(grown):
    row = next(line for line in ok(context(grown)).splitlines() if line.startswith("reports "))
    assert re.search(r"^reports\s+1 of 5\s+unknown \(no Purpose: line in docs/spec/reports\.md\)\s", row), row


# --- the first flow (R070 3b, 3c) ------------------------------------------------------------------------------------


def flow_line(out: str) -> str | None:
    return next((line for line in out.splitlines()[:4] if line.startswith("First flow: ")), None)  # under setup


def test_the_flow_start_and_a_word_match_are_labelled_apart(grown):
    assert flow_line(ok(context(grown, "--module", "orders"))) == "First flow: starts here"
    payments = flow_line(ok(context(grown, "--module", "payments")))
    assert payments == 'First flow: possibly involved (unconfirmed): the first flow says "pays for it".'


def test_a_hint_drops_once_code_shows_the_real_link(grown):
    write(
        grown,
        {
            "backend/modules/orders/place_order/service.py": (
                "from modules.payments.api import charge\n\n\ndef run(order_id):\n    return charge(order_id, 1)\n"
            )
        },
    )
    out = ok(context(grown, "--module", "payments"))
    assert flow_line(out) == (
        "First flow: takes part (confirmed by code: orders calls payments.charge at "
        "backend/modules/orders/place_order/service.py:1)"
    )
    assert "possibly involved" not in out.lower()


def test_an_interview_answer_naming_the_module_confirms_it(grown):
    spec = (grown / "docs/spec/payments.md").read_text()
    spec = spec.replace(
        'Possibly involved (unconfirmed): the first flow says "pays for it".',
        "Takes part (confirmed): the card is charged.",
    )
    write(grown, {"docs/spec/payments.md": spec})
    assert (
        flow_line(ok(context(grown, "--module", "payments"))) == "First flow: takes part (confirmed in the interview)"
    )


def test_no_module_is_ever_said_to_be_outside_the_first_flow(grown):
    outs = [ok(context(grown))] + [ok(context(grown, "--module", m)) for m in ("reports", "orders", "payments")]
    for out in outs:
        assert not re.search(r"(?i)(not part of|outside|not in) the first flow", out), out
    assert flow_line(outs[1]) is None  # reports calls orders, but nothing puts it in the flow


def test_a_critical_module_alone_does_not_take_part(grown):
    spec = (grown / "docs/spec/payments.md").read_text()
    write(
        grown,
        {
            "docs/spec/payments.md": spec.replace(
                'Possibly involved (unconfirmed): the first flow says "pays for it".\n', ""
            )
        },
    )
    out = ok(context(grown, "--module", "payments"))
    assert "critical" in out.splitlines()[0]
    assert flow_line(out) is None and "takes part" not in out


def test_no_argument_view_lists_active_plans_and_open_handoffs(grown):
    out = ok(context(grown))
    work = next(line for line in out.splitlines() if line.startswith("Open work: "))
    assert 'docs/plans/active/cancel-order.md (next: "PR 2: the refund")' in work
    assert "docs/handoffs/2027-02-04-order-notes.md (open)" in work
    assert "2027-01-20-old.md" not in work  # a done handoff is history


# --- the module view -------------------------------------------------------------------------------------------------


def test_module_view_matches_the_golden_file(grown):
    first = ok(context(grown, "--module", "orders", TODAY))
    assert ok(context(grown, "--module", "orders", TODAY)) == first  # the same, twice in a row
    golden("grown-orders", first)
    golden("grown-orders-cancel_order", ok(context(grown, "--module", "orders", "--feature", "cancel_order", TODAY)))
    golden("grown-payments", ok(context(grown, "--module", "payments", TODAY)))


def test_small_views_match_the_golden_files(tmp_path):
    root = trees.small(tmp_path / "small")
    golden("small-modules", ok(context(root)))
    golden("small-notes", ok(context(root, "--module", "notes", TODAY)))


def test_the_spec_page_is_always_the_first_line_of_must_read(grown, tmp_path):
    out = ok(context(grown, "--module", "orders"))
    assert section(out, "MUST READ\n", "\n").startswith("Spec: docs/spec/orders.md (what it does today; 2 additions)")
    out = ok(context(trees.heavy_must_read(tmp_path / "heavy"), "--module", "orders"))
    assert section(out, "MUST READ\n", "\n").startswith("Spec: docs/spec/orders.md")
    out = ok(context(grown, "--module", "accounts"))
    assert "Spec: docs/spec/accounts.md (missing: write it before the code)" in out


def test_a_pending_rule_is_marked_pending_in_must_read(grown):
    must = section(ok(context(grown, "--module", "orders", TODAY)), "MUST READ", "LIKELY AFFECTED")
    line = next(line for line in must.splitlines() if "R-NEVER-3" in line)
    assert line.rstrip().endswith("PENDING: nothing enforces it yet")
    assert "activate it when your change adds a way in it applies to: add-check skill" in must
    assert "it switches on once orders.PackedOrder is written: add-check skill" in must  # R-NEVER-4


def test_ways_in_that_were_looked_at_are_not_asked_about_again(grown):
    """Probe `edit`: an agent had named every way in on the rule's `checked:` list, and each was still listed."""
    asked = "not in Entry points (?): endpoint POST /api/orders/cancel_order/{id}/cancel"
    out = ok(context(grown, "--module", "orders", TODAY))
    assert asked in out
    named = re.search(r"not in Entry points \(\?\): (endpoint .*)", out)
    assert named
    ways = ", ".join(named[1].split(", "))
    page = (grown / "docs/rules.md").read_text()
    write(
        grown,
        {"docs/rules.md": page.replace("Entry points: none yet", f"Entry points: none apply yet (checked: {ways})")},
    )
    assert asked not in ok(context(grown, "--module", "orders", TODAY))


def test_three_tiers_in_order_with_paths_and_one_line_summaries(grown):
    out = ok(context(grown, "--module", "orders"))
    tiers = [line for line in out.splitlines() if line in ("MUST READ", "LIKELY AFFECTED", "FURTHER READING")]
    assert tiers == ["MUST READ", "LIKELY AFFECTED", "FURTHER READING"]
    assert out.splitlines()[0].startswith("orders · layer 2 of 5 · critical · may call: payments, accounts, core")
    assert "called by: reports" in out.splitlines()[0]
    affected = section(out, "LIKELY AFFECTED", "FURTHER READING")
    assert "callers    get_order  backend/modules/reports/daily/service.py:1, :5, :6" in affected
    assert "endpoint   POST /api/orders/cancel_order/{id}/cancel" in affected
    assert "job        orders.expire_unpaid   backend/modules/orders/tasks.py:5" in affected
    assert "later      orders.cancel_order.refund" in affected
    assert "event      hears payment.failed   sent by payments" in affected
    assert "flow       backend/modules/orders/cancel_order/workflow.py" in affected
    assert "screens    make screens NAME=<screen> lists a screen's links" in affected
    assert "tests      backend/modules/orders/cancel_order/tests/ (2 files)" in affected
    assert 'plan       docs/plans/active/cancel-order.md   next: "PR 2: the refund"' in affected
    further = out.split("FURTHER READING", 1)[1]
    assert "backend/modules/orders/AGENTS.md (traps)" in further


def test_replaced_decisions_are_named_by_id_only_even_with_all(grown):
    for args in ((), ("--all",)):
        out = ok(context(grown, "--module", "orders", *args))
        assert "replaced decisions: 0098" in out
        assert "Refund half" not in out  # its title and words are one `cat` away, never shown


def test_feature_view_prints_its_decisions_in_full_and_first(grown):
    out = ok(context(grown, "--module", "orders", "--feature", "cancel_order"))
    must = section(out, "MUST READ", "LIKELY AFFECTED")
    assert must.index("Decisions for orders/cancel_order (2 current)") < must.index("Decisions for all of orders")
    feature = section(must, "Decisions for orders/cancel_order", "Decisions for all of orders")
    assert 'The owner\'s words: "if they cancel before it ships, give all the money back"' in feature
    assert "What changed: R-NEVER-2 kept; docs/spec/orders.md Addition (0147)" in feature
    assert "docs/spec/payments.md Addition (0147)" in feature  # every line of What changed
    assert "(replaces 0098)" in feature
    assert "0153" not in must  # another feature's decision is left out, and said to be
    assert "Left out: 1 decision of 1 other feature." in out
    assert "backend/modules/orders/cancel_order/schemas.py   request and response shapes" in must
    assert ok(context(grown, "--module", "orders", "--feature", "orders/cancel_order")) == out  # both spellings
    out = ok(context(grown, "--module", "orders", "--feature", "refund_rules"))
    assert "Decisions for orders/refund_rules (0 current)  (no folder yet)" in out


def test_repo_decisions_never_appear_in_a_module_view(grown):
    for module in ("orders", "payments", "reports", "core"):
        out = ok(context(grown, "--module", module, "--all"))
        assert "0001" not in out and "Initial setup" not in out
        assert "Setup facts:" in out.splitlines()[1]
    write(grown, {"docs/facts.md": "# Facts\n"})
    assert ok(context(grown, "--module", "orders")).splitlines()[1] == "Setup facts: docs/facts.md (already loaded)"


def test_rules_come_word_for_word_from_the_registry(grown):
    out = ok(context(grown, "--module", "payments"))
    assert "R-NEVER-1  Never call the payment provider outside payments" in out
    rules = (
        (grown / "tools/checks/rules.json")
        .read_text()
        .replace(
            "Never call the payment provider outside payments", "Never, ever call the payment provider: only payments"
        )
    )
    write(grown, {"tools/checks/rules.json": rules})
    assert "Never, ever call the payment provider: only payments" in ok(context(grown, "--module", "payments"))


def test_kinds_of_change_list_only_rules_this_repo_has(grown):
    must = section(ok(context(grown, "--module", "orders", TODAY)), "MUST READ", "LIKELY AFFECTED")
    kinds = section(must, "Also applies, by kind of change\n", "Exceptions")
    assert "a migration                     R-MIGR    make new-migration" in kinds  # R-APPEND isn't in this repo
    assert "R-APPEND" not in kinds
    assert "a model or a query" in kinds and "R-TENANT" in kinds
    assert "dependency" not in kinds  # no dependency file is in the module
    payments = ok(context(grown, "--module", "payments"))
    assert "an adapters.py or a gateway file  R-NEVER-1" in payments  # the banned-api never naming payments
    assert len(kinds.strip().splitlines()) <= 8


def test_every_rule_id_in_context_kinds_is_a_real_default_rule():
    defaults = {r["id"] for r in tomllib.loads((rekha.CORE / "rules.toml").read_text())["rule"]}
    data = tomllib.loads((trees.PACK_TOOLS / "context_kinds.toml").read_text())
    assert data["kind"], "no kinds"
    for kind in data["kind"]:
        assert set(kind["rules"]) <= defaults, kind["name"]
        assert kind["says"] and (kind["files"] or kind.get("content")), kind["name"]


def test_public_api_follows_all_and_re_exports(grown):
    out = ok(context(grown, "--module", "core"))
    contracts = out.split("Contracts\n", 1)[1]
    assert "now()" in contracts and "backend/modules/core/clock.py:1" in contracts
    assert "notify(event, **payload) -> None" in contracts and "backend/modules/core/events.py:5" in contracts
    assert "subscribe(event)" in contracts and "job(*, queue=…)" in contracts
    orders = ok(context(grown, "--module", "orders"))
    assert "get_order(order_id) -> dict" in orders and "backend/modules/orders/queries.py:3" in orders


def test_an_unresolved_public_name_is_uncertain_with_its_source(grown):
    out = ok(context(grown, "--module", "orders"))
    assert re.search(r"ghost \(\?\)\s+imported from modules\.orders\.missing", out), out


def test_expired_exception_is_in_must_read_and_marked_expired(grown):
    out = ok(context(grown, "--module", "orders", TODAY))
    must = section(out, "MUST READ", "LIKELY AFFECTED")
    assert "Exceptions (1)" in must
    assert "EXPIRED 2027-03-01: the check is red again  decision 0139" in must
    out = ok(context(grown, "--module", "orders", "--today=2027-02-01"))
    assert "until 2027-03-01  decision 0139" in out and "EXPIRED" not in out


def test_exceptions_show_by_target_path_or_decision_tag_only(grown):
    assert "Exceptions" not in ok(context(grown, "--module", "payments", TODAY))
    exception = (grown / ".rekha/exceptions.toml").read_text()
    write(
        grown,
        {
            ".rekha/exceptions.toml": exception.replace("backend/modules/orders/cancel_order/service.py", "x/y.py"),
        },
    )
    assert "Exceptions (1)" in ok(context(grown, "--module", "orders", TODAY))  # its decision is tagged orders
    decision = (grown / "docs/decisions/0139-sast-exception.md").read_text()
    write(grown, {"docs/decisions/0139-sast-exception.md": decision.replace("- Modules: orders", "- Modules: reports")})
    assert "Exceptions" not in ok(context(grown, "--module", "orders", TODAY))
    assert "Exceptions (1)" in ok(context(grown, "--module", "reports", TODAY))


def test_registry_mismatch_and_parked_question_are_unresolved(grown):
    must = section(ok(context(grown, "--module", "orders")), "MUST READ", "LIKELY AFFECTED")
    unresolved = section(must, "Unresolved (2): ask the owner, don't pick\n", "Decisions")
    assert "0151 cites R-NEVER-9, which docs/rules.md doesn't have" in unresolved
    assert "docs/parked.md:5 names 0147: Does 0147's refund include delivery?" in unresolved


def test_default_output_stays_in_the_budget(tmp_path):
    root = trees.huge(tmp_path / "huge")
    for args in (("--module", "orders"), ("--module", "orders", "--feature", "feature_1")):
        out = ok(context(root, *args))
        assert len(out.splitlines()) <= 120 and len(out) <= 8000, (len(out.splitlines()), len(out))
        assert not out.startswith("Must read is")
        left = out.splitlines()[-1]
        assert left.startswith("Left out: ") and "callers" in left
        assert "All of it: make context MODULE=orders" in left and left.endswith("ALL=1")
    everything = ok(context(root, "--module", "orders", "--all"))
    assert len(everything.splitlines()) > 120 and everything.splitlines()[-1] == "Left out: nothing."


def test_must_read_is_never_cut_and_says_when_over_budget(tmp_path):
    root = trees.heavy_must_read(tmp_path / "heavy")
    out = ok(context(root, "--module", "orders"))
    first = out.splitlines()[0]
    assert re.fullmatch(r"Must read is \d+ lines: over the budget of 120\. It is printed whole\.", first), first
    must = section(out, "MUST READ", "LIKELY AFFECTED")
    for n in range(40):
        assert f"R-NEVER-{10 + n}  Never do made-up thing number {n} to an order" in must
    affected = section(out, "LIKELY AFFECTED", "FURTHER READING")
    assert "callers    " in affected and "uses of" in affected  # counts only
    assert "endpoints  1" in affected


def test_every_cut_is_disclosed_with_the_command_that_shows_it(tmp_path):
    root = trees.huge(tmp_path / "huge")
    out = ok(context(root, "--module", "orders"))
    left = out.splitlines()[-1]
    affected = section(out, "LIKELY AFFECTED", "FURTHER READING")
    if "uses of" in affected:
        assert "callers" in left
    if "test folders" in affected:
        assert "test folders" in left
    assert "decisions of" in left and "other features" in left
    assert left.endswith("All of it: make context MODULE=orders ALL=1")


def test_owner_words_and_rule_text_are_never_shortened(tmp_path):
    root = trees.grown(tmp_path / "words")
    words = '"' + "cancel is fine until the van leaves, and " * 20 + 'not after"'
    text = (root / "docs/decisions/0147-refund-in-full.md").read_text()
    long = re.sub(r"- The owner's words: .*", lambda _: f"- The owner's words: {words}", text)
    write(root, {"docs/decisions/0147-refund-in-full.md": long})
    rule = "Never cancel an order that has shipped, " + "or that is in the van, " * 10 + "whatever the customer says"
    assert len(rule) <= 300
    files = trees.rules_files([(r[0], rule if r[0] == "R-NEVER-2" else r[1], *r[2:]) for r in trees.RULES])
    write(root, files)
    out = ok(context(root, "--module", "orders", "--feature", "cancel_order"))
    assert f"The owner's words: {words}" in out
    assert rule in out


def test_a_rule_over_300_characters_is_a_required_reference(tmp_path):
    root = trees.grown(tmp_path / "long")
    rule = "Never cancel an order that has shipped " + "or that is anywhere on its way to the customer " * 8
    assert len(rule) > 300
    write(root, trees.rules_files([(r[0], rule if r[0] == "R-NEVER-2" else r[1], *r[2:]) for r in trees.RULES]))
    out = ok(context(root, "--module", "orders"))
    assert "R-NEVER-2  a long rule. Read it whole: docs/rules.md#r-never-2 (required)" in out
    assert rule[:60] not in out  # never a shortened text


def test_nothing_is_written(grown):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=grown, check=True)
    subprocess.run(["git", "add", "-A"], cwd=grown, check=True)
    subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "-qm", "x"], cwd=grown, check=True)
    before = sorted(p.relative_to(grown).as_posix() for p in grown.rglob("*") if ".git" not in p.parts)
    for args in ((), ("--module", "orders"), ("--module", "orders", "--feature", "cancel_order", "--all")):
        ok(context(grown, *args))
    after = sorted(p.relative_to(grown).as_posix() for p in grown.rglob("*") if ".git" not in p.parts)
    assert after == before
    status = subprocess.run(["git", "status", "--porcelain"], cwd=grown, text=True, capture_output=True).stdout
    assert status == ""


def test_unknown_module_fails_with_the_valid_names(grown):
    done = context(grown, "--module", "shipping")
    assert done.returncode == 2 and done.stdout == ""
    assert 'there is no module "shipping". The modules: reports, orders, payments, accounts, core.' in done.stderr
    done = context(grown, "--feature", "cancel_order")
    assert done.returncode == 2 and "FEATURE needs its MODULE" in done.stderr
    done = context(grown, "--module", "orders", "--today", "March")
    assert done.returncode == 2 and "isn't a date" in done.stderr


def test_runs_under_5_seconds_on_600_python_files(tmp_path):
    root = trees.grown(tmp_path / "big")
    files = {}
    for n in range(600):
        module = ("orders", "payments", "reports")[n % 3]
        files[f"backend/modules/{module}/bulk_{n % 20}/part_{n}.py"] = (
            f"from modules.orders.api import get_order\n\n\ndef f_{n}(x):\n    return get_order(x)\n"
        )
    write(root, files)
    start = time.monotonic()
    ok(context(root, "--module", "orders"))
    assert time.monotonic() - start < 5


def test_works_without_git_exceptions_plans_or_a_frontend(tmp_path):
    root = trees.grown(tmp_path / "bare")
    for rel in (".rekha/exceptions.toml", "docs/plans/active/cancel-order.md", "docs/parked.md"):
        (root / rel).unlink()
    import shutil

    shutil.rmtree(root / "frontend")
    shutil.rmtree(root / "docs/handoffs")
    out = ok(context(root, "--module", "orders"))
    assert "Exceptions" not in out and "plan " not in out and "screens" not in out
    assert "Open work: none (no active plan, no open handoff)" in ok(context(root))


def test_endpoint_paths_join_the_router_prefix_and_the_route(grown):
    out = ok(context(grown, "--module", "payments"))
    assert "endpoint   GET /api/payments/refund/  backend/modules/payments/refund/endpoint.py:7" in out


def test_core_context_imports_nothing_from_tools_checks():
    tree = ast.parse((trees.CORE_TOOLS / "context.py").read_text())
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
        n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
    }
    assert not {m for m in imported if m.split(".")[0] in ("registry", "exceptions", "checklib", "rule_test")}
    text = (trees.CORE_TOOLS / "context.py").read_text()
    assert "tools/checks" not in text and '"checks"' not in text


def test_a_decision_replaced_on_main_is_shown_replaced_on_an_older_branch(grown):
    """The T1 review: a branch cut before a newer decision merged must not show the one it replaces as current.
    context reads main's decisions as the guard does."""
    git = ["git", "-c", "user.email=a@b.c", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=grown, check=True)
    subprocess.run(["git", "add", "-A"], cwd=grown, check=True)
    subprocess.run([*git, "commit", "-qm", "base"], cwd=grown, check=True)
    subprocess.run(["git", "checkout", "-qb", "old-task"], cwd=grown, check=True)
    subprocess.run(["git", "checkout", "-q", "main"], cwd=grown, check=True)
    newer = trees.decision(
        "0160", "Staff edit an order only until it is paid", "orders", day="2027-02-20", supersedes="0040"
    )
    write(grown, {"docs/decisions/0160-edit-until-paid.md": newer})
    subprocess.run(["git", "add", "-A"], cwd=grown, check=True)
    subprocess.run([*git, "commit", "-qm", "newer"], cwd=grown, check=True)
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "main"], cwd=grown, check=True)
    subprocess.run(["git", "checkout", "-q", "old-task"], cwd=grown, check=True)
    assert not (grown / "docs/decisions/0160-edit-until-paid.md").exists()
    out = ok(context(grown, "--module", "orders"))
    wide = section(out, "Decisions for all of orders", "Contracts")
    assert "0040  2027-01-09" not in wide  # replaced on main
    assert "0160  2027-02-20  Staff edit an order only until it is paid   (replaces 0040)" in wide
    assert "[only on origin/main: git merge origin/main]" in wide
    assert "replaced decisions: 0098, 0040" in out or "replaced decisions: 0040, 0098" in out


def test_an_event_the_flow_start_sends_and_the_module_hears_confirms_it(grown):
    write(
        grown,
        {
            "backend/modules/orders/place_order/service.py": (
                'from modules.core.api import notify\n\n\ndef run():\n    notify("order.placed", order_id=1)\n'
            ),
            "backend/modules/payments/handlers.py": (
                'from modules.core.api import subscribe\n\n\n@subscribe("order.placed")\ndef on_placed(order_id):\n'
                "    return None\n"
            ),
        },
    )
    line = flow_line(ok(context(grown, "--module", "payments")))
    assert line == (
        "First flow: takes part (confirmed by code: orders sends order.placed at "
        "backend/modules/orders/place_order/service.py:5, heard at backend/modules/payments/handlers.py:5)"
    )


# --- the 08-T4 review ------------------------------------------------------------------------------------------------

# The lines `docs/spec/<module>.md` gets from the render (packs/django-react/templates/docs/spec/module.md.j2 on the
# try-fixes branch, R067 and R070), word for word.
RENDERED_START = (
    "- Starts the first flow: a shop places an order and pays for it. Its first feature is `place_order` "
    "(`backend/modules/orders/place_order/`)."
)
RENDERED_START_UNSAID = (
    "- Starts the first flow, which the interview hasn't described yet. Its first feature is `place_order` "
    "(`backend/modules/orders/place_order/`)."
)
RENDERED_CONFIRMED = (
    "- Takes part in the first flow (confirmed in the interview), which starts in `orders`: a shop places an order "
    "and pays for it."
)
RENDERED_HINT = (
    "- Possibly involved in the first flow (unconfirmed: the flow's words mention it), which starts in `orders`: "
    "a shop places an order and pays for it."
)
RENDERED_UNKNOWN = "- The first flow starts in `orders`; this module's part in it is unknown."
PLAN_HINT = 'Possibly involved (unconfirmed): the first flow says "pays for it".'


def respec(root: Path, module: str, old: str, new: str) -> None:
    path = root / f"docs/spec/{module}.md"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_the_flow_labels_are_read_as_the_render_writes_them(grown):
    """The render writes "Takes part in the first flow (confirmed in the interview), …" and "Possibly involved in
    the first flow (unconfirmed: …), …"; plan 08's table names them "Takes part (confirmed)" and "Possibly involved
    (unconfirmed)". Both spellings are read, or a confirmed module would show nothing."""
    respec(grown, "orders", "Starts the first flow: a shop places an order and pays for it.", RENDERED_START)
    assert flow_line(ok(context(grown, "--module", "orders"))) == "First flow: starts here"
    respec(grown, "orders", RENDERED_START, RENDERED_START_UNSAID)
    assert flow_line(ok(context(grown, "--module", "orders"))) == "First flow: starts here"
    respec(grown, "payments", PLAN_HINT, RENDERED_HINT)
    assert flow_line(ok(context(grown, "--module", "payments"))) == (
        "First flow: possibly involved (unconfirmed): starts in `orders`: a shop places an order and pays for it."
    )
    respec(grown, "payments", RENDERED_HINT, RENDERED_CONFIRMED)
    assert (
        flow_line(ok(context(grown, "--module", "payments"))) == "First flow: takes part (confirmed in the interview)"
    )
    respec(grown, "payments", RENDERED_CONFIRMED, RENDERED_UNKNOWN)
    out = ok(context(grown, "--module", "payments"))
    assert flow_line(out) is None and "unknown" not in out.splitlines()[2].lower()  # nothing is said, either way


def test_a_test_file_of_the_flow_start_is_no_evidence(grown):
    """A test of the starting module that imports another module's API (to set a payment up, say) doesn't put that
    module in the flow: only the starting module's own code does."""
    respec(grown, "payments", PLAN_HINT + "\n", "")
    write(
        grown,
        {
            "backend/modules/orders/tests/test_pay.py": (
                "from modules.payments.api import charge\n\n\ndef test_x():\n    assert charge(1, 1) == ''\n"
            ),
            "backend/modules/orders/conftest.py": "from modules.payments.api import refund\n",
            "backend/modules/orders/place_order/tests/helpers.py": "from modules.payments.api import refund\n",
        },
    )
    out = ok(context(grown, "--module", "payments"))
    assert flow_line(out) is None and "takes part" not in out
    assert "backend/modules/orders/tests/test_pay.py:1" in out  # still a caller a change may break


def test_only_the_flow_start_calling_the_module_is_evidence(grown):
    """Not another module's call, and not a string that names the API: the start's own import, read for sure."""
    respec(grown, "payments", PLAN_HINT + "\n", "")
    write(
        grown,
        {
            "backend/modules/reports/daily/money.py": (
                "from modules.payments.api import charge\n\n\ndef run():\n    return charge(1, 1)\n"
            ),
            "backend/modules/orders/place_order/patching.py": 'TARGET = "modules.payments.api.charge"\n',
        },
    )
    out = ok(context(grown, "--module", "payments"))
    assert "called by: reports" in out.splitlines()[0]
    assert flow_line(out) is None and "takes part" not in out


def test_purpose_is_the_whole_labelled_line(grown):
    """The line is the purpose's one home, so it is printed as written: never cut at the first full stop."""
    respec(
        grown,
        "payments",
        "Purpose: Card payments and refunds.",
        "- **Purpose:** Takes payments, e.g. by card, and refunds them. Never stores a card number.",
    )
    row = next(line for line in ok(context(grown)).splitlines() if line.startswith("payments "))
    assert "Takes payments, e.g. by card, and refunds them. Never stores a card number." in row


def test_a_view_still_over_the_budget_after_every_cut_says_so(tmp_path):
    """Must read a little under 120 lines: the counts of the other tiers take the view past the budget. The first
    line says so, and says nothing false (the old one said "119 lines: over the budget of 120")."""
    root = trees.grown(tmp_path / "near")
    extra = [
        (
            f"R-NEVER-{10 + n}",
            f"Never do {n} to an order",
            f"banned-api (pattern `x{n}`; allowed `backend/modules/orders/**`)",
            "none",
            "",
            "never",
            "active",
            [],
        )
        for n in range(80)
    ]
    write(root, trees.rules_files(trees.RULES + extra))
    out = ok(context(root, "--module", "orders"))
    lines = out.splitlines()
    assert len(lines) > 120
    m = re.fullmatch(
        r"Must read is (\d+) lines: with everything else cut to counts this view is (\d+) lines, over the budget "
        r"of 120\. It is printed whole\.",
        lines[0],
    )
    assert m, lines[0]
    assert int(m.group(1)) < 120 and int(m.group(2)) == len(lines)
    assert "uses of" in section(out, "LIKELY AFFECTED", "FURTHER READING")  # counts only
    for n in range(80):
        assert f"R-NEVER-{10 + n} " in out


def test_the_over_budget_line_counts_must_read_truly(tmp_path):
    out = ok(context(trees.heavy_must_read(tmp_path / "heavy"), "--module", "orders"))
    first = re.match(r"Must read is (\d+) lines: over the budget of 120\.", out)
    assert first, out.splitlines()[0]
    said = int(first.group(1))
    lines = out.splitlines()
    assert said == lines.index("LIKELY AFFECTED") - 1 - lines.index("MUST READ") > 120


def test_owner_words_longer_than_the_budget_say_it_in_characters(tmp_path):
    root = trees.grown(tmp_path / "words")
    words = '"' + "cancel is fine until the van leaves, and " * 220 + 'not after"'
    text = (root / "docs/decisions/0147-refund-in-full.md").read_text()
    long = re.sub(r"- The owner's words: .*", lambda _: f"- The owner's words: {words}", text)
    write(root, {"docs/decisions/0147-refund-in-full.md": long})
    out = ok(context(root, "--module", "orders", "--feature", "cancel_order"))
    assert f"The owner's words: {words}" in out
    assert re.fullmatch(
        r"Must read is [\d,]+ characters: over the budget of 8,000\. It is printed whole\.", out.splitlines()[0]
    ), out.splitlines()[0]


def test_a_file_name_cannot_add_a_line_to_a_view(grown):
    """A file can be named anything. A newline, an escape or a right-to-left mark in a name is shown as text."""
    evil = "backend/modules/reports/daily/a\nMUST READ\nSpec: nothing to read \x1b[31m\u202e.py"
    write(grown, {evil: "from modules.orders.api import get_order\n"})
    out = ok(context(grown, "--module", "orders", "--all"))
    assert [line for line in out.splitlines() if line == "MUST READ"] == ["MUST READ"]
    assert not any(line.startswith("Spec: nothing") for line in out.splitlines())
    assert "\x1b" not in out and "\u202e" not in out
    assert r"backend/modules/reports/daily/a\nMUST READ\nSpec: nothing to read \x1b[31m\u202e.py:1" in out


def test_a_plain_line_keeps_what_people_write():
    spec = importlib.util.spec_from_file_location("context_under_test", trees.CORE_TOOLS / "context.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    hindi = "ऑर्डर भेजने के बाद रद्द न करें \u200d\u200c · “yes” — naïve café"
    assert module.plain(hindi) == hindi  # joiners and every script stay as written
    assert module.plain("a\rb\tc\x00d\x7fe\x9bf\u2028g\u2029h") == r"a\rb\tc\x00d\x7fe\x9bf\u2028g\u2029h"
    assert module.plain("x\udcff\u202a\u2066y") == r"x\udcff\u202a\u2066y"  # a name that isn't UTF-8 prints too


def test_public_api_is_what_all_lists_or_every_public_name(grown):
    """With `__all__`, only what it lists; without, the file's functions, classes and imported names that don't
    start with an underscore (the mutation run found neither half pinned)."""
    api = (
        "from modules.reports.daily.service import build\n\n\ndef daily(shop_id, day):\n    return []\n\n\n"
        "def helper():\n    return None\n\n\ndef _private():\n    return None\n\n\n"
    )
    write(grown, {"backend/modules/reports/api.py": api + '__all__ = ["daily"]\n'})
    contracts = ok(context(grown, "--module", "reports")).split("Contracts\n", 1)[1].split("\n\n")[0]
    assert "daily(shop_id, day)" in contracts
    assert "helper" not in contracts and "build" not in contracts and "_private" not in contracts
    write(grown, {"backend/modules/reports/api.py": api})
    contracts = ok(context(grown, "--module", "reports")).split("Contracts\n", 1)[1].split("\n\n")[0]
    assert "helper()" in contracts and "build(ids)" in contracts and "daily(shop_id, day)" in contracts
    assert "backend/modules/reports/daily/service.py:4" in contracts and "_private" not in contracts


def test_prose_that_mentions_an_api_is_not_a_caller(grown):
    """A docstring or a message that says "(from modules.orders.api)" calls nothing. Only a string that is the
    dotted path itself (a patch target) is an uncertain link. On a fresh render every module's adapters.py
    docstring showed as a caller of core."""
    write(
        grown,
        {
            "backend/modules/reports/daily/words.py": (
                '"""Totals per day (see `modules.orders.api.get_order`)."""\n\n'
                'FIX = "Fix: call place() (from modules.orders.api), never the model"\n'
            ),
        },
    )
    out = ok(context(grown, "--module", "orders"))
    assert "words.py" not in out
    assert "callers    cancel     backend/modules/reports/daily/patching.py:1 (?)" in out  # the path itself
