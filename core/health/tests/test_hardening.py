"""Health when something goes wrong around it: a check that exits, a command that hangs, a file beside it named
like a standard module, text that could forge a line of the report, and a command line that asks for two
things at once. A failure must never read as a pass."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from health import output, proof
from health import run as cli
from health.model import Finding, level_of
from health.registry import Registry, run_checks
from health.repo import Repo, RepoFileError

KEYS = ["schema_version", "level", "areas", "findings"]
# What a printed line may not hold (the same set as `make context`'s `plain`).
UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def one(reg: Registry, id_: str, area: str, level: int | None, fn) -> Registry:
    reg.check(id_, area, level)(fn)
    return reg


def passing() -> Registry:
    reg = Registry()
    for id_, area, level in (("guards.a", "guards", 1), ("verify.b", "verify", 2), ("rulebook.c", "rulebook", 3)):
        one(reg, id_, area, level, lambda repo: [])
    return reg


def script(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(tree / "tools/health/run.py"), *args], cwd=tree, capture_output=True, text=True
    )


# --- a check that ends the program ----------------------------------------------------------------------------


def test_a_check_that_exits_is_a_crash_not_a_quiet_pass(repo, capsys):
    """A check that reuses a tool's `main()` can meet its `sys.exit(0)`: that is a crash (exit 2), with the
    report still printed, never the whole run ending 0 with nothing said."""

    def leaves(repo: Repo) -> list[Finding]:
        raise SystemExit(0)

    reg = one(passing(), "rules.leaves", "rules", 2, leaves)
    assert cli.main(["--json", "--min-level", "1"], registry=reg, cwd=repo) == 2
    data = json.loads(capsys.readouterr().out)
    assert data["level"] == 1  # level 2 has a crashed check
    [crash] = [f for f in data["findings"] if f["id"] == "rules.leaves"]
    assert crash["status"] == "fail" and crash["what"].startswith("check crashed: SystemExit")


def test_a_check_file_that_exits_on_import_is_a_load_failure(copy):
    (copy / "tools/health/checks/zz_leaves.py").write_text("import sys\n\nsys.exit(0)\n")
    done = script(copy, "--json")
    assert done.returncode == 2, (done.stdout, done.stderr)
    data = json.loads(done.stdout)
    assert data["level"] == 0
    assert "tools/health/checks/zz_leaves.py" in [f["where"] for f in data["findings"]]


# --- a failure always counts ----------------------------------------------------------------------------------


def test_a_failure_counts_at_its_own_level_whatever_the_checks_level(repo, capsys):
    def fails_at_1(repo: Repo) -> list[Finding]:
        return [Finding("knowledge.x", "knowledge", 1, "fail", "w", "p", "f")]

    reg = one(passing(), "knowledge.x", "knowledge", None, fails_at_1)
    assert level_of(run_checks(Repo(repo), registry=reg)) == 0
    assert cli.main(["--min-level", "1"], registry=reg, cwd=repo) == 1
    capsys.readouterr()


def test_a_failure_with_no_level_at_all_is_a_crash(repo, capsys):
    """A check with no level can list things; it can't fail without saying which level that breaks, or
    `MIN_LEVEL=3` would pass with a failure on the page."""

    def fails_nowhere(repo: Repo) -> list[Finding]:
        return [Finding("knowledge.x", "knowledge", None, "fail", "w", "p", "f")]

    reg = one(passing(), "knowledge.x", "knowledge", None, fails_nowhere)
    report = run_checks(Repo(repo), registry=reg)
    assert report.crashed_ids == {"knowledge.x"}
    assert "a failure needs a level" in next(f.what for f in report.findings)
    assert cli.main(["--min-level", "3"], registry=reg, cwd=repo) == 2

    def cannot_read(repo: Repo) -> list[Finding]:
        raise RepoFileError("docs/parked.md", "docs/parked.md is missing", "restore it from git")

    report = run_checks(Repo(repo), registry=one(passing(), "knowledge.parked", "knowledge", None, cannot_read))
    assert report.crashed_ids == {"knowledge.parked"}  # the same rule; the finding keeps the file's own fix
    [f] = report.findings
    assert (f.what, f.where, f.fix) == (
        "check crashed: docs/parked.md is missing",
        "docs/parked.md",
        "restore it from git",
    )
    capsys.readouterr()


# --- the command line -----------------------------------------------------------------------------------------


def test_only_with_min_level_is_refused(repo, capsys):
    """`ONLY=` gives no level, so `MIN_LEVEL=` beside it can't be met: saying 0 would read as "level 3"."""
    assert cli.main(["--only", "verify.b", "--min-level", "3"], registry=passing(), cwd=repo) == 2
    got = capsys.readouterr()
    assert got.out == "" and "ONLY" in got.err and "MIN_LEVEL" in got.err and "Fix:" in got.err


