"""Plan 08 T16: how a repo grows. The init sequence lands the identities before the one first commit, and a
critical module added later is one operation after which every file that names the critical modules says the new
list, with nothing left saying the old and no hand repair.

The strongest check here is the comparison with a fresh render: a repo grown by `make new-module ... CRITICAL=1`
must hold exactly what rendering its final profile from scratch writes, except the files that are the team's own
by nature (the new decision, the module's spec page, the manifest's record of seeded files)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from rekha.render import render
from tests.pack.conftest import compose_down, rendered, run, sample_folder_name, write_profile
from tests.pack.growth import PROFILE, decide, new_module, tree, with_rekha


@pytest.fixture
def grow(tmp_path, rendered):
    """A copy of a rendered fixture repo, the plugin's `rekha` on PATH, and the critical scaffold run in it."""

    def make(name: str) -> Path:
        repo = tmp_path / sample_folder_name(name)
        shutil.copytree(rendered(name), repo, ignore=shutil.ignore_patterns("__pycache__"))
        return repo

    return make


def make_critical(repo: Path, module: str, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    decide(repo, "0006", f"`{module}` becomes a critical module, in `{PROFILE}`")
    return new_module(repo, module, "--critical", "--decision", "0006", *args, env=env)


def layer_map(repo: Path) -> dict:
    return tomllib.loads((repo / "architecture/layers.toml").read_text())


def profile_of(repo: Path) -> dict:
    return json.loads((repo / PROFILE).read_text())


def check(repo: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, *argv], cwd=repo, text=True, capture_output=True, timeout=300)


def fresh_render(repo: Path, out: Path) -> Path:
    """The repo's final profile rendered from scratch into `out`."""
    (out / ".rekha").mkdir(parents=True)
    shutil.copy(repo / PROFILE, out / PROFILE)
    render(out / PROFILE, out)
    return out


__all__ = ["rendered"]  # the pack's session fixture: one render of each fixture profile

# The files a grown repo may hold differently from a fresh render of its final profile: the decision, the new
# module's spec page (the render fills it from the interview, the scaffold writes it blank), and the manifest
# (its record of seeded files keeps the hash of their first write).
TEAMS_OWN = {".rekha/manifest.json", "docs/spec/refunds.md"}


@pytest.mark.parametrize(("name", "above"), [("min-low", None), ("full-high", "payments")])
def test_critical_module_added_later_agrees_everywhere(name, above, grow, tmp_path):
    repo = grow(name)
    critical_before = profile_of(repo)["answers"].get("H1", [])
    done = make_critical(repo, "refunds", with_rekha(tmp_path / "bin"), *(["--above", above] if above else []))
    assert done.returncode == 0, done.stdout + done.stderr

    expected = [*critical_before, "refunds"]
    profile = profile_of(repo)
    assert profile["answers"]["H1"] == expected and profile["sources"]["H1"] == "owner"
    assert "refunds" in [m for layer in profile["modules"]["layers"] for m in layer]
    assert layer_map(repo)["critical"] == expected
    pure = [i for i in tomllib.loads((repo / "tools/checks/banned_api.toml").read_text())["instance"]]
    pure = [i for i in pure if i["rule"] == "R-PURE"]
    assert pure and all(i["only_in"] == [f"backend/modules/{m}/**/logic.py" for m in expected] for i in pure)
    facts = (repo / "docs/facts.md").read_text()
    level = facts[facts.index("## Level") :].split("\n## ", 1)[0]
    assert "`refunds`" in level and "No critical modules" not in level
    assert (repo / ".claude/agents/safety-reviewer.md").is_file()
    rules_md = (repo / "docs/rules.md").read_text()
    entry = rules_md[rules_md.index("### R-PURE: ") :].split("\n\n", 1)[0]
    assert "- Capability: banned-api (modules " + ", ".join(f"`{m}`" for m in expected) + ")" in entry
    spec = (repo / "docs/spec/refunds.md").read_text()
    assert "- Critical: yes." in spec and re.search(r"^- Addition \(\d{4}-\d{2}-\d{2}, 0006\): ", spec, re.M), spec

    # The repo's own checks agree, with no hand repair: the render is fresh, the rule list follows the profile,
    # and `make context` shows the module as critical.
    for argv in (["tools/checks/run.py", "doc-fresh"], ["tools/rules.py", "check"], ["tools/checks/run.py", "empty"]):
        ran = check(repo, *argv)
        assert ran.returncode == 0, (argv, ran.stdout + ran.stderr)
    context = check(repo, "tools/context.py", "--module", "refunds")
    assert context.returncode == 0 and "· critical ·" in context.stdout.splitlines()[0], context.stdout

    # Nothing is left saying the old thing: the grown repo is what its final profile renders from scratch.
    fresh = tree(fresh_render(repo, tmp_path / "fresh"))
    grown = {k: v for k, v in tree(repo).items() if not k.startswith("docs/decisions/0006-")}
    differ = sorted(k for k in fresh.keys() | grown.keys() if fresh.get(k) != grown.get(k))
    assert set(differ) <= TEAMS_OWN, differ
    assert "- Critical: yes." in fresh["docs/spec/refunds.md"].decode()
    assert owned_record(repo) == owned_record(tmp_path / "fresh")


