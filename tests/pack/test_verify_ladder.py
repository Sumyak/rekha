import json
import os
import re
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from tests.pack.conftest import TEMPLATES, load_tool


def steps_of(repo: Path) -> list[dict]:
    return tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]


def ids(steps, level):
    return {s["id"] for s in steps if level in s["levels"]}


def test_ladder_levels(repo):
    steps = steps_of(repo)
    fast, verify, full = ids(steps, "fast"), ids(steps, "verify"), ids(steps, "full")
    assert fast <= verify <= full
    assert {"migrations", "api-drift"} <= verify - fast  # only in verify and above
    assert {"decisions", "plans", "rules"} <= fast  # plan 08 T0: fast when their files changed
    assert {"format-py", "lint-py", "types-py", "unit-py"} <= fast
    assert {"e2e", "slow"} <= full - verify  # only the full run has browser and slow tests
    assert all(set(s["levels"]) <= {"fast", "verify", "full"} for s in steps)
    assert len({s["id"] for s in steps}) == len(steps)
    assert all(isinstance(s["run"], list) and all(isinstance(a, str) for a in s["run"]) for s in steps)


def test_every_step_has_paths_and_a_group(repo):
    for s in steps_of(repo):
        assert s["paths"] and s["group"], s["id"]


# --- verify.py itself ------------------------------------------------------------------------


def write_repo(tmp: Path, steps: list[str]) -> Path:
    (tmp / "tools").mkdir(parents=True)
    for name in ("verify.py", "worktree_env.py", "stack.py", "stack.toml"):
        (tmp / "tools" / name).write_bytes((TEMPLATES / "tools" / name).read_bytes())
    (tmp / "tools" / "verify_steps.toml").write_text("\n".join(steps))
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp, check=True)
    subprocess.run(["git", "-c", "user.email=a@example.test", "-c", "user.name=a", "add", "-A"], cwd=tmp, check=True)
    subprocess.run(
        ["git", "-c", "user.email=a@example.test", "-c", "user.name=a", "commit", "-qm", "start"], cwd=tmp, check=True
    )
    return tmp


def step(id, run, levels=("fast", "verify", "full"), paths=("**",), **extra) -> str:
    lines = [
        "[[step]]",
        f'id = "{id}"',
        f'group = "{extra.pop("group", id)}"',
        f"run = {json.dumps(run)}",
        f"levels = {json.dumps(list(levels))}",
        f"paths = {json.dumps(list(paths))}",
    ]
    lines += [f"{k} = {json.dumps(v)}" for k, v in extra.items()]
    return "\n".join(lines) + "\n"


