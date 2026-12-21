"""R100, the independent review: what a hostile `.git` or an odd but honest repo did to the readiness score.

Each test here failed on the first build (e0440bd) and passes now. The repos are made up; the hostile indexes are
written byte by byte, as git's index format (Documentation/gitformat-index) lays them out.
"""

from __future__ import annotations

import json
import os
import signal
import struct
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from rekha.readiness import checks, files, score
from rekha.readiness.files import Folder, IndexUnreadable, read_index, tracked_files
from rekha.readiness.report import as_json, as_text
from tests.readiness.test_readiness import FAKE_KEY, copy_fixture, git

# --- a hand-made index -----------------------------------------------------------------------------------------------


def varint(value: int) -> bytes:
    """git's offset number (varint.c, encode_varint)."""
    out = [value & 0x7F]
    value >>= 7
    while value:
        value -= 1
        out.insert(0, 0x80 | (value & 0x7F))
        value >>= 7
    return bytes(out)


def entry(name: bytes, *, version: int = 2, strip: int = 0, mode: int = 0o100644, hash_size: int = 20) -> bytes:
    fixed = b"\0" * 24 + struct.pack(">I", mode) + b"\0" * 12 + b"\0" * hash_size
    fixed += struct.pack(">H", min(len(name), 0xFFF))
    if version == 4:
        return fixed + varint(strip) + name + b"\0"
    raw = fixed + name
    return raw + b"\0" * (((len(raw) + 8) & ~7) - len(raw))


def index(names: list[bytes], *, version: int = 2, count: int | None = None, tail: bytes = b"") -> bytes:
    body = b"DIRC" + struct.pack(">II", version, len(names) if count is None else count)
    return body + b"".join(entry(n, version=version) for n in names) + tail + b"\0" * 20


def plant_index(repo: Path, data: bytes) -> None:
    (repo / ".git").mkdir(exist_ok=True)
    (repo / ".git/index").write_bytes(data)


def report_of(repo: Path) -> dict[str, object]:
    return json.loads(as_json(score(repo)))


def ids(report: dict[str, object]) -> dict[str, dict[str, object]]:
    findings = report["findings"]
    assert isinstance(findings, list)
    return {f["id"]: f for f in findings}


@contextmanager
def within(seconds: int) -> Iterator[None]:
    def too_long(signum: int, frame: object) -> None:
        raise AssertionError(f"took longer than {seconds} s")

    old = signal.signal(signal.SIGALRM, too_long)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


# --- MUST-FIX 2: a path in the index never leaves the repo ---------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        b"../outside/creds.js",
        b"sub/../../outside/creds.js",
        b"OUTSIDE_ABS",  # replaced by the absolute path below
        b"./creds.js",
        b"a//creds.js",
        b"",
        b".git/config",
        b".GIT/hooks/pre-commit",
        b"sub/.Git/x",
        b"sub/.",
        b"sub/..",
    ],
)
def test_an_index_path_outside_the_repo_is_never_read(tmp_path, bad):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "creds.js").write_text(f'export const key = "{FAKE_KEY}";\n', encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "ok.js").write_text("export const ok = 1;\n", encoding="utf-8")
    if bad == b"OUTSIDE_ABS":
        bad = os.fsencode(outside / "creds.js")
    plant_index(repo, index(sorted([bad, b"ok.js"])))
    tracked = tracked_files(repo)
    assert tracked.paths == ["ok.js"] and tracked.skipped == 1
    report = report_of(repo)
    text = json.dumps(report) + as_text(score(repo))
    assert "security.secrets" not in ids(report)
    assert str(tmp_path) not in text and FAKE_KEY not in text
    assert ids(report)["knowledge.index-paths"]["status"] == "info"


