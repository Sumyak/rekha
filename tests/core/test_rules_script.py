"""Plan 08 T0: `tools/rules.py`, the shared rule rebuild (`make rules`). A plain stdlib script in the rendered
repo; Rekha's render imports the same file, so the two can't differ. T3 adds `check`'s other halves and the
facts block, T9 adds `activate`."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from rekha.render import render
from rekha.shared import RULES_TOOL, rules_tool
from tests.helpers import load
from tests.pack.conftest import render_variant

RULES_JSON = "tools/checks/rules.json"


def run_rules(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """As `make verify` runs it: -P leaves tools/ off the path, and -S Rekha's own packages (a repo has none)."""
    return subprocess.run(
        [sys.executable, "-P", "-S", "tools/rules.py", *args], cwd=repo, text=True, capture_output=True, timeout=60
    )


def profile_of(repo: Path) -> dict:
    return json.loads((repo / ".rekha/profile.json").read_text(encoding="utf-8"))


def write_profile(repo: Path, data: dict) -> None:
    (repo / ".rekha/profile.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def manifest_entry(repo: Path, rel: str) -> dict:
    return json.loads((repo / ".rekha/manifest.json").read_text(encoding="utf-8"))["files"][rel]


@pytest.fixture
def repo(tmp_path) -> Path:
    return render_variant(tmp_path, "repo", lambda data: None, profile="full-high")


def changed_profile(repo: Path) -> dict:
    """A new never's wording, a changed parameter and one activated target: what an owner's later decisions do."""
    data = profile_of(repo)
    data["nevers"][0]["text"] = "Never call the payment provider from outside the payments module"
    data["nevers"][1]["params"]["table"] = "orders.Packing"
    data["activated"] = [{"rule": "R-NEVER-3", "target": "orders", "decision": "0002"}]
    return data


def test_the_script_is_rendered_owned_and_executable(repo):
    assert (repo / "tools/rules.py").read_bytes() == RULES_TOOL.read_bytes()
    entry = manifest_entry(repo, "tools/rules.py")
    assert entry["kind"] == "owned" and entry["mode"] == "755"
    assert "\nrules:\n\t@$(TOOL) tools/rules.py sync\n" in (repo / "Makefile").read_text()


def test_make_rules_rebuilds_the_never_rows_and_skips_a_missing_facts_file(repo, tmp_path):
    rules = repo / RULES_JSON
    before = json.loads(rules.read_text(encoding="utf-8"))
    write_profile(repo, changed_profile(repo))
    # A repo rendered before plan 08 T2 wrote the facts file: neither the file nor its manifest entry.
    (repo / "docs/facts.md").unlink()
    manifest = json.loads((repo / ".rekha/manifest.json").read_text(encoding="utf-8"))
    del manifest["files"]["docs/facts.md"]
    (repo / ".rekha/manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    done = run_rules(repo, "sync")
    assert done.returncode == 0, done.stdout + done.stderr
    after = json.loads(rules.read_text(encoding="utf-8"))
    by = {r["id"]: r for r in after}
    assert by["R-NEVER-1"]["text"] == "Never call the payment provider from outside the payments module"
    assert (by["R-NEVER-2"]["state"], by["R-NEVER-2"]["waiting"]) == ("pending", ["orders.Packing"])
    assert (by["R-NEVER-3"]["state"], by["R-NEVER-3"]["waiting"]) == ("active", [])
    # the default rows are left as the render wrote them, in place
    assert [r for r in after if r["source"] == "default"] == [r for r in before if r["source"] == "default"]
    # what changed, and each new fingerprint
    assert "R-NEVER-1" in done.stdout and "R-NEVER-2" in done.stdout and "R-NEVER-3" in done.stdout
    assert by["R-NEVER-1"]["fingerprint"] in done.stdout and by["R-NEVER-2"]["fingerprint"] in done.stdout
    assert "docs/facts.md isn't there yet" in done.stdout  # skipped, and said

    # the manifest's hash follows, with no decision key: the render wrote it, in effect
    entry = manifest_entry(repo, RULES_JSON)
    assert entry["sha256"] == hashlib.sha256(rules.read_bytes()).hexdigest() and "decision" not in entry

    # byte for byte what a render of the same profile writes, so a later render sees no drift
    fresh = tmp_path / "fresh"
    (fresh / ".rekha").mkdir(parents=True)
    (fresh / ".rekha/profile.json").write_bytes((repo / ".rekha/profile.json").read_bytes())
    render(fresh / ".rekha/profile.json", fresh)
    assert (fresh / RULES_JSON).read_bytes() == rules.read_bytes()
    render(repo / ".rekha/profile.json", repo)  # no OwnedDrift: the synced file is what the render writes


def test_make_rules_says_the_facts_never_block_is_up_to_date(repo):
    # Plan 08 T3 (was: "isn't rebuilt yet", T0): make rules now rebuilds the facts file's `## Never` block too.
    assert (repo / "docs/facts.md").is_file()
    done = run_rules(repo, "sync")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "docs/facts.md: its `## Never` block is already up to date." in done.stdout


def test_make_rules_with_nothing_to_do_says_so(repo):
    before = (repo / RULES_JSON).read_bytes()
    done = run_rules(repo, "sync")
    assert done.returncode == 0 and "already up to date" in done.stdout, done.stdout
    assert (repo / RULES_JSON).read_bytes() == before


def test_rules_check_fails_when_make_rules_would_change_something(repo):
    assert run_rules(repo, "check").returncode == 0
    write_profile(repo, changed_profile(repo))
    done = run_rules(repo, "check")
    assert done.returncode == 1
    assert done.stdout.startswith("R-MAP broken in tools/checks/rules.json: ") and "make rules" in done.stdout
    assert run_rules(repo, "sync").returncode == 0
    # Plan 08 T3: a never's changed parameter also needs its check data updated (the render writes the same).
    left = run_rules(repo, "check")
    assert left.returncode == 1 and "rules.json" not in left.stdout and "R-NEVER-2 broken in" in left.stdout
    render(repo / ".rekha/profile.json", repo)
    assert run_rules(repo, "check").returncode == 0


def test_a_hand_edited_rules_json_is_refused_not_recorded(repo):
    rules = repo / RULES_JSON
    rows = json.loads(rules.read_text(encoding="utf-8"))
    next(r for r in rows if r["id"] == "R-APPEND")["state"] = "active"
    rules.write_text(json.dumps(rows, indent=2) + "\n")
    edited, recorded = rules.read_bytes(), manifest_entry(repo, RULES_JSON)
    done = run_rules(repo, "sync")
    assert done.returncode == 1 and "changed by hand" in done.stderr, done.stderr
    assert rules.read_bytes() == edited and manifest_entry(repo, RULES_JSON) == recorded  # nothing written
    assert run_rules(repo, "check").returncode == 1


def test_fingerprint_covers_id_text_capability_params_and_reason():
    tool = rules_tool()
    never = {"id": "R-NEVER-1", "text": "Never x", "capability": "banned-api", "params": {"pattern": "a"}}
    base = tool.fingerprint(never)
    assert len(base) == 64 and base == tool.fingerprint(dict(reversed(list(never.items()))))
    for key, value in (("id", "R-NEVER-2"), ("text", "Never y"), ("capability", "boundary"), ("params", {})):
        assert tool.fingerprint(never | {key: value}) != base, key
    assert tool.fingerprint(never | {"reason": "why"}) != base
    canonical = json.dumps(
        {"capability": "banned-api", "id": "R-NEVER-1", "params": {"pattern": "a"}, "reason": None, "text": "Never x"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    assert base == hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_top_nevers_puts_the_owners_first_then_defaults():
    tool = rules_tool()
    rows = [{"id": i, "source": "default"} for i in ("R-SECRETS", "R-GIT", "R-MERGE", "R-TESTS", "R-GEN")]
    rows += [{"id": f"R-NEVER-{n}", "source": "never"} for n in (10, 2, 1)]
    assert [r["id"] for r in tool.top_nevers(rows)] == ["R-NEVER-1", "R-NEVER-2", "R-NEVER-10", "R-SECRETS", "R-GIT"]
    assert [r["id"] for r in tool.top_nevers(rows, n=2)] == ["R-NEVER-1", "R-NEVER-2"]
    assert [r["id"] for r in tool.top_nevers(rows[:5])] == ["R-SECRETS", "R-GIT", "R-MERGE", "R-TESTS", "R-GEN"]


def test_the_slug_is_the_renders():
    from rekha.templating import slug

    for rule_id in ("R-NEVER-1", "R-A11Y", "R-NEVER-12", "R-SECRETS"):
        assert rules_tool().slug(rule_id) == slug(rule_id)


def test_the_render_context_has_top_nevers():
    from rekha.context import build_context
    from rekha.pack import load_pack
    from rekha.profile import Profile
    from tests.helpers import FIXTURES

    ctx = build_context(Profile.from_dict(load("full-high.json")), load_pack(FIXTURES, "pack-mini"))
    assert [r["id"] for r in ctx["top_nevers"]] == ["R-NEVER-1", "R-NEVER-2", "R-NEVER-3", "R-NEVER-4", "R-SECRETS"]


# --- the T0 review ---------------------------------------------------------------------------------------------------


def test_make_rules_drops_a_decision_recorded_on_the_old_file(repo):
    """An edit of rules.json recorded with a decision (accept_edit) would be kept by every later render. What
    `make rules` writes is the render's own bytes, so the entry it leaves has no decision."""
    manifest = repo / ".rekha/manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["files"][RULES_JSON]["decision"] = "0002"
    manifest.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    write_profile(repo, changed_profile(repo))
    assert run_rules(repo, "sync").returncode == 0
    entry = manifest_entry(repo, RULES_JSON)
    assert "decision" not in entry
    assert entry["sha256"] == hashlib.sha256((repo / RULES_JSON).read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "spoil,named",
    [
        (lambda d: d["nevers"][0].pop("text"), "nevers[0]"),
        (lambda d: d["nevers"].__setitem__(1, "R-NEVER-2"), "nevers[1]"),
        (lambda d: d["nevers"][2].update(params=["orders"]), "nevers[2]"),
        (lambda d: d.update(nevers={"R-NEVER-1": "x"}), "nevers"),
        (lambda d: d.update(activated="R-NEVER-3"), "activated"),
        (lambda d: d.update(activated=[["R-NEVER-3", "orders"]]), "activated[0]"),
    ],
)
@pytest.mark.parametrize("command", ["sync", "check"])
def test_a_profile_the_script_cant_read_is_said_in_words(repo, spoil, named, command):
    """The `rules` verify step runs this whenever the profile changed, so a slip there must name the place and the
    fix, never end in a traceback."""
    data = profile_of(repo)
    spoil(data)
    write_profile(repo, data)
    before = (repo / RULES_JSON).read_bytes()
    done = run_rules(repo, command)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "Traceback" not in done.stderr and named in done.stderr and "rekha check profile" in done.stderr, done.stderr
    assert (repo / RULES_JSON).read_bytes() == before


def test_an_activated_default_target_the_rule_list_still_waits_for_fails(repo):
    """`make rules` leaves a default rule's row as the render wrote it, and the profile's hash leaves `activated`
    out. So an `activated` row for a default rule with no render after it would be seen by nothing: the profile
    says active, the rule list says pending, and the check doesn't run. `check` and `sync` say so."""
    data = profile_of(repo)
    data["activated"] = [{"rule": "R-APPEND", "target": "orders.Receipt", "decision": "0002"}]
    write_profile(repo, data)
    done = run_rules(repo, "check")
    assert done.returncode == 1, done.stdout
    assert done.stdout.startswith("R-MAP broken in .rekha/profile.json: ") and "R-APPEND" in done.stdout
    assert "orders.Receipt" in done.stdout and "rekha render --profile .rekha/profile.json" in done.stdout
    synced = run_rules(repo, "sync")
    assert synced.returncode == 1 and "R-APPEND" in synced.stderr and "rekha render" in synced.stderr
    render(repo / ".rekha/profile.json", repo)  # the render makes the row active: nothing is out of step
    assert run_rules(repo, "check").returncode == 0 and run_rules(repo, "sync").returncode == 0


@pytest.mark.parametrize(
    "row,named",
    [
        ({"rule": "R-NOPE", "target": "orders", "decision": "0002"}, "R-NOPE"),
        ({"rule": "R-NEVER-3", "target": "payments", "decision": "0002"}, "payments"),
        ({"rule": "R-NEVER-1", "target": "orders", "decision": "0002"}, "R-NEVER-1"),  # it waits for nothing
    ],
)
def test_an_activated_row_that_names_no_rule_or_target_of_this_repo_fails(repo, row, named):
    data = profile_of(repo)
    data["activated"] = [row]
    write_profile(repo, data)
    done = run_rules(repo, "check")
    assert done.returncode == 1 and done.stdout.startswith("R-MAP broken in .rekha/profile.json: "), done.stdout
    assert named in done.stdout and "Fix: " in done.stdout


# --- plan 08 T9: one way from pending to active, for nevers and default rules, and none back -------------------------

TABLE = (
    "import pytest\n\nCASES = [(20, True), (22, False)]\n\n\n"
    '@pytest.mark.parametrize(("hour", "allowed"), CASES)\n'
    "def test_r_never_3_table(hour, allowed):\n    assert (hour < 21) is allowed\n"
)
MODELS = '''"""The orders module's tables."""

from django.db import models

from modules.core.api import ScopedModel


class Receipt(ScopedModel):
    cents = models.IntegerField()


class PackedOrder(ScopedModel):
    receipt = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="packings")
'''
# What each rule waits for in full-high, and how to write it.
WRITE = {
    "R-NEVER-3": ("orders", "backend/modules/orders/tests/test_reminders.py", TABLE),
    "R-NEVER-2": ("orders.PackedOrder", "backend/modules/orders/models.py", MODELS),
    "R-APPEND": ("orders.Receipt", "backend/modules/orders/models.py", MODELS),
}
PLANTED = "backend/tests/rules/planted"


def write_target(repo: Path, rule: str) -> str:
    target, rel, text = WRITE[rule]
    (repo / rel).write_text(text)
    return target


def decide(repo: Path, number: str, changed: str, *, words: str = '"yes, switch it on"', extra: str = "") -> str:
    """A decision file as `make decision` writes it, quoting the owner (or not, with words="")."""
    (repo / "docs/decisions" / f"{number}-switch-on.md").write_text(
        f"# {number} · Switch a rule on\n- Date: 2026-12-16\n{extra}- The owner's words: {words}\n"
        f"- What changed: {changed}\n",
        encoding="utf-8",
    )
    return number


def names_all(rule: str) -> str:
    return f"{rule} switched on for {WRITE[rule][0]}, in .rekha/profile.json"


def activate(repo: Path, rule: str, target: str, decision: str | None, env: dict[str, str] | None = None):
    cited = [] if decision is None else ["--decision", decision]
    return subprocess.run(
        [sys.executable, "-P", "tools/rules.py", "activate", "--rule", rule, "--target", target, *cited],
        cwd=repo,
        text=True,
        capture_output=True,
        timeout=600,
        env=env if env is not None else without_rekha(),
    )


def without_rekha() -> dict[str, str]:
    """This environment with no `rekha` on PATH (the plugin isn't loaded)."""
    import os
    import shutil

    keep = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and not shutil.which("rekha", path=d)]
    return {**os.environ, "PATH": os.pathsep.join(keep)}


@pytest.fixture
def plugin(tmp_path) -> dict[str, str]:
    """An environment with `rekha` on PATH, as Claude Code puts the plugin's bin folder there."""
    import os

    folder = tmp_path / "plugin-bin"
    folder.mkdir()
    shim = folder / "rekha"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m rekha "$@"\n')
    shim.chmod(0o755)
    env = without_rekha()
    return {**env, "PATH": f"{folder}{os.pathsep}{env['PATH']}"}


def rows(repo: Path) -> dict[str, dict]:
    return {r["id"]: r for r in json.loads((repo / RULES_JSON).read_text(encoding="utf-8"))}


def entry_of(repo: Path, rule: str) -> list[str]:
    lines = (repo / "docs/rules.md").read_text(encoding="utf-8").splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith(f"### {rule}: "))
    end = start + 1
    while end < len(lines) and lines[end].startswith("- "):
        end += 1
    return lines[start:end]


def tree(repo: Path) -> dict[str, bytes]:
    """Every file of the repo but its logs and caches, to see that a refusal wrote nothing."""
    return {
        p.relative_to(repo).as_posix(): p.read_bytes()
        for p in sorted(repo.rglob("*"))
        if p.is_file()
        and "__pycache__" not in p.parts
        and not p.relative_to(repo).as_posix().startswith(".rekha/logs/")
    }


def logged(repo: Path) -> list[dict]:
    path = repo / ".rekha/logs/wrappers.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


@pytest.mark.parametrize(("rule", "capability"), [("R-NEVER-3", "rule-test"), ("R-NEVER-2", "immutable-record")])
def test_activate_updates_profile_rules_json_rules_md_and_the_planted_test_together(repo, rule, capability):
    from tests.checks.helpers import planted_test

    assert rows(repo)[rule]["state"] == "pending"
    target = write_target(repo, rule)
    decide(repo, "0007", names_all(rule))
    done = activate(repo, rule, target, "0007")
    assert done.returncode == 0, done.stdout + done.stderr

    data = profile_of(repo)
    assert data["activated"] == [{"rule": rule, "target": target, "decision": "0007"}]
    keys = list(data)
    assert keys.index("activated") == keys.index("nevers") + 1  # its place in the profile, between nevers and modules
    assert (rows(repo)[rule]["state"], rows(repo)[rule]["waiting"]) == ("active", [])
    planted = f"{PLANTED}/{rule.lower().replace('-', '_')}.py"
    assert (repo / planted).read_text() == planted_test(capability, rule)  # the fixed three-line shape
    assert f"- Planted violation: {planted}" in entry_of(repo, rule)
    for rel in (planted, RULES_JSON):  # recorded as the render records them, with no decision key
        entry = manifest_entry(repo, rel)
        assert entry["sha256"] == hashlib.sha256((repo / rel).read_bytes()).hexdigest() and "decision" not in entry
    assert run_rules(repo, "check").returncode == 0
    # the use is logged as a wrapper's is
    [line] = logged(repo)
    assert (line["decision_id"], line["result"]) == ("0007", "activated") and rule in line["args"]
    assert "activated" in done.stdout and rule in done.stdout

    # it is what a render of the same profile writes: no drift, and the state stays
    render(repo / ".rekha/profile.json", repo)
    assert (repo / planted).read_text() == planted_test(capability, rule)
    assert rows(repo)[rule]["state"] == "active"


def test_activate_refuses_when_the_target_is_not_written(repo):
    decide(repo, "0007", "R-NEVER-3 for orders, R-NEVER-2 for orders.PackedOrder, in .rekha/profile.json")
    before = tree(repo)
    done = activate(repo, "R-NEVER-3", "orders", "0007")
    assert done.returncode == 1 and "test_r_never_3_table" in done.stderr and "Fix: " in done.stderr, done.stderr
    done = activate(repo, "R-NEVER-2", "orders.PackedOrder", "0007")
    assert done.returncode == 1 and "orders.PackedOrder isn't a model" in done.stderr, done.stderr
    assert tree(repo) == before
    # a table test pytest wouldn't run as a table isn't written either
    test = repo / "backend/modules/orders/tests/test_reminders.py"
    test.write_text("def test_r_never_3_table():\n    pass\n")
    done = activate(repo, "R-NEVER-3", "orders", "0007")
    assert done.returncode == 1 and "isn't a table" in done.stderr, done.stderr
    assert "activated" not in profile_of(repo) and [r["result"] for r in logged(repo)] == ["refused"] * 3


@pytest.mark.parametrize("case", ["no id", "not there", "replaced", "no owner's words", "names nothing", "standing"])
def test_activate_refuses_a_missing_replaced_or_unnamed_decision(repo, case):
    """R071.1 changed "no id": a never the owner gave needs none (below), so this one is the agent's proposal."""
    write_target(repo, "R-NEVER-3")
    if case == "no id":
        propose(repo)
    number = {"no id": "", "not there": "0099", "standing": "0002"}.get(case, "0007")
    if case == "replaced":
        decide(repo, "0007", names_all("R-NEVER-3"))
        decide(repo, "0008", "R-NEVER-3 stays pending", extra="- Supersedes: 0007\n")
    elif case == "no owner's words":
        decide(repo, "0007", names_all("R-NEVER-3"), words="")
    elif case == "names nothing":
        decide(repo, "0007", "the order page's button is green now")
    before = tree(repo)
    done = activate(repo, "R-NEVER-3", "orders", number)
    assert done.returncode == 1 and "Traceback" not in done.stderr and "Fix: " in done.stderr, done.stderr
    assert tree(repo) == before
    if case == "replaced":
        assert "decision 0007 was replaced by 0008" in done.stderr and "cite 0008" in done.stderr
    if case == "standing":
        assert "0002" in done.stderr


# --- a never the owner gave in the interview needs no new yes (R071.1) -----------------------------------------------


def propose(repo: Path) -> None:
    """The nevers as the skip path saves them: the agent's own proposals (R073)."""
    data = profile_of(repo)
    data["sources"]["B3"] = "default"
    write_profile(repo, data)


@pytest.mark.parametrize("decision", [None, "", "0001"])
@pytest.mark.parametrize("rule", ["R-NEVER-3", "R-NEVER-2"])
def test_a_never_the_owner_gave_is_switched_on_under_0001(repo, rule, decision):
    target = write_target(repo, rule)
    done = activate(repo, rule, target, decision)
    assert done.returncode == 0, done.stdout + done.stderr
    assert profile_of(repo)["activated"] == [{"rule": rule, "target": target, "decision": "0001"}]
    assert rows(repo)[rule]["state"] == "active" and run_rules(repo, "check").returncode == 0
    assert "decision 0001" in done.stdout
    [line] = logged(repo)
    assert (line["decision_id"], line["result"]) == ("0001", "activated")


@pytest.mark.parametrize("decision", [None, "0001"])
@pytest.mark.parametrize(
    ("case", "why"),
    [
        ("proposed", "the agent proposed"),
        ("text", "changed since the interview"),
        ("params", "changed since the interview"),
        ("reason", "changed since the interview"),
        ("old repo", "no fingerprint for R-NEVER-3"),
        ("no 0001", "no decision 0001 in force"),
        ("two 0001s", "no decision 0001 in force"),
        ("replaced", "no decision 0001 in force"),
    ],
)
def test_0001_is_the_yes_only_for_what_the_owner_gave(repo, case, why, decision):
    target = write_target(repo, "R-NEVER-3")
    setup = repo / "docs/decisions/0001-initial-setup.md"
    data = profile_of(repo)
    never = next(n for n in data["nevers"] if n["id"] == "R-NEVER-3")
    if case == "proposed":
        data["sources"]["B3"] = "default"
    elif case == "text":
        never["text"] += " on weekdays"
    elif case == "params":
        target = "payments"
        never["params"]["module"] = target
        write_target(repo, "R-NEVER-3")
        test = repo / "backend/modules/payments/tests/test_reminders.py"
        test.parent.mkdir(parents=True, exist_ok=True)
        test.write_text(TABLE)
    elif case == "reason":
        never["reason"] = "x"
    elif case == "old repo":
        kept = [line for line in setup.read_text().splitlines(True) if "Fingerprint" not in line]
        setup.write_text("".join(kept))
    elif case == "no 0001":
        setup.unlink()
    elif case == "two 0001s":
        (setup.parent / "0001-other.md").write_text(setup.read_text())
    else:
        decide(repo, "0009", "start over", extra="- Supersedes: 0001\n")
    write_profile(repo, data)
    if case in ("text", "params", "reason"):
        run_rules(repo, "sync")
    before = tree(repo)
    done = activate(repo, "R-NEVER-3", target, decision)
    assert done.returncode == 1 and why in done.stderr, done.stdout + done.stderr
    assert "ask the owner in chat" in done.stderr and "DECISION=<id>" in done.stderr, done.stderr
    assert tree(repo) == before


@pytest.mark.parametrize("decision", [None, "0001"])
def test_a_default_rule_still_needs_its_own_decision(repo, plugin, decision):
    target = write_target(repo, "R-APPEND")
    before = tree(repo)
    done = activate(repo, "R-APPEND", target, decision, env=plugin)
    assert done.returncode == 1 and "R-APPEND isn't one of the owner's nevers" in done.stderr, done.stderr
    assert "ask the owner in chat" in done.stderr and tree(repo) == before


def test_what_main_says_the_owner_gave_counts_not_the_branch(git_repo):
    """The same answer CI gives: a branch can't make a never the owner's by editing the profile or 0001."""
    repo = git_repo
    propose(repo)
    git(repo, "commit", "-qam", "the agent proposed them")
    git(repo, "switch", "-qc", "task")
    data = profile_of(repo)
    data["sources"]["B3"] = "owner"
    write_profile(repo, data)
    target = write_target(repo, "R-NEVER-3")
    done = activate(repo, "R-NEVER-3", target, None)
    assert done.returncode == 1 and "the agent proposed" in done.stderr, done.stderr
    git(repo, "checkout", "-q", "main", "--", ".rekha/profile.json")
    git(repo, "stash", "-qu")
    git(repo, "switch", "-q", "main")
    data["sources"]["B3"] = "owner"
    write_profile(repo, data)
    git(repo, "commit", "-qam", "the owner gave them")
    git(repo, "switch", "-qc", "next")
    write_target(repo, "R-NEVER-3")
    setup = repo / "docs/decisions/0001-initial-setup.md"
    setup.write_text(setup.read_text() + "- note: x\n")
    done = activate(repo, "R-NEVER-3", target, None)
    assert done.returncode == 1 and "0001 isn't as main has it" in done.stderr, done.stderr
    git(repo, "checkout", "-q", "--", "docs/decisions")
    assert activate(repo, "R-NEVER-3", target, None).returncode == 0


def test_what_activate_writes_passes_ci_with_no_new_decision(git_repo, capsys):
    """The whole way: make rule-activate with no decision on a rendered repo, then the guard's CI check."""
    from guard import ci

    repo = git_repo
    git(repo, "switch", "-qc", "task")
    for rule in ("R-NEVER-3", "R-NEVER-2"):
        target = write_target(repo, rule)
        done = activate(repo, rule, target, None)
        assert done.returncode == 0, done.stdout + done.stderr
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", f"{rule} on")
        (repo.parent / "body.md").write_text("## Decision\nNone\n")
        code = ci.main(["--base=main", "--pr-body", str(repo.parent / "body.md")], root=repo, environ={})
        out = capsys.readouterr().out
        assert code == 0, out


def test_the_guard_reads_a_never_as_the_rule_tool_does(repo):
    """guard/interview.py keeps its own copy (the guard imports nothing outside its folder; CI runs the base's)."""
    from guard import interview

    tool = rules_tool()
    assert interview.WAITS_FOR == tool.TARGETS
    for never in profile_of(repo)["nevers"]:
        assert interview.fingerprint(never) == tool.fingerprint(never), never["id"]
        assert interview.targets(never) == tool.targets_of(never["capability"], never.get("params") or {})


@pytest.mark.parametrize("missing", ["the rule id", "the target", ".rekha/profile.json"])
def test_activate_needs_a_decision_that_names_all_three(repo, missing):
    """require_all: a decision that names the profile for another reason, or the rule for another target, isn't the
    yes for this activation. Any two of the three are not enough, and the refusal names the third."""
    write_target(repo, "R-NEVER-3")
    changed = {
        "the rule id": "the 9 pm reminder rule switched on for orders, in .rekha/profile.json",
        "the target": "R-NEVER-3 switched on for payments, in .rekha/profile.json",
        ".rekha/profile.json": "R-NEVER-3 switched on for orders",
    }[missing]
    decide(repo, "0007", changed)
    before = tree(repo)
    done = activate(repo, "R-NEVER-3", "orders", "0007")
    assert done.returncode == 1, done.stdout + done.stderr
    named = {"the rule id": "R-NEVER-3", "the target": "orders", ".rekha/profile.json": ".rekha/profile.json"}[missing]
    assert f"doesn't name {named}" in done.stderr, done.stderr
    assert tree(repo) == before


def test_require_decision_still_passes_on_any_one_name(repo):
    """The wrappers keep "any one of them" (require_decision); activation asks for every name (the guard's
    `require_all=True`, which activate uses)."""
    from guard.wrappers._common import Refused, require_decision

    decide(repo, "0007", "R-NEVER-3 switched on")
    covers = ["R-NEVER-3", "orders", ".rekha/profile.json"]
    assert require_decision(repo, "0007", covers).name == "0007-switch-on.md"
    with pytest.raises(Refused, match="doesn't name orders, .rekha/profile.json"):
        require_decision(repo, "0007", covers, require_all=True)
    decide(repo, "0007", names_all("R-NEVER-3"))
    assert require_decision(repo, "0007", covers, require_all=True).name == "0007-switch-on.md"


def test_the_script_writes_the_profile_in_rekhas_key_order():
    from rekha.profile import KEY_ORDER

    assert rules_tool().PROFILE_KEYS == KEY_ORDER


def test_activating_a_default_rule_renders_its_instance_and_planted_test(repo, plugin):
    """A default rule's planted test and data-file instance are the pack's own files, which only the render writes:
    the activation renders. R-TENANT waits for nothing (it checks every model), so there is nothing to activate."""
    from tests.checks.helpers import planted_test

    assert (rows(repo)["R-APPEND"]["state"], rows(repo)["R-APPEND"]["waiting"]) == ("pending", ["orders.Receipt"])
    target = write_target(repo, "R-APPEND")
    decide(repo, "0007", names_all("R-APPEND"))
    done = activate(repo, "R-APPEND", target, "0007", env=plugin)
    assert done.returncode == 0, done.stdout + done.stderr
    assert profile_of(repo)["activated"] == [{"rule": "R-APPEND", "target": "orders.Receipt", "decision": "0007"}]
    assert (rows(repo)["R-APPEND"]["state"], rows(repo)["R-APPEND"]["waiting"]) == ("active", [])
    assert (repo / f"{PLANTED}/r_append.py").read_text() == planted_test("immutable-record", "R-APPEND")
    assert manifest_entry(repo, f"{PLANTED}/r_append.py")["kind"] == "owned"  # the render's own file
    assert 'rule = "R-APPEND"\ntable = "orders.Receipt"' in (repo / "tools/checks/immutable_record.toml").read_text()
    assert f"- Planted violation: {PLANTED}/r_append.py" in entry_of(repo, "R-APPEND")
    assert run_rules(repo, "check").returncode == 0 and run_rules(repo, "sync").returncode == 0

    decide(repo, "0008", "R-TENANT switched on for orders.Receipt, in .rekha/profile.json")
    done = activate(repo, "R-TENANT", "orders.Receipt", "0008", env=plugin)
    assert done.returncode == 1 and "R-TENANT waits for no code" in done.stderr, done.stderr


def test_activating_a_default_rule_without_the_plugin_writes_nothing(repo):
    target = write_target(repo, "R-APPEND")
    decide(repo, "0007", names_all("R-APPEND"))
    before = tree(repo)
    done = activate(repo, "R-APPEND", target, "0007", env=without_rekha())
    assert done.returncode == 1 and "`rekha` isn't on PATH" in done.stderr and "Fix: " in done.stderr, done.stderr
    assert tree(repo) == before


def test_activate_is_all_or_nothing(repo, plugin):
    """A failure after the profile is written puts every file back: a never's planted test that can't be written,
    and a default rule's render that refuses (an owned file was changed by hand)."""
    write_target(repo, "R-NEVER-3")
    decide(repo, "0007", names_all("R-NEVER-3"))
    blocker = repo / f"{PLANTED}/r_never_3.py"
    blocker.mkdir()  # step 4 can't write the planted test
    before = tree(repo)
    done = activate(repo, "R-NEVER-3", "orders", "0007")
    assert done.returncode == 1 and "Traceback" not in done.stderr and "nothing was changed" in done.stderr, done.stderr
    assert tree(repo) == before
    blocker.rmdir()

    # a never whose entry docs/rules.md doesn't have: refused before anything is written
    rules_md = repo / "docs/rules.md"
    kept = rules_md.read_text()
    rules_md.write_text(kept.replace("### R-NEVER-3: ", "### R-NEVER-33: "))
    before = tree(repo)
    done = activate(repo, "R-NEVER-3", "orders", "0007")
    assert done.returncode == 1 and "docs/rules.md" in done.stderr and tree(repo) == before, done.stderr
    rules_md.write_text(kept)

    write_target(repo, "R-APPEND")
    decide(repo, "0008", names_all("R-APPEND"))
    report = repo / "tools/checks/report.py"
    report.write_text(report.read_text() + "# changed by hand\n")
    before = tree(repo)
    done = activate(repo, "R-APPEND", "orders.Receipt", "0008", env=plugin)
    assert done.returncode == 1 and "rekha render" in done.stderr and "nothing was changed" in done.stderr, done.stderr
    assert tree(repo) == before


def test_a_snapshot_leaves_out_the_night_runs_copy(tmp_path):
    """R099 review: the night run's copy (.rekha/nightly, a whole checkout with its .venv and node_modules) is
    neither read into a snapshot nor touched when one is put back."""
    tool = rules_tool()
    (tmp_path / ".rekha/nightly/shop-night/backend").mkdir(parents=True)
    (tmp_path / ".rekha/nightly/shop-night/backend/app.py").write_text("x = 1\n")
    (tmp_path / ".rekha/nightly/last.json").write_text("{}")
    (tmp_path / ".rekha/profile.json").write_text("{}")
    files, folders = tool._snapshot(tmp_path)
    assert ".rekha/profile.json" in files
    assert not [p for p in [*files, *folders] if p.startswith(".rekha/nightly")], (files.keys(), folders)
    kept = (files, folders)
    (tmp_path / ".rekha/nightly/logs").mkdir()  # a night run going while a step fails
    tool._restore(tmp_path, kept)
    assert (tmp_path / ".rekha/nightly/logs").is_dir() and (tmp_path / ".rekha/nightly/last.json").is_file()


def test_active_rule_survives_rerender(repo, plugin):
    for number, rule in (("0007", "R-NEVER-3"), ("0008", "R-APPEND")):
        target = write_target(repo, rule)
        decide(repo, number, names_all(rule))
        done = activate(repo, rule, target, number, env=plugin)
        assert done.returncode == 0, done.stdout + done.stderr
    for _ in range(2):
        render(repo / ".rekha/profile.json", repo)
        assert rows(repo)["R-NEVER-3"]["state"] == "active" and rows(repo)["R-APPEND"]["state"] == "active"
        assert (repo / f"{PLANTED}/r_never_3.py").is_file() and (repo / f"{PLANTED}/r_append.py").is_file()
        assert run_rules(repo, "check").returncode == 0
    done = activate(repo, "R-NEVER-3", "orders", "0007")  # once is enough: nothing to do
    assert done.returncode == 1 and "already active" in done.stderr, done.stderr


def test_one_of_two_tables_activated_checks_that_table_only(tmp_path, plugin):
    repo = render_variant(
        tmp_path, "two", lambda d: d["answers"].update(B5=["orders.Receipt", "orders.Refund"]), profile="full-high"
    )
    write_target(repo, "R-APPEND")
    decide(repo, "0007", names_all("R-APPEND"))
    done = activate(repo, "R-APPEND", "orders.Receipt", "0007", env=plugin)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (rows(repo)["R-APPEND"]["state"], rows(repo)["R-APPEND"]["waiting"]) == ("active", ["orders.Refund"])
    decide(repo, "0008", "R-APPEND switched on for orders.Refund, in .rekha/profile.json")
    done = activate(repo, "R-APPEND", "orders.Refund", "0008", env=plugin)
    assert done.returncode == 1 and "orders.Refund isn't a model" in done.stderr, done.stderr
    done = activate(repo, "R-APPEND", "orders.Invoice", "0008", env=plugin)
    assert done.returncode == 1 and "R-APPEND waits for orders.Refund" in done.stderr, done.stderr


# --- what stops it going back: the activated rows on main ------------------------------------------------------------


def git(repo: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.test", "GIT_COMMITTER_NAME": "t"}
    env |= {"GIT_COMMITTER_EMAIL": "t@example.test", "PATH": without_rekha()["PATH"], "HOME": str(repo.parent)}
    done = subprocess.run(["git", "-C", str(repo), *args], text=True, capture_output=True, env=env, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.fixture
def git_repo(repo) -> Path:
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "rendered")
    return repo


def on_main(repo: Path, *rules: str, env: dict[str, str] | None = None) -> None:
    """Activate each rule, commit it to main, then start a task branch."""
    for n, rule in enumerate(rules, 7):
        number = f"{n:04d}"
        target = write_target(repo, rule)
        decide(repo, number, names_all(rule))
        done = activate(repo, rule, target, number, env=env)
        assert done.returncode == 0, done.stdout + done.stderr
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "rules switched on")
    git(repo, "switch", "-qc", "task")


def drop_row(repo: Path, rule: str) -> None:
    data = profile_of(repo)
    data["activated"] = [a for a in data["activated"] if a["rule"] != rule]
    if not data["activated"]:
        del data["activated"]
    write_profile(repo, data)


def test_active_rule_cannot_return_to_pending_silently(git_repo):
    repo = git_repo
    on_main(repo, "R-NEVER-3")
    drop_row(repo, "R-NEVER-3")
    synced = run_rules(repo, "sync")  # the rule list follows the profile, and says what is wrong
    assert synced.returncode == 1 and "R-NEVER-3 was active" in synced.stderr, synced.stdout + synced.stderr
    done = run_rules(repo, "check")
    assert done.returncode == 1, done.stdout
    assert "R-NEVER-3 was active for orders on main and is pending for it here" in done.stdout
    assert "restore its row in .rekha/profile.json" in done.stdout and "decision that names it" in done.stdout
    # a decision naming the rule doesn't open it while the rule still waits for that target here
    decide(repo, "0009", "R-NEVER-3 back to pending", extra="- Rules: R-NEVER-3\n")
    assert run_rules(repo, "check").returncode == 1
    # the row put back: nothing to say
    git(repo, "checkout", "main", "--", ".rekha/profile.json")
    assert run_rules(repo, "sync").returncode == 0 and run_rules(repo, "check").returncode == 0


def test_a_rule_retired_by_a_decision_may_leave(git_repo):
    repo = git_repo
    on_main(repo, "R-NEVER-3")
    data = profile_of(repo)
    data["nevers"] = [n for n in data["nevers"] if n["id"] != "R-NEVER-3"]
    write_profile(repo, data)
    drop_row(repo, "R-NEVER-3")
    run_rules(repo, "sync")
    done = run_rules(repo, "check")
    assert done.returncode == 1 and "R-NEVER-3 was active" in done.stdout, done.stdout  # no decision yet
    decide(repo, "0009", "R-NEVER-3 retired, in .rekha/profile.json", extra="- Rules: R-NEVER-3\n")
    assert run_rules(repo, "sync").returncode == 0
    done = run_rules(repo, "check")
    assert done.returncode == 0, done.stdout
    # a retiring decision that a newer one replaced isn't current
    decide(repo, "0010", "R-NEVER-3 kept after all", extra="- Supersedes: 0009\n")
    done = run_rules(repo, "check")
    assert done.returncode == 1 and "R-NEVER-3 was active" in done.stdout, done.stdout


def test_a_default_rule_cannot_go_back_to_pending_either(git_repo, plugin):
    repo = git_repo
    on_main(repo, "R-APPEND", env=plugin)
    drop_row(repo, "R-APPEND")
    done = run_rules(repo, "check")  # removed by hand with no render after it
    assert done.returncode == 1 and "R-APPEND was active for orders.Receipt on main" in done.stdout, done.stdout
    render(repo / ".rekha/profile.json", repo)  # rendered again: pending in the rule list, and still refused
    assert rows(repo)["R-APPEND"]["state"] == "pending"
    done = run_rules(repo, "check")
    assert done.returncode == 1 and "R-APPEND was active for orders.Receipt on main" in done.stdout, done.stdout
    # retired the only way a default rule is: the answer it follows changes, with a decision that names it
    data = profile_of(repo)
    data["answers"]["B5"] = []
    write_profile(repo, data)
    render(repo / ".rekha/profile.json", repo)
    assert "R-APPEND" not in rows(repo)
    assert run_rules(repo, "check").returncode == 1
    decide(repo, "0009", "B5 emptied, so R-APPEND is retired, in .rekha/profile.json", extra="- Rules: R-APPEND\n")
    done = run_rules(repo, "check")
    assert done.returncode == 0, done.stdout


# --- the reviewer's attacks on "no going back" and "all or nothing" (plan 08 T9, review) ------------------------------


def retire(repo: Path, rule: str = "R-NEVER-3") -> None:
    """The never taken out of the profile with its row, and the rule list rebuilt."""
    data = profile_of(repo)
    data["nevers"] = [n for n in data["nevers"] if n["id"] != rule]
    write_profile(repo, data)
    drop_row(repo, rule)
    run_rules(repo, "sync")


def test_a_decision_already_on_main_cannot_retire_a_rule(git_repo):
    """The decision that switched the rule on names it on its `- Rules:` line (it is about that rule). It was the
    yes for switching it on: it can't also be the yes for taking the rule out, and neither can any other decision
    merged while the rule was active. A rule leaves with a decision that arrives with the removal."""
    repo = git_repo
    target = write_target(repo, "R-NEVER-3")
    decide(repo, "0007", names_all("R-NEVER-3"), extra="- Rules: R-NEVER-3\n")
    assert activate(repo, "R-NEVER-3", target, "0007").returncode == 0
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "the rule switched on")
    git(repo, "switch", "-qc", "task")
    retire(repo)
    done = run_rules(repo, "check")
    assert done.returncode == 1, "a merged decision retired the rule"
    assert "R-NEVER-3 was active for orders on main and is gone here" in done.stdout, done.stdout
    assert "0007" in done.stdout and "already on main" in done.stdout, done.stdout
    assert run_rules(repo, "sync").returncode == 1
    decide(repo, "0009", "R-NEVER-3 retired, in .rekha/profile.json", extra="- Rules: R-NEVER-3\n")
    (repo / "docs/decisions/0009-switch-on.md").rename(repo / "docs/decisions/0009-retire-the-rule.md")
    done = run_rules(repo, "check")
    assert done.returncode == 0, done.stdout


def test_a_rule_active_on_the_local_main_cannot_go_back_while_origin_main_is_behind(git_repo):
    """The guard counts what is on origin/main or on the local main as merged. So does this: a remote main that
    wasn't fetched since (or was pointed back) doesn't hide a rule the local main has active."""
    repo = git_repo
    first = git(repo, "rev-parse", "HEAD").strip()
    on_main(repo, "R-NEVER-3")
    git(repo, "update-ref", "refs/remotes/origin/main", first)  # origin/main: before the rule was switched on
    drop_row(repo, "R-NEVER-3")
    run_rules(repo, "sync")
    done = run_rules(repo, "check")
    assert done.returncode == 1 and "R-NEVER-3 was active for orders on main" in done.stdout, done.stdout
    assert done.stdout.count("R-NEVER-3 was active") == 1  # said once, whichever main has it
    # and the other way round: the local main behind, origin/main with the rule active
    git(repo, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    git(repo, "update-ref", "refs/heads/main", first)
    done = run_rules(repo, "check")
    assert done.returncode == 1 and done.stdout.count("R-NEVER-3 was active for orders on main") == 1, done.stdout


def test_a_rule_retired_on_origin_main_passes_whatever_an_old_local_main_says(git_repo):
    """The usual state of a clone: the local main is behind origin/main. A rule retired there, with its decision,
    is still active on the old local main. That decision isn't on the old main, so it is the yes for the removal."""
    repo = git_repo
    on_main(repo, "R-NEVER-3")  # the local main: the rule active
    retire(repo)
    decide(repo, "0009", "R-NEVER-3 retired, in .rekha/profile.json", extra="- Rules: R-NEVER-3\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "the rule retired, with its decision")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")  # merged on the remote; the local main not pulled
    git(repo, "switch", "-qc", "next-task")
    done = run_rules(repo, "check")
    assert done.returncode == 0, done.stdout


def test_a_branch_that_is_only_behind_main_did_not_go_back(git_repo):
    """Lanes work side by side. A rule switched on and merged while another branch was open is not a rule that
    branch turned back: the branch never had the row, and merging main brings it. What a branch can take away is
    what it started from, so the compare is with the commit it left main at."""
    repo = git_repo
    git(repo, "branch", "other-lane")  # cut before the rule is switched on
    on_main(repo, "R-NEVER-3")  # merged meanwhile
    git(repo, "switch", "-q", "other-lane")
    assert "activated" not in profile_of(repo) and rows(repo)["R-NEVER-3"]["state"] == "pending"
    done = run_rules(repo, "check")
    assert done.returncode == 0, done.stdout  # behind, not back
    git(repo, "merge", "-q", "--no-edit", "main")
    assert rows(repo)["R-NEVER-3"]["state"] == "active" and run_rules(repo, "check").returncode == 0
    drop_row(repo, "R-NEVER-3")  # and from here on it has the row to lose
    run_rules(repo, "sync")
    done = run_rules(repo, "check")
    assert done.returncode == 1 and "R-NEVER-3 was active for orders on main" in done.stdout, done.stdout


def test_a_branch_with_no_history_in_common_is_compared_with_mains_tip(git_repo):
    """No common commit (an orphan branch) is not a way round: the compare falls back to main as it is now."""
    repo = git_repo
    on_main(repo, "R-NEVER-3")
    drop_row(repo, "R-NEVER-3")
    run_rules(repo, "sync")
    git(repo, "checkout", "-q", "--orphan", "apart")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "a tree with no history")
    done = run_rules(repo, "check")
    assert done.returncode == 1 and "R-NEVER-3 was active for orders on main" in done.stdout, done.stdout


def test_a_main_whose_profile_cant_be_read_fails_closed(git_repo):
    """Reviewer's attack: make main's profile unreadable, so there is nothing to compare with. A main that has a
    profile git can't show is not "no main": the check says it can't compare, and fails."""
    repo = git_repo
    on_main(repo, "R-NEVER-3")
    drop_row(repo, "R-NEVER-3")
    run_rules(repo, "sync")
    blob = git(repo, "rev-parse", "main:.rekha/profile.json").strip()
    (repo / ".git/objects" / blob[:2] / blob[2:]).unlink()
    done = run_rules(repo, "check")
    assert done.returncode == 1 and "Traceback" not in done.stderr, done.stdout + done.stderr
    assert "main's .rekha/profile.json can't be read" in done.stdout and "Fix: " in done.stdout, done.stdout


def test_a_main_with_no_profile_yet_has_nothing_to_go_back_from(repo):
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "before the render")
    assert run_rules(repo, "check").returncode == 0