def verify(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_") and k != "CI"}
    return subprocess.run(
        [sys.executable, "tools/verify.py", *args], cwd=repo, env=env, text=True, capture_output=True, timeout=120
    )


def say(text: str) -> list[str]:
    return [sys.executable, "-c", text]


def test_steps_run_in_order_and_each_time_is_printed(tmp_path):
    repo = write_repo(tmp_path, [step("a", say("print('A-ran')")), step("b", say("print('B-ran')"))])
    done = verify(repo)
    assert done.returncode == 0, done.stderr
    assert done.stdout.index("A-ran") < done.stdout.index("B-ran")
    assert "ok" in done.stdout and "a" in done.stdout and "s" in done.stdout


def test_a_failing_step_stops_the_tests_and_not_the_quick_steps(tmp_path):
    repo = write_repo(
        tmp_path,
        [
            step("one", say("pass")),
            step("two", say("raise SystemExit(3)")),
            step("three", say("print('MARK-X')")),
            step("four", say("raise SystemExit(1)")),
            step("unit-py", say("print('MARK-T')"), group="unit"),
        ],
    )
    done = verify(repo)
    assert done.returncode == 1
    assert "FAILED   two" in done.stdout and "MARK-X" in done.stdout and "FAILED   four" in done.stdout
    assert "MARK-T" not in done.stdout and "not run  unit-py" in done.stdout  # said, not silent
    last = done.stdout.splitlines()[-1]
    assert last.startswith("FAILED  verify ") and last.endswith(": two, four")


def test_a_failing_test_step_stops_the_ones_after_it(tmp_path):
    repo = write_repo(
        tmp_path,
        [
            step("unit-py", say("raise SystemExit(1)"), group="unit"),
            step("slow", say("print('MARK-S')")),
        ],
    )
    done = verify(repo)
    assert done.returncode == 1 and "MARK-S" not in done.stdout and "not run  slow" in done.stdout


def test_the_quick_steps_run_side_by_side_and_each_ones_output_stays_whole(tmp_path):
    """On an app of 100 features the quick steps one after another took most of three minutes."""
    meet = (
        "import pathlib, sys, time\n"
        "me, other = sys.argv[1:]\n"
        "print(me + '-first', flush=True); pathlib.Path(me + '.here').touch()\n"
        "end = time.time() + 30\n"
        "while not pathlib.Path(other + '.here').exists():\n"
        "    time.sleep(0.05)\n"
        "    assert time.time() < end, 'the other step never started'\n"
        "print(me + '-last'); sys.exit(4 if me == 'a' else 0)\n"
    )
    repo = write_repo(
        tmp_path,
        [
            step("a", [sys.executable, "-c", meet, "a", "b"]),
            step("b", [sys.executable, "-c", meet, "b", "a"]),
            step("unit-py", say("print('MARK-T')"), group="unit"),
        ],
    )
    tool = load_tool("tools/verify.py")
    if tool.at_once() < 2:
        pytest.skip("one step at a time on this computer")
    done = verify(repo)
    lines = [line.split("  ")[0] for line in done.stdout.splitlines()]
    assert lines[1:6] == ["a-first", "a-last", "FAILED", "b-first", "b-last"], done.stdout
    assert done.returncode == 1 and "MARK-T" not in done.stdout and done.stdout.splitlines()[-1].endswith(": a")


def test_steps_that_need_the_database_or_their_turn_never_run_beside_another():
    tool = load_tool("tools/verify.py")
    assert tool.is_quick({"group": "lint"})
    for other in ({"group": "unit"}, {"group": "e2e"}, {"group": "x", "db": True}, {"group": "x", "alone": True}):
        assert not tool.is_quick(other)


def test_a_long_step_starts_first_and_the_answers_keep_the_jobs_order(tmp_path):
    tool = load_tool("tools/verify.py")
    log = tmp_path / "log"
    job = f"import sys; open({str(log)!r}, 'a').write(sys.argv[1]); print(sys.argv[1]); sys.exit(int(sys.argv[1]))"
    jobs = [([sys.executable, "-c", job, str(i)], str(tmp_path), dict(os.environ), i == 2) for i in range(3)]
    jobs.append((["no-such-tool-here"], str(tmp_path), dict(os.environ), False))
    got = [(code, said.strip()) for code, _, said in tool.side_by_side(jobs, 1)]
    assert got[:3] == [(0, "0"), (1, "1"), (2, "2")] and log.read_text() == "201"
    assert got[3][0] == 127 and "make setup" in got[3][1]


@pytest.mark.parametrize(
    ("cpus", "gigabytes", "expected"), [(8, 32, 4), (4, 15.6, 4), (8, 8, 2), (2, 7, 2), (1, 64, 1), (8, 1, 1)]
)
def test_how_many_run_at_once_follows_the_computer(monkeypatch, cpus, gigabytes, expected):
    tool = load_tool("tools/verify.py")
    monkeypatch.setattr(tool.os, "cpu_count", lambda: cpus)
    monkeypatch.setattr(tool.os, "sysconf", lambda name: 4096 if name == "SC_PAGE_SIZE" else gigabytes * 2**30 / 4096)
    assert tool.at_once() == expected


@pytest.mark.parametrize("level", ["verify", "full"])
def test_the_test_files_are_split_and_a_failing_part_fails_the_step(tmp_path, level):
    run = (
        "import os, sys\n"
        "print(os.environ['APP_DB_NAME'], *sys.argv[1:])\n"
        "sys.exit(any('test_bad' in a for a in sys.argv) or 5 * (len(sys.argv) == 2))"
    )
    repo = write_repo(
        tmp_path, [step("unit-py", say(run), group="unit", tests=["backend/"], shard=True, ok_codes=[0, 5])]
    )
    (repo / "backend").mkdir()
    for name in "abcdefg":
        (repo / f"backend/test_{name}.py").touch()
    args = ["--full"] if level == "full" else []
    good = verify(repo, *args)
    assert good.returncode == 0, good.stdout + good.stderr
    assert all(good.stdout.count(f"test_{name}.py") == 1 for name in "abcdefg")
    (repo / "backend/test_bad.py").touch()
    bad = verify(repo, *args)
    assert bad.returncode == 1
    lines = bad.stdout.splitlines()
    assert re.match(r"part \d failed: .*test_bad.py", lines[-3]), lines  # last, whichever part came last


def test_a_step_that_asks_a_question_beside_others_fails_at_once(tmp_path):
    """Its question is kept with its output, so nobody would ever see it and answer."""
    repo = write_repo(tmp_path, [step("asks", say("input('Was it renamed? [y/N] ')")), step("b", say("pass"))])
    run = [sys.executable, "tools/verify.py"]
    with subprocess.Popen(run, cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
        assert process.stdout is not None
        said = process.stdout.read()  # the keyboard stays open all the while
    assert process.returncode == 1 and "Was it renamed?" in said


def test_stopping_the_run_stops_the_steps_it_started(tmp_path):
    late = f"import time, pathlib; time.sleep(4); pathlib.Path({str(tmp_path / 'late')!r}).touch()"
    repo = write_repo(tmp_path / "repo", [step("a", say(late)), step("b", say(late))])
    process = subprocess.Popen(
        [sys.executable, "tools/verify.py"],
        cwd=repo,
        stdout=subprocess.PIPE,
        text=True,
        # a test run that a shell put in the background was told to ignore Ctrl-C, and hands that on
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )
    assert process.stdout is not None
    process.stdout.readline()
    time.sleep(0.5)
    began = time.monotonic()
    process.send_signal(signal.SIGINT)
    process.communicate(timeout=30)
    assert process.returncode != 0 and time.monotonic() - began < 3
    time.sleep(4)
    assert not (tmp_path / "late").exists()


def test_a_terminal_that_cannot_show_a_sign_still_gets_the_rest(tmp_path):
    shout = "import sys; sys.stdout.buffer.write(b'\\xe2\\x9c\\x93 fine')"
    repo = write_repo(tmp_path, [step("a", say(shout)), step("b", say("pass"))])
    env = {**os.environ, "PYTHONIOENCODING": "latin-1"}
    done = subprocess.run([sys.executable, "tools/verify.py"], cwd=repo, env=env, capture_output=True)
    assert done.returncode == 0 and b"\\u2713 fine" in done.stdout and b"passed  verify" in done.stdout, done


@pytest.mark.parametrize(
    ("setting", "run"),
    [
        ('python_files = ["test_*.py", "*_check.py"]', {"test_a.py", "b_check.py"}),
        ('python_files = "test_*.py *_check.py"', {"test_a.py", "b_check.py"}),
        ("", {"test_a.py", "c_test.py"}),  # pytest's own default
    ],
)
def test_the_parts_hold_every_file_pytest_would_collect(tmp_path, setting, run):
    repo = write_repo(
        tmp_path,
        [step("unit-py", say("import sys; print(*sys.argv[1:])"), group="unit", tests=["backend/"], shard=True)],
    )
    (repo / "pyproject.toml").write_text(f"[tool.pytest.ini_options]\n{setting}\n")
    (repo / "backend/tests").mkdir(parents=True)
    for name in ("test_a.py", "b_check.py", "c_test.py", "helpers.py"):
        (repo / "backend/tests" / name).touch()
    said = verify(repo).stdout
    got = {name for name in ("test_a.py", "b_check.py", "c_test.py", "helpers.py") if f"backend/tests/{name}" in said}
    assert got == run or os.cpu_count() == 1, said


def test_fast_mode_skips_steps_whose_paths_did_not_change(tmp_path):
    repo = write_repo(
        tmp_path,
        [
            step("py", say("print('PY-ran')"), paths=["backend/**/*.py"]),
            step("ts", say("print('TS-ran')"), paths=["frontend/**"]),
            step("always", say("print('ALWAYS-ran')"), levels=("fast", "verify", "full"), paths=["**"]),
        ],
    )
    (repo / "backend").mkdir()
    (repo / "backend" / "x.py").write_text("x = 1\n")  # an uncommitted change
    done = verify(repo, "--fast")
    assert done.returncode == 0, done.stderr
    assert "PY-ran" in done.stdout and "ALWAYS-ran" in done.stdout
    assert "TS-ran" not in done.stdout and "skipped" in done.stdout  # said, not silent


def test_fast_mode_uses_the_merge_base_with_origin_main(tmp_path):
    repo = write_repo(tmp_path, [step("py", say("print('PY-ran')"), paths=["backend/**/*.py"])])
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=repo, check=True)
    (repo / "backend").mkdir()
    (repo / "backend" / "x.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.email=a@example.test", "-c", "user.name=a", "commit", "-qm", "c"], cwd=repo)
    assert "PY-ran" in verify(repo, "--fast").stdout  # committed on the branch, not uncommitted
    assert "PY-ran" not in verify(repo, "--fast", "--base", "HEAD").stdout  # nothing since HEAD


