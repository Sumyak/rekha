"""The night run on this computer (schedule.py, R099): `make nightly-on`, `nightly-off`, `nightly-status`, and the run
the scheduler starts. Nothing here reaches the real scheduler: HOME is a folder of the test's own, and `launchctl`,
`crontab`, `uv` and `docker` are stand-ins on PATH that write down what they are asked.

Written by Rekha; standard library and pytest only.
"""

from __future__ import annotations

import datetime
import importlib.util
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from health import schedule
from health.model import Finding
from health.registry import REGISTRY, Registry, load_checks, run_checks
from health.repo import Repo
from health.tests import fakes
from rekha import toolbox, unpack
from tests.layers import templates

HERE = Path(schedule.__file__).resolve()
REAL_BY_AGENT = schedule.by_agent
NOW = datetime.datetime(2026, 12, 22, 9, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
MONDAY = datetime.datetime(2026, 12, 21, 2, 23, tzinfo=NOW.tzinfo)
OTHER_CRON = "MAILTO=someone@example.com\n# my own backup, keep it\n0 1 * * * /usr/local/bin/backup --all\n"

STAND_IN = """#!{python}
import json, os, sys
from pathlib import Path
said = Path({said!r})
told = json.loads(Path({told!r}).read_text()) if Path({told!r}).exists() else {{}}
with said.open("a") as f:
    env = {{k: v for k, v in os.environ.items() if k.startswith(("COMPOSE_", "APP_"))}}
    f.write(json.dumps({{"argv": [os.path.basename(sys.argv[0]), *sys.argv[1:]], "cwd": os.getcwd(),
                         "env": env}}) + "\\n")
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
        sys.stdout.buffer.write(table.read_bytes()); sys.exit(0)
    if args == ["-"]:
        table.write_bytes(sys.stdin.buffer.read()); sys.exit(0)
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
    if args[:1] == ["info"]:
        sys.exit(told.get("docker", 0))
    if args[:1] == ["ps"]:
        print(told.get("ps", "")); sys.exit(0)
    sys.exit(told.get("compose", 0))
if name == "uv":
    if "setup.py" in " ".join(args):
        print("setup: done"); sys.exit(told.get("setup", 0))
    if "--not-started" in args:
        print("nightly: nightly-setup: Nightly run: it couldn't start"); sys.exit(1)
    if "nightly.py" in " ".join(args):
        if told.get("nightly-term"):  # the computer logs out: launchd stops the run
            import signal, subprocess, time
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            (state / "child.pid").write_text(str(child.pid))  # what the step started, to be stopped with it
            os.kill(int(told["nightly-term"]), signal.SIGTERM); time.sleep(60)
        code = told.get("nightly", 0)
        print("FAILED   e2e  9.1s  (exit 1). Stopped here" if code else "verify-full passed")
        print("nightly: nightly-verify: " + ("Nightly checks: `e2e` fails" if code else "passed"))
        print("nightly: nightly-audit: passed, and closed https://example.com/issues/3")
        sys.exit(code)
    sys.exit(0)
sys.exit(0)
"""


def gone(pid: int, wait: float = 10) -> bool:
    """Whether the process ended (a dead one may wait a moment for its parent to collect it)."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        done = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False)
        if done.returncode != 0 or done.stdout.strip().startswith("Z"):
            return True
        time.sleep(0.1)
    return False


def pack_tool(name: str) -> Path:
    return templates() / "tools" / name


def project_of(folder: str) -> str:
    """The Docker project tools/worktree_env.py gives a folder of this name."""
    spec = importlib.util.spec_from_file_location("_test_worktree_env", pack_tool("worktree_env.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.derive(folder).compose_project


class Computer:
    """A HOME, a PATH of stand-ins, and the owner's repo: a folder on a branch of its own, with work not yet
    committed, and a `main` that holds the night run's own script."""

    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch, platform: str = "darwin", repo_name: str = "shop"):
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
        monkeypatch.setattr(schedule, "by_agent", lambda here: False)
        for name in [k for k in os.environ if k.startswith(("COMPOSE_", "APP_"))]:
            monkeypatch.delenv(name)
        self.root = self._owners_repo(tmp / repo_name)

    def _owners_repo(self, root: Path) -> Path:
        tools = {"tools/health/schedule.py": HERE} | {
            f"tools/{name}": pack_tool(name) for name in ("worktree_env.py", "db_reset.py")
        }
        (root / ".rekha").mkdir(parents=True)
        archive = toolbox.build({rel: (path.read_bytes(), "755") for rel, path in tools.items()})
        (root / unpack.ARCHIVE).write_bytes(archive)
        unpack.unpack(root)
        (root / "docker-compose.yml").write_text("services: {}\n")
        (root / "README.md").write_text("the shop\n")
        fakes.commit(root, "the first")
        fakes.git(root, "checkout", "-q", "-b", "owners-work")
        (root / "README.md").write_text("the shop, half rewritten\n")  # not committed
        (root / "notes.txt").write_text("not added yet\n")
        return root

    @staticmethod
    def real_by_agent(here: Path) -> bool:
        return REAL_BY_AGENT(here)

    def tell(self, **told: object) -> None:
        self.told.write_text(json.dumps(told))

    def asked(self, name: str) -> list[list[str]]:
        rows = [json.loads(s) for s in self.said.read_text().splitlines()]
        return [r["argv"][1:] for r in rows if r["argv"][0] == name]

    @property
    def place(self) -> schedule.Place:
        return schedule.Place(self.root)

    def on(self, here: Path | None = None, tty: bool = True) -> int:
        return schedule.main(["on"], now=NOW, here=here or self.root, tty=tty)

    def off(self, here: Path | None = None, tty: bool = True) -> int:
        return schedule.main(["off"], here=here or self.root, tty=tty)

    def docker(self) -> list[dict]:
        rows = [json.loads(s) for s in self.said.read_text().splitlines()]
        return [r for r in rows if r["argv"][0] == "docker"]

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
    assert argv[-4:] == ["tools/health/schedule.py", "run", "--root", str(computer.root.resolve())]
    runner = Path(argv[argv.index("-P") + 1])
    assert runner.is_absolute() and runner == place.copy / unpack.ARCHIVE and runner.is_file()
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
    monkeypatch.setattr(schedule, "by_agent", lambda here: True)
    computer.said.write_text("")
    assert schedule.main([command], here=computer.root, tty=True) == 2
    err = capsys.readouterr().err
    assert "yourself in a terminal" in err and f"make nightly-{command}" in err
    assert computer.asked("launchctl") == [] and computer.place.plist.exists()


