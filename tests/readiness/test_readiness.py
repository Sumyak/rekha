"""The readiness score of a repo Rekha didn't set up: `rekha health --repo <path>` (plans/v0.1/readiness.md, R100).

Read only: it writes nothing, starts no program and loads nothing from the repo. The fixture repos are made up
(tests/fixtures/readiness/README.md); each test copies one, puts it in git, makes it read-only, then scores it.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from rekha import ROOT
from rekha.cli import main

FIXTURES = ROOT / "tests/fixtures/readiness"
NAMES = ("bare-js", "decent-js", "django-react", "secret")
FAKE_KEY = "AKIA" + "FAKE" * 4  # the shape of a cloud access key id, and plainly not one
GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=repo, env=GIT_ENV, capture_output=True, text=True, check=True)
    return done.stdout


def copy_fixture(name: str, dest: Path, *, in_git: bool = True) -> Path:
    shutil.copytree(FIXTURES / name, dest)
    for path in sorted(dest.rglob("dot-*")):
        path.rename(path.with_name("." + path.name[len("dot-") :]))
    for path in dest.rglob("*"):
        if path.is_file() and "__FAKE_KEY__" in (text := path.read_text(encoding="utf-8")):
            path.write_text(text.replace("__FAKE_KEY__", FAKE_KEY), encoding="utf-8")
    if in_git:
        git(dest, "init", "-q", "-b", "main")
        git(dest, "add", "-A")
    return dest


def read_only(root: Path) -> None:
    for folder, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(folder, name)
            if not os.path.islink(path):
                os.chmod(path, stat.S_IMODE(os.lstat(path).st_mode) & ~0o222)
        os.chmod(folder, 0o555)


def writable(root: Path) -> None:
    for folder, _dirs, files in os.walk(root):
        os.chmod(folder, 0o755)
        for name in files:
            path = os.path.join(folder, name)
            if not os.path.islink(path):
                os.chmod(path, 0o644)


@pytest.fixture
def repo_of(tmp_path: Path) -> Iterator[object]:
    """repo_of(name) -> a read-only copy of the fixture, in git."""
    made: list[Path] = []

    def make(name: str, *, in_git: bool = True, folder: str = "work") -> Path:
        dest = copy_fixture(name, tmp_path / folder / name, in_git=in_git)
        read_only(dest)
        made.append(dest)
        return dest

    yield make
    for dest in made:
        writable(dest)


def snapshot(root: Path) -> dict[str, tuple[object, ...]]:
    """Every file and folder under root, `.git` included: its kind, mode, size, time and bytes (or link target)."""
    seen: dict[str, tuple[object, ...]] = {}
    for folder, dirs, files in os.walk(root):
        for name in [*dirs, *files]:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            rel = os.path.relpath(path, root)
            if stat.S_ISLNK(st.st_mode):
                seen[rel] = ("link", os.readlink(path))
            elif stat.S_ISREG(st.st_mode):
                with open(path, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
                seen[rel] = ("file", st.st_mode, st.st_size, st.st_mtime_ns, digest)
            else:
                seen[rel] = ("other", st.st_mode, st.st_mtime_ns)
    return seen


def score(repo: Path, capsys: pytest.CaptureFixture[str], *, as_json: bool = True) -> tuple[int, object, str]:
    code = main(["health", "--repo", str(repo), *(["--json"] if as_json else [])])
    out, err = capsys.readouterr()
    return code, (json.loads(out) if as_json and code == 0 else out), err


def by_id(report: object) -> dict[str, dict[str, object]]:
    assert isinstance(report, dict)
    return {f["id"]: f for f in report["findings"]}


# --- what it finds -------------------------------------------------------------------------------------------------


def test_a_bare_repo_is_not_guarded_and_each_gap_has_its_fix(repo_of, capsys):
    code, report, _ = score(repo_of("bare-js"), capsys)
    assert code == 0
    assert isinstance(report, dict) and report["level"] == 0 and report["kind"] == "readiness"
    found = by_id(report)
    for id_ in ("guards.instructions", "guards.deny-secrets", "guards.agent-hooks", "guards.ci"):
        assert found[id_]["status"] == "fail" and found[id_]["level"] == 1, id_
    # The npm placeholder ("no test specified") is no test command; no lockfile beside package.json.
    assert found["verify.test-command"]["status"] == "fail"
    assert found["verify.lockfiles"]["status"] == "fail" and found["verify.lockfiles"]["where"] == "package.json"
    assert found["knowledge.readme"]["status"] == "fail" and found["knowledge.readme"]["level"] == 3
    assert "guards.claude-reads" not in found or found["guards.claude-reads"]["status"] == "na"


def test_a_well_kept_repo_reaches_level_3_with_nothing_failing(repo_of, capsys):
    code, report, _ = score(repo_of("decent-js"), capsys)
    assert code == 0 and isinstance(report, dict)
    failing = [f for f in report["findings"] if f["status"] in ("fail", "unknown")]
    assert failing == [] and report["level"] == 3
    assert report["areas"]["guards"]["passed"] == report["areas"]["guards"]["applicable"] > 0


def test_a_stack_with_no_pack_says_what_it_could_not_check(repo_of, capsys):
    code, report, _ = score(repo_of("bare-js"), capsys)
    assert isinstance(report, dict)
    (js,) = report["stacks"]
    assert js["name"] == "JavaScript" and js["pack"] is None and js["found"] == ["package.json"]
    assert js["not_checked"] and any("lint" in item for item in js["not_checked"])
    code, text, _ = score(repo_of("bare-js", folder="again"), capsys, as_json=False)
    assert isinstance(text, str)
    assert "JavaScript (package.json): no Rekha pack for it yet, so these weren't checked:" in text
    assert "This score doesn't cover:" in text and "nothing in the repo is run" in text


def test_the_matching_pack_adds_its_own_checks(repo_of, capsys):
    code, report, _ = score(repo_of("django-react"), capsys)
    assert code == 0 and isinstance(report, dict)
    assert {s["name"]: s["pack"] for s in report["stacks"]} == {"JavaScript": "django-react", "Python": "django-react"}
    assert all(s["not_checked"] == [] for s in report["stacks"])
    found = by_id(report)
    assert found["django-react.types-backend"]["status"] == "fail" and found["django-react.types-backend"]["level"] == 2
    for passed in ("django-react.lint-backend", "django-react.types-frontend", "django-react.lint-frontend"):
        assert passed not in found, passed
    assert found["django-react.migrations-ci"]["status"] == "fail"


def test_an_environment_file_and_a_key_in_git_are_found_and_the_key_is_never_shown(repo_of, capsys):
    repo = repo_of("secret")
    code, report, _ = score(repo, capsys)
    assert isinstance(report, dict)
    found = by_id(report)
    assert found["security.env-files"]["status"] == "fail" and found["security.env-files"]["where"] == ".env"
    assert found["security.secrets"]["status"] == "fail" and found["security.secrets"]["where"] == "config/keys.js:2"
    assert found["security.env-ignored"]["status"] == "fail"
    code, text, _ = score(repo, capsys, as_json=False)
    for shown in (json.dumps(report), str(text)):
        assert FAKE_KEY not in shown and "made-up-not-a-real-token" not in shown


def test_an_example_env_file_and_an_ignored_one_are_not_environment_files_in_git(repo_of, capsys):
    repo = repo_of("decent-js")
    assert (repo / ".env").is_file()  # there, ignored, so not in git
    assert ".env.example" in git(repo, "ls-files").split()
    code, report, _ = score(repo, capsys)
    assert "security.env-files" not in by_id(report)


# --- it changes nothing, runs nothing, loads nothing ------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_nothing_in_the_repo_is_written(tmp_path, capsys, name):
    """A writable copy, so a write would land (and a swallowed error hide nothing): every byte, mode and time of every
    file, `.git` included, is the same after."""
    repo = copy_fixture(name, tmp_path / name)
    before = snapshot(repo)
    for as_json in (True, False):
        code, _, _ = score(repo, capsys, as_json=as_json)
        assert code == 0
    assert snapshot(repo) == before


class Refusals:
    """Once armed, every way Python starts another program fails, and is recorded."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch):
        self.monkeypatch = monkeypatch
        self.tried: list[str] = []

    def _refuse(self, name: str):
        def refused(*args: object, **kwargs: object) -> object:
            self.tried.append(name)
            raise AssertionError(f"readiness started a program ({name})")

        return refused

    def arm(self) -> None:
        self.monkeypatch.setattr(subprocess, "Popen", self._refuse("subprocess.Popen"))
        names = ("system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp", "execv", "execve", "execvp")
        for name in (*names, "spawnv", "spawnve", "spawnvp", "spawnl", "execl", "execlp", "execvpe"):
            if hasattr(os, name):
                self.monkeypatch.setattr(os, name, self._refuse(f"os.{name}"))


