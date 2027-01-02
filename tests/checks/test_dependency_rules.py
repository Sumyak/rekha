"""Plan 03 T7: dependency and code security. R-COOLDOWN (dep-cooldown), R-LOCK (dep-lock), R-CVE
(dep-audit), R-SAST (sast) and R-SECRETS' scan (secret-scan), and the owner's exceptions to them.

The checks that need no scanner run with Rekha's Python on copies of rendered repos. The ones that run
gitleaks, Semgrep, uv or pnpm against real lockfiles are sample tests, in repos `tools/setup.py` has
installed (it installs gitleaks and Semgrep's own environment too)."""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

import pytest

import rekha
from tests.checks.helpers import copy_of, in_repo, planted_test, planting, run_checks
from tests.checks.test_harness import load_from
from tests.pack.conftest import TEMPLATES

DATA = {
    "dep-cooldown": "dep_cooldown",
    "dep-lock": "dep_lock",
    "dep-audit": "dep_audit",
    "sast": "sast",
    "secret-scan": "secret_scan",
}
PLANTED = {
    "R-COOLDOWN": ("dep-cooldown", "r_cooldown.py"),
    "R-LOCK": ("dep-lock", "r_lock.py"),
    "R-CVE": ("dep-audit", "r_cve.py"),
    "R-SAST": ("sast", "r_sast.py"),
    "R-SECRETS": ("secret-scan", "r_secrets_scan.py"),
}
TODAY = datetime.date.today()
LATER = TODAY + datetime.timedelta(days=30)  # still unexpired if a run crosses midnight
WRITTEN = TODAY - datetime.timedelta(days=10)  # an exception is written on a day that has come (R037)
CAP = 90  # R037: an exception expires at most 90 days after it is written, and after its decision
# The decision the tests' exceptions cite: write_exceptions adds it, made the day they are written. (0001, the
# initial setup, is dated when the fixture profile was made, which the 90 days would soon leave behind.)
DECISION = "0009"  # 0006 and 0007 are the tests' own below
DECISION_FILE = f"docs/decisions/{DECISION}-exceptions-in-tests.md"


def instances(repo: Path, capability: str) -> list[dict]:
    path = repo / f"tools/checks/{DATA[capability]}.toml"
    return tomllib.loads(path.read_text())["instance"] if path.is_file() else []


def run_with(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    """`tools/checks/run.py ARGS` with Rekha's Python and these variables changed."""
    return subprocess.run(
        [sys.executable, "tools/checks/run.py", *args],
        cwd=repo,
        env={**os.environ, **env},
        text=True,
        capture_output=True,
        timeout=600,
    )


def broken(done: subprocess.CompletedProcess[str], rule: str) -> list[str]:
    """The `path[:line]` of each violation of `rule` the run printed."""
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


def exception(rule: str, target: str, expires: datetime.date | None, override: dict | None = None) -> str:
    fields = {
        "rule": f'"{rule}"',
        "target": f'"{target}"',
        "reason": '"the advisory is about a function nothing here calls"',
        "written": WRITTEN.isoformat(),
        "expires": expires.isoformat() if expires else None,
        "decision": f'"{DECISION}"',
    }
    for key, value in (override or {}).items():
        fields[key] = value
    return "[[exception]]\n" + "".join(f"{k} = {v}\n" for k, v in fields.items() if v is not None) + "\n"


def decided(repo: Path, number: str, day: datetime.date | None, name: str = "exceptions-in-tests") -> Path:
    """A decision file as `make decision` writes it, made on `day` (None: one with no date line)."""
    path = repo / "docs/decisions" / f"{number}-{name}.md"
    when = f"- Date: {day.isoformat()}\n" if day else ""
    path.write_text(
        f'# {number} · Exceptions\n{when}- Modules: repo\n- The owner\'s words: "yes, for now"\n'
        "- What changed: an exception\n"
    )
    return path


def write_exceptions(repo: Path, *entries: str) -> None:
    """Add the entries to .rekha/exceptions.toml, and the decision they cite (DECISION) if it isn't there."""
    if not (repo / DECISION_FILE).exists():
        decided(repo, DECISION, WRITTEN)
    path = repo / ".rekha/exceptions.toml"
    path.write_text(path.read_text() + "\n" + "".join(entries))


def osv_report(advisory: str = "GHSA-aaaa-bbbb-cccc", aliases: tuple[str, ...] = ("CVE-2026-0001",)) -> str:
    """A recorded OSV-Scanner report (`scan source --format json`) with one advisory."""
    package = {
        "package": {"name": "left-pad", "version": "1.0.0", "ecosystem": "npm"},
        "vulnerabilities": [{"id": advisory, "aliases": list(aliases)}],
        "groups": [{"ids": [advisory], "aliases": [advisory, *aliases], "max_severity": "7.5"}],
    }
    return json.dumps(
        {"results": [{"source": {"path": "/x/pnpm-lock.yaml", "type": "lockfile"}, "packages": [package]}]}
    )


# --- what is rendered ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "days", "source_builds", "audit", "semgrep"),
    [("min-low", 3, True, "pr", False), ("full-high", 7, False, "pr+nightly", True)],
)
def test_the_rules_follow_what_is_at_stake(rendered, profile, days, source_builds, audit, semgrep):
    repo = rendered(profile)
    [cooldown] = instances(repo, "dep-cooldown")
    assert (cooldown["rule"], cooldown["days"]) == ("R-COOLDOWN", days)
    [lock] = instances(repo, "dep-lock")
    assert (lock["rule"], lock["source_builds"]) == ("R-LOCK", source_builds)
    [cve] = instances(repo, "dep-audit")
    assert (cve["rule"], cve["audit"], cve["lockfiles"]) == ("R-CVE", audit, ["uv.lock", "pnpm-lock.yaml"])
    [sast] = instances(repo, "sast")
    assert (sast["rule"], sast["semgrep"], sast["ruff_select"]) == ("R-SAST", semgrep, ["S"])
    [secrets] = instances(repo, "secret-scan")
    assert (secrets["rule"], secrets["config"]) == ("R-SECRETS", "tools/checks/scanners/gitleaks.toml")
    for item in (cooldown, lock, cve, sast, secrets):
        assert item["message"] and item["fix"]
    for rule, (capability, name) in PLANTED.items():
        assert (repo / "backend/tests/rules/planted" / name).read_text() == planted_test(capability, rule)
    pins = tomllib.loads((repo / "tools/checks/scanners/pins.toml").read_text())
    assert pins["gitleaks"]["version"] and pins["osv-scanner"]["version"]
    exceptions = tomllib.loads((repo / ".rekha/exceptions.toml").read_text())
    assert exceptions == {}  # the file explains itself; it holds no exception until the owner decides one
    assert ".rekha/venvs/" in (repo / ".gitignore").read_text()  # Semgrep's environment is never committed


def test_semgrep_only_where_something_is_at_stake(rendered):
    low = rendered("min-low")
    [sast] = instances(low, "sast")
    assert sast["semgrep"] is False and "semgrep_files" not in sast
    assert not (low / "tools/checks/scanners/semgrep.yml").exists()
    assert not (low / "tools/checks/scanners/semgrep").exists()

    high = rendered("full-high")
    [sast] = instances(high, "sast")
    assert sast["semgrep"] is True and sast["semgrep_config"] == "tools/checks/scanners/semgrep.yml"
    assert (high / "tools/checks/scanners/semgrep.yml").is_file()
    tool = tomllib.loads((high / "tools/checks/scanners/semgrep/pyproject.toml").read_text())
    assert tool["project"]["dependencies"] == [f"semgrep=={pack_semgrep()}"]
    assert tool["tool"]["uv"]["exclude-newer"] == "7 days" and tool["tool"]["uv"]["no-build"] is True
    assert "semgrep" not in (high / "pyproject.toml").read_text()  # its packages never enter the app's environment


def pack_semgrep() -> str:
    return tomllib.loads((rekha.ROOT / "packs/django-react/pack.toml").read_text())["versions"]["semgrep"]


def test_fresh_renders_pass_the_offline_checks(repo):
    """dep-lock, the secret scan and full-high's Semgrep need what `make setup` installs; the sample
    tests run them."""
    for capability in ("dep-cooldown", "dep-audit"):
        done = run_checks(repo, capability)
        assert done.returncode == 0, done.stdout + done.stderr
    done = run_checks(repo, "empty")
    assert done.returncode == 0, done.stdout + done.stderr


def test_ruff_security_rules_pass_on_a_fresh_low_render(rendered):
    done = run_checks(rendered("min-low"), "sast")
    assert done.returncode == 0, done.stdout + done.stderr


SHELL = "import subprocess\n\n\ndef run(command: str) -> None:\n    subprocess.run(command, shell=True, check=True)\n"


