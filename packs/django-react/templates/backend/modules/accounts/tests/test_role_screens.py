import json

import pytest

from modules.accounts.roles import Role, load_role_screens


def write(tmp_path, data):
    path = tmp_path / "role_screens.json"
    path.write_text(json.dumps(data))
    return path


def test_the_shipped_file_names_every_role():
    assert set(load_role_screens()) == set(Role)


def test_a_missing_role_is_refused(tmp_path):
    data = {role.value: ["home"] for role in Role}
    data.pop(next(iter(data)))
    with pytest.raises(ValueError, match="must name every role"):
        load_role_screens(write(tmp_path, data))


def test_an_unknown_role_is_refused(tmp_path):
    data = {role.value: ["home"] for role in Role} | {"stranger": ["x"]}
    with pytest.raises(ValueError, match="unknown"):
        load_role_screens(write(tmp_path, data))


def test_a_repeated_screen_is_refused(tmp_path):
    data = {role.value: ["home", "home"] for role in Role}
    with pytest.raises(ValueError, match="each screen id once"):
        load_role_screens(write(tmp_path, data))
