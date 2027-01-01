"""The nightly run (nightly.py) and its GitHub issues (report_issue.py). GitHub is a fake here: an object with issues
in it, or a `gh` program that writes down what it was asked. No test reaches the real one.

Written by Rekha; standard library and pytest only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from health import nightly, report_issue
from health.report_issue import FilingError
from health.tests import fakes

ON_GITHUB = "https://github.com/acme/shop.git"


class FakeGh:
    """GitHub's issues for one repo, answered as `gh` answers. `down` makes a command fail, by its first two words."""

    def __init__(self) -> None:
        self.issues: list[dict] = []
        self.labels: set[str] = set()
        self.asked: list[list[str]] = []
        self.down: dict[str, str] = {}

    def __call__(self, args: list[str], text: str = "") -> subprocess.CompletedProcess[str]:
        self.asked.append(args)
        assert text == "" or "--body-file" in args, "a text belongs on standard input, never in the command"
        why = self.down.get(" ".join(args[:2])) or self.down.get("*")
        if why:
            return subprocess.CompletedProcess(args, 1, "", why + "\n")
        out = getattr(self, "_".join(args[:2]))(args[2:], text)
        return subprocess.CompletedProcess(args, 0, out, "")

    def issue(self, number: str) -> dict:
        return next(i for i in self.issues if i["number"] == int(number))

    def issue_list(self, args: list[str], text: str) -> str:
        label, state = args[args.index("--label") + 1], args[args.index("--state") + 1]
        there = [i for i in self.issues if i["state"] == state and label in i["labels"]]
        return json.dumps([{k: i[k] for k in ("number", "body", "url")} for i in reversed(there)])

    def label_create(self, args: list[str], text: str) -> str:
        assert "--force" in args  # an existing label is no failure
        self.labels.add(args[0])
        return ""

    def issue_create(self, args: list[str], text: str) -> str:
        label = args[args.index("--label") + 1]
        assert label in self.labels, f"could not add label: '{label}' not found"
        self.add(args[args.index("--title") + 1], text, [label])
        return f"Creating issue in acme/shop\n\n{self.issues[-1]['url']}\n"

    def issue_comment(self, args: list[str], text: str) -> str:
        self.issue(args[0])["comments"].append(text)
        return ""

    def issue_close(self, args: list[str], text: str) -> str:
        self.issue(args[0])["state"] = "closed"
        return ""

    def add(self, title: str, body: str, labels: list[str]) -> dict:
        n = len(self.issues) + 1
        url = f"https://github.com/acme/shop/issues/{n}"
        made = {
            "number": n,
            "title": title,
            "body": body,
            "labels": labels,
            "state": "open",
            "comments": [],
            "url": url,
        }
        self.issues.append(made)
        return made

    def open(self, key: str = "") -> list[dict]:
        return [i for i in self.issues if i["state"] == "open" and f"rekha:{key}" in i["body"]]


@pytest.fixture
def fake_gh() -> FakeGh:
    return FakeGh()


# --- one issue for each thing ----------------------------------------------------------------------------------------


def test_second_failure_updates_the_same_issue(fake_gh):
    first = report_issue.file("nightly-verify", "Nightly checks fail", "step e2e", gh=fake_gh)
    second = report_issue.file("nightly-verify", "Nightly checks fail", "step unit-py", gh=fake_gh)
    [issue] = fake_gh.issues
    assert first == second == issue["url"]
    assert issue["body"].startswith("<!-- rekha:nightly-verify -->") and "step e2e" in issue["body"]
    assert issue["labels"] == ["rekha-nightly"]
    [comment] = issue["comments"]
    assert re.match(r"\*\*Still so on \d{4}-\d\d-\d\d\.\*\*", comment) and "step unit-py" in comment


