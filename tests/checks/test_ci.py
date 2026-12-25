"""Plan 03 T8: the commit and pull request moments (section 05, moments 4 to 6).

- pre-commit checks the staged files (format, lint, the rule checks, the secret scan, the generated
  files); pre-push runs `make verify-fast`. Nothing documents a way round them.
- verify.yml: on `pull_request` (never `pull_request_target`) with a read-only token and no secrets;
  the job named `verify` (the required check) runs `make setup`, the PR's shape, `make verify` and,
  where the app holds something worth protecting, the vulnerability audit; `e2e` runs `make e2e`.
- R-PR (pr-shape): each of section 08's four headings is in the PR's body with something written under it.

Static tests render the fixture profiles and run the stdlib-only checks with Rekha's Python. The sample
tests run the planted tests and the hooks in installed repos."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.checks.helpers import copy_of, in_repo, planted_test, pytest_in
from tests.pack.conftest import TEMPLATES, load_tool, make_targets, pack_versions
from tests.pack.test_setup import fake_bin, run_setup, setup_repo
from tests.pack.test_verify_ladder import say, step, verify, write_repo

WORKFLOW = ".github/workflows/verify.yml"
PRE_COMMIT = ".pre-commit-config.yaml"
SECTIONS = ["What changed", "How it was checked", "Picks made for you", "For you to do"]
TEMPLATE = (TEMPLATES.parents[2] / "core/templates/.github/pull_request_template.md").read_text(encoding="utf-8")
FILLED = {
    "What changed": "The order page shows the total. The order list links to it. The owner said “yes, show it” (0007).",
    "How it was checked": "`make verify`: 212 passed. Signed in as staff and saw it. The reviewer found nothing.",
    "Picks made for you": "None",
    "For you to do": "None",
}


def body(sections: dict[str, str], level: str = "##") -> str:
    return "".join(f"{level} {name}\n\n{text}\n\n" for name, text in sections.items())


def workflow(repo: Path) -> dict[Any, Any]:  # YAML 1.1 reads the key `on` as True
    return yaml.safe_load((repo / WORKFLOW).read_text())


def steps(repo: Path, job: str) -> list[dict[str, Any]]:
    return workflow(repo)["jobs"][job]["steps"]


def runs(repo: Path, job: str | None = None) -> list[str]:
    jobs = workflow(repo)["jobs"]
    return [s["run"] for name, j in jobs.items() if job in (None, name) for s in j["steps"] if "run" in s]


def hooks(repo: Path) -> dict[str, dict[str, Any]]:
    config = yaml.safe_load((repo / PRE_COMMIT).read_text())
    return {h["id"]: h for r in config["repos"] for h in r["hooks"]}


def instances(repo: Path, capability: str) -> list[dict[str, Any]]:
    path = repo / f"tools/checks/{capability.replace('-', '_')}.toml"
    return tomllib.loads(path.read_text())["instance"] if path.is_file() else []


def broken(done: subprocess.CompletedProcess[str], rule: str) -> list[str]:
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


def checks_with(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    """`tools/checks/run.py ARGS` with Rekha's Python, these variables changed and GitHub's own unset."""
    base = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    return subprocess.run(
        [sys.executable, "tools/checks/run.py", *args],
        cwd=repo,
        env={**base, **env},
        text=True,
        capture_output=True,
        timeout=300,
    )


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.email=dev@example.test", "-c", "user.name=dev", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        timeout=600,
    )


# --- verify.yml ---------------------------------------------------------------------------------------------


def test_workflow_uses_pull_request_and_a_read_only_token(repo):
    wf = workflow(repo)
    on = wf[True]
    assert set(on) == {"pull_request", "push"}
    assert on["push"] == {"branches": ["main"]}
    assert "edited" in on["pull_request"]["types"]  # a body filled in later is checked again (R-PR)
    assert wf["permissions"] == {"contents": "read"}
    assert all("permissions" not in job for job in wf["jobs"].values())  # no job asks for more
    text = (repo / WORKFLOW).read_text()
    for never in ("pull_request_target", "workflow_run", "secrets.", "GITHUB_TOKEN", "github.token"):
        assert never not in text, never
    for job in wf["jobs"].values():
        for s in job["steps"]:
            if s.get("uses", "").startswith("actions/checkout@"):
                assert s["with"]["persist-credentials"] is False  # the token isn't left in .git/config


def test_only_pull_requests_into_main_run_the_workflow(repo):
    """A required check belongs to the commit, not the pull request, and the newest result counts. So a
    second pull request from the same branch into another branch (with its own well-filled body) must not be
    able to put a passing `verify` on the commit: R-PR reads the pull request, and would read the wrong one."""
    on = workflow(repo)[True]
    assert on["pull_request"]["branches"] == ["main"] == on["push"]["branches"]
    assert set(on["pull_request"]) == {"branches", "types"}  # no paths filter: a required check never skips
    # moving a pull request onto main is an `edited` event, so it is checked then
    assert set(on["pull_request"]["types"]) == {"opened", "synchronize", "reopened", "edited"}


def test_the_job_named_verify_is_the_required_check(repo):
    jobs = workflow(repo)["jobs"]
    assert set(jobs) == {"verify", "e2e"}
    assert jobs["verify"]["name"] == "verify" and jobs["e2e"]["name"] == "e2e"
    assert "needs" not in jobs["verify"]  # a required job skipped for a failed need would count as passed
    verify_runs = runs(repo, "verify")
    assert verify_runs.index("make setup") < verify_runs.index("make verify")
    assert runs(repo, "e2e") == ["make setup", "make e2e"]


def test_workflow_runs_make_targets_only(repo):
    """Every `run:` is one `make` target or one tool, as a person would run it."""
    targets = make_targets(repo)
    for line in runs(repo):
        assert "\n" not in line.strip() and "${{" not in line and "&&" not in line and "|" not in line, line
        if line.startswith("make "):
            assert re.fullmatch(r"make [a-z][a-z0-9-]*", line) and line.split()[1] in targets, line
        else:
            assert re.fullmatch(r"uv run python -P tools/[a-z0-9_/]+\.py", line), line
            assert (repo / line.split()[-1]).is_file(), line


def test_every_action_is_pinned_to_a_full_commit(repo):
    text = (repo / WORKFLOW).read_text()
    uses = re.findall(r"^\s*(?:- )?uses: (\S+)(.*)$", text, re.M)
    assert uses
    for action, comment in uses:
        assert re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+@[0-9a-f]{40}", action), action
        assert re.fullmatch(r" # v\d+\.\d+\.\d+ \(\d{4}-\d{2}-\d{2}\)", comment), (action, comment)
    setup_uv = [s for s in steps(repo, "verify") if s.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert setup_uv and setup_uv[0]["with"]["version"] == pack_versions()["uv"]
    assert setup_uv[0]["with"]["enable-cache"] is False and setup_uv[0]["with"]["require-checksums"] is True
    node = [s for s in steps(repo, "verify") if s.get("uses", "").startswith("actions/setup-node@")]
    assert node and node[0]["with"]["node-version"] == pack_versions()["node"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", pack_versions()["uv"])


def test_the_prs_shape_is_checked_on_pull_requests(repo):
    [shape] = [s for s in steps(repo, "verify") if s.get("run") == "uv run python -P tools/checks/pr_shape.py"]
    assert shape["if"] == "github.event_name == 'pull_request'"
    verify_runs = runs(repo, "verify")
    assert verify_runs.index("make setup") < verify_runs.index(shape["run"])  # uv run never locks for itself


def test_audit_step_follows_what_is_at_stake(rendered):
    """Every pull request is audited; what is new since is looked for each night where something is at stake."""
    audit = "uv run python -P tools/checks/dep_audit.py"
    nightly = "the audit of the locked packages (R-CVE)"
    for profile, at_stake in (("min-low", False), ("full-high", True)):
        repo = rendered(profile)
        verify_runs = runs(repo, "verify")
        assert audit in verify_runs and verify_runs.index("make verify") < verify_runs.index(audit)
        assert audit not in runs(repo, "e2e")
        assert (nightly in (repo / ".github/workflows/nightly.yml").read_text()) is at_stake, profile


def test_workflow_and_hooks_never_loosen_the_dependency_rules(repo):
    """The cooldown, the lockfiles and pnpm's checks hold in CI too (R-COOLDOWN, R-LOCK)."""
    for rel in (WORKFLOW, PRE_COMMIT):
        text = (repo / rel).read_text()
        for never in (
            "UV_EXCLUDE_NEWER",
            "PNPM_CONFIG_",
            "pnpm_config_",
            "NPM_CONFIG_",
            "npm_config_",
            "--trust-lockfile",
            "--no-frozen-lockfile",
            "exclude-newer",
            "minimumReleaseAge",
            "UV_NO_BUILD",
            "UV_FROZEN",
            "--frozen",
        ):
            assert never not in text, (rel, never)
    wf = workflow(repo)
    assert "env" not in wf and all("env" not in j for j in wf["jobs"].values())
    assert not [s["name"] for j in wf["jobs"].values() for s in j["steps"] if "env" in s]


