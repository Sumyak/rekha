"""Names a product's module or first feature can't take in this pack.

A module is a Django app labelled with its own name, so `messages` or `account` would collide with
an app the pack installs and the rendered repo wouldn't start. A first feature called `api` or
`migrations` would shadow the module's own files. The interview and the render refuse these with
the fix, and the scaffolds refuse the same names.
"""

import json
from pathlib import Path

import pytest

from rekha.interview import confirm, record_answer
from rekha.profile import ProfileError
from rekha.render import render
from tests.helpers import FIXTURES, load
from tests.pack.conftest import load_tool, pack_versions


def profile_with(tmp_path: Path, module: str = "stock", feature: str = "count_item") -> Path:
    data = load("min-low.json")
    data["modules"] = {"layers": [[module]], "first": module, "first_feature": feature}
    data["versions"] = pack_versions()
    path = tmp_path / "out" / ".rekha" / "profile.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(data))
    return path


@pytest.mark.parametrize("name", ["messages", "account", "sessions", "auth", "headless", "ninja", "config"])
def test_render_refuses_a_module_named_like_an_installed_app(tmp_path, name):
    with pytest.raises(ProfileError) as raised:
        render(profile_with(tmp_path, module=name), tmp_path / "out")
    text = str(raised.value)
    assert f"`{name}`" in text and "Fix:" in text and "modules.layers[0][0]" in text
    assert not (tmp_path / "out" / "Makefile").exists()  # refused before anything was written


@pytest.mark.parametrize("name", ["api", "migrations", "tests", "models"])
def test_render_refuses_a_first_feature_that_would_shadow_a_module_file(tmp_path, name):
    with pytest.raises(ProfileError) as raised:
        render(profile_with(tmp_path, feature=name), tmp_path / "out")
    assert f"`{name}`" in str(raised.value) and "modules.first_feature" in str(raised.value)


def test_render_refuses_a_first_feature_named_like_a_role(tmp_path):
    """The feature's screen is the route `/<feature>` and a role's home is `/<role>/home`: with the same
    name the router makes the home a child page of the feature's screen, and it never shows.
    `make new-screen` refuses the same thing."""
    role = load("min-low.json")["answers"]["A2"][0]
    with pytest.raises(ProfileError) as raised:
        render(profile_with(tmp_path, feature=role), tmp_path / "out")
    text = str(raised.value)
    assert f"`{role}`" in text and "role" in text and "modules.first_feature" in text and "Fix:" in text
    assert not (tmp_path / "out" / "Makefile").exists()


def test_a_pack_without_screens_lets_a_feature_share_a_roles_name(pack):
    import dataclasses

    from rekha.profile import pack_name_problems

    data = load("min-low.json")
    data["modules"]["first_feature"] = data["answers"]["A2"][0]
    assert [p.path for p in pack_name_problems(data, pack)] == ["modules.first_feature"]
    no_ui = dataclasses.replace(pack, flags={**pack.flags, "has_ui": False})
    assert pack_name_problems(data, no_ui) == []


def test_an_ordinary_name_still_renders(tmp_path):
    render(profile_with(tmp_path, module="order_items", feature="place_order"), tmp_path / "out")
    assert (tmp_path / "out/backend/modules/order_items/place_order/logic.py").is_file()


def test_interview_confirm_refuses_them_with_the_fix(tmp_path, pack):
    draft = tmp_path / ".rekha" / "profile.draft.json"
    data = json.loads((FIXTURES / "answers" / "low.json").read_text())
    for qid, value in data["answers"].items():
        record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", {"layers": [["messages"]], "first": "messages", "first_feature": "send"})
    with pytest.raises(ProfileError, match="`messages`.*Fix:"):
        confirm(draft, tmp_path / ".rekha" / "profile.json", pack, created="2026-12-14")
    assert draft.exists() and not (tmp_path / ".rekha" / "profile.json").exists()


def test_the_scaffolds_refuse_the_same_names_as_the_render(pack):
    common = load_tool("tools/scaffold/scaffold_common.py")
    assert set(pack.reserved_modules) == common.RESERVED_MODULES
    assert set(pack.reserved_features) == common.RESERVED_FEATURES


def test_every_app_label_the_pack_installs_is_reserved(pack, rendered):
    """INSTALLED_APPS' own labels (the last part of each dotted name, allauth's apps included)."""
    import re

    settings = (rendered("full-high") / "backend/config/settings/base.py").read_text()
    apps = re.findall(r'^\s+"([a-z_.]+)",$', settings.split("INSTALLED_APPS")[1].split("]")[0], re.M)
    third_party = [a for a in apps if not a.startswith("modules.")]
    labels = {a.split(".")[-1] if a != "procrastinate.contrib.django" else "procrastinate" for a in third_party}
    assert labels <= set(pack.reserved_modules), labels - set(pack.reserved_modules)