@pytest.fixture
def no_programs(monkeypatch: pytest.MonkeyPatch) -> Refusals:
    return Refusals(monkeypatch)


@pytest.mark.parametrize("name", NAMES)
def test_no_program_is_started_and_no_module_is_loaded_from_the_repo(repo_of, capsys, no_programs, name):
    repo = repo_of(name)
    loaded = set(sys.modules)
    no_programs.arm()
    code, report, err = score(repo, capsys)
    assert code == 0, err
    assert no_programs.tried == []
    for mod in set(sys.modules) - loaded:
        where = getattr(sys.modules[mod], "__file__", None) or ""
        assert not where.startswith(str(repo)), (mod, where)


def test_a_git_config_that_would_run_a_program_is_never_used(tmp_path, capsys, no_programs):
    """git would run `core.fsmonitor` on a status; readiness runs no git, so a planted one never runs."""
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    marker = tmp_path / "ran"
    git(repo, "config", "core.fsmonitor", f"touch {marker}")
    git(repo, "config", "core.hooksPath", str(tmp_path / "hooks"))
    no_programs.arm()
    code, report, _ = score(repo, capsys)
    assert code == 0 and not marker.exists() and no_programs.tried == []


def test_a_link_is_never_read_through_and_a_fifo_never_opened(tmp_path, capsys):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    outside = tmp_path / "outside.js"
    outside.write_text(f'export const key = "{FAKE_KEY}";\n', encoding="utf-8")
    (repo / "src/linked.js").symlink_to(outside)
    (repo / "src/pipe.js").write_text("export const pipe = 1;\n", encoding="utf-8")
    git(repo, "add", "-A")
    (repo / "src/pipe.js").unlink()
    os.mkfifo(repo / "src/pipe.js")  # in git as a file, a FIFO in the folder: opening it would wait for ever

    def too_long(signum: int, frame: object) -> None:
        raise AssertionError("readiness waited on a FIFO")

    old = signal.signal(signal.SIGALRM, too_long)
    signal.alarm(20)
    try:
        code, report, _ = score(repo, capsys)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
    assert code == 0
    assert "security.secrets" not in by_id(report)


