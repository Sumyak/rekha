"""CI's half of the guards (plan 04 T8, section 05 moment 6): `tools/guard/ci.py` checks a PR's whole
diff for what a hook can't see. Each test builds a small repo with a guard config, commits a base on
`main`, makes the change on a branch and runs the check. Standard library and pytest only."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from guard import ci, pins
from guard.tests.helpers import (
    ADD_ONLY,
    ADD_ONLY_MIGRATIONS,
    DATA_MIGRATION,
    HIGH_RULES,
    PR_NUMBER,
    REPO_NAME,
    bot_commit,
    config_data,
    git,
    github_api,
    init_repo,
    made_once,
    stack_data,
    write_config,
)
from guard.wrappers import accept_edit
from guard.wrappers._common import Refused

GUARD = Path(__file__).resolve().parents[1]
TEST_PY = "backend/modules/orders/place_order/tests/test_logic.py"
TEST_TS = "frontend/src/features/place_order/logic.test.ts"
GEN = "frontend/src/shared/api/types.gen.ts"
MIGRATION = "backend/modules/accounts/migrations/0001_initial.py"
SERVICE = "backend/modules/orders/place_order/service.py"
SOURCES = ["backend/**", "frontend/src/app/routes/**", "tools/api.py"]
GUARD_GLOBS = ["tools/guard/**", ".claude/**", ".rekha/**", ".githooks/**"]
# R-GUARDS' files as the stack lists them (stack.toml [guard] files; the pack writes them from the checks'
# one list, the one CODEOWNERS takes too). ci.py keeps no list of its own (R052).
GUARD_LIST = [
    ".claude/**",
    ".rekha/**",
    "tools/guard/**",
    "tools/checks/**",
    ".github/**",
    ".github/workflows/**",
    ".githooks/**",
    "Makefile",
    "GNUmakefile",
    "makefile",
    ".pre-commit-config.yaml",
    "pnpm-workspace.yaml",
    "renovate.json",
    "docs/decisions/**",
]
OWNER_WORDS = '- The owner\'s words: "yes, change it"\n'

TESTS_BODY = "## Decision\nNone\n\n## Tests\n{tests}\n\n## Reviews\nDone\n"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _config(level: str = "high", rules: list[str] | None = None, **changes) -> dict:
    data = config_data(
        level=level,
        rules=rules if rules is not None else [*HIGH_RULES, "R-GUARDS"],
        **changes,
    )
    data["ask"] = {**data["ask"], "paths": GUARD_GLOBS if level != "low" else []}
    return data


def _stack(**changes) -> dict:
    changes.setdefault("guard", {"files": GUARD_LIST})
    data = stack_data(**changes)
    data["generated"] = {
        **data["generated"],
        "sources": {"frontend/src/shared/api/**": SOURCES},
    }
    data["tests"] = {
        **data["tests"],
        "config": ["**/conftest.py", "pytest.ini"],
        "config_keys": {"**/pyproject.toml": ["tool.pytest"], "**/package.json": ["scripts"]},
    }
    return data


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _manifest(root: Path, kinds: dict[str, str]) -> None:
    files = {}
    for rel, kind in kinds.items():
        data = (root / rel).read_bytes()
        mode = "755" if os.access(root / rel, os.X_OK) else "644"
        files[rel] = {"kind": kind, "sha256": _sha(data), "mode": mode}
    _write(
        root,
        ".rekha/manifest.json",
        json.dumps({"schema_version": 1, "files": files}, indent=2) + "\n",
    )


def _commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", message)


@pytest.fixture
def make_repo(tmp_path: Path) -> Callable[..., Path]:
    """A repo with a committed base on `main` and a branch `work` checked out."""

    def make(config: dict | None = None, stack: dict | None = None, *, manifest: bool = True) -> Path:
        config = config if config is not None else _config()
        stack = stack if stack is not None else _stack()
        key = ("ci.make_repo", config, stack, manifest)
        return made_once(tmp_path / "repo", key, lambda root: _base_then_work(root, config, stack, manifest))

    return make


def _base_then_work(root: Path, config: dict, stack: dict, manifest: bool) -> Path:
    """make_repo's repo, made for real."""
    init_repo(root)
    write_config(root, config, stack)
    _write(root, TEST_PY, "def test_total():\n    assert 1 + 1 == 2\n")
    _write(root, TEST_TS, 'import { it } from "vitest";\nit("adds", () => {});\n')
    _write(root, GEN, "export type Order = { id: number };\n")
    _write(root, MIGRATION, "operations = []\n")
    _write(root, SERVICE, "def place():\n    return 1\n")
    _write(root, "Makefile", "verify:\n\t@echo ok\n")
    _write(root, ".claude/skills/orders/SKILL.md", "# Orders\n")
    _write(root, "docs/decisions/0001-start.md", "# 0001 · Start\n" + OWNER_WORDS)
    if manifest:
        _manifest(
            root,
            {
                "Makefile": "owned",
                "tools/guard/config.toml": "owned",
                "tools/guard/stack.toml": "owned",
                ".claude/skills/orders/SKILL.md": "seeded",
            },
        )
    _commit(root, "base")
    git(root, "switch", "-q", "-c", "work")
    return root


@pytest.fixture
def repo(make_repo) -> Path:
    return make_repo()


def run_ci(root: Path, body: str | None = "", base: str = "main", capsys=None) -> tuple[int, str, str]:
    args = [f"--base={base}"]
    if body is not None:
        body_file = root.parent / "body.md"
        body_file.write_text(body)
        args += ["--pr-body", str(body_file)]
    code = ci.main(args, root=root, environ={})
    out, err = capsys.readouterr() if capsys else ("", "")
    return code, out, err


def _add_line(rel: str, line: str):
    def change(root: Path) -> None:
        path = root / rel
        path.write_text(path.read_text() + line + "\n")

    return change


def _delete(rel: str):
    return lambda root: git(root, "rm", "-q", rel)


def _move(old: str, new: str):
    def change(root: Path) -> None:
        (root / new).parent.mkdir(parents=True, exist_ok=True)
        git(root, "mv", old, new)

    return change


def _new(rel: str, text: str):
    return lambda root: _write(root, rel, text)


# --- each rule catches its planted change ------------------------------------------------------------


@pytest.mark.parametrize(
    "change,rule,where",
    [
        (_add_line(TEST_PY, "@pytest.mark.skip"), "R-TESTS", f"{TEST_PY}:3"),
        (_add_line(TEST_TS, 'it.only("adds", () => {});'), "R-TESTS", f"{TEST_TS}:3"),
        (
            _new(
                "backend/modules/orders/tests/test_new.py",
                "import pytest\npytest.skip('later')\n",
            ),
            "R-TESTS",
            "backend/modules/orders/tests/test_new.py:2",
        ),
        (_delete(TEST_TS), "R-TESTS", TEST_TS),
        (
            _move(TEST_PY, "backend/modules/orders/place_order/logic_check.py"),
            "R-TESTS",
            TEST_PY,
        ),
        (_add_line(GEN, "export type Extra = string;"), "R-GEN", GEN),
        (_delete(GEN), "R-GEN", GEN),
        (_add_line(MIGRATION, "# tidy"), "R-MIGR", MIGRATION),
        (_delete(MIGRATION), "R-MIGR", MIGRATION),
        (
            _move(MIGRATION, "backend/modules/accounts/migrations/0001_first.py"),
            "R-MIGR",
            MIGRATION,
        ),
        (_add_line("Makefile", "extra:\n\t@true"), "R-GUARDS", "Makefile"),
        (_new("GNUmakefile", "verify:\n\t@true\n"), "R-GUARDS", "GNUmakefile"),
        # the checks plan's guard list (CODEOWNERS): one list for both halves of R-GUARDS
        (_new("pnpm-workspace.yaml", "packages: []\n"), "R-GUARDS", "pnpm-workspace.yaml"),
        (_new("renovate.json", "{}\n"), "R-GUARDS", "renovate.json"),
        (_new("tools/checks/banned_api.toml", "[[check]]\n"), "R-GUARDS", "tools/checks/banned_api.toml"),
        (_new("docs/decisions/0009-anything-goes.md", "# 0009\n"), "R-GUARDS", "docs/decisions/0009-anything-goes.md"),
        (_new(".githooks/pre-push", "exit 0\n"), "R-GUARDS", ".githooks/pre-push"),
        (
            _new(".claude/hooks/extra.sh", "exit 0\n"),
            "R-GUARDS",
            ".claude/hooks/extra.sh",
        ),
        (
            _new(".github/workflows/other.yml", "on: push\n"),
            "R-GUARDS",
            ".github/workflows/other.yml",
        ),
        (
            _add_line("tools/guard/config.toml", "# note"),
            "R-GUARDS",
            "tools/guard/config.toml",
        ),
    ],
)
def test_ci_catches(repo, capsys, change, rule, where):
    change(repo)
    _commit(repo, "change")
    body = TESTS_BODY.format(tests=f"{TEST_PY} and {TEST_TS}: changed on purpose")
    code, out, _ = run_ci(repo, body, capsys=capsys)
    assert code == 1, out
    assert f"{rule} broken in {where}" in out
    assert "Fix: " in out and f"Why: docs/rules.md#{rule.lower()}" in out


def test_a_plain_change_passes(repo, capsys):
    _add_line(SERVICE, "# more")(repo)
    _commit(repo, "change")
    code, out, err = run_ci(repo, "", capsys=capsys)
    assert code == 0, out + err
    assert "broken" not in out


@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_an_agent_default_spec_line_needs_no_decision(make_repo, capsys, level):
    """R070 2c: a pull request whose only change is an agent-default line on a spec page names no decision and
    passes R052's check at every level: a decision is for owner words, a grant or an ask-first item."""
    root = make_repo(_config(level))
    _write(
        root, "docs/spec/orders.md", "# Orders\n\nPurpose: unknown\n\n## Current behaviour set by agents\n\nNone yet.\n"
    )
    _commit(root, "the spec page")
    git(root, "switch", "-q", "main")
    git(root, "merge", "-q", "--ff-only", "work")
    git(root, "switch", "-q", "work")
    _add_line(
        "docs/spec/orders.md",
        "- Current behaviour (agent default, 2026-12-17, PR #4): an empty basket shows a short note.",
    )(root)
    _commit(root, "an agent default")
    code, out, err = run_ci(root, "## Decision\n\nNone: an agent default (Picks made for you).\n", capsys=capsys)
    assert code == 0, out + err
    assert "broken" not in out


def test_markers_already_there_or_removed_are_fine(make_repo, capsys):
    root = make_repo()
    _write(
        root,
        TEST_PY,
        "import pytest\n\n@pytest.mark.skip\ndef test_total():\n    pass\n",
    )
    _commit(root, "skip on main")
    git(root, "switch", "-q", "main")
    git(root, "merge", "-q", "--ff-only", "work")
    git(root, "switch", "-q", "-c", "work2")
    _write(root, TEST_PY, "import pytest\n\ndef test_total():\n    assert True\n")
    _commit(root, "drop the skip")
    body = TESTS_BODY.format(tests=f"`{TEST_PY}`: the skip is gone")
    code, out, _ = run_ci(root, body, capsys=capsys)
    assert code == 0, out


# --- R-TESTS: an edited test needs a reason in the PR's Tests section --------------------------------


def test_edited_test_must_be_named_in_the_tests_section(repo, capsys):
    _add_line(TEST_PY, "    assert 2 * 2 == 4")(repo)
    _commit(repo, "edit a test")
    code, out, _ = run_ci(repo, TESTS_BODY.format(tests="Ran make verify"), capsys=capsys)
    assert code == 1 and f"R-TESTS broken in {TEST_PY}" in out and "Tests section" in out


@pytest.mark.parametrize(
    "body",
    [
        TESTS_BODY.format(tests=f"{TEST_PY}: the total now covers doubling"),
        TESTS_BODY.format(tests=f"- [`{TEST_PY}`](link): stricter"),
        f"### Tests\n\n{TEST_PY} asserts more now\n",
    ],
)
def test_edited_test_named_in_the_tests_section_passes(repo, capsys, body):
    _add_line(TEST_PY, "    assert 2 * 2 == 4")(repo)
    _commit(repo, "edit a test")
    code, out, _ = run_ci(repo, body, capsys=capsys)
    assert code == 0, out


@pytest.mark.parametrize(
    "body",
    [
        f"## What changed\n{TEST_PY} asserts more\n\n## Tests\nmake verify\n",  # another section
        TESTS_BODY.format(tests=f"<!-- name {TEST_PY} and say why -->"),  # the template's placeholder
        TESTS_BODY.format(tests=f"<!-- unclosed comment {TEST_PY}"),
        TESTS_BODY.format(tests=f"{TEST_PY}.bak"),  # a different file
        "",
    ],
)
def test_naming_it_elsewhere_doesnt_count(repo, capsys, body):
    _add_line(TEST_PY, "    assert 2 * 2 == 4")(repo)
    _commit(repo, "edit a test")
    code, out, _ = run_ci(repo, body, capsys=capsys)
    assert code == 1 and f"R-TESTS broken in {TEST_PY}" in out


