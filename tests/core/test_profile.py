import json

import pytest

from rekha.profile import (
    Never,
    Problem,
    Profile,
    ProfileError,
    format_problem,
    load_profile,
    validate_profile,
)
from tests.helpers import fixture, load, with_answer, with_layers, with_nevers, with_role, write_json

# Section 13's example, word for word except the neutral names (R010), plus modules and created.
SECTION_13_EXAMPLE = {
    "schema_version": 1,
    "rekha_version": "0.1.0",
    "pack": "django-react",
    "adapters": ["claude"],
    "answers": {
        "A0": "Corner Shop Orders",
        "A1": "An ordering tool for small shops: owners take orders, staff pack them.",
        "A2": ["owner", "staff", "customer"],
        "A3": "Customer places an order → staff see it → staff mark it packed",
        "S1": "pilot",
        "B1": "high",
        "B2": ["personal"],
        "B4": True,
        "C2": "person",
        "E3": True,
        "E4": True,
        "H1": ["orders", "payments"],
        "F1": "A dense work tool for density; a calm dashboard for tables",
        "F2": "both",
    },
    "sources": {"A0": "owner", "A1": "owner", "E7": "default", "E8": "default"},
    "strictness": "high",
    "nevers": [
        {
            "id": "R-NEVER-1",
            "text": "Never call the payment provider outside payments",
            "capability": "banned-api",
            "params": {"pattern": "payment_provider", "allowed": ["backend/modules/payments/**"]},
        }
    ],
    "versions": {"python": "3.13", "django": "5.2", "node": "24", "typescript": "6"},
    "limits": {"question_budget": 3, "owner_wait_days": 7, "ci_rounds": 2},
    "modules": {
        "layers": [["reports"], ["orders", "payments"]],
        "first": "orders",
        "first_feature": "place_order",
    },
    "created": "2026-12-14",
}


def paths(problems: list[Problem]) -> list[str]:
    return [p.path for p in problems]


def test_section_13_example_is_valid():
    assert validate_profile(SECTION_13_EXAMPLE) == []
    assert validate_profile(load("full-high.json")) == []


def test_min_low_is_valid():
    assert validate_profile(load("min-low.json")) == []


def test_strictness_must_equal_b1():
    problems = validate_profile(load("full-high.json") | {"strictness": "low"})
    assert any(p.path == "strictness" for p in problems)


def test_unknown_schema_version():
    [p] = validate_profile(load("min-low.json") | {"schema_version": 2})
    assert "newer Rekha" in p.message
    assert p.path == "schema_version"


def test_missing_schema_version_stops_too():
    data = load("min-low.json")
    del data["schema_version"]
    [p] = validate_profile(data)
    assert "newer Rekha" in p.message


@pytest.mark.parametrize("name", ["Shop owner", "class", "données", "1st"])
def test_role_and_module_names(name):  # A2, H1 and modules.layers: ^[a-z][a-z0-9_]*$, not a Python keyword
    assert validate_profile(with_role(name))[0].fix.startswith("Use a short name like")
    module_problems = validate_profile(with_layers([[name], ["orders"]]))
    assert module_problems and module_problems[0].path == "modules.layers[0][0]"
    assert module_problems[0].fix.startswith("Use a short name like")


def test_name_fix_suggests_a_valid_slug():
    [p] = validate_profile(with_role("Shop owner"))
    assert "`shop_owner`" in p.fix
    [p] = validate_profile(with_role("données"))
    assert "`donnees`" in p.fix


def test_critical_names_are_checked():
    data = load("full-high.json")
    data["answers"]["H1"] = ["Orders"]
    assert "answers.H1[0]" in paths(validate_profile(data))


def test_reserved_module_names():  # core, accounts, ai belong to the pack
    assert validate_profile(with_layers([["core"], ["core"]]))
    for name in ("core", "accounts", "ai"):
        [p] = validate_profile(with_layers([["orders"], [name]]))
        assert p.path == "modules.layers[1][0]" and "pack" in p.message