def test_status_is_open_to_anyone(computer, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "by_agent", lambda here: True)
    assert schedule.main(["status", "--root", str(computer.root)], tty=False) == 0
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
    fakes.git(computer.root, "rm", "-q", unpack.ARCHIVE)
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
    (place.copy / ".rekha").mkdir(parents=True)  # the copy the scheduler starts is there
    (place.copy / unpack.ARCHIVE).write_bytes(b"")
    schedule.write_json(place.installed, {"uv": sys.executable, "since": schedule.stamp(NOW)})
    old = NOW - datetime.timedelta(days=5)
    schedule.write_json(place.last, {"started": schedule.stamp(old), "result": "passed", "commit": "abc1234def"})
    [stale] = night_report(copy)
    assert stale.status == "info" and "it stopped running" in stale.what and stale.where == ".rekha/nightly"


DAY = datetime.timedelta(days=1)


@pytest.mark.parametrize(
    ("workflow", "runs", "said"),
    [
        ({"state": "active", "created_at": "2026-01-01T00:00:00Z"}, [0], None),
        ({"state": "active", "created_at": "2026-01-01T00:00:00Z"}, [9, 5], "the last one it started by itself was on"),
        ({"state": "active", "created_at": "2026-01-01T00:00:00Z"}, [], "couldn't start any more"),
        ({"state": "active", "created_at": NOW.isoformat()}, [], None),  # new: the first night is still to come
        ({"state": "active", "created_at": "2026-01-01T00:00:00Z"}, [1, None], None),
        ({"state": "active", "created_at": "2026-01-01T00:00:00Z"}, ["empty"], "before its first step"),
        ({"state": "disabled_inactivity"}, [1], "after 60 days without a commit"),
        ({"state": "disabled_manually"}, [1], "switched the night run off"),
        (None, [], None),  # GitHub gave no answer, or has no such workflow on main
    ],
)
def test_health_says_when_github_stopped_the_night_run(copy, monkeypatch, workflow, runs, said):
    """R123: a schedule stops there without a word."""
    fakes.commit(copy)
    fakes.git(copy, "remote", "add", "origin", "https://github.com/acme/shop.git")
    steps = [] if "empty" in runs else [{"name": "Check out main"}]
    done = [  # a red run that did its steps is no silence: it opened an issue
        n
        if n is None
        else {"id": 7, "conclusion": "failure", "created_at": (NOW - DAY * (n if n != "empty" else 0)).isoformat()}
        for n in runs
    ]
    never = {"conclusion": "startup_failure", "created_at": NOW.isoformat()}
    run = Repo.run

    def gh(self, command, *args, **kw):
        if command[:2] != ["gh", "api"]:
            return run(self, command, *args, **kw)
        asked = {"/jobs": {"jobs": [{"steps": steps}]}, "/runs?": {"workflow_runs": [never, *done]}}
        answer = next((said for part, said in asked.items() if part in command[2]), workflow)
        return subprocess.CompletedProcess(command, 0 if workflow else 1, json.dumps(answer or {"status": "404"}), "")

    monkeypatch.setattr(Repo, "run", gh)
    got = night_report(copy)
    if said is None:
        assert got == []
    else:
        [f] = got
        assert f.status == "info" and said in f.what and f.where.endswith("nightly.yml") and "gh workflow run" in f.fix


