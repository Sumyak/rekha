"""The hook entry: reading the tool call, the config, the log, and failing closed (plan 04 T1)."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from guard import hook
from guard.config import ConfigError, load_config
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.tests.helpers import config_data, last_log, log_lines, payload, stack_data, write_config

GUARD = Path(hook.__file__).resolve().parent


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return write_config(tmp_path / "repo")


@pytest.mark.parametrize(
    "stdin",
    ["", "not json", "{}", '{"tool_name":"Bash"}', "[1, 2]", '{"tool_name": 3, "tool_input": {}}', "x" * 5_000_000],
    ids=["empty", "not-json", "empty-object", "no-tool-input", "a-list", "tool-name-not-text", "5mb"],
)
def test_bad_payloads(stdin, repo, capsys):
    assert hook.main("pre-tool-use", stdin, repo) == 2  # blocks
    err = capsys.readouterr().err
    assert "blocked" in err and "Fix:" in err
    assert hook.main("stop", stdin, repo) == 0  # never traps the agent
    assert hook.main("post-tool-use", stdin, repo) == 0  # never blocks


def test_a_good_payload_with_no_rules_is_allowed(repo, monkeypatch, capsys):
    monkeypatch.setattr(hook, "RULES", [])
    assert hook.main("pre-tool-use", payload(command="ls"), repo) == 0
    assert capsys.readouterr().out == ""


def test_a_crashing_rule_blocks_pre_tool_use(repo, monkeypatch, capsys):
    def explode(call: ToolCall, cfg: object) -> Decision | None:
        raise ValueError("boom")

    monkeypatch.setattr(hook, "RULES", [explode])
    assert hook.main("pre-tool-use", payload(command="ls"), repo) == 2
    err = capsys.readouterr().err
    assert "crashed" in err and "ValueError" in err and "Fix:" in err
    assert last_log(repo)["decision"] == "block"


def test_missing_config_blocks_and_says_how_to_restore_it(tmp_path, capsys):
    assert hook.main("pre-tool-use", payload(command="ls"), tmp_path) == 2
    err = capsys.readouterr().err
    assert "tools/guard/config.toml" in err and "re-render the repo" in err and "make health" not in err


def test_a_broken_config_blocks_too(repo, capsys):
    (repo / "tools/guard/config.toml").write_text("schema_version = [")
    assert hook.main("pre-tool-use", payload(command="ls"), repo) == 2
    assert "re-render the repo" in capsys.readouterr().err


def test_a_missing_stack_file_blocks(repo, capsys):
    (repo / "tools/guard/stack.toml").unlink()
    assert hook.main("pre-tool-use", payload(command="ls"), repo) == 2
    assert "tools/guard/stack.toml" in capsys.readouterr().err


def test_every_call_is_logged_without_command_text(repo, monkeypatch):
    def block_all(call: ToolCall, cfg: object) -> Decision:
        return Decision("block", "R-GIT", "no")

    monkeypatch.setattr(hook, "RULES", [block_all])
    hook.main("pre-tool-use", payload(command="git push --force SECRET123", session="sess-1"), repo)
    line = last_log(repo)
    assert line["decision"] == "block" and line["rule"] == "R-GIT" and line["hook"] == "pre-tool-use"
    assert line["tool"] == "Bash" and line["session"] == "sess-1"
    assert "SECRET123" not in json.dumps(line) and isinstance(line["ms"], int) and line["ms"] < 1000
    assert set(line) == {"ts", "hook", "tool", "rule", "decision", "ms", "session"}


def test_bad_input_is_logged_too(repo):
    hook.main("pre-tool-use", "not json SECRET123", repo)
    line = last_log(repo)
    assert line["decision"] == "block" and "SECRET123" not in json.dumps(line)


def test_odd_session_ids_are_not_written_as_given(repo, monkeypatch):
    monkeypatch.setattr(hook, "RULES", [])
    hook.main("pre-tool-use", payload(command="ls", session="../../x\nSECRET"), repo)
    assert "SECRET" not in json.dumps(last_log(repo))


def test_stop_and_post_tool_use_are_logged(repo):
    hook.main("stop", "{}", repo)
    hook.main("post-tool-use", "{}", repo)
    assert [line["hook"] for line in log_lines(repo)] == ["stop", "post-tool-use"]


def test_block_beats_ask_beats_allow(repo, monkeypatch, capsys):
    def allow(call, cfg):
        return Decision("allow", None, "")

    def ask(call, cfg):
        return Decision("ask", "R-ASK", "ask the owner")

    def block(call, cfg):
        return Decision("block", "R-GIT", "R-GIT broken")

    def nothing(call, cfg):
        return None

    monkeypatch.setattr(hook, "RULES", [allow, ask, nothing, block])
    assert hook.main("pre-tool-use", payload(command="x"), repo) == 2
    assert "R-GIT broken" in capsys.readouterr().err

    monkeypatch.setattr(hook, "RULES", [allow, nothing, ask])
    assert hook.main("pre-tool-use", payload(command="x"), repo) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": "ask the owner",
        }
    }
    assert last_log(repo)["decision"] == "ask"

    monkeypatch.setattr(hook, "RULES", [allow, nothing])
    assert hook.main("pre-tool-use", payload(command="x"), repo) == 0
    assert capsys.readouterr().out == ""


def test_the_first_block_wins(repo, monkeypatch, capsys):
    monkeypatch.setattr(
        hook, "RULES", [lambda c, g: Decision("block", "R-A", "first"), lambda c, g: Decision("block", "R-B", "second")]
    )
    hook.main("pre-tool-use", payload(command="x"), repo)
    assert capsys.readouterr().err.strip() == "first"


def test_tool_call_fields(repo, monkeypatch, tmp_path):
    seen: list[ToolCall] = []
    monkeypatch.setattr(hook, "RULES", [lambda c, g: seen.append(c)])
    hook.main("pre-tool-use", payload("Read", cwd=tmp_path, session="abc", file_path="x.py"), repo)
    hook.main("pre-tool-use", payload("Read", file_path="y.py"), repo)
    assert seen[0] == ToolCall(tool="Read", input={"file_path": "x.py"}, cwd=tmp_path, session="abc")
    assert seen[1].cwd == repo  # no cwd given: the repo root


def test_monitor_commands_are_checked_like_bash(repo, capsys):
    """Monitor runs a shell command in the background, under Bash's permission rules (facts F38)."""
    assert hook.main("pre-tool-use", payload("Monitor", command="git push --force origin task-1"), repo) == 2
    assert capsys.readouterr().err.startswith("R-GIT broken")
    assert hook.main("pre-tool-use", payload("Monitor", command="cat .env"), repo) == 2
    assert capsys.readouterr().err.startswith("R-SECRETS broken")
    assert hook.main("pre-tool-use", payload("Monitor", command="tail -f backend/app.log"), repo) == 0
    assert hook.main("pre-tool-use", payload("Monitor", ws={"url": "wss://example.org/x"}), repo) == 0