# --- the same every time ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_the_report_is_the_same_twice_and_from_another_folder(repo_of, capsys, name):
    first, second = repo_of(name, folder="one"), repo_of(name, folder="two-elsewhere")
    for as_json in (True, False):
        runs = [score(first, capsys, as_json=as_json), score(first, capsys, as_json=as_json)]
        runs.append(score(second, capsys, as_json=as_json))
        assert [code for code, _, _ in runs] == [0, 0, 0]
        outs = [out for _, out, _ in runs]
        assert outs[0] == outs[1] == outs[2]
        text = json.dumps(outs[0]) if as_json else str(outs[0])
        assert str(first.parent) not in text and str(Path.home()) not in text


@pytest.mark.parametrize("name", NAMES)
def test_findings_are_worst_first_and_each_has_one_fix(repo_of, capsys, name):
    code, report, _ = score(repo_of(name), capsys)
    assert isinstance(report, dict)
    order = ("fail", "unknown", "info", "na")
    keys = [(order.index(f["status"]), f["level"] if f["level"] is not None else 99) for f in report["findings"]]
    assert keys == sorted(keys)
    for f in report["findings"]:
        assert isinstance(f["fix"], str) and f["fix"].strip() and "\n" not in f["fix"], f
        assert f["what"].strip() and f["where"].strip(), f


