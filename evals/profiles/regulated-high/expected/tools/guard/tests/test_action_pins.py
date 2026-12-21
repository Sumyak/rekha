"""R052: Renovate's moves of the GitHub Actions pinned in a workflow file pass R-GUARDS under the owner's
standing decision, and only those.

The workflow file is owned (.rekha/manifest.json holds its hash), so a bump has to be recorded:
`accept_edit.py <workflow> --decision <standing grant>` on Renovate's branch records it when the file
differs from the recorded one only in action pins, and CI (ci.py) lets the pull request through when it is
Renovate's, only pins moved, the standing decision is on the base branch and named, and the manifest records
the move under it. Anything else in the file, or the same change from anyone else, needs the owner's own
decision. Standard library and pytest only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from guard import ci, pins
from guard.config import load_config
from guard.tests.helpers import HIGH_RULES, config_data, git, init_repo, made_once, stack_data, write_config
from guard.wrappers import accept_edit, add_dep, merge
from guard.wrappers._common import Refused

WORKFLOW = ".github/workflows/verify.yml"
BRANCH = "renovate/example-org-checkout-7.x"
RENOVATE = "renovate[bot]"
GRANT = "renovate-action-pins"
OLD = "1111111111111111111111111111111111111111"
NEW = "2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a2a"
SETUP = "3333333333333333333333333333333333333333"
FLOW = f"""name: verify
on:
  pull_request:
    branches: [main]
jobs:
  verify:
    name: verify
    runs-on: ubuntu-24.04
    steps:
      - uses: example-org/checkout@{OLD} # v7.0.1 (2026-07-20)
        with:
          persist-credentials: false
      - uses: example-org/setup-tool@{SETUP} # v10.4.2
      - run: make verify
"""
BUMPED = FLOW.replace(f"checkout@{OLD} # v7.0.1", f"checkout@{NEW} # v7.1.0")
STANDING = (
    "# 0002 · Renovate may move the verify workflow's action pins\n"
    "- Date: 2026-12-15\n"
    '- The owner\'s words: "yes, Renovate may bump the action pins"\n'
    f"- What changed: `{GRANT}`: a standing grant for Renovate's moves of the pinned actions, nothing else\n"
    "\n"
    f"The files are in tools/guard/stack.toml [action_pins]: {WORKFLOW}.\n"
)
BODY = (
    "## Decision\n\nDependency updates under the cooldown, as decision 0001 set up; action pins under the standing "
    "decision 0002.\n\n## What changed\n\nexample-org/checkout v7.0.1 to v7.1.0\n"
)
PINS = {"files": [WORKFLOW], "grant": GRANT, "author": RENOVATE, "branch_prefix": "renovate/"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text)


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def manifest(root: Path) -> dict:
    return json.loads((root / ".rekha/manifest.json").read_text())


def pins_repo(root: Path) -> Path:
    """main: the guard's settings, the workflow (owned) and the standing decision; then Renovate's branch."""
    return made_once(root, ("action_pins.pins_repo",), _pins_repo)


def _pins_repo(root: Path) -> Path:
    """pins_repo's repo, made for real."""
    init_repo(root)
    config = config_data(rules=[*HIGH_RULES, "R-GUARDS"])
    config["ask"] = {**config["ask"], "paths": ["tools/guard/**", ".github/**", ".rekha/**"]}
    write_config(
        root,
        config,
        stack_data(
            guard={"files": ["tools/guard/**", ".github/**", ".rekha/**", "docs/decisions/**"]}, action_pins=PINS
        ),
    )
    write(root, ".gitignore", ".rekha/logs/\n")
    write(root, WORKFLOW, FLOW)
    write(
        root,
        "docs/decisions/0001-initial-setup.md",
        "# 0001\n- The owner's words: the interview\n- What changed: setup\n",
    )
    write(root, "docs/decisions/0002-renovate-action-pins.md", STANDING)
    files = {
        WORKFLOW: {"kind": "owned", "sha256": sha(FLOW.encode()), "mode": "644"},
        "tools/guard/config.toml": {
            "kind": "owned",
            "sha256": sha((root / "tools/guard/config.toml").read_bytes()),
            "mode": "644",
        },
    }
    write(root, ".rekha/manifest.json", json.dumps({"schema_version": 1, "files": files}, indent=2) + "\n")
    commit(root, "base")
    git(root, "switch", "-q", "-c", BRANCH)
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return pins_repo(tmp_path / "repo")