def test_the_night_folder_ignores_itself_in_a_repo_older_than_its_gitignore_line(computer):
    assert computer.night() == 1  # not on: it still says so, in a folder git never takes
    assert (computer.place.night / ".gitignore").read_text().splitlines()[-1] == "*"
    assert ".rekha" not in fakes.git(computer.root, "status", "--porcelain", "--untracked-files=all")


# --- the review of R099 ---------------------------------------------------------------------------------------------


def test_the_copys_database_is_stopped_after_a_run_and_never_the_owners(computer, monkeypatch):
    """Must-fix 1 and 2: the copy's own Docker project, named by its folder, whatever `make` exported for the owner."""
    owners = project_of("shop")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", owners)  # what the owner's Makefile exports into every recipe
    monkeypatch.setenv("APP_DB_NAME", owners.replace("-", "_"))
    assert computer.on() == 0
    copy = computer.place.copy
    mine = project_of(copy.name)
    assert computer.night() == 0
    calls = computer.docker()
    [stop] = [c["argv"] for c in calls if "stop" in c["argv"]]
    assert stop[stop.index("-p") + 1] == mine and stop[stop.index("--project-directory") + 1] == str(copy)
    assert stop[stop.index("-f") + 1] == str(copy / "docker-compose.yml")
    computer.said.write_text("")
    assert computer.off() == 0
    calls = computer.docker()
    [down] = [c["argv"] for c in calls if "down" in c["argv"]]
    assert "--volumes" in down and down[down.index("-p") + 1] == mine
    for c in [*calls, *map(json.loads, computer.said.read_text().splitlines())]:
        said = json.dumps(c)
        assert owners not in said and owners.replace("-", "_") not in said, c


def test_off_leaves_a_database_another_folder_made_and_says_why(computer, tmp_path, capsys):
    assert computer.on() == 0
    elsewhere = tmp_path / "another-folder"
    elsewhere.mkdir()
    computer.tell(ps=str(elsewhere))
    computer.said.write_text("")
    assert computer.off() == 0
    assert not [c for c in computer.docker() if "down" in c["argv"]]
    assert "another folder" in capsys.readouterr().out


