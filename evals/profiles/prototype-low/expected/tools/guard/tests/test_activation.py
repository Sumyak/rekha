"""R071.1: switching on a "never" the owner gave in the interview needs no new yes. The pull request `make
rule-activate` makes passes R-GUARDS under the setup decision, 0001, and nothing else does: what it may be is
read from the base branch's profile and 0001, never from a file the pull request can change."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from guard import ci, interview
from guard.config import load_config
from guard.tests.helpers import HIGH_RULES, config_data, git, init_repo, made_once, stack_data, write_config

PROFILE = ".rekha/profile.json"
MANIFEST = ".rekha/manifest.json"
RULES = "tools/checks/rules.json"
SETUP = "docs/decisions/0001-initial-setup.md"
PLANTED = "backend/tests/rules/planted/r_never_3.py"
PLANTED_TEXT = "caught('R-NEVER-3', 'rule-test', run_rule_test)\n"
GUARD_LIST = [".rekha/**", "tools/guard/**", "tools/checks/**", "backend/tests/rules/**", "docs/decisions/**"]
NEVERS: list[dict[str, Any]] = [
    {"id": "R-NEVER-1", "text": "Never call the payment provider outside payments", "capability": "banned-api",
     "params": {"pattern": "pay"}},
    {"id": "R-NEVER-2", "text": "Never change a packed order", "capability": "immutable-record",
     "params": {"table": "orders.PackedOrder"}},
    {"id": "R-NEVER-3", "text": "Never refund more than was paid", "capability": "rule-test",
     "params": {"module": "orders"}},
    {"id": "R-NEVER-5", "text": "Never show another shop's orders", "capability": "scoped-data",
     "params": {"models": ["orders.Order", "orders.Receipt"]}},
]  # fmt: skip
ROW = {"rule": "R-NEVER-3", "target": "orders", "decision": "0001"}


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text)


def _read(root: Path, rel: str) -> Any:
    return json.loads((root / rel).read_text())


def _sha(root: Path, rel: str) -> str:
    return hashlib.sha256((root / rel).read_bytes()).hexdigest()


def _commit(root: Path, message: str = "change") -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def profile(**changes: Any) -> dict[str, Any]:
    data = {"schema_version": 1, "sources": {"A0": "owner", "B3": "owner"}, "nevers": NEVERS, "modules": ["orders"]}
    return copy.deepcopy({**data, **changes})


def setup_text(nevers: list[dict[str, Any]] = NEVERS) -> str:
    lines = [
        "# 0001 · Initial setup",
        '- The owner\'s words: the "never" rules from the interview, quoted below',
        "- What changed: Rekha set up this repo from `.rekha/profile.json`; R-NEVER-3 added to docs/rules.md.",
        "",
        *(f'- {n["id"]}: "{n["text"]}"' for n in nevers),
        "",
        *(f"- Fingerprint of {n['id']}: `{interview.fingerprint(n)}`" for n in nevers if interview.targets(n)),
    ]
    return "\n".join(lines) + "\n"


def rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """tools/checks/rules.json for a profile, cut down to what the check reads."""
    out: list[dict[str, Any]] = [{"id": "R-APPEND", "state": "pending", "waiting": ["orders.Receipt"]}]
    for n in data["nevers"]:
        done = {a["target"] for a in data.get("activated", []) if a["rule"] == n["id"]}
        targets = interview.targets(n)
        waiting = [t for t in targets if t not in done]
        state = "pending" if targets and len(waiting) == len(targets) else "active"
        out.append({"id": n["id"], "text": n["text"], "state": state, "waiting": waiting})
    return out


@pytest.fixture
def make(tmp_path: Path) -> Callable[..., Path]:
    """A repo Rekha set up, committed on main, with the branch `work` checked out."""

    def build(data: dict[str, Any] | None = None, setup: str | None = None, **config: Any) -> Path:
        key = ("activation.make", data, setup, config)
        return made_once(tmp_path / "repo", key, lambda root: _base_then_work(root, data, setup, config))

    return build


def _base_then_work(root: Path, data: dict[str, Any] | None, setup: str | None, config: dict[str, Any]) -> Path:
    """make's repo, made for real."""
    init_repo(root)
    given = config_data(level="high", rules=[*HIGH_RULES, "R-GUARDS", "R-MAP"], **config)
    given["ask"] = {**given["ask"], "paths": [".rekha/**", "tools/guard/**"]}
    given["immutable"] = {"decisions": ["docs/decisions/[0-9]*.md"]}
    planted = {"path": "backend/tests/rules/planted/{slug}.py", "text": "caught('{rule}', '{capability}', run_{function})\n"}  # noqa: E501  # fmt: skip
    write_config(root, given, stack_data(guard={"files": GUARD_LIST}, planted_never=planted))
    data = profile() if data is None else data
    _write(root, PROFILE, _json(data))
    _write(root, SETUP, setup_text() if setup is None else setup)
    _write(root, RULES, _json(rows(data)))
    files = {r: {"kind": "owned", "mode": "644", "sha256": _sha(root, r)} for r in (RULES, "tools/guard/stack.toml")}
    files["docs/rules.md"] = {"kind": "seeded"}
    _write(root, MANIFEST, _json({"schema_version": 1, "files": files}))
    _commit(root, "base")
    git(root, "switch", "-q", "-c", "work")
    return root