def test_levels_select_steps(tmp_path):
    repo = write_repo(
        tmp_path,
        [
            step("fast-one", say("print('MARK-F')"), levels=("fast", "verify", "full")),
            step("verify-one", say("print('MARK-V')"), levels=("verify", "full")),
            step("full-one", say("print('MARK-U')"), levels=("full",)),
        ],
    )
    fast = verify(repo, "--fast").stdout
    assert "MARK-F" in fast and "MARK-V" not in fast
    out = verify(repo).stdout
    assert "MARK-V" in out and "MARK-U" not in out
    assert "MARK-U" in verify(repo, "--full").stdout


def test_verify_logs_one_line(tmp_path):
    repo = write_repo(tmp_path, [step("a", say("pass"))])
    (repo / ".rekha" / "logs").mkdir(parents=True)
    verify(repo)
    verify(repo, "--fast")
    lines = (repo / ".rekha/logs/verify.jsonl").read_text().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert list(first) == ["ts", "level", "seconds", "ok", "head", "dirty"]
    assert first["level"] == "verify" and first["ok"] is True and len(first["head"]) == 40
    assert json.loads(lines[1])["level"] == "fast"


def test_a_failure_is_logged_not_ok(tmp_path):
    repo = write_repo(tmp_path, [step("a", say("raise SystemExit(1)"))])
    verify(repo)
    assert json.loads((repo / ".rekha/logs/verify.jsonl").read_text().splitlines()[0])["ok"] is False