def test_a_module_appears_once():
    problems = validate_profile(with_layers([["orders"], ["orders"]]))
    assert paths(problems) == ["modules.layers[1][0]"]


def test_never_ids_and_capabilities():
    base = load("full-high.json")["nevers"]
    gap = [dict(base[0]), dict(base[1], id="R-NEVER-3")]
    assert paths(validate_profile(with_nevers(gap))) == ["nevers[1].id"]
    repeat = [dict(base[0]), dict(base[1], id="R-NEVER-1")]
    assert paths(validate_profile(with_nevers(repeat))) == ["nevers[1].id"]
    unknown = [dict(base[0], capability="magic")]
    assert paths(validate_profile(with_nevers(unknown))) == ["nevers[0].capability"]
    no_reason = [{"id": "R-NEVER-1", "text": "Never be rude", "capability": "prose-only"}]
    assert paths(validate_profile(with_nevers(no_reason))) == ["nevers[0].reason"]
    empty_reason = [dict(no_reason[0], reason="")]
    assert paths(validate_profile(with_nevers(empty_reason))) == ["nevers[0].reason"]
    with_reason = [dict(no_reason[0], reason="Tone can't be checked by a script")]
    assert validate_profile(with_nevers(with_reason)) == []


def test_never_params_follow_the_capability():
    never = {"id": "R-NEVER-1", "text": "Never call the payment provider outside payments"}
    missing = [never | {"capability": "banned-api", "params": {"allowed": []}}]
    assert paths(validate_profile(with_nevers(missing))) == ["nevers[0].params.pattern"]
    extra = [never | {"capability": "immutable-path", "params": {"glob": "x/**", "colour": "red"}}]
    assert paths(validate_profile(with_nevers(extra))) == ["nevers[0].params.colour"]
    table = [never | {"capability": "immutable-record", "params": {"table": "receipts"}}]
    assert paths(validate_profile(with_nevers(table))) == ["nevers[0].params.table"]
    ask = [never | {"capability": "ask-gate", "params": {}}]
    assert paths(validate_profile(with_nevers(ask))) == ["nevers[0].params"]
    boundary = [never | {"capability": "boundary", "params": {"from": "reports", "to": "billing"}}]
    assert paths(validate_profile(with_nevers(boundary))) == ["nevers[0].params.to"]
    prose_params = [never | {"capability": "prose-only", "reason": "why", "params": {"glob": "x"}}]
    assert paths(validate_profile(with_nevers(prose_params))) == ["nevers[0].params"]


def test_every_never_menu_capability_is_accepted():
    nevers = [
        {"capability": "banned-api", "params": {"pattern": "x", "allowed": []}},
        {"capability": "boundary", "params": {"from": "reports", "to": "orders"}},
        {"capability": "immutable-record", "params": {"table": "orders.Order"}},
        {"capability": "immutable-path", "params": {"glob": "data/**"}},
        {"capability": "generated-path", "params": {"glob": "gen/**"}},
        {"capability": "scoped-data", "params": {"models": ["orders.Order"]}},
        {"capability": "pii-guard", "params": {"patterns": ["phone"], "places": ["logs"]}},
        {"capability": "ask-gate", "params": {"paths": ["config/prices.toml"]}},
        {"capability": "rule-test", "params": {"module": "orders"}},
        {"capability": "prose-only", "reason": "no check fits"},
    ]
    data = with_nevers([n | {"id": f"R-NEVER-{i}", "text": f"Never {i}"} for i, n in enumerate(nevers, 1)])
    assert validate_profile(data) == []