def test_monitor_with_a_command_that_isnt_text_blocks(repo, capsys):
    assert hook.main("pre-tool-use", payload("Monitor", command=["git", "push", "-f"]), repo) == 2
    assert "Fix:" in capsys.readouterr().err


def test_powershell_is_blocked_with_the_fix(repo, capsys):
    """The guard reads only POSIX shell, so a PowerShell command can't be checked: it is blocked."""
    assert hook.main("pre-tool-use", payload("PowerShell", command="Get-ChildItem"), repo) == 2
    err = capsys.readouterr().err
    assert "PowerShell" in err and "Fix: use the Bash tool" in err
    assert last_log(repo)["decision"] == "block"


def test_unknown_event_blocks(repo, capsys):
    assert hook.main("pre-compact", "{}", repo) == 2
    assert "unknown event" in capsys.readouterr().err


def test_the_script_runs_as_a_file_and_fails_closed(tmp_path):
    """`python tools/guard/hook.py pre-tool-use` from any folder, with no config next to it."""
    copy = tmp_path / "repo" / "tools" / "guard"
    copy.parent.mkdir(parents=True)
    subprocess.run(["cp", "-R", str(GUARD), str(copy)], check=True)
    for rendered in ("config.toml", "stack.toml"):  # a rendered repo has them next to the code
        (copy / rendered).unlink(missing_ok=True)
    run = subprocess.run(
        [sys.executable, str(copy / "hook.py"), "pre-tool-use"],
        input=payload(command="ls"),
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert run.returncode == 2 and "config.toml" in run.stderr
    write_config(tmp_path / "repo")
    run = subprocess.run(
        [sys.executable, str(copy / "hook.py"), "pre-tool-use"],
        input=payload(command="ls"),
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert run.returncode == 0, run.stderr


def test_config_loads_with_rules_and_stack_paths(repo):
    cfg = load_config(repo)
    assert cfg.level == "high" and "R-GIT" in cfg.rules and cfg.protected_branches == ("main",)
    assert ".env*" in cfg.deny_read
    assert [(r.rule, r.globs) for r in cfg.generated] == [("R-GEN", ("frontend/src/shared/api/**",))]
    assert [(r.rule, r.committed_only) for r in cfg.immutable] == [("R-MIGR", True)]
    assert cfg.tests.globs[0] == "backend/**/tests/**/*.py"
    assert cfg.dep.gate == "ask" and cfg.dep.min_age_days == 90 and "pyproject.toml" in cfg.dep.files
    assert cfg.stop.cap_s == 60 and cfg.stop.max_blocks == 3 and cfg.stop.command == ("make", "verify-fast")
    assert cfg.merge.enabled and cfg.format["py"] == ("ruff", "format", "{path}")
    ask = cfg.ask[0]
    assert ask.rule == "R-ASK" and ask.new_paths == ("backend/modules/*/migrations/[0-9]*.py",)
    assert ask.paths == ("backend/config/settings/production.py",) and ask.commands == ()
    assert not ask.click  # R034: a spoken yes, recorded as a decision


def test_config_leaves_out_rules_not_in_force(tmp_path):
    rules = ["R-SECRETS", "R-GIT", "R-TESTS", "R-GEN", "R-DONE", "R-DEPS"]  # low, no database
    root = write_config(tmp_path, config_data(level="low", rules=rules))
    cfg = load_config(root)
    assert cfg.immutable == () and cfg.ask == () and not cfg.merge.enabled


def test_config_takes_the_nevers(tmp_path):
    data = config_data(
        generated={"never": [{"rule": "R-NEVER-5", "globs": ["docs/api/*.md"]}]},
        immutable={"never": [{"rule": "R-NEVER-6", "globs": ["contracts/**"]}]},
    )
    data["ask"]["never"] = [{"rule": "R-NEVER-7", "paths": ["config/pricing.toml"], "commands": ["make deploy"]}]
    cfg = load_config(write_config(tmp_path, data))
    assert [r.rule for r in cfg.generated] == ["R-GEN", "R-NEVER-5"]
    assert [(r.rule, r.committed_only) for r in cfg.immutable] == [("R-MIGR", True), ("R-NEVER-6", True)]
    assert [(a.rule, a.paths, a.commands) for a in cfg.ask][1] == (
        "R-NEVER-7",
        ("config/pricing.toml",),
        ("make deploy",),
    )


def test_config_reads_what_generated_files_are_made_from(tmp_path):
    """CI's half of R-GEN (ci.py) wants a generated file's sources changed in the same PR."""
    generated = {
        "globs": ["a/**", "b.ts", "c.json"],
        "fix": "regenerate",
        "sources": {"a/**": ["src/**"], "c.json": ["nav.ts"]},
    }
    never = [{"rule": "R-NEVER-5", "globs": ["docs/api/*.md"], "sources": ["docs/src/**"]}]
    root = write_config(tmp_path, config_data(generated={"never": never}), stack_data(generated=generated))
    cfg = load_config(root)
    assert [(r.rule, r.globs, r.sources) for r in cfg.generated] == [
        ("R-GEN", ("a/**",), ("src/**",)),
        ("R-GEN", ("c.json",), ("nav.ts",)),
        ("R-GEN", ("b.ts",), ()),
        ("R-NEVER-5", ("docs/api/*.md",), ("docs/src/**",)),
    ]
    assert {r.fix for r in cfg.generated[:3]} == {"regenerate"}


def test_a_generated_glob_can_say_its_own_fix(tmp_path, capsys):
    """backend/modules/ai/live.toml is written only by the go-live wrapper, not by a generator."""
    generated = {
        "globs": ["a/**", "b.ts", "live.toml"],
        "fix": "regenerate",
        "sources": {"a/**": ["src/**"]},
        "fixes": {"live.toml": "only prompt_live.py writes it"},
    }
    root = write_config(tmp_path, config_data(), stack_data(generated=generated))
    assert [(r.globs, r.fix, r.sources) for r in load_config(root).generated] == [
        (("a/**",), "regenerate", ("src/**",)),
        (("live.toml",), "only prompt_live.py writes it", ()),
        (("b.ts",), "regenerate", ()),
    ]
    assert hook.main("pre-tool-use", payload("Write", cwd=root, file_path="live.toml", content="x"), root) == 2
    err = capsys.readouterr().err
    assert "R-GEN broken in live.toml" in err and "Fix: only prompt_live.py writes it" in err
    stray = {**generated, "fixes": {"c.json": "nothing"}}
    write_config(tmp_path, config_data(), stack_data(generated=stray))
    with pytest.raises(ConfigError, match="fixes"):
        load_config(root)


@pytest.mark.parametrize("sources", [{"x/**": ["src/**"]}, {"a/**": "src/**"}, {"a/**": [""]}, ["src/**"]])
def test_generated_sources_name_the_generated_globs(tmp_path, sources):
    """A key that isn't one of the globs would leave that glob with no sources, unnoticed."""
    root = write_config(tmp_path, config_data(), stack_data(generated={"globs": ["a/**"], "sources": sources}))
    with pytest.raises(ConfigError, match="sources"):
        load_config(root)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 2},
        {"level": "extreme"},
        {"rules": "R-GIT"},
        {"protected_branches": []},
        {"stop": {"cap_s": "sixty", "max_blocks": 3}},
        {"dep": {"gate": "maybe"}},
    ],
)
def test_bad_config_values_are_errors_with_a_fix(tmp_path, change):
    root = write_config(tmp_path, config_data(**change))
    with pytest.raises(ConfigError) as e:
        load_config(root)
    assert "Fix:" in str(e.value)