def test_step_needing_a_missing_path_is_skipped_aloud(tmp_path):
    repo = write_repo(tmp_path, [step("ts", say("print('TS-ran')"), needs=["frontend/package.json"])])
    done = verify(repo)
    assert done.returncode == 0 and "TS-ran" not in done.stdout
    assert "skipped" in done.stdout and "frontend/package.json" in done.stdout


def test_ok_codes_let_an_empty_test_run_pass(tmp_path):
    repo = write_repo(tmp_path, [step("slow", say("raise SystemExit(5)"), ok_codes=[0, 5])])
    assert verify(repo).returncode == 0


def test_only_runs_a_group_regardless_of_level(tmp_path):
    repo = write_repo(
        tmp_path,
        [
            step("a", say("print('MARK-A')"), group="lint"),
            step("b", say("print('MARK-B')"), levels=("full",), group="e2e"),
        ],
    )
    out = verify(repo, "--only", "e2e").stdout
    assert "MARK-B" in out and "MARK-A" not in out
    assert verify(repo, "--only", "nope").returncode == 2


def test_shards_each_get_their_own_database(tmp_path):
    tool = load_tool("tools/verify.py")
    files = [f"backend/t{i}.py" for i in range(7)]
    parts = tool.split_shards(files, 3)
    assert sorted(sum(parts, [])) == sorted(files) and len(parts) == 3
    names = [tool.shard_env("shop", i)["APP_DB_NAME"] for i in range(3)]
    assert len(set(names)) == 3
    assert tool.shard_env("shop", 0)["APP_DB_PORT"] == tool.shard_env("shop", 1)["APP_DB_PORT"]  # one Postgres


def test_fast_unit_tests_run_for_changed_modules_only():
    tool = load_tool("tools/verify.py")
    pick = tool.fast_test_targets
    assert pick(["backend/modules/orders/api.py", "backend/modules/orders/place/logic.py"]) == [
        "backend/modules/orders"
    ]
    assert pick(["backend/modules/a/x.py", "backend/modules/b/y.py"]) == ["backend/modules/a", "backend/modules/b"]
    assert pick(["backend/config/settings/base.py"]) == ["backend"]  # outside modules: everything
    assert pick(["backend/modules/a/x.py", "backend/conftest.py"]) == ["backend"]
    assert pick(["frontend/src/x.ts"]) == []


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_rendered_steps_only_name_tools_the_repo_has(rendered, name):
    repo = rendered(name)
    for s in steps_of(repo):
        argv = s["run"]
        for arg in argv:
            if arg.startswith("tools/"):
                assert (repo / arg).exists() or s.get("needs"), (s["id"], arg)


def test_shards_use_the_database_port_set_in_the_shell(monkeypatch):
    """The fix for a taken port is `APP_DB_PORT=... make ...`; the shards must follow it too."""
    tool = load_tool("tools/verify.py")
    monkeypatch.setenv("APP_DB_PORT", "5999")
    assert {tool.shard_env("shop", i)["APP_DB_PORT"] for i in range(3)} == {"5999"}
    monkeypatch.delenv("APP_DB_PORT")
    assert tool.shard_env("shop", 0)["APP_DB_PORT"] == str(load_tool("tools/worktree_env.py").derive("shop").db_port)


def test_verify_log_says_whether_the_tree_was_dirty(tmp_path):
    """Plan 08 T0: `dirty` is true when the tree had uncommitted changes when the run started or ended
    (plan 06 reuses only a run on a clean tree)."""

    def ignore_logs(repo: Path) -> Path:
        (repo / ".gitignore").write_text(".rekha/logs/\n__pycache__/\n")  # as the rendered .gitignore
        git = ["git", "-c", "user.email=a@example.test", "-c", "user.name=a"]
        subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
        subprocess.run([*git, "commit", "-qm", "ignore logs"], cwd=repo, check=True)
        return repo

    repo = ignore_logs(write_repo(tmp_path, [step("a", say("pass"))]))

    def last() -> dict:
        return json.loads((repo / ".rekha/logs/verify.jsonl").read_text().splitlines()[-1])

    verify(repo)
    assert last()["dirty"] is False
    (repo / "tools/verify_steps.toml").write_text((repo / "tools/verify_steps.toml").read_text() + "\n")
    verify(repo)
    assert last()["dirty"] is True  # a changed tracked file
    subprocess.run(["git", "checkout", "--", "."], cwd=repo, check=True)
    (repo / "new.txt").write_text("x")
    verify(repo)
    assert last()["dirty"] is True  # an untracked file is uncommitted too
    (repo / "new.txt").unlink()
    edits = ignore_logs(write_repo(tmp_path / "late", [step("a", say("open('made.txt', 'w').write('x')"))]))
    verify(edits)
    first = json.loads((edits / ".rekha/logs/verify.jsonl").read_text().splitlines()[-1])
    assert first["dirty"] is True  # clean when it started, changed by the time it ended