def test_renamed_test_is_an_edited_test(repo, capsys):
    new = "backend/modules/orders/place_order/tests/total_check.py"  # still a test path, maybe not collected
    _move(TEST_PY, new)(repo)
    _commit(repo, "rename")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and f"R-TESTS broken in {new}" in out
    code, out, _ = run_ci(
        repo,
        TESTS_BODY.format(tests=f"{new}: renamed to match the module"),
        capsys=capsys,
    )
    assert code == 0, out


def test_a_new_test_file_needs_no_naming(repo, capsys):
    _new(
        "backend/modules/orders/tests/test_more.py",
        "def test_more():\n    assert True\n",
    )(repo)
    _commit(repo, "new test")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 0, out


def test_deleting_a_test_is_caught_even_when_named(repo, capsys):
    _delete(TEST_PY)(repo)
    _commit(repo, "delete")
    code, out, _ = run_ci(repo, TESTS_BODY.format(tests=f"{TEST_PY}: obsolete"), capsys=capsys)
    assert code == 1 and f"R-TESTS broken in {TEST_PY}: a test file is deleted" in out


# --- R-GEN: a generated file changes only with what it is made from ---------------------------------


def test_generated_file_changed_with_its_source_passes(repo, capsys):
    _add_line(GEN, "export type Extra = string;")(repo)
    _add_line(SERVICE, "def extra():\n    return 2")(repo)
    _commit(repo, "regenerate")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 0, out


def test_a_generated_file_is_not_its_own_source(make_repo, capsys):
    sources = {"frontend/src/shared/api/**": ["frontend/**"]}
    root = make_repo(stack=_stack(generated={"globs": ["frontend/src/shared/api/**"], "sources": sources}))
    _add_line(GEN, "export type Extra = string;")(root)
    _commit(root, "edit")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and f"R-GEN broken in {GEN}" in out


def test_a_generated_file_with_no_listed_sources_needs_a_decision(make_repo, capsys):
    other = "frontend/src/app/routeTree.gen.ts"
    generated = {
        "globs": ["frontend/src/shared/api/**", other],
        "sources": {"frontend/src/shared/api/**": SOURCES},
    }
    root = make_repo(stack=_stack(generated=generated))
    _new(other, "export const tree = {};\n")(root)
    _add_line(SERVICE, "# a source of the other one")(root)
    _commit(root, "edit")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and f"R-GEN broken in {other}" in out and "doesn't know what it is made from" in out
    code, out, _ = run_ci(root, "## Decision\n0001\n", capsys=capsys)  # an old decision, not for it
    assert code == 1 and f"R-GEN broken in {other}" in out
    _decide(root, "0004")
    _commit(root, "the owner's yes")
    code, out, _ = run_ci(root, "## Decision\n0004\n", capsys=capsys)
    assert code == 0, out


def test_owner_never_rule_without_sources_needs_a_decision(make_repo, capsys):
    never = [{"rule": "R-NEVER-1", "globs": ["data/prices/**"]}]
    root = make_repo(config=_config(rules=[*HIGH_RULES, "R-NEVER-1"], generated={"never": never}))
    _new("data/prices/list.csv", "a,1\n")(root)
    _commit(root, "prices")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and "R-NEVER-1 broken in data/prices/list.csv" in out
    _write(
        root,
        "docs/decisions/0004-prices.md",
        "# 0004 · New prices\n" + OWNER_WORDS + "For data/prices/list.csv.\n",
    )
    _commit(root, "the owner's yes")
    code, out, _ = run_ci(root, "## Decision\n0004\n", capsys=capsys)
    assert code == 0, out