def activate(root: Path, *added: dict[str, Any], planted: bool = True) -> None:
    """What `make rule-activate` writes for R-NEVER-3 (or the rows given), as tools/rules.py does."""
    data = _read(root, PROFILE)
    data["activated"] = [*data.get("activated", []), *(added or (ROW,))]
    _write(root, PROFILE, _json(data))
    _write(root, RULES, _json(rows(data)))
    manifest = _read(root, MANIFEST)
    manifest["files"][RULES]["sha256"] = _sha(root, RULES)
    if planted:
        _write(root, PLANTED, PLANTED_TEXT)
        manifest["files"][PLANTED] = {"kind": "owned", "mode": "644", "sha256": _sha(root, PLANTED)}
    _write(root, MANIFEST, _json(manifest))


def run(root: Path, capsys, body: str = "## Decision\nNone\n", commit: bool = True) -> tuple[int, str]:
    if commit:
        _commit(root)
    (root.parent / "body.md").write_text(body)
    code = ci.main(["--base=main", "--pr-body", str(root.parent / "body.md")], root=root, environ={})
    return code, capsys.readouterr().out


def grant(root: Path, number: str, changed: str) -> None:
    text = f'# {number} · Yes\n- The owner\'s words: "yes, do it"\n- What changed: {changed}\n'
    _write(root, f"docs/decisions/{number}-yes.md", text)


# --- what needs no yes ----------------------------------------------------------------------------------


@pytest.mark.parametrize("body", ["", "## Decision\nNone\n", "## Decision\n0001\n"])
def test_a_never_the_owner_gave_is_switched_on_with_no_new_yes(make, capsys, body):
    root = make()
    activate(root)
    code, out = run(root, capsys, body)
    assert code == 0, out


def test_the_work_it_waits_for_may_come_in_the_same_pull_request(make, capsys):
    root = make()
    activate(root)
    _write(root, "backend/modules/orders/logic.py", "def refund():\n    return 0\n")
    _write(root, "backend/tests/test_r_never_3_table.py", "def test_r_never_3_table():\n    assert True\n")
    code, out = run(root, capsys)
    assert code == 0, out


