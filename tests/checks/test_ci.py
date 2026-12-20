"""Plan 03 T8: the commit and pull request moments (section 05, moments 4 to 6).

- pre-commit checks the staged files (format, lint, the rule checks, the secret scan, the generated
  files); pre-push runs `make verify-fast`. Nothing documents a way round them.
- verify.yml: on `pull_request` (never `pull_request_target`) with a read-only token and no secrets;
  the job named `verify` (the required check) runs the guard's CI check from the base branch's copy
  before any of the pull request's code, then `make setup`, the PR's shape, `make verify` and, from
  Medium, the vulnerability audit; `e2e` runs `make e2e`.
- R-PR (pr-shape): each of section 08's seven headings is in the PR's body with something written under it.
- R-GUARDS (guard-owners, Medium and up): CODEOWNERS makes the owner the only code owner of every guard file.

Static tests render the fixture profiles and run the stdlib-only checks with Rekha's Python. The sample
tests run the planted tests and the hooks in installed repos."""

from __future__ import annotations

import hashlib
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
from tests.pack.conftest import TEMPLATES, load_tool, make_targets, pack_versions, render_variant
from tests.pack.test_setup import fake_bin, run_setup, setup_repo
from tests.pack.test_verify_ladder import say, step, verify, write_repo

WORKFLOW = ".github/workflows/verify.yml"
PRE_COMMIT = ".pre-commit-config.yaml"
CODEOWNERS = ".github/CODEOWNERS"
BASE_GUARD = "python3 -I .rekha/base/tools/guard/ci.py"
OWN_GUARD = "python3 -I tools/guard/ci.py"
OWNER = "rekha-test-owner"  # made up
SECTIONS = ["Decision", "What changed", "Tests", "Checked as a user", "Reviews", "Defaulted", "Picks made for you"]
# The PR template plan 05 writes (core/templates/.github/pull_request_template.md): each section's
# placeholder is an HTML comment, which GitHub doesn't show.
TEMPLATE = """## Decision

<!-- The decision id (from `make decision NAME=<short-name>`) and the owner's words, quoted. -->

## What changed

<!-- In plain words. Add the impact list: what else uses what you changed. -->

## Tests

<!-- Which `make verify` level ran, the counts, and the proof the new tests failed first and then passed. -->

## Checked as a user

<!-- The steps you clicked or ran, and the screenshots. -->

## Reviews

<!-- Who checked what, and which must-fix and should-fix findings were fixed. -->

## Defaulted

<!-- Questions you answered with your own recommendation, for the owner to overturn. Write "None" if there are none. -->

## Picks made for you

<!-- Where the spec was silent and you decided (R068): each pick, and its spec page line. Write "None" if none. -->
"""
FILLED = {
    "Decision": "0007: the owner said “yes, show the total”.",
    "What changed": "The order page shows the total. Impact: the order list links to it.",
    "Tests": "`make verify`: 212 passed. The new test failed first (`AssertionError: total`), then passed.",
    "Checked as a user": "Signed in as staff, opened an order, saw the total. Screenshots: phone and desktop.",
    "Reviews": "The spec reviewer: no findings. The code reviewer: one should-fix (rounding), fixed with a test.",
    "Defaulted": "None",
    "Picks made for you": "None",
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


def medium(tmp_path: Path) -> Path:
    def to_medium(data: dict) -> None:
        data["strictness"] = data["answers"]["B1"] = "medium"

    return render_variant(tmp_path, "medium", to_medium, profile="full-high")


def with_owner(tmp_path: Path, login: str = OWNER) -> Path:
    def owned(data: dict) -> None:
        data["identities"] = {"owner_github_login": login, "owner_github_id": 1}

    return render_variant(tmp_path, "owned", owned, profile="full-high")


# --- verify.yml ---------------------------------------------------------------------------------------------


def test_workflow_uses_pull_request_and_a_read_only_token(repo):
    wf = workflow(repo)
    on = wf[True]
    assert set(on) == {"pull_request", "push"}
    assert on["push"] == {"branches": ["main"]}
    assert "edited" in on["pull_request"]["types"]  # a body filled in later is checked again (R-PR)
    # R059, R060: the guard's check reads pull requests (a bot's commits) too.
    assert wf["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert all("permissions" not in job for job in wf["jobs"].values())  # no job asks for more
    text = (repo / WORKFLOW).read_text()
    for never in ("pull_request_target", "workflow_run", "secrets.", "GITHUB_TOKEN"):
        assert never not in text, never
    # The job's own token reaches the guard's steps only, as GH_TOKEN for `gh api`.
    with_token = [s["name"] for job in wf["jobs"].values() for s in job["steps"] if "github.token" in json.dumps(s)]
    assert with_token and all(name.startswith("Guard check") for name in with_token), with_token
    assert text.count("github.token") == len(with_token)
    for job in wf["jobs"].values():
        for s in job["steps"]:
            if s.get("uses", "").startswith("actions/checkout@"):
                assert s["with"]["persist-credentials"] is False  # the token isn't left in .git/config


def test_only_pull_requests_into_main_run_the_workflow(repo):
    """A required check belongs to the commit, not the pull request, and the newest result counts. So a
    second pull request from the same branch into another branch (one with no guard, and with its own
    well-filled body) must not be able to put a passing `verify` on the commit: the guard's base copy and
    R-PR read the pull request, and would be reading the wrong one."""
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
    # plan 04's: the checks branch protection requires (protect.py) and merge.py waits for, each a job here
    # (R035 made it both jobs, `required_checks`, where it was `verify` alone)
    merge = tomllib.loads((repo / "tools/guard/config.toml").read_text())["merge"]
    assert merge["required_checks"] == ["verify", "e2e"] and "required_check" not in merge
    assert set(merge["required_checks"]) == {job["name"] for job in jobs.values()}


def test_workflow_runs_make_targets_only(repo):
    """Every `run:` is one `make` target or one tool, as a person would run it; the only others are
    the guard's two lines (it must run without the pull request's environment)."""
    targets = make_targets(repo)
    for line in runs(repo):
        assert "\n" not in line.strip() and "${{" not in line and "&&" not in line and "|" not in line, line
        if line in (BASE_GUARD, OWN_GUARD):
            continue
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


def test_the_guard_runs_the_base_branchs_copy_before_any_of_the_prs_code(repo):
    """plan 04's ci.py: check out with fetch-depth 0 and run the base's copy, so a pull request can't
    change the check that judges it; the PR's own copy only while the base has none."""
    s = steps(repo, "verify")
    assert s[0]["uses"].startswith("actions/checkout@") and s[0]["with"]["fetch-depth"] == 0
    assert "ref" not in s[0]["with"] and "path" not in s[0]["with"]
    base = s[1]
    assert base["uses"].startswith("actions/checkout@") and base["if"] == "github.event_name == 'pull_request'"
    assert base["with"] == {
        "ref": "${{ github.event.pull_request.base.sha }}",
        "path": ".rekha/base",
        "sparse-checkout": "tools/guard",
        "sparse-checkout-cone-mode": False,
        "persist-credentials": False,
    }
    on_base = "hashFiles('.rekha/base/tools/guard/ci.py') != ''"
    assert s[2]["run"] == BASE_GUARD
    assert s[2]["if"] == f"github.event_name == 'pull_request' && {on_base}"
    assert s[3]["run"] == OWN_GUARD
    assert s[3]["if"] == (
        "github.event_name == 'pull_request' && hashFiles('.rekha/base/tools/guard/ci.py') == '' "
        "&& hashFiles('tools/guard/ci.py') != ''"
    )
    # only the read-only workflow token, so the guard can read the PR's commits through the API (R063)
    assert s[2]["env"] == s[3]["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert all("run" not in x for x in s[4:6])  # then the tools are installed (actions, no code of the PR's)
    assert [x for x in s[:4] if "run" in x] == [s[2], s[3]]  # nothing of the PR's runs before the guard
    assert "make setup" == [x["run"] for x in s if "run" in x][2]
    # the base's copy sits in the workspace: git, ruff and the checks leave it alone
    assert ".rekha/base/" in (repo / ".gitignore").read_text().splitlines()


def test_the_prs_shape_is_checked_on_pull_requests(repo):
    [shape] = [s for s in steps(repo, "verify") if s.get("run") == "uv run python -P tools/checks/pr_shape.py"]
    assert shape["if"] == "github.event_name == 'pull_request'"
    verify_runs = runs(repo, "verify")
    assert verify_runs.index("make setup") < verify_runs.index(shape["run"])  # uv run never locks for itself


def test_audit_step_follows_the_level(tmp_path, rendered):
    audit = "uv run python -P tools/checks/dep_audit.py"
    assert audit not in runs(rendered("min-low"))  # Low: weekly, from the nightly workflow (plan 06)
    for repo in (medium(tmp_path), rendered("full-high")):
        verify_runs = runs(repo, "verify")
        assert audit in verify_runs and verify_runs.index("make verify") < verify_runs.index(audit)
        assert audit not in runs(repo, "e2e")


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
    token = {"GH_TOKEN": "${{ github.token }}"}  # the guard steps' only env: the read-only token (R063)
    assert all(s.get("env", token) == token for j in wf["jobs"].values() for s in j["steps"])
    assert all(s["name"].startswith("Guard check") for j in wf["jobs"].values() for s in j["steps"] if "env" in s)


# --- pre-commit --------------------------------------------------------------------------------------------


def test_pre_commit_checks_the_staged_files(repo):
    config = yaml.safe_load((repo / PRE_COMMIT).read_text())
    assert config["default_install_hook_types"] == ["pre-commit", "pre-push"]
    assert config["default_stages"] == ["pre-commit"]
    assert config["minimum_pre_commit_version"] == pack_versions()["pre_commit"]
    assert [r["repo"] for r in config["repos"]] == ["local"]  # nothing downloaded at commit time
    tool = f"uv run --no-project --python {pack_versions()['python']} python -P"
    staged = {
        "format": f"{tool} tools/verify.py --fast --only format --files",
        "lint": f"{tool} tools/verify.py --fast --only lint --files",
        "checks": f"{tool} tools/verify.py --fast --only checks --files",
        "secret-scan": f"{tool} tools/checks/run.py secret-scan",
        "generated": f"{tool} tools/verify.py --fast --only api-drift --files",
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
        if not path.is_file() or rel.startswith(("tools/guard/", ".claude/")) or "node_modules" in path.parts:
            continue  # plan 04's guard and deny rules name the flags they block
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


# --- R-GUARDS: CODEOWNERS -----------------------------------------------------------------------------------


GUARDED = [
    "/.claude/",
    "/.rekha/",
    "/tools/",
    "/.github/",
    "/.github/workflows/",
    "/.githooks/",
    "/Makefile",
    "/GNUmakefile",
    "/makefile",
    "/.pre-commit-config.yaml",
    "/pnpm-workspace.yaml",
    "/renovate.json",
    "/uv.toml",
    "/.npmrc",
    "/frontend/.npmrc",
    "/.pnpmfile.cjs",
    "/ruff.toml",
    "/.ruff.toml",
    "/pyrightconfig.json",
    "/.semgrepignore",
    "/.gitleaksignore",
    "/pytest.ini",
    "/conftest.py",
    "/docs/decisions/",
]


OWNED: dict[str, Path] = {}  # one render with the owner's login, shared by the tests that put it back


def owner_lines(text: str) -> list[list[str]]:
    return [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def test_codeowners_only_at_medium_and_up(tmp_path, rendered):
    low = rendered("min-low")
    assert not (low / CODEOWNERS).exists() and not instances(low, "guard-owners")
    assert not (low / "backend/tests/rules/planted/r_guards.py").exists()
    manifest = json.loads((low / ".rekha/manifest.json").read_text())["files"]
    assert CODEOWNERS not in manifest
    for repo in (medium(tmp_path), rendered("full-high")):
        assert (repo / CODEOWNERS).is_file()
        [instance] = instances(repo, "guard-owners")
        assert instance["rule"] == "R-GUARDS" and instance["codeowners"] == CODEOWNERS
        assert (repo / "backend/tests/rules/planted/r_guards.py").read_text() == planted_test(
            "guard-owners", "R-GUARDS"
        )
        kinds = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
        assert kinds[CODEOWNERS]["kind"] == "owned"


def test_codeowners_names_the_owner_for_every_guard_file(tmp_path, rendered):
    """With the owner's login (init step 10), every guard path is the owner's alone; before it, the
    placeholder stands in with a TODO saying how it gets filled in."""
    owned = with_owner(tmp_path)
    assert owner_lines((owned / CODEOWNERS).read_text()) == [[p, f"@{OWNER}"] for p in GUARDED]
    [instance] = instances(owned, "guard-owners")
    assert instance["guarded"] == GUARDED and instance["owner"] == OWNER
    placeholder = rendered("full-high")
    text = (placeholder / CODEOWNERS).read_text()
    [instance] = instances(placeholder, "guard-owners")
    assert instance["owner"] == "" and instance["placeholder"] == "@REKHA_OWNER_TODO"
    assert owner_lines(text) == [[p, "@REKHA_OWNER_TODO"] for p in GUARDED]
    assert "# TODO(init step 10)" in text
    assert re.fullmatch(r"@[A-Z_]+", instance["placeholder"])  # `_` is never in a GitHub login


def test_a_fresh_render_breaks_no_guard_or_pr_rule(repo):
    for capability in ("guard-owners", "pr-shape", "empty"):
        done = checks_with(repo, {}, capability)
        assert done.returncode == 0, (capability, done.stdout + done.stderr)


@pytest.mark.parametrize("remote", ["https://github.com/example-test/app.git", "git@github.com:example-test/app.git"])
def test_the_placeholder_fails_once_the_repo_is_on_github(tmp_path, rendered, remote):
    """A GitHub remote is what counts (the workflow's checkout has one), not running in GitHub Actions:
    Rekha's own CI runs these checks in sample repos that have no remote."""
    repo = copy_of(rendered("full-high"), tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    for env in ({}, {"GITHUB_ACTIONS": "true"}):
        done = checks_with(repo, env, "guard-owners")
        assert done.returncode == 0, done.stdout + done.stderr  # no GitHub remote yet: nothing to own
    git(repo, "remote", "add", "elsewhere", "https://git.example.test/app.git")
    assert checks_with(repo, {}, "guard-owners").returncode == 0
    git(repo, "remote", "add", "origin", remote)
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and broken(done, "R-GUARDS") == [CODEOWNERS], done.stdout + done.stderr
    assert "@REKHA_OWNER_TODO" in done.stdout and "owner_github_login" in done.stdout


def test_a_filled_in_owner_passes_on_github(tmp_path):
    repo = with_owner(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    git(repo, "remote", "add", "origin", "https://github.com/example-test/app.git")
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("/.claude/hooks/ @someone-else", "`.claude/hooks/"),  # a later line takes part of a folder
        ("* @someone-else", "`.claude/"),  # a catch-all at the end wins everywhere
        ("*.py @someone-else", "`tools/checks/"),  # by extension, inside a guard folder
        ("/Makefile", "`Makefile`"),  # a line with no owner leaves the file with none
        ("/.github/ @rekha-test-owner @someone-else", "`.github/"),  # a second owner could approve alone
        ("tools/ @someone-else", "`tools/guard/"),  # unanchored: a `tools` folder anywhere
    ],
)
def test_a_later_line_that_takes_a_guard_file_away_is_caught(tmp_path, line, words):
    repo = with_owner(tmp_path)
    path = repo / CODEOWNERS
    path.write_text(path.read_text() + line + "\n")
    done = checks_with(repo, {}, "guard-owners")
    last = f"{CODEOWNERS}:{len(path.read_text().splitlines())}"
    assert done.returncode == 1 and set(broken(done, "R-GUARDS")) == {last}, done.stdout + done.stderr
    assert words in done.stdout


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ("/.git* @someone-else", "`.github/"),  # git's own reading: `.git*` is the folder .github, so all in it
        ("/tools/gu* @someone-else", "`tools/guard/"),
        ("/tools/g?ard @someone-else", "`tools/guard/"),
        ("dec*ions @someone-else", "`docs/decisions/"),
    ],
)
def test_a_later_wildcard_that_may_name_a_guard_folder_is_caught(tmp_path, line, words):
    """GitHub's page says only that `docs/*` stops at the files directly in docs/. For any other name
    ending in a wildcard, git's own rule (and so, most likely, GitHub's) is that it names a folder too,
    and all that is in it. Both readings must leave the guard files with the owner."""
    repo = with_owner(tmp_path)
    path = repo / CODEOWNERS
    path.write_text(path.read_text() + line + "\n")
    done = checks_with(repo, {}, "guard-owners")
    last = f"{CODEOWNERS}:{len(path.read_text().splitlines())}"
    assert done.returncode == 1 and last in broken(done, "R-GUARDS"), done.stdout + done.stderr
    assert words in done.stdout


def test_a_guard_line_must_cover_its_folder_under_either_reading(tmp_path):
    """The other way round: a guard line rewritten with a wildcard covers the folder only on git's reading,
    so it doesn't count as covering it."""
    repo = with_owner(tmp_path)
    path = repo / CODEOWNERS
    path.write_text(path.read_text().replace(f"/tools/ @{OWNER}", f"/tool* @{OWNER}"))
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and "`tools/` has no code owner" in done.stdout, done.stdout + done.stderr
    path.write_text(path.read_text().replace(f"/tool* @{OWNER}", f"/tools/** @{OWNER}"))
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 0, done.stdout + done.stderr  # `/**` is everything inside, on any reading
    path.write_text(path.read_text() + "/docs/* @someone-else\n")  # GitHub's own example: direct files only
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_missing_or_misowned_guard_line_is_caught(tmp_path):
    repo = with_owner(tmp_path)
    path = repo / CODEOWNERS
    original = path.read_text()
    path.write_text(original.replace("/tools/ @rekha-test-owner\n", ""))
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and broken(done, "R-GUARDS") == [CODEOWNERS], done.stdout + done.stderr
    assert "`tools/` has no code owner" in done.stdout
    path.write_text(original.replace("/Makefile @rekha-test-owner", "/Makefile @someone-else"))
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and "@someone-else" in done.stdout, done.stdout + done.stderr
    path.unlink()
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and broken(done, "R-GUARDS") == [CODEOWNERS], done.stdout + done.stderr
    assert "isn't there" in done.stdout


@pytest.mark.parametrize("guard", GUARDED)
def test_codeowners_missing_any_guard_path_fails(tmp_path_factory, guard):
    """Each guard path, the dependency settings included (pnpm-workspace.yaml holds the cooldown and
    allowBuilds, renovate.json the update rules), and the other names `make` and git hooks read."""
    repo = OWNED.get("repo") or OWNED.setdefault("repo", with_owner(tmp_path_factory.mktemp("owned")))
    path = repo / CODEOWNERS
    original = path.read_text()
    assert f"{guard} @{OWNER}\n" in original
    try:
        path.write_text(original.replace(f"{guard} @{OWNER}\n", ""))
        done = checks_with(repo, {}, "guard-owners")
    finally:
        path.write_text(original)
    if guard == "/.github/workflows/":  # still the owner's, through /.github/
        assert done.returncode == 0, done.stdout + done.stderr
        return
    assert done.returncode == 1 and broken(done, "R-GUARDS") == [CODEOWNERS], done.stdout + done.stderr
    assert f"`{guard.lstrip('/')}` has no code owner" in done.stdout


@pytest.mark.parametrize("profile", ["mid-medium", "full-high"])
def test_the_guard_list_covers_what_the_guards_ci_check_calls_a_guard_file(rendered, profile):
    """The two halves of R-GUARDS agree: every guard file tools/guard/ci.py (plan 04) checks, the stack's list
    (tools/guard/stack.toml [guard] files) and the hook's click list (config.toml [ask] paths), is a path
    CODEOWNERS gives the owner. `make` reads GNUmakefile and makefile before Makefile."""
    repo = rendered(profile)
    lib = load_tool("tools/checks/guard_owners.py")
    stack = tomllib.loads((repo / "tools/guard/stack.toml").read_text())
    config = tomllib.loads((repo / "tools/guard/config.toml").read_text())
    ci_guard_files = [*stack["guard"]["files"], *config["ask"]["paths"]]
    must = {"Makefile", "GNUmakefile", "makefile", ".pre-commit-config.yaml", "docs/decisions/**"}
    assert must <= set(ci_guard_files)
    for glob in ci_guard_files:
        path = glob.replace("**", "a/x.py").replace("*", "x")
        assert any(lib.matches(g, path) for g in GUARDED), glob


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        # GitHub splits a line at spaces and tabs only: with a no-break space this is one pattern, no owner
        ("/tools/ @rekha-test-owner", "/tools/\u00a0@rekha-test-owner", "no-break space"),
        ("/tools/ @rekha-test-owner", "/tools/\u2003@rekha-test-owner", "em space"),
        # GitHub ends a line at a newline only: each of these is one comment line there
        ("/tools/ @rekha-test-owner", "# x\u2028/tools/ @rekha-test-owner", "line separator"),
        ("/tools/ @rekha-test-owner", "# x\x0c/tools/ @rekha-test-owner", "form feed"),
        ("/tools/ @rekha-test-owner", "# x\x85/tools/ @rekha-test-owner", "next line"),
        ("/tools/ @rekha-test-owner", "# x\x1e/tools/ @rekha-test-owner", "record separator"),
    ],
)
def test_codeowners_is_split_into_lines_and_words_as_github_splits_it(tmp_path, old, new, why):
    """A character Python calls a space or a line break, and GitHub doesn't, can't hide a missing line."""
    repo = with_owner(tmp_path)
    path = repo / CODEOWNERS
    assert old in path.read_text()
    path.write_text(path.read_text().replace(old, new), encoding="utf-8")
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1, (why, done.stdout + done.stderr)
    assert "`tools/` has no code owner" in done.stdout, (why, done.stdout)


def test_codeowners_with_windows_line_ends_and_tabs_is_read_the_same(tmp_path):
    repo = with_owner(tmp_path)
    path = repo / CODEOWNERS
    path.write_bytes(path.read_text().replace(f" @{OWNER}", f"\t@{OWNER}").replace("\n", "\r\n").encode())
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_codeowners_github_would_not_read_is_caught(tmp_path):
    """GitHub reads the name CODEOWNERS only, in capitals, and no file over 3 MB."""
    repo = with_owner(tmp_path)
    path = repo / CODEOWNERS
    original = path.read_text()
    path.write_text(original + "# padding\n" * 400_000)  # over 3 MB: GitHub ignores the whole file
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and broken(done, "R-GUARDS") == [CODEOWNERS], done.stdout[:2000] + done.stderr
    assert "3 MB" in done.stdout
    path.unlink()
    (repo / ".github/codeowners").write_text(original)  # macOS finds it under either name; GitHub doesn't
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and broken(done, "R-GUARDS") == [CODEOWNERS], done.stdout + done.stderr
    assert "isn't there" in done.stdout


def test_every_codeowners_file_github_might_read_is_checked(tmp_path):
    """GitHub reads the first of .github/, the root and docs/; any of them may be the one in force."""
    repo = with_owner(tmp_path)
    (repo / "docs/CODEOWNERS").write_text("* @someone-else\n")
    done = checks_with(repo, {}, "guard-owners")
    assert done.returncode == 1 and "docs/CODEOWNERS" in " ".join(broken(done, "R-GUARDS")), done.stdout
    done = checks_with(repo, {}, "guard-owners", "docs/CODEOWNERS")  # a fast run that changed only it
    assert done.returncode == 1 and broken(done, "R-GUARDS")[0].startswith("docs/CODEOWNERS"), done.stdout


def test_codeowners_patterns_match_as_github_reads_them():
    lib = load_tool("tools/checks/guard_owners.py")
    cases = [
        ("/.claude/", ".claude/settings.json", True),
        ("/.claude/", "x/.claude/settings.json", False),
        (".claude/", "x/.claude/settings.json", True),
        ("/Makefile", "Makefile", True),
        ("/Makefile", "backend/Makefile", False),
        ("Makefile", "backend/Makefile", True),
        ("*.py", "tools/checks/run.py", True),
        ("/tools/*.py", "tools/checks/run.py", False),
        ("/tools/**/*.py", "tools/checks/run.py", True),
        ("/docs/decisions/**", "docs/decisions/0001-x.md", True),
        ("docs/*", "docs/decisions/0001-x.md", False),
        ("/tools/guard", "tools/guard/hook.py", True),  # no wildcard at the end: the folder's files too
        ("**/logs", "build/deep/logs/x.txt", True),
        ("*", "Makefile", True),
        ("*", ".github/workflows/verify.yml", True),
        ("/build/logs/", "build/logs/a/b.txt", True),
        ("/build/logs/", "x/build/logs/b.txt", False),
        ("/tools/*", "tools/guard/hook.py", False),  # GitHub's own example (`docs/*`): the direct files only
        ("/tools/gu*", "tools/guard", True),
        ("/tools/gu*", "tools/guard/hook.py", False),  # as written on GitHub's page; `wide` is git's reading
    ]
    assert lib.matches("/tools/gu*", "tools/guard/hook.py", wide=True) is True
    assert lib.matches("/tools/*", "tools/guard/hook.py", wide=True) is False
    assert lib.matches("*.py", "tools/x.py/inner.txt", wide=True) is True
    assert lib.owners_of("*.js    @js-owner #an inline comment") == ("*.js", ["@js-owner"])
    assert lib.owners_of("/apps/github") == ("/apps/github", [])  # no owner: the files have none
    for pattern, path, expected in cases:
        assert lib.matches(pattern, path) is expected, (pattern, path)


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


def test_pr_shape_rule_is_at_every_level(repo):
    [instance] = instances(repo, "pr-shape")
    assert instance["rule"] == "R-PR" and instance["sections"] == SECTIONS
    assert instance["may_be_none"] == ["Defaulted", "Picks made for you"] and instance["bodies"] == ["**/*.pr.md"]
    assert (repo / "backend/tests/rules/planted/r_pr.py").read_text() == planted_test("pr-shape", "R-PR")


def test_pr_template_placeholder_text_counts_as_empty(rendered):
    found = problems(rendered, TEMPLATE)
    assert found == [f"the {name} section is empty" for name in SECTIONS]
    core_template = TEMPLATES.parents[2] / "core/templates/.github/pull_request_template.md"
    if core_template.is_file():  # once plan 05's template is here, it is the one checked
        assert problems(rendered, core_template.read_text()) == found


def test_a_filled_in_body_passes(rendered):
    assert problems(rendered, body(FILLED)) == []
    assert problems(rendered, body(FILLED, "###")) == []  # any heading level
    tidy = {f"{name}:" if i % 2 else name.upper(): text for i, (name, text) in enumerate(FILLED.items())}
    assert problems(rendered, body(tidy)) == []  # a trailing colon or other letter case is the same heading
    assert problems(rendered, "Intro line.\r\n\r\n" + body(FILLED).replace("\n", "\r\n")) == []


def test_a_missing_or_empty_section_is_named(rendered):
    no_tests = {k: v for k, v in FILLED.items() if k != "Tests"}
    assert problems(rendered, body(no_tests)) == ["the Tests section is missing"]
    empty = FILLED | {"Reviews": "<!-- Who checked what. -->\n<!--\nmore\n-->"}
    assert problems(rendered, body(empty)) == ["the Reviews section is empty"]
    blank = FILLED | {"What changed": "   \n\t\n"}
    assert problems(rendered, body(blank)) == ["the What changed section is empty"]


def test_none_is_an_answer_only_where_the_template_says_so(rendered):
    for nothing in ("None", "none.", "**None**", "N/A", "n/a", "-", "TBD", "TODO", "..."):
        found = problems(rendered, body(FILLED | {"Checked as a user": nothing}))
        assert found == ["the Checked as a user section says nothing"], nothing
    assert problems(rendered, body(FILLED | {"Defaulted": "None."})) == []
    assert problems(rendered, body(FILLED | {"Defaulted": "N/A"})) == ["the Defaulted section says nothing"]
    assert problems(rendered, body(FILLED | {"Reviews": "None needed: a one-line copy fix, read by the owner."})) == []


def test_a_pr_with_no_owner_decision_says_so_in_its_decision_section(rendered):
    """Review (R070 2c): an agent-default-only pull request names no decision. Its Decision section says that
    in a line, which R-PR takes; a bare "None" there is still empty."""
    line = "No decision: agent defaults only, listed under Picks made for you."
    assert problems(rendered, body(FILLED | {"Decision": line})) == []
    assert problems(rendered, body(FILLED | {"Decision": "None"})) == ["the Decision section says nothing"]


def test_headings_in_code_blocks_and_comments_are_not_headings(rendered):
    fenced = body(FILLED | {"What changed": "A script:\n\n```sh\n## Tests\nmake test\n```"})
    no_tests = fenced.replace("## Tests\n\n" + FILLED["Tests"] + "\n\n", "")
    assert problems(rendered, no_tests) == ["the Tests section is missing"]
    commented = body({k: v for k, v in FILLED.items() if k != "Reviews"}) + "<!--\n## Reviews\nlooked at it\n-->\n"
    assert problems(rendered, commented) == ["the Reviews section is missing"]
    code_only = body(FILLED | {"Tests": "```\n212 passed\n```"})
    assert problems(rendered, code_only) == []  # output in a code block is something written


def test_a_section_is_what_follows_until_the_next_heading_of_its_level(rendered):
    nested = body(FILLED | {"Tests": "### Unit\n\n212 passed, failed first."})
    assert problems(rendered, nested) == []
    hollow = body(FILLED | {"Tests": "### Unit\n\n<!-- later -->"})
    assert problems(rendered, hollow) == ["the Tests section is empty"]


def test_one_text_cannot_fill_several_sections(rendered):
    """A section ends at the next required heading whatever its level, so headings of falling levels
    (`# Decision`, `## What changed`, ...) with one line under the last don't count as seven answers."""
    falling = (
        "".join(f"{'#' * min(n, 6)} {name}\n" for n, name in enumerate(SECTIONS, 1)) + "\nOne line for all of them.\n"
    )
    assert problems(rendered, falling) == [f"the {name} section is empty" for name in SECTIONS[:-1]]
    wrapped = "# Decision\n\n" + body({k: v for k, v in FILLED.items() if k != "Decision"})
    assert problems(rendered, wrapped) == ["the Decision section is empty"]
    kept = body(FILLED | {"Tests": "### Reviews of the tests\n\nTwo people ran them."})
    assert problems(rendered, kept) == []  # a sub-heading that only starts like a required one stays inside


@pytest.mark.parametrize(
    "text",
    ["<br>", "&nbsp;", "\u200b", "<details></details>", "<p> </p>", "[later]: https://example.test/x", "&#160;\n<br/>"],
)
def test_text_github_does_not_show_fills_nothing(rendered, text):
    found = problems(rendered, body(FILLED | {"Tests": text}))
    assert found == ["the Tests section is empty"], text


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
    found = problems(rendered, body(FILLED | {"Reviews": text}))
    assert found == ["the Reviews section says nothing"], text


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
        assert problems(rendered, body(FILLED | {"Tests": text})) == [], text
    assert problems(rendered, body(FILLED | {"Defaulted": "- None\n"})) == []
    assert problems(rendered, body(FILLED | {"Defaulted": "None\nn/a"})) == ["the Defaulted section says nothing"]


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
    nearly = bare.replace("The steps you clicked or ran", "The steps I clicked or ran")  # copied, a word changed
    assert "the Checked as a user section still holds the template's placeholder" in found(nearly)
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
    assert done.returncode == 1 and "the Decision section is missing" in done.stdout, done.stdout + done.stderr
    event.write_text(json.dumps({"ref": "refs/heads/main"}))  # a push: no pull request to check
    done = shape_run(env={"GITHUB_EVENT_PATH": str(event)})
    assert done.returncode == 2 and "--body-file" in done.stderr
    done = shape_run()
    assert done.returncode == 2 and "--body-file" in done.stderr
    saved = repo / "draft.md"
    saved.write_text(body(FILLED | {"Tests": ""}))
    done = shape_run("--body-file", "draft.md")
    assert done.returncode == 1 and broken(done, "R-PR") == ["draft.md:9"], done.stdout + done.stderr


def test_saved_bodies_are_checked_like_any_rule(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "notes").mkdir()
    (repo / "notes/next.pr.md").write_text(body(FILLED | {"Tests": "<!-- later -->"}))
    (repo / "notes/other.md").write_text(TEMPLATE)  # not a saved PR body
    done = checks_with(repo, {}, "pr-shape")
    assert done.returncode == 1 and broken(done, "R-PR") == ["notes/next.pr.md:9"], done.stdout + done.stderr
    done = checks_with(repo, {}, "pr-shape", "notes/other.md")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("rule", ["R-PR", "R-GUARDS"])
def test_planted_test_passes_with_rekhas_python(tmp_path, rendered, rule):
    """Both checks are standard library only, so their planted tests run without installing the repo."""
    repo = copy_of(rendered("full-high"), tmp_path)
    done = pytest_in(repo, f"backend/tests/rules/planted/{rule.lower().replace('-', '_')}.py")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert not [p for p in repo.rglob("*") if "_planted_" in p.name]


# --- R038: Renovate's pull requests fill the seven sections too -------------------------------------------------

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
    body template fills each of the seven sections with what is true of every update it opens."""
    body = renovate_body(renovate_template(repo), fields)
    done = shape_of(repo, tmp_path, body)
    assert done.returncode == 0, done.stdout + done.stderr + "\n--- body\n" + body
    for name in SECTIONS:  # a blank line first: right after an HTML block (`</details>`) GitHub shows no heading
        assert re.search(rf"(?:\A|\n\n)## {re.escape(name)}\n", body), (name, body)
    days = json.loads((repo / "renovate.json").read_text())["minimumReleaseAge"]
    assert days in body  # What changed says how long each release has waited
    if fields:
        assert "example-widget" in body.split("## Tests")[0]  # the updates table is under What changed
        after = body.split("## Picks made for you")[1]  # the release notes and Renovate's own controls come last
        assert "### Release Notes" in after and "rebase-check" in after


def test_a_renovate_body_cut_to_githubs_limit_keeps_the_six_sections(tmp_path, repo):
    """Release notes can run past what a body may hold (a grouped update, a long changelog). Renovate then cuts
    the text between its release notes and its configuration, so the seven sections come before the release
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
    # The sample's release notes have a "Tests" heading of their own, which GitHub shows as a heading too (a
    # known limit of R-PR: a heading in the notes can stand for a section). Every other section is missing.
    assert missing == (SECTIONS if template == "" else [s for s in SECTIONS if s != "Tests"]), done.stdout
    done = shape_of(repo, tmp_path, renovate_body(template, {}))
    assert done.returncode == 1 and done.stdout.count(" section is missing") == len(SECTIONS), done.stdout


# --- in installed repos (the sample tests) -------------------------------------------------------------------


@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-PR", "R-GUARDS"])
def test_planted_violation_is_caught(installed, rule):
    repo = installed("full-high")
    done = pytest_in(repo, f"backend/tests/rules/planted/{rule.lower().replace('-', '_')}.py")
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


# --- R052: Renovate's action pins, under the owner's standing decision -------------------------------------------

STANDING = "docs/decisions/0002-renovate-action-pins.md"
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1 (2026-07-20)"
CHECKOUT_BUMPED = "actions/checkout@4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e # v7.1.0 (2026-07-20)"  # made up
RENOVATE_BRANCH = "renovate/actions-checkout-7.x"
# Renovate's fields for an action's update (made-up links)
RENOVATE_ACTIONS = {
    **RENOVATE_SAMPLE,
    "table": (
        "This PR contains the following updates:\n\n| Package | Type | Update | Change |\n|---|---|---|---|\n"
        "| [actions/checkout](https://example.test/checkout) | action | minor | `v7.0.1` -> `v7.1.0` |\n\n"
    ),
}


@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_the_standing_decision_for_renovates_action_pins_is_rendered(rendered, profile):
    """The owner's standing yes for Renovate's moves of the pinned actions: quoted, its `- What changed:` names
    the stack's grant and not the workflow file, so it is no yes for any other edit of it (R052)."""
    from guard.decisions import names, read_grant  # core's, which every render copies as it is

    repo = rendered(profile)
    pins = tomllib.loads((repo / "tools/guard/stack.toml").read_text())["action_pins"]
    # The approvals workflow (Medium and up, R059) pins actions/checkout too, so Renovate's moves cover it.
    approvals = [] if profile == "min-low" else [".github/workflows/approvals.yml"]
    nightly = ".github/workflows/nightly.yml"  # plan 06 T6: it uses the same actions
    body = section_text(renovate_template(repo), "Decision")
    assert "nightly.yml" in body and ("approvals.yml" in body) is bool(approvals)
    assert pins == {
        "files": [WORKFLOW, nightly, *approvals],
        "grant": "renovate-action-pins",
        "author": "renovate[bot]",
        "branch_prefix": "renovate/",
    }
    grant = read_grant(Path(STANDING).name, (repo / STANDING).read_bytes())
    assert grant is not None and grant[0] == "0002"
    assert names(grant[1], pins["grant"]) and not names(grant[1], WORKFLOW)
    assert json.loads((repo / ".rekha/manifest.json").read_text())["files"][STANDING]["kind"] == "seeded"
    decision = section_text(renovate_template(repo), "Decision")
    assert "0002" in decision and f"accept_edit.py {WORKFLOW} --decision 0002" in decision


def section_text(body: str, name: str) -> str:
    return body.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]