def test_pass_after_failure_says_fixed_and_closes(fake_gh):
    report_issue.file("nightly-verify", "t", "b", gh=fake_gh)
    assert report_issue.resolve("nightly-verify", "Every check passed.", gh=fake_gh) == [fake_gh.issues[0]["url"]]
    [issue] = fake_gh.issues
    assert issue["state"] == "closed" and re.match(r"\*\*Fixed on \d{4}", issue["comments"][-1])
    assert report_issue.resolve("nightly-verify", gh=fake_gh) == []  # nothing left to close
    report_issue.file("nightly-verify", "t", "again", gh=fake_gh)
    assert [i["state"] for i in fake_gh.issues] == ["closed", "open"]  # a new failure is a new issue


def test_one_issue_per_key(fake_gh):
    for key in ("nightly-verify", "nightly-audit", "weekly-health", "nightly-audit"):
        report_issue.file(key, key, "b", gh=fake_gh)
    assert [i["title"] for i in fake_gh.issues] == ["nightly-verify", "nightly-audit", "weekly-health"]
    report_issue.resolve("nightly-audit", gh=fake_gh)
    assert [i["title"] for i in fake_gh.open()] == ["nightly-verify", "weekly-health"]


def test_only_its_own_issues_are_touched(fake_gh):
    """A person's issue that quotes the marker, and one with the label alone, aren't this key's."""
    fake_gh.add("a question", "what is <!-- rekha:nightly-audit -->?", [])
    fake_gh.add("notes", "kept by hand", ["rekha-nightly"])
    assert report_issue.resolve("nightly-audit", gh=fake_gh) == []
    report_issue.file("nightly-audit", "t", "b", gh=fake_gh)
    assert [i["comments"] for i in fake_gh.issues] == [[], [], []]
    with pytest.raises(ValueError):
        report_issue.file("a --> b", "t", "b", gh=fake_gh)


def test_two_open_issues_for_one_key_are_both_closed(fake_gh):
    """Two runs at once can open two."""
    for _ in range(2):
        fake_gh.add("t", "<!-- rekha:nightly-verify -->\n", ["rekha-nightly"])
    assert report_issue.file("nightly-verify", "t", "b", gh=fake_gh).endswith("/1")  # the oldest
    assert len(report_issue.resolve("nightly-verify", gh=fake_gh)) == 2 and not fake_gh.open()


def test_a_long_body_is_cut_to_what_github_takes(fake_gh):
    report_issue.file("nightly-verify", "t", "word " * 20_000, gh=fake_gh)
    assert len(fake_gh.issues[0]["body"]) < 65_000


@pytest.mark.parametrize("what", ["issue list", "label create", "issue create"])
def test_a_github_that_refuses_says_why(what, fake_gh):
    fake_gh.down[what] = "HTTP 403: Resource not accessible (token=abcdef123456)"
    with pytest.raises(FilingError) as told:
        report_issue.file("nightly-verify", "t", "b", gh=fake_gh)
    assert "HTTP 403" in str(told.value) and "abcdef123456" not in str(told.value)


def test_an_answer_that_is_no_list_is_not_taken_for_no_issue(fake_gh):
    """Read as "none open", it would open a new issue every night."""
    with pytest.raises(FilingError, match="can't be read"):
        report_issue.file("k", "t", "b", gh=lambda args, text: subprocess.CompletedProcess(args, 0, "<html>", ""))


# --- what may stand in an issue: in a public repo, everybody reads it ------------------------------------------------