def test_the_text_report_puts_the_level_and_what_it_does_not_cover_first(repo_of, capsys):
    code, text, _ = score(repo_of("bare-js"), capsys, as_json=False)
    lines = str(text).splitlines()
    assert lines[0] == "Readiness of bare-js: level 0, not guarded yet. Read only: nothing here was changed or run."
    assert lines[1].startswith("Level 1 (Guarded): not reached, ")
    assert "Failing" in lines and lines.index("Failing") < len(lines) - 1
    assert (
        lines[-1] == "Next: `/rekha:adopt` sets this repo up beside what it has, and keeps today's gaps from growing."
    )
    failing = lines[lines.index("Failing") + 1]
    assert " — " in failing and ". Fix: " in failing


# --- git, read by Rekha itself ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["2", "3", "4"])
def test_the_index_is_read_as_git_lists_it(tmp_path, version):
    from rekha.readiness.files import tracked_files

    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    (repo / "src/ünïcode name.js").write_text("export const u = 1;\n", encoding="utf-8")
    git(repo, "add", "src/ünïcode name.js")
    if version == "3":
        (repo / "src/later.js").write_text("export const later = 1;\n", encoding="utf-8")
        git(repo, "add", "-N", "src/later.js")  # intent to add: an extended entry, so git writes version 3
    git(repo, "update-index", "--index-version", version)
    assert int.from_bytes((repo / ".git/index").read_bytes()[4:8], "big") == int(version)
    assert sorted(tracked_files(repo).paths) == sorted(git(repo, "-c", "core.quotepath=off", "ls-files").splitlines())


def test_a_worktree_reads_its_own_index(tmp_path, capsys):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "start")
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", str(other))
    (other / "notes.md").write_text("made up\n", encoding="utf-8")
    git(other, "add", "notes.md")
    from rekha.readiness.files import tracked_files

    assert "notes.md" in tracked_files(other).paths and "notes.md" not in tracked_files(repo).paths


def test_an_index_that_cannot_be_read_is_couldnt_be_checked_not_a_pass(tmp_path, capsys):
    repo = copy_fixture("secret", tmp_path / "secret")
    (repo / ".git/index").write_bytes(b"DIRC\x00\x00\x00\x63garbage")
    code, report, _ = score(repo, capsys)
    assert code == 0 and isinstance(report, dict)
    found = by_id(report)
    assert found["security.env-files"]["status"] == "unknown"
    assert found["security.secrets"]["status"] == "unknown"
    assert report["level"] == 0


def test_a_folder_that_is_not_a_git_repo_is_read_as_it_is(tmp_path, capsys):
    repo = copy_fixture("decent-js", tmp_path / "decent-js", in_git=False)
    code, report, _ = score(repo, capsys)
    assert code == 0
    assert by_id(report)["knowledge.git"]["status"] == "info"


# --- where it doesn't go ---------------------------------------------------------------------------------------------