# --- pre-commit --------------------------------------------------------------------------------------------


def test_pre_commit_checks_the_staged_files(repo):
    config = yaml.safe_load((repo / PRE_COMMIT).read_text())
    assert config["default_install_hook_types"] == ["pre-commit", "pre-push"]
    assert config["default_stages"] == ["pre-commit"]
    assert config["minimum_pre_commit_version"] == pack_versions()["pre_commit"]
    assert [r["repo"] for r in config["repos"]] == ["local"]  # nothing downloaded at commit time
    tool = f"uv run --no-project --python {pack_versions()['python']} python -P"
    staged = {
        "format": f"{tool} .rekha/tools.pyz tools/verify.py --fast --only format --files",
        "lint": f"{tool} .rekha/tools.pyz tools/verify.py --fast --only lint --files",
        "checks": f"{tool} .rekha/tools.pyz tools/verify.py --fast --only checks --files",
        "secret-scan": f"{tool} .rekha/tools.pyz tools/checks/run.py secret-scan",
        "generated": f"{tool} .rekha/tools.pyz tools/verify.py --fast --only api-drift --files",
    }
    found = hooks(repo)
    assert set(found) == set(staged) | {"verify-fast"}
    for hook_id, entry in staged.items():
        hook = found[hook_id]
        assert hook["entry"] == entry and hook["language"] == "system", hook_id
        assert hook.get("pass_filenames", True) is True and "stages" not in hook, hook_id  # the staged files
        assert hook.get("require_serial") is True, hook_id
    groups = {s.get("group") for s in tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]}
    assert {"format", "lint", "checks", "api-drift"} <= groups