# Put together here, so that the repo's own secret scan (R-SECRETS) finds no key in this file.
_KEY = "PRIVATE" + " KEY-----"
SECRETS = {
    "a password in an address": ("DB at postgres://app:hunter2pass@db.example.com/app", "hunter2pass"),
    "a named value": ("SECRET_KEY=abc-not-so-random", "abc-not-so-random"),
    "a named value in JSON": ('{"api_key": "s3cr3t value"}', "s3cr3t value"),
    "an option": ("run --access-token opensesame now", "opensesame"),
    "a header": ("Authorization: Bearer abcdef.ghijkl", "abcdef.ghijkl"),
    "GitHub's": ("fatal: ghp_" + "a1B2" * 9, "a1B2a1B2"),
    "an AI provider's": ("got sk-ant-api03-" + "x" * 20, "x" * 20),
    "Amazon's": ("AKIA" + "ABCDEFGH12345678", "ABCDEFGH12345678"),
    "a signed web token": ("eyJ" + "hbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl", "c2lnbmF0dXJl"),
    "a key file": (f"-----BEGIN RSA {_KEY}\nMIIE\nabcd\n-----END RSA {_KEY}", "MIIE"),
    "a key file cut off": (f"-----BEGIN {_KEY}\nMIIE\nabcd", "abcd"),
    "a long random run": ("saw 9fQ2" + "Zk7Lm3Xc" * 5, "Zk7Lm3Xc"),
    "a long hex run": ("saw " + "9f86d081" * 5, "9f86d081"),
    # What a filter of patterns let through when it was tried (the reason no log goes into an issue)
    "a password in an assertion": ("E   assert 'quiet-orange-boat' == 'x'", "quiet-orange-boat"),
    "a password with a slash in an address": ("postgres://app:pa/ss@w0rd@db.example.com/app", "ss@w0rd"),
    "a name with colour codes in it": ("\x1b[31mPASS\x1b[0mWORD=hunter2pass", "hunter2pass"),
    "a token over two lines": ("ghp_a1B2a1B2a1\nB2a1B2a1B2a1B2a1B2", "B2a1B2a1B2a1"),
    "a key with slashes": ("AccountKey=ab12CD34ab12/ab12CD34+ab12CD34==", "ab12CD34"),
    "an email address": ("assert 'somebody@example.com' in sent", "somebody@example.com"),
    "a phone number": ("to=+91 98765 43210", "98765 43210"),
    "a person": ("Customer(name='Asha Example')", "Asha Example"),
    "a folder of this computer": ("/home/somebody/private/shop.py:3", "somebody"),
    "a mention": ("@everyone look", "@everyone"),
}


@pytest.mark.parametrize("text, secret", SECRETS.values(), ids=SECRETS)
def test_nothing_a_check_printed_goes_to_github(text, secret, night, capsys):
    """Each of the three checks prints it, on both outputs, and health quotes it in a finding; and a check breaks with
    it in its error. None of it is in a title, a body, a comment or a command."""
    night.pace("pr+nightly")
    BUILT["leak"] = (1, f"{text}\nFAILED   e2e  9.1s  (exit 1). Stopped here\n{text}")
    night.verify("leak")
    night.audit(1, f"R-CVE broken in {text}: left-pad 1.0.0. Fix: {text}")
    night.health({**OLD_DOC, "what": text, "where": text, "fix": text})
    for _ in range(2):  # the issue, then the comment on it
        assert night.run("--weekly") == 1
    night.health(raw=text)
    night.audit(2, text)
    BUILT["leak"] = (1, text)
    night.verify("leak")
    night.run("--weekly")

    def breaks(*_: object) -> None:
        raise RuntimeError(text)

    night.patch.setattr(nightly, "audit", breaks)
    night.run()
    assert len(night.gh.issues) == 3 and sum(len(i["comments"]) for i in night.gh.issues) == 8
    assert secret not in json.dumps([night.gh.issues, night.gh.asked], ensure_ascii=False)
    assert secret.splitlines()[0] in capsys.readouterr().out  # the run's own log has it


def test_every_failed_step_is_named_and_so_are_tests_that_did_not_run(night):
    BUILT["several"] = (
        1,
        "FAILED   e2e  1.0s  (exit 1). x\nok       b  1.0s\nFAILED   unit-py  2.0s  (exit 1). x\nnot run  slow  (y)",
    )
    night.verify("several")
    night.run()
    [issue] = night.gh.issues
    assert "`e2e` and `unit-py` fail" in issue["title"] and "tests did not run" in issue["body"]