def test_a_scoped_data_never_needs_organisations():
    """A rule that keeps one organisation's rows from another has nothing to scope by when the product
    has no organisations (E3 is no): the profile is refused, with what to do."""
    never = {
        "id": "R-NEVER-1",
        "text": "Never show one shop's receipts to another",
        "capability": "scoped-data",
        "params": {"models": ["orders.Order"]},
    }
    data = with_nevers([never])
    assert data["answers"]["E3"] is True and validate_profile(data) == []
    for answer in (False, None):
        data = with_nevers([never])
        if answer is None:
            del data["answers"]["E3"]
        else:
            data["answers"]["E3"] = answer
        [p] = [p for p in validate_profile(data) if p.path.startswith("nevers")]
        assert p.path == "nevers[0].capability"
        assert "E3" in p.fix and "rule-test" in p.fix and "Fix: " in format_problem(p)
        if answer is None:  # never asked is not "no" (2026-12-19, try 3)
            assert "E3 is no" not in p.message and "hasn't been asked" in p.message
            assert p.fix.startswith("Ask E3 first")
        else:
            assert "has no organisations (E3 is no)" in p.message and "hasn't been asked" not in p.message


def test_critical_modules_are_in_the_layer_map():
    data = load("full-high.json")
    data["answers"]["H1"] = ["orders", "billing"]
    [p] = validate_profile(data)
    assert p.path == "answers.H1[1]" and "modules.layers" in p.fix


def test_first_module_is_in_the_layer_map():
    data = load("full-high.json")
    data["modules"]["first"] = "billing"
    assert paths(validate_profile(data)) == ["modules.first"]


def test_record_names_point_at_known_modules():
    assert paths(validate_profile(with_answer("B5", ["billing.Invoice"]))) == ["answers.B5[0]"]
    assert paths(validate_profile(with_answer("B5", ["receipts"]))) == ["answers.B5[0]"]


def test_detailed_answer_not_built_in_v0():  # SQ6: e.g. E2 = ["google"] or E6 = more
    [p] = validate_profile(with_answer("E6", ["en", "hi"]))
    assert "not supported in v0" in p.message
    [p] = validate_profile(with_answer("E2", ["google"]))
    assert "not supported in v0" in p.message and p.path == "answers.E2"


def test_detailed_answers_v0_may_set():  # SQ6: B5, E7 and F3
    data = load("full-high.json")
    data["answers"] |= {"B5": ["orders.Order"], "E7": True, "F3": "basic", "E6": ["en"], "E5": "later"}
    assert validate_profile(data) == []


def test_draft_allows_missing_answers():
    assert validate_profile({"schema_version": 1, "answers": {"A1": "x"}}, draft=True) == []


def test_draft_still_checks_shapes():
    problems = validate_profile({"schema_version": 1, "answers": {"S1": "beta"}}, draft=True)
    assert paths(problems) == ["answers.S1"]
    assert problems[0].fix.startswith("Use one of")


def test_full_profile_needs_core_answers():
    data = load("min-low.json")
    del data["answers"]["A1"]
    assert paths(validate_profile(data)) == ["answers.A1"]


def test_limits_default():
    assert load_profile(fixture("min-low.json")).limits == {
        "question_budget": 3,
        "owner_wait_days": 7,
        "ci_rounds": 2,
        "doc_fresh_days": 90,
    }


def test_unknown_keys_are_rejected():
    assert paths(validate_profile(load("min-low.json") | {"colour": "red"})) == ["colour"]
    assert paths(validate_profile(with_answer("Z9", "x"))) == ["answers.Z9"]
    data = load("min-low.json")
    data["nevers"][0]["owner"] = "me"
    assert paths(validate_profile(data)) == ["nevers[0].owner"]
    data = load("min-low.json")
    data["limits"] = {"question_budget": 3, "coffee": 2}
    assert paths(validate_profile(data)) == ["limits.coffee"]


def test_a_trailing_newline_never_passes_a_shape_check():  # Python's `$` also matches before a final "\n"
    def set_in(data, path, value):
        *parents, last = path
        for key in parents:
            data = data[key]
        data[last] = value

    cases = [
        (("rekha_version",), "0.1.0\n", "rekha_version"),
        (("pack",), "django-react\n", "pack"),
        (("adapters",), ["claude\n"], "adapters[0]"),
        (("created",), "2026-12-14\n", "created"),
        (("answers", "B5"), ["orders.Receipt\n"], "answers.B5[0]"),
        (("nevers", 1, "params", "table"), "orders.PackedOrder\n", "nevers[1].params.table"),
        (("identities",), {"agent_github_login": "shop-agent\n"}, "identities.agent_github_login"),
    ]
    for path, value, where in cases:
        data = load("full-high.json")
        set_in(data, path, value)
        assert where in paths(validate_profile(data)), where