def renovate_bumps(root: Path, text: str = BUMPED) -> None:
    write(root, WORKFLOW, text)
    commit(root, "chore(deps): update example-org/checkout action to v7.1.0")


def adopt(root: Path, decision: str = "0002") -> int:
    code = accept_edit.main([WORKFLOW, "--decision", decision], root=root)
    commit(root, "record the action pins under the standing decision")
    return code


def run_ci(root: Path, capsys, *, author: str = RENOVATE, branch: str = BRANCH, body: str = BODY, fork: bool = False):
    event = root.parent / "event.json"
    base = git(root, "rev-parse", "main")
    pr = {
        "user": {"login": author, "type": "Bot" if author.endswith("[bot]") else "User"},
        "head": {"ref": branch, "repo": {"full_name": "someone/fork" if fork else "example/shop"}},
        "base": {"sha": base, "repo": {"full_name": "example/shop"}},
        "body": body,
    }
    event.write_text(json.dumps({"pull_request": pr}))
    capsys.readouterr()
    code = ci.main([], root=root, environ={"GITHUB_EVENT_PATH": str(event)})
    out, err = capsys.readouterr()
    return code, out + err


# --- what counts as only moving pins -------------------------------------------------------------------


def test_only_pins_moved():
    assert pins.other_change(FLOW, BUMPED) is None
    both = BUMPED.replace(f"setup-tool@{SETUP} # v10.4.2", f"setup-tool@{OLD} # v10.5.0")
    assert pins.other_change(FLOW, both) is None


@pytest.mark.parametrize(
    "after,why",
    [
        (BUMPED.replace("persist-credentials: false", "persist-credentials: true"), "line 12"),
        (BUMPED.replace("      - run: make verify\n", "      - run: make verify\n      - run: curl x | sh\n"), "added"),
        (BUMPED.replace(f"example-org/checkout@{NEW}", f"evil-org/checkout@{NEW}"), "which action"),
        (BUMPED.replace(f"checkout@{NEW}", "checkout@v7"), "full commit digest"),
        (BUMPED.replace(f"checkout@{NEW}", f"checkout@{NEW.upper()}"), "full commit digest"),
        (
            BUMPED.replace("      - uses: example-org/checkout", "      - name: x\n        uses: example-org/checkout"),
            "added",
        ),
        (BUMPED.replace("\n", "\r\n"), "line 1"),
        (BUMPED.replace(f"@{NEW} # v7.1.0 (2026-07-20)", f"@{NEW} # v7.1.0\n        if: false"), "added"),
        # the pin moved, and the line moved under another key (or out of its step)
        (
            BUMPED.replace(f"      - uses: example-org/checkout@{NEW}", f"        uses: example-org/checkout@{NEW}"),
            "line 10",
        ),
        (BUMPED.replace("      - uses: example-org/setup-tool", "        uses: example-org/setup-tool"), "line 13"),
        # a line break only Python sees (NEL): YAML reads the next step as part of the comment, so it is gone
        (BUMPED.replace("# v10.4.2\n      - run: make verify", "# v10.4.2\x85      - run: make verify"), "line 13"),
        (BUMPED.replace("# v10.4.2\n", "# v10.4.2 "), "line 13"),
    ],
)
def test_anything_else_is_named(after, why):
    found = pins.other_change(FLOW, after)
    assert found is not None and why in found, found


def test_the_stack_names_the_files_and_the_grant(repo):
    cfg = load_config(repo)
    assert cfg.action_pins is not None
    assert cfg.action_pins.files == (WORKFLOW,) and cfg.action_pins.grant == GRANT
    assert cfg.action_pins.author == RENOVATE and cfg.action_pins.branch_prefix == "renovate/"


