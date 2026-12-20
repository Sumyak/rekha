"""Plan 03 T1: the error format, the harness that plants violations, the check runner, the registry
test and the empty-rule check. The registry test and the harness are the rendered repo's own files,
run here with Rekha's Python on copies of rendered repos."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from rekha.context import build_context
from rekha.profile import load_profile
from rekha.rules import load_capabilities
from tests.checks.helpers import copy_of, edit_json, planted_test, planting, pytest_in, registry, run_checks
from tests.pack.conftest import load_tool

CHECK_TOOLS = ("tools/checks/report.py", "tools/checks/checklib.py", "tools/checks/run.py")


def load_from(repo: Path, rel: str):
    """Import a file of a rendered repo (so its ROOT is that repo)."""
    name = "repo_" + re.sub(r"\W", "_", str(repo / rel))
    spec = importlib.util.spec_from_file_location(name, repo / rel)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# --- the message ------------------------------------------------------------------------------------


def test_broken_message_is_the_spec_format():
    broken = load_tool("tools/checks/report.py").broken
    assert broken(
        "R-CLOCK", "backend/modules/orders/checkout/service.py", 42, "datetime.now() used", "use core.api.now()"
    ) == (
        "R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.\n"
        "Fix: use core.api.now(). Why: docs/rules.md#r-clock"
    )


def test_broken_without_a_line_keeps_one_full_stop():
    broken = load_tool("tools/checks/report.py").broken
    assert broken("R-NEVER-1", "tools/checks/banned_api.toml", None, "`x/**` matches no files.", "fix it.") == (
        "R-NEVER-1 broken in tools/checks/banned_api.toml: `x/**` matches no files.\n"
        "Fix: fix it. Why: docs/rules.md#r-never-1"
    )


# --- the pack's capability tables ---------------------------------------------------------------------


def test_pack_declares_all_30_capabilities(pack):
    assert set(pack.capabilities) == set(load_capabilities())
    assert len(pack.capabilities) == 30


def test_two_planting_capabilities_of_one_rule_never_share_a_file(pack):
    # R-AI (boundary + ai-gate) and R-SECRETS (deny-read + secret-scan) each plant twice.
    assert pack.capabilities["ai-gate"].planted_dest and pack.capabilities["secret-scan"].planted_dest
    # A capability a "never" can use keeps the default, because the add-check skill writes a never's
    # planted test at <rule slug>.py.
    for cap_id, cap in load_capabilities().items():
        if cap.never_menu:
            assert pack.capabilities[cap_id].planted_dest is None, cap_id


def test_rules_json_is_the_resolved_rule_list(repo, pack):
    ctx = build_context(load_profile(repo / ".rekha/profile.json"), pack)
    listed = json.loads((repo / "tools/checks/rules.json").read_text())
    assert [r["id"] for r in listed] == [r["id"] for r in ctx["rules"]]
    for entry, rule in zip(listed, ctx["rules"], strict=True):
        # plan 08 T0's shape: the rule's text, where it came from, what it waits for, the never's fingerprint
        assert list(entry) == ["id", "slug", "text", "source", "state", "capabilities", "waiting", "fingerprint"]
        assert entry["slug"] == rule["slug"] and entry["state"] == rule["state"]
        assert entry["capabilities"] == list(dict.fromkeys(c["capability"] for c in rule["checks"]))


def test_rules_json_marks_pending_and_prose_only_rules(rendered):
    states = {r["id"]: r["state"] for r in json.loads((rendered("full-high") / "tools/checks/rules.json").read_text())}
    assert states["R-NEVER-2"] == "pending" and states["R-NEVER-4"] == "prose-only" and states["R-GIT"] == "active"


def test_check_tools_are_stdlib_only(repo):
    # rule_test.py asks tools/context_stack.py for a module's ways in (the one resolver, plan 08 T9), so that
    # file is held to the same rule
    checked = [*(repo / "tools/checks").glob("*.py"), repo / "tools/context_stack.py"]
    for path in [*checked, repo / "backend/tests/rules/harness.py"]:
        tree = ast.parse(path.read_text())
        mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        local = {p.stem for p in checked}  # checklib, report, registry ..., context_stack
        # the harness is a pytest helper (it skips, with pytest's own skip); the checks themselves are stdlib only
        allowed = {"pytest"} if path.name == "harness.py" else set()
        assert mods <= set(sys.stdlib_module_names) | local | allowed, (path, mods)


# --- planting -----------------------------------------------------------------------------------------------


def test_an_example_is_planted_in_a_copy_never_in_the_working_tree(tmp_path, rendered, monkeypatch):
    """Two test runs in one folder (two `make verify-full`, or a reviewer's checks beside the main agent's) plant
    the same paths. Written in the working tree, one run deleted the other's example halfway, and a lint or a
    check going on at that moment failed on a file nobody wrote."""
    repo = copy_of(rendered("min-low"), tmp_path)
    for installed in ("frontend/node_modules", ".venv", ".rekha/venvs"):  # what a check runs from
        (repo / installed).mkdir(parents=True)
        (repo / installed / "here.txt").write_text("installed")
    harness = load_from(repo, "backend/tests/rules/harness.py")
    example = {"backend/_planted_x/deep/a.py": "x = 1\n", "backend/seed.py": "replaced = 1\n"}
    before = (repo / "backend/seed.py").read_text()
    seen: list[Path] = []

    def check(capability, rule_id, paths, root):
        seen.append(root)
        assert paths == list(example)
        assert all((root / rel).read_text() == text for rel, text in example.items())
        assert not (repo / "backend/_planted_x").exists() and (repo / "backend/seed.py").read_text() == before
        for installed in ("frontend/node_modules", ".venv", ".rekha/venvs"):
            assert (root / installed / "here.txt").read_text() == "installed"
        out = "".join(f"{rule_id} broken in {rel}:1: bad.\n" for rel in paths)
        return subprocess.CompletedProcess([], 1, out, "")

    monkeypatch.setattr(harness, "run_check", check)
    harness.expect_broken("banned-api", "R-X", example)
    assert len(seen) == 1 and not seen[0].exists()  # the copy is gone
    assert (repo / "frontend/node_modules/here.txt").is_file()  # and what it pointed at is not


def test_the_copy_is_removed_even_when_the_check_crashes(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    harness = load_from(repo, "backend/tests/rules/harness.py")
    with pytest.raises(RuntimeError), harness.in_copy({"backend/_planted_z/b.py": "z = 3\n"}) as copy:
        raise RuntimeError("the check crashed")
    assert not copy.exists() and not (repo / "backend/_planted_z").exists()


def test_planted_needs_the_rules_instance(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    harness = load_from(repo, "backend/tests/rules/harness.py")
    with pytest.raises(AssertionError, match=r"R-NEVER-9 has no \[\[instance\]\] in tools/checks/banned_api.toml"):
        harness.planted_banned_api("R-NEVER-9")


# --- run.py ------------------------------------------------------------------------------------------------


def test_banned_api_on_the_backend_and_empty_pass_on_a_fresh_render(repo):
    """The whole tree, frontend and import-linter included, is checked in the sample tests, where the
    repo's packages are installed."""
    backend = sorted(p.relative_to(repo).as_posix() for p in (repo / "backend").rglob("*.py"))
    for args in (["banned-api", *backend], ["empty"]):
        done = run_checks(repo, *args)
        assert done.returncode == 0, done.stdout + done.stderr