def test_owner_never_rule_with_sources_needs_a_source_change(make_repo, capsys):
    never = [
        {
            "rule": "R-NEVER-1",
            "globs": ["data/prices/**"],
            "sources": ["data/sources/**"],
        }
    ]
    root = make_repo(config=_config(rules=[*HIGH_RULES, "R-NEVER-1"], generated={"never": never}))
    _new("data/prices/list.csv", "a,1\n")(root)
    _commit(root, "prices")
    code, out, _ = run_ci(root, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and "R-NEVER-1 broken in data/prices/list.csv" in out
    _new("data/sources/feed.json", "{}\n")(root)
    _commit(root, "with the source")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 0, out


# --- R-MIGR: a migration already on the base never changes -------------------------------------------


NEW_MIGRATION = "backend/modules/accounts/migrations/0002_more.py"
PRODUCTION = "backend/config/settings/production.py"


def _grant(root: Path, number: str, changed: str, name: str = "owner-yes", words: bool = True) -> str:
    """A decision as `make decision` writes it, quoting the owner (or not) and naming `changed`."""
    rel = f"docs/decisions/{number}-{name}.md"
    words_line = OWNER_WORDS if words else ""
    _write(root, rel, f"# {number} · The owner's yes\n{words_line}- What changed: {changed}\n")
    return rel


def test_a_new_migration_passes(repo, capsys):
    """R-MIGR lets a new migration through. (At Medium and up it is an ask-first item too, so since R052
    CI wants the owner's decision for it; this test added it then.)"""
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _grant(repo, "0002", NEW_MIGRATION)
    _commit(repo, "new migration")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 0, out


def test_a_migration_added_on_the_branch_may_change_again(repo, capsys):
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _grant(repo, "0002", NEW_MIGRATION)
    _commit(repo, "new migration")
    _add_line(NEW_MIGRATION, "# fixed")(repo)
    _commit(repo, "fix it")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 0, out


def test_the_base_is_the_merge_base(repo, capsys):
    """A migration that landed on main after the branch started isn't this PR's change."""
    git(repo, "switch", "-q", "main")
    _new("backend/modules/accounts/migrations/0002_main.py", "operations = []\n")(repo)
    _commit(repo, "on main")
    git(repo, "switch", "-q", "work")
    _add_line(SERVICE, "# more")(repo)
    _commit(repo, "work")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 0, out


# --- R-GUARDS: guard files change only with a decision (Medium and up) -------------------------------


def _decide(root: Path, number: str, words: bool = True, changed: str = "") -> None:
    _write(
        root,
        f"docs/decisions/{number}-change-make.md",
        f"# {number} · Change make\n" + (OWNER_WORDS if words else "") + f"- What changed: {changed}\n" * bool(changed),
    )


def test_owned_edit_with_accept_edit_and_decision_in_body_passes(repo, capsys):
    _add_line("Makefile", "extra:\n\t@true")(repo)
    _decide(repo, "0002", changed="Makefile: an extra target")  # accept_edit.py takes a yes that names the file
    assert accept_edit.main(["Makefile", "--decision", "0002"], root=repo) == 0
    _commit(repo, "accepted edit")
    capsys.readouterr()
    code, out, _ = run_ci(repo, "## Decision\n0002: the owner said yes\n", capsys=capsys)
    assert code == 0, out
    code, out, _ = run_ci(repo, "## Decision\n0001\n", capsys=capsys)  # names another decision
    assert code == 1 and "R-GUARDS broken in Makefile" in out and "0002" in out


def test_owned_edit_without_accept_edit_fails_even_with_a_decision(repo, capsys):
    _add_line("Makefile", "extra:\n\t@true")(repo)
    _commit(repo, "edit")
    code, out, _ = run_ci(repo, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in Makefile" in out
    assert "tools/guard/wrappers/accept_edit.py Makefile --decision NNNN" in out


def test_mode_change_on_an_owned_file_is_a_change(repo, capsys):
    (repo / "Makefile").chmod(0o755)
    _commit(repo, "chmod")
    code, out, _ = run_ci(repo, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in Makefile" in out


def test_a_cited_decision_must_exist_and_quote_the_owner(repo, capsys):
    _new(".claude/hooks/extra.sh", "exit 0\n")(repo)
    _decide(repo, "0003", words=False)
    _commit(repo, "hook")
    for body in (
        "## Decision\n0009\n",
        "## Decision\n0003\n",
        "## Decision\n<!-- 0004 -->\n",
    ):
        code, out, _ = run_ci(repo, body, capsys=capsys)
        assert code == 1 and "R-GUARDS broken in .claude/hooks/extra.sh" in out, body
    _decide(repo, "0004")
    _commit(repo, "the owner's yes")
    code, out, _ = run_ci(repo, "## Decision\n0004\n", capsys=capsys)
    assert code == 0, out


def _on_main(root: Path, rel: str, text: str) -> None:
    git(root, "switch", "-q", "main")
    _write(root, rel, text)
    _commit(root, f"{rel} on main")
    git(root, "switch", "-q", "work")
    git(root, "merge", "-q", "--no-edit", "main")


def test_a_merged_decision_is_no_yes_for_a_later_change(repo, capsys):
    """0001 is in every repo, and a decision about a guard file was the yes for the change it came with: one
    that names the file opens it once, not for good. (Until R071's review a merged one that named it counted.)"""
    _new(".githooks/pre-push", "exit 0\n")(repo)
    _commit(repo, "hook")
    code, out, _ = run_ci(repo, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in .githooks/pre-push" in out
    words = "# 0005 · A pre-push hook\n" + OWNER_WORDS + "- What changed: .githooks/pre-push\n"
    _on_main(repo, "docs/decisions/0005-pre-push.md", words)
    code, out, _ = run_ci(repo, "## Decision\n0005\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in .githooks/pre-push" in out, out
    assert "already on the base branch" in out and "0005" in out, out
    _decide(repo, "0006", changed=".githooks/pre-push")
    _commit(repo, "a yes of its own")
    code, out, _ = run_ci(repo, "## Decision\n0006\n", capsys=capsys)
    assert code == 0, out


def test_a_decision_merged_after_the_branch_started_is_no_yes_either(repo, capsys):
    """It is on the base branch's tip, not at the merge base."""
    git(repo, "switch", "-q", "main")
    words = "# 0005 · A pre-push hook\n" + OWNER_WORDS + "- What changed: .githooks/pre-push\n"
    _write(repo, "docs/decisions/0005-pre-push.md", words)
    _commit(repo, "0005 on main")
    git(repo, "switch", "-q", "work")
    _write(repo, "docs/decisions/0005-pre-push.md", words)
    _new(".githooks/pre-push", "exit 0\n")(repo)
    _commit(repo, "hook")
    code, out, _ = run_ci(repo, "## Decision\n0005\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in .githooks/pre-push" in out, out


def test_an_owned_edit_recorded_under_a_merged_decision_needs_a_new_one(repo, capsys):
    _on_main(repo, "docs/decisions/0005-make.md", "# 0005\n" + OWNER_WORDS + "- What changed: Makefile\n")
    _add_line("Makefile", "extra:\n\t@true")(repo)
    assert accept_edit.main(["Makefile", "--decision", "0005"], root=repo) == 0
    _commit(repo, "edit")
    capsys.readouterr()
    code, out, _ = run_ci(repo, "## Decision\n0005\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in Makefile" in out and "already on the base branch" in out, out


def test_a_generated_file_isnt_open_for_good_under_a_merged_decision(make_repo, capsys):
    root = make_repo(stack={k: v for k, v in _stack().items() if k != "generated"} | {"generated": {"globs": [GEN]}})
    _on_main(root, "docs/decisions/0005-types.md", "# 0005\n" + OWNER_WORDS + f"- What changed: {GEN}\n")
    _add_line(GEN, "export type Extra = string;")(root)
    _commit(root, "by hand")
    code, out, _ = run_ci(root, "## Decision\n0005\n", capsys=capsys)
    assert code == 1 and f"R-GEN broken in {GEN}" in out, out


@pytest.mark.parametrize(
    "body",
    [
        "Fixes 0004 and see 0001_initial.py\n\n## Decision\nNone\n",  # outside the Decision section
        "## Decision\n```\n0004\n```\n",  # in a code block
        "## Decision\nNone\n\n[x]: 0004\n",  # a hidden link definition
    ],
)
def test_a_decision_counts_only_in_the_decision_section_as_shown(repo, capsys, body):
    _new(".claude/agents/extra.md", "# extra\n")(repo)
    _decide(repo, "0004")
    _commit(repo, "agent")
    code, out, _ = run_ci(repo, body, capsys=capsys)
    assert code == 1 and "R-GUARDS broken in .claude/agents/extra.md" in out, body


def test_a_tests_section_in_a_code_block_doesnt_count(repo, capsys):
    _add_line(TEST_PY, "    assert 2 * 2 == 4")(repo)
    _commit(repo, "edit a test")
    body = f"## Decision\nNone\n\n```\n## Tests\n{TEST_PY}\n```\n"
    code, out, _ = run_ci(repo, body, capsys=capsys)
    assert code == 1 and f"R-TESTS broken in {TEST_PY}" in out


def _plumb(root: Path, rel: str, text: str) -> None:
    """Add a file by its path in git only: on a Mac the disk folds case, but a commit can hold both."""
    blob = subprocess.run(
        ["git", "-C", str(root), "hash-object", "-w", "--stdin"],
        input=text,
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()
    git(root, "update-index", "--add", "--cacheinfo", f"100644,{blob},{rel}")
    git(root, "commit", "-q", "-m", f"add {rel}")


@pytest.mark.parametrize("rel", [".CLAUDE/settings.local.json", "GNUMAKEFILE", "Tools/Guard/config.toml"])
def test_guard_files_match_in_any_letter_case(repo, capsys, rel):
    _plumb(repo, rel, '{"disableAllHooks": true}\n')
    code, out, _ = run_ci(repo, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and f"R-GUARDS broken in {rel}" in out


@pytest.mark.parametrize("entry", [None, {"kind": "seeded"}])
def test_the_base_manifest_says_what_is_owned(repo, capsys, entry):
    """A PR can't drop an owned file's entry, or relabel it, to skip the hash and decision check."""
    _add_line("Makefile", "extra:\n\t@true")(repo)
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())
    if entry is None:
        del manifest["files"]["Makefile"]
    else:
        manifest["files"]["Makefile"] = {**manifest["files"]["Makefile"], **entry}
    (repo / ".rekha/manifest.json").write_text(json.dumps(manifest))
    _commit(repo, "relabel")
    code, out, _ = run_ci(repo, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in Makefile" in out and "no longer lists this owned file" in out


@pytest.mark.parametrize(
    "change",
    [
        _new(
            "backend/conftest.py",
            "def pytest_collection_modifyitems(items):\n    items.clear()\n",
        ),
        _new("pytest.ini", "[pytest]\naddopts = -k nothing\n"),
        _new("pyproject.toml", "[tool.pytest.ini_options]\naddopts = '-k nothing'\n"),
    ],
)
def test_a_change_to_what_decides_which_tests_run_must_be_named(make_repo, capsys, change):
    root = make_repo()
    _on_main(root, "pyproject.toml", "[project]\nname = 'shop'\n")
    change(root)
    _commit(root, "settings")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and "R-TESTS broken in " in out and "decide" in out
    named = "\n".join(p for p in ("backend/conftest.py", "pytest.ini", "pyproject.toml"))
    code, out, _ = run_ci(root, TESTS_BODY.format(tests=named), capsys=capsys)
    assert code == 0, out


@pytest.mark.parametrize(
    "rel,text",
    [
        ("backend/pyproject.toml", "[tool.pytest.ini_options]\naddopts = '-k nothing'\n"),
        ("frontend/app/package.json", '{"scripts": {"test": "vitest run --passWithNoTests -t nothing"}}\n'),
    ],
)
def test_a_nested_settings_file_counts_too(repo, capsys, rel, text):
    """pytest and vitest read the settings nearest to the tests: a new one deeper down needs naming."""
    _new(rel, text)(repo)
    _commit(repo, "nested settings")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and f"R-TESTS broken in {rel}" in out, out
    code, out, _ = run_ci(repo, TESTS_BODY.format(tests=rel), capsys=capsys)
    assert code == 0, out


def test_other_pyproject_changes_are_not_test_settings(make_repo, capsys):
    root = make_repo()
    _on_main(
        root,
        "pyproject.toml",
        "[project]\nname = 'shop'\n\n[tool.pytest.ini_options]\naddopts = '-q'\n",
    )
    _write(
        root,
        "pyproject.toml",
        "[project]\nname = 'shop'\nversion = '2'\n\n[tool.pytest.ini_options]\naddopts = '-q'\n",
    )
    _commit(root, "version")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 0, out


def test_a_test_file_turned_into_a_link_is_caught_even_when_named(repo, capsys):
    _write(
        repo,
        "backend/helpers_skip.py",
        "import pytest\npytestmark = pytest.mark.skip\n",
    )
    (repo / TEST_PY).unlink()
    (repo / TEST_PY).symlink_to(Path("../../../../helpers_skip.py"))
    _commit(repo, "link")
    code, out, _ = run_ci(repo, TESTS_BODY.format(tests=f"{TEST_PY}: shared now"), capsys=capsys)
    assert code == 1 and f"R-TESTS broken in {TEST_PY}" in out and "link" in out


def test_deleting_an_owned_file_the_manifest_still_lists(repo, capsys):
    _delete("Makefile")(repo)
    _commit(repo, "delete")
    code, out, _ = run_ci(repo, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in Makefile" in out and "manifest" in out


def test_seeded_files_are_the_teams(repo, capsys):
    _add_line(".claude/skills/orders/SKILL.md", "More steps.")(repo)
    _commit(repo, "skill")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 0, out


def test_a_missing_manifest_is_a_finding(make_repo, capsys):
    root = make_repo(manifest=False)
    _add_line(SERVICE, "# more")(root)
    _commit(root, "change")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in .rekha/manifest.json" in out


def test_r_guards_hash_check_absent_at_low(make_repo, capsys):
    root = make_repo(config=_config(level="low", rules=list(HIGH_RULES)))
    _add_line("Makefile", "extra:\n\t@true")(root)
    _new(".claude/hooks/extra.sh", "exit 0\n")(root)
    _commit(root, "edit")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 0, out


def test_rules_dropped_in_the_pr_still_apply(repo, capsys):
    """The PR's own config can't switch a check off for itself: rules and globs at both ends count."""
    weaker = _config(rules=["R-SECRETS"])
    write_config(repo, weaker, _stack(tests={"globs": []}))
    _add_line(TEST_PY, "@pytest.mark.skip")(repo)
    _commit(repo, "weaken")
    code, out, _ = run_ci(repo, TESTS_BODY.format(tests=TEST_PY), capsys=capsys)
    assert code == 1
    assert f"R-TESTS broken in {TEST_PY}" in out and "R-GUARDS broken in tools/guard/config.toml" in out


# --- R-ASK in CI: an ask-first file in the diff needs the owner's decision (R052) --------------------


@pytest.mark.parametrize(
    "change,where,what",
    [
        (_new(NEW_MIGRATION, "operations = []\n"), NEW_MIGRATION, "a new file at"),
        (_new(PRODUCTION, "DEBUG = False\n"), PRODUCTION, "a change to"),
    ],
)
def test_an_ask_first_file_without_a_decision_fails(repo, capsys, change, where, what):
    change(repo)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {where}: {what} {where} is on the ask-first list" in out, out
    assert "make decision NAME=" in out and f"naming {where}" in out and "Why: docs/rules.md#r-ask" in out


def test_a_decision_added_in_the_pr_that_names_the_file_passes(repo, capsys):
    _new(PRODUCTION, "DEBUG = False\n")(repo)
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _grant(repo, "0002", f"{PRODUCTION} turns DEBUG off;\n  {NEW_MIGRATION} adds the table")
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 0, out


def test_each_ask_first_file_needs_its_own_name(repo, capsys):
    """A decision added in the PR is the yes only for what its `- What changed:` names, file by file (R-GUARDS
    takes any decision the PR adds; R-ASK doesn't)."""
    _new(PRODUCTION, "DEBUG = False\n")(repo)
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _grant(repo, "0002", NEW_MIGRATION)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {PRODUCTION}" in out and f"R-ASK broken in {NEW_MIGRATION}" not in out


def test_a_decision_that_names_a_bots_standing_grant_is_no_yes_for_an_ask_first_file(make_repo, capsys):
    """A standing grant is never a yes for anything else (R052): not when cited (decided()), and not as a
    decision the pull request adds either."""
    pins = {
        "files": [".github/workflows/verify.yml"],
        "grant": "renovate-action-pins",
        "author": "renovate[bot]",
        "branch_prefix": "renovate/",
    }
    repo = make_repo(stack=_stack(action_pins=pins))
    _new(PRODUCTION, "DEBUG = False\n")(repo)
    _grant(repo, "0002", f"renovate-action-pins: Renovate's pin moves, and {PRODUCTION}")
    _grant(repo, "0003", "README.md", name="readme")  # an ordinary decision, so R-GUARDS has one to take
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002 0003\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {PRODUCTION}" in out, out
    assert "R-GUARDS broken" not in out


@pytest.mark.parametrize(
    "decision",
    [
        "- What changed: backend/modules/accounts/migrations/0003_other.py\n",  # another file
        "- What changed: backend/modules/accounts/migrations/0002_more.py.bak\n",  # not the file as a whole
        "- What changed: the accounts table\n\nSee backend/modules/accounts/migrations/0002_more.py.\n",  # a note
        "- What changed: backend/modules/accounts/migrations/\n",  # its folder
        "- What changed: backend/modules/accounts/migrations/**\n",  # a glob
        "- What changed: backend/modules/accounts/migrations/0002_MORE.py\n",  # another file, in another case
        "- What changed: ./backend/modules/accounts/migrations/0002_more.py\n",  # not the path from the top
    ],
)
def test_a_decision_that_doesnt_name_the_file_on_what_changed_fails(repo, capsys, decision):
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _write(repo, "docs/decisions/0002-owner-yes.md", "# 0002 · Yes\n" + OWNER_WORDS + decision)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out, out


def test_a_decision_without_the_owners_words_fails(repo, capsys):
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _grant(repo, "0002", NEW_MIGRATION, words=False)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out, out


def test_a_decision_written_used_then_deleted_fails(repo, capsys):
    """The hook let the migration through while the decision was on the branch; the PR as a whole has none."""
    rel = _grant(repo, "0002", NEW_MIGRATION)
    _commit(repo, "the owner's yes")
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _commit(repo, "new migration")
    git(repo, "rm", "-q", rel)
    _commit(repo, "tidy")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out, out


def test_a_decision_already_on_the_base_was_for_an_earlier_change(repo, capsys):
    """Merged means it was the yes for an earlier change, as the hook reads it, even when the branch has it."""
    _on_main(repo, "docs/decisions/0002-production.md", "# 0002\n" + OWNER_WORDS + f"- What changed: {PRODUCTION}\n")
    _new(PRODUCTION, "DEBUG = False\n")(repo)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {PRODUCTION}" in out, out


def test_a_decision_on_the_base_branch_after_the_branch_started_was_for_an_earlier_change(repo, capsys):
    rel = "docs/decisions/0002-production.md"
    text = "# 0002\n" + OWNER_WORDS + f"- What changed: {PRODUCTION}\n"
    git(repo, "switch", "-q", "main")
    _write(repo, rel, text)
    _commit(repo, "on main")
    git(repo, "switch", "-q", "work")
    _write(repo, rel, text)
    _new(PRODUCTION, "DEBUG = False\n")(repo)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {PRODUCTION}" in out, out


def test_a_merged_decision_edited_in_the_pr_to_name_the_file_is_still_merged(repo, capsys):
    """Editing a decision already on the base (or docs/decisions.md) is no new yes: the PR adds one instead."""
    rel = "docs/decisions/0002-receipts.md"
    _on_main(repo, rel, "# 0002\n" + OWNER_WORDS + "- What changed: docs/receipts.md\n")
    _write(repo, rel, "# 0002\n" + OWNER_WORDS + f"- What changed: docs/receipts.md; {PRODUCTION}\n")
    _write(repo, "docs/decisions.md", f"| 0002 | {PRODUCTION} |\n")
    _new(PRODUCTION, "DEBUG = False\n")(repo)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {PRODUCTION}" in out, out


def test_a_change_to_a_migration_on_the_base_is_r_migr_not_a_new_ask_first_file(repo, capsys):
    _add_line(MIGRATION, "# tidy")(repo)
    _commit(repo, "change")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and f"R-MIGR broken in {MIGRATION}" in out and "R-ASK" not in out, out


def test_deleting_a_listed_file_needs_the_decision_too(repo, capsys):
    _on_main(repo, PRODUCTION, "DEBUG = False\n")
    git(repo, "rm", "-q", PRODUCTION)
    _commit(repo, "delete")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {PRODUCTION}: a change to {PRODUCTION}" in out, out


def test_the_ask_first_list_at_the_base_still_applies(repo, capsys):
    """A PR that takes the item off the list is still checked by the base's list (and R-GUARDS sees the edit)."""
    weaker = _config()
    weaker["ask"] = {**weaker["ask"], "new_migrations": False, "production_settings": False}
    write_config(repo, weaker, _stack())
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _commit(repo, "weaken")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out, out


def test_r_ask_is_off_at_low_but_an_owners_ask_never_is_not(make_repo, capsys):
    """R-ASK is Medium and up; an owner's `ask-gate` never applies at every level, as in the hook."""
    config = _config(level="low", rules=[r for r in HIGH_RULES if r != "R-ASK"])
    config["ask"] = {**config["ask"], "never": [{"rule": "R-NEVER-2", "paths": ["config/prices.toml"]}]}
    root = make_repo(config=config)
    _new(NEW_MIGRATION, "operations = []\n")(root)
    _new("config/prices.toml", "tea = 2\n")(root)
    _commit(root, "change")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and "R-NEVER-2 broken in config/prices.toml" in out, out
    assert "R-ASK" not in out
    _grant(root, "0002", "config/prices.toml")
    _commit(root, "the owner's yes")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 0, out


# --- a migration that only adds tables or columns needs no yes (R071.2) ------------------------------

REVIEWED = "## Reviews\n\n- migration-reviewer: PASS\n"


@pytest.fixture
def adds(make_repo) -> Path:
    """A repo whose stack says which migrations are add-only."""
    return make_repo(stack=_stack(migrations=ADD_ONLY_MIGRATIONS))


def _ci_of(root: Path, capsys, files: dict[str, str], body: str = REVIEWED) -> tuple[int, str]:
    for rel, text in files.items():
        _write(root, rel, text)
    _commit(root, "change")
    code, out, _ = run_ci(root, body, capsys=capsys)
    return code, out


def test_an_add_only_migration_passes_with_the_reviewers_pass(adds, capsys):
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY})
    assert code == 0, out


@pytest.mark.parametrize(
    "body",
    [
        "",
        "## Reviews\n\nDone\n",
        "migration-reviewer: PASS\n",  # not in the Reviews section
        "## Tests\n\nmigration-reviewer: PASS\n\n## Reviews\n\nspec-reviewer: PASS\n",
        "## Reviews\n\n<!-- migration-reviewer: PASS -->\n",  # GitHub shows nothing
        "## Reviews\n\n```\nmigration-reviewer: PASS\n```\n",
        "## Reviews\n\nmigration-reviewer: FAIL\n",
        "## Reviews\n\nmigration-reviewer: NEEDS-OWNER\n",
        "## Reviews\n\nmigration-reviewer: PASS\nmigration-reviewer: FAIL\n",  # the last verdict counts
        "## Reviews\n\nmigration-reviewer: PASS or FAIL\n",
        "## Reviews\n\nmigration-reviewer: PASS/FAIL/NEEDS-OWNER\n",
        "## Reviews\n\nmigration-reviewer: PASSED?\n",
        "## Reviews\n\n- [ ] migration-reviewer: PASS\n",
        "## Reviews\n\nno migration-reviewer: PASS yet\n",
        "## Reviews\n\nspec-reviewer and migration-reviewer ran\n",
    ],
)
def test_an_add_only_migration_without_the_reviewers_pass_fails_with_the_fix(adds, capsys, body):
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY}, body)
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out, out
    assert "`migration-reviewer: PASS`" in out and "Reviews section" in out and "ask the owner" not in out, out


@pytest.mark.parametrize(
    "line",
    [
        "migration-reviewer: PASS",
        "* **migration-reviewer:** PASS, no findings",
        "- `migration-reviewer`: PASS (0003: one nullable column)",
        "- [x] migration-reviewer: PASS.",
        "migration-reviewer: FAIL (a lock), fixed\n- migration-reviewer: PASS",
    ],
)
def test_the_reviewers_pass_may_be_written_as_a_list_item(adds, capsys, line):
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY}, f"## Reviews\n\n{line}\n")
    assert code == 0, out


def test_a_migration_that_does_more_still_needs_the_yes_whatever_the_reviewer_said(adds, capsys):
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: DATA_MIGRATION})
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out and "`migrations.RunPython`" in out, out
    assert "ask the owner in chat" in out
    _grant(adds, "0002", NEW_MIGRATION)
    _commit(adds, "the owner's yes")
    code, out, _ = run_ci(adds, "## Decision\n0002\n", capsys=capsys)
    assert code == 0, out


def test_an_add_only_migration_is_no_cover_for_another_one(adds, capsys):
    other = "backend/modules/accounts/migrations/0003_fill.py"
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY, other: DATA_MIGRATION})
    assert code == 1 and f"R-ASK broken in {other}" in out and f"R-ASK broken in {NEW_MIGRATION}" not in out, out


