import dataclasses
import json
import shutil
import tomllib

import pytest

from rekha import CORE
from rekha.pack import Pack, PackError, load_pack
from rekha.profile import NEVER_MENU, Profile, load_profile
from rekha.render import render
from rekha.rules import (
    CheckSpec,
    RuleInstance,
    load_capabilities,
    load_default_rules,
    profile_flags,
    resolve_rules,
    slug,
    unchecked_rules,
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
    return Profile.from_dict(data)


def rule_ids(name: str, pack: Pack | None = None, **answers) -> set[str]:
    pack = pack or load_pack(FIXTURES, "pack-mini")
    return {r.id for r in resolve_rules(profile_with(name, **answers), pack)}


def by_id(name: str, **answers) -> dict[str, RuleInstance]:
    return {r.id: r for r in resolve_rules(profile_with(name, **answers), load_pack(FIXTURES, "pack-mini"))}


def test_capability_ids_match_section_06():
    assert len(caps) == 25 and {"boundary", "banned-api", "rule-test", "ui-states"} <= set(caps)


def test_never_menu_matches_section_05_and_the_schema():
    menu = {c for c, spec in caps.items() if spec.never_menu}
    assert menu == set(NEVER_MENU)
    schema = json.loads((CORE / "profile.schema.json").read_text())
    assert set(schema["$defs"]["params"]) == menu
    for cap in menu:  # the params the profile accepts are the params the capability declares
        assert sorted(schema["$defs"]["params"][cap]["properties"]) == sorted(caps[cap].params), cap


def test_rules_toml_has_the_30_default_rules():
    assert len(default_rules) == 30 and all(c in caps for r in default_rules for c in r.capabilities)
    assert len({r.id for r in default_rules}) == 30
    assert all(r.text and r.moments for r in default_rules)
    assert [r.id for r in default_rules][:3] == ["R-SECRETS", "R-GIT", "R-TESTS"]
    assert default_rules[-1].id == "R-MAP"


def test_slugs():
    assert slug("R-NEVER-1") == "r_never_1" and slug("R-A11Y") == "r_a11y"


def test_the_default_rules_are_on_in_every_repo():
    """Nobody picks a level: a rule is on because of an answer or a part the pack has, never a set size."""
    follow = {"R-TENANT", "R-AI", "R-PII", "R-APPEND", "R-STAGE", "R-ROLES", "R-PURE", "R-SAST"}
    always = {r.id for r in default_rules} - follow
    assert always <= rule_ids("min-low.json") and always <= rule_ids("full-high.json")
    assert {f"R-NEVER-{i}" for i in range(1, 5)} <= rule_ids("full-high.json")


def test_house_style_rules_warn_and_the_rest_stop():
    warn = {r.id for r in default_rules if r.warn}
    assert warn == {"R-CLOCK", "R-ENV", "R-LOGS", "R-LINKS", "R-TOKENS", "R-STATES", "R-TODO"}
    assert all(r.warn == (r.id in warn) for r in by_id("full-high.json").values())  # a never always stops


def test_some_rules_follow_an_answer():
    assert "R-TENANT" in rule_ids("min-low.json", E3=True) and "R-AI" in rule_ids("min-low.json", B4=True)
    assert "R-PII" not in rule_ids("min-low.json", B2=[])
    assert "R-PII" in rule_ids("min-low.json", B2=["payments"])
    assert "R-APPEND" in rule_ids("min-low.json", B5=["stock.Count"])
    assert "R-APPEND" not in rule_ids("min-low.json")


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
    assert (r.state, r.text) == ("active", "Never call the payment provider outside payments")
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
    assert by_id("min-low.json")["R-COOLDOWN"].checks[0].params == {"days": 3}
    assert by_id("min-low.json")["R-CVE"].checks[0].params == {"audit": "pr"}
    assert rules["R-CVE"].checks[0].params == {"audit": "pr+nightly"}
    assert rules["R-PII"].checks[0].params["data"] == ["personal"]


def without(pack, *gone):
    return dataclasses.replace(pack, capabilities={k: v for k, v in pack.capabilities.items() if k not in gone})


def test_a_standard_rule_the_pack_cant_check_is_dropped_and_listed(pack):  # section 06
    profile, lacking = profile_with("min-low.json"), without(pack, "a11y", "secret-scan")
    rules = {r.id: r for r in resolve_rules(profile, lacking)}
    found = {r.id: (r.missing, r.whole) for r in unchecked_rules(profile, lacking)}
    assert "R-A11Y" not in rules and found == {"R-A11Y": (("a11y",), True), "R-SECRETS": (("secret-scan",), False)}
    assert [c.capability for c in rules["R-SECRETS"].checks] == ["deny-read"]  # one of its two checks is still there
    assert unchecked_rules(profile, pack) == []


def test_an_owners_never_the_pack_cant_check_is_an_error(pack):
    with pytest.raises(PackError, match="pack-mini has no check for pii-guard"):
        resolve_rules(profile_with("all-nevers.json"), without(pack, "pii-guard"))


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


def test_jobs_ai_and_sensitive_data_flags_come_from_the_answers(pack):
    flags = profile_flags(profile_with("min-low.json", E4=True, B4=False, B2=["payments"]), pack)
    assert flags == {
        "has_ui": True,
        "has_db": True,
        "has_api_contract": True,
        "has_jobs": True,
        "has_ai": False,
        "has_sensitive_data": True,
    }
    assert profile_flags(profile_with("min-low.json", B2=[]), pack)["has_sensitive_data"] is False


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
    for name in ("capabilities.toml", "rules.toml", "stakes.toml"):
        assert tomllib.loads((CORE / name).read_text())["schema_version"] == 1


def test_profile_fixture_loads():
    assert load_profile(fixture("full-high.json")).answers["B2"] == ["personal"]


# --- plan 08 T0: a rule's state lives in the profile; rules.json carries text, source, waiting, fingerprint -----

ROW_KEYS = ["id", "slug", "text", "source", "state", "capabilities", "waiting", "fingerprint", "warn"]


def tool():
    from rekha.shared import rules_tool

    return rules_tool()


def activated(*rows: tuple[str, str]) -> list[dict[str, str]]:
    return [{"rule": rule, "target": target} for rule, target in rows]


def test_capability_targets_are_the_shared_scripts():
    """`core/capabilities.toml` names the target of the three capabilities that wait for code, and the repo's
    `tools/rules.py` (which runs without the plugin) has the same map."""
    named = {c.id: c.target for c in caps.values() if c.target}
    assert named == {"rule-test": "module", "immutable-record": "table", "scoped-data": "models"}
    assert named == tool().TARGETS
    for cap_id, key in named.items():  # the target is one of the capability's params, and its pending text names it
        assert key in caps[cap_id].params and "{" + key + "}" in (caps[cap_id].pending or ""), cap_id


SIDES = load_pack(FIXTURES.parents[1], "django-react").layout["sides"]


def test_every_capability_names_its_derived_keys():
    """Plan 08 T3: every capability a never may use names the keys of its check data that follow from the never's
    params alone (none is missing), and the repo's `tools/rules.py`, which compares them, has the same map."""
    menu = {c.id for c in caps.values() if c.never_menu}
    missing = sorted(c for c in menu if caps[c].derived is None)
    assert not missing, f"core/capabilities.toml: give these a `derived` list: {', '.join(missing)}"
    assert not [c.id for c in caps.values() if not c.never_menu and c.derived is not None]
    assert {c: caps[c].derived for c in menu} == tool().DERIVED
    for cap_id in menu:  # every derived key is what the shared function writes for a never of that capability
        params = {
            p: ["backend/x/**"] if p in ("allowed", "models", "paths", "commands", "patterns", "places") else "x"
            for p in caps[cap_id].params
        }
        if cap_id in ("immutable-record",):
            params = {"table": "orders.Receipt"}
        for entry in tool().derived_instances(
            {"id": "R-NEVER-1", "text": "t", "capability": cap_id, "params": params}, SIDES
        ):
            assert set(entry) == set(caps[cap_id].derived or ()), cap_id


def test_an_activated_target_is_written_so_the_rule_is_active():
    data = load("full-high.json")
    data["activated"] = activated(("R-NEVER-3", "orders"), ("R-APPEND", "orders.Receipt"))
    rules = {r.id: r for r in resolve_rules(Profile.from_dict(data), load_pack(FIXTURES, "pack-mini"))}
    assert (rules["R-NEVER-3"].state, rules["R-NEVER-3"].waiting) == ("active", ())
    assert (rules["R-APPEND"].state, rules["R-APPEND"].waiting) == ("active", ())
    assert (rules["R-NEVER-2"].state, rules["R-NEVER-2"].waiting) == ("pending", ("orders.PackedOrder",))
    assert rules["R-NEVER-1"].waiting == () and rules["R-NEVER-4"].waiting == ()


def test_one_of_two_targets_activated_leaves_the_other_waiting():
    data = load("full-high.json")
    data["answers"]["B5"] = ["orders.Receipt", "orders.Refund"]
    pack = load_pack(FIXTURES, "pack-mini")
    pending = {r.id: r for r in resolve_rules(Profile.from_dict(data), pack)}["R-APPEND"]
    assert (pending.state, pending.waiting) == ("pending", ("orders.Receipt", "orders.Refund"))
    data["activated"] = activated(("R-APPEND", "orders.Refund"))
    rule = {r.id: r for r in resolve_rules(Profile.from_dict(data), pack)}["R-APPEND"]
    assert (rule.state, rule.waiting) == ("active", ("orders.Receipt",))


def test_fingerprints_are_the_nevers_only():
    rules = by_id("full-high.json")
    nevers = {n["id"]: n for n in load("full-high.json")["nevers"]}
    for rule in rules.values():
        if rule.source == "never":
            assert rule.fingerprint == tool().fingerprint(nevers[rule.id])
        else:
            assert rule.fingerprint is None


@pytest.mark.parametrize(
    "rows,problem",
    [
        ([{"rule": "R-NEVER-9", "target": "orders"}], "R-NEVER-9"),
        ([{"rule": "R-NOPE", "target": "orders"}], "R-NOPE"),
        ([{"rule": "R-NEVER-3", "target": "payments"}], "payments"),
        ([{"rule": "R-NEVER-2", "target": "orders.Receipt"}], "orders.Receipt"),
        ([{"rule": "R-NEVER-1", "target": "orders"}], "R-NEVER-1"),  # banned-api waits for nothing
        ([{"rule": "R-NEVER-4", "target": "orders"}], "R-NEVER-4"),  # prose only
        ([{"rule": "R-NEVER-3"}], "target"),
        ([{"rule": "R-NEVER-3", "target": "orders", "decision": "0002", "by": "x"}], "by"),
        ([{"rule": "r-never-3", "target": "orders"}], "rule"),
        (activated(("R-NEVER-3", "orders"), ("R-NEVER-3", "orders")), "twice"),
    ],
)
def test_profile_schema_refuses_an_unknown_rule_or_target(rows, problem):
    from rekha.profile import validate_profile

    data = load("full-high.json") | {"activated": rows}
    found = validate_profile(data)
    assert found and any(problem in f"{p.path} {p.message} {p.fix}" for p in found), found


def test_profile_schema_accepts_activated():
    from rekha.profile import dump_profile, validate_profile

    data = load("full-high.json") | {
        "activated": activated(("R-NEVER-3", "orders"), ("R-NEVER-2", "orders.PackedOrder"), ("R-APPEND", "x.Y"))
    }
    assert validate_profile(data) == []  # a default rule's targets are checked when the rules are resolved
    assert Profile.from_dict(data).to_dict()["activated"] == data["activated"]
    text = dump_profile(Profile.from_dict(data).to_dict())
    assert text.index('"nevers"') < text.index('"activated"') < text.index('"modules"')
    assert "activated" not in Profile.from_dict(load("full-high.json")).to_dict()  # no row, no key


def test_a_default_rules_unknown_target_stops_the_resolve():
    from rekha.rules import RulesDataError

    data = load("full-high.json") | {"activated": activated(("R-APPEND", "orders.Nope"))}
    with pytest.raises(RulesDataError, match=r"R-APPEND.*orders\.Nope"):
        resolve_rules(Profile.from_dict(data), load_pack(FIXTURES, "pack-mini"))
    data = load("full-high.json") | {"activated": activated(("R-TESTS", "orders"))}
    with pytest.raises(RulesDataError, match="R-TESTS"):
        resolve_rules(Profile.from_dict(data), load_pack(FIXTURES, "pack-mini"))


# --- the rendered rules.json (the django-react pack) ---------------------------------------------------------------


def rendered_rules(rendered, name: str) -> list[dict]:
    return json.loads((rendered(name) / "tools/checks/rules.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_rules_json_carries_text_source_waiting_and_fingerprint(rendered, name):
    rows = rendered_rules(rendered, name)
    nevers = {n["id"]: n for n in load(f"{name}.json")["nevers"]}
    texts = {r.id: r.text for r in default_rules}
    for row in rows:
        assert list(row) == ROW_KEYS, row["id"]
        assert row["source"] in ("default", "never") and row["state"] in ("active", "pending", "prose-only")
        assert isinstance(row["waiting"], list) and all(isinstance(t, str) for t in row["waiting"])
        if row["source"] == "never":
            assert row["text"] == nevers[row["id"]]["text"]
            assert row["fingerprint"] == tool().fingerprint(nevers[row["id"]])
        else:
            assert row["text"] == texts[row["id"]] and row["fingerprint"] is None
        assert (row["state"] == "pending") == (bool(row["waiting"]) and row["state"] != "active"), row
    assert [r["id"] for r in rows if r["source"] == "never"] == list(nevers)
    if name == "full-high":
        by = {r["id"]: r for r in rows}
        assert by["R-NEVER-2"]["waiting"] == ["orders.PackedOrder"] and by["R-NEVER-2"]["state"] == "pending"
        assert by["R-NEVER-3"]["waiting"] == ["orders"] and by["R-APPEND"]["waiting"] == ["orders.Receipt"]
        assert by["R-NEVER-4"]["capabilities"] == [] and by["R-NEVER-4"]["state"] == "prose-only"


def test_rule_text_in_rules_json_is_the_profiles_word_for_word(tmp_path):
    from tests.pack.conftest import render_variant

    text = "Never show a buyer's <email> & \"phone\" to staff — not even 'once'\\n ✓"

    def edit(data):
        data["nevers"].append({"id": "R-NEVER-2", "text": text, "capability": "prose-only", "reason": "people decide"})

    repo = render_variant(tmp_path, "words", edit)
    rows = {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text(encoding="utf-8"))}
    assert rows["R-NEVER-2"]["text"] == text
    raw = (repo / "tools/checks/rules.json").read_text(encoding="utf-8")
    assert '<email> & \\"phone\\"' in raw and "✓" in raw  # not escaped for HTML, not \\u-escaped


def test_an_activated_target_is_not_pending_after_a_render(tmp_path):
    from tests.pack.conftest import render_variant

    def edit(data):
        data["activated"] = activated(("R-NEVER-3", "orders"), ("R-APPEND", "orders.Receipt"))

    repo = render_variant(tmp_path, "active", edit, profile="full-high")
    rows = {r["id"]: r for r in json.loads((repo / "tools/checks/rules.json").read_text(encoding="utf-8"))}
    assert (rows["R-NEVER-3"]["state"], rows["R-NEVER-3"]["waiting"]) == ("active", [])
    assert (rows["R-APPEND"]["state"], rows["R-APPEND"]["waiting"]) == ("active", [])
    assert (rows["R-NEVER-2"]["state"], rows["R-NEVER-2"]["waiting"]) == ("pending", ["orders.PackedOrder"])
    planted = repo / "backend/tests/rules/planted"
    assert (planted / "r_never_3.py").is_file() and (planted / "r_append.py").is_file()
    assert not (planted / "r_never_2.py").exists()
    before = (repo / "tools/checks/rules.json").read_bytes()
    render(repo / ".rekha/profile.json", repo)  # a re-render keeps the state: it is in the profile
    assert (repo / "tools/checks/rules.json").read_bytes() == before