def test_pre_push_runs_verify_fast(repo):
    hook = hooks(repo)["verify-fast"]
    assert hook["entry"] == "make verify-fast" and hook["stages"] == ["pre-push"]
    assert hook["pass_filenames"] is False and hook["always_run"] is True
    assert "verify-fast" in make_targets(repo)


def test_no_way_round_the_hooks_is_written_down(repo):
    """R-GIT: `--no-verify` is named only where it is forbidden (the rule's own heading), and pre-commit's
    other ways round (SKIP=, a missing config, another hooks folder) nowhere."""
    forbids = re.compile(r"\b(no|never|not|don't|blocks?|blocked|refuses?|forbid\w*)\b", re.I)
    escapes = re.compile(r"\bSKIP=|git commit -n\b|PRE_COMMIT_ALLOW_NO_CONFIG|core\.hooksPath|--hook-stage manual")
    named: list[str] = []
    for path in sorted(repo.rglob("*")):
        rel = path.relative_to(repo).as_posix()
        if not path.is_file() or rel.startswith(".claude/") or "node_modules" in path.parts:
            continue  # the guard names the flags it blocks
        for line in path.read_text(errors="replace").splitlines():
            if "--no-verify" in line:
                named.append(rel)
                assert forbids.search(line), (rel, line)
            assert not escapes.search(line), (rel, line)
    assert "docs/rules.md" in named and PRE_COMMIT not in named and WORKFLOW not in named


def test_pre_commit_is_a_locked_dev_dependency(repo):
    assert f'"pre-commit=={pack_versions()["pre_commit"]}",' in (repo / "pyproject.toml").read_text()


def test_setup_installs_the_hooks_only_in_a_git_repo(tmp_path):
    repo = setup_repo(tmp_path)
    log = tmp_path / "calls.log"
    (repo / "pyproject.toml").write_text("")
    (repo / "uv.lock").write_text("")
    (repo / PRE_COMMIT).write_text("repos: []\n")
    env = fake_bin(tmp_path, docker="exit 0", uv=f'echo "uv $*" >> {log}', git="exit 128")
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "pre-commit" not in log.read_text()
    # Setup makes the folder a repo itself (it runs `git init`); when even that fails, it says the real fix.
    assert "isn't a git repo yet" in done.stdout and "`git init` failed" in done.stdout
    assert "Fix: run `git init -b main` here" in done.stdout


def test_setup_installs_the_hooks_only_when_the_folder_is_the_git_repo(tmp_path):
    """`pre-commit install` works on the whole git repo it is run in. In a folder inside another repo
    it would put the hooks in that repo, where no .pre-commit-config.yaml is, and stop its commits."""
    outer = tmp_path / "outer"
    repo = setup_repo(outer / "apps" / "shop")
    log = tmp_path / "calls.log"
    for name, text in (("pyproject.toml", ""), ("uv.lock", ""), (PRE_COMMIT, "repos: []\n")):
        (repo / name).write_text(text)
    env = fake_bin(tmp_path, docker="exit 0", uv=f'echo "uv $*" >> {log}')  # the real git
    assert git(outer, "init", "-q").returncode == 0
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "pre-commit" not in log.read_text()
    assert "inside another git repo" in done.stdout and "git init" in done.stdout
    assert git(repo, "init", "-q").returncode == 0  # now the folder is a repo of its own
    done = run_setup(repo, env, "--no-db")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "uv run pre-commit install --hook-type pre-commit --hook-type pre-push" in log.read_text()


def test_a_staged_file_prettier_cannot_read_does_not_stop_the_commit(repo):
    """The format hook names each staged frontend file to Prettier, which exits 2 for one it has no
    parser for (a picture, a font, .prettierignore) unless told to pass over those."""
    listed = {s["id"]: s for s in tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]}
    assert listed["format-ts"]["per_file"] is True and listed["format-ts"]["paths"] == ["frontend/**"]
    assert listed["format-ts"]["run"] == ["pnpm", "exec", "prettier", "--check", "--ignore-unknown"]