def test_a_copy_whose_database_tools_cant_load_says_so(computer, capsys):
    assert computer.on() == 0
    (computer.place.copy / "tools/worktree_env.py").write_text("raise RuntimeError('broken on purpose')\n")
    assert computer.off() == 0
    assert "broken on purpose" in capsys.readouterr().out


def test_a_copy_that_lost_its_git_file_is_made_again_and_the_owner_is_untouched(computer):
    """Must-fix 3: git run in a folder with no .git walks up to the owner's repo."""
    assert computer.on() == 0
    (computer.place.copy / ".git").unlink()
    before = computer.owners_side()
    head = fakes.git(computer.root, "rev-parse", "HEAD")
    assert computer.night() == 0
    assert computer.owners_side() == before and fakes.git(computer.root, "rev-parse", "HEAD") == head
    assert (computer.root / "README.md").read_text() == "the shop, half rewritten\n"
    tip = fakes.git(computer.root, "rev-parse", "main").strip()
    assert fakes.git(computer.place.copy, "rev-parse", "--show-toplevel").strip() == str(computer.place.copy)
    assert fakes.git(computer.place.copy, "rev-parse", "HEAD").strip() == tip


def test_git_in_a_copy_with_no_git_file_never_finds_the_owners_repo(computer):
    """Second review: the ceiling, alone. Without it, git in the copy walks up to the owner's folder."""
    assert computer.on() == 0
    (computer.place.copy / ".git").unlink()
    done = schedule.in_copy(computer.place, "rev-parse", "--show-toplevel")
    assert done.returncode != 0 and str(computer.root) not in done.stdout, done.stdout
    assert not schedule.healthy(computer.place)


def test_the_owners_other_missing_worktrees_are_never_pruned(computer, tmp_path):
    """Should-fix 10: only the night copy's own entry is ever taken out."""
    gone = tmp_path / "an-old-worktree"
    fakes.git(computer.root, "worktree", "add", "-q", "--detach", str(gone), "main")
    shutil.rmtree(gone)
    assert computer.on() == 0
    (computer.place.copy / ".git").unlink()
    assert computer.night() == 0
    assert computer.off() == 0
    assert str(gone) in fakes.git(computer.root, "worktree", "list")


def test_on_and_off_need_a_terminal_and_take_no_root(computer, capsys):
    """Should-fix 4: as `make db-reset`; and the agent check is the script's own repo's, never one --root names."""
    assert computer.on(tty=False) == 2 and "terminal" in capsys.readouterr().err
    assert not computer.place.plist.exists()
    for command in ("on", "off"):
        assert schedule.main([command, "--root", str(computer.root)], here=computer.root, tty=True) == 2
    assert not computer.place.plist.exists()


def test_a_real_agent_is_told_apart_and_a_missing_test_refuses(computer, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "by_agent", Computer.real_by_agent)
    monkeypatch.setenv("CLAUDECODE", "1")
    assert computer.on() == 2 and "coding agent started this" in capsys.readouterr().err
    monkeypatch.delenv("CLAUDECODE")
    (computer.root / "tools/db_reset.py").unlink()
    assert computer.on() == 2 and "can't tell" in capsys.readouterr().err
    assert not computer.place.plist.exists()


def test_one_night_run_for_a_repo_whatever_folder_turns_it_on(computer, tmp_path):
    """Should-fix 5: an agent's worktree sees the repo's night run, and turning it on there is the same one."""
    other = tmp_path / "shop-agent-work"
    fakes.git(computer.root, "worktree", "add", "-q", "-b", "agent-work", str(other), "main")
    assert schedule.Place.of(other) == computer.place
    assert computer.on(here=other) == 0
    assert computer.on() == 0
    assert [p.name for p in (computer.home / "Library/LaunchAgents").iterdir()] == [computer.place.plist.name]
    assert not (other / ".rekha/nightly").exists()
    computer.night()
    said = schedule.finding(schedule.Place.of(other), NOW.date(), True)
    assert said is not None and "passed" in said[0]