def owned_record(repo: Path) -> tuple[str, dict]:
    """What the manifest records that isn't the team's: the profile's hash and every owned or vendored file."""
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())
    files = {k: v for k, v in manifest["files"].items() if v["kind"] != "seeded"}
    return manifest["profile_sha256"], files


def test_first_critical_module_in_a_repo_that_had_none_adds_the_safety_reviewer(grow, tmp_path):
    """With H1 empty there was no safety reviewer, no pure-logic rule and no entry for it in docs/rules.md (the
    team's file, which no render rewrites): the operation adds all three."""
    repo = grow("min-low")
    assert not (repo / ".claude/agents/safety-reviewer.md").exists()
    assert "R-PURE" not in (repo / "tools/checks/rules.json").read_text()
    assert "R-PURE" not in (repo / "docs/rules.md").read_text()
    done = make_critical(repo, "refunds", with_rekha(tmp_path / "bin"))
    assert done.returncode == 0, done.stdout + done.stderr
    reviewer = repo / ".claude/agents/safety-reviewer.md"
    assert reviewer.is_file() and "critical modules" in reviewer.read_text()
    rows = {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text())}
    assert rows["R-PURE"]["state"] == "active"
    assert (repo / "backend/tests/rules/planted/r_pure.py").is_file()
    rules_md = (repo / "docs/rules.md").read_text()
    assert '<a name="r-pure"></a>\n### R-PURE: ' in rules_md
    assert rules_md.index("### R-PURE: ") < rules_md.index("### R-RULES: ")  # where a fresh render puts it
    facts = (repo / "docs/facts.md").read_text()
    assert "- `safety-reviewer`: " in facts
    for said in ("critical", "docs/facts.md", ".claude/agents/safety-reviewer.md", "docs/rules.md", "make verify"):
        assert said in done.stdout, (said, done.stdout)


