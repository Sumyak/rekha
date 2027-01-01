"""`make db-reset` (tools/db_reset.py): agents tell owners to "reset the local database", so there is a command. It
touches only this folder's own Compose project, and only after the person types the database's name in a terminal."""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.pack.conftest import load_tool

AGENT_ENV = (
    "CLAUDECODE",
    "CLAUDE_CODE_SESSION_ID",
    "AI_AGENT",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "CURSOR_AGENT",
    "GROK_SESSION_ID",
    "GEMINI_CLI",
)
SHELL_ENV = (
    "ENVIRONMENT",
    "DJANGO_SETTINGS_MODULE",
    "DOCKER_HOST",
    "COMPOSE_PROJECT_NAME",
    "APP_DB_NAME",
    "APP_DB_PORT",
)


@pytest.fixture
def tool(monkeypatch):
    """The script in an owner's own terminal: these tests themselves may be run by an agent, or through make."""
    for name in (*AGENT_ENV, *SHELL_ENV):
        monkeypatch.delenv(name, raising=False)
    for name in ("worktree_env", "pack_tool_tools_db_reset_py"):  # another test may have loaded a rendered repo's own
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = load_tool("tools/db_reset.py")
    monkeypatch.setattr(
        module, "parents", lambda: ["make", "-zsh", "/Applications/Terminal.app/Contents/MacOS/Terminal"]
    )
    return module


def fake_run(calls, code=0, *, host="unix:///var/run/docker.sock", made_from="", docker_up=True):
    """Docker and setup.py: what only asks Docker something is answered; what changes something is recorded."""

    def run(argv, **kwargs):
        if argv[:2] == ["docker", "context"]:
            return subprocess.CompletedProcess(argv, 0, host + "\n", "")
        if argv[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(argv, 0 if docker_up else 1, made_from + "\n", "")
        calls.append((list(argv), kwargs.get("env", {})))
        return subprocess.CompletedProcess(argv, code)

    return run


def test_it_refuses_without_a_terminal_and_touches_nothing(tool, monkeypatch, capsys):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    assert tool.main([], tty=False) == 2
    err = capsys.readouterr().err
    assert "needs a terminal" in err and "ask the owner to run `make db-reset` themselves" in err and not calls


def test_a_wrong_name_deletes_nothing(tool, monkeypatch, capsys):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    monkeypatch.setattr("builtins.input", lambda prompt: "yes")
    assert tool.main([], tty=True) == 1
    assert "not confirmed, nothing was deleted" in capsys.readouterr().out and not calls


def test_the_right_name_resets_only_this_folders_project(tool, monkeypatch, capsys):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    env = tool.worktree_env.current()
    monkeypatch.setattr("builtins.input", lambda prompt: env["APP_DB_NAME"])
    assert tool.main([], tty=True) == 0
    down, start = calls
    compose = ["docker", "compose", "--project-directory", str(tool.ROOT), "-f", str(tool.ROOT / "docker-compose.yml")]
    assert down[0] == [*compose, "-p", env["COMPOSE_PROJECT_NAME"], "down", "--volumes"]
    assert start[0][:2] == [sys.executable, "-P"]
    assert start[0][2:4] == [str(tool.ROOT / "tools" / "setup.py"), "--db-only"]
    out = capsys.readouterr().out
    assert env["APP_DB_NAME"] in out and "Nothing else is touched" in out and "make dev" in out


def test_it_says_what_it_will_delete_before_asking(tool, monkeypatch, capsys):
    monkeypatch.setattr(tool.subprocess, "run", fake_run([]))
    shown = []
    monkeypatch.setattr("builtins.input", lambda prompt: shown.append(capsys.readouterr().out) or "no")
    tool.main([], tty=True)
    assert "deletes the local database" in shown[0] and "demo logins" in shown[0]


@pytest.mark.parametrize(
    "var,value", [("ENVIRONMENT", "production"), ("DJANGO_SETTINGS_MODULE", "config.settings.production")]
)
def test_it_refuses_where_this_looks_like_production(tool, monkeypatch, var, value):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    monkeypatch.setenv(var, value)
    assert tool.main([], tty=True) == 2 and not calls


def test_it_takes_no_arguments_and_a_failed_docker_stops_it(tool, monkeypatch):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls, code=1))
    assert tool.main(["--all"], tty=True) == 2 and not calls
    monkeypatch.setattr("builtins.input", lambda prompt: tool.worktree_env.current()["APP_DB_NAME"])
    assert tool.main([], tty=True) == 2 and len(calls) == 1  # `down` failed: nothing started after it


def test_the_makefile_runs_it_through_the_tool_python(repo):
    done = subprocess.run(["make", "-n", "db-reset"], cwd=repo, text=True, capture_output=True)
    assert done.returncode == 0 and "tools/db_reset.py" in done.stdout, done.stderr


