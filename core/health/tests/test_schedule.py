"""The night run on this computer (schedule.py, R099): `make nightly-on`, `nightly-off`, `nightly-status`, and the run
the scheduler starts. Nothing here reaches the real scheduler: HOME is a folder of the test's own, and `launchctl`,
`crontab`, `uv` and `docker` are stand-ins on PATH that write down what they are asked.

Written by Rekha; standard library and pytest only.
"""

from __future__ import annotations

import datetime
import json
import os
import plistlib
import shutil
import sys
from pathlib import Path

import pytest

from health import schedule
from health.model import Finding
from health.registry import REGISTRY, Registry, load_checks, run_checks
from health.repo import Repo
from health.tests import fakes

HERE = Path(schedule.__file__).resolve()
NOW = datetime.datetime(2026, 12, 22, 9, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
MONDAY = datetime.datetime(2026, 12, 21, 2, 23, tzinfo=NOW.tzinfo)
OTHER_CRON = "MAILTO=someone@example.com\n# my own backup, keep it\n0 1 * * * /usr/local/bin/backup --all\n"

STAND_IN = """#!{python}
import json, os, sys
from pathlib import Path
said = Path({said!r})
told = json.loads(Path({told!r}).read_text()) if Path({told!r}).exists() else {{}}
with said.open("a") as f:
    f.write(json.dumps({{"argv": [os.path.basename(sys.argv[0]), *sys.argv[1:]], "cwd": os.getcwd(),
                         "env": sorted(os.environ)}}) + "\\n")
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
state = Path({state!r})
if name == "crontab":
    table = state / "crontab"
    if args == ["-l"]:
        if told.get("crontab-l-broken"):
            print("crontab: can't open your crontab", file=sys.stderr); sys.exit(1)
        if not table.exists():
            print("no crontab for someone", file=sys.stderr); sys.exit(1)
        sys.stdout.write(table.read_text()); sys.exit(0)
    if args == ["-"]:
        table.write_text(sys.stdin.read()); sys.exit(0)
    sys.exit(2)
if name == "launchctl":
    loaded = state / "loaded"
    if args[0] == "bootstrap":
        if told.get("bootstrap-broken"):
            sys.exit(5)
        loaded.write_text(Path(args[2]).read_text()); sys.exit(0)
    if args[0] == "load":
        if told.get("load-broken"):
            sys.exit(1)
        loaded.write_text(Path(args[-1]).read_text()); sys.exit(0)
    if args[0] in ("bootout", "unload"):
        existed = loaded.exists()
        loaded.unlink(missing_ok=True); sys.exit(0 if existed else 3)
    if args[0] in ("print", "list"):
        sys.exit(0 if loaded.exists() else 113)
    sys.exit(2)
if name == "docker":
    sys.exit(told.get("docker", 0))
if name == "uv":
    if "setup.py" in " ".join(args):
        print("setup: done"); sys.exit(told.get("setup", 0))
    if "--not-started" in args:
        print("nightly: nightly-setup: Nightly run: it couldn't start"); sys.exit(1)
    if "nightly.py" in " ".join(args):
        code = told.get("nightly", 0)
        print("FAILED   e2e  9.1s  (exit 1). Stopped here" if code else "verify-full passed")
        print("nightly: nightly-verify: " + ("Nightly checks: `e2e` fails" if code else "passed"))
        print("nightly: nightly-audit: passed, and closed https://example.com/issues/3")
        sys.exit(code)
    sys.exit(0)
sys.exit(0)
"""


class Computer:
    """A HOME, a PATH of stand-ins, and the owner's repo: a folder on a branch of its own, with work not yet
    committed, and a `main` that holds the night run's own script."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch, platform: str = "darwin"):
        self.tmp, self.patch = tmp, monkeypatch
        self.home, self.bin, self.state = tmp / "home", tmp / "bin", tmp / "state"
        for folder in (self.home, self.bin, self.state):
            folder.mkdir()
        self.said, self.told = tmp / "said.jsonl", tmp / "told.json"
        self.said.write_text("")
        body = STAND_IN.format(python=sys.executable, said=str(self.said), told=str(self.told), state=str(self.state))
        for name in ("launchctl", "crontab", "docker", "uv"):
            fakes.script(self.bin / name, body)
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("UV", str(self.bin / "uv"))
        monkeypatch.setattr(schedule, "PLATFORM", platform)
        monkeypatch.setattr(schedule, "by_agent", lambda root: False)
        self.root = self._owners_repo(tmp / "shop")

    def _owners_repo(self, root: Path) -> Path:
        (root / "tools/health").mkdir(parents=True)
        shutil.copy2(HERE, root / "tools/health/schedule.py")
        (root / "README.md").write_text("the shop\n")
        fakes.commit(root, "the first")
        fakes.git(root, "checkout", "-q", "-b", "owners-work")
        (root / "README.md").write_text("the shop, half rewritten\n")  # not committed
        (root / "notes.txt").write_text("not added yet\n")
        return root

    def tell(self, **told: object) -> None:
        self.told.write_text(json.dumps(told))

    def asked(self, name: str) -> list[list[str]]:
        rows = [json.loads(s) for s in self.said.read_text().splitlines()]
        return [r["argv"][1:] for r in rows if r["argv"][0] == name]

    @property
    def place(self) -> schedule.Place:
        return schedule.Place(self.root)

    def on(self) -> int:
        return schedule.main(["on", "--root", str(self.root)], now=NOW)

    def off(self) -> int:
        return schedule.main(["off", "--root", str(self.root)])

    def night(self, now: datetime.datetime = NOW, *argv: str) -> int:
        return schedule.main(["run", "--root", str(self.root), *argv], now=now)

    def owners_side(self) -> tuple[str, str, str, str]:
        """What the owner's folder holds: its branch, its changes, every branch's commit, and the stash."""
        return (
            fakes.git(self.root, "branch", "--show-current"),
            fakes.git(self.root, "status", "--porcelain", "--untracked-files=all"),
            fakes.git(self.root, "for-each-ref", "refs/heads"),
            fakes.git(self.root, "stash", "list"),
        )


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    return Computer(tmp_path, monkeypatch)


@pytest.fixture
def linux(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    return Computer(tmp_path, monkeypatch, platform="linux")


# --- on and off: macOS --------------------------------------------------------------------------------------------


def test_on_installs_one_launch_agent_with_absolute_paths_and_nothing_secret(computer, monkeypatch, capsys):
    monkeypatch.setenv("GH_TOKEN", "s3cret-token-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "s3cret-key-value")
    assert computer.on() == 0
    place = computer.place
    [plist] = (computer.home / "Library/LaunchAgents").iterdir()
    assert plist == place.plist and plist.name == f"{place.label}.plist"
    assert place.label.startswith("dev.rekha.nightly.shop-")
    text = plist.read_text()
    assert "s3cret" not in text and "TOKEN" not in text and "KEY" not in text
    data = plistlib.loads(plist.read_bytes())
    assert data["Label"] == place.label
    assert data["StartCalendarInterval"] == {"Hour": 2, "Minute": 23}
    assert set(data["EnvironmentVariables"]) == {"PATH"}
    argv = data["ProgramArguments"]
    assert argv[0] == str(computer.bin / "uv") and Path(argv[0]).is_absolute()
    assert argv[-3:] == ["run", "--root", str(computer.root.resolve())]
    runner = Path(argv[argv.index("-P") + 1])
    assert runner.is_absolute() and runner == place.copy / "tools/health/schedule.py" and runner.is_file()
    assert all(Path(p).is_absolute() for p in data["EnvironmentVariables"]["PATH"].split(os.pathsep))
    assert data["ProcessType"] == "Background"
    assert computer.asked("launchctl")[-1] == ["bootstrap", f"gui/{os.getuid()}", str(plist)]
    out = capsys.readouterr().out
    assert "02:23" in out and "make nightly-off" in out and "when it wakes" in out


def test_on_twice_is_one_agent_and_off_takes_out_exactly_it(computer):
    folder = computer.home / "Library/LaunchAgents"
    folder.mkdir(parents=True)
    (folder / "com.example.other.plist").write_text("someone else's")
    before = computer.owners_side()
    assert computer.on() == 0 and computer.on() == 0
    assert sorted(p.name for p in folder.iterdir()) == sorted(["com.example.other.plist", computer.place.plist.name])
    assert (computer.state / "loaded").exists()
    assert computer.off() == 0
    assert [p.name for p in folder.iterdir()] == ["com.example.other.plist"]
    assert not (computer.state / "loaded").exists()
    assert not computer.place.copy.exists() and not computer.place.installed.exists()
    assert str(computer.place.copy) not in fakes.git(computer.root, "worktree", "list")
    assert computer.off() == 0  # again: nothing left to take out, and no error
    assert computer.owners_side() == before


def test_a_bootstrap_that_fails_falls_back_to_load(computer):
    computer.tell(**{"bootstrap-broken": True})
    assert computer.on() == 0
    assert computer.asked("launchctl")[-1] == ["load", "-w", str(computer.place.plist)]


def test_a_scheduler_that_refuses_leaves_nothing_behind(computer, capsys):
    computer.tell(**{"bootstrap-broken": True, "load-broken": True})
    assert computer.on() == 1
    assert not computer.place.plist.exists() and not computer.place.installed.exists()
    assert "didn't take it" in capsys.readouterr().err


# --- on and off: Linux ----------------------------------------------------------------------------------------------


def test_on_adds_one_marked_crontab_line_and_off_takes_out_only_it(linux):
    (linux.state / "crontab").write_text(OTHER_CRON)
    assert linux.on() == 0 and linux.on() == 0
    table = (linux.state / "crontab").read_text()
    assert table.startswith(OTHER_CRON)
    [ours] = [s for s in table.splitlines() if linux.place.label in s]
    assert ours.startswith("23 2 * * * ") and ours.endswith(f"# rekha-nightly {linux.place.label}")
    assert str(linux.bin / "uv") in ours and "s3cret" not in ours
    assert linux.off() == 0 and linux.off() == 0
    assert (linux.state / "crontab").read_text() == OTHER_CRON


def test_a_first_crontab_is_made_and_an_unreadable_one_is_never_written(linux, capsys):
    assert linux.on() == 0
    assert (linux.state / "crontab").read_text().count("rekha-nightly") == 1
    linux.off()
    (linux.state / "crontab").write_text(OTHER_CRON)
    linux.tell(**{"crontab-l-broken": True})
    assert linux.on() == 1
    assert (linux.state / "crontab").read_text() == OTHER_CRON
    assert "crontab" in capsys.readouterr().err


def test_a_percent_sign_in_a_path_is_written_as_cron_reads_it(linux, tmp_path):
    line = schedule.cron_line(["/a/uv", "run", "/b/50%/x.py"], tmp_path / "c%d", "/usr/bin", tmp_path / "s.log", "l")
    assert "%" not in line.replace("\\%", "")


# --- who may, and where ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["on", "off"])
def test_an_agent_may_not_turn_it_on_or_off(computer, monkeypatch, capsys, command):
    assert computer.on() == 0
    monkeypatch.setattr(schedule, "by_agent", lambda root: True)
    computer.said.write_text("")
    assert schedule.main([command, "--root", str(computer.root)]) == 2
    err = capsys.readouterr().err
    assert "yourself in a terminal" in err and f"make nightly-{command}" in err
    assert computer.asked("launchctl") == [] and computer.place.plist.exists()


def test_status_is_open_to_anyone(computer, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "by_agent", lambda root: True)
    assert schedule.main(["status", "--root", str(computer.root)]) == 0
    assert "off" in capsys.readouterr().out


def test_windows_is_told_how_and_nothing_is_installed(computer, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "PLATFORM", "win32")
    assert computer.on() == 2
    out = capsys.readouterr()
    assert "Task Scheduler" in out.out + out.err and "nightly.py" in out.out + out.err
    assert computer.asked("launchctl") == [] and computer.asked("crontab") == []
    assert not computer.place.night.exists()


def test_a_main_without_the_night_run_is_refused(computer, capsys):
    fakes.git(computer.root, "stash", "-u")
    fakes.git(computer.root, "checkout", "-q", "main")
    fakes.git(computer.root, "rm", "-q", "tools/health/schedule.py")
    fakes.commit(computer.root, "no night run")
    fakes.git(computer.root, "checkout", "-q", "owners-work")
    fakes.git(computer.root, "stash", "pop")
    assert computer.on() == 1
    assert "main" in capsys.readouterr().err and not computer.place.plist.exists()


def test_no_uv_is_refused(computer, monkeypatch, capsys):
    monkeypatch.delenv("UV")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(schedule.shutil, "which", lambda name, path=None: None)
    assert computer.on() == 1
    assert "uv" in capsys.readouterr().err and not computer.place.plist.exists()


def test_the_night_folder_is_never_taken_by_git(computer):
    assert computer.on() == 0
    assert computer.night() == 0
    assert ".rekha" not in fakes.git(computer.root, "status", "--porcelain", "--untracked-files=all")


# --- the run --------------------------------------------------------------------------------------------------------


def test_the_run_brings_its_copy_to_main_and_leaves_the_owners_folder_alone(computer):
    assert computer.on() == 0
    fakes.git(computer.root, "stash", "-u")
    fakes.git(computer.root, "checkout", "-q", "main")
    (computer.root / "CHANGELOG.md").write_text("a newer main\n")
    tip = fakes.commit(computer.root, "a newer main")
    fakes.git(computer.root, "checkout", "-q", "owners-work")
    fakes.git(computer.root, "stash", "pop")
    before = computer.owners_side()
    (computer.place.copy / "left-behind.txt").write_text("from last night\n")
    assert computer.night() == 0
    assert computer.owners_side() == before
    assert fakes.git(computer.place.copy, "rev-parse", "HEAD").strip() == tip
    assert not (computer.place.copy / "left-behind.txt").exists()
    assert (computer.place.copy / "CHANGELOG.md").is_file()
    last = json.loads(computer.place.last.read_text())
    assert last["result"] == "passed" and last["commit"] == tip[:10]


def test_with_a_remote_it_runs_what_the_remote_holds(computer, tmp_path):
    remote = tmp_path / "remote.git"
    fakes.git(tmp_path, "clone", "-q", "--bare", str(computer.root), str(remote))
    fakes.git(computer.root, "remote", "add", "origin", str(remote))
    other = tmp_path / "elsewhere"
    fakes.git(tmp_path, "clone", "-q", "-b", "main", str(remote), str(other))
    (other / "FROM_ELSEWHERE.md").write_text("merged on the server\n")
    tip = fakes.commit(other, "merged on the server")
    fakes.git(other, "push", "-q", "origin", "main")
    assert computer.on() == 0
    before = computer.owners_side()
    assert computer.night() == 0
    assert fakes.git(computer.place.copy, "rev-parse", "HEAD").strip() == tip
    assert computer.owners_side() == before  # the owner's own main is where it was


def test_the_run_uses_its_own_copy_and_never_installs_git_hooks(computer):
    assert computer.on() == 0
    assert computer.night() == 0
    runs = [r for r in map(json.loads, computer.said.read_text().splitlines()) if r["argv"][0] == "uv"]
    assert runs and all(r["cwd"] == str(computer.place.copy.resolve()) for r in runs)
    setup = next(r["argv"] for r in runs if any("setup.py" in a for a in r["argv"]))
    assert "--no-hooks" in setup


def test_docker_off_is_recorded_as_could_not_run(computer):
    assert computer.on() == 0
    computer.tell(docker=1)
    assert computer.night() == 1
    last = json.loads(computer.place.last.read_text())
    assert last["result"] == "couldn't run" and "Docker" in last["said"]
    assert not any("nightly.py" in " ".join(a) for a in computer.asked("uv"))


def test_a_setup_that_fails_is_could_not_run_and_is_told(computer):
    assert computer.on() == 0
    computer.tell(setup=1)
    assert computer.night() == 1
    last = json.loads(computer.place.last.read_text())
    assert last["result"] == "couldn't run" and "setup" in last["said"]
    assert any("--not-started" in a for a in computer.asked("uv"))


def test_a_red_night_is_recorded_with_what_nightly_said(computer):
    assert computer.on() == 0
    computer.tell(nightly=1)
    assert computer.night() == 1
    last = json.loads(computer.place.last.read_text())
    assert last["result"] == "not right" and last["lines"] == ["nightly-verify: Nightly checks: `e2e` fails"]
    log = computer.place.root / last["log"]
    assert "FAILED   e2e" in log.read_text()


def test_mondays_and_a_missed_monday_run_the_weekly_part(computer):
    assert computer.on() == 0

    def weekly(now: datetime.datetime) -> bool:
        computer.said.write_text("")
        computer.night(now)
        return any("--weekly" in a for a in computer.asked("uv"))

    assert weekly(NOW)  # the first run of all: no weekly part has run yet
    assert not weekly(NOW + datetime.timedelta(days=1))
    assert weekly(MONDAY + datetime.timedelta(days=7))  # a Monday
    assert not weekly(MONDAY + datetime.timedelta(days=8))
    assert weekly(MONDAY + datetime.timedelta(days=16))  # that Monday's run was missed: the next night does it


def test_only_the_last_seven_logs_are_kept(computer):
    assert computer.on() == 0
    for day in range(10):
        computer.night(NOW + datetime.timedelta(days=day))
    logs = sorted(computer.place.logs.iterdir())
    assert len(logs) == 7
    last = json.loads(computer.place.last.read_text())
    assert computer.place.root / last["log"] == logs[-1]


def test_a_run_without_nightly_on_says_so(computer):
    assert computer.night() == 1
    last = json.loads(computer.place.last.read_text())
    assert last["result"] == "couldn't run" and "make nightly-on" in last["said"]


def test_a_run_while_another_is_going_leaves_it_alone(computer):
    assert computer.on() == 0
    with schedule.locked(computer.place) as got:
        assert got
        assert computer.night() == 0
    assert not computer.place.last.exists()


# --- status ---------------------------------------------------------------------------------------------------------


def test_status_says_on_the_next_run_and_the_last(computer, capsys):
    assert schedule.main(["status", "--root", str(computer.root)], now=NOW) == 0
    assert "The night run is off on this computer" in capsys.readouterr().out
    assert computer.on() == 0
    computer.night(NOW)
    capsys.readouterr()
    assert schedule.main(["status", "--root", str(computer.root)], now=NOW) == 0
    out = capsys.readouterr().out
    assert "The night run is on" in out and "2026-12-23 02:23" in out and "passed" in out


def test_status_says_when_uv_moved_or_the_scheduler_lost_it(computer, capsys):
    assert computer.on() == 0
    (computer.bin / "uv").rename(computer.bin / "uv-moved")
    (computer.state / "loaded").unlink()
    schedule.main(["status", "--root", str(computer.root)], now=NOW)
    out = capsys.readouterr().out
    assert "uv is no longer at" in out and "isn't loaded" in out and "make nightly-on" in out


# --- what health says -----------------------------------------------------------------------------------------------


def said(place: schedule.Place, today: datetime.date, needed: bool = True) -> str:
    found = schedule.finding(place, today, needed)
    return "" if found is None else f"{found[0]} | {found[1]}"


def test_health_says_off_only_where_nothing_else_runs_it(computer):
    today = NOW.date()
    assert "the night run is off on this computer" in said(computer.place, today)
    assert "make nightly-on" in said(computer.place, today)
    assert said(computer.place, today, needed=False) == ""


def test_health_says_the_last_result_and_when_it_stopped_running(computer):
    assert computer.on() == 0
    today = NOW.date()
    assert "hasn't run yet" in said(computer.place, today)
    assert "it stopped running" in said(computer.place, today + datetime.timedelta(days=3))
    computer.night(NOW)
    assert "passed" in said(computer.place, today) and "passed" in said(computer.place, today, needed=False)
    assert "it stopped running" in said(computer.place, today + datetime.timedelta(days=3))
    computer.tell(nightly=1)
    computer.night(NOW + datetime.timedelta(days=1))
    assert "`e2e` fails" in said(computer.place, today + datetime.timedelta(days=1))
    computer.tell(docker=1)
    computer.night(NOW + datetime.timedelta(days=2))
    got = said(computer.place, today + datetime.timedelta(days=2))
    assert "couldn't run" in got and "Docker" in got


# --- the check in `make health` -------------------------------------------------------------------------------------


def night_report(root: Path) -> list[Finding]:
    today = NOW.date()
    load_checks()
    reg = Registry()
    c = REGISTRY.checks["jobs.night-run"]
    assert (c.area, c.level) == ("jobs", None)  # listed, never part of a level
    reg.check(c.id, c.area, c.level)(c.fn)
    got = run_checks(Repo(root, today=today), registry=reg)
    assert not got.crashed_ids, [f.what for f in got.findings]
    return got.findings


def without_github_checks(root: Path) -> None:
    path = root / ".rekha/profile.json"
    data = json.loads(path.read_text())
    data.setdefault("identities", {})["github_checks"] = False
    path.write_text(json.dumps(data))


def test_health_lists_the_night_run_as_information_only(copy):
    fakes.commit(copy)
    fakes.git(copy, "remote", "add", "origin", "https://github.com/acme/shop.git")
    assert night_report(copy) == []  # GitHub runs it: nothing to say while it is off here
    without_github_checks(copy)
    [off] = night_report(copy)
    assert off.status == "info" and "off on this computer" in off.what and "make nightly-on" in off.fix
    fakes.git(copy, "remote", "remove", "origin")
    path = copy / ".rekha/profile.json"
    path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k != "identities"}))
    [off] = night_report(copy)  # not on GitHub at all
    assert "off on this computer" in off.what
    place = schedule.Place(copy)
    place.made()
    schedule.write_json(place.installed, {"uv": sys.executable, "since": schedule.stamp(NOW)})
    old = NOW - datetime.timedelta(days=5)
    schedule.write_json(place.last, {"started": schedule.stamp(old), "result": "passed", "commit": "abc1234def"})
    [stale] = night_report(copy)
    assert stale.status == "info" and "it stopped running" in stale.what and stale.where == ".rekha/nightly"


def test_the_night_folder_ignores_itself_in_a_repo_older_than_its_gitignore_line(computer):
    assert computer.night() == 1  # not on: it still says so, in a folder git never takes
    assert (computer.place.night / ".gitignore").read_text().splitlines()[-1] == "*"
    assert ".rekha" not in fakes.git(computer.root, "status", "--porcelain", "--untracked-files=all")