def test_frontend_rules_without_the_frontends_packages_say_to_run_make_setup(repo):
    done = run_checks(repo, "banned-api", "frontend/src/main.tsx")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "The frontend's packages aren't installed" in done.stderr and "Fix: run `make setup`." in done.stderr


def test_run_names_a_check_the_repo_lacks(repo):
    done = run_checks(repo, "no-such-check")
    assert done.returncode == 2 and "no `no-such-check` check" in done.stderr and "Fix:" in done.stderr


def test_rule_matching_no_files_fails(tmp_path, rendered):
    """A renamed folder can't switch a rule off: the rule fails by name (plan 03, Review Focus 4)."""
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/modules/payments").rename(repo / "backend/modules/billing")
    done = run_checks(repo, "empty")
    assert done.returncode == 1, done.stdout + done.stderr
    assert (
        "R-NEVER-1 broken in tools/checks/banned_api.toml: `backend/modules/payments/**` matches no files.\n"
        "Fix: point the rule at where those files are now (a folder may have been renamed), or remove the rule "
        "with a decision. Why: docs/rules.md#r-never-1"
    ) in done.stdout
    assert "R-PURE broken in tools/checks/banned_api.toml: `backend/modules/payments/**/logic.py`" in done.stdout


def test_a_data_file_without_its_check_stops_the_run(tmp_path, rendered):
    """Review: with banned_api.py gone, `all` and `empty` skipped its rules and said nothing was broken."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "tools/checks/banned_api.py").unlink()
    for what in ("all", "empty"):
        done = run_checks(repo, what)
        assert done.returncode == 2, (what, done.stdout + done.stderr)
        assert "tools/checks/banned_api.toml has rules, but their check (tools/checks/banned_api.py) is missing" in (
            done.stderr
        )
        assert "Fix: restore the check from git." in done.stderr


def test_a_path_that_is_gone_is_left_out(repo):
    done = run_checks(repo, "banned-api", "backend/modules/gone.py", "/somewhere/else.py")
    assert done.returncode == 0 and done.stdout == "No rule broken.\n", done.stdout + done.stderr


def test_a_code_folder_named_like_build_output_is_still_checked(tmp_path, rendered):
    """Review: any folder named build, dist or venv was skipped, so a feature of that name went unchecked."""
    repo = copy_of(rendered("min-low"), tmp_path)
    lib = load_from(repo, "tools/checks/checklib.py")
    files = {
        "backend/modules/stock/build/service.py": "X = 1  # TODO: tidy\n",
        "backend/modules/stock/dist/service.py": "X = 1  # TODO: tidy\n",
        "frontend/dist/assets/app.js": "// TODO: built output\n",
        "build/lib/thing.py": "X = 1  # TODO: built output\n",
        "frontend/node_modules/pkg/index.js": "// TODO: someone else's\n",
    }
    with planting(repo, files):
        seen = set(lib.all_files(repo))
        done = run_checks(repo, "banned-api", "--rule", "R-TODO", *list(files)[:2])
    assert seen & set(files) == set(list(files)[:2])
    assert [line.split(": ")[0] for line in done.stdout.splitlines() if " broken in " in line] == [
        "R-TODO broken in backend/modules/stock/build/service.py:1",
        "R-TODO broken in backend/modules/stock/dist/service.py:1",
    ], done.stdout + done.stderr


def test_run_refuses_a_rule_for_all():
    tool = load_tool("tools/checks/run.py")
    assert tool.main(["all", "--rule", "R-CLOCK"]) == 2


# --- the registry test -------------------------------------------------------------------------------------


def test_registry_passes_on_a_fresh_render(repo):
    done = registry(repo)
    assert done.returncode == 0, done.stdout + done.stderr


def test_registry_test_fails_when_a_planted_file_is_missing(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/tests/rules/planted/r_never_1.py").unlink()
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-1 has no planted test for banned-api" in done.stdout, done.stdout


def remove_instance(repo: Path, marker: str) -> None:
    """Take the one [[instance]] holding `marker` out of the banned-api data file."""
    data = repo / "tools/checks/banned_api.toml"
    blocks = data.read_text().split("\n[[instance]]\n")
    kept = [b for b in blocks if marker not in b]
    assert len(kept) == len(blocks) - 1, marker
    data.write_text("\n[[instance]]\n".join(kept))


def test_registry_fails_when_a_rules_only_instance_is_removed(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    remove_instance(repo, 'rule = "R-NEVER-1"')
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-1 has no [[instance]] in tools/checks/banned_api.toml" in done.stdout


def test_registry_fails_when_one_of_a_rules_instances_is_removed(tmp_path, rendered):
    """Review: R-CLOCK has several instances; taking `time.time` out left the registry test green."""
    repo = copy_of(rendered("full-high"), tmp_path)
    remove_instance(repo, 'rule = "R-CLOCK"\nside = "backend"\npattern = "time.time"\n')
    done = registry(repo)
    assert done.returncode == 1 and "tools/checks/banned_api.toml was changed" in done.stdout, done.stdout
    assert "accept_edit.py <path> --decision <id>" in done.stdout and "git checkout -- <path>" in done.stdout


def test_registry_fails_when_a_check_is_weakened_or_removed(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    runner = repo / "tools/checks/banned_api.py"
    runner.write_text(runner.read_text() + "\n\ndef check(instances, files, root=None):\n    return []\n")
    (repo / "backend/tests/rules/conftest.py").unlink()
    done = registry(repo)
    assert done.returncode == 1, done.stdout
    assert "tools/checks/banned_api.py was changed" in done.stdout
    assert "backend/tests/rules/conftest.py is missing" in done.stdout


def test_registry_passes_once_a_decided_edit_is_recorded(tmp_path, rendered):
    """What tools/guard/wrappers/accept_edit.py does (plan 04): the entry takes the file's new hash."""
    import hashlib

    repo = copy_of(rendered("full-high"), tmp_path)
    remove_instance(repo, 'rule = "R-CLOCK"\nside = "backend"\npattern = "time.time"\n')
    data = repo / "tools/checks/banned_api.toml"

    def record(manifest):
        manifest["files"]["tools/checks/banned_api.toml"].update(
            sha256=hashlib.sha256(data.read_bytes()).hexdigest(), decision="0002"
        )

    edit_json(repo / ".rekha/manifest.json", record)
    done = registry(repo)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_real_accept_edit_wrapper_records_a_decided_edit(tmp_path, rendered):
    """R030 end to end, now that plan 04's wrapper is in every render: the edit fails the registry until
    `tools/guard/wrappers/accept_edit.py <path> --decision <id>` records it, and then passes. The decision
    is the owner's yes for this file (R034): it quotes them and names the file on `- What changed:`, so the
    setup decision every repo starts with (0001) records nothing."""
    repo = copy_of(rendered("full-high"), tmp_path)
    remove_instance(repo, 'rule = "R-CLOCK"\nside = "backend"\npattern = "time.time"\n')
    done = registry(repo)
    assert done.returncode == 1 and "tools/checks/banned_api.toml was changed" in done.stdout, done.stdout[-2000:]
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q"], cwd=repo, env=clean, check=True)  # the wrappers act on a git repo

    def accept(decision: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "tools/guard/wrappers/accept_edit.py",
                "tools/checks/banned_api.toml",
                "--decision",
                decision,
            ],
            cwd=repo,
            env=clean,
            text=True,
            capture_output=True,
            timeout=60,
        )

    setup = accept("0001")
    refused = setup.stdout + setup.stderr
    assert setup.returncode == 1 and "doesn't say it covers tools/checks/banned_api.toml" in refused, refused
    (repo / "docs/decisions/0009-time-time-allowed.md").write_text(
        "# 0009 · time.time is allowed in the backend\n"
        "- Date: 2026-12-15\n"
        "- Modules: repo\n"
        '- The owner\'s words: "yes, drop the time.time ban"\n'
        "- What changed: tools/checks/banned_api.toml: R-CLOCK no longer bans time.time in the backend\n"
    )
    done = accept("0009")
    assert done.returncode == 0, done.stdout + done.stderr
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())
    assert manifest["files"]["tools/checks/banned_api.toml"]["decision"] == "0009"
    done = registry(repo)
    assert done.returncode == 0, done.stdout[-2000:]