def test_verify_checks_only_the_files_it_is_given(tmp_path):
    """The pre-commit hooks pass the staged files: only those are checked, whatever else changed."""
    show = "import sys; print('ARGS', sys.argv[1:])"
    repo = write_repo(
        tmp_path,
        [
            step("fmt-py", say(show), group="format", paths=["backend/**/*.py"], per_file=True, targets=["backend"]),
            step("fmt-ts", say(show), group="format", paths=["frontend/**"], per_file=True, targets=["."]),
            step("lint-py", say("print('LINT-ran')"), group="lint", paths=["backend/**/*.py"]),
        ],
    )
    (repo / "backend").mkdir()
    (repo / "backend/staged.py").write_text("x = 1\n")
    (repo / "backend/not_staged.py").write_text("y = 2\n")  # changed, but not part of this commit
    done = verify(repo, "--fast", "--only", "format", "--files", "backend/staged.py", "README.md")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ARGS ['backend/staged.py']" in done.stdout and "not_staged" not in done.stdout
    assert "LINT-ran" not in done.stdout and "skipped  fmt-ts" in done.stdout
    done = verify(repo, "--fast", "--only", "format", "--files")
    assert done.returncode == 0 and "ARGS" not in done.stdout  # nothing staged that the steps look at
    assert not (repo / ".rekha/logs/verify.jsonl").exists()  # a hook's run isn't a ladder run


# --- R-PR: the PR's sections --------------------------------------------------------------------------------


def pr_instance(rendered) -> dict[str, Any]:
    [instance] = instances(rendered("min-low"), "pr-shape")
    return instance


def problems(rendered, text: str) -> list[str]:
    """What check_body finds, after the rule's message (`the pull request isn't filled in: ...`)."""
    lib = load_tool("tools/checks/pr_shape.py")
    found = lib.check_body(text, pr_instance(rendered))
    assert all(v.what.startswith("the pull request isn't filled in: ") for v in found)
    return [v.what.split(": ", 1)[1] for v in found]


def test_pr_shape_rule_is_in_every_repo(repo):
    [instance] = instances(repo, "pr-shape")
    assert instance["rule"] == "R-PR" and instance["sections"] == SECTIONS
    assert instance["may_be_none"] == ["Picks made for you", "For you to do"]
    assert instance["bodies"] == ["**/*.pr.md"]
    assert (repo / "backend/tests/rules/planted/r_pr.py").read_text() == planted_test("pr-shape", "R-PR")


def test_pr_template_placeholder_text_counts_as_empty(rendered):
    assert problems(rendered, TEMPLATE) == [f"the {name} section is empty" for name in SECTIONS]


def test_a_filled_in_body_passes(rendered):
    assert problems(rendered, body(FILLED)) == []
    assert problems(rendered, body(FILLED, "###")) == []  # any heading level
    tidy = {f"{name}:" if i % 2 else name.upper(): text for i, (name, text) in enumerate(FILLED.items())}
    assert problems(rendered, body(tidy)) == []  # a trailing colon or other letter case is the same heading
    assert problems(rendered, "Intro line.\r\n\r\n" + body(FILLED).replace("\n", "\r\n")) == []


def test_a_missing_or_empty_section_is_named(rendered):
    unchecked = {k: v for k, v in FILLED.items() if k != "How it was checked"}
    assert problems(rendered, body(unchecked)) == ["the How it was checked section is missing"]
    empty = FILLED | {"For you to do": "<!-- A yes. -->\n<!--\nmore\n-->"}
    assert problems(rendered, body(empty)) == ["the For you to do section is empty"]
    blank = FILLED | {"What changed": "   \n\t\n"}
    assert problems(rendered, body(blank)) == ["the What changed section is empty"]


def test_none_is_an_answer_only_where_the_template_says_so(rendered):
    for nothing in ("None", "none.", "**None**", "N/A", "n/a", "-", "TBD", "TODO", "..."):
        found = problems(rendered, body(FILLED | {"How it was checked": nothing}))
        assert found == ["the How it was checked section says nothing"], nothing
    assert problems(rendered, body(FILLED | {"For you to do": "None."})) == []
    assert problems(rendered, body(FILLED | {"For you to do": "N/A"})) == ["the For you to do section says nothing"]
    assert (
        problems(
            rendered, body(FILLED | {"How it was checked": "None needed: a one-line copy fix, read by the owner."})
        )
        == []
    )


def test_headings_in_code_blocks_and_comments_are_not_headings(rendered):
    fenced = body(FILLED | {"What changed": "A script:\n\n```sh\n## How it was checked\nmake test\n```"})
    no_tests = fenced.replace("## How it was checked\n\n" + FILLED["How it was checked"] + "\n\n", "")
    assert problems(rendered, no_tests) == ["the How it was checked section is missing"]
    commented = (
        body({k: v for k, v in FILLED.items() if k != "For you to do"}) + "<!--\n## For you to do\nlooked at it\n-->\n"
    )
    assert problems(rendered, commented) == ["the For you to do section is missing"]
    code_only = body(FILLED | {"How it was checked": "```\n212 passed\n```"})
    assert problems(rendered, code_only) == []  # output in a code block is something written


def test_a_section_is_what_follows_until_the_next_heading_of_its_level(rendered):
    nested = body(FILLED | {"How it was checked": "### Unit\n\n212 passed, failed first."})
    assert problems(rendered, nested) == []
    hollow = body(FILLED | {"How it was checked": "### Unit\n\n<!-- later -->"})
    assert problems(rendered, hollow) == ["the How it was checked section is empty"]