def test_a_run_that_started_dirty_is_dirty_even_if_it_ends_clean(tmp_path):
    """The other half of "started or ended": a step that removes the stray file leaves a clean tree behind, and
    the run was still made on a tree that wasn't the commit's."""
    repo = write_repo(tmp_path, [step("a", say("import os; os.remove('stray.txt')"))])
    (repo / ".gitignore").write_text(".rekha/logs/\n__pycache__/\n")
    git = ["git", "-c", "user.email=a@example.test", "-c", "user.name=a"]
    subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "ignore logs"], cwd=repo, check=True)
    (repo / "stray.txt").write_text("x")
    assert verify(repo).returncode == 0
    assert not (repo / "stray.txt").exists()
    assert subprocess.run(["git", "status", "--porcelain"], cwd=repo, text=True, capture_output=True).stdout == ""
    assert json.loads((repo / ".rekha/logs/verify.jsonl").read_text().splitlines()[-1])["dirty"] is True


def test_a_tree_git_cant_vouch_for_is_logged_dirty(tmp_path):
    """`dirty` is false only when git says the tree is clean. Where git can't answer (no repository, a broken
    one, a folder git refuses to read), the run is logged dirty: plan 06 reuses a run only when it is false."""
    repo = tmp_path / "plain"
    (repo / "tools").mkdir(parents=True)
    for name in ("verify.py", "worktree_env.py", "stack.py", "stack.toml"):
        (repo / "tools" / name).write_bytes((TEMPLATES / "tools" / name).read_bytes())
    (repo / "tools" / "verify_steps.toml").write_text(step("a", say("pass")))
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_")} | {"GIT_CEILING_DIRECTORIES": str(tmp_path)}
    done = subprocess.run([sys.executable, "tools/verify.py"], cwd=repo, env=env, text=True, capture_output=True)
    assert done.returncode == 0, done.stdout + done.stderr
    line = json.loads((repo / ".rekha/logs/verify.jsonl").read_text().splitlines()[-1])
    assert line["head"] == "" and line["dirty"] is True

    broken = write_repo(tmp_path / "broken", [step("a", say("pass"))])
    (broken / ".gitignore").write_text(".rekha/logs/\n__pycache__/\n")
    git = ["git", "-c", "user.email=a@example.test", "-c", "user.name=a"]
    subprocess.run([*git, "add", "-A"], cwd=broken, check=True)
    subprocess.run([*git, "commit", "-qm", "ignore logs"], cwd=broken, check=True)
    (broken / ".git" / "index").write_bytes(b"not an index")  # `git status` now fails
    assert verify(broken).returncode == 0
    assert json.loads((broken / ".rekha/logs/verify.jsonl").read_text().splitlines()[-1])["dirty"] is True


def test_plan_08_steps_are_registered(rendered):
    """Plan 08 T0 registers every verify step plans 06-08 need (plan 09 moved to v0.1, R064). A step whose
    script a later task builds names it in `needs`, so the run says it is skipped."""
    for name in ("min-low", "full-high"):
        steps = {s["id"]: s for s in steps_of(rendered(name))}
        assert steps["decisions"]["paths"] == ["docs/decisions/**"] and "fast" in steps["decisions"]["levels"]
        assert steps["plans"]["run"] == ["uv", "run", "python", "-P", "tools/plan.py", "check"]
        assert steps["plans"]["paths"] == ["docs/plans/**", "docs/handoffs/**"]  # T10: the handoff notes too
        assert steps["plans"]["needs"] == ["tools/plan.py"]
        assert steps["rules"]["run"] == ["uv", "run", "python", "-P", "tools/rules.py", "check"]
        # T3 review: the check also compares each never's check data and the manifest's records, so a fast run
        # where only a data file or the manifest changed runs it too.
        assert steps["rules"]["paths"] == [
            ".rekha/profile.json",
            ".rekha/manifest.json",
            "tools/checks/rules.json",
            "tools/checks/*.toml",
            "docs/facts.md",
        ]
        assert "needs" not in steps["rules"]  # built in T0
        assert not {"prod-views", "prod-queries"} & set(steps)