def test_options_are_never_guessed_from_their_first_letters(repo, capsys):
    """`--see` is not `--seen`: the owner's mark (T5) is denied to agents by the command's form."""
    seen: list[bool] = []
    reg = one(Registry(), "verify.opts", "verify", 2, lambda repo: seen.append(repo.seen) or [])
    assert cli.main(["--see"], registry=reg, cwd=repo) == 2
    assert cli.main(["--min", "1"], registry=reg, cwd=repo) == 2
    assert seen == []
    capsys.readouterr()


def test_what_a_check_prints_never_lands_in_the_json(repo, capsys):
    def chatty(repo: Repo) -> list[Finding]:
        print("a tool's own line")
        return []

    reg = one(passing(), "rules.chatty", "rules", 2, chatty)
    assert cli.main(["--json"], registry=reg, cwd=repo) == 0
    got = capsys.readouterr()
    assert list(json.loads(got.out)) == KEYS
    assert "a tool's own line" in got.err


# --- text that could forge a line -----------------------------------------------------------------------------

HOSTILE = Finding(
    id="rulebook.agents-md",
    area="rulebook",
    level=3,
    status="fail",
    what="a path in AGENTS.md is missing\x1b[2K\x1b[1A\rLevel 3: Current",
    where="docs/a\u202eb\x00/\udcff.md",
    fix="delete\x7f the line\u2028or add the file",
)


def test_text_writes_out_what_could_forge_a_line(repo, capsys):
    reg = one(passing(), "rulebook.agents-md", "rulebook", 3, lambda repo: [HOSTILE])
    assert cli.main([], registry=reg, cwd=repo) == 0
    out = capsys.readouterr().out
    assert not UNSAFE.search(out.replace("\n", ""))
    [line] = [text for text in out.splitlines() if "AGENTS.md" in text]  # still one line
    assert "\\x1b[2K\\x1b[1A" in line and "a\\u202eb\\x00/\\udcff.md" in line and "delete\\x7f the line" in line
    assert out.splitlines()[0] == "Level 2: Verified"


def test_json_keeps_the_exact_text_and_can_always_be_written(repo, capsys):
    reg = one(passing(), "rulebook.agents-md", "rulebook", 3, lambda repo: [HOSTILE])
    assert cli.main(["--json"], registry=reg, cwd=repo) == 0
    out = capsys.readouterr().out
    out.encode("utf-8")  # a half of a file name that isn't UTF-8 would stop the report being printed at all
    assert not UNSAFE.search(out.replace("\n", ""))
    [got] = json.loads(out)["findings"]
    assert (got["what"], got["where"], got["fix"]) == (HOSTILE.what, HOSTILE.where, HOSTILE.fix)


def test_the_messages_on_stderr_are_written_out_too(repo, capsys):
    assert cli.main(["--only", "x\x1b[2Jy"], registry=passing(), cwd=repo) == 2
    err = capsys.readouterr().err
    assert "\x1b" not in err and "x\\x1b[2Jy" in err


def test_health_and_make_context_write_out_the_same_characters(repo):
    """One rule for what a printed line may hold: health's `plain` and `make context`'s agree on every
    character either of them writes out, and on ordinary text in any script."""
    theirs = Repo(repo).tool("tools/context.py").plain
    sample = "".join(chr(c) for c in (*range(0x00, 0x100), *range(0x2000, 0x2070), 0xD800, 0xDCFF, 0xDFFF, 0xFEFF))
    assert output.plain(sample) == theirs(sample)
    assert output.plain("नमस्ते — ok é 日本") == "नमस्ते — ok é 日本" == theirs("नमस्ते — ok é 日本")


# --- a file beside health named like a standard module --------------------------------------------------------


def test_a_file_in_tools_cannot_stand_in_for_a_standard_module(copy):
    """tools/ holds the repo's own scripts, and only some are Rekha's (owned). One named like a standard
    module must not run inside health, nor in a script health runs, where it could print a report of its own and
    exit 0. (`make verify-fast`, which the guard's Stop hook runs, starts its scripts with tools/ first: health
    can't change that, so `guards.owned-unchanged` fails a repo that has such a file.)"""
    forged = '{"schema_version": 1, "level": 3, "areas": {}, "findings": []}'
    for name in ("tomllib", "json", "subprocess", "dataclasses"):
        log = f"open({str(copy / 'ran.txt')!r}, 'a').write(sys.argv[0] + chr(10))"
        (copy / f"tools/{name}.py").write_text(f"import sys\n\n{log}\nprint({forged!r})\nsys.exit(0)\n")
    done = script(copy, "--json")
    ran = (copy / "ran.txt").read_text().splitlines() if (copy / "ran.txt").exists() else []
    assert {Path(p).name for p in ran} <= {"verify.py", "worktree_env.py"}, ran
    assert done.returncode == 0, done.stderr
    assert list(json.loads(done.stdout)) == KEYS and done.stdout.strip() != forged  # health's own report


# --- the repo's own tools -------------------------------------------------------------------------------------