def test_an_existing_module_can_be_made_critical(grow, tmp_path):
    """The same operation on a module that is already there (no files written, the spec page's `Critical: no`
    becomes yes), and the result is again what a fresh render of the final profile writes."""
    repo = grow("full-high")
    before = {p for p in tree(repo) if p.startswith("backend/modules/reports/")}
    done = make_critical(repo, "reports", with_rekha(tmp_path / "bin"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert {p for p in tree(repo) if p.startswith("backend/modules/reports/")} == before
    assert layer_map(repo)["critical"] == ["orders", "payments", "reports"]
    spec = (repo / "docs/spec/reports.md").read_text()
    assert "- Critical: yes." in spec and "- Critical: no." not in spec
    fresh = tree(fresh_render(repo, tmp_path / "fresh"))
    grown = {k: v for k, v in tree(repo).items() if not k.startswith("docs/decisions/0006-")}
    differ = sorted(k for k in fresh.keys() | grown.keys() if fresh.get(k) != grown.get(k))
    assert set(differ) <= {".rekha/manifest.json", "docs/spec/reports.md"}, differ
    again = make_critical(repo, "reports", with_rekha(tmp_path / "bin"))
    assert again.returncode == 2 and "already a critical module" in again.stderr, again.stderr


# --- the init sequence: identities land before the first commit --------------------------------------------------


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    return run(repo, "git", "-c", "user.name=Owner", "-c", "user.email=owner@example.test", *args, env=env)


def rekha(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run(repo, sys.executable, "-m", "rekha", *args)


IDENTITIES = ("--owner-login", "shop-owner", "--owner-id", "4242", "--agent-login", "shop-agent")


def render_fresh(repo: Path) -> subprocess.CompletedProcess[str]:
    return check(repo, "tools/checks/run.py", "doc-fresh")


def test_identities_need_the_render_again_before_the_first_commit(tmp_path):
    """Step 9 of the overview's "Init, in order": the identities are in the profile's hash, so the repo follows
    them only after `rekha render` again; the one first commit then holds the final state."""
    repo = tmp_path / "shop"
    render(write_profile(repo / PROFILE, "full-high"), repo)  # CODEOWNERS is rendered from Medium up
    assert git(repo, "init", "-q", "-b", "main").returncode == 0
    assert git(repo, "remote", "add", "origin", "https://github.com/example/shop.git").returncode == 0
    done = rekha(repo, "identities", "--profile", PROFILE, *IDENTITIES, "--from-origin")
    assert done.returncode == 0, done.stderr
    stale = render_fresh(repo)
    assert stale.returncode != 0 and f"rekha render --profile {PROFILE}" in stale.stdout, stale.stdout
    assert rekha(repo, "render", "--profile", PROFILE).returncode == 0
    assert render_fresh(repo).returncode == 0
    assert 'repository = "github.com/example/shop"' in (repo / "tools/guard/config.toml").read_text()
    assert "@shop-owner" in (repo / ".github/CODEOWNERS").read_text()
    assert git(repo, "add", "-A").returncode == 0
    assert git(repo, "commit", "-q", "-m", "Set up by Rekha").returncode == 0
    assert git(repo, "status", "--porcelain").stdout == ""
    assert git(repo, "rev-list", "--count", "HEAD").stdout.strip() == "1"


def test_init_without_a_remote_writes_no_identities_and_still_is_fresh(tmp_path):
    """A local-only repo skips the identities: `--from-origin` with no remote refuses and writes nothing, and the
    rendered repo is fresh as it is."""
    repo = tmp_path / "shop"
    render(write_profile(repo / PROFILE, "min-low"), repo)
    assert git(repo, "init", "-q", "-b", "main").returncode == 0
    before = tree(repo)
    done = rekha(repo, "identities", "--profile", PROFILE, *IDENTITIES, "--from-origin")
    assert done.returncode == 1 and "no `origin` remote" in done.stderr, done.stderr
    assert tree(repo) == before
    assert "identities" not in profile_of(repo)
    assert render_fresh(repo).returncode == 0
    assert re.search(r'^repository = ""$', (repo / "tools/guard/config.toml").read_text(), re.M)


# --- the whole sequence on a real install (sample: Docker, the network, about fifteen minutes) -------------------


@pytest.fixture(scope="module")
def initialised(tmp_path_factory):
    """The overview's "Init, in order" from step 5 on, as the init skill runs it, then a critical module added
    later on a task branch. Each step's result is kept for the tests below; the database goes at the end."""
    base = tmp_path_factory.mktemp("growth")
    repo = base / sample_folder_name("grow")
    render(write_profile(repo / PROFILE, "min-low"), repo)
    steps: dict[str, subprocess.CompletedProcess[str]] = {}
    seen: dict[str, object] = {}
    try:
        steps["git init"] = git(repo, "init", "-q", "-b", "main")
        steps["setup"] = run(repo, "make", "setup", timeout=1800)
        seen["hooks before the first commit"] = (repo / ".git/hooks/pre-commit").is_file()
        seen["commits after setup"] = git(repo, "rev-list", "--count", "--all").stdout.strip()
        steps["verify, local only"] = run(repo, "make", "verify", timeout=1800)
        seen["identities, local only"] = "identities" in profile_of(repo)
        git(repo, "remote", "add", "origin", "https://github.com/example/shop.git")
        steps["identities"] = rekha(repo, "identities", "--profile", PROFILE, *IDENTITIES, "--from-origin")
        seen["fresh before the render"] = render_fresh(repo).returncode
        steps["render again"] = rekha(repo, "render", "--profile", PROFILE)
        steps["verify, final"] = run(repo, "make", "verify", timeout=1800)
        git(repo, "add", "-A")
        steps["first commit"] = git(repo, "commit", "-q", "-m", "Set up by Rekha")
        seen["left after the commit"] = git(repo, "status", "--porcelain").stdout
        # Later: a task branch adds a critical module, with the owner's decision.
        steps["branch"] = git(repo, "switch", "-q", "-c", "refunds-critical")
        steps["decision"] = run(repo, "make", "decision", "NAME=refunds-critical", "MODULES=refunds")
        [path] = (repo / "docs/decisions").glob("*-refunds-critical.md")
        text = path.read_text().replace("- The owner's words: \n", '- The owner\'s words: "yes, refunds is critical"\n')
        path.write_text(text.replace("- What changed: \n", f"- What changed: `refunds` is critical, in `{PROFILE}`\n"))
        number = path.name.split("-", 1)[0]
        env = with_rekha(base / "plugin-bin")
        steps["critical module"] = run(
            repo, "make", "new-module", "NAME=refunds", "CRITICAL=1", f"DECISION={number}", env=env
        )
        steps["verify, grown"] = run(repo, "make", "verify", timeout=1800)
        steps["context"] = run(repo, "make", "context", "MODULE=refunds")
        yield steps, seen
    finally:
        compose_down(repo)


def ok(steps: dict[str, subprocess.CompletedProcess[str]], *names: str) -> None:
    for name in names:
        done = steps[name]
        assert done.returncode == 0, (name, done.stdout[-3000:] + done.stderr[-3000:])


@pytest.mark.sample
def test_the_hooks_are_installed_before_the_first_commit(initialised):
    steps, seen = initialised
    ok(steps, "git init", "setup")
    assert seen["hooks before the first commit"] is True
    assert seen["commits after setup"] == "0"


@pytest.mark.sample
def test_init_without_a_remote_writes_no_identities_and_still_verifies(initialised):
    steps, seen = initialised
    ok(steps, "setup", "verify, local only")
    assert seen["identities, local only"] is False


@pytest.mark.sample
def test_fresh_init_passes_render_fresh_after_identities_are_written(initialised):
    steps, seen = initialised
    ok(steps, "identities")
    assert seen["fresh before the render"] != 0  # the identities are in the hash: the render must follow
    ok(steps, "render again", "verify, final", "first commit")
    assert seen["left after the commit"] == ""


@pytest.mark.sample
def test_critical_module_added_later_passes_make_verify(initialised):
    steps, _ = initialised
    ok(steps, "branch", "decision", "critical module", "verify, grown", "context")
    assert "· critical ·" in steps["context"].stdout.splitlines()[0], steps["context"].stdout