def test_one_text_cannot_fill_several_sections(rendered):
    """A section ends at the next required heading whatever its level, so headings of falling levels
    (`# What changed`, `## How it was checked`, ...) with one line under the last don't count as four answers."""
    falling = (
        "".join(f"{'#' * min(n, 6)} {name}\n" for n, name in enumerate(SECTIONS, 1)) + "\nOne line for all of them.\n"
    )
    assert problems(rendered, falling) == [f"the {name} section is empty" for name in SECTIONS[:-1]]
    wrapped = "# What changed\n\n" + body({k: v for k, v in FILLED.items() if k != "What changed"})
    assert problems(rendered, wrapped) == ["the What changed section is empty"]
    kept = body(FILLED | {"How it was checked": "### How it was checked by hand\n\nTwo people ran them."})
    assert problems(rendered, kept) == []  # a sub-heading that only starts like a required one stays inside


@pytest.mark.parametrize(
    "text",
    ["<br>", "&nbsp;", "\u200b", "<details></details>", "<p> </p>", "[later]: https://example.test/x", "&#160;\n<br/>"],
)
def test_text_github_does_not_show_fills_nothing(rendered, text):
    found = problems(rendered, body(FILLED | {"How it was checked": text}))
    assert found == ["the How it was checked section is empty"], text


@pytest.mark.parametrize(
    "text",
    [
        "N.A.",
        "nil",
        "Not applicable",
        "> None",
        "None\n\nNone",
        "- None\n- n/a",
        "(none)",
        "—",
        "---",
        "- [ ]",
        "?",
        "No.",
        "~~None~~",
        "pending",
        "WIP",
    ],
)
def test_more_ways_to_say_nothing(rendered, text):
    found = problems(rendered, body(FILLED | {"How it was checked": text}))
    assert found == ["the How it was checked section says nothing"], text


def test_real_answers_that_look_slight_still_count(rendered):
    for text in (
        "![the order page](https://example.test/a.png)",  # a screenshot
        '<img width="300" src="https://example.test/a.png">',  # as GitHub pastes one
        "None of the tests changed; 212 passed.",
        "No reviewer found anything.\n\n- None\n",
        "[^1]\n\n[^1]: 212 passed.",
        "`make verify`",
        "<https://example.test/runs/212>",  # a link written the short way is no empty tag
        "x < 5 and y > 3",
    ):
        assert problems(rendered, body(FILLED | {"How it was checked": text})) == [], text
    assert problems(rendered, body(FILLED | {"For you to do": "- None\n"})) == []
    assert problems(rendered, body(FILLED | {"For you to do": "None\nn/a"})) == [
        "the For you to do section says nothing"
    ]


def test_the_templates_placeholder_with_its_comment_marks_taken_off_is_not_an_answer(tmp_path, rendered):
    """The PR template's placeholders read like answers once `<!--` and `-->` are deleted; they aren't."""
    lib = load_tool("tools/checks/pr_shape.py")
    instance = pr_instance(rendered)
    assert instance["template"] == ".github/pull_request_template.md"
    (tmp_path / ".github").mkdir()
    (tmp_path / instance["template"]).write_text(TEMPLATE)

    def found(text: str) -> list[str]:
        return [v.what.split(": ", 1)[1] for v in lib.check_body(text, instance, root=tmp_path)]

    bare = TEMPLATE.replace("<!-- ", "").replace(" -->", "")
    assert found(bare) == [f"the {name} section still holds the template's placeholder" for name in SECTIONS]
    nearly = bare.replace("what you tried as a user", "what I tried as a user")  # copied, a word changed
    assert "the How it was checked section still holds the template's placeholder" in found(nearly)
    assert found(body(FILLED)) == []
    assert found(TEMPLATE) == [f"the {name} section is empty" for name in SECTIONS]
    (tmp_path / instance["template"]).unlink()  # a repo without the template: nothing to compare with
    assert found(body(FILLED)) == [] and found(TEMPLATE) == [f"the {name} section is empty" for name in SECTIONS]


