"""`make db-reset` (tools/db_reset.py): agents tell owners to "reset the local database", so there is a command. It
touches only this folder's own Compose project, and only after the person types the database's name in a terminal."""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.pack.conftest import load_tool


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("DJANGO_SETTINGS_MODULE", raising=False)
    return load_tool("tools/db_reset.py")


def fake_run(calls, code=0):
    def run(argv, **kwargs):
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
    assert down[0] == ["docker", "compose", "down", "--volumes"]
    assert (
        down[1]["COMPOSE_PROJECT_NAME"] == env["COMPOSE_PROJECT_NAME"] and down[1]["APP_DB_NAME"] == env["APP_DB_NAME"]
    )
    assert start[0][:2] == [sys.executable, str(tool.ROOT / "tools" / "setup.py")] and start[0][2] == "--db-only"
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
    assert "make db-reset" in (repo / "AGENTS.md").read_text()