@pytest.mark.parametrize("draft", ["no owner's words", "an unreadable line"])
def test_a_decision_any_supersedes_line_names_is_replaced(repo, draft):
    """`- Supersedes:` takes a yes back wherever it stands (as the guard reads it, plan 08 T1): in a decision that
    doesn't quote the owner yet, too. The closed side: more decisions count as replaced, never fewer."""
    target = write_target(repo, "R-NEVER-3")
    decide(repo, "0007", names_all("R-NEVER-3"))
    words = "" if draft == "no owner's words" else '"take it back"'
    tail = "- Supersedes: 0007\n" if draft == "no owner's words" else "- Supersedes: 0007 (the reminder rule)\n"
    decide(repo, "0009", "the yes of 0007 taken back", words=words, extra=tail)
    before = tree(repo)
    done = activate(repo, "R-NEVER-3", target, "0007")
    assert done.returncode == 1 and "decision 0007 was replaced by 0009" in done.stderr, done.stderr
    assert tree(repo) == before


def test_the_guards_own_reading_of_supersedes_is_used_when_it_has_one(repo, monkeypatch):
    """Plan 08 T1 gives the guard `decisions.replaced`; from then on there is one reading, the guard's."""
    import guard.decisions

    tool = rules_tool()
    decide(repo, "0009", "x", extra="- Supersedes: 0007\n")
    assert tool.replaced(repo) == {"0007": "0009"}
    monkeypatch.setattr(guard.decisions, "replaced", lambda root: {"0007": "0042"}, raising=False)
    assert tool.replaced(repo) == {"0007": "0042"}