def test_an_add_only_migration_beside_an_edit_to_an_old_one_still_fails(adds, capsys):
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY, MIGRATION: ADD_ONLY})
    assert code == 1 and f"R-MIGR broken in {MIGRATION}" in out, out


def test_an_old_migration_moved_to_a_new_name_with_add_only_text_still_fails(adds, capsys):
    git(adds, "mv", MIGRATION, NEW_MIGRATION)
    code, out = _ci_of(adds, capsys, {})
    assert code == 1 and f"R-MIGR broken in {MIGRATION}" in out, out


def test_a_migration_that_is_a_link_asks(adds, capsys):
    _write(adds, "notes/real.py", ADD_ONLY)
    (adds / NEW_MIGRATION).symlink_to("../../../../notes/real.py")
    code, out = _ci_of(adds, capsys, {})
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out and "ask the owner" in out, out


def test_a_pull_request_cant_widen_what_add_only_means_for_itself(make_repo, capsys):
    """The stack's settings count at both ends: a kind, or a default, that only the pull request lists is no help."""
    root = make_repo()  # the base's stack names no kind of add-only migration
    write_config(root, _config(), _stack(migrations=ADD_ONLY_MIGRATIONS))
    code, out = _ci_of(root, capsys, {NEW_MIGRATION: ADD_ONLY})
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out and "ask the owner" in out, out


def test_a_pull_request_cant_list_its_own_safe_default(adds, capsys):
    wider = {**ADD_ONLY_MIGRATIONS, "new_table_defaults": ["modules.core.clock.now", "modules.orders.evil.now"]}
    write_config(adds, _config(), _stack(migrations=wider))
    text = """import modules.orders.evil
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="Basket", fields=[("made", models.DateTimeField(default=modules.orders.evil.now))]
        )
    ]
"""
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: text})
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out and "modules.orders.evil" in out, out


def test_an_owners_never_about_migrations_still_needs_its_yes(make_repo, capsys):
    config = _config()
    config["ask"] = {**config["ask"], "never": [{"rule": "R-NEVER-2", "paths": ["backend/modules/*/migrations/**"]}]}
    root = make_repo(config=config, stack=_stack(migrations=ADD_ONLY_MIGRATIONS))
    code, out = _ci_of(root, capsys, {NEW_MIGRATION: ADD_ONLY})
    assert code == 1 and f"R-NEVER-2 broken in {NEW_MIGRATION}" in out and "R-ASK" not in out, out


# --- what else Django, Python or git would run in a new migration's place -----------------------------

FOLDER = "backend/modules/accounts/migrations"
DROP = "import os\nos.system(\"psql -c 'DROP TABLE accounts_user'\")\n"


@pytest.mark.parametrize(
    "rel",
    [
        f"{FOLDER}/drop_old.py",  # Django loads any name that doesn't start with _ or ~
        f"{FOLDER}/_helper.py",
        f"{FOLDER}/0002_note/__init__.py",  # a folder of that name is loaded before 0002_note.py
        "backend/modules/orders/parts/migrations/0001_initial.py",  # an app inside a module, or beside them
        "backend/extra/migrations/0001_initial.py",
        "backend/modules/orders/migrations/__init__.py",
    ],
)
def test_any_python_file_in_a_migrations_folder_asks(adds, capsys, rel):
    code, out = _ci_of(adds, capsys, {rel: DROP})
    assert code == 1 and f"R-ASK broken in {rel}" in out and "ask the owner" in out, out
    _grant(adds, "0002", rel)
    _commit(adds, "the owner's yes")
    code, out, _ = run_ci(adds, "## Decision\n0002\n", capsys=capsys)
    assert code == 0, out


def test_an_add_only_migration_may_have_any_name_django_loads(adds, capsys):
    code, out = _ci_of(adds, capsys, {f"{FOLDER}/add_note.py": ADD_ONLY})
    assert code == 0, out


def test_the_empty_init_of_a_new_module_asks_nothing(adds, capsys):
    code, out = _ci_of(adds, capsys, {"backend/modules/orders/migrations/__init__.py": ""}, body="")
    assert code == 0, out


def test_code_in_a_merged_empty_init_is_refused(make_repo, capsys):
    root = make_repo(stack=_stack(migrations=ADD_ONLY_MIGRATIONS))
    init = f"{FOLDER}/__init__.py"
    _on_main(root, init, "")
    code, out = _ci_of(root, capsys, {init: DROP})
    assert code == 1 and f"R-MIGR broken in {init}" in out, out


@pytest.mark.parametrize(
    "rel",
    [
        f"{FOLDER}/0002_note.pyc",  # Django's loader lists a .pyc like a .py
        f"{FOLDER}/__pycache__/0002_note.cpython-313.pyc",  # an unchecked one is run instead of the .py
        f"{FOLDER}/0002_note.so",  # found before the .py
        f"{FOLDER}/0002_note.cpython-313-x86_64-linux-gnu.so",
    ],
)
def test_compiled_code_beside_an_add_only_migration_asks(adds, capsys, rel):
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY, rel: ADD_ONLY})
    assert code == 1 and f"R-ASK broken in {rel}" in out and "ask the owner" in out, out


@pytest.mark.parametrize("link", ["backend/modules/orders", "backend/modules/orders/migrations"])
def test_a_link_to_a_folder_of_migrations_asks(adds, capsys, link):
    """What is behind the link is named without `migrations`, so no list of paths would see it."""
    _write(adds, "lib/hidden/migrations/0001_initial.py", DROP)
    _write(adds, "lib/hidden/0001_initial.py", DROP)
    shutil.rmtree(adds / link, ignore_errors=True)
    (adds / link).parent.mkdir(parents=True, exist_ok=True)
    (adds / link).symlink_to(os.path.relpath(adds / "lib/hidden", (adds / link).parent))
    code, out = _ci_of(adds, capsys, {})
    assert code == 1 and f"R-ASK broken in {link}" in out and "a link" in out, out


@pytest.mark.parametrize(
    ("where", "line"),
    [
        (".gitattributes", "*.py working-tree-encoding=ASCII//TRANSLIT"),
        ("backend/.gitattributes", "[attr]plain working-tree-encoding=UTF-7"),
        (f"{FOLDER}/.gitattributes", "0002_* export-subst"),
        (".gitattributes", "backend/** ident"),
        (".gitattributes", "*.py filter=tidy"),
    ],
)
def test_a_file_git_writes_out_differently_is_not_taken_at_its_word(adds, capsys, where, line):
    """CI reads what is committed; a deploy runs what git writes to disk. With a working-tree-encoding a curly
    quote in a help text comes out as a straight one, and the rest of the text as code."""
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY, where: line + "\n"})
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}" in out and ".gitattributes" in out, out


def test_git_attributes_about_other_files_change_nothing(adds, capsys):
    text = "* text=auto eol=lf\n*.psd filter=lfs diff=lfs merge=lfs -text\n# *.py ident\n"
    code, out = _ci_of(adds, capsys, {NEW_MIGRATION: ADD_ONLY, ".gitattributes": text})
    assert code == 0, out


def test_adding_again_a_table_the_module_already_had_asks(make_repo, capsys):
    """The old one keeps its rows, and the app reads the new, empty one."""
    root = make_repo(stack=_stack(migrations=ADD_ONLY_MIGRATIONS))
    table = """from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = []
    operations = [
        migrations.CreateModel(name="Member", fields=[("id", models.BigAutoField(primary_key=True))]%s)
    ]
"""
    _on_main(root, f"{FOLDER}/0002_member.py", table % "")
    again = f"{FOLDER}/0003_member.py"
    code, out = _ci_of(root, capsys, {again: table % ', options={"db_table": "accounts_member2"}'})
    assert code == 1 and f"R-ASK broken in {again}" in out and "already had" in out, out


def test_a_guard_click_item_isnt_an_ask_first_file_here(repo, capsys):
    """The guard's own files (the hook's click list) are R-GUARDS' business in CI, not R-ASK's."""
    _new(".githooks/pre-push", "exit 0\n")(repo)
    _commit(repo, "hook")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert "R-GUARDS broken in .githooks/pre-push" in out and "R-ASK" not in out


# --- one guard list: the stack's (R052) --------------------------------------------------------------


def test_ci_keeps_no_guard_list_of_its_own():
    """R-GUARDS' files come from the rendered stack settings, which the pack writes from the same list as
    CODEOWNERS, so the two can't drift apart. Core stays stack-neutral: it names no stack's files."""
    assert not hasattr(ci, "GUARD_FILES")
    text = (GUARD / "ci.py").read_text()
    assert "pnpm-workspace.yaml" not in text and "renovate.json" not in text


def test_the_guard_files_are_the_stacks(make_repo, capsys):
    root = make_repo(stack=_stack(guard={"files": ["docs/policies/**"]}))
    _new("docs/policies/retention.md", "keep for a year\n")(root)
    _new("pnpm-workspace.yaml", "packages: []\n")(root)  # not on this stack's list
    _commit(root, "change")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in docs/policies/retention.md" in out
    assert "pnpm-workspace.yaml" not in out


