import dataclasses
import json
import shutil
import tomllib

import pytest

from rekha import CORE
from rekha.pack import Pack, PackError, load_pack
from rekha.profile import NEVER_MENU, Profile, load_profile
from rekha.rules import (
    CheckSpec,
    RuleInstance,
    load_capabilities,
    load_default_rules,
    profile_flags,
    resolve_rules,
    slug,
)
from tests.helpers import FIXTURES, fixture, load

caps = load_capabilities()
default_rules = load_default_rules()
UI_RULES = {"R-NAV", "R-LINKS", "R-ROLES", "R-A11Y", "R-TOKENS", "R-STATES"}


@pytest.fixture(scope="module")
def pack() -> Pack:
    return load_pack(FIXTURES, "pack-mini")


def profile_with(name: str, **answers) -> Profile:
    data = load(name)
    data["answers"].update(answers)
    if "B1" in answers:
        data["strictness"] = answers["B1"]
    return Profile.from_dict(data)


def rule_ids(name: str, pack: Pack | None = None, **answers) -> set[str]:
    pack = pack or load_pack(FIXTURES, "pack-mini")
    return {r.id for r in resolve_rules(profile_with(name, **answers), pack)}


def by_id(name: str, **answers) -> dict[str, RuleInstance]:
    return {r.id: r for r in resolve_rules(profile_with(name, **answers), load_pack(FIXTURES, "pack-mini"))}


def test_capability_ids_match_section_06():
    assert len(caps) == 30 and {"boundary", "banned-api", "rule-test", "ui-states"} <= set(caps)


def test_never_menu_matches_section_05_and_the_schema():
    menu = {c for c, spec in caps.items() if spec.never_menu}
    assert menu == set(NEVER_MENU)
    schema = json.loads((CORE / "profile.schema.json").read_text())
    assert set(schema["$defs"]["params"]) == menu
    for cap in menu:  # the params the profile accepts are the params the capability declares
        assert sorted(schema["$defs"]["params"][cap]["properties"]) == sorted(caps[cap].params), cap


def test_rules_toml_has_the_35_default_rules():
    assert len(default_rules) == 35 and all(c in caps for r in default_rules for c in r.capabilities)
    assert len({r.id for r in default_rules}) == 35
    assert all(r.level in ("L", "M", "H") and r.text and r.moments for r in default_rules)
    assert [r.id for r in default_rules][:3] == ["R-SECRETS", "R-GIT", "R-MERGE"]
    assert default_rules[-1].id == "R-MAP"


def test_slugs():
    assert slug("R-NEVER-1") == "r_never_1" and slug("R-A11Y") == "r_a11y"


def test_low_profile_rules():
    ids = rule_ids("min-low.json")
    assert {"R-SECRETS", "R-GIT", "R-TESTS", "R-DONE", "R-DEPS", "R-RULES", "R-MAP"} <= ids
    assert not {"R-LAYERS", "R-CLOCK", "R-ENV", "R-GUARDS", "R-ASK", "R-TOKENS", "R-STATES"} & ids  # M and up


def test_high_profile_has_every_level_rule():
    ids = rule_ids("full-high.json")
    assert {"R-LAYERS", "R-CLOCK", "R-ENV", "R-GUARDS", "R-ASK", "R-TOKENS", "R-STATES", "R-LOGS"} <= ids
    assert {f"R-NEVER-{i}" for i in range(1, 5)} <= ids


def test_answer_rules_apply_at_every_level():  # "Rules that follow an answer, not a level"
    assert "R-TENANT" in rule_ids("min-low.json", E3=True) and "R-AI" in rule_ids("min-low.json", B4=True)
    assert "R-PII" not in rule_ids("min-low.json", B2=[])
    assert "R-PII" in rule_ids("min-low.json", B2=["payments"])
    assert "R-APPEND" in rule_ids("min-low.json", B5=["stock.Count"])
    assert "R-APPEND" not in rule_ids("min-low.json")


def test_r_merge_only_when_a_person_merges():
    assert "R-MERGE" in rule_ids("min-low.json", C2="person")
    assert "R-MERGE" not in rule_ids("min-low.json", C2="agent")
    assert "R-MERGE" not in rule_ids("full-high.json", C2="agent-low-risk")


def test_r_pure_only_with_critical_modules():
    assert "R-PURE" not in rule_ids("min-low.json")
    low = by_id("min-low.json", H1=["stock"])
    assert low["R-PURE"].checks == (CheckSpec("banned-api", {"modules": ["stock"]}),)


def test_r_stage_only_at_pilot():
    assert "R-STAGE" in rule_ids("min-low.json", S1="pilot")
    assert "R-STAGE" not in rule_ids("min-low.json", S1="prototype")
    assert "R-STAGE" not in rule_ids("full-high.json", S1="production")


def test_nevers_become_rule_instances():
    r = by_id("full-high.json")["R-NEVER-1"]
    assert (r.slug, r.source, r.checks[0].capability) == ("r_never_1", "never", "banned-api")
    assert r.checks[0].params == {"pattern": "payment_provider", "allowed": ["backend/modules/payments/**"]}
    assert (r.level, r.state, r.text) == ("L", "active", "Never call the payment provider outside payments")
    assert r.moments == tuple(caps["banned-api"].moments)


def test_prose_only_never_has_no_check():
    r = by_id("full-high.json")["R-NEVER-4"]
    assert r.state == "prose-only" and r.checks == ()
    assert r.reason == "Promises are written by people in free text; no pattern catches them"