def test_a_step_is_named_only_when_it_is_one(night):
    """A test can print a line that looks like verify.py's own."""
    BUILT["posing"] = (1, "FAILED   quiet-orange-boat  1.0s  (exit 1)\nFAILED   e2e  9.1s  (exit 1). Stopped here")
    night.verify("posing")
    night.run()
    BUILT["posing"] = (1, "FAILED   quiet-orange-boat  1.0s  (exit 1)")
    night.verify("posing")
    night.run()
    [issue] = night.gh.issues
    assert "`e2e` fails" in issue["title"] and "couldn't finish" in issue["comments"][0]
    assert "quiet-orange-boat" not in json.dumps(issue)


def test_a_finding_whose_id_is_no_check_is_no_report(night):
    night.health({**OLD_DOC, "id": "quiet orange boat"})
    assert night.run("--weekly") == 1
    assert "couldn't be made" in night.gh.open("weekly-health")[0]["title"]
    assert "quiet orange boat" not in json.dumps(night.gh.issues)


def test_an_issue_says_where_to_look_and_how_to_run_it_again(night):
    night.patch.setenv("GITHUB_SERVER_URL", "https://github.com")
    night.patch.setenv("GITHUB_REPOSITORY", "acme/shop")
    night.patch.setenv("GITHUB_RUN_ID", "77")
    night.pace("pr+nightly")
    night.verify("red")
    night.audit(1, "R-CVE broken in x: left-pad 1.0.0. Fix: move it.")
    night.health(OLD_DOC)
    night.run("--weekly")
    again = ("tools/verify.py --only e2e", "make health ONLY=dep-audit", "`freshness.docs`")
    assert len(night.gh.issues) == 3
    for issue, how in zip(night.gh.issues, again, strict=True):
        assert how in issue["body"] and "https://github.com/acme/shop/actions/runs/77" in issue["body"]
        assert re.search(r"Commit [0-9a-f]+ of \d{4}-\d\d-\d\d\.", issue["body"])


# --- the run ---------------------------------------------------------------------------------------------------------

BUILT = {
    "fine": (0, "ok       e2e  2.0s\nverify-full passed"),
    "red": (1, "ok       unit-py  2.0s\nFAILED   e2e  9.1s  (exit 1). Stopped here"),
    "no docker": (1, "Docker isn't running. Fix: start Docker.\nverify-full: NOT FINISHED"),
}
HELD = {"area": "freshness", "level": 3, "where": "docs/product.md", "fix": "read it again"}
OLD_DOC = {**HELD, "id": "freshness.docs", "status": "fail", "what": "this page is 120 days old"}
NO_ANSWER = {**HELD, "id": "security.dep-audit", "status": "unknown", "what": "the audit couldn't run"}
NOT_SEEN = {**HELD, "id": "guards.server-side", "level": 1, "status": "unknown", "what": "GitHub didn't say"}