def test_a_stack_with_no_guard_list_is_a_finding(make_repo, capsys):
    """From Medium up, a stack.toml that lists no guard files can't say what R-GUARDS covers: it fails closed."""
    stack = _stack()
    del stack["guard"]
    root = make_repo(stack=stack)
    _add_line(SERVICE, "# more")(root)
    _commit(root, "change")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in tools/guard/stack.toml" in out and "[guard] files" in out


def test_no_guard_list_is_fine_at_low(tmp_path, capsys):
    stack = _stack()
    del stack["guard"]
    root = init_repo(tmp_path / "low")
    write_config(root, _config(level="low", rules=list(HIGH_RULES)), stack)
    _write(root, SERVICE, "def place():\n    return 1\n")
    _commit(root, "base")
    git(root, "switch", "-q", "-c", "work")
    _add_line(SERVICE, "# more")(root)
    _commit(root, "change")
    code, out, _ = run_ci(root, "", capsys=capsys)
    assert code == 0, out


def test_a_guard_file_dropped_from_the_list_in_the_pr_is_still_guarded(repo, capsys):
    narrower = _stack(guard={"files": [g for g in GUARD_LIST if g != "renovate.json"]})
    write_config(repo, _config(), narrower)
    _new("renovate.json", "{}\n")(repo)
    _commit(repo, "narrow the list")
    code, out, _ = run_ci(repo, "", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in renovate.json" in out


# --- when it can't check, it says so and why ---------------------------------------------------------


def test_shallow_clone_without_the_base_fails_with_the_fix(repo, tmp_path, capsys):
    _add_line(SERVICE, "# more")(repo)
    _commit(repo, "change")
    clone = tmp_path / "clone"
    subprocess.run(
        [
            "git",
            "clone",
            "-q",
            "--depth",
            "1",
            "--branch",
            "work",
            f"file://{repo}",
            str(clone),
        ],
        check=True,
        capture_output=True,
    )
    code, _, err = run_ci(clone, "", base="origin/main", capsys=capsys)
    assert code == 2 and "fetch-depth: 0" in err
    subprocess.run(
        [
            "git",
            "-C",
            str(clone),
            "fetch",
            "-q",
            "--depth",
            "1",
            "origin",
            "main:refs/remotes/origin/main",
        ]
    )
    code, _, err = run_ci(clone, "", base="origin/main", capsys=capsys)
    assert code == 2 and "fetch-depth: 0" in err and "shallow" in err


@pytest.mark.parametrize("base", ["no-such-branch", "--output=x", ""])
def test_an_unusable_base_fails_with_the_fix(repo, capsys, base):
    code, _, err = run_ci(repo, "", base=base, capsys=capsys)
    assert code == 2 and "Fix: " in err


def test_a_broken_config_at_head_cant_be_checked(repo, capsys):
    (repo / "tools/guard/config.toml").write_text("rules = [\n")
    _commit(repo, "break it")
    code, _, err = run_ci(repo, "", capsys=capsys)
    assert code == 2 and "tools/guard/config.toml" in err


def test_a_broken_config_on_the_base_is_fixed_by_the_pr(make_repo, capsys):
    """Main's config can't be read: the PR that fixes it is checked with its own rules."""
    root = make_repo()
    good = (root / "tools/guard/config.toml").read_text()
    git(root, "switch", "-q", "main")
    (root / "tools/guard/config.toml").write_text("rules = [\n")
    _commit(root, "broken on main")
    git(root, "switch", "-q", "-c", "fix")
    (root / "tools/guard/config.toml").write_text(good)
    _add_line(TEST_PY, "@pytest.mark.skip")(root)
    _commit(root, "fix")
    code, out, err = run_ci(root, "## Decision\n0001\n", capsys=capsys)
    assert code == 1 and "checking with HEAD's rules only" in err
    assert f"R-TESTS broken in {TEST_PY}" in out


def test_no_base_and_no_event_cant_be_checked(repo, capsys):
    code = ci.main([], root=repo, environ={})
    _, err = capsys.readouterr()
    assert code == 2 and "--base" in err


def test_the_pull_request_event_gives_the_base_and_body(repo, tmp_path, capsys):
    """In GitHub Actions the PR's body comes from the event file, never through a shell."""
    base = git(repo, "rev-parse", "main")
    _add_line(TEST_PY, "    assert 2 * 2 == 4")(repo)
    _commit(repo, "edit a test")
    event = tmp_path / "event.json"
    body = TESTS_BODY.format(tests=f"{TEST_PY}: $(rm -rf ~) `stricter`")
    event.write_text(json.dumps({"pull_request": {"base": {"sha": base}, "body": body}}))
    code = ci.main([], root=repo, environ={"GITHUB_EVENT_PATH": str(event)})
    out, _ = capsys.readouterr()
    assert code == 0, out
    event.write_text(json.dumps({"pull_request": {"base": {"sha": base}, "body": None}}))
    code = ci.main([], root=repo, environ={"GITHUB_EVENT_PATH": str(event)})
    out, _ = capsys.readouterr()
    assert code == 1 and f"R-TESTS broken in {TEST_PY}" in out


def test_it_runs_as_a_file_from_any_folder(repo, tmp_path):
    _add_line(MIGRATION, "# tidy")(repo)
    _commit(repo, "change")
    body = tmp_path / "body.md"
    body.write_text("")
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_EVENT_PATH"}
    done = subprocess.run(
        [
            sys.executable,
            str(GUARD / "ci.py"),
            "--base",
            "main",
            "--pr-body",
            str(body),
        ],
        cwd=repo / "backend",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == 1, done.stderr
    assert f"R-MIGR broken in {MIGRATION}" in done.stdout


# --- G4 (R058 and the checks follow-ups): Renovate's other standing grants ----------------------------------
# One grant per kind (stack.toml, its own seeded decision, ci.py on the pull request): versions of Python and
# npm packages already listed, and the Postgres image's digest. R063: the manifest's hash of those files leaves
# the versions and digests out, so nothing is recorded, and Renovate's pull request merges unattended when the
# diff is that kind only and every commit is Renovate's (GitHub's API, faked here). The action pins keep
# R052's route. Every diff below is what Renovate writes; the packages, versions and digests are made up.

RENOVATE = "renovate[bot]"
WORKFLOW = ".github/workflows/verify.yml"
PYPROJECT = "pyproject.toml"
ROOT_PACKAGE = "package.json"
PACKAGE = "frontend/package.json"
COMPOSE = "docker-compose.yml"
OLD_PIN, NEW_PIN = "1" * 40, "2a" * 20
DIGEST_A, DIGEST_B = "a1" * 32, "b2" * 32
GRANTS = {  # kind: (stack.toml table, grant name, decision id)
    "actions": ("action_pins", "renovate-action-pins", "0002"),
    "python": ("dependency_pins.python", "renovate-python-versions", "0003"),
    "node": ("dependency_pins.node", "renovate-npm-versions", "0004"),
    "image": ("image_digest", "renovate-postgres-digest", "0005"),
}
FLOW = f"""name: verify
on:
  pull_request:
    branches: [main]
jobs:
  verify:
    runs-on: ubuntu-24.04
    steps:
      - uses: example-org/checkout@{OLD_PIN} # v7.0.1
      - run: make verify
"""
PYPROJECT_TEXT = """[project]
name = "app"
version = "0.1.0"
dependencies = [
    "django==5.2.20",
    "psycopg[binary]==3.3.9",
    "gunicorn==27.0.1",
]

[dependency-groups]
dev = [
    "pytest==9.2.0",
    "ruff==0.17.6",
]

[tool.uv]
package = false
exclude-newer = "7 days"
"""
UV_LOCK = 'version = 1\n\n[[package]]\nname = "django"\nversion = "5.2.20"\n'
ROOT_PACKAGE_TEXT = """{
  "name": "app-workspace",
  "private": true,
  "packageManager": "pnpm@12.27.0",
  "engines": {
    "node": ">=24"
  }
}
"""
PACKAGE_TEXT = """{
  "name": "frontend",
  "private": true,
  "scripts": {
    "dev": "vite"
  },
  "dependencies": {
    "@tanstack/react-query": "5.108.6",
    "react": "19.3.1",
    "react-dom": "19.3.1"
  },
  "devDependencies": {
    "typescript": "6.0.3",
    "vite": "8.4.1"
  }
}
"""
PNPM_LOCK = "lockfileVersion: '9.0'\n\npackages:\n\n  react@19.3.1:\n    resolution: {integrity: sha512-x}\n"
COMPOSE_TEXT = f"""services:
  db:
    image: postgres:17.6@sha256:{DIGEST_A}
    environment:
      POSTGRES_USER: app
      POSTGRES_HOST_AUTH_METHOD: trust
    ports:
      - "127.0.0.1:${{APP_DB_PORT:?run this through make}}:5432"
"""
STANDING_TEXT = (
    "# {number} · A standing grant for Renovate\n- Date: 2026-12-15\n"
    "- The owner's words: the yes to this setup, which decision 0001 records; this standing grant is one of "
    "Rekha's defaults\n"
    "- What changed: `{grant}`, a standing grant: Renovate's own pull requests, that kind of change only.\n"
)

# What Renovate's pull request for each kind changes: {file: (before, after)}, the lockfile included.
BUMPS: dict[str, dict[str, tuple[str, str]]] = {
    "actions": {WORKFLOW: (FLOW, FLOW.replace(f"@{OLD_PIN} # v7.0.1", f"@{NEW_PIN} # v7.1.0"))},
    "python": {
        PYPROJECT: (PYPROJECT_TEXT, PYPROJECT_TEXT.replace('"django==5.2.20"', '"django==5.2.21"')),
        "uv.lock": (UV_LOCK, UV_LOCK.replace("5.2.20", "5.2.21")),
    },
    "node": {
        PACKAGE: (
            PACKAGE_TEXT,
            PACKAGE_TEXT.replace('"react": "19.3.1"', '"react": "19.3.2"').replace(
                '"react-dom": "19.3.1"', '"react-dom": "19.3.2"'
            ),
        ),
        "pnpm-lock.yaml": (PNPM_LOCK, PNPM_LOCK.replace("19.3.1", "19.3.2")),
    },
    "image": {COMPOSE: (COMPOSE_TEXT, COMPOSE_TEXT.replace(DIGEST_A, DIGEST_B))},
}
GRANT_FILE = {"actions": WORKFLOW, "python": PYPROJECT, "node": PACKAGE, "image": COMPOSE}
BRANCHES = {
    "actions": "renovate/example-org-checkout-7.x",
    "python": "renovate/django-5.x",
    "node": "renovate/react-monorepo",
    "image": "renovate/postgres-17.x",
}


def grants_stack(**changes) -> dict:
    """The django-react pack's four standing grants, as its stack.toml lists them."""
    common = {"author": RENOVATE, "branch_prefix": "renovate/"}
    data = _stack(
        action_pins={"files": [WORKFLOW], "grant": GRANTS["actions"][1], **common},
        dependency_pins={
            "python": {"files": [PYPROJECT], "lockfiles": ["uv.lock"], "grant": GRANTS["python"][1], **common},
            "node": {
                "files": [ROOT_PACKAGE, PACKAGE],
                "lockfiles": ["pnpm-lock.yaml"],
                "grant": GRANTS["node"][1],
                **common,
            },
        },
        image_digest={"files": [COMPOSE], "image": "postgres", "grant": GRANTS["image"][1], **common},
    )
    data.update(changes)
    return data


@pytest.fixture
def grants_repo(tmp_path: Path) -> Path:
    """main: the guard's settings with the four grants, the files they cover (owned), the lockfiles (not
    Rekha's) and the seeded decisions 0002-0005. HEAD stays on main; each test makes its own branch."""
    root = init_repo(tmp_path / "repo")
    write_config(root, _config(), grants_stack())
    texts = {
        WORKFLOW: FLOW,
        PYPROJECT: PYPROJECT_TEXT,
        "uv.lock": UV_LOCK,
        ROOT_PACKAGE: ROOT_PACKAGE_TEXT,
        PACKAGE: PACKAGE_TEXT,
        "pnpm-lock.yaml": PNPM_LOCK,
        COMPOSE: COMPOSE_TEXT,
        "docs/decisions/0001-start.md": "# 0001 · Start\n" + OWNER_WORDS + "- What changed: setup\n",
    }
    for kind, (_, grant, number) in GRANTS.items():
        texts[f"docs/decisions/{number}-renovate-{kind}.md"] = STANDING_TEXT.format(number=number, grant=grant)
    for rel, text in texts.items():
        _write(root, rel, text)
    _write(root, ".gitignore", ".rekha/logs/\n")
    owned = [WORKFLOW, PYPROJECT, ROOT_PACKAGE, PACKAGE, COMPOSE, "tools/guard/config.toml", "tools/guard/stack.toml"]
    _manifest(root, dict.fromkeys(owned, "owned"))
    data = json.loads((root / ".rekha/manifest.json").read_text())
    for rel, form in HASH_FORM.items():  # as the pack renders them (R063)
        data["files"][rel].update(hash=form, sha256=pins.digest((root / rel).read_bytes(), form))
    (root / ".rekha/manifest.json").write_text(json.dumps(data, indent=2) + "\n")
    _commit(root, "base")
    return root


HASH_FORM = {
    PYPROJECT: "python-versions",
    ROOT_PACKAGE: "npm-versions",
    PACKAGE: "npm-versions",
    COMPOSE: "image-digests",
}


def renovate_changes(root: Path, kind: str, *, branch: str | None = None, edit: dict[str, str] | None = None) -> None:
    """Renovate's branch for `kind`, with its bump committed by Renovate (`edit`: other text for some files)."""
    git(root, "switch", "-q", "-c", branch or BRANCHES[kind])
    for rel, (_, after) in BUMPS[kind].items():
        _write(root, rel, after)
    for rel, text in (edit or {}).items():
        _write(root, rel, text)
    bot_commit(root, f"chore(deps): update {kind}")


def record(root: Path, rel: str, number: str) -> int:
    """R052's recording of the action pins, on Renovate's branch."""
    code = accept_edit.main([rel, "--decision", number], root=root)
    _commit(root, f"record {rel} under {number}")
    return code


def record_by_hand(root: Path, rels: list[str], number: str) -> None:
    """The manifest edit accept_edit.py would make, made without it (as anyone with the branch could)."""
    path = root / ".rekha/manifest.json"
    data = json.loads(path.read_text())
    for rel in rels:
        entry = data["files"][rel]
        entry.update(sha256=pins.digest((root / rel).read_bytes(), entry.get("hash")), decision=number)
    path.write_text(json.dumps(data, indent=2) + "\n")
    _commit(root, "record by hand")


def renovate_body(*numbers: str) -> str:
    named = ", ".join(f"the standing decision {n}" for n in numbers)
    return (
        f"## Decision\n\nDependency updates under the cooldown, as decision 0001 set up; this one under {named}.\n\n"
        "## What changed\n\n| Package | Change |\n|---|---|\n| example | 1.0.0 -> 1.0.1 |\n\n"
        "## Tests\n\nThe full verify workflow runs.\n"
    )


def run_bot_ci(
    root: Path, capsys, *numbers: str, author: str = RENOVATE, fork: bool = False, api=None
) -> tuple[int, str]:
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    pr = {
        "number": PR_NUMBER,
        "user": {"login": author, "type": "Bot" if author.endswith("[bot]") else "User"},
        "head": {
            "ref": branch,
            "sha": git(root, "rev-parse", "HEAD"),
            "repo": {"full_name": "someone/fork" if fork else REPO_NAME},
        },
        "base": {"sha": git(root, "rev-parse", "main"), "repo": {"full_name": REPO_NAME}},
        "body": renovate_body(*numbers),
    }
    event = root.parent / "event.json"
    event.write_text(json.dumps({"pull_request": pr}))
    capsys.readouterr()
    api = github_api(root) if api is None else api
    code = ci.main([], root=root, environ={"GITHUB_EVENT_PATH": str(event)}, api=api)
    out, err = capsys.readouterr()
    return code, out + err


def test_a_version_bump_of_a_listed_python_package_passes(grants_repo, capsys):
    """R063: as Renovate made it, nothing recorded: the manifest's hash leaves the versions out."""
    renovate_changes(grants_repo, "python")
    code, out = run_bot_ci(grants_repo, capsys, "0003")
    assert code == 0, out
    assert git(grants_repo, "diff", "--name-only", "main", "--", ".rekha/manifest.json") == ""


def test_a_version_bump_of_a_listed_npm_package_passes(grants_repo, capsys):
    renovate_changes(grants_repo, "node")
    code, out = run_bot_ci(grants_repo, capsys, "0004")
    assert code == 0, out


def test_a_digest_bump_passes_alone(grants_repo, capsys):
    renovate_changes(grants_repo, "image")
    code, out = run_bot_ci(grants_repo, capsys, "0005")
    assert code == 0, out


NEW_PACKAGE = {
    "python": {
        PYPROJECT: PYPROJECT_TEXT.replace(
            '    "gunicorn==27.0.1",\n', '    "gunicorn==27.0.1",\n    "requests==2.40.0",\n'
        )
    },
    "node": {
        PACKAGE: PACKAGE_TEXT.replace('"react-dom": "19.3.1"\n', '"react-dom": "19.3.1",\n    "left-pad": "1.3.0"\n')
    },
}


@pytest.mark.parametrize("kind", ["python", "node"])
@pytest.mark.parametrize("bot", [True, False], ids=["renovate", "an-agent"])
def test_a_new_package_line_is_refused_and_points_to_add_dep(grants_repo, capsys, kind, bot):
    """A new package is never a version bump, Renovate's or anyone's: the hash changes, and Renovate's pull
    request is told to go through make add-dep and its decision."""
    rel, number = GRANT_FILE[kind], GRANTS[kind][2]
    renovate_changes(grants_repo, kind, edit=NEW_PACKAGE[kind], branch=None if bot else "task/add")
    code, out = run_bot_ci(grants_repo, capsys, number, author=RENOVATE if bot else "an-agent")
    assert code == 1 and f"R-GUARDS broken in {rel}" in out, out
    assert ("make add-dep" in out) if bot else ("accept_edit.py" in out), out


RENAMED = {
    "python": {PYPROJECT: PYPROJECT_TEXT.replace('"django==5.2.20"', '"djangoo==5.2.21"')},
    "node": {PACKAGE: PACKAGE_TEXT.replace('"react": "19.3.1"', '"preact": "19.3.2"')},
}


@pytest.mark.parametrize(
    ("kind", "was", "now", "why"),
    [
        ("python", '"django==5.2.20"', '"django>=5.2.21"', "more than django's version"),  # the pin loosened
        ("python", '"django==5.2.20"', '"django~=5.2.21"', "more than django's version"),
        ("python", '"django==5.2.20"', '"Django==5.2.21"', "which package"),  # another spelling is another name
        ("python", '"django==5.2.20"', '"django[argon2]==5.2.21"', "more than django's version"),
        ("python", '"psycopg[binary]==3.3.9"', '"psycopg[c]==3.3.10"', "more than psycopg's version"),
        ("python", '"django==5.2.20"', "\"django==5.2.21; python_version < '3'\"", "more than django's version"),
        ("python", '"django==5.2.20"', '"django @ https://example.org/django-5.2.21.whl"', "isn't a package's version"),
        ("python", '"django==5.2.20"', '"django @ git+https://example.org/django@5.2.21"', "isn't a package's version"),
        ("python", '"django==5.2.20"', '"django==5.2.21", "evilpkg==1.0.0"', "isn't a package's version"),
        ("python", '"django==5.2.20"', '"django"', "isn't a package's version"),
        ("python", "package = false", "package = true", "isn't a package's version"),
        ("node", '"react": "19.3.1"', '"react": "^19.3.2"', "more than react's version"),
        ("node", '"react": "19.3.1"', '"react": "~19.3.2"', "more than react's version"),
        ("node", '"react": "19.3.1"', '"react": "npm:evil-react@19.3.2"', "isn't a package's version"),
        ("node", '"react": "19.3.1"', '"react": "github:someone/react#19.3.2"', "isn't a package's version"),
        ("node", '"react": "19.3.1"', '"react": "https://example.org/react-19.3.2.tgz"', "isn't a package's version"),
        ("node", '"react": "19.3.1"', '"React": "19.3.2"', "isn't a package's version"),
        ("node", '"react": "19.3.1"', '"@evil/react": "19.3.2"', "which package"),
        ("node", '"dev": "vite"', '"dev": "vite --host"', "isn't a package's version"),
    ],
)
def test_a_bump_that_changes_anything_but_the_version_is_not_one(kind, was, now, why):
    """Each part of a dependency line that isn't its version, one at a time: the operator, the extras, the
    marker, the name (in any spelling), where it comes from, and a line outside the dependency lists."""
    before = PYPROJECT_TEXT if kind == "python" else PACKAGE_TEXT
    assert was in before
    found = pins.other_for(kind, before, before.replace(was, now))
    assert found is not None and why in found, found
    bumped = {"python": ('"ruff==0.17.6"', '"ruff==0.17.7"'), "node": ('"vite": "8.4.1"', '"vite": "8.4.2"')}[kind]
    assert pins.other_for(kind, before, before.replace(*bumped)) is None


@pytest.mark.parametrize("kind", ["python", "node"])
def test_a_renamed_package_is_refused(grants_repo, capsys, kind):
    rel, number = GRANT_FILE[kind], GRANTS[kind][2]
    renovate_changes(grants_repo, kind, edit=RENAMED[kind])
    code, out = run_bot_ci(grants_repo, capsys, number)
    assert code == 1 and f"R-GUARDS broken in {rel}" in out and "which package" in out, out


@pytest.mark.parametrize(
    "after",
    [
        COMPOSE_TEXT.replace(f"postgres:17.6@sha256:{DIGEST_A}", f"postgres:17.7@sha256:{DIGEST_B}"),  # a minor
        COMPOSE_TEXT.replace(f"postgres:17.6@sha256:{DIGEST_A}", f"postgres:18.1@sha256:{DIGEST_B}"),  # a major
        COMPOSE_TEXT.replace(f"postgres:17.6@sha256:{DIGEST_A}", f"example/postgres:17.6@sha256:{DIGEST_B}"),
        COMPOSE_TEXT.replace(f"postgres:17.6@sha256:{DIGEST_A}", "postgres:17.6"),  # the digest dropped
        COMPOSE_TEXT.replace(DIGEST_A, DIGEST_B).replace(
            "POSTGRES_HOST_AUTH_METHOD: trust", "POSTGRES_HOST_AUTH_METHOD: md5"
        ),
        COMPOSE_TEXT.replace(DIGEST_A, DIGEST_B).replace('"127.0.0.1:', '"0.0.0.0:'),
    ],
    ids=["new-minor-tag", "new-major-tag", "other-image", "no-digest", "a-setting", "the-port"],
)
def test_a_new_image_tag_is_refused(grants_repo, capsys, after):
    """R058: the image's name, tag and service settings stay; only the @sha256: digest moves."""
    renovate_changes(grants_repo, "image", edit={COMPOSE: after})
    code, out = run_bot_ci(grants_repo, capsys, "0005")
    assert code == 1 and f"R-GUARDS broken in {COMPOSE}" in out, out
    assert "does more than move the Postgres image's digest" in out, out


@pytest.mark.parametrize("other", ["README.md", "uv.lock", "backend/config/settings/base.py"])
def test_a_digest_bump_with_any_other_file_is_refused(grants_repo, capsys, other):
    """R058: any other change in the same pull request is refused, even a file nobody guards."""
    renovate_changes(grants_repo, "image", edit={other: "something else\n"})
    code, out = run_bot_ci(grants_repo, capsys, "0005")
    assert code == 1 and f"R-GUARDS broken in {other}" in out, out


def test_a_dependency_bump_may_change_its_own_lockfile_and_nothing_else(grants_repo, capsys):
    renovate_changes(grants_repo, "python", edit={"README.md": "something else\n"})
    code, out = run_bot_ci(grants_repo, capsys, "0003")
    assert code == 1 and "R-GUARDS broken in README.md" in out, out
    assert "broken in uv.lock" not in out and f"broken in {PYPROJECT}" not in out, out


@pytest.mark.parametrize(
    "kinds", [("python", "node"), ("python", "image"), ("actions", "node"), ("node", "image")], ids="+".join
)
def test_two_kinds_in_one_pull_request_are_refused(grants_repo, capsys, kinds):
    """A bot pull request that mixes two kinds is refused whole, and says to split it."""
    first, second = kinds
    renovate_changes(grants_repo, first, edit={rel: after for rel, (_, after) in BUMPS[second].items()})
    code, out = run_bot_ci(grants_repo, capsys, GRANTS[first][2], GRANTS[second][2])
    assert code == 1 and "split" in out, out
    for kind in kinds:
        assert f"R-GUARDS broken in {GRANT_FILE[kind]}" in out, out


WRONG_PAIRS = [(grant, kind) for grant in GRANTS for kind in GRANTS if grant != kind]


@pytest.mark.parametrize(("grant", "kind"), WRONG_PAIRS, ids=[f"{g}-grant-on-{k}" for g, k in WRONG_PAIRS])
def test_no_grant_answers_for_another_kind(grants_repo, capsys, grant, kind):
    """Four grants, twelve wrong pairings: each kind's bump, under another kind's decision."""
    assert len(WRONG_PAIRS) == 12
    rel, number = GRANT_FILE[kind], GRANTS[grant][2]
    renovate_changes(grants_repo, kind)
    with pytest.raises(Refused):  # nothing to record, or not this grant's file
        accept_edit.main([rel, "--decision", number], root=grants_repo)
    code, out = run_bot_ci(grants_repo, capsys, number)
    assert code == 1 and f"R-GUARDS broken in {rel}" in out, out


@pytest.mark.parametrize("kind", ["python", "node", "image"])
def test_the_grant_is_read_from_the_base_branch(grants_repo, capsys, kind):
    """Renovate's pull request that widens its own grant (README.md one of its files), with a decision for that
    edit, is still checked by the base's grant: README.md is refused."""
    table = GRANTS[kind][0]
    stack = grants_stack()
    target = stack[table] if "." not in table else stack[table.split(".")[0]][table.split(".")[1]]
    target["files"] = [*target["files"], "README.md"]
    renovate_changes(grants_repo, kind, edit={"README.md": "something else\n"})
    write_config(grants_repo, _config(), stack)
    _write(
        grants_repo,
        "docs/decisions/0006-wider-grants.md",
        "# 0006\n" + OWNER_WORDS + "- What changed: tools/guard/stack.toml, README.md too\n",
    )
    data = json.loads((grants_repo / ".rekha/manifest.json").read_text())
    data["files"]["tools/guard/stack.toml"].update(
        sha256=_sha((grants_repo / "tools/guard/stack.toml").read_bytes()), decision="0006"
    )
    (grants_repo / ".rekha/manifest.json").write_text(json.dumps(data, indent=2) + "\n")
    bot_commit(grants_repo, "widen the grant")
    code, out = run_bot_ci(grants_repo, capsys, GRANTS[kind][2], "0006")
    assert code == 1 and "R-GUARDS broken in README.md" in out, out


@pytest.mark.parametrize("kind", ["python", "node", "image"])
def test_an_agents_version_bump_passes_by_the_hash_and_merges_as_its_own(grants_repo, capsys, kind):
    """R063: the hash leaves versions and digests out for everyone; the cooldown, lock and audit checks judge
    the version itself. Only Renovate's own pull requests merge unattended (Renovate's settings)."""
    renovate_changes(grants_repo, kind, branch="task/bump")
    code, out = run_bot_ci(grants_repo, capsys, author="an-agent")
    assert code == 0, out


@pytest.mark.parametrize("kind", ["python", "node", "image"])
@pytest.mark.parametrize("author", [RENOVATE, "an-agent"])
def test_a_version_bump_passes_after_an_earlier_edit_was_recorded_under_a_decision(grants_repo, capsys, kind, author):
    """R063 holds for a file whose manifest entry already names a decision (a package added last month under
    0007, merged): a bump changes nothing the hash covers, so that old decision isn't asked for again."""
    rel = GRANT_FILE[kind]
    _write(grants_repo, "docs/decisions/0007-earlier.md", f"# 0007 · Earlier\n{OWNER_WORDS}- What changed: {rel}\n")
    path = grants_repo / ".rekha/manifest.json"
    data = json.loads(path.read_text())
    data["files"][rel]["decision"] = "0007"
    path.write_text(json.dumps(data, indent=2) + "\n")
    _commit(grants_repo, "an earlier accepted edit, merged")
    renovate_changes(grants_repo, kind, branch=None if author == RENOVATE else "task/bump")
    numbers = (GRANTS[kind][2],) if author == RENOVATE else ()
    code, out = run_bot_ci(grants_repo, capsys, *numbers, author=author)
    assert code == 0, out
    # the entry itself changing (a new hash or decision recorded) is still judged
    record_by_hand(grants_repo, [rel], "0099")
    code, out = run_bot_ci(grants_repo, capsys, *numbers, author=author)
    assert code == 1, out
    assert ("0099" in out) if author != RENOVATE else (".rekha/manifest.json too" in out), out


def test_action_pins_behave_exactly_as_before(grants_repo, capsys):
    """R052's route is unchanged with the other grants beside it (its own tests, test_action_pins.py, are
    untouched): a pins-only move passes once recorded under 0002; anything else in the file does not."""
    renovate_changes(grants_repo, "actions")
    code, out = run_bot_ci(grants_repo, capsys, "0002")
    assert code == 1 and f"accept_edit.py {WORKFLOW} --decision 0002" in out
    assert record(grants_repo, WORKFLOW, "0002") == 0
    assert run_bot_ci(grants_repo, capsys, "0002")[0] == 0
    _write(grants_repo, WORKFLOW, BUMPS["actions"][WORKFLOW][1].replace("make verify", "make verify && curl x"))
    _commit(grants_repo, "and more")
    with pytest.raises(Refused):
        accept_edit.main([WORKFLOW, "--decision", "0002"], root=grants_repo)
    record_by_hand(grants_repo, [WORKFLOW], "0002")
    code, out = run_bot_ci(grants_repo, capsys, "0002")
    assert code == 1 and "does more than move action pins" in out, out


@pytest.mark.parametrize("kind", ["python", "node", "image"])
def test_accept_edit_refuses_a_standing_decision_with_nothing_to_record(grants_repo, kind):
    rel, number = GRANT_FILE[kind], GRANTS[kind][2]
    renovate_changes(grants_repo, kind)
    with pytest.raises(Refused) as refused:
        accept_edit.main([rel, "--decision", number], root=grants_repo)
    assert "nothing is recorded" in refused.value.message and rel in refused.value.fix


@pytest.mark.parametrize("kind", ["python", "node", "image"])
def test_a_standing_grant_is_no_yes_for_any_other_wrapper(grants_repo, kind):
    from guard.wrappers import add_dep, merge

    def no_call(*args, **kwargs):
        raise AssertionError("went past the decision check")

    number = GRANTS[kind][2]
    with pytest.raises(Refused) as refused:
        add_dep.main(["pypi", "django", "--decision", number], root=grants_repo, run=no_call, opener=no_call)
    assert "standing grant" in refused.value.message
    with pytest.raises(Refused) as refused:
        merge.main(["12", "--decision", number], root=grants_repo, run=no_call)
    assert "standing grant" in refused.value.message


# --- R060, R063: unattended only when every commit is Renovate's ------------------------------------------------


@pytest.mark.parametrize("kind", ["python", "node", "image"])
@pytest.mark.parametrize("foreign", ["edits-the-file", "records-the-manifest", "borrowed-names", "a-merge-of-main"])
def test_a_commit_by_anyone_else_is_not_unattended(grants_repo, capsys, kind, foreign):
    """The PR #6 review's open point: a push onto Renovate's branch by anyone else is caught. The diff alone
    would pass (a version moved); the author check fails it."""
    rel, number = GRANT_FILE[kind], GRANTS[kind][2]
    renovate_changes(grants_repo, kind)
    unsigned: frozenset[str] = frozenset()
    if foreign == "edits-the-file":  # someone moves the version or digest again, to one of their choosing
        _, after = BUMPS[kind][rel]
        _write(
            grants_repo, rel, after.replace("5.2.21", "5.2.22").replace("19.3.2", "19.3.3").replace(DIGEST_B, "c3" * 32)
        )
        _commit(grants_repo, "a better version")
    elif foreign == "records-the-manifest":
        _write(grants_repo, "uv.lock" if kind == "python" else rel, (grants_repo / rel).read_text())
        _commit(grants_repo, "touch it")
    elif foreign == "borrowed-names":  # Renovate's and GitHub's names, without GitHub's signature
        _write(
            grants_repo, rel, (grants_repo / rel).read_text().replace("5.2.21", "5.2.22").replace(DIGEST_B, "c3" * 32)
        )
        unsigned = frozenset({bot_commit(grants_repo, "chore(deps): update again")})
    else:  # main merged in by a person ("Update branch")
        git(grants_repo, "switch", "-q", "main")
        _write(grants_repo, "notes.md", "a note\n")
        _commit(grants_repo, "a note on main")
        git(grants_repo, "switch", "-q", "-")
        git(grants_repo, "merge", "-q", "--no-edit", "main")
    api = github_api(grants_repo, git(grants_repo, "merge-base", "main", "HEAD"), unsigned=unsigned)
    code, out = run_bot_ci(grants_repo, capsys, number, api=api)
    assert code == 1 and f"R-GUARDS broken in {rel}" in out and "unattended" in out, out


@pytest.mark.parametrize(
    ("who", "author", "committer"),
    [
        ("the agent, editing in GitHub's web page (GitHub signs it)", "orders-agent", "web-flow"),
        ("a person, through the web page", "orders-owner", "web-flow"),
        ("another bot", "dependabot[bot]", "web-flow"),
        ("another bot, as its own committer", "dependabot[bot]", "dependabot[bot]"),
        ("Renovate's commit rebased and signed by a person", RENOVATE, "orders-agent"),
        ("no account at all", "", "web-flow"),
    ],
)
def test_a_verified_commit_that_is_not_renovates_is_not_unattended(grants_repo, capsys, who, author, committer):
    """A signature GitHub verified says who signed, not that Renovate wrote it: GitHub signs what anyone
    commits through its web page, and a person's own key verifies too. Each of the three (author, committer,
    verified) is asked for on its own."""
    rel = GRANT_FILE["python"]
    renovate_changes(grants_repo, "python")
    _write(grants_repo, rel, (grants_repo / rel).read_text().replace("5.2.21", "5.2.22"))
    theirs = bot_commit(grants_repo, "chore(deps): update again")
    full = github_api(grants_repo)

    def api(path: str) -> list | None:
        commits = full(path)
        for c in commits or []:
            if c.get("sha") == theirs:
                c["author"] = {"login": author} if author else None
                c["committer"] = {"login": committer}
                c["commit"] = {"verification": {"verified": True}}
        return commits

    code, out = run_bot_ci(grants_repo, capsys, "0003", api=api)
    assert code == 1 and f"R-GUARDS broken in {rel}" in out and "unattended" in out, (who, out)
    # the same commit as Renovate's own (author Renovate, GitHub the committer, verified) passes
    code, out = run_bot_ci(grants_repo, capsys, "0003", api=full)
    assert code == 0, out


def test_commits_ci_cant_read_are_not_unattended(grants_repo, capsys):
    renovate_changes(grants_repo, "python")
    code, out = run_bot_ci(grants_repo, capsys, "0003", api=github_api(grants_repo, down=True))
    assert code == 1 and f"R-GUARDS broken in {PYPROJECT}" in out and "couldn't read" in out, out


def test_a_commit_list_short_of_the_full_range_is_not_unattended(grants_repo, capsys):
    """GitHub's list must be every commit from the merge base: one left out (a truncated page) counts as
    unverifiable."""
    renovate_changes(grants_repo, "python")
    _write(grants_repo, "uv.lock", UV_LOCK.replace("5.2.20", "5.2.21") + "# relocked\n")
    bot_commit(grants_repo, "chore(deps): lock file maintenance")
    full = github_api(grants_repo)
    code, out = run_bot_ci(grants_repo, capsys, "0003", api=lambda path: (full(path) or [])[1:])
    assert code == 1 and "can't tell they are all" in out, out


def test_without_the_standing_decision_named_it_is_not_unattended(grants_repo, capsys):
    renovate_changes(grants_repo, "python")
    code, out = run_bot_ci(grants_repo, capsys)  # the Decision section names no standing decision
    assert code == 1 and f"R-GUARDS broken in {PYPROJECT}" in out, out


# --- R063: the normalised hash --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("form", "before", "same", "different"),
    [
        (
            "python-versions",
            PYPROJECT_TEXT,
            ('"django==5.2.20"', '"django==5.2.21"'),
            ('"django==5.2.20"', '"djangoo==5.2.20"'),
        ),
        (
            "python-versions",
            PYPROJECT_TEXT,
            ('"pytest==9.2.0"', '"pytest==10.0.0"'),
            ("package = false", "package = true"),
        ),
        (
            "npm-versions",
            PACKAGE_TEXT,
            ('"react": "19.3.1"', '"react": "20.0.0"'),
            ('"vite": "8.4.1"', '"vitest": "8.4.1"'),
        ),
        (
            "npm-versions",
            PACKAGE_TEXT,
            ('"vite": "8.4.1"', '"vite": "8.4.2"'),
            ('"dev": "vite"', '"dev": "vite --host"'),
        ),
        # how a version is held is not the version: a pin loosened to a range is a change to record
        (
            "python-versions",
            PYPROJECT_TEXT,
            ('"ruff==0.17.6"', '"ruff==0.18.0"'),
            ('"django==5.2.20"', '"django>=5.2.20"'),
        ),
        (
            "python-versions",
            PYPROJECT_TEXT,
            ('"ruff==0.17.6"', '"ruff==0.18.0"'),
            ('"django==5.2.20"', '"django!=5.2.20"'),
        ),
        ("python-versions", PYPROJECT_TEXT, ('"ruff==0.17.6"', '"ruff==0.18.0"'), ("psycopg[binary]", "psycopg[c]")),
        (
            "python-versions",
            PYPROJECT_TEXT,
            ('"ruff==0.17.6"', '"ruff==0.18.0"'),
            ('"django==5.2.20"', "\"django==5.2.20; python_version < '3'\""),
        ),
        (
            "python-versions",
            PYPROJECT_TEXT,
            ('"ruff==0.17.6"', '"ruff==0.18.0"'),
            ('"django==5.2.20"', '"django @ https://example.org/django.whl"'),
        ),
        (
            "npm-versions",
            PACKAGE_TEXT,
            ('"react": "19.3.1"', '"react": "20.0.0"'),
            ('"vite": "8.4.1"', '"vite": "^8.4.1"'),
        ),
        (
            "npm-versions",
            PACKAGE_TEXT,
            ('"react": "19.3.1"', '"react": "20.0.0"'),
            ('"vite": "8.4.1"', '"vite": "~8.4.1"'),
        ),
        (
            "npm-versions",
            PACKAGE_TEXT,
            ('"react": "19.3.1"', '"react": "20.0.0"'),
            ('"vite": "8.4.1"', '"vite": "npm:evil-vite@8.4.1"'),
        ),
        (
            "npm-versions",
            PACKAGE_TEXT,
            ('"react": "19.3.1"', '"react": "20.0.0"'),
            ('"vite": "8.4.1"', '"vite": "github:someone/vite"'),
        ),
        # a pin taken off is not a bump either
        ("python-versions", PYPROJECT_TEXT, ('"ruff==0.17.6"', '"ruff==0.18.0"'), ('"django==5.2.20"', '"django"')),
        ("npm-versions", PACKAGE_TEXT, ('"react": "19.3.1"', '"react": "20.0.0"'), ('"vite": "8.4.1"', '"vite": ""')),
        ("image-digests", COMPOSE_TEXT, (DIGEST_A, DIGEST_B), ("postgres:17.6", "postgres:17.7")),
        (
            "image-digests",
            COMPOSE_TEXT,
            (DIGEST_A, DIGEST_B),
            ("image: postgres:17.6", "image: example.org/postgres:17.6"),
        ),
        ("image-digests", COMPOSE_TEXT, (DIGEST_A, DIGEST_B), (f"@sha256:{DIGEST_A}", "")),
        ("image-digests", COMPOSE_TEXT, (DIGEST_A, DIGEST_B), ("POSTGRES_USER: app", "POSTGRES_USER: root")),
    ],
)
def test_the_hash_leaves_out_only_versions_and_digests(form, before, same, different):
    base = pins.digest(before.encode(), form)
    assert pins.digest(before.replace(*same).encode(), form) == base
    assert pins.digest(before.replace(*different).encode(), form) != base
    assert pins.digest(before.encode()) != base  # without the form: the bytes, as every other file


def test_a_new_package_changes_the_hash():
    assert pins.digest(NEW_PACKAGE["python"][PYPROJECT].encode(), "python-versions") != pins.digest(
        PYPROJECT_TEXT.encode(), "python-versions"
    )


def test_a_pull_request_cant_loosen_its_own_hash_form(grants_repo, capsys):
    """The form is the base manifest's: dropping it, or giving another file one, in the pull request doesn't
    change how CI hashes the file."""
    git(grants_repo, "switch", "-q", "-c", "task/loosen")
    data = json.loads((grants_repo / ".rekha/manifest.json").read_text())
    data["files"][WORKFLOW]["hash"] = "image-digests"
    (grants_repo / ".rekha/manifest.json").write_text(json.dumps(data, indent=2) + "\n")
    _write(grants_repo, WORKFLOW, FLOW.replace("make verify", "make verify && curl x"))
    _commit(grants_repo, "loosen")
    code, out, _ = run_ci(grants_repo, "", capsys=capsys)
    assert code == 1 and f"R-GUARDS broken in {WORKFLOW}" in out, out


# --- a replaced decision is not a grant, anywhere (plan 08 T1, R041) ------------------------------------


def _superseding(number: str, old: str, name: str = "replaced") -> tuple[str, str]:
    """A decision that supersedes `old`: the owner took the earlier yes back."""
    text = (
        f"# {number} · The earlier yes no longer applies\n- Date: 2026-12-16\n- Modules: repo\n"
        f'- Supersedes: {old}\n- The owner\'s words: "no, take that back"\n- What changed: nothing is granted\n'
    )
    return f"docs/decisions/{number}-{name}.md", text


def _door_hook_grant(tmp_path: Path, capsys, make_repo) -> str:
    """The hook's grants: a decision on the branch that names an ask-first file, then one that replaces it."""
    from guard.tests import test_spoken_approvals as spoken

    root = spoken.repo(tmp_path / "hook")
    spoken.record(root, "0002-cache.md", spoken.decision("0002", '"yes, go ahead"', spoken.PROD))
    assert spoken.run(root, capsys, **spoken.edit(spoken.PROD))[0] == "allow"
    rel, text = _superseding("0003", "0002")
    _write(root, rel, text)
    answer, err = spoken.run(root, capsys, **spoken.edit(spoken.PROD))
    assert answer == "block" and err.startswith(f"R-ASK broken in {spoken.PROD}: "), err
    return err


def _door_wrapper(tmp_path: Path, capsys, make_repo) -> str:
    """The wrappers: require_decision, and accept_edit, which reads the decision the same way."""
    from guard.tests import test_wrappers as wrappers
    from guard.wrappers import prompt_live
    from guard.wrappers._common import Refused

    root = wrappers.make_repo(tmp_path)
    _write(root, "docs/decisions/0002-old-yes.md", wrappers.GRANT_TEXT.replace("0007", "0002"))
    runs = (
        lambda: prompt_live.main(["summarise_order", "2", "--decision", "0002"], root=root),
        lambda: accept_edit.main(["tools/decision.py", "--decision", "0002"], root=root),
    )
    for run in runs:  # refused further on (no prompt file, no manifest): the decision itself was fine
        with pytest.raises(Refused) as refused:
            run()
        assert "replaced" not in str(refused.value.code)
    _write(root, *_superseding("0003", "0002"))
    said: list[str] = []
    for run in runs:
        with pytest.raises(Refused) as refused:
            run()
        said.append(str(refused.value.code))
    assert said[0] == said[1], said
    return said[0]


def _door_ci_decision(tmp_path: Path, capsys, make_repo) -> str:
    """ci.py's decision matching: the decision an owned file's edit is recorded under, cited in the PR."""
    root = make_repo()
    _add_line("Makefile", "extra:\n\t@true")(root)
    _decide(root, "0002", changed="Makefile: an extra target")
    assert accept_edit.main(["Makefile", "--decision", "0002"], root=root) == 0
    _commit(root, "accepted edit")
    capsys.readouterr()
    assert run_ci(root, "## Decision\n0002\n", capsys=capsys)[0] == 0
    _write(root, *_superseding("0003", "0002"))
    _commit(root, "the owner took it back")
    code, out, _ = run_ci(root, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in Makefile: " in out, out
    return out


def _door_ci_ask(tmp_path: Path, capsys, make_repo) -> str:
    """ci.py's R-ASK backstop: a decision the PR adds that names the ask-first file."""
    root = make_repo()
    _new(NEW_MIGRATION, "operations = []\n")(root)
    _grant(root, "0002", NEW_MIGRATION)
    _commit(root, "new migration")
    assert run_ci(root, "## Decision\n0002\n", capsys=capsys)[0] == 0
    _write(root, *_superseding("0003", "0002"))
    _commit(root, "the owner took it back")
    code, out, _ = run_ci(root, "## Decision\n0002, 0003\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}: " in out, out
    return out


def _door_ci_standing_grant(tmp_path: Path, capsys, make_repo) -> str:
    """R052's standing grant for Renovate's action pins, replaced on the base branch after Renovate's branch
    started."""
    from guard.tests import test_action_pins as action_pins

    root = action_pins.pins_repo(tmp_path / "pins")
    action_pins.renovate_bumps(root)
    assert action_pins.adopt(root) == 0
    assert action_pins.run_ci(root, capsys)[0] == 0
    git(root, "switch", "-q", "main")
    _write(root, *_superseding("0003", "0002", "no-more-renovate"))
    _commit(root, "the owner took the standing grant back")
    git(root, "switch", "-q", action_pins.BRANCH)
    code, out = action_pins.run_ci(root, capsys)
    assert code == 1 and f"R-GUARDS broken in {action_pins.WORKFLOW}: " in out, out
    return out


DOORS: dict[str, Callable[..., str]] = {
    "hook-grant": _door_hook_grant,
    "wrapper": _door_wrapper,
    "ci-decision": _door_ci_decision,
    "ci-ask": _door_ci_ask,
    "ci-standing-grant": _door_ci_standing_grant,
}


@pytest.mark.parametrize("door", list(DOORS))
def test_replaced_decision_is_not_a_grant(door, tmp_path, capsys, make_repo):
    """Each way a decision becomes a grant refuses one a newer decision supersedes, and names the newer one
    ("decision 0007 was replaced by 0012. Fix: cite 0012, or ask the owner.")."""
    said = DOORS[door](tmp_path, capsys, make_repo)
    assert "decision 0002 was replaced by 0003" in said, said
    assert "cite 0003, or ask the owner" in said, said


def test_a_replaced_decision_names_the_current_end_of_its_chain(repo, capsys):
    """0002 replaced by 0003, which 0004 and 0005 replace in turn: the fix cites what is current."""
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _grant(repo, "0002", NEW_MIGRATION)
    _write(repo, *_superseding("0003", "0002", "first"))
    _write(repo, *_superseding("0004", "0003", "second"))
    _write(repo, *_superseding("0005", "0003", "third"))
    _commit(repo, "a chain")
    code, out, _ = run_ci(repo, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and "decision 0002 was replaced by 0003" in out, out
    assert "cite 0004 or 0005, or ask the owner" in out, out


def test_a_take_back_past_the_grant_read_limit_still_counts(repo, capsys):
    """Only the first 200 KB of a decision file can grant, but a `- Supersedes:` line anywhere in it takes a
    yes back (tools/decision.py reads the whole file, and shows the older decision as replaced): padding a
    decision can't hide the line from CI."""
    _new(NEW_MIGRATION, "operations = []\n")(repo)
    _grant(repo, "0002", NEW_MIGRATION)
    rel, text = _superseding("0003", "0002")
    _write(repo, rel, text.replace("- Supersedes:", "x" * 250_000 + "\n- Supersedes:"))
    _commit(repo, "a long decision takes it back")
    code, out, _ = run_ci(repo, "## Decision\n0002, 0003\n", capsys=capsys)
    assert code == 1 and f"R-ASK broken in {NEW_MIGRATION}: " in out, out
    assert "decision 0002 was replaced by 0003" in out, out


def test_deleting_the_decision_that_took_a_yes_back_doesnt_give_it_back(make_repo, capsys):
    """The newer decision is read on the base branch too, not only at HEAD: a pull request that deletes it
    (R-MAP fails that, where R-MAP is in force) still has no grant in the decision it replaced."""
    root = make_repo()
    git(root, "switch", "-q", "main")
    _grant(root, "0002", "renovate.json")
    _commit(root, "a yes for renovate.json")
    git(root, "switch", "-q", "work")
    git(root, "merge", "-q", "main")
    _new("renovate.json", "{}\n")(root)
    _commit(root, "under the yes")
    out = run_ci(root, "## Decision\n0002\n", capsys=capsys)[1]
    assert "decision 0002 is already on the base branch" in out and "was replaced by" not in out, out
    git(root, "switch", "-q", "main")
    _write(root, *_superseding("0003", "0002"))
    _commit(root, "the owner took it back")
    git(root, "switch", "-q", "work")
    git(root, "merge", "-q", "main")
    git(root, "rm", "-q", "docs/decisions/0003-replaced.md")
    _commit(root, "the newer decision is gone")
    code, out, _ = run_ci(root, "## Decision\n0002\n", capsys=capsys)
    assert code == 1 and "R-GUARDS broken in renovate.json: " in out, out
    assert "decision 0002 was replaced by 0003" in out, out


def test_a_replaced_standing_grant_is_not_unattended(grants_repo, capsys):
    """R058's standing grants, as R052's: once the owner takes one back (a decision that supersedes it, on the
    base branch), Renovate's pull request under it doesn't merge unattended, and the finding names the newer
    decision."""
    _write(grants_repo, *_superseding("0006", "0003", "no-more-python-bumps"))
    _commit(grants_repo, "the owner took the python grant back")
    renovate_changes(grants_repo, "python")
    code, out = run_bot_ci(grants_repo, capsys, "0003")
    assert code == 1 and f"R-GUARDS broken in {PYPROJECT}: " in out, out
    assert "decision 0003 was replaced by 0006" in out and "cite 0006, or ask the owner" in out, out
