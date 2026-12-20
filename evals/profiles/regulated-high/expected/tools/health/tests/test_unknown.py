"""What health couldn't check: never a pass, never called broken, and said in its own words. And the report's
words on the next level, so a level that isn't reached always says why."""

from __future__ import annotations

import json
import sys

from health import run as cli
from health.model import Finding, area_scores, level_of
from health.registry import Registry, run_checks
from health.repo import Repo


def reg_of(*specs: tuple[str, str, int, list[str]]) -> Registry:
    reg = Registry()
    for id_, area, level, statuses in specs:

        def fn(repo: Repo, id_=id_, area=area, level=level, statuses=statuses) -> list[Finding]:
            return [Finding(id_, area, level, s, f"{id_} {s}", "here", "do it") for s in statuses]  # type: ignore[arg-type]

        reg.check(id_, area, level)(fn)
    return reg


def test_what_could_not_be_checked_never_counts_as_reached(repo, capsys):
    reg = reg_of(("guards.a", "guards", 1, []), ("verify.passes", "verify", 2, ["unknown"]))
    report = run_checks(Repo(repo), registry=reg)
    assert level_of(report) == 1
    assert area_scores(report)["verify"] == (0, 1)
    assert report.passed_ids == {"guards.a"}
    assert cli.main(["--min-level", "2"], registry=reg, cwd=repo) == 1
    assert cli.main(["--only", "verify.passes"], registry=reg, cwd=repo) == 1
    capsys.readouterr()
    assert cli.main(["--json"], registry=reg, cwd=repo) == 0
    [f] = json.loads(capsys.readouterr().out)["findings"]
    assert f["status"] == "unknown"


def test_an_unknown_beside_a_pass_at_the_same_level_still_holds_the_level(repo):
    reg = reg_of(("guards.a", "guards", 1, []), ("guards.b", "guards", 1, ["unknown"]))
    assert level_of(run_checks(Repo(repo), registry=reg)) == 0


def test_the_report_puts_it_under_its_own_heading_after_the_failures(repo, capsys):
    reg = reg_of(
        ("guards.a", "guards", 1, []),
        ("verify.passes", "verify", 2, ["unknown"]),
        ("rules.x", "rules", 2, ["fail", "pending"]),
    )
    assert cli.main([], registry=reg, cwd=repo) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines.index("Failing") < lines.index("Couldn't be checked") < lines.index("Pending")


def test_the_report_says_why_the_next_level_is_not_reached(repo, capsys):
    def said(reg: Registry) -> str:
        cli.main([], registry=reg, cwd=repo)
        return capsys.readouterr().out.splitlines()[2]

    ok1 = ("guards.a", "guards", 1, [])
    assert said(Registry()) == "Level 1 (Guarded): no check for it is built yet."
    assert said(reg_of(ok1)) == "Level 2 (Verified): no check for it is built yet."
    one = reg_of(ok1, ("verify.b", "verify", 2, ["fail"]))
    assert said(one) == "Level 2 (Verified): not reached, 1 check fails."
    two = reg_of(ok1, ("verify.b", "verify", 2, ["fail"]), ("rules.c", "rules", 2, ["fail", "fail"]))
    assert said(two) == "Level 2 (Verified): not reached, 2 checks fail."
    unknown = reg_of(ok1, ("verify.b", "verify", 2, ["unknown"]))
    assert said(unknown) == "Level 2 (Verified): not reached, 1 check couldn't be done. Nothing failed in it."
    both = reg_of(ok1, ("verify.b", "verify", 2, ["unknown"]), ("rules.c", "rules", 2, ["fail"]))
    assert said(both) == "Level 2 (Verified): not reached, 1 check fails and 1 couldn't be done."
    na = reg_of(("guards.a", "guards", 1, ["na"]))
    assert said(na) == "Level 1 (Guarded): not reached, none of its checks applies here."


def test_one_line_is_printed_once_however_many_checks_say_it(repo, capsys):
    reg = Registry()
    for name in ("a", "b"):
        reg.check(f"guards.{name}", "guards", 1)(
            lambda repo, name=name: [Finding(f"guards.{name}", "guards", 1, "na", "not on GitHub", "git", "nothing")]
        )
    cli.main([], registry=reg, cwd=repo)
    assert capsys.readouterr().out.count("not on GitHub") == 1


def test_a_command_can_be_given_its_own_environment(repo):
    r = Repo(repo)
    show = [sys.executable, "-c", "import os; print(os.environ.get('HEALTH_X'), os.environ.get('HOME') is not None)"]
    assert r.run(show, timeout=30).stdout.split() == ["None", "True"]
    assert r.run(show, timeout=30, env={"HEALTH_X": "1"}).stdout.split() == ["1", "True"]
    gone = r.run([sys.executable, "-c", "import os; print('HOME' in os.environ)"], timeout=30, env={"HOME": None})
    assert gone.stdout.strip() == "False"


def test_work_two_checks_share_is_done_once(repo):
    r, calls = Repo(repo), []
    assert r.once("k", lambda: calls.append(1) or "v") == "v" == r.once("k", lambda: calls.append(1) or "w")
    assert calls == [1]