def test_broken_message_shape():
    assert broken(
        "R-CLOCK", "backend/modules/orders/checkout/service.py", 42, "datetime.now() used", "use core.api.now()"
    ) == (
        "R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.\n"
        "Fix: use core.api.now(). Why: docs/rules.md#r-clock"
    )
    assert broken("R-GIT", "git push", None, "force-push", "push without --force.").startswith(
        "R-GIT broken in git push: force-push.\nFix: push without --force. Why:"
    )


def _guard_sources() -> list[Path]:
    return sorted(p for p in GUARD.rglob("*.py") if "tests" not in p.relative_to(GUARD).parts)


def test_guard_imports_only_the_standard_library():
    allowed = set(sys.stdlib_module_names) | {"guard", "__future__"}
    for path in _guard_sources():
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in allowed, f"{path.name} imports {name}"


NETWORK = {"socket", "urllib", "http", "ssl", "ftplib", "smtplib", "xmlrpc", "asyncio", "telnetlib", "imaplib"}
# The one guard file allowed on the network (section 07: make add-dep, to its listed hosts only).
NETWORK_ALLOWED = {"wrappers/add_dep.py"}


def test_guard_never_calls_eval_exec_or_the_network():
    for path in _guard_sources():
        rel = path.relative_to(GUARD).as_posix()
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    assert func.id not in {"eval", "exec", "compile", "__import__"}, f"{rel} calls {func.id}"
                if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "os":
                    bad = func.attr in {"system", "popen"} or func.attr.startswith(("exec", "spawn"))
                    assert not bad, f"{rel} calls os.{func.attr}"
                for kw in node.keywords:
                    shell_true = isinstance(kw.value, ast.Constant) and kw.value.value is True
                    assert not (kw.arg == "shell" and shell_true), f"{rel} runs a shell"
            if isinstance(node, ast.Import | ast.ImportFrom) and rel not in NETWORK_ALLOWED:
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                for name in names:
                    assert name.split(".")[0] not in NETWORK, f"{rel} imports {name}"


