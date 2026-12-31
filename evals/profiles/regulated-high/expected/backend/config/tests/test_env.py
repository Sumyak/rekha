import pytest

from config.env import Env, MissingSetting


@pytest.fixture
def env():
    return Env()


def test_str_returns_the_value_or_the_default(env, monkeypatch):
    monkeypatch.setenv("APP_TEST_VALUE", "hello")
    assert env.str("APP_TEST_VALUE") == "hello"
    assert env.str("APP_TEST_MISSING", "fallback") == "fallback"


def test_a_missing_required_setting_names_it_and_the_fix(env, monkeypatch):
    monkeypatch.delenv("APP_TEST_MISSING", raising=False)
    with pytest.raises(MissingSetting, match="APP_TEST_MISSING.*Fix:"):
        env.str("APP_TEST_MISSING")


@pytest.mark.parametrize(("raw", "expected"), [("1", True), ("true", True), ("YES", True), ("off", False), ("", False)])
def test_bool_table(env, monkeypatch, raw, expected):
    monkeypatch.setenv("APP_TEST_FLAG", raw)
    assert env.bool("APP_TEST_FLAG") is expected


def test_bool_rejects_nonsense(env, monkeypatch):
    monkeypatch.setenv("APP_TEST_FLAG", "maybe")
    with pytest.raises(MissingSetting, match="APP_TEST_FLAG"):
        env.bool("APP_TEST_FLAG")


def test_int_and_list(env, monkeypatch):
    monkeypatch.setenv("APP_TEST_NUMBER", "42")
    monkeypatch.setenv("APP_TEST_HOSTS", "a.example.test, b.example.test ,")
    assert env.int("APP_TEST_NUMBER") == 42
    assert env.list("APP_TEST_HOSTS") == ["a.example.test", "b.example.test"]
    assert env.list("APP_TEST_NONE", ["x"]) == ["x"]
    monkeypatch.setenv("APP_TEST_NUMBER", "forty")
    with pytest.raises(MissingSetting, match="APP_TEST_NUMBER"):
        env.int("APP_TEST_NUMBER")


@pytest.mark.parametrize(("method", "raw"), [("str", ""), ("str", "  "), ("list", ""), ("list", "  "), ("list", " , ")])
def test_a_required_setting_that_is_set_but_empty_counts_as_missing(env, monkeypatch, method, raw):
    monkeypatch.setenv("APP_TEST_EMPTY", raw)
    with pytest.raises(MissingSetting, match="APP_TEST_EMPTY.*Fix:"):
        getattr(env, method)("APP_TEST_EMPTY")


def test_an_empty_value_still_wins_over_a_default(env, monkeypatch):
    monkeypatch.setenv("APP_TEST_EMPTY", "")
    assert env.str("APP_TEST_EMPTY", "fallback") == ""
    assert env.list("APP_TEST_EMPTY", ["x"]) == []


def test_a_key_comes_from_the_file_its_variable_names(env, monkeypatch, tmp_path):
    monkeypatch.setenv("APP_TEST_KEY", "from the shell")
    assert env.secret("APP_TEST_KEY") == "from the shell"
    (tmp_path / "key").write_text("from the file\n")
    monkeypatch.setenv("APP_TEST_KEY_FILE", str(tmp_path / "key"))
    assert env.secret("APP_TEST_KEY") == "from the file"
    (tmp_path / "key").write_text("")
    for path in ("key", "gone"):
        monkeypatch.setenv("APP_TEST_KEY_FILE", str(tmp_path / path))
        with pytest.raises(MissingSetting, match="APP_TEST_KEY_FILE names a"):
            env.secret("APP_TEST_KEY")
    assert env.secret("APP_TEST_OTHER_KEY", "") == ""