def test_registry_fails_for_a_rule_added_only_to_the_profile(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    never = {"id": "R-NEVER-5", "text": "Never x", "capability": "prose-only", "reason": "people decide"}
    edit_json(repo / ".rekha/profile.json", lambda d: d["nevers"].append(never))
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-5 is in .rekha/profile.json but not in tools/checks/rules.json" in (
        done.stdout
    )


def test_registry_fails_for_a_never_only_in_the_rule_list(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    edit_json(repo / ".rekha/profile.json", lambda d: d["nevers"].pop())  # R-NEVER-4 goes
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-4 is in tools/checks/rules.json but not in .rekha/profile.json" in (
        done.stdout
    )


def test_registry_fails_when_capabilities_disagree(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    edit_json(repo / ".rekha/profile.json", lambda d: d["nevers"][0].update(capability="boundary"))
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-1: the profile says boundary" in done.stdout


def test_registry_fails_when_a_nevers_entry_names_another_kind_of_check(tmp_path, rendered):
    """The review of the CLI fixes: after `rekha interview never` and the render, docs/rules.md (seeded, kept) still
    named the never's old kind of check, and nothing failed when both kinds have a planted test of the same name.
    The rules page is what the owner is told from, so the registry holds each never's entry to the profile's kind."""
    repo = copy_of(rendered("full-high"), tmp_path)
    rules_md = repo / "docs/rules.md"
    text = rules_md.read_text()
    old = "- Capability: banned-api (pattern `payment_provider`"
    assert text.count(old) == 1
    rules_md.write_text(text.replace(old, "- Capability: immutable-path (pattern `payment_provider`"))
    done = registry(repo)
    assert done.returncode == 1, done.stdout[-2000:]
    assert "docs/rules.md's entry for R-NEVER-1 says its check is `immutable-path`" in done.stdout, done.stdout[-2000:]
    assert "the profile says `banned-api`" in done.stdout


def test_registry_fails_for_a_rule_without_an_entry_and_an_entry_without_a_rule(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    rules_md = repo / "docs/rules.md"
    text = rules_md.read_text()
    rules_md.write_text(text.replace("### R-GIT: ", "### R-GOT: "))
    done = registry(repo)
    assert done.returncode == 1
    assert "docs/rules.md has no entry for R-GIT" in done.stdout
    assert "docs/rules.md has entries for R-GOT" in done.stdout


def test_never_block_must_match_top_nevers(tmp_path, rendered):
    """Plan 08 T3: the registry test holds docs/facts.md's `## Never` block to top_nevers() of rules.json."""
    repo = copy_of(rendered("full-high"), tmp_path)
    facts = repo / "docs/facts.md"
    text = facts.read_text()
    assert "- `R-NEVER-1`: " in text
    facts.write_text(text.replace("- `R-NEVER-1`: ", "- `R-NEVER-1`: (reworded) ", 1))
    done = registry(repo)
    assert done.returncode == 1 and "docs/facts.md's `## Never` block isn't the top five" in done.stdout, done.stdout


def test_rules_md_text_must_match_rules_json(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    rules_md = repo / "docs/rules.md"
    text = rules_md.read_text()
    assert "### R-GIT: " in text
    rules_md.write_text(text.replace("### R-GIT: ", "### R-GIT: Mostly, ", 1))
    done = registry(repo)
    assert done.returncode == 1
    assert "R-GIT's heading doesn't show the rule as tools/checks/rules.json has it" in done.stdout, done.stdout


def test_rules_md_entries_need_their_anchor_line(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    rules_md = repo / "docs/rules.md"
    text = rules_md.read_text()
    assert '<a name="r-git"></a>\n### R-GIT: ' in text
    rules_md.write_text(text.replace('<a name="r-git"></a>\n', "", 1))
    done = registry(repo)
    assert done.returncode == 1 and "docs/rules.md#r-git leads nowhere" in done.stdout, done.stdout


def test_registry_fails_when_a_nevers_check_data_lags_the_profile(tmp_path, rendered):
    """The fingerprint and the derived-parameter compare, as the registry test runs them."""
    repo = copy_of(rendered("full-high"), tmp_path)
    data = repo / "tools/checks/banned_api.toml"
    text = data.read_text()
    block = next(b for b in text.split("\n[[instance]]\n") if 'rule = "R-NEVER-1"' in b)
    pattern = re.search(r'^pattern = "(.*)"$', block, re.M)
    assert pattern
    data.write_text(text.replace(block, block.replace(pattern.group(0), 'pattern = "old_sdk\\\\."')))
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-1" in done.stdout and "old_sdk" in done.stdout, done.stdout


def test_pending_rules_are_exempt_and_must_say_why(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    rules_md = repo / "docs/rules.md"
    text = rules_md.read_text()
    assert "- Planted violation: pending (the model orders.PackedOrder isn't written yet)" in text
    assert registry(repo).returncode == 0  # pending: no instance and no planted test needed
    rules_md.write_text(text.replace("pending (the model orders.PackedOrder isn't written yet)", "pending ()"))
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-2 is pending, so its entry must say what it waits for" in done.stdout


def test_prose_only_rules_must_say_why(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    rules_md = repo / "docs/rules.md"
    rules_md.write_text(re.sub(r"prose only \(Promises[^\n]*\)", "prose only", rules_md.read_text()))
    done = registry(repo)
    assert done.returncode == 1 and "R-NEVER-4 is prose only, so its entry must say why" in done.stdout


def test_a_planted_test_for_a_check_the_repo_lacks_fails(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/tests/rules/planted/r_git.py").write_text(planted_test("git-guard", "R-GIT"))
    done = registry(repo)
    assert done.returncode == 1 and "proves R-GIT with git-guard" in done.stdout


def test_a_planted_test_naming_an_unknown_rule_fails(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/tests/rules/planted/r_never_9.py").write_text(planted_test("banned-api", "R-NEVER-9"))
    done = registry(repo)
    assert done.returncode == 1 and "proves R-NEVER-9, which isn't in tools/checks/rules.json" in done.stdout


@pytest.mark.parametrize(
    "text",
    [
        "from tests.rules import harness\ndef test_r_git_is_caught():\n    pass\n",
        "import pytest\nfrom tests.rules import harness\ndef test_r_git_is_caught():\n"
        '    harness.expect_broken("git-guard", "R-GIT", harness.planted_git_guard("R-GIT"))\n',
        "from tests.rules import harness\ndef test_r_git_is_caught():\n"
        '    harness.expect_broken("git-guard", "R-GIT", {"a.py": "x"})\n',
        "from tests.rules import harness\ndef test_r_git_is_caught():\n"
        '    harness.expect_broken("git-guard", "R-GIT", harness.planted_git_guard("R-MERGE"))\n',
    ],
)
def test_a_planted_test_must_have_the_three_line_shape(tmp_path, rendered, text):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "backend/tests/rules/planted/r_git.py").write_text(text)
    done = registry(repo)
    assert done.returncode == 1 and "isn't the planted test's three lines" in done.stdout


def test_a_file_in_planted_that_pytest_wont_run_fails(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "backend/tests/rules/planted/clock.py").write_text("x = 1\n")
    done = registry(repo)
    assert done.returncode == 1 and "isn't a planted test, so pytest won't run it" in done.stdout


# --- the planted tests run with the unit tests, and never skip --------------------------------------------


def test_planted_tests_are_collected_by_pytest(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "backend/tests/rules/planted/r_x.py").write_text("def test_x():\n    pass\n")
    (repo / "backend/modules/stock/r_helpers.py").write_text("def test_not_collected():\n    pass\n")
    done = pytest_in(repo, "--collect-only", "-q", "backend/tests/rules", "backend/modules/stock")
    assert "backend/tests/rules/planted/r_x.py: 1" in done.stdout
    assert "r_helpers.py" not in done.stdout  # only the planted folder's r_*.py files are tests


def test_full_runs_shard_the_planted_tests_too(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "backend/tests/rules/planted/r_x.py").write_text("def test_x():\n    pass\n")
    verify = load_from(repo, "tools/verify.py")
    files = verify.test_files({"id": "unit-py"})
    assert "backend/tests/rules/planted/r_x.py" in files and "backend/tests/rules/test_registry.py" in files


@pytest.mark.parametrize("mark", ["@pytest.mark.skip(reason='later')", "@pytest.mark.xfail"])
def test_a_planted_test_that_skips_or_expects_to_fail_fails(tmp_path, rendered, mark):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "backend/tests/rules/planted/r_x.py").write_text(f"import pytest\n\n\n{mark}\ndef test_x():\n    pass\n")
    done = pytest_in(repo, "backend/tests/rules/planted/r_x.py")
    assert done.returncode == 1 and "its rule isn't proven" in done.stdout


def test_planted_tests_keep_their_three_lines_through_ruff(repo):
    pyproject = tomllib.loads((repo / "pyproject.toml").read_text())
    assert "backend/tests/rules/planted/r_*.py" in pyproject["tool"]["ruff"]["format"]["exclude"]
    assert pyproject["tool"]["ruff"]["force-exclude"] is True  # a fast run names the file


def test_verify_runs_the_checks_and_the_empty_rule_check(repo):
    steps = {s["id"]: s for s in tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]}
    for step_id, last in (("checks", "all"), ("empty-rules", "empty")):
        step = steps[step_id]
        assert step["run"] == ["uv", "run", "python", "-P", "tools/checks/run.py", last]
        assert step["levels"] == ["fast", "verify", "full"]
    assert steps["checks"]["per_file"] is True and steps["checks"]["targets"] == []
    order = list(steps)
    assert order.index("checks") < order.index("unit-py")  # cheap and specific before the long test run