def test_created_must_be_a_real_date():
    assert paths(validate_profile(load("min-low.json") | {"created": "2026-13-40"})) == ["created"]
    assert paths(validate_profile(load("min-low.json") | {"created": "today"})) == ["created"]


def test_owner_text_that_looks_like_code_is_valid():
    assert validate_profile(with_answer("A1", 'Shops "R" us {{ 7*7 }}\n# not a heading `x`')) == []


def test_every_problem_has_a_one_sentence_fix():
    bad = load("full-high.json")
    bad |= {"strictness": "low", "colour": 1, "created": "x", "adapters": []}
    bad["answers"] |= {"S1": "beta", "B4": "yes", "A2": ["Shop owner"], "E6": ["hi"]}
    problems = validate_profile(bad)
    assert len(problems) >= 6
    for p in problems:
        assert p.fix and p.fix.endswith(".") and p.fix[0].isupper(), p


def test_load_profile_returns_a_profile():
    p = load_profile(fixture("full-high.json"))
    assert isinstance(p, Profile)
    assert p.strictness == "high" and p.pack == "django-react" and p.adapters == ["claude"]
    assert p.nevers[0] == Never(
        id="R-NEVER-1",
        text="Never call the payment provider outside payments",
        capability="banned-api",
        params={"pattern": "payment_provider", "allowed": ["backend/modules/payments/**"]},
        reason=None,
    )
    assert p.nevers[3].reason and p.nevers[3].params == {}
    assert p.modules["first"] == "orders" and p.created == "2026-12-14" and p.identities == {}


def test_load_profile_raises_with_the_problems(tmp_path):
    path = write_json(tmp_path / "p.json", load("min-low.json") | {"strictness": "high"})
    with pytest.raises(ProfileError) as e:
        load_profile(path)
    assert paths(e.value.problems) == ["strictness"]
    assert "Fix:" in str(e.value)


@pytest.mark.parametrize("text", ["", "{", "[1, 2]"])
def test_unreadable_profile_is_a_problem_not_a_traceback(tmp_path, text):
    path = tmp_path / "p.json"
    path.write_text(text)
    with pytest.raises(ProfileError) as e:
        load_profile(path)
    [p] = e.value.problems
    assert p.fix


def test_a_folder_where_the_profile_should_be_is_a_problem_with_a_fix(tmp_path):
    with pytest.raises(ProfileError) as e:
        load_profile(tmp_path)
    [p] = e.value.problems
    assert "can't be read" in p.message and p.fix


def test_versions_are_plain_pins():  # SQ2: exact pins copied from the pack; templates write them as they are
    ok = load("min-low.json") | {"versions": {"python": "3.13", "node": "24", "shelf-tool": "1.2.3", "db": "17-alpine"}}
    assert validate_profile(ok) == []
    for value in ['3.13"\n[tool.x]', "5.2 ; rm", "", "$(id)", ">=5"]:
        bad = load("min-low.json") | {"versions": {"python": value}}
        assert paths(validate_profile(bad)) == ["versions.python"], value
    bad = load("min-low.json") | {"versions": {"py thon\n": "3.13"}}
    assert paths(validate_profile(bad)) == ["versions"]


def test_missing_profile_file(tmp_path):
    with pytest.raises(ProfileError) as e:
        load_profile(tmp_path / "nope.json")
    assert "doesn't exist" in e.value.problems[0].message