def test_a_rekha_repo_takes_the_normal_health_path(capsys):
    """Only when this computer recorded it as the owner's (the third review: rekha.owned); else nothing runs."""
    from rekha import owned

    rendered = ROOT / "evals/profiles/prototype-low/expected"
    before = snapshot(rendered)
    code = main(["health", "--repo", str(rendered)])
    out, err = capsys.readouterr()
    assert code == 4 and out == "" and "health --mine" in err and "make health" not in err
    owned.record(rendered)
    code = main(["health", "--repo", str(rendered)])
    out, err = capsys.readouterr()
    assert code == 2 and out == ""
    assert "set up by Rekha" in err and "make health" in err
    assert snapshot(rendered) == before


def test_an_unfinished_interview_is_sent_to_init(tmp_path, capsys):
    from rekha import owned

    (tmp_path / ".rekha").mkdir()
    (tmp_path / ".rekha/profile.draft.json").write_text("{}\n", encoding="utf-8")
    owned.record(tmp_path)
    code = main(["health", "--repo", str(tmp_path)])
    out, err = capsys.readouterr()
    assert code == 2 and "/rekha:init" in err


def test_a_folder_that_is_not_there_is_a_usage_error(tmp_path, capsys):
    assert main(["health", "--repo", str(tmp_path / "nope")]) == 2
    assert "isn't a folder" in capsys.readouterr().err


def test_rekhas_own_repo_scores(capsys, no_programs):
    """Smoke: Rekha's own repo, which Rekha didn't render."""
    no_programs.arm()
    code, report, err = score(ROOT, capsys)
    assert code == 0, err
    assert isinstance(report, dict) and report["level"] in (0, 1, 2, 3)
    assert {s["name"] for s in report["stacks"]} >= {"Python"}
    assert no_programs.tried == []


# --- a pack's own checks are data ------------------------------------------------------------------------------------


def test_the_django_react_pack_declares_its_readiness_checks():
    from rekha.pack import load_pack

    pack = load_pack(ROOT, "django-react")
    assert pack.readiness_stacks == ["Python", "JavaScript"]
    assert {c.id for c in pack.readiness} >= {"lint-backend", "types-backend", "lint-frontend", "types-frontend"}
    assert all(c.level in (1, 2, 3) and c.any_of and c.fix and c.what and c.where for c in pack.readiness)


@pytest.mark.parametrize(
    "entry",
    [
        {"id": "x", "level": 4, "what": "w", "where": "x", "fix": "f", "any_of": [{"file": "a"}]},
        {"id": "x", "level": 2, "what": "w", "where": "x", "fix": "f", "any_of": []},
        {"id": "x", "level": 2, "what": "w", "where": "x", "fix": "f", "any_of": [{"file": "a", "has": "b"}]},
        {"id": "x", "level": 2, "what": "", "where": "x", "fix": "f", "any_of": [{"file": "a"}]},
        {"id": "x", "level": 2, "what": "w", "where": "x", "fix": "f", "any_of": [{"file": "a"}], "extra": 1},
    ],
)
def test_a_wrong_readiness_entry_is_refused(entry):
    from rekha.pack import PackError, parse_readiness

    with pytest.raises(PackError):
        parse_readiness({"readiness": {"stacks": ["Python"], "check": [entry]}}, Path("pack.toml"))


@pytest.mark.parametrize(
    "rel", ["prod.env", ".ENV", ".env.d/prod", "backend/live settings.env", ".envs/.production/db"]
)
def test_an_environment_file_under_an_odd_name_is_found_as_make_health_finds_it(tmp_path, capsys, rel):
    repo = copy_fixture("bare-js", tmp_path / "bare-js")  # no .env of its own: `.ENV` is `.env` on a Mac
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text("SHOP_DB=postgres://shop:made-up-words@db.example.invalid/shop\n", encoding="utf-8")
    git(repo, "add", "-f", rel)
    code, report, _ = score(repo, capsys)
    f = by_id(report)["security.env-files"]
    assert f["status"] == "fail" and f["where"] == rel and "made-up-words" not in json.dumps(report)
    assert " " not in rel or f"'{rel}'" in str(f["fix"])  # the command in the fix can be pasted
