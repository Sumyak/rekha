import re

import pytest

from tests.pack.conftest import load_tool


@pytest.fixture(scope="module")
def derive():
    return load_tool("tools/worktree_env.py").derive


def test_worktree_env_is_stable_and_distinct(derive):
    assert derive("shop") == derive("shop")
    assert derive("shop").db_port != derive("shop-task-12").db_port
    assert derive("shop").db_name != derive("shop-task-12").db_name


@pytest.mark.parametrize("name", ["my app (2)", "x" * 90, "données", "-", "", "Ünï Cödé ✓", "123", "a.b"])
def test_worktree_env_odd_names(derive, name):
    e = derive(name)
    assert re.fullmatch(r"[a-z][a-z0-9_]{0,62}", e.db_name)
    assert re.fullmatch(r"[a-z0-9][a-z0-9_-]*", e.compose_project)
    assert 5500 <= e.db_port < 5900 and 8100 <= e.web_port < 8500


def test_worktree_env_name_is_cut_to_40_characters_plus_a_hash(derive):
    e = derive("x" * 90)
    assert e.db_name == "app_" + "x" * 40 + "_" + e.db_name[-6:]
    assert derive("x" * 90).db_name != derive("x" * 91).db_name  # the hash still tells them apart


def test_worktree_env_port_clash_moves_to_next_free(derive):
    first = derive("shop")
    moved = derive("shop", taken_ports={first.db_port, first.web_port})
    assert moved.db_port != first.db_port and moved.web_port != first.web_port
    assert moved.db_name == first.db_name  # only the ports move
    assert 5500 <= moved.db_port < 5900
    wrap = derive("shop", taken_ports=set(range(5500, 5899)) - {first.db_port} | {first.db_port})
    assert wrap.db_port == 5899  # wraps around inside the range


def test_worktree_env_every_port_taken_is_a_clear_error(derive):
    with pytest.raises(RuntimeError, match="APP_DB_PORT"):
        derive("shop", taken_ports=set(range(5500, 5900)))


def test_worktree_env_prints_key_value_lines(capsys):
    tool = load_tool("tools/worktree_env.py")
    assert tool.main(["--folder", "shop"]) == 0
    out = capsys.readouterr().out.splitlines()
    keys = [line.split("=", 1)[0] for line in out]
    assert keys == ["APP_DB_NAME", "APP_DB_PORT", "APP_WEB_PORT", "COMPOSE_PROJECT_NAME"]
    assert all(re.fullmatch(r"[A-Z_]+=[a-z0-9_-]+", line) for line in out)


def test_worktree_env_override_by_variable(monkeypatch, capsys):
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.setenv("APP_DB_PORT", "5999")
    tool.main(["--folder", "shop"])
    assert "APP_DB_PORT=5999" in capsys.readouterr().out
    monkeypatch.setenv("APP_DB_PORT", "not-a-port")
    assert tool.main(["--folder", "shop"]) == 2
    assert "APP_DB_PORT" in capsys.readouterr().err