# --- the review of try 3: what it could still delete ------------------------------------------------------------


def answering_right(tool, monkeypatch) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: tool.worktree_env.derive(tool.ROOT.name).db_name)


@pytest.mark.parametrize("var", AGENT_ENV)
def test_an_agent_is_refused_even_with_a_terminal(tool, monkeypatch, capsys, var):
    """An agent can make itself a terminal (`script`, Python's pty) and type the name: it deleted the database."""
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    answering_right(tool, monkeypatch)
    monkeypatch.setenv(var, "1")
    assert tool.main([], tty=True) == 2 and not calls
    err = capsys.readouterr().err
    assert "a coding agent started this" in err and "ask the owner to run `make db-reset`" in err


@pytest.mark.parametrize(
    "program", ["/opt/homebrew/bin/claude", "claude", "/opt/share/claude/versions/2.1.300", "codex"]
)
def test_an_agent_that_clears_its_variables_is_still_seen_among_the_parents(tool, monkeypatch, program):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    answering_right(tool, monkeypatch)
    monkeypatch.setattr(tool, "parents", lambda: ["make", "/bin/zsh", program, "/sbin/launchd"])
    assert tool.main([], tty=True) == 2 and not calls


def test_parents_names_the_programs_that_started_it():
    module = load_tool("tools/db_reset.py")
    assert module.parents(), "ps said nothing about this process's parents"


def test_a_folder_named_claude_is_not_an_agent(tool):
    assert not tool.run_by_an_agent({}, ["make", "/bin/zsh", "/opt/claude/bin/fish", "tmux"])


@pytest.mark.parametrize("var", ["COMPOSE_PROJECT_NAME", "APP_DB_NAME"])
def test_another_projects_name_in_the_shell_is_refused(tool, monkeypatch, capsys, var):
    """With COMPOSE_PROJECT_NAME set for another project it deleted that project's volume."""
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    answering_right(tool, monkeypatch)
    monkeypatch.setenv(var, "another-project")
    assert tool.main([], tty=True) == 2 and not calls
    err = capsys.readouterr().err
    assert var in err and "another-project" in err and "Nothing was deleted" in err


@pytest.mark.parametrize("host", ["tcp://10.0.0.5:2376", "ssh://deploy@db.example.org", "tcp://127.0.0.1:2375"])
@pytest.mark.parametrize("how", ["variable", "context"])
def test_docker_on_another_machine_is_refused(tool, monkeypatch, capsys, host, how):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls, host=host if how == "context" else "unix:///x.sock"))
    if how == "variable":
        monkeypatch.setenv("DOCKER_HOST", host)
    answering_right(tool, monkeypatch)
    assert tool.main([], tty=True) == 2 and not calls
    err = capsys.readouterr().err
    assert "another machine" in err and host not in err  # an address may hold a login


def test_a_database_made_from_another_folder_of_the_same_name_is_refused(tool, monkeypatch, capsys, tmp_path):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls, made_from=str(tmp_path)))
    answering_right(tool, monkeypatch)
    assert tool.main([], tty=True) == 2 and not calls
    assert str(tmp_path) in capsys.readouterr().err
    for mine in (str(tool.ROOT), str(tmp_path / "moved-away")):  # this folder's, or from before it was moved
        monkeypatch.setattr(tool.subprocess, "run", fake_run([], made_from=mine))
        assert tool.main([], tty=True) == 0


def test_docker_that_is_not_running_is_said_before_the_question(tool, monkeypatch, capsys):
    monkeypatch.setattr(tool.subprocess, "run", fake_run([], docker_up=False))
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked although nothing could be done"))
    assert tool.main([], tty=True) == 2 and "Docker isn't running" in capsys.readouterr().err


@pytest.mark.parametrize("stop", [EOFError, KeyboardInterrupt])
def test_ctrl_c_and_ctrl_d_stop_it_without_a_traceback(tool, monkeypatch, capsys, stop):
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))

    def leave(prompt):
        raise stop

    monkeypatch.setattr("builtins.input", leave)
    assert tool.main([], tty=True) == 1 and not calls
    assert "nothing was deleted" in capsys.readouterr().out


def test_another_compose_file_in_the_shell_is_left_out(tool, monkeypatch):
    """With COMPOSE_FILE set for another project, the old database went and the empty one never started."""
    calls: list = []
    monkeypatch.setattr(tool.subprocess, "run", fake_run(calls))
    answering_right(tool, monkeypatch)
    monkeypatch.setenv("COMPOSE_FILE", "/elsewhere/docker-compose.yml")
    assert tool.main([], tty=True) == 0
    assert len(calls) == 2 and all("COMPOSE_FILE" not in env for _, env in calls)
