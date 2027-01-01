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
    assert keys == ["APP_DB_NAME", "APP_DB_PORT", "APP_WEB_PORT", "COMPOSE_PROJECT_NAME", "REKHA_TOOLS_PATH"]
    assert all(re.fullmatch(r"[A-Z_]+=[a-z0-9_-]+", line) for line in out[:-1])
    assert re.fullmatch(r"REKHA_TOOLS_PATH=\S*", out[-1])  # the pinned pnpm's folder once setup put it there


def test_the_tools_path_is_the_pinned_pnpms_folder_once_it_is_installed(tmp_path, monkeypatch):
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("REKHA_TOOLS_DIR", raising=False)
    (tmp_path / "package.json").write_text('{"packageManager": "pnpm@12.27.0"}')
    assert tool.pinned_pnpm(tmp_path) == "12.27.0" and tool.tools_path(tmp_path) == ""
    bin_dir = tool.pnpm_home("12.27.0") / "bin"
    assert str(bin_dir).startswith(str(tmp_path / "cache" / "rekha" / "tools" / "pnpm-12.27.0-"))
    bin_dir.mkdir(parents=True)
    (bin_dir / "pnpm").write_text("")
    assert tool.tools_path(tmp_path) == str(bin_dir)
    env = tool.with_tools({"PATH": "/usr/bin"}, tmp_path)
    assert env["PATH"].split(":")[0] == str(bin_dir)


def test_a_cloud_sessions_other_node_goes_first_on_path_when_the_repo_needs_it(tmp_path, monkeypatch):
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.setattr(tool, "NODES", str(tmp_path / "node{}/bin"))
    (tmp_path / "package.json").write_text('{"engines": {"node": ">=24"}}')
    node = tmp_path / "node24/bin"
    node.mkdir(parents=True)
    (node / "node").write_text("")
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    assert tool.tools_path(tmp_path) == ""  # a person's own computer: their Node, and setup says when it is too old
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    assert tool.with_tools({"PATH": f"/usr/bin:{node}"}, tmp_path)["PATH"] == f"{node}:/usr/bin"


def test_worktree_env_override_by_variable(monkeypatch, capsys):
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.setenv("APP_DB_PORT", "5999")
    tool.main(["--folder", "shop"])
    assert "APP_DB_PORT=5999" in capsys.readouterr().out
    monkeypatch.setenv("APP_DB_PORT", "not-a-port")
    assert tool.main(["--folder", "shop"]) == 2
    assert "APP_DB_PORT" in capsys.readouterr().err


def test_two_test_runs_never_share_a_database_port_or_compose_project(rendered, odd, derive):
    """The sample tests of two worktrees can run at the same time. The database name, the ports and the
    Compose project come from the folder name, so each test run puts its own token in its sample
    folders' names: with fixed names both runs used one container, and one run's clean-up removed it."""
    from tests.pack import conftest

    assert len(conftest.SESSION) == 6
    for folder in (rendered("min-low"), rendered("full-high"), odd):
        assert folder.name.endswith(conftest.SESSION), folder.name
        mine = derive(folder.name)
        theirs = derive(folder.name.replace(conftest.SESSION, "000000"))
        assert mine.db_name != theirs.db_name and mine.compose_project != theirs.compose_project
    assert conftest.sample_folder_name("copy").endswith(conftest.SESSION)


# --- review of the try fixes: the tool folder that goes first on PATH ----------------------------------------


def _pnpm_in(tool, tmp_path):
    (tmp_path / "package.json").write_text('{"packageManager": "pnpm@12.27.0"}')
    bin_dir = tool.pnpm_home("12.27.0") / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "pnpm").write_text("")
    return bin_dir


def test_a_relative_tools_folder_never_puts_a_relative_folder_on_path(tmp_path, monkeypatch):
    """Review: REKHA_TOOLS_DIR=.tools would put `.tools/pnpm-…/bin` first on PATH, which each step then reads
    from its own working folder (frontend/, say): a folder inside the repo that anyone working there can fill."""
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("REKHA_TOOLS_DIR", ".tools")
    bin_dir = _pnpm_in(tool, tmp_path)
    assert bin_dir.is_absolute()
    assert tool.tools_path(tmp_path) == str(tmp_path.resolve() / ".tools" / bin_dir.parts[-2] / "bin")


