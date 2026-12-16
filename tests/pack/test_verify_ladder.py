import json
import os
import subprocess
import sys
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
    (tmp / "tools" / "verify.py").write_bytes((TEMPLATES / "tools/verify.py").read_bytes())
    (tmp / "tools" / "worktree_env.py").write_bytes((TEMPLATES / "tools/worktree_env.py").read_bytes())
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
    env = {k: v for k, v in os.environ.items() if not k.startswith("APP_")}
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


def test_first_failing_step_stops_and_is_named(tmp_path):
    repo = write_repo(
        tmp_path,
        [step("one", say("pass")), step("two", say("raise SystemExit(3)")), step("three", say("print('MARK-X')"))],
    )
    done = verify(repo)
    assert done.returncode == 1
    assert "two" in done.stdout + done.stderr and "MARK-X" not in done.stdout
    assert "FAILED" in done.stdout + done.stderr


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
    for name in ("verify.py", "worktree_env.py"):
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
        assert steps["plans"]["run"] == ["uv", "run", "python", "tools/plan.py", "check"]
        assert steps["plans"]["paths"] == ["docs/plans/**"] and steps["plans"]["needs"] == ["tools/plan.py"]
        assert steps["rules"]["run"] == ["uv", "run", "python", "tools/rules.py", "check"]
        assert steps["rules"]["paths"] == [".rekha/profile.json", "tools/checks/rules.json", "docs/facts.md"]
        assert "needs" not in steps["rules"]  # built in T0
        assert not {"prod-views", "prod-queries"} & set(steps)