def test_a_folder_that_is_a_link_is_never_read_through(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keys.js").write_text(f'export const key = "{FAKE_KEY}";\n', encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "linked").symlink_to(outside, target_is_directory=True)
    plant_index(repo, index([b"linked/keys.js"]))  # git never writes this; a hand-made index can
    assert "security.secrets" not in ids(report_of(repo))


# --- SHOULD-FIX: a hostile .git ends in "couldn't be checked", quickly, never in a traceback -------------------------


@pytest.mark.parametrize("version", ["2", "4"])
def test_every_cut_of_a_real_index_is_unreadable_or_read_never_a_crash(tmp_path, version):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    git(repo, "update-index", "--index-version", version)
    data = (repo / ".git/index").read_bytes()
    for cut in range(len(data)):
        try:
            read_index(data[:cut])
        except IndexUnreadable:
            pass


@pytest.mark.parametrize(
    "data",
    [
        index([b"a"], count=2**31),  # far more entries than bytes
        index([b"a"], version=4)[:12] + entry(b"a", version=4)[:62] + b"\xff" * 40 + b"\0" * 20,  # endless varint
        index([b"a"], version=4)[:12] + entry(b"a", version=4)[:62] + varint(10**12) + b"a\0" + b"\0" * 20,
        index([b"x" * 5000]),  # a name longer than any path
        index([b"a"], tail=b"TREE" + struct.pack(">I", 2**31)),  # an extension longer than the file
    ],
)
def test_a_hostile_index_is_unreadable_not_a_crash(data):
    with within(5), pytest.raises(IndexUnreadable):
        read_index(data)


def test_a_v4_name_that_grows_past_the_limit_is_unreadable():
    names = [b"a" * 4000]
    body = entry(names[0], version=4) + entry(b"b" * 200, version=4, strip=0)
    data = b"DIRC" + struct.pack(">II", 4, 2) + body + b"\0" * 20
    with pytest.raises(IndexUnreadable):
        read_index(data)


def test_an_index_past_the_size_cap_is_couldnt_be_checked(tmp_path, monkeypatch):
    repo = copy_fixture("secret", tmp_path / "secret")
    monkeypatch.setattr(files, "MAX_INDEX", 64)
    tracked = tracked_files(repo)
    assert tracked.error is not None and "too big" in tracked.error
    assert ids(report_of(repo))["security.env-files"]["status"] == "unknown"


def test_a_git_config_full_of_newlines_is_read_quickly(tmp_path):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    with open(repo / ".git/config", "a", encoding="utf-8") as fh:
        fh.write("\n" * 900_000)
    with within(10):
        assert tracked_files(repo).error is None


def test_a_sha256_repo_is_read_as_git_lists_it(tmp_path):
    repo = tmp_path / "sha"
    repo.mkdir()
    try:
        git(repo, "init", "-q", "--object-format=sha256")
    except Exception:
        pytest.skip("this git can't make a sha256 repo")
    (repo / "a.js").write_text("1\n", encoding="utf-8")
    (repo / "b/c.js").parent.mkdir()
    (repo / "b/c.js").write_text("2\n", encoding="utf-8")
    git(repo, "add", "-A")
    assert tracked_files(repo).paths == git(repo, "ls-files").split()


def test_a_real_split_index_is_couldnt_be_checked(tmp_path):
    repo = copy_fixture("secret", tmp_path / "secret")
    git(repo, "update-index", "--split-index")
    assert "split" in (tracked_files(repo).error or "")
    assert ids(report_of(repo))["security.env-files"]["status"] == "unknown"


def test_a_real_sparse_index_is_couldnt_be_checked(tmp_path):
    repo = copy_fixture("django-react", tmp_path / "dr")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "start")
    git(repo, "sparse-checkout", "init", "--cone", "--sparse-index")
    git(repo, "sparse-checkout", "set", "frontend")
    assert "sparse" in (tracked_files(repo).error or "")


@pytest.mark.parametrize("name", [".claude/settings.json", "package.json"])
def test_deeply_nested_json_is_a_finding_not_a_crash(tmp_path, name):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    (repo / name).write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")
    git(repo, "add", "-A")
    report = report_of(repo)
    assert isinstance(report["level"], int)


def test_many_named_paths_and_many_files_are_checked_quickly_and_reported_briefly(tmp_path):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    (repo / "AGENTS.md").write_text("".join(f"- `gone/{n}.md`\n" for n in range(30_000)), encoding="utf-8")
    many = repo / "many"
    many.mkdir()
    for n in range(3000):
        (many / f"{n}.js").write_text("1\n", encoding="utf-8")
    git(repo, "add", "-A")
    start = time.monotonic()
    report = report_of(repo)
    assert time.monotonic() - start < 20
    paths = [f for f in report["findings"] if f["id"] == "rulebook.paths"]  # type: ignore[index]
    assert 1 < len(paths) <= checks.MAX_PATH_FINDINGS + 1
    assert any("more" in str(f["what"]) for f in paths)


def test_the_secret_scan_keeps_no_text_and_counts_bytes(tmp_path, monkeypatch):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    (repo / "wide.txt").write_text("é" * 1000 + "\n", encoding="utf-8")  # 2000 bytes, 1001 characters
    git(repo, "add", "-A")
    monkeypatch.setattr(checks, "MAX_SCANNED_BYTES", 1500)
    folder = Folder(repo)
    monkeypatch.setattr(folder, "paths", ["wide.txt", "src/server.js"])
    got = checks.secrets(folder)
    assert [f.status for f in got] == ["unknown"]
    assert folder.cached() == 0