@pytest.mark.parametrize("odd", ["my tools", "to$(shell touch x)ols", "to#ols", "to:ols"])
def test_a_tools_folder_make_or_path_cant_carry_is_never_half_used(tmp_path, monkeypatch, capsys, odd):
    """Review: make reads the printed line as make syntax (`$(…)` would run, `#` cuts it, a space splits it) and
    `:` splits PATH. Such a folder isn't put on PATH by make or by verify (it was by verify alone), and
    `usable_tools_home` lets setup say so before it installs anything there."""
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.setenv("REKHA_TOOLS_DIR", str(tmp_path / odd))
    _pnpm_in(tool, tmp_path)
    assert tool.tools_path(tmp_path) == "" and tool.with_tools({"PATH": "/usr/bin"}, tmp_path) == {"PATH": "/usr/bin"}
    assert not tool.usable_tools_home()
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    assert tool.main(["--folder", "shop"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "REKHA_TOOLS_PATH="
    monkeypatch.setenv("REKHA_TOOLS_DIR", str(tmp_path / "plain"))
    assert tool.usable_tools_home()


# --- the browser tests' own database and servers (try 4: their made-up rows stayed in the owner's demo data) ---------


def test_the_browser_tests_get_their_own_database_and_ports(capsys, monkeypatch):
    for name in ("APP_DB_NAME", "APP_DB_PORT", "APP_WEB_PORT", "COMPOSE_PROJECT_NAME"):
        monkeypatch.delenv(name, raising=False)
    tool = load_tool("tools/worktree_env.py")
    mine = tool.current("shop")
    theirs = tool.browser_tests(mine)
    assert theirs["APP_DB_NAME"] == mine["APP_DB_NAME"] + "_e2e"
    assert int(theirs["APP_WEB_PORT"]) == int(mine["APP_WEB_PORT"]) + 2000
    # one Postgres for both: nothing more to start
    assert theirs["APP_DB_PORT"] == mine["APP_DB_PORT"]
    assert theirs["COMPOSE_PROJECT_NAME"] == mine["COMPOSE_PROJECT_NAME"]
    assert tool.main(["--folder", "shop", "--browser-tests"]) == 0
    printed = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    assert theirs.items() <= printed.items()


def test_the_browser_tests_always_run_on_the_local_settings(capsys, monkeypatch):
    """A shell set up for another environment (DJANGO_SETTINGS_MODULE, DATABASE_URL) would otherwise send the
    migration, the demo logins and what the tests type to that environment's database."""
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "config.settings.production")
    tool = load_tool("tools/worktree_env.py")
    assert tool.main(["--browser-tests"]) == 0
    assert "DJANGO_SETTINGS_MODULE=config.settings.local" in capsys.readouterr().out.splitlines()
    assert tool.main([]) == 0
    assert "DJANGO_SETTINGS_MODULE" not in capsys.readouterr().out  # `make` leaves the shell's own alone


def test_no_worktrees_dev_ports_are_anothers_browser_test_ports():
    """Django's port, the page's (+1000), and the browser tests' own two: four ranges that never meet."""
    tool = load_tool("tools/worktree_env.py")
    web = set(tool.WEB_PORTS)
    ranges = [set(tool.DB_PORTS), web] + [{p + offset for p in web} for offset in (1000, 2000, 3000)]
    assert tool.BROWSER_TESTS_PORT_OFFSET == 2000
    assert len(set().union(*ranges)) == sum(len(r) for r in ranges)


@pytest.mark.parametrize("name", ["x" * 63, "shop_" + "é" * 29, "a" * 60])
def test_a_long_database_name_never_loses_the_ending_that_keeps_the_two_apart(name):
    """Postgres cuts a name at 63 bytes: with the ending cut off, the browser tests' database, which is emptied
    at every run, would be the one `make dev` uses."""
    tool = load_tool("tools/worktree_env.py")
    theirs = tool.browser_tests({"APP_DB_NAME": name, "APP_WEB_PORT": "8100"})["APP_DB_NAME"]
    assert theirs.endswith("_e2e") and len(theirs.encode()) <= 63 and theirs != name
    other = tool.browser_tests({"APP_DB_NAME": name[:-1] + "z", "APP_WEB_PORT": "8100"})["APP_DB_NAME"]
    assert other != theirs  # two long names that start the same stay two


def test_a_web_port_too_high_for_the_browser_tests_is_a_clear_error(monkeypatch, capsys):
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.setenv("APP_WEB_PORT", "63000")
    assert tool.main([]) == 0  # the app itself still runs there
    capsys.readouterr()
    assert tool.main(["--browser-tests"]) == 2
    err = capsys.readouterr().err
    assert "APP_WEB_PORT" in err and "62535" in err and "Fix:" in err


# --- what setup settled on for one folder ------------------------------------------------------------------------


def test_what_was_settled_holds_for_that_folder_and_not_for_a_copy_of_it(tmp_path, derive):
    import shutil

    tool = load_tool("tools/worktree_env.py")
    shop = tmp_path / "a" / "shop"
    shop.mkdir(parents=True)
    assert tool.of(shop) == derive("shop")
    moved = tool.settle(shop, db_port=5777)
    assert moved.db_port == 5777 and moved.db_name == derive("shop").db_name
    assert tool.settle(shop, name="shop-1a2b3c").db_name == derive("shop-1a2b3c").db_name
    assert tool.of(shop).db_port == 5777  # the port that was settled stays
    shutil.copytree(shop, tmp_path / "b" / "shop")
    assert tool.of(tmp_path / "b" / "shop") == derive("shop")
    shop.rename(tmp_path / "shop")  # moved: its database comes along
    shop = tmp_path / "shop"
    assert tool.of(shop).db_name == derive("shop-1a2b3c").db_name and tool.of(shop).db_port == 5777
    assert not tool.owns_database(shop)
    tool.settle(shop, project=tool.of(shop).compose_project)
    (tmp_path / "a" / "shop").mkdir()  # and what comes in its old place changes nothing
    assert tool.owns_database(shop) and not tool.owns_database(tmp_path / "a" / "shop")
    (shop / tool.SETTLED).write_text("half a fi")
    assert tool.of(shop) == derive("shop")