def test_rules_whose_target_isnt_written_yet_are_pending():  # SQ7
    rules = by_id("full-high.json")
    assert rules["R-NEVER-2"].state == "pending" and "orders.PackedOrder" in (rules["R-NEVER-2"].missing or "")
    assert rules["R-NEVER-3"].state == "pending" and "orders" in (rules["R-NEVER-3"].missing or "")
    assert rules["R-APPEND"].state == "pending"
    assert rules["R-APPEND"].checks == (CheckSpec("immutable-record", {"table": "orders.Receipt"}),)
    assert rules["R-RULES"].state == "active" and rules["R-TENANT"].state == "active"


def test_default_rules_come_first_in_table_order_then_nevers():
    ids = [r.id for r in resolve_rules(profile_with("full-high.json"), load_pack(FIXTURES, "pack-mini"))]
    table = [r.id for r in default_rules]
    assert ids[: len(ids) - 4] == [i for i in table if i in ids]
    assert ids[-4:] == ["R-NEVER-1", "R-NEVER-2", "R-NEVER-3", "R-NEVER-4"]


def test_rule_params_come_from_the_profile():
    rules = by_id("full-high.json")
    assert rules["R-COOLDOWN"].checks[0].params == {"days": 7}
    assert rules["R-DEPS"].checks[0].params == {"gate": "ask"}
    assert by_id("min-low.json")["R-CVE"].checks[0].params == {"audit": "weekly"}
    assert rules["R-PII"].checks[0].params["data"] == ["personal"]


def test_pack_without_a_capability_is_an_error(pack):  # the pack lacks `a11y`
    lacking = dataclasses.replace(pack, capabilities={k: v for k, v in pack.capabilities.items() if k != "a11y"})
    with pytest.raises(PackError, match="pack-mini has no check for a11y \\(R-A11Y\\)"):
        resolve_rules(profile_with("min-low.json"), lacking)


def test_flags_drop_rules(pack):  # has_ui = false drops R-NAV…R-STATES (section 06)
    no_ui = dataclasses.replace(pack, flags=pack.flags | {"has_ui": False})
    assert not UI_RULES & rule_ids("full-high.json", no_ui)
    assert UI_RULES <= rule_ids("full-high.json", pack)
    no_db = dataclasses.replace(pack, flags=pack.flags | {"has_db": False})
    assert not {"R-MIGR", "R-TENANT", "R-APPEND"} & rule_ids("full-high.json", no_db)
    # without a UI, the missing UI capabilities are no longer an error
    bare = dataclasses.replace(
        no_ui, capabilities={k: v for k, v in pack.capabilities.items() if k not in ("a11y", "nav-map")}
    )
    assert resolve_rules(profile_with("min-low.json"), bare)


def test_jobs_and_ai_flags_come_from_e4_and_b4(pack):
    flags = profile_flags(profile_with("min-low.json", E4=True, B4=False), pack)
    assert flags == {
        "has_ui": True,
        "has_db": True,
        "has_api_contract": True,
        "has_jobs": True,
        "has_ai": False,
    }


def test_load_pack(pack):
    assert pack.name == "pack-mini" and pack.root == FIXTURES / "packs" / "pack-mini"
    assert pack.requires == ["uv", "node", "pnpm", "docker", "gh"]
    assert pack.versions["shelf-tool"] == "1.2.3" and pack.commands["verify"]
    banned = pack.capabilities["banned-api"]
    assert banned.template == "checks/banned_api.toml.j2" and banned.dest is None


def copy_pack(tmp_path, edit):
    root = tmp_path / "root"
    shutil.copytree(FIXTURES / "packs" / "pack-mini", root / "packs" / "pack-mini")
    path = root / "packs" / "pack-mini" / "pack.toml"
    path.write_text(edit(path.read_text()))
    return root


@pytest.mark.parametrize(
    "edit,message",
    [
        (lambda t: t.replace("schema_version = 1", "schema_version = 2"), "newer Rekha"),
        (lambda t: t.replace('name = "pack-mini"', 'name = "other"'), "name"),
        (lambda t: t + "\n[capabilities.teleport]\n", "teleport"),
        (lambda t: t + "\nsurprise = 1\n", "surprise"),
        (
            lambda t: t.replace('template = "checks/banned_api.toml.j2"', 'template = "checks/nope.j2"'),
            "nope.j2",
        ),
        (lambda t: t.replace("has_ui = true", "has_jobs = true"), "has_jobs"),
        (lambda t: t.replace("[capabilities.a11y]\n", "[capabilities.a11y]\ncolour = 1\n"), "colour"),
        (lambda t: t + "\n[[[", "TOML"),
        (lambda t: 'reserved_modules = "auth"\n' + t, "reserved_modules"),
        (lambda t: "reserved_features = [1]\n" + t, "reserved_features"),
    ],
)
def test_bad_packs_are_refused_clearly(tmp_path, edit, message):
    root = copy_pack(tmp_path, edit)
    with pytest.raises(PackError, match=message):
        load_pack(root, "pack-mini")


def test_a_pack_may_reserve_names_and_says_none_by_default(tmp_path):
    assert load_pack(FIXTURES, "pack-mini").reserved_modules == []
    root = copy_pack(tmp_path, lambda t: 'reserved_modules = ["auth"]\nreserved_features = ["api"]\n' + t)
    pack = load_pack(root, "pack-mini")
    assert pack.reserved_modules == ["auth"] and pack.reserved_features == ["api"]


def test_unknown_pack(tmp_path):
    with pytest.raises(PackError, match="no pack `nope`"):
        load_pack(tmp_path, "nope")


def test_capabilities_and_rules_files_carry_schema_version():
    for name in ("capabilities.toml", "rules.toml", "levels.toml"):
        assert tomllib.loads((CORE / name).read_text())["schema_version"] == 1


def test_profile_fixture_loads():
    assert load_profile(fixture("full-high.json")).strictness == "high"
