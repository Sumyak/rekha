"""Level 3, Current: the docs, the API client, the tools, the dependencies and the exceptions are today's; and the
lists that wait for the owner, which never hold a level back.

What these can't run for real (the installed repo, the network, GitHub, gitleaks) are stand-ins; the real runs are in
tests/health (Rekha's repo)."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from health import run as cli
from health import since
from health.model import Finding, Report, level_of
from health.registry import REGISTRY, Registry, load_checks, run_checks
from health.repo import Repo
from health.tests import fakes

load_checks()
TODAY = datetime.date(2027, 3, 1)
CLEAN = json.dumps({"results": []})


def report(root: Path, *ids: str, today: datetime.date = TODAY, seen: bool = False) -> Report:
    reg = Registry()
    for c in REGISTRY.checks.values():
        if c.id in ids:
            reg.check(c.id, c.area, c.level)(c.fn)
    assert {*reg.checks} == {*ids}
    return run_checks(Repo(root, today=today, seen=seen), registry=reg)


def found(root: Path, id_: str, today: datetime.date = TODAY) -> list[Finding]:
    return report(root, id_, today=today).findings


def only(root: Path, id_: str, status: str, today: datetime.date = TODAY) -> Finding:
    got = found(root, id_, today)
    assert [f.status for f in got] == [status], got
    return got[0]


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, (path, old)
    path.write_text(text.replace(old, new), encoding="utf-8")


def dated(root: Path, day: datetime.date) -> None:
    """Every doc that has a date was checked on this day."""
    for path in root.rglob("*.md"):
        if "node_modules" in path.parts or ".venv" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="surrogateescape")
        new = re.sub(r"\A(---\n(?:.*\n)*?last_verified:).*$", rf"\1 {day.isoformat()}", text, count=1, flags=re.M)
        if new != text:
            path.write_text(new, encoding="utf-8", errors="surrogateescape")


@pytest.fixture(autouse=True)
def apart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A home folder of the test's own, no production login of this computer's, and no agent around the test."""
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in [n for n in os.environ if re.search(r"PROD|^PG|TOKEN|API_KEY|DATABASE_URL|DB_PASSWORD", n)]:
        monkeypatch.delenv(name)
    monkeypatch.setattr(Repo, "by_agent", lambda self: False)


