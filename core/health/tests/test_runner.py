"""Health's runner: findings, levels, area scores, the order of findings, crashes, the root, and the output."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from health import run as cli
from health.model import AREAS, Finding, level_of
from health.registry import Registry, UsageError, run_checks
from health.repo import NotARepo, Repo, RepoFileError, find_root

HEALTH = Path(__file__).resolve().parents[1]


def finding(id_: str = "guards.x", status: str = "fail", level: int | None = 1, area: str = "guards") -> Finding:
    return Finding(id=id_, area=area, level=level, status=status, what=f"{id_} is off", where="a/b.py", fix="do c")  # type: ignore[arg-type]


def registry(*specs: tuple[str, str, int | None, list[str] | Exception]) -> Registry:
    """Checks from (id, area, level, statuses or an exception): each returns one finding per status."""
    reg = Registry()
    for id_, area, level, result in specs:

        def fn(repo: Repo, id_=id_, area=area, level=level, result=result) -> list[Finding]:
            if isinstance(result, Exception):
                raise result
            return [finding(id_, status, level, area) for status in result]

        reg.check(id_, area, level)(fn)
    return reg


def test_level_needs_the_levels_below(repo):
    def level(*statuses: list[str]) -> int:
        reg = registry(*[(f"guards.l{n}", "guards", n, s) for n, s in enumerate(statuses, 1)])
        return level_of(run_checks(Repo(repo), registry=reg))

    assert level(["fail"], [], []) == 0  # a level-1 fail with levels 2-3 clean
    assert level([], ["fail"], []) == 1
    assert level([], [], ["fail"]) == 2
    assert level([], [], []) == 3
    # a crash counts as a failure of its check's level
    reg = registry(
        ("guards.a", "guards", 1, []), ("verify.b", "verify", 2, RuntimeError("x")), ("rulebook.c", "rulebook", 3, [])
    )
    assert level_of(run_checks(Repo(repo), registry=reg)) == 1


def test_na_pending_and_info_do_not_lower_the_level(repo):
    reg = registry(
        ("guards.ok", "guards", 1, []),
        ("guards.server-side", "guards", 1, ["na"]),
        ("verify.ok", "verify", 2, []),
        ("rules.pending", "rules", 2, ["pending", "pending"]),
        ("rulebook.ok", "rulebook", 3, []),
        ("security.exceptions", "security", 3, ["info"]),
        ("knowledge.learned", "knowledge", None, ["info"]),
        ("jobs.later-actions", "jobs", None, ["na"]),
    )
    assert level_of(run_checks(Repo(repo), registry=reg)) == 3


def test_a_level_with_no_applicable_check_is_not_reached(repo):
    """Our addition: a level nothing checked is not claimed (while T2-T5 are unbuilt, or when every check of
    a level was not applicable), so an empty run never reads as level 3."""
    assert level_of(run_checks(Repo(repo), registry=Registry())) == 0
    reg = registry(("guards.ok", "guards", 1, []), ("rulebook.ok", "rulebook", 3, []))
    assert level_of(run_checks(Repo(repo), registry=reg)) == 1  # nothing at level 2
    reg = registry(("guards.server-side", "guards", 1, ["na"]), ("verify.ok", "verify", 2, []))
    assert level_of(run_checks(Repo(repo), registry=reg)) == 0  # level 1's only check was not applicable


def test_area_score_ignores_not_applicable(repo):
    from health.model import area_scores

    reg = registry(
        ("guards.a", "guards", 1, []),
        ("guards.b", "guards", 1, ["fail"]),
        ("guards.c", "guards", 1, ["na"]),
        ("guards.d", "guards", 1, ["info"]),
        ("verify.e", "verify", 2, RuntimeError("x")),
        ("dev-env.f", "dev-env", 3, ["na", "na"]),
    )
    scores = area_scores(run_checks(Repo(repo), registry=reg))
    assert scores == {"guards": (2, 3), "verify": (0, 1), "dev-env": (0, 0)}
    assert list(scores) == [a for a in AREAS if a in scores]  # in the areas' own order


def test_findings_are_sorted_worst_first(repo):
    reg = registry(
        ("knowledge.k", "knowledge", None, ["info"]),
        ("rulebook.r", "rulebook", 3, ["fail"]),
        ("rules.p", "rules", 2, ["pending"]),
        ("guards.n", "guards", 1, ["na"]),
        ("guards.i", "guards", 1, ["info"]),
        ("verify.v", "verify", 2, ["fail"]),
        ("guards.g", "guards", 1, ["fail"]),
        ("guards.first-info", "guards", 1, ["info"]),
    )
    order = [(f.id, f.status) for f in run_checks(Repo(repo), registry=reg).findings]
    assert order == [
        ("guards.g", "fail"),  # lowest level first
        ("verify.v", "fail"),
        ("rulebook.r", "fail"),
        ("rules.p", "pending"),  # fail before pending before info
        ("guards.i", "info"),  # within a group, the registration order stays (T3 registers ci-runs first)
        ("guards.first-info", "info"),
        ("knowledge.k", "info"),  # a finding with no level after the levelled ones
        ("guards.n", "na"),
    ]


def test_every_finding_has_what_where_and_fix():
    ok = {"id": "guards.x", "area": "guards", "level": 1, "status": "fail", "what": "w", "where": "p", "fix": "f"}
    Finding(**ok)
    for field in ("what", "where", "fix", "id"):
        for empty in ("", "   "):
            with pytest.raises(ValueError, match=field):
                Finding(**{**ok, field: empty})
    with pytest.raises(ValueError, match="status"):
        Finding(**{**ok, "status": "warn"})
    with pytest.raises(ValueError, match="level"):
        Finding(**{**ok, "level": 4})  # level 4 is not checked in v0
    with pytest.raises(ValueError, match="area"):
        Finding(**{**ok, "area": "speling"})
    with pytest.raises(ValueError, match="area"):
        Registry().check("x.y", "speling", 1)


def test_crashing_check_does_not_stop_the_run(repo, capsys):
    reg = registry(
        ("guards.a", "guards", 1, []),
        ("verify.boom", "verify", 2, ValueError("the log line has no level\nsecond line")),
        ("rulebook.c", "rulebook", 3, ["fail"]),
    )

    def not_a_list(repo: Repo) -> Any:
        return "oops"

    reg.check("rules.not-a-list", "rules", 2)(not_a_list)
    report = run_checks(Repo(repo), registry=reg)
    assert report.crashed_ids == {"verify.boom", "rules.not-a-list"}
    assert report.passed_ids == {"guards.a"}
    assert {f.id for f in report.findings} == {"verify.boom", "rules.not-a-list", "rulebook.c"}
    crash = next(f for f in report.findings if f.id == "verify.boom")
    assert crash.status == "fail" and crash.level == 2 and crash.area == "verify"
    assert crash.what == "check crashed: ValueError: second line"  # the exception's last line
    assert "make health ONLY=verify.boom" in crash.fix
    assert cli.main([], registry=reg, cwd=repo) == 2
    assert "check crashed: ValueError: second line" in capsys.readouterr().out


def test_a_file_the_repo_cannot_read_is_a_finding_not_a_crash(copy):
    (copy / ".rekha/manifest.json").unlink()
    reg = Registry()
    reg.check("guards.manifest", "guards", 1)(lambda repo: [] if repo.manifest else [])
    report = run_checks(Repo(copy), registry=reg)
    assert report.crashed_ids == set()
    [f] = report.findings
    assert (f.id, f.status, f.where) == ("guards.manifest", "fail", ".rekha/manifest.json")
    assert "rekha render" in f.fix or "git" in f.fix


def test_a_check_file_that_cannot_load_is_reported_and_the_rest_run(copy, capsys):
    """A broken file in tools/health/checks is one crash with its name; the checks that loaded still run."""
    checks = copy / "tools/health/checks"
    (checks / "zz_broken.py").write_text("def oops(:\n")
    (checks / "zz_fine.py").write_text(
        "from health.model import Finding\nfrom health.registry import check\n\n\n"
        "@check('knowledge.zz-fine', 'knowledge', None)\n"
        "def fine(repo):\n    return [Finding('knowledge.zz-fine', 'knowledge', None, 'info', 'ran', 'here', 'none')]\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", str(copy / "tools/health/run.py"), "--json"], cwd=copy, capture_output=True, text=True
    )
    assert done.returncode == 2, done.stderr
    data = json.loads(done.stdout)
    by_id = {f["id"]: f for f in data["findings"]}
    assert by_id["knowledge.zz-fine"]["what"] == "ran"
    broken = by_id["health.load-zz_broken"]
    assert broken["status"] == "fail" and "SyntaxError" in broken["what"]
    assert broken["where"] == "tools/health/checks/zz_broken.py"
    assert data["level"] == 0


def test_finds_root_from_subfolder_and_worktree(tmp_path):
    def git(*args: str, cwd: Path) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
        )

    main = tmp_path / "main"
    (main / ".rekha").mkdir(parents=True)
    (main / ".rekha/profile.json").write_text("{}\n")
    (main / "backend/modules/orders").mkdir(parents=True)
    (main / "backend/modules/orders/x.py").write_text("")
    git("init", "-q", "-b", "main", cwd=main)
    git("add", ".", cwd=main)
    git("commit", "-q", "-m", "init", cwd=main)
    git("worktree", "add", "-q", str(tmp_path / "beside"), "-b", "beside", cwd=main)
    git("worktree", "add", "-q", str(main / ".worktrees/inside"), "-b", "inside", cwd=main)

    assert find_root(main / "backend/modules/orders") == main
    assert find_root(main) == main
    assert find_root(tmp_path / "beside/backend/modules/orders") == tmp_path / "beside"
    # a worktree inside the main folder is its own root, not the main checkout's
    assert find_root(main / ".worktrees/inside/backend") == main / ".worktrees/inside"
    # a repo of its own inside a Rekha repo is not the Rekha repo
    other = main / "vendor/thing"
    other.mkdir(parents=True)
    git("init", "-q", cwd=other)
    with pytest.raises(NotARepo, match=r"\.rekha/profile\.json"):
        find_root(other)
    with pytest.raises(NotARepo):
        find_root(tmp_path)
    # the CLI from a subfolder of the worktree reads that worktree
    assert cli.main(["--json"], registry=Registry(), cwd=tmp_path / "beside/backend") == 0


def test_only_runs_one_check(repo):
    reg = registry(
        ("guards.a", "guards", 1, []),
        ("security.dep-audit", "security", 3, ["fail"]),
        ("rulebook.agents-md", "rulebook", 3, []),
    )
    assert [f.id for f in run_checks(Repo(repo), only="security.dep-audit", registry=reg).findings] == [
        "security.dep-audit"
    ]
    report = run_checks(Repo(repo), only="dep-audit", registry=reg)  # `make health ONLY=dep-audit` (SQ16)
    assert report.ran_ids == ["security.dep-audit"]
    assert run_checks(Repo(repo), only="guards.a", registry=reg).passed_ids == {"guards.a"}
    with pytest.raises(UsageError, match="no check named"):
        run_checks(Repo(repo), only="nope", registry=reg)
    reg.check("verify.dep-audit", "verify", 2)(lambda repo: [])
    with pytest.raises(UsageError, match="security.dep-audit.*verify.dep-audit"):
        run_checks(Repo(repo), only="dep-audit", registry=reg)  # a short name two checks share


def test_exit_codes(repo, capsys):
    clean = registry(("guards.a", "guards", 1, []), ("verify.b", "verify", 2, []), ("rulebook.c", "rulebook", 3, []))
    level_2 = registry(
        ("guards.a", "guards", 1, []), ("verify.b", "verify", 2, []), ("rulebook.c", "rulebook", 3, ["fail"])
    )
    crash = registry(("guards.a", "guards", 1, RuntimeError("x")), ("verify.b", "verify", 2, []))
    assert cli.main([], registry=clean, cwd=repo) == 0
    assert cli.main(["--min-level", "3"], registry=clean, cwd=repo) == 0
    assert cli.main([], registry=level_2, cwd=repo) == 0  # below level 3, but no minimum was asked for
    assert cli.main(["--min-level", "2"], registry=level_2, cwd=repo) == 0
    assert cli.main(["--min-level", "3"], registry=level_2, cwd=repo) == 1
    assert cli.main([], registry=crash, cwd=repo) == 2
    assert cli.main(["--min-level", "3"], registry=crash, cwd=repo) == 2  # a crash outranks a low level
    # one check alone gives no level: its own result is the exit code (the workflows' ONLY=dep-audit)
    assert cli.main(["--only", "rulebook.c"], registry=level_2, cwd=repo) == 1
    assert cli.main(["--only", "verify.b"], registry=level_2, cwd=repo) == 0
    assert cli.main(["--only", "verify.b", "--min-level", "3"], registry=level_2, cwd=repo) == 2  # no level to meet
    assert cli.main(["--only", "nope"], registry=clean, cwd=repo) == 2
    assert cli.main(["--min-level", "4"], registry=clean, cwd=repo) == 2  # level 4 is not checked in v0
    capsys.readouterr()


def test_options_reach_the_checks(repo, monkeypatch):
    """`--reuse-verify` (T4) and `--seen` (T5's mark) are the checks' to read; the runner only passes them on. The
    owner's mark is the owner's, so the test says no agent is around it."""
    monkeypatch.setattr(Repo, "by_agent", lambda self: False)
    seen: list[tuple[bool, bool]] = []
    reg = Registry()
    reg.check("verify.opts", "verify", 2)(lambda repo: seen.append((repo.reuse_verify, repo.seen)) or [])
    assert cli.main(["--reuse-verify", "--seen"], registry=reg, cwd=repo) == 0
    assert cli.main([], registry=reg, cwd=repo) == 0
    assert seen == [(True, True), (False, False)]


def test_json_matches_the_overview_shape(repo, capsys):
    reg = registry(
        ("guards.a", "guards", 1, []),
        ("guards.b", "guards", 1, ["na"]),
        ("verify.b", "verify", 2, []),
        ("rulebook.c", "rulebook", 3, ["fail", "info"]),
        ("knowledge.d", "knowledge", None, ["info"]),
    )
    assert cli.main(["--json"], registry=reg, cwd=repo) == 0
    data = json.loads(capsys.readouterr().out)
    assert list(data) == ["schema_version", "level", "areas", "findings"]
    assert data["schema_version"] == 1 and data["level"] == 2
    assert data["areas"] == {
        "guards": {"passed": 1, "applicable": 1},
        "verify": {"passed": 1, "applicable": 1},
        "rulebook": {"passed": 0, "applicable": 1},
        "knowledge": {"passed": 1, "applicable": 1},
    }
    assert [list(f) for f in data["findings"]] == [["id", "area", "level", "status", "what", "where", "fix"]] * 4
    assert data["findings"][0] == {
        "id": "rulebook.c",
        "area": "rulebook",
        "level": 3,
        "status": "fail",
        "what": "rulebook.c is off",
        "where": "a/b.py",
        "fix": "do c",
    }
    assert cli.main(["--json", "--only", "verify.b"], registry=reg, cwd=repo) == 0
    assert json.loads(capsys.readouterr().out)["level"] is None  # one check alone gives no level


def test_text_output_says_level_4_is_not_checked_in_v0(repo, capsys):
    reg = registry(
        ("guards.a", "guards", 1, []),
        ("guards.b", "guards", 1, ["na"]),
        ("verify.b", "verify", 2, []),
        ("rulebook.c", "rulebook", 3, ["fail"]),
        ("dev-env.d", "dev-env", 3, ["na"]),
        ("knowledge.e", "knowledge", None, ["info"]),
    )
    assert cli.main([], registry=reg, cwd=repo) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ["Level 2: Verified", "Level 4: not checked in v0"]
    assert "Guards 1/1" in lines and "Rulebook 0/1" in lines and "Dev environment: not applicable" in lines
    assert lines.index("Guards 1/1") < lines.index("Verify 1/1") < lines.index("Rulebook 0/1")
    fail = "rulebook.c is off — a/b.py. Fix: do c."
    info = "knowledge.e is off — a/b.py. Fix: do c."
    assert lines.index(fail) < lines.index(info)  # worst first
    assert "Failing" in lines and "For your information" in lines and "Not applicable" in lines

    assert cli.main([], registry=Registry(), cwd=repo) == 0
    out = capsys.readouterr().out
    assert out.startswith("Level 0: not guarded yet\nLevel 4: not checked in v0\n") and "No checks ran." in out
    assert cli.main(["--only", "verify.b"], registry=reg, cwd=repo) == 0
    out = capsys.readouterr().out
    assert out.startswith("Only verify.b ran, so no level is given.\nLevel 4: not checked in v0\n")


def test_outside_a_rekha_repo_says_so_with_the_fix(tmp_path, capsys):
    assert cli.main([], registry=Registry(), cwd=tmp_path) == 2
    err = capsys.readouterr().err
    assert ".rekha/profile.json" in err and "Fix:" in err


def test_the_repo_reads_its_files_when_asked_and_names_a_missing_one(repo, copy):
    r = Repo(repo)
    assert r.root == repo and r.profile["schema_version"] and "files" in r.manifest
    assert "R-CLOCK" in {e.id for e in r.rules}
    assert isinstance(r.exceptions, dict)
    done = r.run([sys.executable, "-c", "import os; print(os.getcwd())"], timeout=30)
    assert done.returncode == 0 and Path(done.stdout.strip()).resolve() == repo.resolve()
    assert r.run(["no-such-program-anywhere"], timeout=5).returncode == 127
    slow = r.run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=0.2)
    assert slow.timed_out and slow.returncode != 0
    (copy / "docs/rules.md").write_text("### R-CLOCK: x\n- Capability: nonsense here\n")
    with pytest.raises(RepoFileError) as caught:
        _ = Repo(copy).rules
    assert caught.value.where.startswith("docs/rules.md:")
    (copy / ".rekha/profile.json").write_text("{not json")
    with pytest.raises(RepoFileError, match="profile"):
        _ = Repo(copy).profile


def test_the_rendered_script_runs_on_its_own(repo):
    """tools/health/run.py in a rendered repo, with nothing of Rekha's on the path, from a subfolder."""
    done = subprocess.run(
        [sys.executable, "-I", str(repo / "tools/health/run.py"), "--json"],
        cwd=repo / "backend",
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert list(json.loads(done.stdout)) == ["schema_version", "level", "areas", "findings"]


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_health_imports_only_the_standard_library_and_repo_tools():
    """Health is plain Python: the standard library and its own package. A repo tool (tools/checks)
    is loaded from the repo it checks, by `Repo.tool`, never imported from Rekha."""
    allowed = set(sys.stdlib_module_names) | {"health"}
    code = [p for p in HEALTH.rglob("*.py") if "tests" not in p.relative_to(HEALTH).parts]
    assert code and {p.name for p in code} >= {"run.py", "model.py", "registry.py", "repo.py", "output.py"}
    for path in code:
        assert _imports(path) <= allowed, (path, _imports(path) - allowed)
    for path in (HEALTH / "tests").rglob("*.py"):  # tests add pytest; Rekha's renderer only through importlib
        assert _imports(path) <= allowed | {"pytest"}, (path, _imports(path) - allowed)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes everywhere")
def test_no_health_test_writes_into_the_shared_rendered_tree(repo):
    with pytest.raises(PermissionError):
        (repo / "AGENTS.md").write_text("changed")
    with pytest.raises(PermissionError):
        (repo / "new-file.txt").write_text("new")
    with pytest.raises(PermissionError):
        (repo / "docs/rules.md").unlink()
    assert (repo / "AGENTS.md").read_text() != "changed"