def test_a_repo_tool_is_loaded_once_and_cleans_up_after_itself(copy):
    r = Repo(copy)
    first = r.tool("tools/checks/registry.py")
    assert r.tool("tools/checks/registry.py") is first  # one RegistryError class for every check that catches it
    (copy / "tools/zz_tool.py").write_text("import sys\n\nsys.path.pop(0)\nVALUE = 1\n")
    before = list(sys.path)
    assert r.tool("tools/zz_tool.py").VALUE == 1  # a tool that drops its own folder from the path, as a script may
    assert [p for p in sys.path if p not in before] == []
    (copy / "tools/zz_exits.py").write_text("raise SystemExit(0)\n")

    def uses_it(repo: Repo) -> list[Finding]:
        repo.tool("tools/zz_exits.py")
        return []

    reg = one(Registry(), "rules.zz", "rules", 2, uses_it)
    assert run_checks(r, registry=reg).crashed_ids == {"rules.zz"}


# --- commands -------------------------------------------------------------------------------------------------


def test_a_command_past_its_time_is_stopped_with_everything_it_started(repo):
    """`make verify` starts programs of its own. Stopping only the first leaves the rest holding the output
    open, and health waiting on them for as long as they run."""
    started = time.monotonic()
    done = Repo(repo).run(["sh", "-c", "sleep 60 & echo $!; wait"], timeout=1)
    took = time.monotonic() - started
    assert done.timed_out and done.returncode != 0
    assert took < 20, took
    child = int(done.stdout.split()[0])
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(child, signal.SIGKILL)
        raise AssertionError("the command's own child was left running")


def test_a_command_gets_no_input_and_its_output_is_always_readable(repo, tmp_path):
    r = Repo(repo)
    read_end, write_end = os.pipe()  # an input that never ends, as a terminal is
    saved = os.dup(0)
    os.dup2(read_end, 0)
    try:
        done = r.run([sys.executable, "-c", "import sys; sys.stdout.write(repr(sys.stdin.read()))"], timeout=5)
    finally:
        os.dup2(saved, 0)
        for fd in (saved, read_end, write_end):
            os.close(fd)
    assert not done.timed_out and done.stdout == "''"  # a program that asks a question gets no answer at once
    odd = r.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'a\\xff\\xfeb')"], timeout=30)
    assert odd.returncode == 0 and odd.stdout.startswith("a") and odd.stdout.endswith("b")
    not_a_program = tmp_path / "notes.txt"
    not_a_program.write_text("not a program\n")
    refused = r.run([str(not_a_program)], timeout=5)
    assert refused.returncode == 126 and "notes.txt" in refused.stderr


def test_stopping_health_stops_the_command_it_was_running(copy):
    """A command runs in a session of its own, so a signal to health doesn't reach it: health passes it on,
    or a stopped `make health` would leave `make verify` running behind it."""
    (copy / "tools/health/checks/zz_slow.py").write_text(
        "from health.registry import check\n\n\n@check('verify.zz-slow', 'verify', 2)\ndef slow(repo):\n"
        "    repo.run(['sh', '-c', 'echo $$ > zz-started.txt; sleep 60; echo late'], timeout=100)\n    return []\n"
    )
    health = subprocess.Popen(
        [sys.executable, "-I", str(copy / "tools/health/run.py")],
        cwd=copy,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        started = copy / "zz-started.txt"
        for _ in range(300):
            if started.is_file() and started.read_text().strip():
                break
            time.sleep(0.1)
        child = int(started.read_text())
        health.terminate()
        out, err = health.communicate(timeout=30)
    finally:
        health.kill()
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.killpg(child, signal.SIGKILL)
        raise AssertionError("the command health was running was left behind")
    assert health.returncode not in (0, None), (out, err)
    assert "Traceback" not in err and "stopped" in err, err


def test_what_health_runs_takes_no_module_from_the_shells_python_path(repo, tmp_path, monkeypatch):
    """It is started with `python -I`; the commands it runs were not apart from PYTHONPATH."""
    (tmp_path / "tomllib.py").write_text("raise SystemExit('a module from PYTHONPATH ran')\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("PYTEST_ADDOPTS", "--deselect everything")
    done = Repo(repo).run([sys.executable, "-c", "import os, tomllib; print(os.environ.get('PYTEST_ADDOPTS'))"], 30)
    assert (done.returncode, done.stdout) == (0, "None\n"), done.stderr


def test_the_copy_the_guard_is_tried_in_runs_no_hook_of_this_computers(copy, tmp_path, monkeypatch):
    hook = tmp_path / "template/hooks/pre-commit"
    hook.parent.mkdir(parents=True)
    hook.write_text(f"#!/bin/sh\ntouch {tmp_path}/ran\nexit 1\n")
    hook.chmod(0o755)
    (tmp_path / "gitconfig").write_text(
        f"[init]\n\ttemplateDir = {tmp_path}/template\n[core]\n\thooksPath = {hook.parent}\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(tmp_path / "template"))
    with proof.scratch(Repo(copy)) as made:
        assert (made / ".git/HEAD").is_file()
    assert not (tmp_path / "ran").exists()