def slow_plugin(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """A `rekha` that says it started (a file beside the repo) and then hangs: the render, caught mid-way."""
    import os

    folder = tmp_path / "slow-bin"
    folder.mkdir()
    started = tmp_path / "render-started"
    shim = folder / "rekha"
    shim.write_text(f'#!/bin/sh\ntouch "{started}"\nexec sleep 60\n')
    shim.chmod(0o755)
    env = without_rekha()
    return {**env, "PATH": f"{folder}{os.pathsep}{env['PATH']}"}, started


@pytest.mark.parametrize("sent", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_an_activation_stopped_mid_way_leaves_nothing(repo, tmp_path, sent):
    """All or nothing holds for a stop too: Ctrl-C, or the session ending, while the render runs. The row is
    already in the profile by then; it goes back out."""
    import signal
    import time

    target = write_target(repo, "R-APPEND")
    decide(repo, "0008", names_all("R-APPEND"))
    env, started = slow_plugin(tmp_path)
    before = tree(repo)
    args = ["tools/rules.py", "activate", "--rule", "R-APPEND", "--target", target, "--decision", "0008"]
    run = subprocess.Popen([sys.executable, *args], cwd=repo, env=env, text=True, stderr=subprocess.PIPE)
    try:
        for _ in range(300):
            if started.exists():
                break
            time.sleep(0.1)
        assert started.exists(), "the render never started"
        assert "activated" in profile_of(repo)  # mid-way: the row is written
        run.send_signal(getattr(signal, sent))
        run.wait(timeout=60)
    finally:
        run.kill()
    assert run.returncode != 0
    assert "activated" not in profile_of(repo), "the row was left behind"
    assert tree(repo) == before


def test_an_activation_stopped_mid_way_takes_the_render_down_with_it(repo, tmp_path):
    """The plugin's `rekha` is a launcher (`uv run`) whose Python is a child of its own. Ending only the launcher
    leaves the render running, and it writes after every file was put back: the stop ends the whole group."""
    import os
    import signal
    import time

    target = write_target(repo, "R-APPEND")
    decide(repo, "0008", names_all("R-APPEND"))
    folder = tmp_path / "launcher-bin"
    folder.mkdir()
    started = tmp_path / "render-started"
    shim = folder / "rekha"  # a child that writes late, while the launcher waits for it
    shim.write_text(f'#!/bin/sh\n(sleep 2; echo late > written-late.txt) &\ntouch "{started}"\nwait\nsleep 60\n')
    shim.chmod(0o755)
    env = without_rekha()
    env = {**env, "PATH": f"{folder}{os.pathsep}{env['PATH']}"}
    before = tree(repo)
    args = ["tools/rules.py", "activate", "--rule", "R-APPEND", "--target", target, "--decision", "0008"]
    run = subprocess.Popen([sys.executable, *args], cwd=repo, env=env, text=True, stderr=subprocess.PIPE)
    try:
        for _ in range(300):
            if started.exists():
                break
            time.sleep(0.1)
        assert started.exists(), "the render never started"
        run.send_signal(signal.SIGTERM)
        run.wait(timeout=60)
    finally:
        run.kill()
    time.sleep(3)  # past the moment the child would have written
    assert not (repo / "written-late.txt").exists(), "the render outlived the stop and wrote after the putting back"
    assert tree(repo) == before


def test_an_unexpected_failure_mid_way_leaves_nothing(repo, monkeypatch):
    """Not only the failures the script expects: anything raised after the row is written puts the tree back."""
    tool = rules_tool()
    target = write_target(repo, "R-NEVER-3")
    decide(repo, "0007", names_all("R-NEVER-3"))
    before = tree(repo)

    def fails(root):
        raise ValueError("a bug")

    monkeypatch.setattr(tool, "sync", fails)
    monkeypatch.setattr(tool.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="a bug"):
        tool.activate(repo, "R-NEVER-3", target, "0007")
    assert tree(repo) == before


def test_an_activation_killed_mid_way_is_finished_by_running_it_again(repo, plugin):
    """A hard kill (or the machine going down) can't put anything back. What is left is the row with nothing
    behind it, and the checks fail on that. Running the command again, with the decision, finishes the job
    (before: "already active, nothing to do", with no way on but editing the profile by hand)."""
    # a never: the row is there, the planted test and the entry's line are not
    target = write_target(repo, "R-NEVER-3")
    decide(repo, "0007", names_all("R-NEVER-3"))
    data = profile_of(repo)
    data["activated"] = [{"rule": "R-NEVER-3", "target": target, "decision": "0007"}]
    write_profile(repo, data)
    stray = {"rule": "R-NEVER-3", "target": "payments", "decision": "0007"}  # a row for what the rule doesn't wait for
    write_profile(repo, data | {"activated": [*data["activated"], stray]})
    done = activate(repo, "R-NEVER-3", "payments", "0007")
    assert done.returncode == 1 and "R-NEVER-3 waits for orders, not payments" in done.stderr, done.stderr
    write_profile(repo, data)
    done = activate(repo, "R-NEVER-3", target, "0009")  # still the owner's decision first
    assert done.returncode == 1 and "decision 0009 doesn't exist" in done.stderr, done.stderr
    done = activate(repo, "R-NEVER-3", target, "0007")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (repo / f"{PLANTED}/r_never_3.py").is_file() and rows(repo)["R-NEVER-3"]["state"] == "active"
    assert f"- Planted violation: {PLANTED}/r_never_3.py" in entry_of(repo, "R-NEVER-3")
    assert profile_of(repo)["activated"] == data["activated"]  # the row once, not twice
    assert run_rules(repo, "check").returncode == 0
    done = activate(repo, "R-NEVER-3", target, "0007")  # finished: once is enough
    assert done.returncode == 1 and "already active" in done.stderr, done.stderr

    # a default rule: the row is there, and no render followed
    target = write_target(repo, "R-APPEND")
    decide(repo, "0008", names_all("R-APPEND"))
    data = profile_of(repo)
    data["activated"].append({"rule": "R-APPEND", "target": target, "decision": "0008"})
    write_profile(repo, data)
    assert run_rules(repo, "check").returncode == 1
    done = activate(repo, "R-APPEND", target, "0008", env=plugin)
    assert done.returncode == 0, done.stdout + done.stderr
    assert rows(repo)["R-APPEND"]["state"] == "active" and (repo / f"{PLANTED}/r_append.py").is_file()
    assert [a["rule"] for a in profile_of(repo)["activated"]] == ["R-NEVER-3", "R-APPEND"]
    assert run_rules(repo, "check").returncode == 0


# --- plan 08 T3: the facts file's Never block, decided edits, and each never's check data ----------------------------

FACTS = "docs/facts.md"


def never_section(repo: Path) -> str:
    text = (repo / FACTS).read_text(encoding="utf-8")
    return text[text.index("\n## Never\n") + 1 :]


def fresh_render(tmp_path: Path, repo: Path, name: str = "fresh") -> Path:
    """The same profile rendered into a new folder: what a render writes for it."""
    out = tmp_path / name
    (out / ".rekha").mkdir(parents=True)
    (out / ".rekha/profile.json").write_bytes((repo / ".rekha/profile.json").read_bytes())
    render(out / ".rekha/profile.json", out)
    return out


def test_the_renderer_and_the_repo_script_share_one_never_block_and_one_escaping(repo):
    """The Never block, its order (`top_nevers`), its escaping and its 300-character pointer are written once, in
    tools/rules.py: the render's filters are those functions, and the facts template has no copy of them."""
    from rekha import templating

    tool = rules_tool()
    assert templating.md_escape is tool.md_escape and templating.one_line is tool.one_line
    template = (RULES_TOOL.parents[1] / "docs/facts.md.j2").read_text(encoding="utf-8")
    body = template.split("-#}", 1)[1]
    assert "{{ rules | never_block }}" in body
    for copy in ("top_nevers", "300", "Read it whole", "## Never"):
        assert copy not in body, copy
    rows = json.loads((repo / RULES_JSON).read_text(encoding="utf-8"))
    assert never_section(repo) == tool.never_block(rows)


def test_make_rules_rebuilds_rules_json_and_the_never_block_from_the_profile(repo, tmp_path):
    data = changed_profile(repo)
    data["nevers"][0]["text"] = "Never call the `payment provider` from outside <payments>"
    write_profile(repo, data)
    done = run_rules(repo, "sync")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "docs/facts.md: its `## Never` block rebuilt from .rekha/profile.json." in done.stdout
    assert "- `R-NEVER-1`: Never call the \\`payment provider\\` from outside \\<payments>\n" in never_section(repo)
    entry = manifest_entry(repo, FACTS)
    assert entry["sha256"] == hashlib.sha256((repo / FACTS).read_bytes()).hexdigest() and "decision" not in entry


def test_make_rules_output_is_what_a_render_writes(repo, tmp_path):
    write_profile(repo, changed_profile(repo))
    assert run_rules(repo, "sync").returncode == 0
    fresh = fresh_render(tmp_path, repo)
    for rel in (RULES_JSON, FACTS):
        assert (fresh / rel).read_bytes() == (repo / rel).read_bytes(), rel
    render(repo / ".rekha/profile.json", repo)  # no OwnedDrift, and no decided edit kept


def test_a_later_merge_policy_change_still_updates_facts_after_make_rules(repo):
    """make rules records the facts file as the render's own bytes (no decision), so the next render is free to
    rewrite it: a never added with make rules and a merge policy changed later both reach the file."""
    data = profile_of(repo)
    next(n for n in data["nevers"] if n["id"] == "R-NEVER-4")["text"] = "Never promise a refund date"
    write_profile(repo, data)
    assert run_rules(repo, "sync").returncode == 0
    assert "- `R-NEVER-4`: Never promise a refund date\n" in never_section(repo)
    data["answers"]["C2"] = "person"
    write_profile(repo, data)
    render(repo / ".rekha/profile.json", repo)
    facts = (repo / FACTS).read_text(encoding="utf-8")
    assert "A person merges every PR." in facts and "- `R-NEVER-4`: Never promise a refund date\n" in facts


def test_rules_check_fails_when_the_never_block_is_out_of_step(repo):
    data = profile_of(repo)
    next(n for n in data["nevers"] if n["capability"] == "prose-only")["text"] = "Never say a refund is certain"
    write_profile(repo, data)
    done = run_rules(repo, "check")
    assert done.returncode == 1
    assert "R-MAP broken in docs/facts.md: its `## Never` block" in done.stdout and "make rules" in done.stdout
    assert run_rules(repo, "sync").returncode == 0
    assert run_rules(repo, "check").returncode == 0, run_rules(repo, "check").stdout


def test_a_hand_edited_facts_file_is_refused_not_recorded(repo):
    facts = repo / FACTS
    facts.write_text(facts.read_text(encoding="utf-8").replace("## Never\n", "## Never\n- `R-X`: mine\n"))
    edited, recorded = facts.read_bytes(), manifest_entry(repo, FACTS)
    done = run_rules(repo, "sync")
    assert done.returncode == 1 and "docs/facts.md was changed by hand" in done.stderr, done.stderr
    assert facts.read_bytes() == edited and manifest_entry(repo, FACTS) == recorded
    checked = run_rules(repo, "check")
    assert checked.returncode == 1 and "R-MAP broken in docs/facts.md: it was changed by hand" in checked.stdout


@pytest.mark.parametrize("rel", [RULES_JSON, FACTS])
def test_a_decided_edit_of_a_derived_file_fails_the_check(repo, rel):
    """A decision on a derived file's entry would make every later render keep the file as it is, so a rule
    changed in the profile would never reach it (contracts, "Open at merge"). The check says so; make rules
    rewrites the entry as the render's."""
    manifest = repo / ".rekha/manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["files"][rel]["decision"] = "0002"
    manifest.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    done = run_rules(repo, "check")
    assert done.returncode == 1 and f"{rel} is recorded as a decided edit (decision 0002)" in done.stdout, done.stdout
    assert run_rules(repo, "sync").returncode == 0
    assert "decision" not in manifest_entry(repo, rel)
    assert run_rules(repo, "check").returncode == 0


def instance(repo: Path, rel: str, rule: str) -> dict:
    import tomllib

    return next(i for i in tomllib.loads((repo / rel).read_text())["instance"] if i["rule"] == rule)


def set_key(repo: Path, rel: str, rule: str, key: str, old: str, new: str) -> None:
    """Change one key of a rule's instance in a data file, as a person would by hand."""
    path = repo / rel
    text = path.read_text(encoding="utf-8")
    start = text.index(f'rule = "{rule}"')
    end = text.find("[[instance]]", start)
    end = len(text) if end < 0 else end
    part = text[start:end]
    assert f"{key} = {old}" in part, (key, old, part)
    path.write_text(text[:start] + part.replace(f"{key} = {old}", f"{key} = {new}", 1) + text[end:])


def test_fingerprint_lines_are_written_on_every_nevers_instance(repo):
    tool = rules_tool()
    for never in profile_of(repo)["nevers"]:
        if never["capability"] in ("prose-only", "immutable-path", "generated-path", "ask-gate"):
            continue
        rel = tool.data_file(never["capability"])
        assert instance(repo, rel, never["id"])["profile"] == tool.fingerprint(never), never["id"]
    assert run_rules(repo, "check").returncode == 0


def test_changing_a_nevers_parameter_without_updating_its_instance_fails(repo):
    data = profile_of(repo)
    data["nevers"][0]["params"]["pattern"] = "pay_sdk"
    write_profile(repo, data)
    assert run_rules(repo, "sync").returncode == 0  # the rule list follows; the instance is a person's to update
    done = run_rules(repo, "check")
    assert done.returncode == 1
    assert "R-NEVER-1 broken in tools/checks/banned_api.toml: R-NEVER-1 changed in .rekha/profile.json" in done.stdout
    assert 'pattern "payment_provider" where the profile gives "pay_sdk"' in done.stdout, done.stdout


def test_a_new_fingerprint_with_the_old_parameter_left_in_fails_on_the_derived_compare(repo):
    tool = rules_tool()
    data = profile_of(repo)
    data["nevers"][0]["params"]["pattern"] = "pay_sdk"
    write_profile(repo, data)
    old = instance(repo, "tools/checks/banned_api.toml", "R-NEVER-1")["profile"]
    set_key(
        repo,
        "tools/checks/banned_api.toml",
        "R-NEVER-1",
        "profile",
        f'"{old}"',
        f'"{tool.fingerprint(data["nevers"][0])}"',
    )
    done = run_rules(repo, "check")
    assert done.returncode == 1
    assert "changed in .rekha/profile.json" not in done.stdout  # the profile line is right ...
    assert 'pattern "payment_provider" where the profile gives "pay_sdk"' in done.stdout  # ... the pattern is not
    synced = run_rules(repo, "sync")
    assert 'R-NEVER-1 in tools/checks/banned_api.toml: side = "backend", pattern = "pay_sdk"' in synced.stdout
    set_key(repo, "tools/checks/banned_api.toml", "R-NEVER-1", "pattern", '"payment_provider"', '"pay_sdk"')
    assert run_rules(repo, "check").returncode == 0, run_rules(repo, "check").stdout


def test_hand_written_keys_are_left_to_the_fingerprint(repo):
    rel = "tools/checks/banned_api.toml"
    message = instance(repo, rel, "R-NEVER-1")["message"]
    set_key(repo, rel, "R-NEVER-1", "message", json.dumps(message), '"the payment provider, outside payments"')
    assert run_rules(repo, "check").returncode == 0


@pytest.mark.parametrize(
    "profile,never,change,key",
    [
        ("min-low", "R-NEVER-1", {"glob": "data/costs/**"}, "globs"),
        (
            "mid-medium",
            "R-NEVER-2",
            {"paths": ["backend/modules/orders/costs.py"], "commands": ["make reprice"]},
            "paths",
        ),
        (
            "mid-medium",
            "R-NEVER-2",
            {"paths": ["backend/modules/orders/prices.py"], "commands": ["make recost"]},
            "commands",
        ),
    ],
)
def test_a_hook_rules_config_entry_is_compared_with_the_profile(tmp_path, profile, never, change, key):
    repo = render_variant(tmp_path, "repo", lambda data: None, profile=profile)
    assert run_rules(repo, "check").returncode == 0
    data = profile_of(repo)
    next(n for n in data["nevers"] if n["id"] == never)["params"] = change
    write_profile(repo, data)
    done = run_rules(repo, "check")
    assert done.returncode == 1 and f"{never} broken in tools/guard/config.toml: tools/guard/config.toml has {key}" in (
        done.stdout
    ), done.stdout


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high", "worst-case"])
def test_a_fresh_render_writes_what_the_profile_gives(tmp_path, profile):
    """Every never's check data, as the render writes it, is what `derived_instances` and the fingerprint say:
    the render and the compare can't drift apart."""
    repo = render_variant(tmp_path, "repo", lambda data: None, profile=profile)
    assert rules_tool().instance_problems(repo) == []
    done = run_rules(repo, "check")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("rel", [RULES_JSON, FACTS])
def test_a_derived_file_the_manifest_lists_and_that_is_gone_fails_closed(repo, rel):
    """Review of plan 08 T3: a deleted facts file (or rule list) the manifest still lists is not "not there yet":
    the check fails, in words, and `make rules` says to restore it rather than skip it."""
    (repo / rel).unlink()
    checked = run_rules(repo, "check")
    assert checked.returncode == 1, checked.stdout + checked.stderr
    said = checked.stdout + checked.stderr
    assert f"{rel} is missing" in said and "Traceback" not in said, said
    synced = run_rules(repo, "sync")
    assert synced.returncode == 1 and f"{rel} is missing" in synced.stderr and "Traceback" not in synced.stderr
    assert not (repo / rel).exists()