# --- 04-review: failing closed ---------------------------------------------------------------------


def _copy_guard(tmp_path: Path) -> Path:
    copy = tmp_path / "repo" / "tools" / "guard"
    copy.parent.mkdir(parents=True)
    subprocess.run(["cp", "-R", str(GUARD), str(copy)], check=True)
    write_config(tmp_path / "repo")
    return copy


@pytest.mark.parametrize("broken_file", ["rules/dep_gate.py", "config.py", "shell.py"])
def test_a_guard_file_that_wont_import_blocks(tmp_path, broken_file):
    """A half-written or damaged guard exits 2 on pre-tool-use (exit 1 would let the call through
    where `onFailure: "block"` is missing), and never traps the agent on stop."""
    copy = _copy_guard(tmp_path)
    (copy / broken_file).write_text("def broken(:\n")
    for event, code in (("pre-tool-use", 2), ("stop", 0), ("post-tool-use", 0)):
        run = subprocess.run(
            [sys.executable, str(copy / "hook.py"), event],
            input=payload(command="ls"),
            capture_output=True,
            text=True,
            cwd=tmp_path,
        )
        assert run.returncode == code, (event, run.stderr)
        if code == 2:
            assert "blocked" in run.stderr and "paste them this message" in run.stderr
            assert "Traceback" not in run.stderr