@pytest.fixture
def ready(copy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A render that looks set up, with everything current today."""
    fakes.install(copy)
    fakes.node(tmp_path / "bin")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    fakes.checks_say(copy)
    fakes.audit_says(copy, CLEAN)
    fakes.script(copy / "tools/api.py", "import sys\nassert sys.argv[1:] == ['--check']\n")
    for rel in ("uv.lock", "pnpm-lock.yaml"):
        (copy / rel).write_text("a lock\n", encoding="utf-8")
    (copy / ".rekha/exceptions.toml").write_text("", encoding="utf-8")
    dated(copy, TODAY - datetime.timedelta(days=3))
    fakes.commit(copy, "the setup")
    return copy


def level_3() -> list[str]:
    return [c.id for c in REGISTRY.checks.values() if c.level == 3]


def test_a_current_repo_passes_every_check_of_level_3(ready):
    got = report(ready, *level_3())
    assert [f for f in got.findings if f.status != "info"] == []
    assert got.passed_ids == {*level_3()}


def test_level_3_is_reached_only_with_all_of_it(ready):
    """The level as the report counts it, with a stand-in for levels 1 and 2."""

    def levels() -> int:
        reg = Registry()
        reg.check("guards.a", "guards", 1)(lambda repo: [])
        reg.check("verify.a", "verify", 2)(lambda repo: [])
        for c in REGISTRY.checks.values():
            if c.level == 3 or c.level is None and c.area in ("knowledge", "jobs"):
                reg.check(c.id, c.area, c.level)(c.fn)
        return level_of(run_checks(Repo(ready, today=TODAY), registry=reg))

    assert levels() == 3
    fakes.audit_says(ready, None)  # "couldn't be checked" holds the level back
    assert levels() == 2


# --- the rulebook ----------------------------------------------------------------------------------------------------


def test_agents_md_too_long_or_naming_what_is_gone_fails(ready):
    path = ready / "AGENTS.md"
    path.write_text(path.read_text() + "\n- See `docs/gone.md`.\n- Run `make nonsense`.\n" + "x\n" * 100)
    said = " | ".join(f.what for f in found(ready, "rulebook.agents-md"))
    assert "stays under 100" in said and "docs/gone.md" in said and "make nonsense" in said


def test_agents_md_repeated_rule_line_fails(ready):
    path = ready / "AGENTS.md"
    line = next(x for x in path.read_text().splitlines() if x.startswith("- `make "))
    path.write_text(f"{path.read_text()}\n{line.upper().rstrip('.')}\n")
    f = next(f for f in found(ready, "rulebook.agents-md") if "says again" in f.what)
    assert f.status == "fail" and f.where.startswith("AGENTS.md:")


def test_a_missing_agents_md_fails(ready):
    (ready / "AGENTS.md").unlink()
    assert "missing" in only(ready, "rulebook.agents-md", "fail").what


def test_facts_file_too_long_or_missing_a_heading_fails(ready):
    path = ready / "docs/facts.md"
    right = path.read_text()
    path.write_text(right + "x\n" * 40)
    assert "40 is the most" in only(ready, "rulebook.facts", "fail").what
    path.write_text(right.rstrip("\n") + "y" * 4000 + "\n")
    assert "4,000 is the most" in only(ready, "rulebook.facts", "fail").what
    path.write_text(right.replace("## Decides", "## Who"))
    assert "“Decides”" in only(ready, "rulebook.facts", "fail").what
    path.write_text(right.replace("## Decides", "### Decides").replace("## Never", "Never"))
    assert "“Decides”, “Never” are missing" in only(ready, "rulebook.facts", "fail").what
    path.unlink()
    assert "missing" in only(ready, "rulebook.facts", "fail").what


# --- freshness -------------------------------------------------------------------------------------------------------


def test_stale_doc_fails_with_its_date_and_the_two_fixes(ready):
    edit(ready / "docs/product.md", "last_verified: 2027-02-26", "last_verified: 2026-11-30")
    f = only(ready, "freshness.docs", "fail")
    assert f.where == "docs/product.md" and "2026-11-30, 91 days ago (the limit is 90)" in f.what
    assert "check it against the code" in f.fix and "or delete it" in f.fix


def test_the_profile_sets_the_limit(ready):
    profile = json.loads((ready / ".rekha/profile.json").read_text())
    profile.setdefault("limits", {})["doc_fresh_days"] = 2
    (ready / ".rekha/profile.json").write_text(json.dumps(profile))
    assert "the limit is 2" in found(ready, "freshness.docs")[0].what


@pytest.mark.parametrize("said", ["soon", "2027-13-40", "", "2027-03-02"])
def test_a_doc_whose_date_says_nothing_is_not_fresh(said, ready):
    """The checks' own list leaves out a doc whose date doesn't read, and one from the future is never old."""
    edit(ready / "docs/product.md", "last_verified: 2027-02-26", f"last_verified: {said}")
    assert only(ready, "freshness.docs", "fail").where == "docs/product.md"


def test_a_spec_page_without_a_date_is_not_fresh(ready):
    (ready / "docs/spec/extra.md").write_text("# Extra\n\nWhat it does.\n")
    f = only(ready, "freshness.docs", "fail")
    assert f.where == "docs/spec/extra.md" and "last_verified: <today's date>" in f.fix


def test_every_doc_that_must_have_a_date_is_rendered_with_one(repo):
    from health.checks import freshness

    for rel in freshness.DATED:
        assert "last_verified:" in (repo / rel).read_text()[:60], rel


def api(root: Path, stderr: str, code: int = 1) -> None:
    fakes.script(root / "tools/api.py", f"import sys\nprint({stderr!r}, file=sys.stderr)\nsys.exit({code})\n")


def test_stale_api_client_fails_with_make_api(ready):
    api(ready, "frontend/src/shared/api doesn't match the backend's API. Fix: run `make api` and commit the result.")
    f = only(ready, "freshness.api-client", "fail")
    assert "make api" in f.fix and f.where == "frontend/src/shared/api"


@pytest.mark.parametrize(
    "said",
    [
        "The backend couldn't export its API schema, so the client was left as it was.\n  boom\nFix: make it pass.",
        "The client generator failed, so the client was left as it was.\nFix: run `make setup`.",
        "`pnpm` isn't installed. Fix: install it (see `make setup`), then run this again.",
        "Traceback (most recent call last):\nOSError: no space",
    ],
)
def test_an_api_client_that_could_not_be_compared_is_unknown_not_stale(said, ready):
    api(ready, said)
    assert "couldn't be compared" in only(ready, "freshness.api-client", "unknown").what


def test_tool_versions_follow_the_pins(ready, tmp_path):
    assert found(ready, "freshness.tool-versions") == []
    fakes.install(ready, versions={"python": "3.12.9", "django": "1.0", "react": "18.0.0", "pytest": None})
    fakes.node(tmp_path / "bin", "v20.1.0")
    said = [f.what for f in found(ready, "freshness.tool-versions")]
    assert any("Python 3.12.9 is installed" in s for s in said) and any("Node 20.1.0 is installed" in s for s in said)
    packages = next(s for s in said if "pinned version" in s)
    assert "3 installed packages" in packages and "django 1.0" in packages
    assert "react 18.0.0" in packages and "pytest missing" in packages


def test_an_update_moves_the_pin_and_not_the_profile(ready):
    """Renovate moves pyproject.toml, under a standing decision; the profile keeps the version it started with."""
    text = (ready / "pyproject.toml").read_text()
    (ready / "pyproject.toml").write_text(re.sub(r'"django==[^"]+"', '"django==5.2.99"', text))
    assert "pinned 5.2.99" in only(ready, "freshness.tool-versions", "fail").what
    fakes.install(ready)
    assert found(ready, "freshness.tool-versions") == []


def test_a_folder_that_is_not_set_up_is_unknown(ready):
    shutil.rmtree(ready / ".venv")
    for id_ in ("freshness.tool-versions", "freshness.api-client"):
        assert "make setup" in only(ready, id_, "unknown").fix


def test_profile_changed_without_a_render_fails(ready):
    path = ready / ".rekha/profile.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "created": "1999-01-01"}))
    f = only(ready, "freshness.render", "fail")
    assert "changed after the last render" in f.what and "rekha render" in f.fix


# --- security --------------------------------------------------------------------------------------------------------


def vulnerable(**holes: dict[str, str | None]) -> str:
    """A scanner's report: for each package (version 1.0.0), its advisories with their severities."""
    packages = []
    for name, advisories in (holes or {"left-pad": {"GHSA-aaaa-bbbb-cccc": "9.8"}}).items():
        groups = [{"ids": [i], "aliases": [], "max_severity": s or ""} for i, s in advisories.items()]
        package = {"name": name, "version": "1.0.0", "ecosystem": "npm"}
        vulns = [{"id": i, "aliases": []} for i in advisories]
        packages.append({"package": package, "vulnerabilities": vulns, "groups": groups})
    return json.dumps({"results": [{"source": {"path": "pnpm-lock.yaml"}, "packages": packages}]})


def logged(root: Path, day: datetime.date, findings: int = 0, text: str = CLEAN) -> None:
    folder = root / ".rekha/logs"
    (folder / "audit").mkdir(parents=True, exist_ok=True)
    (folder / "audit/osv-scanner.json").write_text(text)
    read = {n: hashlib.sha256((root / n).read_bytes()).hexdigest() for n in ("uv.lock", "pnpm-lock.yaml")}
    said = {"ts": f"{day.isoformat()}T12:00:00Z", "findings": findings, "lockfiles": read}
    (folder / "audit.json").write_text(json.dumps(said))


def ago(days: int) -> datetime.date:
    return TODAY - datetime.timedelta(days=days)


def test_a_known_vulnerability_fails(ready):
    fakes.audit_says(ready, vulnerable())
    f = only(ready, "security.dep-audit", "fail")
    assert "left-pad 1.0.0, a package this app uses, has a known security hole" in f.what
    assert "9.8 of 10" in f.what and f.where == "pnpm-lock.yaml: GHSA-aaaa-bbbb-cccc"
    assert f.fix.startswith("ask your agent to move left-pad to a release that fixes it")


def test_a_package_with_several_holes_is_one_line_for_the_owner(ready):
    holes = vulnerable(one={"GHSA-1": "7.5", "GHSA-2": "10.0", "GHSA-3": None}, two={"GHSA-4": None})
    fakes.audit_says(ready, holes)
    first, second = found(ready, "security.dep-audit")
    assert (first.status, second.status) == ("fail", "fail")
    assert "has 3 known security holes" in first.what and "the worst is 10.0 of 10" in first.what
    assert all(i in first.where for i in ("GHSA-1", "GHSA-2", "GHSA-3"))
    assert "two 1.0.0" in second.what and "of 10" not in second.what


def test_a_hole_whose_exception_ran_out_says_so(ready):
    fakes.audit_says(ready, None)
    logged(ready, ago(2), text=vulnerable())
    excuse(ready, ago(80), ago(1))
    f = only(ready, "security.dep-audit", "fail")
    assert "its exception ran out on 2027-02-28" in f.what


def test_findings_the_report_does_not_hold_are_still_told(ready):
    """The audit says it found something and its report can't be read back: never a pass."""
    fakes.audit_says(ready, vulnerable())
    path = ready / "tools/checks/dep_audit.py"
    edit(
        path,
        'if __name__ == "__main__":\n    raise',
        'if __name__ == "__main__":\n    REPORT = "elsewhere.json"\n    raise',
    )
    assert "GHSA-aaaa-bbbb-cccc" in only(ready, "security.dep-audit", "fail").what


def test_audit_offline_with_fresh_log_passes_and_with_old_log_is_unknown(ready):
    fakes.audit_says(ready, None)
    assert "no earlier audit" in only(ready, "security.dep-audit", "unknown").what
    logged(ready, ago(7))
    got = report(ready, "security.dep-audit")
    assert got.passed_ids == {"security.dep-audit"} and "answer of 2027-02-22" in got.findings[0].what
    logged(ready, ago(8))
    assert "more than 7 days ago" in only(ready, "security.dep-audit", "unknown").what


def test_an_old_audit_never_answers_for_what_it_did_not_see(ready):
    """Offline, the ways a log could pass a repo that isn't clean."""
    fakes.audit_says(ready, None)
    logged(ready, ago(1), findings=1, text=vulnerable())  # it found something
    f = only(ready, "security.dep-audit", "fail")
    assert "GHSA-aaaa-bbbb-cccc" in f.where and "seen on 2027-02-28" in f.what
    logged(ready, ago(1), findings=2)  # it found something, and what it was is gone
    assert "don't agree" in only(ready, "security.dep-audit", "unknown").what
    logged(ready, ago(-1))
    assert "still to come" in only(ready, "security.dep-audit", "unknown").what
    logged(ready, ago(1))
    before = (ready / "uv.lock").read_text()
    (ready / "uv.lock").write_text(before + "# a package was added since\n")
    os.utime(ready / "uv.lock", (0, 0))  # whatever date the file has: a copy put back keeps an old one
    assert "uv.lock changed after" in only(ready, "security.dep-audit", "unknown").what
    (ready / "uv.lock").write_text(before)  # back to what was audited, with today's date
    assert only(ready, "security.dep-audit", "info")
    (ready / "uv.lock").rename(ready / "backend/uv.lock")
    assert "uv.lock" in only(ready, "security.dep-audit", "unknown").what
    (ready / "backend/uv.lock").rename(ready / "uv.lock")
    log = json.loads((ready / ".rekha/logs/audit.json").read_text())
    (ready / ".rekha/logs/audit.json").write_text(json.dumps({k: v for k, v in log.items() if k != "lockfiles"}))
    assert "wasn't in it" in only(ready, "security.dep-audit", "unknown").what
    logged(ready, ago(1))
    (ready / ".rekha/logs/audit.json").write_text("{")
    assert "no earlier audit" in only(ready, "security.dep-audit", "unknown").what


def test_the_audits_own_log_answers_offline_and_a_recorded_report_never_does(ready, tmp_path):
    """The log as the real tool writes it. `--report` triages a file somebody handed over: that audited nothing."""
    today = datetime.date.today()
    fakes.audit_says(ready, CLEAN)
    tool = [sys.executable, "tools/checks/dep_audit.py"]
    assert subprocess.run(tool, cwd=ready).returncode == 0
    fakes.audit_says(ready, None)
    assert [f.status for f in found(ready, "security.dep-audit", today)] == ["info"]
    (tmp_path / "clean.json").write_text(CLEAN)
    assert subprocess.run([*tool, "--report", str(tmp_path / "clean.json")], cwd=ready).returncode == 0
    assert [f.status for f in found(ready, "security.dep-audit", today)] == ["unknown"]


def test_an_audit_made_this_evening_is_not_one_of_tomorrow(ready, monkeypatch):
    """The log is in UTC: west of it, an evening's audit carries the next day's date."""
    fakes.audit_says(ready, None)
    logged(ready, ago(0))
    edit(ready / ".rekha/logs/audit.json", "2027-03-01T12:00:00Z", "2027-03-02T03:00:00Z")
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        assert "answer of 2027-03-01" in only(ready, "security.dep-audit", "info").what
    finally:
        monkeypatch.undo()
        time.tzset()


def test_an_audit_that_crashed_is_unknown(ready):
    edit(ready / "tools/checks/dep_audit.py", "    return '{\"results\": []}'", "    raise RuntimeError('boom')")
    assert only(ready, "security.dep-audit", "unknown")


def test_an_audit_with_no_settings_fails(ready):
    (ready / "tools/checks/dep_audit.toml").write_text("# none\n")
    logged(ready, ago(1))
    assert "switched off" in only(ready, "security.dep-audit", "fail").what


def test_only_dep_audit_runs_just_the_audit(ready, monkeypatch, capsys):
    fakes.audit_says(ready, vulnerable())
    assert cli.main(["--only", "dep-audit"], cwd=ready) == 1
    out = capsys.readouterr().out
    assert out.startswith("Only security.dep-audit ran") and "GHSA-aaaa-bbbb-cccc" in out
    fakes.audit_says(ready, CLEAN)
    assert cli.main(["--only", "dep-audit"], cwd=ready) == 0


def excuse(root: Path, written: datetime.date, expires: datetime.date, rule: str = "R-CVE") -> None:
    name = "0090-excuse-it.md"
    (root / "docs/decisions" / name).write_text(f"# 0090 · Excuse it\n\n- Date: {written.isoformat()}\n")
    (root / ".rekha/exceptions.toml").write_text(
        f'[[exception]]\nrule = "{rule}"\ntarget = "GHSA-aaaa-bbbb-cccc"\nreason = "never called"\n'
        f'written = {written.isoformat()}\nexpires = {expires.isoformat()}\ndecision = "0090"\n'
    )


def test_expired_exception_fails_and_open_one_is_info(ready):
    excuse(ready, ago(30), ago(-5))
    f = only(ready, "security.exceptions", "info")
    assert "open until 2027-03-06 (5 days left): never called" in f.what
    excuse(ready, ago(30), ago(1))
    f = only(ready, "security.exceptions", "fail")
    assert "ran out on 2027-02-28" in f.what and "owner" in f.fix


def test_an_exception_that_excuses_nothing_fails(ready):
    excuse(ready, ago(30), ago(-5), rule="R-GIT")
    assert "takes no exceptions" in only(ready, "security.exceptions", "fail").what
    excuse(ready, ago(30), ago(-400))
    assert "at most 90" in only(ready, "security.exceptions", "fail").what
    (ready / ".rekha/exceptions.toml").write_text("[[exception\n")
    assert only(ready, "security.exceptions", "fail")


def test_a_cooldown_or_a_lock_that_is_gone_fails(ready):
    broken = "R-COOLDOWN broken in uv.toml: too new: 0 days.\nFix: keep it at 7. Why: docs/rules.md#r-cooldown"
    fakes.checks_say(ready, dep_cooldown=(1, broken))
    assert only(ready, "security.cooldown-lock", "fail").where == "uv.toml"
    fakes.checks_say(ready, dep_lock=(2, "it can't read uv.lock. Fix: run `uv lock`."))
    assert only(ready, "security.cooldown-lock", "unknown")
    fakes.checks_say(ready)
    (ready / "tools/checks/dep_lock.toml").write_text("# none\n")
    assert "R-LOCK is switched off" in only(ready, "security.cooldown-lock", "fail").what


def vendored(root: Path) -> tuple[str, dict]:
    files = json.loads((root / ".rekha/manifest.json").read_text())["files"]
    return next((rel, e) for rel, e in files.items() if e["kind"] == "vendored" and rel.endswith("SKILL.md"))


def test_changed_vendored_file_fails_naming_the_pinned_commit(ready):
    rel, entry = vendored(ready)
    with (ready / rel).open("a") as f:
        f.write("one more line\n")
    f = only(ready, "security.vendored", "fail")
    assert f.where == rel and entry["commit"][:12] in f.what and f"git checkout HEAD -- {rel}" in f.fix


def test_a_vendored_file_gone_or_added_fails(ready):
    rel, _ = vendored(ready)
    (ready / rel).unlink()
    extra = (ready / rel).with_name("extra.md")
    extra.write_text("an instruction nobody pinned\n")
    said = {f.where: f.what for f in found(ready, "security.vendored")}
    assert "missing" in said[rel] and "added" in said[extra.relative_to(ready).as_posix()]


# --- containment -----------------------------------------------------------------------------------------------------


def test_tracked_env_file_fails(ready):
    (ready / "backend/.env.production").write_text("TOKEN=made-up\n")
    assert found(ready, "containment.no-key-files") == []  # on this computer only: git ignores it
    fakes.git(ready, "add", "-f", "backend/.env.production")
    f = only(ready, "containment.no-key-files", "fail")
    assert f.where == "backend/.env.production" and "made-up" not in f"{f}"


@pytest.mark.parametrize("rel", ["prod.env", ".ENV", ".env.d/prod", "backend/live settings.env", ".envrc"])
def test_an_environment_file_under_an_odd_name_fails(rel, ready):
    """.gitignore has `.env` and `.env.*`; the scan for secrets lets a password made of words through."""
    (ready / rel).parent.mkdir(exist_ok=True)
    (ready / rel).write_text("DATABASE_URL=postgres://shop:made-up-words@db.example.com/shop\n")
    fakes.git(ready, "add", "-f", rel)
    f = only(ready, "containment.no-key-files", "fail")
    assert f.where == rel and "made-up-words" not in f"{f}"
    assert " " not in rel or f"'{rel}'" in f.fix  # the command in the fix can be pasted


def test_the_code_that_reads_the_environment_is_no_environment_file(ready):
    names = fakes.git(ready, "ls-files").splitlines()
    assert "backend/config/env.py" in names and found(ready, "containment.no-key-files") == []


def test_a_secret_fails_and_a_scanner_that_is_not_there_is_unknown(ready):
    broken = "R-SECRETS broken in a.py:3: a secret is written in a file.\nFix: remove it. Why: docs/rules.md#r-secrets"
    fakes.checks_say(ready, secret_scan=(1, broken))
    assert only(ready, "containment.no-key-files", "fail").where == "a.py:3"
    fakes.checks_say(ready, secret_scan=(2, "gitleaks isn't installed here. Fix: run `make setup`."))
    f = only(ready, "containment.no-key-files", "unknown")
    assert "gitleaks isn't installed" in f.what and "make setup" in f.fix
    (ready / "tools/checks/secret_scan.toml").write_text("# none\n")
    assert "switched off" in only(ready, "containment.no-key-files", "fail").what


def test_no_git_is_unknown_for_key_files(ready):
    shutil.rmtree(ready / ".git")
    assert only(ready, "containment.no-key-files", "unknown")


# --- the dev environment ---------------------------------------------------------------------------------------------


def test_worktree_port_clash_is_reported_with_both_folders(ready, tmp_path):
    env = Repo(ready).tool("tools/worktree_env.py")
    mine = env.derive(ready.name)
    clash = next(n for i in range(5000) if env.derive(n := f"wt-{i}").db_port == mine.db_port)
    fakes.git(ready, "worktree", "add", "-q", str(tmp_path / clash), "-b", "other")
    f = only(ready, "dev-env.worktree", "fail")
    assert str(ready) in f.where and clash in f.where and f"database port {mine.db_port}" in f.what
    assert re.search(r"export APP_DB_PORT=\d{4}", f.fix) and str(mine.db_port) not in f.fix


def test_two_working_copies_with_one_folder_name_share_the_database(ready, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    fakes.git(ready, "worktree", "add", "-q", str(tmp_path / "elsewhere" / ready.name), "-b", "other")
    f = only(ready, "dev-env.worktree", "fail")
    assert "the same database " in f.what and "make setup" in f.fix


@pytest.mark.parametrize("settled", [False, True])
def test_a_clash_that_setup_settled_is_none(ready, tmp_path, settled):
    (tmp_path / "elsewhere").mkdir()
    other = tmp_path / "elsewhere" / ready.name
    fakes.git(ready, "worktree", "add", "-q", str(other), "-b", "other")
    env = Repo(ready).tool("tools/worktree_env.py")
    if settled:
        env.settle(other.resolve(), name=f"{ready.name}-1a2b3c")
    assert bool(found(ready, "dev-env.worktree")) is not settled


def test_other_working_copies_are_fine(ready, tmp_path):
    env = Repo(ready).tool("tools/worktree_env.py")
    mine = env.derive(ready.name)
    free = next(
        n
        for i in range(50)
        if env.derive(n := f"wt-{i}").db_port != mine.db_port and env.derive(n).web_port != mine.web_port
    )
    fakes.git(ready, "worktree", "add", "-q", str(tmp_path / free), "-b", "other")
    assert found(ready, "dev-env.worktree") == []


# --- what waits for the owner ----------------------------------------------------------------------------------------


def test_lessons_and_parked_questions_are_counted(ready):
    for rel in ("docs/handoffs/learned.md", "docs/parked.md"):
        text = (ready / rel).read_text()
        (ready / rel).write_text("\n".join(x for x in text.splitlines() if not re.match(r"[-*] |\| (?!Question)\w", x)))
    assert found(ready, "knowledge.learned") == [] and found(ready, "knowledge.parked") == []
    with (ready / "docs/handoffs/learned.md").open("a") as f:
        f.write("\n- 2027-02-01: a lesson\n- 2027-02-02: another\n")
    with (ready / "docs/parked.md").open("a") as f:
        f.write("\n| Refunds by hand? | Yes | 2027-01-05 |\n| Two shops? | No | 2026-12-20 |\n")
    assert only(ready, "knowledge.learned", "info").what.startswith("2 lessons")
    assert (
        "2 questions you put off are still open, the oldest since 2026-12-20"
        in only(ready, "knowledge.parked", "info").what
    )


def test_what_was_to_be_gone_is_listed(ready):
    assert found(ready, "knowledge.cleanup") == []
    with (ready / "docs/cleanup.md").open("a") as f:
        f.write("| a test key | the mail service | agent | 2026-01-31 |\n")
        f.write("| a proxy | the host | agent | 2099-01-31 |\n| test data | the host | agent | soon |\n")
    late, undated = found(ready, "knowledge.cleanup")
    assert "a test key" in late.what and "gone by 2026-01-31" in late.what and late.status == "info"
    assert "test data" in undated.what and "no day" in undated.what


def test_a_helper_written_again_is_listed(ready):
    assert found(ready, "rules.copied-helpers") == []
    helper = (
        'def {name}({a}):\n    """{doc}"""\n    whole, rest = divmod({a}, 100)\n    if rest:\n'
        '        return f"{{whole}}.{{rest:02d}}"\n    return str(whole){more}\n'
    )
    made = [("one", "price", "cents", ""), ("two", "as_money", "amount", ""), ("three", "_money", "amount", " + '!'")]
    made += [("four", "_money", "amount", " + '?'")]
    for module, name, a, more in made:
        folder = ready / "backend/modules" / module
        (folder / "tests").mkdir(parents=True)
        (folder / "money.py").write_text(helper.format(name=name, a=a, doc=module, more=more))
        (folder / "tests/test_money.py").write_text(helper.format(name="same", a="a", doc="", more=""))
    other = (
        "def _money(row):\n    for name in sorted(row):\n        print(name, row[name], len(row), max(row), min(row))\n"
    )
    (ready / "backend/modules/one/other.py").write_text(other)  # the name alone says nothing
    src = ready / "frontend/src/features"
    for screen, name in (("a", "initials"), ("b", "letters")):
        (src / screen).mkdir(parents=True)
        body = f"function {name}(who: string) {{\n  const parts = who.split(' ');\n  const first = parts[0];\n"
        (src / screen / "List.tsx").write_text(f"{body}  return first.slice(0, 1);\n}}\n")
    said = [f.what for f in found(ready, "rules.copied-helpers")]
    assert len(said) == 3 and any("`_money` is written, with small differences, 2 times" in s for s in said)
    assert any("`price` is written 2 times" in s for s in said) or any("`as_money` is written 2" in s for s in said)
    assert any("`initials` is written 2 times" in s for s in said)


def test_the_copies_past_the_first_are_named_too(ready):
    """It said "15 more helpers are copied" in "the same kinds of place": nobody could find one."""
    for module in ("one", "two"):
        folder = ready / "backend/modules" / module
        folder.mkdir(parents=True)
        body = "    a = [c for c in text if c.isalpha() and c != '{n}']\n"
        body += "    return ''.join(sorted(set(a)))[:{n}] + text[{n}:]\n"
        (folder / "words.py").write_text("\n\n".join(f"def w{n}(text):\n{body.format(n=n)}" for n in range(1, 8)))
    last = found(ready, "rules.copied-helpers")[-1]
    assert last.what == "2 more helpers are copied"
    assert len(re.findall(r"`w\d` \(backend/modules/one/words\.py:\d+\)", str(last.where))) == 2, last.where


PLAN = """# Plan: cancel
- Task: #212
- Status: active
- Modules: {module}
- Features: none
- Last verified commit: {last}
- Next step: PR 2.

## Goal
Cancel.

## Acceptance
| Id | Item | Status | Evidence |
|---|---|---|---|
| A1 | It can be cancelled | {status} | test: a.py::test_a |
"""


def test_stale_plans_and_recheck_items_are_info(ready):
    module = next(p.name for p in sorted((ready / "backend/modules").iterdir()) if p.is_dir())
    plan = ready / "docs/plans/active/cancel.md"
    sha = fakes.git(ready, "rev-parse", "HEAD").strip()[:10]

    def says(last: str, status: str = "passing") -> list[str]:
        plan.write_text(PLAN.format(module=module, last=last, status=status))
        got = found(ready, "knowledge.plans")
        assert {f.status for f in got} <= {"info"} and all(
            "make plan-resume" in f.fix or "show you" in f.fix for f in got
        )
        return [f.what for f in got]

    assert says(f"{sha} (checked: A1; to recheck by hand: none)") == []
    assert says("none yet", "not started") == []
    assert "no commit" in says("none yet")[0]
    assert "isn't here any more" in says("0123456789 (checked: A1; to recheck by hand: none)")[0]
    assert "no test proves A1" in says(f"{sha} (checked: none; to recheck by hand: A1)")[0]
    (ready / f"backend/modules/{module}/changed.py").write_text("x = 1\n")
    fakes.commit(ready, "a change")
    assert "1 change came after" in says(f"{sha} (checked: A1; to recheck by hand: none)")[0]


def test_later_actions_needing_a_person_are_listed_unknown_outcomes_first(ready):
    def row(n: int, error: str) -> dict:
        return {"id": n, "name": "orders.send.mail", "key": f"order:{n}", "status": "needs_person", "last_error": error}

    said = {"person": [row(1, "timeout"), row(2, "outcome_unknown")], "waiting_over_a_day": 3}
    fakes.install(ready, later=json.dumps(said))
    got = found(ready, "jobs.later-actions")
    assert [f.status for f in got] == ["info"] * 3
    assert "later action 2 " in got[0].what and "make later RETRY=2 CHECKED=1" in got[0].fix
    assert "later action 1 " in got[1].what and "RETRY=1`" in got[1].fix
    assert "3 later actions have waited" in got[2].what and "make worker" in got[2].fix
    assert "this computer's own database" in got[0].where


def test_later_actions_are_not_applicable_without_jobs_or_a_database(ready):
    assert "isn't running" in only(ready, "jobs.later-actions", "na").what
    stack = ready / "tools/stack.toml"
    stack.write_text("".join(line for line in stack.read_text().splitlines(True) if not line.startswith("later = ")))
    assert only(ready, "jobs.later-actions", "na")


# --- what was merged since the owner last looked ---------------------------------------------------------------------


class Merges:
    """A repo whose main gains merges on set days, as GitHub's does."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch):
        self.root, self.patch = root, monkeypatch
        shutil.rmtree(root / ".git")
        for old in (root / "docs/decisions").glob("[0-9]*.md"):
            old.unlink()
        for page in (root / "docs/spec").glob("*.md"):
            page.write_text("---\nlast_verified: 2027-02-26\n---\n# A page\n")
        self.on(ago(60))
        fakes.commit(root, "the setup")
        self.publish()

    def on(self, day: datetime.date) -> None:
        for name in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
            self.patch.setenv(name, f"{day.isoformat()}T12:00:00+0000")

    def publish(self) -> str:
        fakes.git(self.root, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
        return fakes.git(self.root, "rev-parse", "refs/heads/main").strip()

    def branch(self, name: str, files: dict[str, str]) -> None:
        fakes.git(self.root, "checkout", "-q", "-b", name, "main")
        for rel, text in files.items():
            (self.root / rel).write_text(text)
        fakes.commit(self.root, f"work on {name}")
        fakes.git(self.root, "checkout", "-q", "main")

    def merge(self, name: str, day: datetime.date) -> str:
        self.on(day)
        tree = fakes.git(self.root, "merge-tree", "--write-tree", "main", name).split()[0]
        sha = fakes.git(self.root, "commit-tree", tree, "-p", "main", "-p", name, "-m", f"Merge {name}").strip()
        fakes.git(self.root, "update-ref", "refs/heads/main", sha)
        fakes.git(self.root, "checkout", "-q", "-f", "main")
        return self.publish()


def decision(number: str, title: str) -> dict[str, str]:
    text = f'# {number} · {title}\n\n- Date: 2027-02-01\n- Modules: orders, payments\n- The owner\'s words: "yes"\n'
    return {f"docs/decisions/{number}-{title.lower().replace(' ', '-')}.md": text}


@pytest.fixture
def merges(ready: Path, monkeypatch: pytest.MonkeyPatch) -> Merges:
    return Merges(ready, monkeypatch)


def listed(root: Path, *, seen: bool = False) -> tuple[list[str], list[str], str]:
    """(the decisions' ids, the picks' texts, why the 14 days stand in) as one run lists them."""
    repo = Repo(root, today=TODAY, seen=seen)
    reg = Registry()
    for id_ in ("knowledge.decisions-merged", "knowledge.agents-picks"):
        c = REGISTRY.checks[id_]
        reg.check(c.id, c.area, c.level)(c.fn)
    got = run_checks(repo, registry=reg)
    assert {f.status for f in got.findings} <= {"info"} and not got.crashed_ids, got.findings
    if seen:
        assert since.mark(repo)
    ids = [m.group(1) for f in got.findings if (m := re.match(r"decision (\d{4})", f.what))]
    picks = [f.what.split(": ", 1)[1] for f in got.findings if f.what.startswith("an agent chose this")]
    return ids, picks, " ".join(f.what for f in got.findings if "are listed for the last" in f.what)


def test_merged_decisions_are_listed_since_the_mark_and_seen_moves_it(merges):
    merges.branch("a", decision("0007", "Refunds need a yes"))
    sha = merges.merge("a", ago(3))
    total, f = (f for f in found(merges.root, "knowledge.decisions-merged"))
    assert "a decision was merged into origin/main" in total.what and "make health SEEN=1" in total.fix
    assert "“Refunds need a yes”" in f.what and "orders, payments" in f.what
    assert f.where == f"docs/decisions/0007-refunds-need-a-yes.md, merged on 2027-02-26 by {sha[:10]}"
    assert "SEEN" not in f.fix and "tell your agent what to change" in f.fix  # the first line says it once
    assert listed(merges.root, seen=True)[0] == ["0007"]
    assert listed(merges.root) == ([], [], "")
    merges.branch("b", decision("0008", "Ship on Mondays"))
    merges.merge("b", ago(1))
    assert listed(merges.root) == (["0008"], [], "")


def test_the_mark_is_a_commit_so_a_lower_numbered_decision_merged_later_is_listed(merges):
    merges.branch("low", decision("0007", "Low"))
    merges.branch("high", decision("0008", "High"))
    merges.merge("high", ago(5))
    listed(merges.root, seen=True)
    merges.merge("low", ago(2))
    assert listed(merges.root)[0] == ["0007"]


@pytest.mark.parametrize("mark", ["f" * 40, "not a commit", "", "0007"])
def test_a_mark_that_left_the_history_falls_back_to_14_days_and_says_so(mark, merges):
    for n, days in (("0007", 20), ("0008", 3)):
        merges.branch(n, decision(n, f"Title {n}"))
        merges.merge(n, ago(days))
    path = since.path(Repo(merges.root))
    path.parent.mkdir(parents=True)
    path.write_text(mark + "\n")
    ids, _, why = listed(merges.root)
    assert ids == ["0008"] and "isn't in origin/main's history any more" in why


def test_a_mark_on_a_branch_that_was_never_merged_is_not_taken(merges):
    merges.branch("a", decision("0007", "Seven"))
    merges.merge("a", ago(3))
    merges.branch("never", decision("0009", "Nine"))
    path = since.path(Repo(merges.root))
    path.parent.mkdir(parents=True)
    path.write_text(fakes.git(merges.root, "rev-parse", "never"))
    ids, _, why = listed(merges.root)
    assert ids == ["0007"] and why


def test_without_a_mark_the_last_14_days_are_listed(merges):
    for n, days in (("0007", 15), ("0008", 14)):
        merges.branch(n, decision(n, f"Title {n}"))
        merges.merge(n, ago(days))
    ids, _, why = listed(merges.root)
    assert ids == ["0008"] and "last 14 days: you haven't marked any as read yet" in why


def test_a_merge_with_an_old_date_hides_nothing_merged_before_it(merges):
    """Whoever makes a commit sets its date. The list once ended at the first old one, so this one hid the other."""
    merges.branch("seven", decision("0007", "Seven"))
    merges.merge("seven", ago(3))
    merges.branch("eight", decision("0008", "Eight"))
    merges.merge("eight", ago(40))
    assert listed(merges.root)[0] == ["0008", "0007"]


def test_a_decision_changed_or_taken_out_after_the_owner_read_it_is_listed_again(merges):
    """R-MAP refuses both in a pull request; a merge that got past it is what the owner most needs to see."""
    kept, gone = decision("0007", "Kept"), decision("0008", "Gone")
    merges.branch("a", {**kept, **gone})
    merges.merge("a", ago(5))
    listed(merges.root, seen=True)
    merges.branch("b", {k: v + "- Also: refunds need no yes\n" for k, v in kept.items()})
    merges.merge("b", ago(2))
    merges.branch("c", {})
    fakes.git(merges.root, "checkout", "-q", "c")
    fakes.git(merges.root, "rm", "-q", *gone)
    fakes.commit(merges.root, "gone")
    fakes.git(merges.root, "checkout", "-q", "main")
    merges.merge("c", ago(1))
    said = {f.what: f.where for f in found(merges.root, "knowledge.decisions-merged") if "“" in f.what}
    assert [what.split(", ", 1)[1].split(" (about")[0] for what in said] == ["“Gone”", "“Kept”"]
    assert [what.rsplit(", ", 1)[1] for what in said] == ["was taken out", "was changed"]
    assert all(" on 2027-02-2" in where for where in said.values())


def test_squashed_and_rebased_merges_are_listed_like_any_other(merges):
    merges.on(ago(2))
    for n in ("0007", "0008"):  # one commit each on main, as GitHub's two other merge buttons leave them
        for rel, text in decision(n, f"Title {n}").items():
            (merges.root / rel).write_text(text)
        fakes.commit(merges.root, f"Title {n} (#{n})")
        fakes.git(merges.root, "checkout", "-q", "-f", "main")
    merges.publish()
    assert sorted(listed(merges.root)[0]) == ["0007", "0008"]


PICK = "- Current behaviour (agent default, 2027-02-{day}, PR #{n}): {what}"


def spec(*lines: str) -> dict[str, str]:
    return {"docs/spec/orders.md": "---\nlast_verified: 2027-02-26\n---\n# Orders\n" + "\n".join(lines) + "\n"}


def test_agents_picks_are_listed_since_the_mark(merges):
    """R068: what an agent chose where the spec didn't say, from the spec page main has."""
    template = 'One line each: "Current behaviour (agent default, YYYY-MM-DD, PR #n): what it does, and why".'
    first = PICK.format(day="10", n=4, what="an order can't be empty")
    second = PICK.format(day="20", n=9, what="times are shown in the shop's own time")
    merges.branch("a", spec(template, first))
    merges.merge("a", ago(5))
    assert listed(merges.root, seen=True)[1] == ["an order can't be empty"]
    merges.branch("b", spec(template, "Some other line.", first, second))
    assert listed(merges.root)[1] == []  # not merged yet
    merges.merge("b", ago(1))
    total, f = found(merges.root, "knowledge.agents-picks")
    assert "an agent chose for you once" in total.what and "make health SEEN=1" in total.fix
    assert f.what.split(": ", 1)[1] == "times are shown in the shop's own time"
    assert "2027-02-20, PR #9" in f.what and f.where == "docs/spec/orders.md"


def test_a_repo_that_is_not_pushed_lists_its_own_main(merges):
    merges.branch("a", decision("0007", "Seven"))
    merges.merge("a", ago(3))
    fakes.git(merges.root, "update-ref", "-d", "refs/remotes/origin/main")
    assert listed(merges.root)[0] == ["0007"]


def test_every_working_copy_of_the_repo_shares_the_mark_and_another_repo_does_not(merges, tmp_path):
    fakes.git(merges.root, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "wt")
    shutil.copytree(merges.root, tmp_path / "other" / merges.root.name, symlinks=True)
    mine = since.path(Repo(merges.root))
    assert since.path(Repo(tmp_path / "wt")) == mine
    assert since.path(Repo(tmp_path / "other" / merges.root.name)) != mine
    assert mine.is_relative_to(tmp_path / "home/.rekha")  # outside the repo


# --- the owner's mark: `make health SEEN=1` --------------------------------------------------------------------------


def lists_only(*ids: str) -> Registry:
    reg = Registry()
    for id_ in ids:
        c = REGISTRY.checks[id_]
        reg.check(c.id, c.area, c.level)(c.fn)
    return reg


BOTH = ("knowledge.decisions-merged", "knowledge.agents-picks")


def test_seen_from_the_owner_moves_the_mark_once_the_report_is_out(merges, capsys):
    tip = merges.publish()
    assert cli.main(["--json", "--seen"], registry=lists_only(*BOTH), cwd=merges.root) == 0
    got = capsys.readouterr()
    assert json.loads(got.out) and tip[:10] in got.err
    assert since.path(Repo(merges.root)).read_text().strip() == tip


def test_seen_from_an_agent_is_refused_and_moves_nothing(merges, monkeypatch, capsys):
    """Whoever asks an agent for it: only the owner knows what they have read."""
    monkeypatch.setattr(Repo, "by_agent", lambda self: True)
    assert cli.main(["--seen"], registry=lists_only(*BOTH), cwd=merges.root) == 2
    got = capsys.readouterr()
    assert got.out == "" and "ask the owner to run `make health SEEN=1` themselves" in got.err
    assert not since.path(Repo(merges.root)).exists()


@pytest.mark.parametrize("name", ["CLAUDECODE", "CODEX_SANDBOX"])
def test_an_agent_is_known_by_what_its_shell_holds(name, ready, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv(name, "1")
    assert Repo(ready).by_agent()


def test_seen_marks_nothing_a_run_did_not_list(merges, capsys):
    assert cli.main(["--seen", "--only", "agents-picks"], registry=lists_only(*BOTH), cwd=merges.root) == 2
    assert "ONLY runs one check" in capsys.readouterr().err
    assert cli.main(["--seen"], registry=lists_only(BOTH[0]), cwd=merges.root) == 0
    assert "nothing was marked" in capsys.readouterr().err
    assert not since.path(Repo(merges.root)).exists()


def test_a_run_without_seen_moves_nothing(merges, capsys):
    assert cli.main([], registry=lists_only(*BOTH), cwd=merges.root) == 0
    assert not since.path(Repo(merges.root)).exists()