def test_identities_shape():  # SQ18: the owner's login and pinned account id, and the agent's login
    ok = load("min-low.json") | {
        "identities": {"owner_github_login": "shop-owner", "owner_github_id": 12345, "agent_github_login": "shop-agent"}
    }
    assert validate_profile(ok) == []
    assert Profile.from_dict(ok).identities["owner_github_login"] == "shop-owner"
    for key in ("owner_github_login", "agent_github_login"):
        bad = load("min-low.json") | {"identities": {key: "not a login\n* @everyone"}}
        assert paths(validate_profile(bad)) == [f"identities.{key}"]
    extra = load("min-low.json") | {"identities": {"owner_email": "x"}}
    assert paths(validate_profile(extra)) == ["identities.owner_email"]
    bad = load("min-low.json") | {"identities": {"owner_github_id": "me"}}
    assert paths(validate_profile(bad)) == ["identities.owner_github_id"]


def test_identities_hold_the_projects_repository():  # R054: push.py checks every push URL against it
    ok = load("min-low.json") | {"identities": {"repository": "github.com/example/shop"}}
    assert validate_profile(ok) == []
    for value in ("https://github.com/example/shop", "github.com/example", "example/shop", "github.com/a/b/c", ""):
        bad = load("min-low.json") | {"identities": {"repository": value}}
        assert paths(validate_profile(bad)) == ["identities.repository"], value


def test_to_dict_round_trips(tmp_path):
    p = load_profile(fixture("full-high.json"))
    again = load_profile(write_json(tmp_path / "p.json", p.to_dict()))
    assert again == p
    assert json.loads(json.dumps(p.to_dict())) == p.to_dict()


# --- A0: the product's name (R027) --------------------------------------------------------------


def test_the_name_is_required_in_a_profile_but_not_in_a_draft():
    data = load("full-high.json")
    del data["answers"]["A0"]
    assert paths(validate_profile(data)) == ["answers.A0"]
    assert validate_profile(data, draft=True) == []


@pytest.mark.parametrize(
    ("name", "word"),
    [
        ("", "empty"),
        ("  ", "empty"),
        ("x" * 61, "60"),
        ("Corner\nShop", "one line"),
        ("Corner\u2029Shop", "one line"),
        ("Corner\x0bShop", "one line"),
        ("Corner\x00Shop", "control"),
        ("Corner\tShop", "control"),
        (7, "text"),
    ],
)
def test_a_bad_name_is_a_problem_with_a_fix(name, word):
    [p] = validate_profile(with_answer("A0", name))
    assert p.path == "answers.A0" and word in p.message + p.fix and p.fix.endswith(".")


def test_a_good_name_is_valid():
    for name in ["Corner Shop Orders", "x" * 60, 'Café "Zéro" <b> & `x`', "Ünï 店", "2048"]:
        assert validate_profile(with_answer("A0", name)) == [], name


@pytest.mark.parametrize("name", ["\u200b", "\u200b \u2060", "\u00ad\u200d", "\ufeff"])
def test_a_name_of_only_invisible_characters_is_empty(name):
    [p] = validate_profile(with_answer("A0", name))
    assert p.path == "answers.A0" and "empty" in p.message and "Fix" not in p.fix and p.fix.endswith(".")


@pytest.mark.parametrize("name", ["Corner\u202eShop", "\u2066Shop\u2069", "Shop\u202a"])
def test_a_name_with_a_text_direction_code_is_refused(name):
    """These codes reorder the letters that follow, in the header and in every file the name is written to."""
    [p] = validate_profile(with_answer("A0", name))
    assert p.path == "answers.A0" and "control" in p.message and p.fix.endswith(".")


def test_names_in_other_scripts_and_joined_emoji_are_valid():
    for name in ["नमस्ते दुकान", "متجر الزاوية", "شاپ\u200cیار", "Kitchen 👩\u200d🍳"]:
        assert validate_profile(with_answer("A0", name)) == [], name


def test_a_profile_from_before_the_name_question_says_how_to_add_it():
    """An older profile has no A0, and its draft is gone, so the fix is to add the name to the profile."""
    data = load("full-high.json")
    del data["answers"]["A0"]
    [p] = validate_profile(data)
    assert p.path == "answers.A0" and p.message == "This is missing."
    assert "the product's name" in p.fix and '"A0": "' in p.fix and "60" in p.fix
    other = load("full-high.json")
    del other["answers"]["A1"]
    assert [x.fix for x in validate_profile(other)] == ["Answer A1 in the interview."]