def test_one_of_two_models_then_the_other(make, capsys):
    root = make()
    first = {"rule": "R-NEVER-5", "target": "orders.Receipt", "decision": "0001"}
    activate(root, ROW, first)
    _write(root, PLANTED.replace("_3", "_5"), PLANTED_TEXT.replace("-3", "-5").replace("rule-test", "scoped-data").replace("rule_test", "scoped_data"))  # noqa: E501  # fmt: skip
    manifest = _read(root, MANIFEST)
    entry = {"kind": "owned", "mode": "644", "sha256": _sha(root, PLANTED.replace("_3", "_5"))}
    manifest["files"][PLANTED.replace("_3", "_5")] = entry
    _write(root, MANIFEST, _json(manifest))
    code, out = run(root, capsys)
    assert code == 0, out
    git(root, "switch", "-q", "main")
    git(root, "merge", "-q", "work")
    git(root, "switch", "-q", "-c", "next")
    activate(root, {**first, "target": "orders.Order"}, planted=False)
    code, out = run(root, capsys)
    assert code == 0, out


# --- what still needs one: the never ---------------------------------------------------------------------


def _refused(code: int, out: str, *words: str) -> None:
    assert code == 1 and f"R-GUARDS broken in {PROFILE}" in out, out
    assert all(w in out for w in words), out


def test_a_never_the_agent_proposed_still_needs_the_yes(make, capsys):
    """The skip path (R073): nobody but the agent wrote it, whatever 0001 lists."""
    root = make(profile(sources={"A0": "owner", "B3": "default"}))
    activate(root)
    _refused(*run(root, capsys), "the agent proposed")


@pytest.mark.parametrize("sources", [{}, {"B3": "Owner"}, {"B3": True}, ["B3"], None])
def test_a_profile_that_doesnt_say_the_owner_gave_them_still_needs_the_yes(make, capsys, sources):
    root = make(profile(sources=sources))
    activate(root)
    _refused(*run(root, capsys))


@pytest.mark.parametrize(
    "change",
    [
        {"text": "Never refund more than was paid, except on Sundays"},
        {"params": {"module": "orders", "rule": "other"}},
        {"capability": "scoped-data", "params": {"models": ["orders"]}},
        {"reason": "the owner said so"},
    ],
)
def test_a_never_changed_since_the_interview_still_needs_the_yes(make, capsys, change):
    """Changed on main, under a decision of its own: 0001 was the yes for what it was."""
    nevers = [{**n, **change} if n["id"] == "R-NEVER-3" else n for n in NEVERS]
    root = make(profile(nevers=nevers))
    activate(root)
    _refused(*run(root, capsys), "changed since the interview")


def test_a_never_added_after_the_interview_still_needs_the_yes(make, capsys):
    later = {"id": "R-NEVER-6", "text": "Never x", "capability": "rule-test", "params": {"module": "orders"}}
    root = make(profile(nevers=[*NEVERS, later]))
    activate(root, {**ROW, "rule": "R-NEVER-6"})
    _refused(*run(root, capsys), "no fingerprint for R-NEVER-6")


def test_a_default_rule_still_needs_the_yes(make, capsys):
    root = make()
    activate(root, {"rule": "R-APPEND", "target": "orders.Receipt", "decision": "0001"})
    _refused(*run(root, capsys), "R-APPEND isn't one of the owner's nevers")


@pytest.mark.parametrize(
    ("row", "why"),
    [
        ({**ROW, "rule": "R-NEVER-9"}, "no fingerprint for R-NEVER-9"),
        ({**ROW, "rule": "R-NEVER-1"}, "no fingerprint for R-NEVER-1"),  # it waits for nothing
        ({**ROW, "target": "payments"}, "doesn't wait for payments"),
        ({**ROW, "note": "and more"}, "isn't the row"),
        ({"rule": "R-NEVER-3", "decision": "0001"}, "isn't the row"),
        ({**ROW, "target": ["orders"]}, "isn't the row"),
        ({**ROW, "rule": None}, "isn't the row"),
    ],
)
def test_a_row_under_0001_that_it_doesnt_cover_is_refused(make, capsys, row, why):
    root = make()
    data = _read(root, PROFILE)
    data["activated"] = [row]
    _write(root, PROFILE, _json(data))
    _refused(*run(root, capsys), why)