def test_verify_runs_the_pnpm_setup_installed(tmp_path, monkeypatch):
    """The hooks run tools/verify.py, not make: it finds the pinned pnpm in Rekha's tool folder itself, so its
    "run `make setup`" advice is true once setup has run (finding 2)."""
    repo = write_repo(tmp_path / "repo", [step("ts", ["pnpm", "--version"])])
    (repo / "package.json").write_text('{"packageManager": "pnpm@12.27.0"}')
    cache = tmp_path / "cache"
    tool = load_tool("tools/worktree_env.py")
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_") and k != "REKHA_TOOLS_DIR"}
    env |= {"XDG_CACHE_HOME": str(cache), "PATH": "/usr/bin:/bin"}
    done = subprocess.run(
        [sys.executable, "tools/verify.py", "--full"], cwd=repo, env=env, text=True, capture_output=True
    )
    assert done.returncode == 1 and "Fix: run `make setup` (it installs the pinned pnpm" in done.stderr
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.delenv("REKHA_TOOLS_DIR", raising=False)
    bin_dir = tool.pnpm_home("12.27.0") / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "pnpm").write_text("#!/bin/sh\necho pinned-pnpm-ran\n")
    (bin_dir / "pnpm").chmod(0o755)
    done = subprocess.run(
        [sys.executable, "tools/verify.py", "--full"], cwd=repo, env=env, text=True, capture_output=True
    )
    assert done.returncode == 0 and "pinned-pnpm-ran" in done.stdout, done.stdout + done.stderr


# --- a slow step `make verify` runs only when what it covers changed (the try's finding 10) ----------------


def slow_guard_repo(tmp_path):
    repo = write_repo(
        tmp_path,
        [
            step(
                "guard",
                say("print('GUARD-ran')"),
                levels=("verify", "full"),
                paths=["tools/guard/**"],
                when_changed=["verify"],
            ),
            step("app", say("print('APP-ran')"), levels=("fast", "verify", "full")),
        ],  # fmt: skip
    )
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=repo, check=True)
    return repo


def test_a_when_changed_step_is_skipped_aloud_in_verify_when_nothing_it_covers_changed(tmp_path):
    repo = slow_guard_repo(tmp_path)
    (repo / "notes.md").write_text("an unrelated change\n")
    done = verify(repo)
    assert done.returncode == 0, done.stderr
    assert "APP-ran" in done.stdout and "GUARD-ran" not in done.stdout
    assert "skipped  guard  (nothing it covers changed against main)" in done.stdout


def test_a_when_changed_step_runs_in_verify_when_its_files_changed_against_main(tmp_path):
    repo = slow_guard_repo(tmp_path)
    (repo / "tools" / "guard").mkdir()
    (repo / "tools" / "guard" / "hook.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.email=a@example.test", "-c", "user.name=a", "commit", "-qm", "c"], cwd=repo)
    assert "GUARD-ran" in verify(repo).stdout  # committed on the branch counts too


def test_a_when_changed_step_always_runs_in_full_and_in_ci(tmp_path):
    repo = slow_guard_repo(tmp_path)
    assert "GUARD-ran" in verify(repo, "--full").stdout
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_")} | {"CI": "true"}
    ci = subprocess.run([sys.executable, "tools/verify.py"], cwd=repo, env=env, text=True, capture_output=True)
    assert "GUARD-ran" in ci.stdout, ci.stdout + ci.stderr  # CI runs `make verify`: the guard's tests always run
    assert "GUARD-ran" in verify(repo, "--only", "guard").stdout  # asked for by name: it runs


def test_without_leaves_one_step_out_aloud_and_claims_no_full_run(tmp_path):
    """R086: `make merge` can leave a step out; `make verify-full`
    never does, and a run that left something out isn't recorded as a full one."""
    repo = slow_guard_repo(tmp_path)
    done = verify(repo, "--full", "--without", "guard")
    assert done.returncode == 0 and "APP-ran" in done.stdout and "GUARD-ran" not in done.stdout, done.stderr
    assert "skipped  guard  (left out with --without)" in done.stdout
    assert "passed  full without guard" in done.stdout
    assert not (repo / ".rekha/logs/verify.jsonl").exists()
    assert "GUARD-ran" in verify(repo, "--full").stdout
    for wrong in (["--full", "--without", "nope"], ["--without", "guard"], ["--fast", "--without", "guard"]):
        refused = verify(repo, *wrong)
        assert refused.returncode == 2 and "Fix:" in refused.stderr and "ran" not in refused.stdout, wrong


def _commit_all(repo, message="c"):
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "-c", "user.email=a@example.test", "-c", "user.name=a", "commit", "-qm", message], cwd=repo, check=True
    )


def guard_repo_with_a_test_file(tmp_path):
    """`slow_guard_repo`, with a guard file and one of its tests already on main."""
    repo = slow_guard_repo(tmp_path)
    (repo / "tools" / "guard" / "tests").mkdir(parents=True)
    (repo / "tools" / "guard" / "hook.py").write_text("x = 1\n")
    (repo / "tools" / "guard" / "tests" / "test_hook.py").write_text("def test_it():\n    assert True\n")
    _commit_all(repo, "the guard")
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=repo, check=True)
    subprocess.run(["git", "switch", "-qc", "work"], cwd=repo, check=True)
    assert "GUARD-ran" not in verify(repo).stdout  # nothing changed yet
    return repo