def test_a_scan_cut_short_is_couldnt_be_checked_and_said_at_the_top(tmp_path, monkeypatch):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    monkeypatch.setattr(checks, "MAX_SCANNED", 1)
    report = score(repo)
    assert ids(json.loads(as_json(report)))["security.secrets"]["status"] == "unknown"
    top = as_text(report).split("\n\n")[0]
    assert "secret scan stopped" in top


def test_what_the_secret_scan_cannot_see_is_said_at_the_top(tmp_path):
    top = as_text(score(copy_fixture("decent-js", tmp_path / "decent-js"))).split("\n\n")[0]
    for gap in ("older commits", "files git ignores", "shape", "first 1 MiB"):
        assert gap in top, gap


def test_a_fifo_or_device_is_never_opened(tmp_path, monkeypatch):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    (repo / "src/server.js").unlink()
    os.mkfifo(repo / "src/server.js")
    opened: list[str] = []
    real = os.open

    def spy(path: object, *args: object, **kwargs: object) -> int:
        opened.append(os.fspath(path))  # type: ignore[arg-type]
        return real(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", spy)
    score(repo)
    assert not any(p.endswith("src/server.js") for p in opened)


def test_a_score_that_runs_out_of_time_says_so(tmp_path, monkeypatch):
    repo = copy_fixture("decent-js", tmp_path / "decent-js")
    import rekha.readiness as readiness

    monkeypatch.setattr(readiness, "TIME_BUDGET_S", 0.0)
    report = score(repo)
    data = json.loads(as_json(report))
    assert data["level"] == 0
    assert any(f["status"] == "unknown" and "time" in f["what"] for f in data["findings"])
    assert "ran out of time" in as_text(report).split("\n\n")[0]


# --- false passes ----------------------------------------------------------------------------------------------------


def repo_with(tmp_path: Path, name: str, contents: dict[str, str]) -> Path:
    repo = tmp_path / name
    repo.mkdir()
    for rel, text in contents.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-Af")
    return repo


def status(tmp_path: Path, name: str, contents: dict[str, str], check: str) -> str:
    found = ids(report_of(repo_with(tmp_path, name, contents)))
    return str(found[check]["status"]) if check in found else "pass"


WF = ".github/workflows/a.yml"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# TODO: run on pull_request too\non: push\njobs: {}\n", "fail"),
        ("on: push\njobs:\n  b:\n    name: pull_request checks\n", "fail"),
        ("on: pull_request_target\njobs: {}\n", "fail"),
        ("on: [push, pull_request]\njobs: {}\n", "pass"),
        ("on:\n  push:\n  pull_request:\n    branches: [main]\njobs: {}\n", "pass"),
        ("on:\n  - push\n  - pull_request\njobs: {}\n", "pass"),
        ("'on': pull_request # tests\njobs: {}\n", "pass"),
    ],
)
def test_ci_on_pull_requests_is_read_from_the_on_key_only(tmp_path, text, expected):
    assert status(tmp_path, "ci", {WF: text}, "guards.ci") == expected


@pytest.mark.parametrize(
    ("run", "expected"),
    [
        ("echo test", "fail"),
        ("test -f package.json", "fail"),
        ("npm run lint:check", "fail"),
        ("npm test", "pass"),
        ("pnpm run test:unit", "pass"),
        ("make check", "pass"),
        ("uv run pytest -q", "pass"),
        ("go test ./...", "pass"),
        ("cargo test --locked", "pass"),
        ("CI=1 npx vitest run", "pass"),
        ("npm ci && npm test", "pass"),
    ],
)
def test_a_ci_step_counts_only_when_it_runs_tests(tmp_path, run, expected):
    wf = f"on: pull_request\njobs:\n  b:\n    steps:\n      - run: {run}\n"
    assert status(tmp_path, "ct", {WF: wf}, "verify.ci-tests") == expected


def test_a_reusable_workflow_in_the_repo_is_followed_one_level(tmp_path):
    caller = "on: pull_request\njobs:\n  t:\n    uses: ./.github/workflows/t.yml\n"
    called = "on: workflow_call\njobs:\n  b:\n    steps:\n      - run: npm test\n"
    assert status(tmp_path, "r1", {WF: caller, ".github/workflows/t.yml": called}, "verify.ci-tests") == "pass"
    outside = "on: pull_request\njobs:\n  t:\n    uses: some-org/ci/.github/workflows/t.yml@v1\n"
    assert status(tmp_path, "r2", {WF: outside}, "verify.ci-tests") == "unknown"