def test_on_and_off_wait_for_a_run_that_is_going(computer, capsys):
    """Should-fix 6."""
    assert computer.on() == 0
    with schedule.locked(computer.place) as got:
        assert got
        assert computer.off() == 1 and computer.on() == 1
    assert "going now" in capsys.readouterr().err
    assert computer.place.plist.exists()


def test_a_run_stopped_by_the_scheduler_stops_what_it_started_and_says_so(computer):
    """Should-fix 6: launchd's bootout or a logout sends SIGTERM."""
    assert computer.on() == 0
    computer.tell(**{"nightly-term": os.getpid()})
    started = datetime.datetime.now()
    assert computer.night() == 1
    assert datetime.datetime.now() - started < datetime.timedelta(seconds=30)
    last = json.loads(computer.place.last.read_text())
    assert last["result"] == "broke off" and "stopped" in last["said"]
    child = int((computer.state / "child.pid").read_text())  # second review: what the step started is stopped
    assert gone(child), f"process {child}, started by the stopped step, is still running"


def test_a_missing_copy_is_said_at_once_and_truly(computer, capsys):
    """Should-fix 7: the scheduler starts the copy's own script, so nothing makes a missing copy again by itself."""
    assert computer.on() == 0
    computer.night()
    shutil.rmtree(computer.place.copy)
    schedule.main(["status"], here=computer.root, now=NOW)
    out = capsys.readouterr().out
    assert "next run makes it again" not in out and "make nightly-on" in out
    said = schedule.finding(computer.place, NOW.date(), True)
    assert said is not None and "copy" in said[0] and "make nightly-on" in said[1]


def test_the_scheduler_path_holds_nothing_from_the_owners_folder(computer, monkeypatch, tmp_path):
    """Should-fix 8: an activated .venv, a direnv folder or the pinned pnpm would tie the night run to this folder."""
    venv, own, tools = computer.root / ".venv/bin", computer.root / "bin", tmp_path / "rekha-tools/bin"
    other = tmp_path / "shop-agent-work"
    fakes.git(computer.root, "worktree", "add", "-q", "-b", "agent-work", str(other), "main")
    for folder in (venv, own, tools, other / "bin"):
        folder.mkdir(parents=True)
    monkeypatch.setenv("VIRTUAL_ENV", str(venv.parent))
    monkeypatch.setenv("REKHA_TOOLS_PATH", str(tools))
    monkeypatch.setenv(
        "PATH", os.pathsep.join([str(venv), str(own), str(tools), str(other / "bin"), os.environ["PATH"]])
    )
    assert computer.on() == 0
    path = plistlib.loads(computer.place.plist.read_bytes())["EnvironmentVariables"]["PATH"].split(os.pathsep)
    assert not {str(venv), str(own), str(tools), str(other / "bin")} & set(path)
    assert str(computer.bin) in path


def test_a_crontab_is_kept_byte_for_byte(linux):
    """Should-fix 9: other line ends and bytes that aren't UTF-8 stay as they were."""
    table = b"# caf\xe9 in latin-1\n0 1 * * * a\rb\n0 2 * * * c\x0bd\n"
    (linux.state / "crontab").write_bytes(table)
    assert linux.on() == 0
    assert (linux.state / "crontab").read_bytes().startswith(table)
    assert linux.off() == 0
    assert (linux.state / "crontab").read_bytes() == table


def test_a_folder_with_a_control_character_in_its_path_is_refused(tmp_path, monkeypatch, capsys):
    with pytest.raises(schedule.NightError, match="character"):
        schedule.plain_path(Path("/a/shop\nb"))
    odd = Computer(tmp_path, monkeypatch, repo_name="shop\nb")  # second review: through `make nightly-on` itself
    assert odd.on() == 1
    assert "character" in capsys.readouterr().err
    assert not list((odd.home / "Library/LaunchAgents").glob("*.plist")) and not odd.asked("launchctl")
    assert not odd.place.copy.exists()