@pytest.mark.parametrize("committed", [True, False])
def test_a_when_changed_step_runs_when_a_file_it_covers_was_deleted(tmp_path, committed):
    """Review: deleting one of the guard's own tests is a change to the guard. A file that is gone must not
    drop out of "changed against main" (the fast run's per-file lists leave deleted files out; this doesn't)."""
    repo = guard_repo_with_a_test_file(tmp_path)
    (repo / "tools" / "guard" / "tests" / "test_hook.py").unlink()
    if committed:
        _commit_all(repo, "drop a guard test")
    done = verify(repo)
    assert "GUARD-ran" in done.stdout, done.stdout + done.stderr


@pytest.mark.parametrize("committed", [True, False])
def test_a_when_changed_step_runs_when_a_file_it_covers_was_moved_away(tmp_path, committed):
    """Review: git shows a rename under its new name only, so a guard test moved out of tools/guard looked
    like an unrelated new file."""
    repo = guard_repo_with_a_test_file(tmp_path)
    (repo / "notes").mkdir()
    subprocess.run(["git", "mv", "tools/guard/tests/test_hook.py", "notes/kept.py"], cwd=repo, check=True)
    if committed:
        _commit_all(repo, "move a guard test away")
    done = verify(repo)
    assert "GUARD-ran" in done.stdout, done.stdout + done.stderr


def test_a_when_changed_step_runs_when_there_is_no_main_to_compare_with(tmp_path):
    """Review: with no `main` and no `origin/main` nothing says what changed, so the step runs (and says why)
    rather than being skipped as "nothing changed"."""
    repo = guard_repo_with_a_test_file(tmp_path)
    (repo / "tools" / "guard" / "hook.py").write_text("x = 2\n")
    _commit_all(repo, "weaken the guard")
    subprocess.run(["git", "update-ref", "-d", "refs/remotes/origin/main"], cwd=repo, check=True)
    subprocess.run(["git", "branch", "-qD", "main"], cwd=repo, check=True)
    done = verify(repo)
    assert "GUARD-ran" in done.stdout, done.stdout + done.stderr
    assert "skipped  guard" not in done.stdout


def test_a_when_changed_step_runs_when_git_cant_say_what_changed(tmp_path):
    """Review: no git repository at all (or git failing) is "unknown", never "nothing changed"."""
    repo = slow_guard_repo(tmp_path)
    import shutil

    shutil.rmtree(repo / ".git")
    done = verify(repo)
    assert "GUARD-ran" in done.stdout and "APP-ran" in done.stdout, done.stdout + done.stderr


def test_a_when_changed_step_compares_with_main_whatever_base_a_fast_run_is_given(tmp_path):
    """Review: `--base` narrows a fast run's file list; it must not be a way to say "nothing changed against
    main" for a step `make verify` runs only when its files changed."""
    repo = guard_repo_with_a_test_file(tmp_path)
    (repo / "tools" / "guard" / "hook.py").write_text("x = 2\n")
    _commit_all(repo, "weaken the guard")
    done = verify(repo, "--base", "HEAD")
    assert "GUARD-ran" in done.stdout, done.stdout + done.stderr


# --- 2026-12-19, try 3 ------------------------------------------------------------------------------


def repo_with_db_step(tmp_path: Path, setup_says: str, code: int) -> Path:
    repo = write_repo(tmp_path, [step("unit", say("print('TESTS-ran')"), db=True)])
    (repo / "tools" / "setup.py").write_text(
        f"import sys\nprint({setup_says!r}, file=sys.stderr)\nraise SystemExit({code})\n"
    )
    return repo


def test_a_database_that_cannot_start_is_not_reported_as_a_failing_test(tmp_path):
    """The stop hook counted "Docker isn't running" as failing tests, three times of three: the message now says
    what is wrong and that no test failed, in the last lines (not "see above")."""
    repo = repo_with_db_step(tmp_path, "Docker isn't running. Fix: Start Docker.", 1)
    done = verify(repo, "--fast")
    out = done.stdout + done.stderr
    assert done.returncode == 1 and "TESTS-ran" not in out
    assert "NOT RUN  unit: Docker isn't running" in out and "not a failing test" in out
    assert "Docker Desktop" in out and "`make verify-fast`" in out and "see above" not in out
    assert "NOT FINISHED  fast" in out and "FAILED" not in out  # the last line doesn't take it back
    assert "Docker isn't running. Fix: Start Docker." in out  # setup's own words are still shown


def test_a_database_that_fails_for_another_reason_says_so_without_naming_docker(tmp_path):
    repo = repo_with_db_step(tmp_path, "port 5432 is taken", 1)
    out = (lambda d: d.stdout + d.stderr)(verify(repo))
    assert "NOT RUN  unit: the database didn't start" in out and "not a failing test" in out
    assert "Docker isn't running, so" not in out and "`make verify`" in out and "port 5432 is taken" in out