@pytest.mark.parametrize(
    ("deny", "expected"),
    [
        (["Bash(cat .env.example)"], "fail"),
        (["Read(./.env)"], "fail"),
        (["Read(./.env.*)"], "fail"),
        (["Read(./.env)", "Read(./.env.*)"], "pass"),
        (["Read(./.env*)"], "pass"),
        (["Read(**/.env*)"], "pass"),
    ],
)
def test_the_deny_rules_must_cover_env_and_its_variants(tmp_path, deny, expected):
    settings = json.dumps({"permissions": {"deny": deny}})
    assert status(tmp_path, "deny", {".claude/settings.json": settings}, "guards.deny-secrets") == expected


def test_an_import_of_an_empty_agents_md_is_no_instructions(tmp_path):
    contents = {"CLAUDE.md": "@AGENTS.md\n", "AGENTS.md": "\n"}
    assert status(tmp_path, "empty", contents, "guards.instructions") == "fail"


# --- false fails -----------------------------------------------------------------------------------------------------


def test_claude_md_in_the_claude_folder_counts(tmp_path):
    assert status(tmp_path, "cd", {".claude/CLAUDE.md": "# Rules\nBe careful.\n"}, "guards.instructions") == "pass"


@pytest.mark.parametrize(
    "contents",
    [
        {"go.mod": "module example.invalid/x\n\ngo 1.22\n", "main.go": "package main\n"},
        {"Cargo.toml": "[package]\nname = 'x'\n", "Cargo.lock": "version = 3\n", "src/lib.rs": "\n"},
        {"pyproject.toml": "[project]\nname = 'x'\n\n[tool.pytest.ini_options]\n", "uv.lock": "\n"},
    ],
)
def test_a_stack_with_its_own_test_command_has_one(tmp_path, contents):
    assert status(tmp_path, "tc", contents, "verify.test-command") == "pass"


def test_a_go_module_with_no_requires_needs_no_go_sum(tmp_path):
    assert status(tmp_path, "go", {"go.mod": "module example.invalid/x\n\ngo 1.22\n"}, "verify.lockfiles") == "pass"
    needs = {"go.mod": "module example.invalid/x\n\ngo 1.22\n\nrequire example.invalid/y v1.0.0\n"}
    assert status(tmp_path, "go2", needs, "verify.lockfiles") == "fail"


@pytest.mark.parametrize(
    "package",
    [{"husky": {"hooks": {"pre-commit": "lint-staged"}}}, {"simple-git-hooks": {"pre-commit": "npx lint-staged"}}],
)
def test_commit_hooks_set_in_package_json_count(tmp_path, package):
    assert status(tmp_path, "hk", {"package.json": json.dumps(package)}, "guards.commit-hooks") == "pass"


def test_direnv_and_env_docs_are_information_not_failures(tmp_path):
    repo = repo_with(tmp_path, "env", {".envrc": "use flake\n", ".envs/README.md": "How to make .envs/.local\n"})
    found = ids(report_of(repo))
    assert found["security.env-files"]["status"] == "info" and found["security.env-files"]["level"] is None
    assert [f for f in report_of(repo)["findings"] if f["where"] == ".envs/README.md"] == []  # type: ignore[index]


@pytest.mark.parametrize(
    "contents",
    [
        {"docs/architecture/adr/0001-start.md": "x\n"},
        {"doc/adr/0001.md": "x\n"},
        {"docs/architecture/decisions/0001.md": "x\n"},
    ],
)
def test_common_adr_folders_are_a_decision_log(tmp_path, contents):
    assert status(tmp_path, "adr", contents, "knowledge.decisions") == "pass"


@pytest.mark.parametrize(
    "contents",
    [{".renovaterc.json5": "{}\n"}, {"package.json": json.dumps({"name": "x", "renovate": {"extends": []}})}],
)
def test_renovate_set_up_another_way_counts(tmp_path, contents):
    assert status(tmp_path, "rn", contents, "security.update-bot") == "pass"


def test_generated_paths_named_in_the_instructions_are_not_required(tmp_path):
    contents = {
        "AGENTS.md": "Builds go to `dist/app.js`; tools are in `node_modules/.bin/`; coverage in `coverage/x`.\n"
    }
    assert status(tmp_path, "gen", contents, "rulebook.paths") == "pass"