class Night:
    """A repo whose commands answer what a test says, and the nightly run on it."""

    def __init__(self, root: Path, gh: FakeGh, monkeypatch: pytest.MonkeyPatch):
        self.root, self.gh, self.patch = root, gh, monkeypatch
        self.seen = root.parent / "seen.txt"
        (root / ".gitignore").write_text("*\n")
        fakes.commit(root)
        fakes.git(root, "remote", "add", "origin", ON_GITHUB)
        monkeypatch.setattr(nightly.Repo, "by_agent", lambda self: False)
        for name in ("GITHUB_ACTIONS", "GITHUB_RUN_ID"):
            monkeypatch.delenv(name, raising=False)
        self.verify("fine")
        self.audit()
        self.health()

    def _says(self, name: str) -> str:
        return (
            f"open({str(self.seen)!r}, 'a').write('{name} ' + ' '.join(sys.argv[1:]) + ' '"
            " + ('token' if 'GH_TOKEN' in os.environ else 'no token') + chr(10))"
        )

    def verify(self, how: str) -> None:
        code, text = BUILT[how]
        body = f"#!{sys.executable}\nimport os, sys\n{self._says('make')}\nprint({text!r})\nsys.exit({code})\n"
        fakes.script(self.root.parent / "bin/make", body)
        self.patch.setenv("PATH", f"{self.root.parent / 'bin'}:{os.environ['PATH']}")

    def audit(self, code: int = 0, text: str = "No known vulnerability left to triage.") -> None:
        path = self.root / "tools/checks/dep_audit.py"
        fakes.script(path, f"import os, sys\n{self._says('audit')}\nprint({text!r})\nsys.exit({code})\n")

    def health(self, *findings: dict, level: int | None = None, code: int | None = None, raw: str = "") -> None:
        level = level if level is not None else min([f["level"] - 1 for f in findings], default=3)
        text = raw or json.dumps({"schema_version": 1, "level": level, "areas": {}, "findings": findings})
        code = code if code is not None else int(level < 3)
        path = self.root / "tools/health/run.py"
        fakes.script(path, f"import os, sys\n{self._says('health')}\nprint({text!r})\nsys.exit({code})\n")

    def pace(self, pace: str) -> None:
        path = self.root / nightly.PACE_FILE
        path.write_text(re.sub(r'^audit = ".*"$', f'audit = "{pace}"', path.read_text(), flags=re.M))
        assert f'audit = "{pace}"' in path.read_text()

    def run(self, *argv: str) -> int:
        self.seen.write_text("")
        return nightly.main(list(argv), cwd=self.root, gh=self.gh)

    def ran(self) -> list[str]:
        return [s.split(" ")[0] for s in self.seen.read_text().splitlines()]


@pytest.fixture
def night(copy: Path, fake_gh: FakeGh, monkeypatch: pytest.MonkeyPatch) -> Night:
    return Night(copy, fake_gh, monkeypatch)


def test_a_red_night_opens_one_issue_and_a_green_one_closes_it(night):
    night.verify("red")
    assert night.run() == 1 and night.run() == 1
    [issue] = night.gh.open("nightly-verify")
    assert "`e2e`" in issue["title"] and len(issue["comments"]) == 1
    assert "ask your agent to fix it" in issue["body"]
    assert "closes by itself" in issue["body"]
    night.verify("fine")
    assert night.run() == 0 and not night.gh.open()


def test_a_run_that_could_not_finish_is_no_failure_and_no_pass(night):
    night.verify("red")
    night.run()
    night.verify("no docker")
    assert night.run() == 1
    [issue] = night.gh.open("nightly-verify")  # the failure isn't taken for fixed
    assert "couldn't finish" in issue["comments"][-1] and "failed at" not in issue["comments"][-1]


def test_a_run_stopped_by_the_clock_is_not_finished(night, monkeypatch):
    fakes.script(night.root.parent / "bin/make", "#!/bin/sh\necho 'FAILED   unit-py  1.0s  (exit 1)'\nsleep 30\n")
    monkeypatch.setattr(nightly, "VERIFY_S", 1)
    assert night.run() == 1 and "couldn't finish" in night.gh.open("nightly-verify")[0]["title"]


@pytest.mark.parametrize(
    "pace, nightly_, weekly",
    [("pr+nightly", True, True), ("pr", False, False), ("nonsense", True, True)],
)
def test_audit_pace_follows_the_level(pace, nightly_, weekly, night):
    night.pace(pace)
    assert night.run() == 0 and ("audit" in night.ran()) is nightly_
    assert night.run("--weekly") == 0 and ("audit" in night.ran()) is weekly


def test_an_audit_with_no_settings_is_not_left_out(night):
    (night.root / nightly.PACE_FILE).unlink()
    night.run()
    assert "audit" in night.ran()