def renovate_pr(tmp_path: Path, rendered, *, also: tuple[str, str] | None = None) -> Path:
    """A copy of a High render as a git repo: main, then Renovate's branch moving actions/checkout's pin in
    the workflow, every place it is used, as Renovate does (`also`: one more change in the same file)."""
    repo = copy_of(rendered("full-high"), tmp_path)
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "base"]):
        assert git(repo, *args).returncode == 0
    assert git(repo, "switch", "-q", "-c", RENOVATE_BRANCH).returncode == 0
    text = (repo / WORKFLOW).read_text()
    assert text.count(CHECKOUT) == 3
    text = text.replace(CHECKOUT, CHECKOUT_BUMPED)
    if also:
        assert also[0] in text
        text = text.replace(also[0], also[1], 1)
    (repo / WORKFLOW).write_text(text)
    assert git(repo, "commit", "-qam", "chore(deps): update actions/checkout action to v7.1.0").returncode == 0
    return repo


def accept_pins(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/guard/wrappers/accept_edit.py", WORKFLOW, "--decision", "0002"],
        cwd=repo,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        text=True,
        capture_output=True,
        timeout=60,
    )


def pull_request_checks(repo: Path, tmp_path: Path, author: str = "renovate[bot]") -> dict[str, Any]:
    """The pull request workflow's checks of the pull request itself, as GitHub runs them: the guard's CI check
    and R-PR, both reading the event file (Renovate's body from renovate.json's template)."""
    body = renovate_body(renovate_template(repo), RENOVATE_ACTIONS)
    pr = {
        "user": {"login": author, "type": "Bot"},
        "head": {"ref": RENOVATE_BRANCH, "repo": {"full_name": "example/shop"}},
        "base": {"sha": git(repo, "rev-parse", "main").stdout.strip(), "repo": {"full_name": "example/shop"}},
        "body": body,
    }
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": pr}))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    env["GITHUB_EVENT_PATH"] = str(event)

    def run(*cmd: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(list(cmd), cwd=repo, env=env, text=True, capture_output=True, timeout=300)

    return {
        "guard": run("python3", "-I", "tools/guard/ci.py"),
        "shape": run(sys.executable, "tools/checks/pr_shape.py"),
    }


def test_renovates_action_pin_pull_request_passes_once_recorded(tmp_path, rendered):
    """R052 end to end: Renovate moves a pinned action; the guard's CI check fails until accept_edit.py records
    the move under the standing decision on Renovate's branch, then the pull request's checks pass."""
    repo = renovate_pr(tmp_path, rendered)
    first = pull_request_checks(repo, tmp_path)
    assert first["guard"].returncode == 1 and f"R-GUARDS broken in {WORKFLOW}" in first["guard"].stdout
    assert f"accept_edit.py {WORKFLOW} --decision 0002" in first["guard"].stdout
    done = accept_pins(repo)
    assert done.returncode == 0, done.stdout + done.stderr
    assert git(repo, "add", ".rekha/manifest.json").returncode == 0
    assert git(repo, "commit", "-qm", "record the action pins (decision 0002)").returncode == 0
    checks = pull_request_checks(repo, tmp_path)
    for name, ran in checks.items():
        assert ran.returncode == 0, (name, ran.stdout + ran.stderr)
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())["files"][WORKFLOW]
    assert manifest["decision"] == "0002"