def test_a_row_0001_doesnt_cover_is_refused_even_with_another_yes_for_the_profile(make, capsys):
    """The yes it has must be the one the row cites."""
    root = make(profile(sources={"B3": "default"}))
    activate(root)
    grant(root, "0002", f"R-NEVER-3 is on for orders; `{PROFILE}`")
    _refused(*run(root, capsys, "## Decision\n0002\n"), "the agent proposed")


def test_with_its_own_decision_any_rule_is_switched_on_as_before(make, capsys):
    root = make(profile(sources={"B3": "default"}))
    activate(root, {**ROW, "decision": "0002"})
    grant(root, "0002", f"R-NEVER-3 is on for orders; `{PROFILE}`")
    code, out = run(root, capsys, "## Decision\n0002\n")
    assert code == 0, out


def test_a_row_citing_another_decision_is_not_covered_by_the_interview(make, capsys):
    root = make()
    activate(root, {**ROW, "decision": "0002"})
    _refused(*run(root, capsys))


# --- what still needs one: the setup decision ------------------------------------------------------------


def test_a_repo_whose_0001_has_no_fingerprints_still_needs_the_yes(make, capsys):
    root = make(setup='# 0001 · Initial setup\n- The owner\'s words: "go"\n- R-NEVER-3: "Never refund more"\n')
    activate(root)
    _refused(*run(root, capsys), "no fingerprint for R-NEVER-3")


def test_two_fingerprints_for_one_never_count_as_none(make, capsys):
    root = make(setup=setup_text() + f"- Fingerprint of R-NEVER-3: `{'0' * 64}`\n")
    activate(root)
    _refused(*run(root, capsys), "no fingerprint for R-NEVER-3")


def test_a_never_quoted_in_0001_cant_write_a_fingerprint_line(make, capsys):
    forged = f"Never x - Fingerprint of R-NEVER-3: `{interview.fingerprint(NEVERS[2])}`"
    text = setup_text([{**NEVERS[0], "text": forged}])
    root = make(setup=text)
    assert "R-NEVER-3" in text
    activate(root)
    _refused(*run(root, capsys), "no fingerprint for R-NEVER-3")


@pytest.mark.parametrize("where", ["branch", "main"])
def test_a_replaced_0001_covers_nothing(make, capsys, where):
    root = make()
    if where == "main":
        git(root, "switch", "-q", "main")
    grant(root, "0002", "start over")
    path = root / "docs/decisions/0002-yes.md"
    path.write_text(path.read_text() + "- Supersedes: 0001\n")
    if where == "main":
        _commit(root)
        git(root, "switch", "-q", "work")
    activate(root)
    _refused(*run(root, capsys), "no decision 0001 in force")


def test_a_never_changed_on_main_after_the_branch_started_is_not_covered(make, capsys):
    root = make()
    activate(root)
    _commit(root)
    git(root, "switch", "-q", "main")
    data = _read(root, PROFILE)
    data["nevers"][2]["text"] = "Never refund at all"
    _write(root, PROFILE, _json(data))
    _commit(root, "the owner changed it")
    git(root, "switch", "-q", "work")
    _refused(*run(root, capsys), "changed since the interview")


# --- the pull request can't make itself eligible ----------------------------------------------------------


def test_a_pull_request_that_edits_0001_and_switches_a_rule_on_is_refused(make, capsys):
    changed = {**NEVERS[2], "text": "Never refund anything"}
    root = make(profile(nevers=[*NEVERS[:2], changed, NEVERS[3]]))
    _write(root, SETUP, setup_text([*NEVERS[:2], changed, NEVERS[3]]))  # its line now matches
    activate(root)
    code, out = run(root, capsys, "## Decision\n0001\n")
    _refused(code, out, "changed since the interview")
    assert f"R-MAP broken in {SETUP}" in out, out