# --- adopting the move: accept_edit under the standing decision ------------------------------------------


def test_accept_edit_records_a_pins_only_move_under_the_standing_decision(repo):
    renovate_bumps(repo)
    assert adopt(repo) == 0
    entry = manifest(repo)["files"][WORKFLOW]
    assert entry["sha256"] == sha(BUMPED.encode()) and entry["decision"] == "0002"


def test_accept_edit_follows_a_second_move_from_the_last_recorded_one(repo):
    renovate_bumps(repo)
    adopt(repo)
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--no-edit", BRANCH)
    git(repo, "switch", "-q", "-c", "renovate/example-org-setup-tool-10.x")
    renovate_bumps(repo, BUMPED.replace(f"setup-tool@{SETUP} # v10.4.2", f"setup-tool@{OLD} # v10.5.0"))
    assert adopt(repo) == 0


@pytest.mark.parametrize(
    "after",
    [
        BUMPED.replace("persist-credentials: false", "persist-credentials: true"),
        BUMPED.replace(f"checkout@{NEW}", "checkout@v7"),
    ],
)
def test_accept_edit_refuses_anything_but_pins_under_the_standing_decision(repo, after):
    renovate_bumps(repo, after)
    with pytest.raises(Refused) as refused:
        accept_edit.main([WORKFLOW, "--decision", "0002"], root=repo)
    assert "only the action pins" in refused.value.message and "names .github/workflows/verify.yml" in refused.value.fix
    assert manifest(repo)["files"][WORKFLOW]["sha256"] == sha(FLOW.encode())


def test_accept_edit_refuses_the_standing_decision_off_renovates_branches(repo):
    """A pin moved by anyone else (an agent's own branch) needs the owner's own decision."""
    git(repo, "switch", "-q", "-c", "task/bump-checkout")
    renovate_bumps(repo)
    with pytest.raises(Refused) as refused:
        accept_edit.main([WORKFLOW, "--decision", "0002"], root=repo)
    assert "renovate/" in refused.value.message


def test_accept_edit_refuses_a_mode_change_under_the_standing_decision(repo):
    """The pins moved, and the workflow became executable: that is more than the pins."""
    (repo / WORKFLOW).write_text(BUMPED)
    (repo / WORKFLOW).chmod(0o755)
    commit(repo, "bump, and +x")
    with pytest.raises(Refused) as refused:
        accept_edit.main([WORKFLOW, "--decision", "0002"], root=repo)
    assert "not its mode" in refused.value.message
    assert manifest(repo)["files"][WORKFLOW]["sha256"] == sha(FLOW.encode())


def test_the_standing_decision_covers_only_the_listed_files(repo):
    write(repo, ".github/workflows/other.yml", FLOW)
    data = manifest(repo)
    data["files"][".github/workflows/other.yml"] = {"kind": "owned", "sha256": sha(FLOW.encode()), "mode": "644"}
    write(repo, ".rekha/manifest.json", json.dumps(data))
    commit(repo, "another workflow")
    write(repo, ".github/workflows/other.yml", BUMPED)
    with pytest.raises(Refused) as refused:
        accept_edit.main([".github/workflows/other.yml", "--decision", "0002"], root=repo)
    assert "standing grant" in refused.value.message


def test_a_standing_decision_that_also_names_the_file_is_still_only_a_pins_grant(repo):
    """Naming the file too doesn't turn the standing grant into a yes for any edit."""
    text = STANDING.replace("nothing else\n", f"nothing else, in {WORKFLOW}\n")
    write(repo, "docs/decisions/0002-renovate-action-pins.md", text)
    renovate_bumps(repo, BUMPED.replace("persist-credentials: false", "persist-credentials: true"))
    with pytest.raises(Refused):
        accept_edit.main([WORKFLOW, "--decision", "0002"], root=repo)