@pytest.mark.parametrize(
    "also",
    [
        ("persist-credentials: false", "persist-credentials: true"),
        ("timeout-minutes: 30", "timeout-minutes: 300"),
        ("permissions:\n  contents: read", "permissions:\n  contents: write"),
    ],
)
def test_renovates_pull_request_that_changes_more_than_pins_fails(tmp_path, rendered, also):
    repo = renovate_pr(tmp_path, rendered, also=also)
    refused = accept_pins(repo)
    assert refused.returncode == 1 and "covers only the action pins" in refused.stderr, refused.stderr
    # recorded by hand anyway: CI still sees more than pins
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())
    data = (repo / WORKFLOW).read_bytes()
    manifest["files"][WORKFLOW].update(sha256=hashlib.sha256(data).hexdigest(), decision="0002")
    (repo / ".rekha/manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    assert git(repo, "commit", "-qam", "record it anyway").returncode == 0
    guard = pull_request_checks(repo, tmp_path)["guard"]
    assert guard.returncode == 1 and f"R-GUARDS broken in {WORKFLOW}" in guard.stdout, guard.stdout + guard.stderr
    assert "does more than move action pins" in guard.stdout


def test_the_same_pin_move_from_anyone_else_needs_the_owners_own_decision(tmp_path, rendered):
    repo = renovate_pr(tmp_path, rendered)
    assert accept_pins(repo).returncode == 0
    assert git(repo, "add", ".rekha/manifest.json").returncode == 0
    assert git(repo, "commit", "-qm", "record").returncode == 0
    guard = pull_request_checks(repo, tmp_path, author="an-agent")["guard"]
    assert guard.returncode == 1 and f"R-GUARDS broken in {WORKFLOW}" in guard.stdout, guard.stdout + guard.stderr


# --- the Postgres image (plan 08 T11, R048): CI's database, and Renovate's digest bump under R058's grant --------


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
        assert all(c.startswith(("python3 -I", "uv run python -P tools/checks/")) for c in commands[:first]), name


DIGEST_NEXT = "2c" * 32  # a made-up newer build of the same tag
TAGS = {"a new minor": "17.13", "a new major": "18.1"}
RENOVATE_IMAGE = {
    **RENOVATE_SAMPLE,
    "changelogs": "",  # an image has no release notes Renovate can read
}


def image_table(old: str, new: str, update: str) -> str:
    return (
        "This PR contains the following updates:\n\n| Package | Type | Update | Change |\n|---|---|---|---|\n"
        f"| [postgres](https://example.test/postgres) | service | {update} | `{old}` -> `{new}` |\n\n"
    )


@pytest.fixture
def git_repo(tmp_path, rendered):
    """A copy of a rendered repo as a git repo on GitHub: `main` holds the render, as `rekha init` commits it."""

    def make(profile: str) -> Path:
        repo = copy_of(rendered(profile), tmp_path, profile)
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "render"]):
            assert git(repo, *args).returncode == 0
        return repo

    return make