@pytest.mark.parametrize(
    "variable",
    ["GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"],
)
def test_the_owners_git_variables_never_reach_the_copys_git(computer, monkeypatch, variable):
    """Second review: a variable git reads its folder from (set in the owner's shell, or by a hook) would have the
    refresh rewrite the owner's index or tree."""
    (computer.root / "owner-only.txt").write_text("x\n")
    fakes.git(computer.root, "add", "owner-only.txt")
    fakes.git(computer.root, "commit", "-q", "-m", "owner work")  # the owner's branch is not main
    assert computer.on() == 0
    before = computer.owners_side()
    value = {
        "GIT_INDEX_FILE": computer.root / ".git/index",
        "GIT_DIR": computer.root / ".git",
        "GIT_WORK_TREE": computer.root,
        "GIT_OBJECT_DIRECTORY": computer.root / "nowhere",
        "GIT_CONFIG_PARAMETERS": "'core.worktree'='" + str(computer.root) + "'",
        "GIT_CONFIG_COUNT": "1",
    }[variable]
    monkeypatch.setenv(variable, str(value))
    if variable == "GIT_CONFIG_COUNT":
        monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.worktree")
        monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(computer.root))
    on, night = computer.on(), computer.night()
    for name in (variable, "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"):
        monkeypatch.delenv(name, raising=False)
    assert computer.owners_side() == before
    assert (computer.root / "README.md").read_text() == "the shop, half rewritten\n"
    assert on == 0 and night == 0


def test_the_cleaned_environment_holds_no_git_location(monkeypatch):
    for name in ("GIT_DIR", "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG_KEY_3"):
        monkeypatch.setenv(name, "/somewhere")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", "/somewhere")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "kept")
    env = schedule.clean_env()
    assert not [k for k in env if k in schedule.GIT_PLACES or k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]
    assert "GIT_CEILING_DIRECTORIES" not in env and env["GIT_AUTHOR_NAME"] == "kept"


def test_a_copy_that_is_a_link_is_never_followed(computer, capsys):
    """Second review: .rekha/nightly/<copy> made a link to the owner's folder: nothing is loaded or run through it,
    nothing crashes, and off takes away the link, never what it points to."""
    assert computer.on() == 0
    schedule.remove_copy(computer.place)
    computer.place.copy.symlink_to(computer.root)
    before = computer.owners_side()
    computer.said.write_text("")
    computer.night()
    assert computer.owners_side() == before and (computer.root / "tools/health/schedule.py").is_file()
    assert not list(computer.root.rglob("__pycache__"))
    assert all(r["cwd"] != str(computer.root) for r in map(json.loads, computer.said.read_text().splitlines()))
    if computer.place.copy.is_symlink():
        computer.place.copy.unlink()
    else:
        schedule.remove_copy(computer.place)  # the run made the copy again, a folder of its own
    computer.place.copy.symlink_to(computer.root)  # and off, with the link in place
    computer.said.write_text("")
    assert computer.off() == 0
    out = capsys.readouterr()
    assert "Traceback" not in out.err and not computer.place.copy.is_symlink() and not computer.place.copy.exists()
    assert computer.owners_side() == before and (computer.root / "tools/health/schedule.py").is_file()
    assert not list(computer.root.rglob("__pycache__")) and not computer.docker()


def test_on_and_off_say_a_file_error_in_plain_words(computer, monkeypatch, capsys):
    def broken(place, now):
        raise PermissionError(13, "Permission denied", str(place.night))

    monkeypatch.setattr(schedule, "turn_on", broken)
    assert computer.on() == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and "Permission denied" in err and "nightly-on" in err


def test_health_says_a_run_is_going_while_it_is(computer):
    """Should-fix 11."""
    assert computer.on() == 0
    computer.place.made()
    schedule.write_json(computer.place.last, {"started": schedule.stamp(NOW), "result": "running", "log": "x.log"})
    said = schedule.finding(computer.place, NOW.date(), True, NOW)
    assert said is not None and "going now" in said[0] and "ask your agent" not in said[1]
    later = NOW + datetime.timedelta(hours=schedule.BROKE_OFF_HOURS + 1)  # still "running": it ended without a word
    said = schedule.finding(computer.place, later.date(), True, later)
    assert said is not None and "going now" not in said[0] and "without a result" in said[0]