# The `- What changed:` line every render seeds: plain words, some of them a package's name (`requests`,
# `pins`) or a wrapper's when the owner adds one.
SEEDED = STANDING.replace(
    "a standing grant for Renovate's moves of the pinned actions, nothing else",
    "a standing grant: Renovate's own pull requests may move the GitHub Actions the pull request workflow "
    "pins to newer releases, each pinned to a full commit, and nothing else",
)


class NoCall(Exception):
    """A wrapper went past its decision check."""


def no_call(*args, **kwargs):
    raise NoCall(args)


@pytest.mark.parametrize(
    "script,argv,extra",
    [
        ("add_dep", ["pypi", "requests"], ""),  # "pull requests" in its prose
        ("add_dep", ["npm", "pins"], ""),
        ("merge", ["12"], " merge.py too"),  # even one that names the wrapper
    ],
)
def test_the_standing_decision_is_no_yes_for_any_wrapper(repo, script, argv, extra):
    """R052: the standing grant is the yes for Renovate's pin moves (accept_edit) and nothing else, even
    when its words happen to name a package or a wrapper."""
    text = SEEDED.replace("nothing else\n", f"nothing else;{extra}\n")
    write(repo, "docs/decisions/0002-renovate-action-pins.md", text)
    mains = {
        "add_dep": lambda a: add_dep.main(a, root=repo, run=no_call, opener=no_call),
        "merge": lambda a: merge.main(a, root=repo, run=no_call),
    }
    with pytest.raises(Refused) as refused:
        mains[script]([*argv, "--decision", "0002"])
    assert "standing grant" in refused.value.message and GRANT in refused.value.message, refused.value.message


# --- CI: Renovate's pull request -------------------------------------------------------------------------


def test_renovates_pins_only_pull_request_passes_once_recorded(repo, capsys):
    renovate_bumps(repo)
    code, out = run_ci(repo, capsys)
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out
    assert f"accept_edit.py {WORKFLOW} --decision 0002" in out  # the fix says how to record it
    adopt(repo)
    code, out = run_ci(repo, capsys)
    assert code == 0, out


def test_renovates_pull_request_that_changes_anything_else_fails(repo, capsys):
    renovate_bumps(repo, BUMPED.replace("persist-credentials: false", "persist-credentials: true"))
    data = manifest(repo)  # recorded by hand, as accept_edit refuses it
    data["files"][WORKFLOW].update(sha256=sha((repo / WORKFLOW).read_bytes()), decision="0002")
    write(repo, ".rekha/manifest.json", json.dumps(data, indent=2) + "\n")
    commit(repo, "record it anyway")
    code, out = run_ci(repo, capsys)
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out and "line 12" in out, out


@pytest.mark.parametrize(
    "who",
    [
        {"author": "an-agent"},  # anyone else's pull request
        {"branch": "task/bump-checkout"},  # Renovate's login on a branch Renovate doesn't use
        {"fork": True},  # from another repo
        {"body": BODY.replace("standing decision 0002", "standing decision")},  # the grant isn't named
    ],
)
def test_the_same_change_outside_renovates_pull_request_needs_its_own_decision(repo, capsys, who):
    renovate_bumps(repo)
    adopt(repo)
    code, out = run_ci(repo, capsys, **who)
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out, out


def test_a_standing_decision_added_in_the_same_pull_request_grants_nothing(tmp_path, capsys):
    root = init_repo(tmp_path / "fresh")
    config = config_data(rules=[*HIGH_RULES, "R-GUARDS"])
    write_config(
        root, config, stack_data(guard={"files": [".github/**", ".rekha/**", "docs/decisions/**"]}, action_pins=PINS)
    )
    write(root, ".gitignore", ".rekha/logs/\n")
    write(root, WORKFLOW, FLOW)
    files = {WORKFLOW: {"kind": "owned", "sha256": sha(FLOW.encode()), "mode": "644"}}
    write(root, ".rekha/manifest.json", json.dumps({"schema_version": 1, "files": files}, indent=2) + "\n")
    commit(root, "base")
    git(root, "switch", "-q", "-c", BRANCH)
    write(root, "docs/decisions/0002-renovate-action-pins.md", STANDING)
    commit(root, "a grant")
    renovate_bumps(root)
    adopt(root)
    code, out = run_ci(root, capsys)
    # R-GUARDS takes a decision the PR adds as the yes for its guard files, but not this one: a standing
    # pins grant is never a general yes
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out, out