def test_the_first_screens_roles_are_roles_of_the_product():
    data = load("full-high.json")
    data["modules"]["first_roles"] = ["staff", "courier"]
    problems = validate_profile(data)
    assert [p.path for p in problems] == ["modules.first_roles[1]"] and "isn't one of the roles" in problems[0].message
    data["modules"]["first_roles"] = ["staff"]
    assert validate_profile(data) == [] and Profile.from_dict(data).first_roles == ["staff"]
    del data["modules"]["first_roles"]
    assert Profile.from_dict(data).first_roles == ["staff", "customer"]  # the roles A3 names


def test_a_modules_nevers_are_those_that_name_it():
    """R067: a never belongs on a module's spec page when its parameters name the module (the module, a model
    in it, a path in it) or its text names it as a word."""
    from rekha.profile import nevers_by_module

    nevers = [
        {
            "id": "R-NEVER-1",
            "text": "Never call the card service",
            "params": {"allowed": ["backend/modules/pay_ins/**"]},
        },
        {"id": "R-NEVER-2", "text": "Never lose a stock count", "params": {"table": "stock.Count"}},
        {"id": "R-NEVER-3", "text": "Never email from outside the pay ins module"},
        {"id": "R-NEVER-4", "text": "Never restock without a count", "params": {"module": "stocks"}},
    ]
    got = nevers_by_module(nevers, ["stock", "pay_ins"])
    assert [n["id"] for n in got["stock"]] == ["R-NEVER-2"]
    assert [n["id"] for n in got["pay_ins"]] == ["R-NEVER-1", "R-NEVER-3"]


def test_the_proposed_critical_modules_are_those_the_nevers_and_records_name():
    """The second try: the module holding consent was left out of H1's proposal, though a never is about consent
    and its record must never change. A module is proposed when a never's parameters or its words name it
    (the same as its spec page lists the never), or when it holds a record that must never change (B5)."""
    from rekha.profile import proposed_critical

    modules = {"layers": [["alerts"], ["inbox"], ["consent"], ["people"], ["notes"]]}
    nevers = [
        {
            "id": "R-NEVER-1",
            "text": "Never message anyone outside inbox",
            "params": {"allowed": ["backend/modules/inbox/**"]},
        },
        {"id": "R-NEVER-2", "text": "Never message a person with no consent", "params": {"module": "inbox"}},
        {"id": "R-NEVER-3", "text": "Never show one team's people to another", "params": {"models": ["people.Person"]}},
    ]
    assert proposed_critical(nevers, modules) == ["inbox", "consent", "people"]  # consent: named in a never's words
    no_word = [n for n in nevers if n["id"] != "R-NEVER-2"]
    assert proposed_critical(no_word, modules) == ["inbox", "people"]
    assert proposed_critical(no_word, modules, records=["consent.Record"]) == ["inbox", "consent", "people"]
    assert "notes" not in proposed_critical(nevers, modules, records=["consent.Record"])  # nothing names it


def test_the_first_flows_words_give_only_hints():
    from rekha.profile import flow_hints

    flow = "A shopper pays → the stock count drops → a report line is written"
    assert flow_hints(flow, ["reports", "orders", "payments", "stock", "pay_outs"]) == ["reports", "stock"]
    assert flow_hints("We charge the card", ["payments"]) == []
    assert flow_hints(None, ["orders"]) == []


def test_the_confirmed_first_flow_names_modules_of_the_map():
    data = load("full-high.json")
    data["modules"]["first_flow"] = ["payments", "billing"]
    problems = validate_profile(data)
    assert [p.path for p in problems] == ["modules.first_flow[1]"]
    data["modules"]["first_flow"] = ["payments"]
    assert validate_profile(data) == []