@pytest.mark.parametrize(
    "rel", ["backend/modules/accounts/migrations/0099_cleanup.py", "backend/modules/accounts/helpers.gen.py"]
)
def test_sast_reads_migrations_and_generated_files_too(tmp_path, rendered, rel):
    """Hand-written code runs from a migration as well; no folder or file name hides a flaw from R-SAST."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(SHELL)
    for files in ([], [rel]):
        done = run_checks(repo, "sast", *files)
        assert done.returncode == 1 and broken(done, "R-SAST") == [f"{rel}:5"], done.stdout + done.stderr


def test_the_checks_step_looks_at_every_changed_file(repo):
    """A changed lockfile, exception or doc can break these rules, so the fast run passes every file."""
    steps = {s["id"]: s for s in tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]}
    assert steps["checks"]["paths"] == ["**"]


# --- the owner's exceptions -------------------------------------------------------------------------------


def test_expired_exception_stops_excusing(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "audit").mkdir()
    (repo / "audit/osv-scanner.json").write_text(osv_report())
    files = ["audit/osv-scanner.json", ".rekha/exceptions.toml"]
    done = run_checks(repo, "dep-audit", *files)
    assert done.returncode == 1 and broken(done, "R-CVE") == ["audit/osv-scanner.json"], done.stdout + done.stderr
    assert "GHSA-aaaa-bbbb-cccc (also CVE-2026-0001) in left-pad 1.0.0" in done.stdout
    assert "\nFix: " in done.stdout and "(target `GHSA-aaaa-bbbb-cccc`)" in done.stdout
    original = (repo / ".rekha/exceptions.toml").read_text()
    for target in ("GHSA-aaaa-bbbb-cccc", "CVE-2026-0001"):  # the advisory's id or any of its aliases
        (repo / ".rekha/exceptions.toml").write_text(original)
        write_exceptions(repo, exception("R-CVE", target, LATER))
        done = run_checks(repo, "dep-audit", *files)
        assert done.returncode == 0, done.stdout + done.stderr
    (repo / ".rekha/exceptions.toml").write_text(original)
    write_exceptions(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", TODAY - datetime.timedelta(days=1)))
    done = run_checks(repo, "dep-audit", *files)
    assert done.returncode == 1, done.stdout + done.stderr
    expired = (TODAY - datetime.timedelta(days=1)).isoformat()
    assert f"its exception expired on {expired}" in done.stdout


@pytest.mark.parametrize(
    ("override", "words"),
    [
        ({"reason": None}, "an exception has no reason, so it excuses nothing"),
        ({"reason": '"  "'}, "an exception has no reason"),
        ({"expires": None}, "an exception has no expiry date"),
        ({"expires": '"soon"'}, "an exception has no expiry date"),
        ({"decision": None}, "an exception has no decision"),
        ({"decision": '"0099"'}, "names decision 0099, which isn't in docs/decisions/"),
        ({"decision": "true"}, "an exception has no decision"),
        ({"target": None}, "an exception has no target"),
        ({"written": None}, "an exception has no written date"),
        ({"written": '"last week"'}, "an exception has no written date"),
    ],
)
def test_exception_without_reason_expiry_or_decision_is_a_violation(tmp_path, rendered, override, words):
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "audit").mkdir()
    (repo / "audit/osv-scanner.json").write_text(osv_report())
    write_exceptions(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", LATER, override))
    done = run_checks(repo, "dep-audit")
    assert done.returncode == 1, done.stdout + done.stderr
    line = next(
        i
        for i, text in enumerate((repo / ".rekha/exceptions.toml").read_text().splitlines(), 1)
        if text == "[[exception]]"
    )
    assert f"R-CVE broken in .rekha/exceptions.toml:{line}: " in done.stdout and words in done.stdout, done.stdout
    assert "audit/osv-scanner.json" in broken(done, "R-CVE")  # and it excuses nothing
    assert "Fix: give it rule, target, reason, expires" in done.stdout


def triaged(repo: Path, entry: str) -> subprocess.CompletedProcess[str]:
    """The recorded advisory, triaged with this one exception in place."""
    path = repo / ".rekha/exceptions.toml"
    original = path.read_text()
    write_exceptions(repo, entry)
    try:
        return run_checks(repo, "dep-audit")
    finally:
        path.write_text(original)


def exception_line(repo: Path) -> int:
    """The line of the exception write_exceptions adds (the file's first `[[exception]]`)."""
    text = (repo / ".rekha/exceptions.toml").read_text() + "\n" + exception("R-CVE", "x", LATER)
    return next(i for i, line in enumerate(text.splitlines(), 1) if line == "[[exception]]")


def test_an_exception_lasts_at_most_90_days_from_the_day_it_was_written(tmp_path, rendered):
    """R037: an exception expires at most 90 days after it is written. One that reaches further excuses
    nothing and is reported where it is written, with the latest expiry it may have."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "audit").mkdir()
    (repo / "audit/osv-scanner.json").write_text(osv_report())
    cap = WRITTEN + datetime.timedelta(days=CAP)
    done = triaged(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", cap))
    assert done.returncode == 0, done.stdout + done.stderr  # 90 days is the limit, not past it
    too_far = cap + datetime.timedelta(days=1)
    done = triaged(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", too_far))
    assert done.returncode == 1, done.stdout + done.stderr
    line = exception_line(repo)
    assert (
        f"R-CVE broken in .rekha/exceptions.toml:{line}: an exception expires on {too_far.isoformat()}, "
        f"{CAP + 1} days after it was written on {WRITTEN.isoformat()}; an exception lasts at most {CAP} days, "
        "so it excuses nothing."
    ) in done.stdout, done.stdout
    assert f"Fix: set expires to {cap.isoformat()} or earlier" in done.stdout, done.stdout
    assert "fresh reason" in done.stdout  # how to keep it longer: renew it on purpose
    assert "audit/osv-scanner.json" in broken(done, "R-CVE")  # the advisory is reported again


def test_an_exception_written_on_a_day_still_to_come_excuses_nothing(tmp_path, rendered):
    """A written date in the future would stretch the 90 days: it is refused."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "audit").mkdir()
    (repo / "audit/osv-scanner.json").write_text(osv_report())
    ahead = TODAY + datetime.timedelta(days=2)  # still ahead if a run crosses midnight
    entry = exception(
        "R-CVE", "GHSA-aaaa-bbbb-cccc", ahead + datetime.timedelta(days=30), {"written": ahead.isoformat()}
    )
    done = triaged(repo, entry)
    assert done.returncode == 1, done.stdout + done.stderr
    line = exception_line(repo)
    assert (
        f"R-CVE broken in .rekha/exceptions.toml:{line}: an exception was written on {ahead.isoformat()}, "
        "a day still to come"
    ) in done.stdout, done.stdout
    assert "Fix: write the day the exception was written" in done.stdout, done.stdout
    assert "audit/osv-scanner.json" in broken(done, "R-CVE")


def test_the_90_day_cap_holds_for_every_rule_that_takes_exceptions(tmp_path, rendered):
    """exceptions.py is shared by R-COOLDOWN, R-CVE, R-SAST and R-SECRETS: an entry past the cap is each
    rule's problem, and excuses nothing for any of them."""
    repo = copy_of(rendered("min-low"), tmp_path)
    checks = str(repo / "tools/checks")
    if checks not in sys.path:
        sys.path.insert(0, checks)
    lib = load_from(repo, "tools/checks/exceptions.py")
    too_far = WRITTEN + datetime.timedelta(days=CAP + 30)
    rules = ("R-COOLDOWN", "R-CVE", "R-SAST", "R-SECRETS")
    write_exceptions(repo, *(exception(rule, f"target-of-{rule}", too_far) for rule in rules))
    for rule in rules:
        [problem] = lib.problems(rule, repo)
        assert problem.rule == rule and f"an exception lasts at most {CAP} days" in problem.what, problem
        assert "set expires to" in problem.fix
        assert lib.excused(rule, repo) == set() and not lib.active(rule, f"target-of-{rule}", TODAY, repo)
    assert lib.load(repo) == []  # nothing past the cap is a usable exception


def test_renewing_an_exception_needs_a_fresh_decision(tmp_path, rendered):
    """R037: an exception that runs out is renewed on purpose, with a fresh reason and decision. Moving its
    dates on under the decision that first allowed it isn't that: the 90 days count from the decision too."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "audit").mkdir()
    (repo / "audit/osv-scanner.json").write_text(osv_report())
    first = TODAY - datetime.timedelta(days=100)
    decided(repo, "0006", first, "accept-advisory")
    renewed = {"written": TODAY.isoformat(), "decision": '"0006"'}  # only the dates moved on
    done = triaged(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", LATER, renewed))
    assert done.returncode == 1, done.stdout + done.stderr
    line = exception_line(repo)
    assert (
        f"R-CVE broken in .rekha/exceptions.toml:{line}: an exception expires on {LATER.isoformat()}, "
        f"{(LATER - first).days} days after decision 0006 was made on {first.isoformat()}; an exception lasts at "
        f"most {CAP} days, so it excuses nothing."
    ) in done.stdout, done.stdout
    assert "Fix: renew it on purpose: a fresh decision (`make decision`" in done.stdout, done.stdout
    assert "audit/osv-scanner.json" in broken(done, "R-CVE")  # the advisory is reported again
    decided(repo, "0007", TODAY, "renew-advisory")  # the owner decides again
    done = triaged(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", LATER, {**renewed, "decision": '"0007"'}))
    assert done.returncode == 0, done.stdout + done.stderr


def test_an_exception_whose_decision_has_no_date_excuses_nothing(tmp_path, rendered):
    """The 90 days count from the decision too, so a decision without its date line can't allow one."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "audit").mkdir()
    (repo / "audit/osv-scanner.json").write_text(osv_report())
    decided(repo, "0006", None, "accept-advisory")
    done = triaged(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", LATER, {"decision": "6"}))
    assert done.returncode == 1, done.stdout + done.stderr
    line = exception_line(repo)
    assert (
        f"R-CVE broken in .rekha/exceptions.toml:{line}: an exception names decision 0006, whose file has no date"
    ) in done.stdout, done.stdout
    assert "Fix: name a decision made with `make decision`" in done.stdout, done.stdout
    assert "audit/osv-scanner.json" in broken(done, "R-CVE")


def test_an_exception_under_a_replaced_decision_excuses_nothing(tmp_path, rendered):
    """R041 (plan 08 T1): a decision that a newer one supersedes is no grant anywhere, and an exception is a
    grant: once the owner takes the decision back, the exception stops excusing, and the finding names the
    decision that replaced it. The `- Supersedes:` line is read as the guard reads it."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / "audit").mkdir()
    (repo / "audit/osv-scanner.json").write_text(osv_report())
    decided(repo, "0006", WRITTEN, "accept-advisory")
    line = exception_line(repo)
    write_exceptions(repo, exception("R-CVE", "GHSA-aaaa-bbbb-cccc", LATER, {"decision": '"0006"'}))
    files = ["audit/osv-scanner.json", ".rekha/exceptions.toml"]
    done = run_checks(repo, "dep-audit", *files)
    assert done.returncode == 0, done.stdout + done.stderr
    newer = decided(repo, "0007", TODAY, "fix-the-advisory-instead")
    newer.write_text(newer.read_text().replace("- Modules: repo\n", "- Modules: repo\n- Supersedes: 0006\n"))
    done = run_checks(repo, "dep-audit", *files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert (
        f"R-CVE broken in .rekha/exceptions.toml:{line}: an exception names decision 0006, which was replaced by "
        "0007, so it excuses nothing."
    ) in done.stdout, done.stdout
    assert "Fix: fix the finding, or ask the owner and record a fresh decision" in done.stdout, done.stdout
    assert "audit/osv-scanner.json" in broken(done, "R-CVE")  # the advisory is reported again
    lib = load_from(repo, "tools/checks/exceptions.py")
    assert lib.load(repo) == [] and not lib.active("R-CVE", "GHSA-aaaa-bbbb-cccc", TODAY, repo)
    # a link, a file that isn't named like a decision, and a line that isn't the tag take nothing back
    newer.write_text(newer.read_text().replace("- Supersedes: 0006", "- supersedes: 0006"))
    (repo / "docs/decisions/notes.md").write_text("- Supersedes: 0006\n")
    (tmp_path / "elsewhere.md").write_text("- Supersedes: 0006\n")
    (repo / "docs/decisions/0008-linked.md").symlink_to(tmp_path / "elsewhere.md")
    done = run_checks(repo, "dep-audit", *files)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_exceptions_file_says_how_an_exception_is_written(rendered):
    text = (rendered("min-low") / ".rekha/exceptions.toml").read_text()
    assert "#   written = " in text and "at most 90 days" in text


def test_an_exception_for_a_rule_that_takes_none_is_reported(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    write_exceptions(repo, exception("R-CLOCK", "backend/x.py", LATER), exception("R-SAST", "backend/y.py:S602", LATER))
    done = run_checks(repo, "dep-audit")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "an exception names R-CLOCK, which takes no exceptions, so nothing reads it" in done.stdout
    assert done.stdout.count("R-CVE broken in .rekha/exceptions.toml:") == 1  # the R-SAST entry is sast's


def test_a_malformed_exception_of_another_rule_is_that_rules(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    write_exceptions(repo, exception("R-COOLDOWN", "react", None))
    done = run_checks(repo, "dep-cooldown")
    assert done.returncode == 1 and "R-COOLDOWN broken in .rekha/exceptions.toml:" in done.stdout, done.stdout
    assert run_checks(repo, "dep-audit").returncode == 0


# --- R-CVE: the audit -------------------------------------------------------------------------------------


def run_audit(repo: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/checks/dep_audit.py", *args],
        cwd=repo,
        env={**os.environ, **(env or {})},
        text=True,
        capture_output=True,
        timeout=600,
    )


def test_audit_writes_its_log(tmp_path, rendered):
    """The planted test and this one feed the audit a recorded report, so they need no network."""
    repo = copy_of(rendered("full-high"), tmp_path)
    recorded = tmp_path / "osv.json"
    recorded.write_text(osv_report())
    done = run_audit(repo, "--report", str(recorded))
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout.startswith("R-CVE broken in .rekha/logs/audit/osv-scanner.json: ")
    log = json.loads((repo / ".rekha/logs/audit.json").read_text())
    assert log["findings"] == 1 and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", log["ts"])
    assert (repo / ".rekha/logs/audit/osv-scanner.json").read_text() == recorded.read_text()
    write_exceptions(repo, exception("R-CVE", "CVE-2026-0001", LATER))
    done = run_audit(repo, "--report", str(recorded))
    assert done.returncode == 0 and "No known vulnerability left to triage." in done.stdout, done.stdout + done.stderr
    assert json.loads((repo / ".rekha/logs/audit.json").read_text())["findings"] == 0
    assert ".rekha/logs/" in (repo / ".gitignore").read_text()  # the report and the log stay local


def test_the_audit_takes_no_settings_from_the_repo_and_logs_what_it_read(tmp_path, rendered, monkeypatch):
    """OSV-Scanner reads an osv-scanner.toml beside a lockfile by itself, and one there switched off every advisory of
    a package with no exception recorded. (tests/health tries it with the real scanner.)"""
    repo = copy_of(rendered("full-high"), tmp_path)
    for name in ("uv.lock", "pnpm-lock.yaml"):
        (repo / name).write_text(f"{name}\n")
    asked = tmp_path / "asked.json"
    scanner = tmp_path / "osv-scanner"
    scanner.write_text(
        f"#!{sys.executable}\nimport json, sys\nfrom pathlib import Path\nargs = sys.argv[1:]\n"
        f"Path({str(asked)!r}).write_text(json.dumps([args, Path(args[args.index('--config') + 1]).read_text()]))\n"
        "print('{\"results\": []}')\n"
    )
    scanner.chmod(0o755)
    audit = load_from(repo, "tools/checks/dep_audit.py")
    monkeypatch.setattr(audit.scanners, "install", lambda name, root: scanner)
    assert audit.run(repo) == []
    args, settings = json.loads(asked.read_text())
    assert settings == "" and not Path(args[args.index("--config") + 1]).is_relative_to(repo)
    log = json.loads((repo / ".rekha/logs/audit.json").read_text())
    assert log["lockfiles"] == {n: audit.sha256(repo / n) for n in ("uv.lock", "pnpm-lock.yaml")}
    assert all(log["lockfiles"].values())


def test_audit_without_lockfiles_or_network_says_what_to_do(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    done = run_audit(repo)
    assert done.returncode == 2 and "isn't there, so it can't be audited. Fix: run `make setup`." in done.stderr
    (repo / "uv.lock").write_text("version = 1\n")
    (repo / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n")
    pins = repo / "tools/checks/scanners/pins.toml"
    pins.write_text(
        re.sub(r'(\[osv-scanner\][^\[]*?url = )"[^"]+"', r'\1"http://127.0.0.1:9/{version}/{asset}"', pins.read_text())
    )
    done = run_audit(repo, env={"REKHA_TOOLS_DIR": str(tmp_path / "tools")})
    assert done.returncode == 2, done.stdout + done.stderr
    assert "Couldn't download osv-scanner" in done.stderr and "needs the network" in done.stderr
    assert "Traceback" not in done.stderr and not (repo / ".rekha/logs/audit.json").exists()


# --- R-COOLDOWN -------------------------------------------------------------------------------------------

NOW = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
FRESH_LOCK = (
    'version = 1\nrequires-python = ">=3.13"\n\n[[package]]\nname = "fresh"\nversion = "1.0.0"\n'
    'source = { registry = "https://pypi.org/simple" }\n'
    f'wheels = [{{ url = "https://example.invalid/fresh-1.0.0-py3-none-any.whl", hash = "sha256:{"0" * 64}", '
    f'size = 1, upload-time = "{NOW}" }}]\n'
)


GIT_LOCK = (
    'version = 1\nrequires-python = ">=3.13"\n\n[[package]]\nname = "unreleased"\nversion = "0.1.0"\n'
    'source = { git = "https://git.example.test/team/unreleased?rev=main#' + "a" * 40 + '" }\n'
)
URL_LOCK = (
    'version = 1\nrequires-python = ">=3.13"\n\n[[package]]\nname = "direct"\nversion = "1.0.0"\n'
    'source = { url = "https://files.example.test/direct-1.0.0-py3-none-any.whl" }\n'
    f'wheels = [{{ url = "https://files.example.test/direct-1.0.0-py3-none-any.whl", hash = "sha256:{"0" * 64}" }}]\n'
)
PNPM_GIT_LOCK = """lockfileVersion: '9.0'

importers:

  .:
    dependencies:
      unreleased:
        specifier: github:team/unreleased
        version: https://codeload.git.example.test/team/unreleased/tar.gz/aaaaaaa

packages:

  unreleased@https://codeload.git.example.test/team/unreleased/tar.gz/aaaaaaa:
    resolution: {gitHosted: true, integrity: sha512-aaaa, tarball: https://codeload.git.example.test/team/unreleased/tar.gz/aaaaaaa}
    version: 3.0.1

  '@scope/plain@1.2.3':
    resolution: {integrity: sha512-bbbb}

snapshots:

  unreleased@https://codeload.git.example.test/team/unreleased/tar.gz/aaaaaaa: {}

  '@scope/plain@1.2.3': {}
"""


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{old!r} isn't in {path}"
    path.write_text(text.replace(old, new, 1))


COOLDOWN_BYPASSES = {
    "a shorter cooldown": (
        lambda r: edit(r / "pyproject.toml", '"7 days"', '"1 day"'),
        "pyproject.toml",
        'not "7 days"',
    ),
    "a fixed date": (
        lambda r: edit(r / "pyproject.toml", '"7 days"', '"2026-12-13T00:00:00Z"'),
        "pyproject.toml",
        "a fixed date that never moves",
    ),
    "uv.toml, which uv reads first": (
        lambda r: (r / "uv.toml").write_text('exclude-newer = "0 days"\n'),
        "uv.toml",
        "exclude-newer is '0 days'",
    ),
    "a per-package skip in uv": (
        lambda r: edit(
            r / "pyproject.toml", "[tool.uv]\n", '[tool.uv]\nexclude-newer-package = { django = "2026-12-14" }\n'
        ),
        "pyproject.toml",
        "exclude-newer-package lets django skip the cooldown",
    ),
    "a second Python project": (
        lambda r: (
            (r / "scripts").mkdir()
            or (r / "scripts/pyproject.toml").write_text('[project]\nname = "x"\nversion = "0"\n')
        ),
        "scripts/pyproject.toml",
        "[tool.uv] has no exclude-newer",
    ),
    "a release uploaded today": (
        lambda r: (r / "uv.lock").write_text(FRESH_LOCK),
        "uv.lock",
        "fresh 1.0.0 has a file uploaded",
    ),
    "pnpm's cooldown lowered": (
        lambda r: edit(r / "pnpm-workspace.yaml", "minimumReleaseAge: 10080", "minimumReleaseAge: 60"),
        "pnpm-workspace.yaml",
        "minimumReleaseAge is 60 minutes, not 10080",
    ),
    "pnpm's lockfile check off": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\ntrustLockfile: true"),
        "pnpm-workspace.yaml",
        "trustLockfile: true lets a release younger than the cooldown in",
    ),
    "pnpm's age check loosened": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\nminimumReleaseAgeStrict: false"),
        "pnpm-workspace.yaml",
        "minimumReleaseAgeStrict: false",
    ),
    "a package left out of pnpm's cooldown": (
        lambda r: edit(
            r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\nminimumReleaseAgeExclude:\n  - react@19.3.1"
        ),
        "pnpm-workspace.yaml",
        "minimumReleaseAgeExclude lets react@19.3.1 skip the cooldown",
    ),
    "pnpm's age check loosened, spelled as pnpm also reads it": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\nminimumReleaseAgeStrict: off"),
        "pnpm-workspace.yaml",
        "minimumReleaseAgeStrict: off lets a release younger than the cooldown in",
    ),
    "pnpm's age check loosened, as quoted text": (
        lambda r: edit(
            r / "pnpm-workspace.yaml", "allowBuilds: {}", 'allowBuilds: {}\nminimumReleaseAgeStrict: "false"'
        ),
        "pnpm-workspace.yaml",
        "minimumReleaseAgeStrict: false lets a release younger than the cooldown in",
    ),
    "pnpm's settings handed to another file": (
        lambda r: (
            edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", 'allowBuilds: {}\ninclude:\n  ./extra.yaml: "*"')
            or (r / "extra.yaml").write_text("minimumReleaseAgeExclude:\n  - react\n")
        ),
        "pnpm-workspace.yaml",
        "`include` hands pnpm's settings to another file or package, where the cooldown isn't checked",
    ),
    "a pnpmfile, whose hooks change pnpm's settings": (
        lambda r: (r / ".pnpmfile.cjs").write_text(
            "module.exports = { hooks: { updateConfig(c) { c.minimumReleaseAge = 0; return c } } }\n"
        ),
        ".pnpmfile.cjs",
        "its hooks can change pnpm's settings and what it installs, so the cooldown isn't checked",
    ),
    "a pnpmfile named in the settings": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\npnpmfile: tools/hooks.cjs"),
        "pnpm-workspace.yaml",
        "`pnpmfile` names a script whose hooks can change pnpm's settings",
    ),
    "config packages, which bring their own hooks": (
        lambda r: edit(
            r / "pnpm-workspace.yaml",
            "allowBuilds: {}",
            "allowBuilds: {}\nconfigDependencies:\n  pnpm-plugin-example: 1.0.0+sha512-abc",
        ),
        "pnpm-workspace.yaml",
        "`configDependencies` installs packages whose hooks can change pnpm's settings",
    ),
    "a Python package from a git repository": (
        lambda r: (r / "uv.lock").write_text(GIT_LOCK),
        "uv.lock",
        "unreleased 0.1.0 comes from a git repository, not a package index, so no cooldown holds for it",
    ),
    "a Python package from a URL": (
        lambda r: (r / "uv.lock").write_text(URL_LOCK),
        "uv.lock",
        "direct 1.0.0 comes from a URL, not a package index, so no cooldown holds for it",
    ),
    "a Python package with no upload time": (
        lambda r: (r / "uv.lock").write_text(FRESH_LOCK.replace(f', upload-time = "{NOW}"', "")),
        "uv.lock",
        "fresh 1.0.0 has no upload time, so its age can't be known",
    ),
    "an npm package from a git repository": (
        lambda r: (r / "pnpm-lock.yaml").write_text(PNPM_GIT_LOCK),
        "pnpm-lock.yaml:13",
        "unreleased comes from a git repository or a URL, not the registry, so no cooldown holds for it",
    ),
    "the cooldown set in .npmrc": (
        lambda r: (r / ".npmrc").write_text("minimum-release-age=0\n"),
        ".npmrc:1",
        "minimum-release-age is set in .npmrc",
    ),
    "Renovate's cooldown lowered": (
        lambda r: edit(r / "renovate.json", '"minimumReleaseAge": "7 days"', '"minimumReleaseAge": "1 day"'),
        "renovate.json",
        "Renovate's minimumReleaseAge is '1 day', not '7 days'",
    ),
    "Renovate's early PRs": (
        lambda r: edit(r / "renovate.json", '"internalChecksFilter": "strict"', '"internalChecksFilter": "none"'),
        "renovate.json",
        'internalChecksFilter isn\'t "strict"',
    ),
    "a Renovate rule with no wait": (
        lambda r: edit(
            r / "renovate.json", '"pinDigests": true', '"pinDigests": true,\n      "minimumReleaseAge": "0 days"'
        ),
        "renovate.json",
        "package rule 1 lets (every package it matches) through after '0 days'",
    ),
}


@pytest.mark.parametrize("name", COOLDOWN_BYPASSES)
def test_cooldown_catches_each_way_round_it(tmp_path, rendered, name):
    change, where, words = COOLDOWN_BYPASSES[name]
    repo = copy_of(rendered("full-high"), tmp_path)
    change(repo)
    done = run_checks(repo, "dep-cooldown")
    assert done.returncode == 1, done.stdout + done.stderr
    assert any(p == where or p.startswith(f"{where}:") for p in broken(done, "R-COOLDOWN")), done.stdout
    assert words in done.stdout and "\nFix: " in done.stdout, done.stdout


def test_an_exception_lets_one_package_skip_the_cooldown_until_it_expires(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    edit(
        repo / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\nminimumReleaseAgeExclude:\n  - react@19.3.1"
    )
    (repo / "uv.lock").write_text(FRESH_LOCK)
    original = (repo / ".rekha/exceptions.toml").read_text()
    write_exceptions(repo, exception("R-COOLDOWN", "react", LATER), exception("R-COOLDOWN", "fresh", LATER))
    done = run_checks(repo, "dep-cooldown")
    assert done.returncode == 0, done.stdout + done.stderr
    (repo / ".rekha/exceptions.toml").write_text(original)
    yesterday = TODAY - datetime.timedelta(days=1)
    write_exceptions(repo, exception("R-COOLDOWN", "react", yesterday), exception("R-COOLDOWN", "fresh", yesterday))
    done = run_checks(repo, "dep-cooldown")
    assert done.returncode == 1 and done.stdout.count(f"its exception expired on {yesterday.isoformat()}") == 2


@pytest.mark.parametrize(
    "hidden",
    [
        "---\ntrustLockfile: true",
        '"trustLockfil\\u0065": true',  # pnpm reads the escape as `e`
        "trustLockfile: !!bool true",
        "? trustLockfile\n: true",
        "&a trustLockfile: true",  # pnpm reads a key with an anchor or a tag as the key
        "!!str trustLockfile: true",
        "trustLockfile:\n  true",
    ],
)
def test_a_pnpm_setting_the_check_cant_read_stops_it(tmp_path, rendered, hidden):
    """A YAML anchor, a second document or an escaped letter could hide a setting from a simple reader;
    it stops instead."""
    repo = copy_of(rendered("min-low"), tmp_path)
    edit(repo / "pnpm-workspace.yaml", "allowBuilds: {}", f"allowBuilds: {{}}\n{hidden}")
    for capability in ("dep-cooldown", "dep-lock"):
        done = run_checks(repo, capability)
        assert done.returncode == 2 and "pnpm-workspace.yaml:" in done.stderr and "Fix: " in done.stderr, (
            done.stdout + done.stderr
        )


def test_a_byte_order_mark_hides_no_pnpm_setting(tmp_path, rendered):
    """pnpm skips a byte-order mark at the start of the file, so the first setting is read as it is."""
    repo = copy_of(rendered("full-high"), tmp_path)
    path = repo / "pnpm-workspace.yaml"
    path.write_text("\ufefftrustLockfile: true\ndangerouslyAllowAllBuilds: true\n" + path.read_text())
    done = run_checks(repo, "dep-cooldown")
    assert broken(done, "R-COOLDOWN") == ["pnpm-workspace.yaml:1"], done.stdout + done.stderr
    assert "pnpm-workspace.yaml:2" in broken(run_checks(repo, "dep-lock"), "R-LOCK")


def test_a_package_from_outside_the_registries_needs_an_exception(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "uv.lock").write_text(GIT_LOCK)
    (repo / "pnpm-lock.yaml").write_text(PNPM_GIT_LOCK)
    done = run_checks(repo, "dep-cooldown")
    assert sorted(broken(done, "R-COOLDOWN")) == ["pnpm-lock.yaml:13", "uv.lock:5"], done.stdout + done.stderr
    assert "target `unreleased`" in done.stdout
    write_exceptions(repo, exception("R-COOLDOWN", "unreleased", LATER))
    done = run_checks(repo, "dep-cooldown")
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_changed_pnpmfile_is_seen_by_a_fast_run(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / ".pnpmfile.mjs").write_text("export const hooks = {}\n")
    for capability, rule in (("dep-cooldown", "R-COOLDOWN"), ("dep-lock", "R-LOCK")):
        done = run_checks(repo, capability, ".pnpmfile.mjs")
        assert done.returncode == 1 and ".pnpmfile.mjs" in broken(done, rule), done.stdout + done.stderr


@pytest.mark.parametrize(
    ("rel", "text", "capabilities"),
    [
        ("renovate.json", "[1, 2]\n", ["dep-cooldown"]),
        ("renovate.json", '{"packageRules": {"a": 1}}\n', ["dep-cooldown"]),
        ("pnpm-workspace.yaml", b"packages: \xff\xfe\n", ["dep-cooldown", "dep-lock"]),
        ("audit/osv-scanner.json", '{"results": [{"packages": [{"vulnerabilities": "x"}]}]}\n', ["dep-audit"]),
        ("audit/osv-scanner.json", '{"results": [1]}\n', ["dep-audit"]),
    ],
)
def test_a_file_the_checks_cant_read_stops_them_with_what_to_do(tmp_path, rendered, rel, text, capabilities):
    """Exit 2 and a Fix line, never a traceback (which would exit 1, like a broken rule)."""
    repo = copy_of(rendered("min-low"), tmp_path)
    (repo / rel).parent.mkdir(exist_ok=True)
    if isinstance(text, bytes):
        (repo / rel).write_bytes(text)
    else:
        (repo / rel).write_text(text)
    for capability in capabilities:
        done = run_checks(repo, capability)
        assert done.returncode == 2, done.stdout + done.stderr
        assert rel in done.stderr and "Fix: " in done.stderr and "Traceback" not in done.stderr, done.stderr


# --- R-LOCK (the parts that need no lockfile) ------------------------------------------------------------

LOCK_BYPASSES = {
    "uv.toml without no-build": (
        lambda r: (r / "uv.toml").write_text('exclude-newer = "7 days"\n'),
        "uv.toml",
        "no-build isn't true",
    ),
    "no-build switched off": (
        lambda r: edit(r / "pyproject.toml", "no-build = true", "no-build = false"),
        "pyproject.toml",
        "no-build isn't true",
    ),
    "every install script allowed": (
        lambda r: edit(
            r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\ndangerouslyAllowAllBuilds: true"
        ),
        "pnpm-workspace.yaml",
        "dangerouslyAllowAllBuilds runs every package's install scripts",
    ),
    "a refused script let through": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\nstrictDepBuilds: false"),
        "pnpm-workspace.yaml",
        "strictDepBuilds: false",
    ),
    "every install script allowed, spelled as pnpm also reads it": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\ndangerouslyAllowAllBuilds: on"),
        "pnpm-workspace.yaml",
        "dangerouslyAllowAllBuilds runs every package's install scripts",
    ),
    "a refused script let through, as quoted text": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", 'allowBuilds: {}\nstrictDepBuilds: "false"'),
        "pnpm-workspace.yaml",
        "strictDepBuilds: false",
    ),
    "the allow list handed to another file": (
        lambda r: (
            edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", 'include:\n  ./extra.yaml: ["allowBuilds"]')
            or (r / "extra.yaml").write_text("allowBuilds:\n  esbuild: true\n")
        ),
        "pnpm-workspace.yaml",
        "`include` hands pnpm's settings to another file or package, where the allow list isn't checked",
    ),
    "a pnpmfile, whose hooks change pnpm's settings": (
        lambda r: (r / ".pnpmfile.cjs").write_text(
            "module.exports = { hooks: { updateConfig(c) { c.dangerouslyAllowAllBuilds = true; return c } } }\n"
        ),
        ".pnpmfile.cjs",
        "its hooks can change pnpm's settings and what it installs, so the allow list isn't checked",
    ),
    "an allow list pnpm 12 doesn't read": (
        lambda r: edit(
            r / "pnpm-workspace.yaml", "allowBuilds: {}", "allowBuilds: {}\nonlyBuiltDependencies:\n  - esbuild"
        ),
        "pnpm-workspace.yaml",
        "onlyBuiltDependencies looks like a build allow list, but pnpm 12 doesn't read it",
    ),
    "no allow list": (
        lambda r: edit(r / "pnpm-workspace.yaml", "allowBuilds: {}", ""),
        "pnpm-workspace.yaml",
        "no allow list of packages whose install scripts may run",
    ),
    "a package.json outside the workspace": (
        lambda r: (r / "scripts").mkdir() or (r / "scripts/package.json").write_text('{"dependencies": {"x": "1"}}\n'),
        "scripts/package.json",
        "in no pnpm workspace",
    ),
    "no lockfile": (lambda r: None, "pyproject.toml", "there is no uv.lock beside it"),
    # R048 (plan 08 T11): the database image by its digest, so the same tag can't bring a different build
    "the image by its tag only": (
        lambda r: unpin_image(r / "docker-compose.yml"),
        "docker-compose.yml:11",
        "the image has no digest",
    ),
    "an image in another Compose file": (
        lambda r: (r / "compose.override.yaml").write_text("services:\n  cache:\n    image: 'redis:8.2'\n"),
        "compose.override.yaml:3",
        "the image has no digest",
    ),
    # Compose reads the same key however YAML lets it be written (plan 08 T11 review)
    "a quoted image key": (
        lambda r: (r / "compose.override.yaml").write_text('services:\n  cache:\n    "image": redis:8.2\n'),
        "compose.override.yaml:3",
        "the image has no digest",
    ),
    "a space before the colon": (
        lambda r: (r / "compose.override.yaml").write_text("services:\n  cache:\n    image : redis:8.2\n"),
        "compose.override.yaml:3",
        "the image has no digest",
    ),
    "a flow mapping": (
        lambda r: (r / "compose.override.yaml").write_text("services:\n  cache: {restart: always, image: redis:8.2}\n"),
        "compose.override.yaml:2",
        "the image has no digest",
    ),
    "a line separator in a comment above": (  # Python's splitlines() would count it as a line, YAML doesn't
        lambda r: (r / "compose.override.yaml").write_text(
            "# a note\u2028more of it\nservices:\n  cache:\n    # pinned below\n    image: redis:8.2\n"
        ),
        "compose.override.yaml:5",
        "the image has no digest",
    ),
    "a Compose file written as JSON": (
        lambda r: (r / "compose.override.yaml").write_text('{"services": {"cache": {"image": "redis:8.2"}}}\n'),
        "compose.override.yaml:1",
        "the image has no digest",
    ),
    # With `build:` and no `pull_policy: build`, Compose pulls the image by that name first and builds only
    # when the registry has none (the Compose build specification), so the pull has no digest
    "a build beside an image Compose pulls first": (
        lambda r: (r / "compose.override.yaml").write_text("services:\n  cache:\n    image: redis:8.2\n    build: .\n"),
        "compose.override.yaml:3",
        "Compose pulls `redis:8.2` first",
    ),
    # The live site's image (R141)
    "a Dockerfile's image by its tag only": (
        lambda r: edit(r / "Dockerfile", "FROM node:24", "FROM --platform=linux/amd64 node:24-slim AS x\nFROM node:24"),
        "Dockerfile",
        "the image has no digest (`node:24-slim`)",
    ),
    "a file copied out of an image": (
        lambda r: (r / "web.Dockerfile").write_text("FROM scratch\nCOPY --from=ghcr.io/a/b:1 /b /b\n"),
        "web.Dockerfile:2",
        "the image has no digest",
    ),
    "an image on a continued line": (
        lambda r: (r / "Dockerfile.web").write_text(
            "FROM scratch\nRUN --mount=type=cache,target=/c \\\n  --mount=type=bind,from=a/b:1 true\n"
        ),
        "Dockerfile.web:2",
        "the image has no digest",
    ),
    "a folder mounted out of an image": (
        lambda r: (r / "Dockerfile.web").write_text("FROM scratch\nRUN --mount=type=bind,from=a/b:1,target=/b true\n"),
        "Dockerfile.web:2",
        "the image has no digest",
    ),
}


def unpin_image(path: Path) -> None:
    """The image line as it was before R048: the tag alone."""
    text = path.read_text()
    found = re.search(r"(image: postgres:[0-9.]+)@sha256:[0-9a-f]{64}", text)
    assert found, text
    path.write_text(text.replace(found.group(0), found.group(1), 1))


@pytest.mark.parametrize("name", LOCK_BYPASSES)
def test_lock_catches_each_way_round_it(tmp_path, rendered, name):
    change, where, words = LOCK_BYPASSES[name]
    repo = copy_of(rendered("full-high"), tmp_path)
    change(repo)
    done = run_checks(repo, "dep-lock")
    assert done.returncode == 1, done.stdout + done.stderr
    assert any(p == where or p.startswith(f"{where}:") for p in broken(done, "R-LOCK")), done.stdout
    assert words in done.stdout and "\nFix: " in done.stdout, done.stdout


def test_an_image_built_here_needs_no_digest(tmp_path, rendered):
    """A service with `build:` and `pull_policy: build` makes its own image every time, and `image:` beside it
    only names the result (Renovate's Compose manager leaves it alone too). Without that pull_policy, Compose
    pulls the name first and builds only when the registry has none, so the image needs its digest; and an
    image the same file pulls still does."""
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "compose.override.yaml").write_text(
        "services:\n  web:\n    image: shop-web:dev\n    build:\n      context: .\n    pull_policy: build\n"
        "  worker:\n    \"pull_policy\": 'build'\n    build: .\n    # the image the build makes\n"
        "    image: shop-worker:dev\n"
        "  cache:\n    image: redis:8.2\n    environment:\n      build: none\n      pull_policy: build\n"
        "  pulled:\n    build: .\n    image: shop-pulled:dev\n    pull_policy: missing\n"
    )
    done = run_checks(repo, "dep-lock", "compose.override.yaml")
    found = [p for p in broken(done, "R-LOCK") if p.startswith("compose.override")]
    assert found == ["compose.override.yaml:13", "compose.override.yaml:19"], done.stdout
    assert "add `pull_policy: build`" in done.stdout
    assert "Renovate keeps" not in done.stdout  # a newer build waits on its dashboard (plan 08 T11 review)


def test_a_dockerfile_s_own_stages_need_no_digest(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    (repo / "tool.Dockerfile").write_text(
        f"FROM node:24@sha256:{'a' * 64} AS Build\nFROM build AS next\nCOPY --from=build /a /a\nCOPY --from=0 /a /b\n"
        "RUN uvx --from=ruff ruff --version\nFROM scratch\nCOPY --from=next /a /a\n"
        f"ARG BASE=b:1@sha256:{'b' * 64}\nFROM \\\n  ${{BASE}}\nRUN <<END\nFROM users\nEND\n"
        "RUN python -c 'import a' \\\n  # a note\n  from os import path\n"
    )
    done = run_checks(repo, "dep-lock", "tool.Dockerfile")
    assert not [p for p in broken(done, "R-LOCK") if "ockerfile" in p], done.stdout


def test_dep_lock_looks_only_when_a_dependency_file_changed(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = run_checks(repo, "dep-lock", "backend/manage.py")
    assert done.returncode == 0 and done.stdout == "No rule broken.\n", done.stdout + done.stderr
    assert run_checks(repo, "dep-lock", "frontend/package.json").returncode == 1  # no lockfile yet
    assert run_checks(repo, "dep-lock", "docker-compose.yml").returncode == 1  # a Compose file is one too


# --- missing tools ----------------------------------------------------------------------------------------


def test_missing_tool_fails_with_install_hint(tmp_path, rendered):
    """A scanner that isn't there never passes quietly: the check stops (exit 2) with the command."""
    repo = copy_of(rendered("full-high"), tmp_path)
    done = run_with(repo, {"REKHA_TOOLS_DIR": str(tmp_path / "no-tools")}, "secret-scan")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "gitleaks 8.30.1 isn't installed" in done.stderr and "Fix: run `make setup`" in done.stderr
    done = run_checks(repo, "sast")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "Semgrep isn't installed" in done.stderr and "Fix: run `make setup`." in done.stderr
    (repo / "uv.lock").write_text("version = 1\n")
    done = run_with(repo, {"PATH": "/usr/bin:/bin"}, "dep-lock")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "`uv` isn't installed" in done.stderr and "Fix: run `make setup`" in done.stderr
    for what in ("secret-scan", "sast", "dep-lock"):
        assert "Traceback" not in run_with(repo, {"PATH": "/usr/bin:/bin", "REKHA_TOOLS_DIR": "/nowhere"}, what).stderr


def test_a_scanner_that_isnt_the_pinned_build_never_runs(tmp_path, rendered):
    """The installed file is checked against its pin every time, so one swapped in the tools folder (or
    a folder REKHA_TOOLS_DIR names) is refused, not run."""
    repo = copy_of(rendered("min-low"), tmp_path)
    pins = tomllib.loads((repo / "tools/checks/scanners/pins.toml").read_text())
    ran = tmp_path / "ran"
    script = (
        f'#!/bin/sh\ntouch {ran}\nwhile [ $# -gt 0 ]; do [ "$1" = "--report-path" ] && echo "[]" > "$2"; shift; done\n'
    )
    for platform in pins["gitleaks"]["platforms"]:
        fake = tmp_path / "tools" / f"gitleaks-{pins['gitleaks']['version']}-{platform}" / "gitleaks"
        fake.parent.mkdir(parents=True)
        fake.write_text(script)
        fake.chmod(0o755)
    (repo / "backend/_token.py").write_text('api_token = "rekha_test_' + "4f9c2a7e1b8d3c6f0a5e9b2d" + '"\n')
    done = run_with(repo, {"REKHA_TOOLS_DIR": str(tmp_path / "tools")}, "secret-scan")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "isn't the pinned build" in done.stderr and "Fix: run `make setup`" in done.stderr, done.stderr
    assert not ran.exists()


def test_a_scanner_for_another_platform_says_so(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    pins = repo / "tools/checks/scanners/pins.toml"
    pins.write_text(re.sub(r"^(darwin|linux)-(arm64|x64) = .*\n", "", pins.read_text(), flags=re.M))
    done = run_with(repo, {"REKHA_TOOLS_DIR": str(tmp_path / "t")}, "secret-scan")
    assert done.returncode == 2 and "There's no pinned gitleaks build for this machine" in done.stderr


# --- setup installs the scanners --------------------------------------------------------------------------


def fake_bin(tmp: Path, **scripts: str) -> dict[str, str]:
    bindir = tmp / "bin"
    bindir.mkdir(exist_ok=True)
    for name, body in scripts.items():
        path = bindir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(tmp)}


def test_setup_installs_gitleaks_and_semgreps_own_environment(tmp_path):
    repo = tmp_path / "repo"
    (repo / "tools/checks/scanners/semgrep").mkdir(parents=True)
    for name in ("setup.py", "worktree_env.py", "stack.py", "stack.toml"):
        shutil.copy(TEMPLATES / "tools" / name, repo / "tools" / name)
    (repo / "docker-compose.yml").write_text("services: {}\n")
    (repo / "pyproject.toml").write_text("")
    (repo / "uv.lock").write_text("")
    (repo / "tools/checks/secret_scan.toml").write_text("")
    (repo / "tools/checks/scanners/semgrep/pyproject.toml").write_text("")
    log = tmp_path / "calls.log"
    env = fake_bin(tmp_path, uv=f'echo "uv $* [$UV_PROJECT_ENVIRONMENT]" >> {log}', git="exit 0", docker="exit 0")
    done = subprocess.run(
        [sys.executable, "tools/setup.py", "--no-db"], cwd=repo, env=env, text=True, capture_output=True, timeout=60
    )
    assert done.returncode == 0, done.stdout + done.stderr
    calls = log.read_text()
    assert "uv run python tools/checks/scanners.py install gitleaks" in calls
    venv = str((repo / ".rekha/venvs/semgrep").resolve())
    assert f"uv lock --project tools/checks/scanners/semgrep [{venv}]" in calls  # no lock yet: locked once
    assert f"uv sync --locked --project tools/checks/scanners/semgrep [{venv}]" in calls
    assert "uv sync --locked []" in calls  # the app's own environment is untouched by it
    log.write_text("")
    (repo / "tools/checks/scanners/semgrep/uv.lock").write_text("")
    (repo / "tools/checks/scanners/semgrep/pyproject.toml").unlink()
    (repo / "tools/checks/secret_scan.toml").unlink()
    assert subprocess.run([sys.executable, "tools/setup.py", "--no-db"], cwd=repo, env=env).returncode == 0
    assert "scanners.py" not in log.read_text() and "semgrep" not in log.read_text()


# --- the scanners' pins (network) ------------------------------------------------------------------------

CHECKSUMS = {
    "gitleaks": "https://github.com/gitleaks/gitleaks/releases/download/v{version}/gitleaks_{version}_checksums.txt",
    "osv-scanner": "https://github.com/google/osv-scanner/releases/download/v{version}/osv-scanner_SHA256SUMS",
}
RELEASES = {
    "gitleaks": "https://api.github.com/repos/gitleaks/gitleaks/releases/tags/v{version}",
    "osv-scanner": "https://api.github.com/repos/google/osv-scanner/releases/tags/v{version}",
}


def test_the_scanner_pins_are_well_formed():
    pins = tomllib.loads((TEMPLATES / "tools/checks/scanners/pins.toml").read_text())
    found = re.search(
        r"Checked against PyPI and npm on (\d{4}-\d\d-\d\d)", (rekha.ROOT / "packs/django-react/pack.toml").read_text()
    )
    assert found, "pack.toml's [versions] comment must say the day the pins were checked"
    pinned_on = datetime.date.fromisoformat(found[1])
    for name in ("gitleaks", "osv-scanner"):
        pin = pins[name]
        assert set(pin["platforms"]) == {"darwin-arm64", "darwin-x64", "linux-arm64", "linux-x64"}, name
        assert all(re.fullmatch(r"[0-9a-f]{64}", p["sha256"]) for p in pin["platforms"].values()), name
        # A download that is an archive also pins the file taken out of it, which is what runs.
        for build in pin["platforms"].values():
            assert ("binary_sha256" in build) == ("member" in pin), name
            assert re.fullmatch(r"[0-9a-f]{64}", build.get("binary_sha256", build["sha256"])), name
        assert pin["published"] <= pinned_on - datetime.timedelta(days=7), f"{name} is newer than High's cooldown"


@pytest.mark.network
def test_the_scanner_pins_match_their_releases():
    pins = tomllib.loads((TEMPLATES / "tools/checks/scanners/pins.toml").read_text())
    for name, url in CHECKSUMS.items():
        pin = pins[name]
        with urllib.request.urlopen(url.format(version=pin["version"]), timeout=60) as r:
            pairs = [line.split() for line in r.read().decode().splitlines() if line.strip()]
        sums = {file: digest for digest, file in pairs}
        for build in pin["platforms"].values():
            asset = pin["url"].format(version=pin["version"], asset=build["asset"]).rsplit("/", 1)[1]
            assert sums.get(asset) == build["sha256"], f"{name} {asset}"
        with urllib.request.urlopen(RELEASES[name].format(version=pin["version"]), timeout=60) as r:
            published = datetime.date.fromisoformat(json.load(r)["published_at"][:10])
        assert published == pin["published"], name


@pytest.mark.network
def test_the_pinned_binaries_are_the_files_inside_the_pinned_downloads():
    """binary_sha256 is what runs: the `member` of each archive, checked on every use."""
    import hashlib
    import io
    import tarfile

    pins = tomllib.loads((TEMPLATES / "tools/checks/scanners/pins.toml").read_text())
    for name, pin in pins.items():
        if "member" not in pin:
            continue
        for platform, build in pin["platforms"].items():
            url = pin["url"].format(version=pin["version"], asset=build["asset"])
            with urllib.request.urlopen(url, timeout=300) as r:
                data = r.read()
            assert hashlib.sha256(data).hexdigest() == build["sha256"], f"{name} {platform}"
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                member = archive.extractfile(archive.getmember(pin["member"]))
                assert member is not None
                assert hashlib.sha256(member.read()).hexdigest() == build["binary_sha256"], f"{name} {platform}"


# --- in installed repos (the sample tests) ---------------------------------------------------------------


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_planted_violation_is_caught(installed, profile):
    """Each rule's planted test: a cooldown of 0 and a release uploaded today; a package added without
    relocking, a hash taken out and every install script allowed; a recorded audit finding with no
    exception; a command run through the shell (and raw HTML in a page from Medium); a made-up token."""
    repo = installed(profile)
    tests = [f"backend/tests/rules/planted/{name}" for _, name in PLANTED.values()]
    done = in_repo(repo, "uv", "run", "pytest", *tests, "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "5 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert not [p for p in repo.rglob("_planted_*") if ".venv" not in p.parts and "node_modules" not in p.parts]


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_installed_repos_break_none_of_these_rules(installed, profile):
    """No false positives: the locked packages, the scanners and Semgrep's rules on a clean repo."""
    repo = installed(profile)
    for capability in (*DATA, "empty"):
        done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", capability)
        assert done.returncode == 0, (capability, done.stdout[-3000:] + done.stderr[-3000:])
    assert (repo / "uv.lock").is_file() and (repo / "pnpm-lock.yaml").is_file()
    root_lock = (repo / "uv.lock").read_text()
    assert 'name = "semgrep"' not in root_lock
    if profile == "full-high":
        assert (repo / "tools/checks/scanners/semgrep/uv.lock").is_file()
        assert (repo / ".rekha/venvs/semgrep/bin/semgrep").is_file()
        assert "no-build = true" in (repo / "tools/checks/scanners/semgrep/pyproject.toml").read_text()


SAST_HIDDEN = {
    "backend/modules/orders/_hidden.py": (
        "import subprocess\n\n\ndef run(command: str) -> None:\n"
        "    subprocess.run(command, shell=True, check=True)  # noqa: S602\n"
    ),
    "frontend/src/_hidden.tsx": (
        "export function Hidden({ html }: { html: string }) {\n"
        "  // nosemgrep\n"
        "  return <div dangerouslySetInnerHTML={{ __html: html }} />; // nosemgrep: react-raw-html\n}\n"
    ),
    # A generated file's name hides nothing from R-SAST (the other checks leave `*.gen.*` out).
    "frontend/src/_hidden.gen.tsx": (
        "export function Generated({ html }: { html: string }) {\n"
        "  return <div dangerouslySetInnerHTML={{ __html: html }} />;\n}\n"
    ),
}


@pytest.mark.sample
def test_sast_ignores_noqa_and_nosemgrep_but_honours_an_exception(installed):
    repo = installed("full-high")
    exceptions = repo / ".rekha/exceptions.toml"
    original = exceptions.read_text()
    try:
        with planting(repo, SAST_HIDDEN) as paths:
            done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "sast", *paths)
            assert done.returncode == 1, done.stdout + done.stderr
            assert sorted(broken(done, "R-SAST")) == [
                "backend/modules/orders/_hidden.py:5",
                "frontend/src/_hidden.gen.tsx:2",
                "frontend/src/_hidden.tsx:3",
            ]
            assert "S602" in done.stdout and "react-raw-html" in done.stdout
            assert "Fix: render the text as children" in done.stdout
            write_exceptions(
                repo,
                exception("R-SAST", "backend/modules/orders/_hidden.py:S602", LATER),
                exception("R-SAST", "frontend/src/_hidden.tsx:react-raw-html", LATER),
                exception("R-SAST", "frontend/src/_hidden.gen.tsx:react-raw-html", LATER),
            )
            done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "sast", *paths, ".rekha/exceptions.toml")
            assert done.returncode == 0, done.stdout + done.stderr
    finally:
        exceptions.write_text(original)
        (repo / DECISION_FILE).unlink(missing_ok=True)  # the installed repo is shared with other tests


@pytest.mark.sample
def test_secret_scan_ignores_the_ways_to_hide_a_secret(installed, tmp_path, rendered):
    """In a git copy: `gitleaks:allow`, a .gitleaksignore and a .gitleaks.toml hide nothing; a git-ignored
    file (.env) is never read; the secret itself is never printed."""
    installed("min-low")  # gitleaks is installed (shared by every repo on this machine)
    repo = copy_of(rendered("min-low"), tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    token = "rekha_test_" + "4f9c2a7e1b8d3c6f0a5e9b2d"
    files = {
        "backend/modules/hidden.py": f'api_token = "{token}"  # gitleaks:allow\n',
        "docs/notes.md": f'Use `auth_token = "{token}"` to sign in.\n',
        ".gitleaksignore": "backend/modules/hidden.py:generic-api-key:1\ndocs/notes.md:generic-api-key:1\n",
        ".gitleaks.toml": "[extend]\nuseDefault = true\n\n[allowlist]\npaths = ['''.*''']\n",
        ".env": f'API_TOKEN = "{token}"\n',
    }
    for rel, text in files.items():
        (repo / rel).write_text(text)
    done = run_checks(repo, "secret-scan")
    assert done.returncode == 1, done.stdout + done.stderr
    assert sorted(broken(done, "R-SECRETS")) == ["backend/modules/hidden.py:1", "docs/notes.md:1"], done.stdout
    assert "generic-api-key" in done.stdout and "(target `docs/notes.md:generic-api-key`)" in done.stdout
    assert token not in done.stdout + done.stderr
    write_exceptions(repo, exception("R-SECRETS", "docs/notes.md:generic-api-key", LATER))
    done = run_checks(repo, "secret-scan")
    assert broken(done, "R-SECRETS") == ["backend/modules/hidden.py:1"], done.stdout + done.stderr


@pytest.mark.sample
def test_dep_lock_fails_on_an_image_without_a_digest(installed, tmp_path):
    """R048: in an installed repo, where the lockfiles are in step, the one thing broken is the image line: a
    Compose image by its tag alone (or by a variable, or a short digest) is no pinned image."""
    repo = copy_of(installed("full-high"), tmp_path)
    done = run_checks(repo, "dep-lock")
    assert done.returncode == 0, done.stdout + done.stderr
    compose = repo / "docker-compose.yml"
    pinned = compose.read_text()
    image = re.search(r"image: (postgres:[0-9.]+)@(sha256:[0-9a-f]{64})", pinned)
    assert image, pinned
    line = pinned.count("\n", 0, image.start()) + 1
    for unpinned in (image.group(1), "${DB_IMAGE:-postgres:17}", f"{image.group(1)}@sha256:{'0' * 12}"):
        compose.write_text(pinned.replace(image.group(0), f"image: {unpinned}"))
        done = run_checks(repo, "dep-lock")
        assert done.returncode == 1 and broken(done, "R-LOCK") == [f"docker-compose.yml:{line}"], done.stdout
        assert f"R-LOCK broken in docker-compose.yml:{line}: " in done.stdout
        assert "the image has no digest" in done.stdout and "\nFix: " in done.stdout


@pytest.mark.sample
def test_lock_catches_a_lockfile_out_of_step(installed, tmp_path):
    """With the real lockfiles: none out of step on a clean copy; a dependency added by hand to either
    project, or a lockfile git ignores, is caught."""
    repo = copy_of(installed("full-high"), tmp_path)
    done = run_checks(repo, "dep-lock")
    assert done.returncode == 0, done.stdout + done.stderr
    edit(repo / "pyproject.toml", "dependencies = [\n", 'dependencies = [\n    "six==1.17.0",\n')
    done = run_checks(repo, "dep-lock")
    assert done.returncode == 1 and "uv.lock isn't in step with it" in done.stdout, done.stdout + done.stderr
    repo = copy_of(installed("full-high"), tmp_path, "frontend-step")
    edit(repo / "frontend/package.json", '"dependencies": {\n', '"dependencies": {\n    "left-pad": "1.3.0",\n')
    done = run_checks(repo, "dep-lock")
    assert done.returncode == 1 and broken(done, "R-LOCK") == ["pnpm-lock.yaml"], done.stdout + done.stderr
    assert "isn't in step with the package.json files" in done.stdout
    repo = copy_of(installed("full-high"), tmp_path, "ignored")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / ".gitignore").write_text((repo / ".gitignore").read_text() + "/uv.lock\n")
    done = run_checks(repo, "dep-lock")
    assert done.returncode == 1 and broken(done, "R-LOCK") == ["uv.lock"], done.stdout + done.stderr
    assert "git ignores it, so it is never committed" in done.stdout


# --- a package new to the world ------------------------------------------------------------------------------------


def adding(tmp_path: Path, rendered, *names: str):
    """A repo on a branch that adds these packages to both sides, and its new_packages module."""
    repo = copy_of(rendered("min-low"), tmp_path)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args: str) -> None:
        cmd = ["git", "-c", "user.name=a", "-c", "user.email=a@example.test", *args]
        subprocess.run(cmd, cwd=repo, env=clean, check=True, capture_output=True)

    git("init", "-qb", "main")
    git("add", "-A")
    git("commit", "-qm", "base")
    git("switch", "-qc", "work")
    project = repo / "pyproject.toml"
    listed = "".join(f'    "{name}==1.0.0",\n' for name in names)
    project.write_text(project.read_text().replace("dependencies = [\n", f"dependencies = [\n{listed}", 1))
    page = json.loads((repo / "frontend/package.json").read_text())
    page["dependencies"] |= {name: "1.0.0" for name in names}
    (repo / "frontend/package.json").write_text(json.dumps(page, indent=2) + "\n")
    return repo, load_from(repo, "tools/checks/new_packages.py")


def test_a_package_first_released_lately_is_refused(tmp_path, rendered):
    repo, tool = adding(tmp_path, rendered, "brand-new", "long-known", "nobody-has-it")
    first = {"brand-new": TODAY - datetime.timedelta(days=tool.DAYS - 1), "nobody-has-it": None}
    asked: list[tuple[str, str]] = []

    def ask(path: str, name: str) -> datetime.date | None:
        asked.append((path, name))
        return first.get(name, TODAY - datetime.timedelta(days=tool.DAYS))

    found = tool.problems(repo, TODAY, ask)
    assert [(v.rule, v.path, v.what.split("`")[1]) for v in found] == [
        ("R-COOLDOWN", path, name)
        for path in ("frontend/package.json", "pyproject.toml")
        for name in ("brand-new", "nobody-has-it")
    ]
    assert "under 90 days ago" in found[0].what and "no such package" in found[1].what
    assert len(asked) == 6  # only what the branch adds: none of the packages main already had
    write_exceptions(repo, *(exception("R-COOLDOWN", name, LATER) for name in first))
    assert tool.problems(repo, TODAY, ask) == []


def test_nothing_is_asked_when_no_package_is_added(tmp_path, rendered):
    repo, tool = adding(tmp_path, rendered)

    def ask(path: str, name: str) -> datetime.date:
        raise AssertionError(f"asked about {name}")

    assert tool.problems(repo, TODAY, ask) == []


def test_a_registry_that_doesnt_answer_is_no_pass(tmp_path, rendered, monkeypatch):
    repo, tool = adding(tmp_path, rendered, "brand-new")

    def refused(url: str, timeout: int):
        raise OSError("no route")

    monkeypatch.setattr(tool.urllib.request, "urlopen", refused)
    with pytest.raises(tool.RegistryError, match="pypi.org|registry.npmjs.org"):
        tool.problems(repo, TODAY)