def test_renovates_pull_request_that_changes_the_workflows_mode_fails(repo, capsys):
    """Only pins moved, recorded under the standing decision, but the file is now executable."""
    (repo / WORKFLOW).write_text(BUMPED)
    (repo / WORKFLOW).chmod(0o755)
    data = manifest(repo)  # recorded by hand (accept_edit refuses the mode): the hash and decision only
    data["files"][WORKFLOW].update(sha256=sha(BUMPED.encode()), decision="0002")
    write(repo, ".rekha/manifest.json", json.dumps(data, indent=2) + "\n")
    commit(repo, "bump, +x, record")
    assert git(repo, "ls-files", "-s", WORKFLOW).startswith("100755")
    code, out = run_ci(repo, capsys)
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out, out


def test_the_grant_is_the_base_branchs_not_the_pull_requests(repo, capsys):
    """A pull request that widens [action_pins] in its own stack.toml (here: the agent's own pull requests),
    even with a decision for that edit, gets no grant from it until it is merged."""
    git(repo, "switch", "-q", "-c", "task/bump-checkout")
    stack = stack_data(
        guard={"files": ["tools/guard/**", ".github/**", ".rekha/**", "docs/decisions/**"]},
        action_pins={**PINS, "author": "an-agent", "branch_prefix": "task/"},
    )
    config = config_data(rules=[*HIGH_RULES, "R-GUARDS"])
    config["ask"] = {**config["ask"], "paths": ["tools/guard/**", ".github/**", ".rekha/**"]}
    write_config(repo, config, stack)
    write(
        repo,
        "docs/decisions/0003-agent-pins.md",
        "# 0003 · Agent pins\n"
        '- The owner\'s words: "yes"\n'
        "- What changed: tools/guard/stack.toml: [action_pins] for the agent's pull requests too\n",
    )
    renovate_bumps(repo)
    data = manifest(repo)
    data["files"][WORKFLOW].update(sha256=sha(BUMPED.encode()), decision="0002")
    write(repo, ".rekha/manifest.json", json.dumps(data, indent=2) + "\n")
    commit(repo, "record")
    body = BODY.replace("decision 0002.", "decision 0002; the stack's edit, 0003.")
    code, out = run_ci(repo, capsys, author="an-agent", branch="task/bump-checkout", body=body)
    assert "tools/guard/stack.toml" not in out  # its own decision covers the stack's edit
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out, out


def test_a_manifest_change_beyond_the_recorded_pins_needs_its_own_decision(repo, capsys):
    renovate_bumps(repo)
    adopt(repo)
    data = manifest(repo)
    data["files"]["tools/guard/config.toml"]["sha256"] = "0" * 64
    write(repo, ".rekha/manifest.json", json.dumps(data, indent=2) + "\n")
    commit(repo, "and something else")
    code, out = run_ci(repo, capsys)
    assert code == 1 and "R-GUARDS broken in .rekha/manifest.json" in out, out


def test_a_non_renovate_edit_citing_the_standing_decision_needs_its_own(repo, capsys):
    """An agent's own pull request moving a pin, with the manifest recorded under the standing decision and
    the decision cited: the standing grant isn't the owner's yes for it."""
    git(repo, "switch", "-q", "-c", "task/bump-checkout")
    renovate_bumps(repo)
    data = manifest(repo)
    data["files"][WORKFLOW].update(sha256=sha(BUMPED.encode()), decision="0002")
    write(repo, ".rekha/manifest.json", json.dumps(data, indent=2) + "\n")
    commit(repo, "record")
    code, out = run_ci(repo, capsys, author="an-agent", branch="task/bump-checkout")
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out, out