@pytest.mark.parametrize(
    "modules,name",
    [
        ({"layers": [["messages"]], "first": "messages", "first_feature": "send"}, "messages"),
        ({"layers": [["stock"]], "first": "stock", "first_feature": "loader"}, "loader"),
        ({"layers": [["stock"]], "first": "stock", "first_feature": "staff"}, "staff"),
    ],
)
def test_the_interview_refuses_them_when_the_map_is_saved_not_after_the_owners_yes(
    tmp_path, monkeypatch, capsys, modules, name
):
    """Review of try 3: the map was saved, played back and agreed to, and only `confirm` refused the name."""
    from rekha.cli import main

    monkeypatch.chdir(tmp_path)
    assert main(["interview", "answer", "A2", '["staff"]']) == 0
    assert main(["interview", "answer", "modules", json.dumps(modules)]) != 0
    err = capsys.readouterr().err
    assert "modules wasn't saved" in err and f"`{name}`" in err and "Fix:" in err


@pytest.mark.parametrize("name", ["route", "lazy", "loader", "component"])
def test_a_feature_named_like_a_file_the_router_reads_its_own_way_is_refused(tmp_path, pack, name):
    """`routes/loader.tsx` is not a page called loader to the router: the first build stopped on it."""
    assert name in pack.reserved_features
    with pytest.raises(ProfileError, match=f"`{name}`"):
        render(profile_with(tmp_path, feature=name), tmp_path / "out")
    assert name in load_tool("tools/scaffold/new_screen.py").RESERVED_SCREENS


@pytest.mark.parametrize("name", ["staff_", "shop__owner"])
def test_a_name_has_one_underscore_between_words(name):
    """The router drops a `_` at a name's end: the role `staff_` had its home at /staff/home, which no menu opens."""
    from rekha.profile import name_problem

    problem = name_problem(name, "answers.A2[0]", "role")
    assert problem and "one _ between words" in problem.fix
    common = load_tool("tools/scaffold/scaffold_common.py")
    with pytest.raises(common.ScaffoldError, match="one _ between words"):
        common.check_name(name, "module", reserved=set())


def test_a_suggested_name_is_never_longer_than_the_cap():
    from rekha.profile import CODE_NAME_MAX, name_problem, suggest_name

    long = "The Senior Regional Clinic Administrator Who Signs Everything"
    assert name_problem(suggest_name(long, "role"), "x", "role") is None and len(suggest_name(long, "role")) <= (
        CODE_NAME_MAX
    )


# --- the agent is told the names before it proposes the map (try 4: it proposed `ai`, which was then refused) ---------


def next_round(monkeypatch, capsys) -> dict:
    from rekha.cli import main

    capsys.readouterr()
    assert main(["interview", "next"]) == 0
    return json.loads(capsys.readouterr().out)


def test_next_lists_the_taken_names_until_the_map_is_saved(tmp_path, monkeypatch, capsys, pack):
    from rekha.cli import main

    monkeypatch.chdir(tmp_path)
    taken = next_round(monkeypatch, capsys)["names_taken"]
    assert taken["modules"] == sorted(pack.reserved_modules) and "ai" in taken["modules"]
    assert taken["first_feature"] == sorted(pack.reserved_features)
    assert main(["interview", "answer", "A2", '["staff", "owner"]']) == 0
    # a feature can't be called like a role either: the same refusal, so the same list
    assert {"staff", "owner"} <= set(next_round(monkeypatch, capsys)["names_taken"]["first_feature"])
    stock = {"layers": [["stock"]], "first": "stock", "first_feature": "count_item"}
    assert main(["interview", "answer", "modules", json.dumps(stock)]) == 0
    assert "names_taken" not in next_round(monkeypatch, capsys)


def test_every_name_next_lists_is_refused_and_every_refused_name_is_listed(tmp_path, pack):
    """One list: what `next` tells the agent is what the save refuses."""
    from rekha.profile import RESERVED_MODULES, names_taken, pack_name_problems, validate_profile

    data = {"answers": {"A2": ["staff"]}}
    taken = names_taken(data, pack)
    assert set(RESERVED_MODULES) <= set(taken["modules"])
    for name in taken["modules"]:
        draft = {**data, "modules": {"layers": [[name]], "first": name, "first_feature": "count_item"}}
        assert pack_name_problems(draft, pack), name
    for name in taken["first_feature"]:
        draft = {**data, "modules": {"layers": [["stock"]], "first": "stock", "first_feature": name}}
        assert pack_name_problems(draft, pack), name
    for name in RESERVED_MODULES:  # refused with no pack at hand too
        data = load("min-low.json") | {"modules": {"layers": [[name]], "first": name, "first_feature": "x"}}
        assert any(f"`{name}`" in p.message for p in validate_profile(data))


def test_the_init_skill_reads_the_taken_names_before_it_proposes_the_map():
    import rekha

    skill = (rekha.ROOT / "skills/init/SKILL.md").read_text()
    step = next(line for line in skill.splitlines() if line.startswith("- The module map:"))
    assert "`names_taken`" in step and step.index("names_taken") < step.index("Save the map before H1")


def test_a_role_named_like_the_servers_own_address_is_refused(tmp_path, pack):
    """A role's home is `/<role>/home`, and every address under /api goes to the server: `api` had no home page."""
    from rekha.interview import InterviewError

    with pytest.raises(InterviewError, match=r"answers\.A2\[1\].*`api`.*Fix:"):
        record_answer(tmp_path / ".rekha" / "profile.draft.json", "A2", ["staff", "api"], pack=pack)
    config = (pack.root / "templates/frontend/vite.config.ts").read_text()
    assert all(f'"/{name}/": backend' in config for name in pack.reserved_roles)