def test_a_hole_is_told_apart_from_an_audit_that_could_not_run(night):
    night.audit(1, "R-CVE broken in .rekha/logs/audit/osv-scanner.json: left-pad 1.0.0. Fix: move it.")
    assert night.run() == 1
    [issue] = night.gh.open("nightly-audit")
    assert "has a known hole" in issue["title"] and "which names each package" in issue["body"]
    for code in (2, 1):  # exit 1 without a finding is a crash
        night.audit(code, "osv.dev didn't answer")
        assert night.run() == 1
        assert "couldn't run" in issue["comments"][-1]


def test_weekly_health_runs_only_weekly_and_lists_what_holds_the_level(night):
    night.health(OLD_DOC, NO_ANSWER)
    assert night.run() == 0 and "health" not in night.ran()
    assert night.run("--weekly") == 1
    [issue] = night.gh.open("weekly-health")
    assert issue["title"] == "Weekly health: 1 thing to put right and 1 that couldn't be checked"
    assert "- `freshness.docs`\n- `security.dep-audit` (could not be checked)" in issue["body"]
    night.health()
    assert night.run("--weekly") == 0 and not night.gh.open()


def test_a_workflow_does_not_cry_every_week_over_what_only_the_owner_can_see(night, monkeypatch):
    """The workflow's token is no admin's, so GitHub never shows it main's protection. Elsewhere that is a finding."""
    night.health(NOT_SEEN)
    assert night.run("--weekly") == 1 and night.gh.open("weekly-health")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert night.run("--weekly") == 0 and not night.gh.open("weekly-health")
    said = night.gh.issues[-1]["comments"][-1]
    assert "can't be seen from a workflow" in said and "level 3" not in said.casefold()  # no level is claimed
    night.health({**NOT_SEEN, "status": "fail"})  # seen, and off
    assert night.run("--weekly") == 1
    night.health(NOT_SEEN, OLD_DOC)
    assert night.run("--weekly") == 1


@pytest.mark.parametrize("how", [{"raw": "Traceback"}, {"raw": "[]"}, {"code": 2}, {"level": 1, "code": 1}])
def test_a_health_run_without_a_whole_report_never_passes(how, night):
    night.health(**how)
    assert night.run("--weekly") == 1
    assert "couldn't be made" in night.gh.open("weekly-health")[0]["title"]


def test_one_check_that_breaks_does_not_stop_the_others(night):
    (night.root / "tools/health/run.py").unlink()
    night.verify("red")
    assert night.run("--weekly") == 1
    assert {"nightly-verify", "weekly-health"} == {k for k in ("nightly-verify", "weekly-health") if night.gh.open(k)}


def test_gh_failure_is_reported_and_exit_is_nonzero(night, capsys):
    night.gh.down["*"] = "HTTP 410: Issues are disabled for this repo"
    assert night.run() == 1  # everything passed, and whether an issue is open isn't known
    assert "Issues are disabled" in capsys.readouterr().err
    night.verify("red")
    assert night.run() == 1
    err = capsys.readouterr().err
    assert "`e2e` fails" in err and "GitHub couldn't be told" in err


def test_the_checks_never_get_the_token_that_writes_issues(night, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "a-token-for-issues")
    night.pace("pr+nightly")
    night.run("--weekly")
    lines = night.seen.read_text().splitlines()
    assert len(lines) == 3 and all(s.endswith("no token") for s in lines)


def test_health_is_timed_on_the_run_a_person_makes(night, monkeypatch):
    """In a CI job `make verify` runs the guard's own tests too, which takes it past the time level 2 allows. The
    night has just run those; health times the shorter run, as on a computer."""
    path = night.root / "tools/health/run.py"
    night.health()
    path.write_text("import os, sys\nif 'CI' in os.environ:\n    sys.exit('in CI')\n" + path.read_text())
    monkeypatch.setenv("CI", "true")
    assert night.run("--weekly") == 0