def test_ci_reads_the_body_from_the_pull_request_event(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    event = tmp_path / "event.json"

    def shape_run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        base = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
        return subprocess.run(
            [sys.executable, "tools/checks/pr_shape.py", *args],
            cwd=repo,
            env={**base, **(env or {})},
            text=True,
            capture_output=True,
            timeout=60,
        )

    event.write_text(json.dumps({"pull_request": {"number": 3, "body": TEMPLATE}}))
    done = shape_run(env={"GITHUB_EVENT_PATH": str(event)})
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout.startswith("R-PR broken in the pull request's body:")
    assert "Fix: " in done.stdout and "Why: docs/rules.md#r-pr" in done.stdout
    event.write_text(json.dumps({"pull_request": {"number": 3, "body": body(FILLED)}}))
    done = shape_run(env={"GITHUB_EVENT_PATH": str(event)})
    assert done.returncode == 0, done.stdout + done.stderr
    event.write_text(json.dumps({"pull_request": {"number": 3, "body": None}}))  # GitHub's empty body
    done = shape_run(env={"GITHUB_EVENT_PATH": str(event)})
    assert done.returncode == 1 and "the What changed section is missing" in done.stdout, done.stdout + done.stderr
    event.write_text(json.dumps({"ref": "refs/heads/main"}))  # a push: no pull request to check
    done = shape_run(env={"GITHUB_EVENT_PATH": str(event)})
    assert done.returncode == 2 and "--body-file" in done.stderr
    done = shape_run()
    assert done.returncode == 2 and "--body-file" in done.stderr
    saved = repo / "draft.md"
    saved.write_text(body(FILLED | {"How it was checked": ""}))
    done = shape_run("--body-file", "draft.md")
    assert done.returncode == 1 and broken(done, "R-PR") == ["draft.md:5"], done.stdout + done.stderr


def test_saved_bodies_are_checked_like_any_rule(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "notes").mkdir()
    (repo / "notes/next.pr.md").write_text(body(FILLED | {"How it was checked": "<!-- later -->"}))
    (repo / "notes/other.md").write_text(TEMPLATE)  # not a saved PR body
    done = checks_with(repo, {}, "pr-shape")
    assert done.returncode == 1 and broken(done, "R-PR") == ["notes/next.pr.md:5"], done.stdout + done.stderr
    done = checks_with(repo, {}, "pr-shape", "notes/other.md")
    assert done.returncode == 0, done.stdout + done.stderr


def test_planted_test_passes_with_rekhas_python(tmp_path, rendered):
    """The check is standard library only, so its planted test runs without installing the repo."""
    repo = copy_of(rendered("full-high"), tmp_path)
    done = pytest_in(repo, "backend/tests/rules/planted/r_pr.py")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert not [p for p in repo.rglob("*") if "_planted_" in p.name]


# --- R038: Renovate's pull requests fill the four sections too -------------------------------------------------

# The fields Renovate fills in prBodyTemplate (docs.renovatebot.com/configuration-options/#prbodytemplate).
# Its default template is all eight in a row, with no section of R-PR's.
RENOVATE_FIELDS = ("header", "table", "warnings", "notes", "changelogs", "configDescription", "controls", "footer")
RENOVATE_DEFAULT = "".join(f"{{{{{{{name}}}}}}}" for name in RENOVATE_FIELDS)
# What Renovate puts in each field for an ordinary update (made-up packages and links).
RENOVATE_SAMPLE = {
    "header": "",
    "table": (
        "This PR contains the following updates:\n\n"
        "| Package | Type | Update | Change |\n|---|---|---|---|\n"
        "| [example-widget](https://example.test/example-widget) | dependencies | minor | `1.2.0` -> `1.3.0` |\n"
        "| [example-gauge](https://example.test/example-gauge) | devDependencies | patch | `4.0.1` -> `4.0.2` |\n\n"
    ),
    "warnings": "",
    "notes": "",
    "changelogs": (
        "---\n\n### Release Notes\n\n<details>\n<summary>example/widget (example-widget)</summary>\n\n"
        "### [`v1.3.0`](https://example.test/example-widget/releases/v1.3.0)\n\n"
        "#### Tests\n\n- faster fixtures\n\n</details>\n\n"
    ),
    "configDescription": (
        "---\n\n### Configuration\n\n📅 **Schedule**: Branch creation - At any time (no schedule defined), "
        "Automerge - At any time (no schedule defined).\n\n🚦 **Automerge**: Disabled by config. Please merge "
        "this manually once you are satisfied.\n\n♻ **Rebasing**: Whenever PR is behind base branch, or you "
        "tick the rebase/retry checkbox.\n\n🔕 **Ignore**: Close this PR and you won't be reminded about these "
        "updates again.\n\n"
    ),
    "controls": "---\n\n - [ ] <!-- rebase-check -->If you want to rebase/retry this PR, check this box\n\n",
    "footer": "---\n\nThis PR was generated by [Mend Renovate](https://example.test/renovate).",
}


def renovate_body(template: str, fields: dict[str, str]) -> str:
    """The body Renovate writes: each `{{{field}}}` filled in, trimmed, blank lines folded, and its hidden debug
    note added (lib/workers/repository/update/pr/body). The template uses only plain fields, so this is what
    Handlebars makes of it."""
    body = template
    for name in RENOVATE_FIELDS:
        body = body.replace(f"{{{{{{{name}}}}}}}", fields.get(name, ""))
    assert "{{" not in body, body
    body = re.sub(r"\n\n\n+", "\n\n", body.strip())
    return body + "\n<!--renovate-debug:eyJ0ZXN0Ijp0cnVlfQ==-->\n"


GITHUB_BODY_LIMIT = 60_000  # the most Renovate puts in a pull request body on GitHub


def renovate_cut(body: str, limit: int = GITHUB_BODY_LIMIT) -> str:
    """How Renovate fits a body over the limit when it hasn't cut its fields first (every Renovate before
    4 Dec 2026, renovatebot/renovate#47462; later ones cut `changelogs` and `notes` first and keep this as
    the last resort): a note on top, then the text between the last "### Release Notes" and the
    "### Configuration" after it is cut to fit, or, without those headings, the end of the body."""
    if len(body) < limit:
        return body
    note = "> [!NOTE]\n> This PR body was truncated due to platform limits.\n\n"
    notice = "\n\n> [!IMPORTANT]\n> PR body was truncated to here.\n"
    text = note + body
    parts = re.fullmatch(r"(.*### Release Notes)(.*)### Configuration(.*)", text, re.S)
    divider = "\n\n</details>\n\n---\n\n### Configuration"
    room = limit - len(notice) - (len(parts[1]) + len(parts[3]) + len(divider) if parts else 0)
    if parts is None or room <= 0:
        return text[: limit - len(notice)] + notice
    return parts[1] + parts[2][:room] + notice + divider + parts[3]


def shape_of(repo: Path, tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    """tools/checks/pr_shape.py on a body, as the pull request workflow runs it (the same check_body)."""
    path = tmp_path / "renovate.pr.md"
    path.write_text(body)
    return subprocess.run(
        [sys.executable, "tools/checks/pr_shape.py", "--body-file", str(path)],
        cwd=repo,
        text=True,
        capture_output=True,
        timeout=60,
    )


def renovate_template(repo: Path) -> str:
    template = json.loads((repo / "renovate.json").read_text()).get("prBodyTemplate")
    assert isinstance(template, str) and template, "renovate.json has no prBodyTemplate"
    return template


def test_renovate_writes_every_field_it_has_and_nothing_handlebars_would_read_otherwise(repo):
    """Only Renovate's plain fields, each once, so nothing it would show is lost (the rebase box in
    `controls` included) and the body is exactly the template with the fields filled in."""
    template = renovate_template(repo)
    used = re.findall(r"\{\{.*?\}\}+", template)
    assert sorted(used) == sorted(f"{{{{{{{name}}}}}}}" for name in RENOVATE_FIELDS), used
    for name in SECTIONS:
        assert re.search(rf"^## {re.escape(name)}$", template, re.M), name


@pytest.mark.parametrize(
    "fields",
    [RENOVATE_SAMPLE, {}, {k: v.strip() for k, v in RENOVATE_SAMPLE.items()}],
    ids=["an-update", "every-field-empty", "fields-without-line-ends"],  # a field's last line never runs on
)
def test_a_renovate_body_passes_r_pr(tmp_path, repo, fields):
    """R038: Renovate's pull requests are checked like any other (no bot is let off R-PR), so renovate.json's
    body template fills each of the four sections with what is true of every update it opens."""
    body = renovate_body(renovate_template(repo), fields)
    done = shape_of(repo, tmp_path, body)
    assert done.returncode == 0, done.stdout + done.stderr + "\n--- body\n" + body
    for name in SECTIONS:  # a blank line first: right after an HTML block (`</details>`) GitHub shows no heading
        assert re.search(rf"(?:\A|\n\n)## {re.escape(name)}\n", body), (name, body)
    days = json.loads((repo / "renovate.json").read_text())["minimumReleaseAge"]
    assert days in body  # What changed says how long each release has waited
    if fields:
        assert "example-widget" in body.split("## How it was checked")[0]  # the updates table is under What changed
        after = body.split("## For you to do")[1]  # the release notes and Renovate's own controls come last
        assert "### Release Notes" in after and "rebase-check" in after


def test_a_renovate_body_cut_to_githubs_limit_keeps_the_sections(tmp_path, repo):
    """Release notes can run past what a body may hold (a grouped update, a long changelog). Renovate then cuts
    the text between its release notes and its configuration, so the four sections come before the release
    notes: a cut body still passes R-PR."""
    notes = "".join(f"- example-widget change {n}: faster fixtures and clearer errors\n" for n in range(1500))
    fields = {
        **RENOVATE_SAMPLE,
        "changelogs": RENOVATE_SAMPLE["changelogs"].replace("- faster fixtures\n", notes),
    }
    body = renovate_body(renovate_template(repo), fields)
    assert len(body) > GITHUB_BODY_LIMIT
    cut = renovate_cut(body)
    assert len(cut) <= GITHUB_BODY_LIMIT and "truncated to here" in cut
    done = shape_of(repo, tmp_path, cut)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "rebase-check" in cut  # Renovate's own controls survive the cut too


def test_a_renovate_body_passes_with_the_pr_templates_placeholders_in_the_repo(tmp_path, rendered):
    """Plan 05's PR template: none of the Renovate sections reads like its placeholder."""
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / ".github/pull_request_template.md").write_text(TEMPLATE)
    done = shape_of(repo, tmp_path, renovate_body(renovate_template(repo), RENOVATE_SAMPLE))
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("template", ["", RENOVATE_DEFAULT], ids=["empty", "renovates-default"])
def test_a_renovate_body_without_the_sections_fails_r_pr(tmp_path, rendered, template):
    """Without the body template (Renovate's own default) or with an empty one, R-PR fails, naming each
    missing section: the bot gets no exemption."""
    repo = rendered("min-low")
    done = shape_of(repo, tmp_path, renovate_body(template, RENOVATE_SAMPLE))
    assert done.returncode == 1, done.stdout + done.stderr
    missing = [name for name in SECTIONS if f"the {name} section is missing" in done.stdout]
    assert missing == SECTIONS, done.stdout
    done = shape_of(repo, tmp_path, renovate_body(template, {}))
    assert done.returncode == 1 and done.stdout.count(" section is missing") == len(SECTIONS), done.stdout


# --- in installed repos (the sample tests) -------------------------------------------------------------------


@pytest.mark.sample
def test_planted_violation_is_caught(installed):
    repo = installed("full-high")
    done = pytest_in(repo, "backend/tests/rules/planted/r_pr.py")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert not [p for p in repo.rglob("*_planted_*") if "node_modules" not in p.parts and ".venv" not in p.parts]


@pytest.mark.sample
def test_the_hooks_refuse_a_commit_with_a_secret_and_take_a_clean_one(installed):
    """In the installed repo, made a git repo for this test only: pre-commit accepts the config,
    setup installs both hooks, a staged secret stops the commit, a clean file goes in."""
    repo = installed("full-high")
    # `make setup` made the folder a git repo itself, on main, and put the hooks in at once (the try fixes).
    assert git(repo, "branch", "--show-current").stdout.strip() == "main"
    for hook in ("pre-commit", "pre-push"):
        assert (repo / ".git/hooks" / hook).is_file(), hook
    kept = repo.parent / f"{repo.name}.git-from-setup"  # set aside, and put back after this test's own repo
    (repo / ".git").rename(kept)
    token = "rekha_test_" + "4f9c2a7e1b8d3c6f0a5e9b2d"  # made up
    secret = repo / "backend/modules/_t8_secret.py"
    clean = repo / "backend/modules/_t8_clean.py"
    picture = repo / "frontend/public/_t8 made up.png"
    made_public = not picture.parent.exists()
    try:
        assert git(repo, "init", "-q").returncode == 0
        done = in_repo(repo, "uv", "run", "pre-commit", "validate-config", PRE_COMMIT)
        assert done.returncode == 0, done.stdout + done.stderr
        tool = re.search(r"^TOOL := (.+)$", (repo / "Makefile").read_text(), re.M)
        assert tool, "the Makefile has no TOOL line"
        # `make setup`'s own steps, without the database: in a git repo now, it installs the hooks
        done = in_repo(repo, *tool.group(1).split(), "tools/setup.py", "--no-db")
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
        for hook in ("pre-commit", "pre-push"):
            assert (repo / ".git/hooks" / hook).is_file(), hook
        secret.write_text(f'"""Made up for a test."""\n\napi_token = "{token}"\n')
        git(repo, "add", secret.relative_to(repo).as_posix())
        done = git(repo, "commit", "-qm", "a secret")
        out = done.stdout + done.stderr
        assert done.returncode != 0 and "R-SECRETS broken in backend/modules/_t8_secret.py" in out, out[-4000:]
        assert token not in out
        assert git(repo, "rev-parse", "-q", "--verify", "HEAD").returncode != 0  # nothing was committed
        git(repo, "rm", "-q", "--cached", secret.relative_to(repo).as_posix())
        secret.unlink()
        clean.write_text('"""Made up for a test."""\n\nANSWER = 42\n')
        git(repo, "add", clean.relative_to(repo).as_posix())
        done = git(repo, "commit", "-qm", "a clean file")
        assert done.returncode == 0, (done.stdout + done.stderr)[-4000:]
        # a deleted file, and a new one no formatter knows, with a space in its name
        picture.parent.mkdir(exist_ok=True)
        picture.write_bytes(b"\x89PNG\r\n\x1a\n made up")
        git(repo, "rm", "-q", clean.relative_to(repo).as_posix())
        git(repo, "add", picture.relative_to(repo).as_posix())
        done = git(repo, "commit", "-qm", "a picture, and a file removed")
        assert done.returncode == 0, (done.stdout + done.stderr)[-4000:]
        assert git(repo, "show", "--stat", "--format=", "HEAD").stdout.count("|") == 2
    finally:
        secret.unlink(missing_ok=True)
        clean.unlink(missing_ok=True)
        picture.unlink(missing_ok=True)
        if made_public:
            shutil.rmtree(picture.parent, ignore_errors=True)
        shutil.rmtree(repo / ".git", ignore_errors=True)
        kept.rename(repo / ".git")


# --- the Postgres image (plan 08 T11, R048): CI's database --------------------------------------------------------


def test_ci_starts_the_database_through_make(repo):
    """The workflow starts the database the way a laptop does, `make setup` with docker-compose.yml, so the image
    pinned by digest there is the only one: verify.yml names no second image (no `services:`, no container)."""
    text = (repo / WORKFLOW).read_text()
    assert "image:" not in text and "postgres:" not in text
    for name, job in workflow(repo)["jobs"].items():
        assert not {"services", "container"} & set(job), name
        commands = [s["run"] for s in job["steps"] if "run" in s]
        assert "make setup" in commands, name
        first = commands.index("make setup")
        assert all(c.startswith("uv run python -P tools/checks/") for c in commands[:first]), name