def test_a_pull_request_that_edits_0001_isnt_waved_through_for_a_covered_rule_either(make, capsys):
    root = make()
    _write(root, SETUP, setup_text() + "- note: x\n")
    activate(root)
    code, out = run(root, capsys, "## Decision\n0001\n")
    assert code == 1 and f"R-MAP broken in {SETUP}" in out and f"R-GUARDS broken in {SETUP}" in out, out


def test_a_pull_request_that_says_the_owner_gave_them_and_switches_one_on_is_refused(make, capsys):
    root = make(profile(sources={"B3": "default"}))
    data = _read(root, PROFILE)
    data["sources"]["B3"] = "owner"
    _write(root, PROFILE, _json(data))
    activate(root)
    _refused(*run(root, capsys, "## Decision\n0001\n"), "the agent proposed")


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["sources"].update(A0="default"),
        lambda d: d["nevers"][0].update(text="Never call the payment provider"),
        lambda d: d["nevers"].pop(0),
        lambda d: d.update(identities={"owner_github_id": 666}),
        lambda d: d.update(schema_version=True),  # == 1 in Python, not in JSON
        lambda d: d["activated"].append(copy.deepcopy(ROW)),
        lambda d: d["activated"].insert(0, {"rule": "R-APPEND", "target": "orders.Receipt", "decision": "0002"}),
        lambda d: d["activated"].append("R-NEVER-2"),
    ],
)
def test_anything_else_in_the_profile_still_needs_a_yes(make, capsys, change):
    """The owner's GitHub id in the profile is who may approve: an activation never carries a change to it."""
    root = make()
    activate(root)
    data = _read(root, PROFILE)
    change(data)
    _write(root, PROFILE, _json(data))
    _refused(*run(root, capsys, "## Decision\n0001\n"))


OLD = {"rule": "R-NEVER-2", "target": "orders.PackedOrder", "decision": "0005"}


@pytest.mark.parametrize("after", [[ROW], [{**OLD, "decision": "0001"}, ROW], []])
def test_taking_a_row_away_or_changing_one_still_needs_a_yes(make, capsys, after):
    root = make(profile(activated=[OLD]))
    data = _read(root, PROFILE)
    data["activated"] = after
    _write(root, PROFILE, _json(data))
    _refused(*run(root, capsys))


def test_a_key_written_twice_in_the_profile_is_not_taken_at_its_word(make, capsys):
    root = make()
    activate(root)
    path = root / PROFILE
    path.write_text(
        path.read_text().replace('{\n  "schema_version": 1,', '{\n  "nevers": [],\n  "schema_version": 1,', 1)
    )
    assert path.read_text().count('"nevers"') == 2
    _refused(*run(root, capsys))


def test_a_profile_that_becomes_a_link_or_a_program_still_needs_a_yes(make, capsys):
    root = make()
    activate(root)
    (root / PROFILE).chmod(0o755)
    _refused(*run(root, capsys))
    (root / "elsewhere.json").write_text((root / PROFILE).read_text())
    (root / PROFILE).unlink()
    (root / PROFILE).symlink_to("../elsewhere.json")
    _refused(*run(root, capsys))


@pytest.mark.parametrize("what", ["state", "other-rule", "extra"])
def test_the_rule_list_may_change_for_that_rule_only(make, capsys, what):
    """An activation that also switches another rule off (its list is what the checks read) is refused."""
    root = make()
    activate(root)
    listed = _read(root, RULES)
    if what == "state":
        next(r for r in listed if r["id"] == "R-NEVER-3")["state"] = "pending"
    elif what == "other-rule":
        next(r for r in listed if r["id"] == "R-NEVER-1")["state"] = "pending"
    else:
        listed.append({"id": "R-NEW", "state": "active", "waiting": []})
    _write(root, RULES, _json(listed))
    manifest = _read(root, MANIFEST)
    manifest["files"][RULES]["sha256"] = _sha(root, RULES)
    _write(root, MANIFEST, _json(manifest))
    code, out = run(root, capsys, "## Decision\n0001\n")
    assert code == 1 and f"R-GUARDS broken in {RULES}" in out, out