def test_the_lint_step_does_not_warn_about_ignored_files(repo):
    """A fast run names each changed file, and eslint warned "File ignored because of a matching ignore pattern"
    for every generated one, hiding the real failure."""
    lint_ts = next(s for s in steps_of(repo) if s["id"] == "lint-ts")
    assert "--no-warn-ignored" in lint_ts["run"]


SPAN = (  # writes when it started and ended, half a second apart
    "import os, time; a = time.time(); time.sleep(0.5); open(f'span-{os.getpid()}', 'w').write(f'{a} {time.time()}')"
)


def spans_of_two_at_once(repo: Path) -> tuple[list[tuple[float, float]], list[str]]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_")}
    argv = [sys.executable, "tools/verify.py", "--full"]
    both = [subprocess.Popen(argv, cwd=repo, env=env, text=True, stdout=subprocess.PIPE) for _ in range(2)]
    said = [p.communicate(timeout=60)[0] for p in both]
    assert [p.returncode for p in both] == [0, 0], said
    pairs = [f.read_text().split() for f in repo.glob("span-*")]
    spans = sorted((float(start), float(end)) for start, end in pairs)
    assert len(spans) == 2
    return spans, said


def test_two_full_runs_at_once_take_turns_at_the_browser_tests(tmp_path):
    """The browser tests use the folder's one set of servers and its one demo database: the run that ends first
    would stop the servers the other is using."""
    repo = write_repo(tmp_path / "r", [step("e2e", [sys.executable, "-c", SPAN], alone=True)])
    (first, second), said = spans_of_two_at_once(repo)
    assert first[1] <= second[0]
    assert sum("waiting  e2e: another run in this folder" in text for text in said) == 1, said


def test_other_steps_of_two_runs_do_not_wait_for_each_other(tmp_path):
    repo = write_repo(tmp_path / "r", [step("lint", [sys.executable, "-c", SPAN])])
    (first, second), said = spans_of_two_at_once(repo)
    assert second[0] < first[1] and not any("waiting" in text for text in said)


def test_two_runs_at_once_start_the_database_one_after_the_other(tmp_path):
    repo = write_repo(tmp_path / "r", [step("unit", say("print('ran')"), db=True)])
    (repo / "tools/setup.py").write_text(SPAN)
    (first, second), _ = spans_of_two_at_once(repo)
    assert first[1] <= second[0]


def test_the_browser_tests_run_alone(repo):
    assert [s["id"] for s in steps_of(repo) if s.get("alone")] == ["e2e"]


@pytest.mark.parametrize("committed", [True, False])
@pytest.mark.parametrize("name", ["दुकान.py", "price list.py", 'the "old" one.py'])
def test_a_changed_file_counts_whatever_its_name_is_written_in(tmp_path, name, committed):
    """git lists such a name in quotes with its bytes as numbers: no such file was there, so the check before a
    push ran nothing for it."""
    say = [sys.executable, "-c", "import sys; print('CHECKED', *sys.argv[1:])"]
    only_backend = step("files", say, paths=["backend/**"], per_file=True, when_changed=["verify"])
    repo = write_repo(tmp_path / "repo", [only_backend])
    subprocess.run(["git", "switch", "-qc", "task-1"], cwd=repo, check=True)
    (repo / "backend").mkdir()
    (repo / "backend" / name).write_text("x = 1\n")
    if committed:
        _commit_all(repo, "a file")
    assert f"CHECKED backend/{name}" in verify(repo, "--fast").stdout
    assert "CHECKED" in verify(repo).stdout


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="Linux only")
def test_a_log_that_cant_be_written_doesnt_turn_a_pass_into_a_crash(tmp_path):
    repo = write_repo(tmp_path / "repo", [step("ok", [sys.executable, "-c", "print('ran')"])])
    (repo / ".rekha/logs").mkdir(parents=True)
    (repo / ".rekha/logs/verify.jsonl").symlink_to("/dev/full")
    done = verify(repo)
    assert done.returncode == 0 and "Traceback" not in done.stderr and "No space left" in done.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="a Mac refuses such a name")
def test_a_name_that_isnt_utf_8_doesnt_crash_the_checks(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8:strict")  # as in a person's own terminal
    say = [sys.executable, "-c", "print('CHECKED')"]
    repo = write_repo(tmp_path / "repo", [step("files", say, paths=["backend/**"], per_file=True)])
    (repo / "backend").mkdir()
    (repo / "backend" / os.fsdecode(b"caf\xe9.py")).write_text("x = 1\n")
    for levels in (["--fast"], []):
        done = verify(repo, *levels)
        assert done.returncode == 0 and "Traceback" not in done.stderr, done.stderr