def test_the_step_is_verifys_and_not_one_of_pytests_lines(night):
    BUILT["pytest"] = (1, "FAILED tests/test_a.py::test_b - assert 0\nFAILED   unit-py  3.0s  (exit 1). Stopped here")
    night.verify("pytest")
    night.run()
    assert night.gh.open()[0]["title"] == "Nightly checks: `unit-py` fails"


def test_a_setup_that_failed_is_told_and_the_next_run_closes_it(night):
    assert night.run("--not-started") == 1 and night.ran() == []
    assert "couldn't start" in night.gh.open("nightly-setup")[0]["title"]
    assert night.run() == 0 and not night.gh.open()


# --- where it may write ----------------------------------------------------------------------------------------------


@pytest.fixture
def gh_program(night, monkeypatch) -> Path:
    """A `gh` program on PATH that writes down what it is asked, so a run with no fake handed in stays local."""
    asked = night.root.parent / "gh-asked.txt"
    asked.write_text("")
    body = f"#!{sys.executable}\nimport sys\nopen({str(asked)!r}, 'a').write(' '.join(sys.argv[1:]) + chr(10))\n"
    fakes.script(night.root.parent / "bin/gh", body + "print('[]' if 'list' in sys.argv else 'https://x/1')\n")
    return asked


def test_a_repo_that_is_not_on_github_gets_the_same_run_and_no_issue(night, gh_program, capsys):
    fakes.git(night.root, "remote", "remove", "origin")
    (night.root / ".rekha/profile.json").write_text(
        json.dumps(
            {k: v for k, v in json.loads((night.root / ".rekha/profile.json").read_text()).items() if k != "identities"}
        )
    )
    assert nightly.main([], cwd=night.root) == 0
    night.verify("red")
    assert nightly.main([], cwd=night.root) == 1
    out = capsys.readouterr().out
    assert "isn't on GitHub, so no issue was opened" in out and "`e2e` fails" in out and "FAILED   e2e" in out
    assert gh_program.read_text() == ""


def test_the_issue_goes_to_origin_and_never_to_a_forks_parent(night, gh_program):
    fakes.git(night.root, "remote", "add", "upstream", "https://github.com/someone/else.git")
    night.verify("red")
    assert nightly.main([], cwd=night.root) == 1
    asked = gh_program.read_text().splitlines()
    assert any(s.startswith("issue create") for s in asked)
    assert all(s.endswith("--repo acme/shop") for s in asked)


def test_an_origin_that_is_not_readable_as_github_is_no_silent_pass(night, gh_program, capsys):
    fakes.git(night.root, "remote", "set-url", "origin", "git@work:acme/shop.git")
    assert nightly.main([], cwd=night.root) == 1
    assert "no issue was opened" in capsys.readouterr().out and gh_program.read_text() == ""


def test_an_agents_run_writes_nothing_on_github(night, gh_program, monkeypatch, capsys):
    monkeypatch.setattr(nightly.Repo, "by_agent", lambda self: True)
    night.verify("red")
    assert nightly.main([], cwd=night.root) == 1
    assert "a coding agent started this" in capsys.readouterr().out and gh_program.read_text() == ""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")  # the workflow's own run, whatever started GitHub's runner
    assert nightly.main([], cwd=night.root) == 1
    assert "issue create" in gh_program.read_text()


def test_only_mains_run_writes_issues(night, gh_program, capsys):
    """The issues are about main. "Run workflow" can be pressed for any branch: a green one closed main's issue."""
    fakes.git(night.root, "checkout", "-q", "-b", "a-feature")
    night.verify("red")
    for actions in ("", "true"):
        night.patch.setenv("GITHUB_ACTIONS", actions)
        assert nightly.main([], cwd=night.root) == 1
        night.verify("fine")
        assert nightly.main([], cwd=night.root) == 0
        assert "this isn't main" in capsys.readouterr().out and gh_program.read_text() == ""
        night.verify("red")
    fakes.git(night.root, "checkout", "-q", "main")
    assert nightly.main([], cwd=night.root) == 1 and "issue create" in gh_program.read_text()