def renovate_compose(repo: Path, branch: str, old: str, new: str) -> None:
    """Renovate's branch: docker-compose.yml's image line moved, committed as Renovate commits through GitHub's
    API (Renovate the author, GitHub the committer, a signature GitHub verifies)."""
    from guard.tests.helpers import bot_commit

    assert git(repo, "switch", "-q", "-c", branch).returncode == 0
    compose = repo / "docker-compose.yml"
    text = compose.read_text()
    assert text.count(old) == 1
    compose.write_text(text.replace(old, new))
    bot_commit(repo, f"chore(deps): update {branch.removeprefix('renovate/')}")


def bot_pull_request(repo: Path, tmp_path: Path, branch: str, body: str) -> dict[str, subprocess.CompletedProcess[str]]:
    """The pull request workflow's checks, as GitHub runs them on Renovate's pull request: the guard's CI check
    (`-I tools/guard/ci.py`, the rendered copy, reading the event file and GitHub's API through `gh`)
    and R-PR. `gh` is a stand-in that answers the one call CI makes, the pull request's commits, as GitHub would."""
    from guard.tests.helpers import BOT, PR_NUMBER, REPO_NAME, github_api

    commits = github_api(repo)(f"repos/{REPO_NAME}/pulls/{PR_NUMBER}/commits?per_page=100")
    assert commits, "no commits on the branch"
    answers = tmp_path / "commits.jsonl"
    answers.write_text("".join(json.dumps(c) + "\n" for c in commits))
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    gh = bindir / "gh"
    call = f"api --paginate --jq .[] repos/{REPO_NAME}/pulls/{PR_NUMBER}/commits?per_page=100"
    gh.write_text(f'#!/bin/sh\ncase "$*" in\n  "{call}") cat "{answers}" ;;\n  *) exit 1 ;;\nesac\n')
    gh.chmod(0o755)
    pr = {
        "number": PR_NUMBER,
        "user": {"login": BOT, "type": "Bot"},
        "head": {"ref": branch, "sha": git(repo, "rev-parse", "HEAD").stdout.strip(), "repo": {"full_name": REPO_NAME}},
        "base": {"sha": git(repo, "rev-parse", "main").stdout.strip(), "repo": {"full_name": REPO_NAME}},
        "body": body,
    }
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": pr}))
    env = {
        "PATH": f"{bindir}:/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        "HOME": str(tmp_path),
        "GH_TOKEN": "made-up",
        "GITHUB_EVENT_PATH": str(event),
    }

    def run(*cmd: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(list(cmd), cwd=repo, env=env, text=True, capture_output=True, timeout=300)

    guard = run(sys.executable, "-I", "tools/guard/ci.py")  # the workflow's `python3 -I`, with a Python 3.11 or newer
    return {"guard": guard, "shape": run(sys.executable, "tools/checks/pr_shape.py")}


def compose_rule(repo: Path, update: str) -> dict[str, Any]:
    """The last of renovate.json's rules Renovate applies to the Postgres image's update of this type."""
    rules = [
        r
        for r in json.loads((repo / "renovate.json").read_text())["packageRules"]
        if r.get("matchManagers") == ["docker-compose"] and update in r.get("matchUpdateTypes", [update])
    ]
    return rules[-1]


@pytest.mark.parametrize("profile", ["mid-medium", "full-high"])
def test_a_bot_digest_bump_of_the_rendered_compose_file_passes_ci(git_repo, tmp_path, profile):
    """R058 end to end on the rendered files: Renovate moves the Postgres image to a newer build of the same tag
    (its digest only), with the body renovate.json gives that update. CI passes it under the standing decision
    0005, with nothing recorded: the manifest is untouched, and its hash of docker-compose.yml, which leaves the
    digest out (G4), still holds."""
    from guard import pins

    repo = git_repo(profile)
    image = re.search(r"image: (postgres:[0-9.]+)@sha256:([0-9a-f]{64})", (repo / "docker-compose.yml").read_text())
    assert image, "the rendered image isn't pinned by digest"
    old, new = f"@sha256:{image.group(2)}", f"@sha256:{DIGEST_NEXT}"
    branch = "renovate/postgres-postgres-" + image.group(1).split(":")[1]  # as the recorded dry run names it
    renovate_compose(repo, branch, old, new)
    fields = RENOVATE_IMAGE | {"table": image_table(image.group(2)[:7], DIGEST_NEXT[:7], "digest")}
    body = renovate_body(compose_rule(repo, "digest")["prBodyTemplate"], fields)
    checks = bot_pull_request(repo, tmp_path, branch, body)
    for name, ran in checks.items():
        assert ran.returncode == 0, (name, ran.stdout + ran.stderr)
    assert git(repo, "diff", "--name-only", "main").stdout.split() == ["docker-compose.yml"]
    entry = json.loads((repo / ".rekha/manifest.json").read_text())["files"]["docker-compose.yml"]
    assert entry["hash"] == "image-digests"
    assert entry["sha256"] == pins.digest((repo / "docker-compose.yml").read_bytes(), "image-digests")


@pytest.mark.parametrize("profile", ["mid-medium", "full-high"])
@pytest.mark.parametrize("which", sorted(TAGS))
def test_a_bot_tag_bump_of_the_rendered_compose_file_is_refused(git_repo, tmp_path, profile, which):
    """A new tag, minor or major, is the owner's own decision (R058): Renovate's pull request moving the image to
    one, with its digest as pinDigests keeps it, and with the body renovate.json gives a new tag, fails CI and
    says why; nothing in the body asks anyone to run a command or names another grant."""
    repo = git_repo(profile)
    image = re.search(r"image: postgres:([0-9.]+)@sha256:([0-9a-f]{64})", (repo / "docker-compose.yml").read_text())
    assert image
    tag = TAGS[which]
    old, new = image.group(0), f"image: postgres:{tag}@sha256:{DIGEST_NEXT}"
    branch = f"renovate/postgres-{tag.split('.')[0]}.x"
    renovate_compose(repo, branch, old, new)
    update = "major" if which == "a new major" else "minor"
    template = compose_rule(repo, update)["prBodyTemplate"]
    decision = section_text(template, "Decision")
    assert "no standing decision" in decision and "accept_edit" not in decision and "0002" not in decision
    body = renovate_body(template, RENOVATE_IMAGE | {"table": image_table(image.group(1), tag, update)})
    checks = bot_pull_request(repo, tmp_path, branch, body)
    assert checks["shape"].returncode == 0, checks["shape"].stdout + checks["shape"].stderr
    guard = checks["guard"]
    assert guard.returncode == 1 and "R-GUARDS broken in docker-compose.yml" in guard.stdout, (
        guard.stdout + guard.stderr
    )
    assert f"changes the postgres tag ({image.group(1)} to {tag})" in guard.stdout