def test_a_rule_that_hangs_blocks_at_the_deadline(repo, monkeypatch, capsys):
    """A hook Claude Code cancels at its timeout lets the call through (facts F8), so the guard stops
    itself first and blocks."""

    def hang(call: ToolCall, cfg: object) -> Decision | None:
        time.sleep(30)
        return None

    monkeypatch.setattr(hook, "RULES", [hang])
    started = time.monotonic()
    assert hook.run("pre-tool-use", payload(command="ls"), repo, deadline_s=0.3) == 2
    assert time.monotonic() - started < 5
    err = capsys.readouterr().err
    assert "took longer than" in err and "blocked" in err and "Fix:" in err
    assert last_log(repo)["decision"] == "block"
    monkeypatch.setattr(hook, "RULES", [])
    assert hook.run("pre-tool-use", payload(command="ls"), repo, deadline_s=0.3) == 0
    time.sleep(0.5)  # the alarm is off again: nothing fires after the hook answered


def test_the_shim_timeout_must_be_longer_than_the_guards_own():
    assert 5 <= hook.DEADLINE_S <= 20  # plan 04 T7 sets the PreToolUse shim's `timeout` above this


def test_a_log_folder_that_cant_be_written_changes_nothing(tmp_path, monkeypatch, capsys):
    repo = write_config(tmp_path / "repo")
    (repo / ".rekha").mkdir(exist_ok=True)
    (repo / ".rekha" / "logs").write_text("a file where the folder should be\n")

    def block_all(call: ToolCall, cfg: object) -> Decision:
        return Decision("block", "R-GIT", "no")

    monkeypatch.setattr(hook, "RULES", [block_all])
    assert hook.main("pre-tool-use", payload(command="ls"), repo) == 2
    monkeypatch.setattr(hook, "RULES", [])
    assert hook.main("pre-tool-use", payload(command="ls"), repo) == 0
    assert hook.main("stop", "{}", repo) == 0
    assert hook.main("post-tool-use", "{}", repo) == 0


def test_an_ask_in_a_skills_command_blocks_and_says_why(tmp_path, capsys):
    """PreSkillShellCommand has no prompt (facts F46): an ask (a click, R034) stops the command anyway,
    so the guard says so itself instead of sending an ask the event can't show."""
    data_config = config_data()
    data_config["ask"] = {**data_config["ask"], "paths": ["tools/guard/**"]}
    repo = write_config(tmp_path / "repo", data_config)
    data = json.loads(payload(command="echo x >> tools/guard/config.toml", cwd=repo))
    assert hook.main("pre-tool-use", json.dumps(data), repo) == 0
    out, _ = capsys.readouterr()
    assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "ask"
    data["hook_event_name"] = "PreSkillShellCommand"
    assert hook.main("pre-tool-use", json.dumps(data), repo) == 2
    out, err = capsys.readouterr()
    assert out == "" and "R-GUARDS" in err and "can't wait for the owner's click" in err
    assert "run the command yourself" in err