def test_the_night_copy_at_mains_commit_writes_issues_and_one_elsewhere_does_not(night, gh_program, capsys):
    """R099: this computer's night run checks main out detached, in a copy of its own (main is the owner's)."""
    tip = fakes.git(night.root, "rev-parse", "HEAD").strip()
    fakes.git(night.root, "checkout", "-q", "--detach", tip)
    night.verify("red")
    assert nightly.main([], cwd=night.root) == 1 and "issue create" in gh_program.read_text()
    gh_program.write_text("")
    (night.root / "elsewhere.txt").write_text("a commit main doesn't have\n")
    fakes.git(night.root, "checkout", "-q", "-b", "side")
    fakes.commit(night.root, "not main")
    fakes.git(night.root, "checkout", "-q", "--detach", "side")
    assert nightly.main([], cwd=night.root) == 1
    assert "this isn't main" in capsys.readouterr().out and gh_program.read_text() == ""


def test_the_script_runs_as_a_file(night, gh_program):
    """As the workflow and a scheduler call it, from another folder's Python path."""
    done = subprocess.run(
        [sys.executable, "tools/health/nightly.py", "--help"], cwd=night.root, capture_output=True, text=True
    )
    assert done.returncode == 0 and "--weekly" in done.stdout


# --- the workflow ----------------------------------------------------------------------------------------------------


def _workflow(root: Path, name: str = "nightly") -> str:
    return (root / f".github/workflows/{name}.yml").read_text(encoding="utf-8")


def test_nightly_workflow_permissions_and_triggers(repo):
    text = _workflow(repo)
    assert re.search(r"^permissions:\n  contents: read\n  issues: write\n\n", text, re.M)
    assert len(re.findall(r"^\s*permissions:", text, re.M)) == 1
    on = re.search(r"^on:\n(.*?)^\S", text, re.M | re.S)
    assert on and re.findall(r"^  (\w+):", on[1], re.M) == ["schedule", "workflow_dispatch"]
    crons = re.findall(r'cron: "(\d+ \d+ \* \* (\S+))"', on[1])
    assert [days for _, days in crons] == ["0,2-6", "1"]  # every day once; Monday's is the weekly one
    weekly = re.search(r"github\.event\.schedule == '([^']+)'", text)
    assert weekly and weekly[1] == crons[1][0]
    assert "pull_request" not in text and "secrets." not in text


def test_nightly_workflow_runs_the_script_after_setup_and_says_when_setup_failed(repo):
    text = _workflow(repo)
    steps = re.split(r"^      - name: ", text, flags=re.M)[1:]
    runs = [m[1] for s in steps if (m := re.search(r"^        run: (.+)$", s, re.M))]
    assert runs[0] == "make setup" and runs[1].startswith("uv run python -P tools/health/nightly.py")
    assert runs[2] == "python3 -P .rekha/tools.pyz tools/health/nightly.py --not-started" and len(runs) == 3
    with_token = [s.split("\n")[0] for s in steps if "GH_TOKEN" in s]
    assert len(with_token) == 2 and all("nightly.py" in s for s in steps if "GH_TOKEN" in s)
    assert "if: failure() && steps.nightly.outcome == 'skipped'" in steps[-1]


def test_nightly_workflow_uses_the_pull_request_workflows_actions(repo):
    uses = re.compile(r"uses: (\S+@[0-9a-f]{40}) # v")
    mine, theirs = uses.findall(_workflow(repo)), uses.findall(_workflow(repo, "verify"))
    assert mine and set(mine) <= set(theirs) and len(mine) == _workflow(repo).count("uses: ")