def test_the_planted_test_must_be_the_one_the_tool_writes(make, capsys):
    root = make()
    activate(root)
    _write(root, PLANTED, "def test_nothing():\n    pass\n")
    manifest = _read(root, MANIFEST)
    manifest["files"][PLANTED]["sha256"] = _sha(root, PLANTED)
    _write(root, MANIFEST, _json(manifest))
    code, out = run(root, capsys, "## Decision\n0001\n")
    assert code == 1 and f"R-GUARDS broken in {PLANTED}" in out, out


@pytest.mark.parametrize("what", ["drop", "relabel", "top"])
def test_the_manifest_may_change_for_those_files_only(make, capsys, what):
    root = make()
    activate(root)
    manifest = _read(root, MANIFEST)
    if what == "drop":
        del manifest["files"]["docs/rules.md"]
    elif what == "relabel":
        manifest["files"]["tools/guard/stack.toml"]["hash"] = "node"
    else:
        manifest["note"] = "x"
    _write(root, MANIFEST, _json(manifest))
    code, out = run(root, capsys, "## Decision\n0001\n")
    assert code == 1 and f"R-GUARDS broken in {MANIFEST}" in out, out


def test_another_guard_file_beside_an_activation_still_needs_its_yes(make, capsys):
    root = make()
    activate(root)
    _write(root, "tools/checks/run.py", "print('ok')\n")
    code, out = run(root, capsys, "## Decision\n0001\n")
    assert code == 1 and "R-GUARDS broken in tools/checks/run.py" in out and PROFILE not in out, out


def test_a_pull_request_cant_say_what_the_planted_test_is(make, capsys):
    root = make()
    activate(root)
    _write(root, PLANTED, "pass\n")
    stack = root / "tools/guard/stack.toml"
    stack.write_text(stack.read_text().replace("caught(", "# caught("))
    code, out = run(root, capsys, "## Decision\n0001\n")
    assert code == 1 and f"R-GUARDS broken in {PLANTED}" in out, out


# --- 0001 is the yes for that and nothing else -------------------------------------------------------------


@pytest.mark.parametrize("what", ["identities", "nevers"])
def test_naming_0001_is_no_yes_for_any_other_profile_change(make, capsys, what):
    """0001 names .rekha/profile.json (it says where the repo came from), so naming it in the Decision section
    used to let any change to the profile through, who the owner is included."""
    root = make()
    data = _read(root, PROFILE)
    data[what] = {"owner_github_id": 666} if what == "identities" else []
    _write(root, PROFILE, _json(data))
    _refused(*run(root, capsys, "## Decision\n0001\n"))


def test_the_pull_request_that_sets_the_repo_up_still_passes_under_its_own_0001(tmp_path, capsys):
    root = init_repo(tmp_path / "repo")
    _write(root, "README.md", "hello\n")
    _commit(root, "before Rekha")
    git(root, "switch", "-q", "-c", "work")
    write_config(root, config_data(rules=[*HIGH_RULES, "R-GUARDS"]), stack_data(guard={"files": GUARD_LIST}))
    _write(root, PROFILE, _json(profile()))
    _write(root, SETUP, setup_text())
    _write(root, MANIFEST, _json({"schema_version": 1, "files": {}}))
    code, out = run(root, capsys, "## Decision\n0001\n")
    assert code == 0, out


def test_an_owners_never_about_the_profile_still_asks(make, capsys):
    never = [{"rule": "R-NEVER-1", "paths": [PROFILE]}]
    root = make(ask={"never": never})
    activate(root)
    code, out = run(root, capsys)
    assert code == 1 and f"R-NEVER-1 broken in {PROFILE}" in out and "R-GUARDS" not in out, out


# --- the settings ------------------------------------------------------------------------------------------


def test_the_stacks_planted_test_is_read(make):
    cfg = load_config(make())
    assert cfg.planted_never is not None
    assert cfg.planted_never.file("R-NEVER-3", "rule-test") == (PLANTED, PLANTED_TEXT)
