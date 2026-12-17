import dataclasses
import json
from datetime import date
from pathlib import Path

import pytest

import rekha
from rekha import interview as iv
from rekha.cli import main
from rekha.interview import (
    InterviewError,
    Question,
    confirm,
    load_questions,
    next_questions,
    playback,
    read_draft,
    recommended,
    record_answer,
    replay,
)
from rekha.pack import Pack, load_pack
from rekha.profile import v0_defaults, validate_profile
from tests.helpers import FIXTURES, load

qs = load_questions()
CORE_IDS = ["A0", "A1", "A2", "A3", "S1", "B1", "B2", "B3", "B4", "C2", "E3", "E4", "H1"]
DAY = "2026-12-14"


@pytest.fixture(scope="module")
def pack() -> Pack:
    return load_pack(FIXTURES, "pack-mini")


def answers(name: str) -> Path:
    return FIXTURES / "answers" / name


def ids(questions: list[Question]) -> list[str]:
    return [q.id for q in questions]


def q(qid: str) -> Question:
    return next(x for x in qs if x.id == qid)


def draft_of(tmp_path: Path) -> Path:
    return tmp_path / ".rekha" / "profile.draft.json"


def answer_all(draft: Path, name: str = "high.json") -> None:
    data = json.loads(answers(name).read_text())
    for qid, value in data["answers"].items():
        record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])


# --- the questions as data -------------------------------------------------------------------


def test_every_question_fits_the_question_tool():
    for x in qs:
        assert len(x.header) <= 12, x.id
        assert x.open or 2 <= len(x.options) <= 4, x.id
        assert x.open or x.options[0] == recommended(x, {}), x.id  # recommended first
        assert x.open or len(x.values) == len(x.options), x.id
        assert x.text.endswith("?") or x.text.endswith("."), x.id


def test_twenty_eight_questions():
    assert len(qs) == 28 and len({x.id for x in qs}) == 28


def test_core_ids():
    assert [x.id for x in qs if x.tier == "core"] == CORE_IDS


def test_f1_f2_are_core_when_there_is_a_ui():
    assert [(x.id, x.tier, x.core_if) for x in qs if x.core_if] == [
        ("F1", "detailed", "has_ui"),
        ("F2", "detailed", "has_ui"),
    ]


def test_dependencies():
    deps = {x.id: x.depends_on for x in qs if x.depends_on}
    assert deps == {"B3": ["A1", "B1", "B2"], "H1": ["B3"]}


def test_open_questions():
    assert [x.id for x in qs if x.open] == ["A0", "A1", "A2", "A3", "B3", "H1", "F1", "A4"]


def test_every_option_value_is_a_valid_answer():
    for x in qs:
        if x.open or x.id == "B3":
            continue
        for value in x.values:
            if value == "*":
                continue
            stored = value if not x.multi or isinstance(value, list) else [value]
            problems = validate_profile({"schema_version": 1, "answers": {x.id: stored}}, draft=True)
            assert not [p for p in problems if "not supported in v0" not in p.message], (x.id, value, problems)


def test_v0_defaults_are_the_recommendations():  # SQ6: every detailed question but B5, E7, F3
    assert v0_defaults() == {
        "A4": [],
        "C1": "session",
        "C4": "plain",
        "D1": "github-issues",
        "D4": "worktrees",
        "E1": "pack",
        "E2": ["email"],
        "E5": "later",
        "E6": ["en"],
        "E8": "github-issue",
    }


def test_c2_recommends_a_person_at_high():
    assert recommended(q("C2"), {"B1": "high"}) == "A person"
    assert recommended(q("C2"), {"B1": "low"}) == "A person"


def test_recommend_if_reorders_the_options():
    moved = dataclasses.replace(
        q("E3"), recommend_if=[{"when": {"B1": "high"}, "recommend": "Yes", "why": "Test only."}]
    )
    assert recommended(moved, {"B1": "high"}) == "Yes"
    [shown] = iv.shown_questions([moved], {"B1": "high"})
    assert shown.options == ["Yes", "No"] and shown.values == [True, False] and shown.why == "Test only."


# --- rounds -------------------------------------------------------------------------------------


def test_rounds_of_at_most_four_and_only_unlocked(pack):
    first = next_questions({}, pack)
    assert len(first) <= 4 and "H1" not in ids(first) and "B3" not in ids(first)
    assert ids(first) == [
        "A0"
    ]  # the name first, then describe: open questions one at a time: open questions one at a time


def test_the_whole_round_order(tmp_path, pack):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    rounds = []
    while True:
        batch = next_questions(read_draft(draft), pack)
        if not batch:
            break
        rounds.append(ids(batch))
        assert 1 <= len(batch) <= 4
        for x in batch:
            value = data["nevers"] if x.id == "B3" else data["answers"][x.id]
            record_answer(draft, x.id, value)
    assert rounds == [
        ["A0"],
        ["A1"],
        ["A2"],
        ["A3"],
        ["S1", "B1", "B2", "B4"],
        ["B3"],
        ["C2", "E3", "E4", "F2"],
        ["H1"],
        ["F1"],
    ]


def test_f1_f2_are_asked_when_the_pack_has_a_ui(pack):
    no_ui = dataclasses.replace(pack, flags=pack.flags | {"has_ui": False})
    fresh = {"schema_version": 1, "answers": {}, "sources": {}}
    asked_ui = _all_asked(fresh, pack)
    asked_no_ui = _all_asked(fresh, no_ui)
    assert {"F1", "F2"} <= asked_ui and not {"F1", "F2"} & asked_no_ui


def _all_asked(draft: dict, pack: Pack) -> set[str]:
    data = json.loads(answers("high.json").read_text())
    seen: set[str] = set()
    draft = json.loads(json.dumps(draft))
    while batch := next_questions(draft, pack):
        for x in batch:
            seen.add(x.id)
            if x.id == "B3":
                draft["nevers"] = data["nevers"]
            else:
                draft["answers"][x.id] = data["answers"][x.id]
    return seen


def test_no_ui_profile_has_no_f_answers(tmp_path, pack):
    no_ui = dataclasses.replace(pack, flags=pack.flags | {"has_ui": False})
    draft = draft_of(tmp_path)
    data = json.loads(answers("low.json").read_text())
    for qid, value in data["answers"].items():
        if not qid.startswith("F"):
            record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])
    p = confirm(draft, tmp_path / ".rekha/profile.json", no_ui, created=DAY)
    assert not {"F1", "F2", "F3"} & set(p.answers)


# --- answers ------------------------------------------------------------------------------------


def test_each_answer_is_saved_at_once(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "A1", "An ordering tool for small shops")
    saved = json.loads(draft.read_text())
    assert saved["sources"]["A1"] == "owner" and saved["answers"]["A1"] == "An ordering tool for small shops"
    assert saved["schema_version"] == 1


def test_answer_accepts_a_label_or_a_value(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "S1", "Pilot with real users (Recommended)")
    record_answer(draft, "B1", "medium")
    record_answer(draft, "B2", ["Personal details", "payments"])
    record_answer(draft, "E3", "Yes")
    record_answer(draft, "B4", False)
    saved = read_draft(draft)
    assert saved["answers"] == {"S1": "pilot", "B1": "medium", "B2": ["personal", "payments"], "E3": True, "B4": False}
    assert saved["strictness"] == "medium"  # strictness always follows B1


def test_none_means_no_sensitive_data(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "B2", ["None"])
    assert read_draft(draft)["answers"]["B2"] == []
    with pytest.raises(InterviewError, match="None"):
        record_answer(draft, "B2", ["None", "Payments"])


def test_answer_rejects_an_option_not_offered(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "S1", "pilot")
    for qid, value in [("S1", "beta"), ("E3", 1), ("B2", "personal"), ("C2", "An agent, always")]:
        with pytest.raises(InterviewError, match=qid):
            record_answer(draft, qid, value)
    assert read_draft(draft)["answers"] == {"S1": "pilot"}


def test_answer_rejects_bad_names_with_the_fix(tmp_path):
    with pytest.raises(InterviewError, match="Use a short name like `shop_owner`"):
        record_answer(draft_of(tmp_path), "A2", ["Shop owner"])


def test_answer_rejects_detailed_answers_v0_does_not_build(tmp_path):
    with pytest.raises(InterviewError, match="not supported in v0"):
        record_answer(draft_of(tmp_path), "E6", ["en", "hi"])
    with pytest.raises(InterviewError, match="name"):
        record_answer(draft_of(tmp_path), "E6", "More")
    record_answer(draft_of(tmp_path), "E7", "Yes")  # SQ6: B5, E7, F3 may be set


def test_unknown_question(tmp_path):
    with pytest.raises(InterviewError, match="Z9"):
        record_answer(draft_of(tmp_path), "Z9", "x")


def test_nevers_are_numbered_by_the_script(tmp_path):
    draft = draft_of(tmp_path)
    nevers = [
        {
            "id": "R-NEVER-7",
            "text": "Never edit price lists",
            "capability": "generated-path",
            "params": {"glob": "p/**"},
        },
        {"text": "Never be rude to a customer", "capability": "prose-only", "reason": "Tone needs a person"},
    ]
    record_answer(draft, "B3", nevers, source="default")
    saved = read_draft(draft)
    assert [n["id"] for n in saved["nevers"]] == ["R-NEVER-1", "R-NEVER-2"]
    assert saved["sources"]["B3"] == "default"


def test_draft_write_is_atomic(tmp_path, monkeypatch):  # temp file + rename; a crash leaves the old draft
    draft = draft_of(tmp_path)
    record_answer(draft, "A1", "An ordering tool for small shops")
    before = draft.read_bytes()

    def crash(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("rekha.fsutil.os.replace", crash)
    with pytest.raises(OSError):
        record_answer(draft, "A3", "Customer places an order")
    assert draft.read_bytes() == before
    assert sorted(p.name for p in draft.parent.iterdir()) == ["profile.draft.backup.json", "profile.draft.json"]


def test_last_good_draft_is_kept(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "A1", "first")
    record_answer(draft, "A3", "second")
    backup = draft.parent / "profile.draft.backup.json"
    assert backup.read_bytes() == draft.read_bytes()
    draft.write_text("{ damaged")
    with pytest.raises(InterviewError, match="restore the last good draft"):
        read_draft(draft)
    assert json.loads(backup.read_text())["answers"] == {"A1": "first", "A3": "second"}


@pytest.mark.parametrize("text", ["", '{"schema_version": 1, "answers": {"A1": "cut off', "[]"])
def test_corrupt_draft_message(tmp_path, monkeypatch, capsys, text):
    draft = draft_of(tmp_path)
    record_answer(draft, "A1", "first")
    draft.write_text(text)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rekha, "ROOT", FIXTURES)
    assert main(["interview", "next", "--pack", "pack-mini"]) == 1
    err = capsys.readouterr().err
    assert "can't read the draft" in err and "start again" in err.lower() and "restore" in err
    assert "profile.draft.backup.json" in err and "Traceback" not in err


# --- playback, confirm, replay ------------------------------------------------------------------


def test_detailed_questions_are_defaulted_and_listed(tmp_path, pack):
    p = replay(answers("high.json"), tmp_path, pack, created=DAY)
    assert p.sources["E8"] == "default" and p.answers["E8"] == "github-issue"
    assert p.sources["B5"] == "owner"
    shown = playback(p.to_dict(), pack)
    assert "E8" in shown["defaulted"] and "B5" not in shown["defaulted"] and "A1" not in shown["defaulted"]
    assert shown["defaulted"]["E8"]["answer"] == "A GitHub issue"


def test_playback_has_every_part(tmp_path, pack):
    draft = draft_of(tmp_path)
    answer_all(draft)
    shown = playback(read_draft(draft), pack)
    assert set(shown) == {
        "product",
        "stage",
        "strictness",
        "rules",
        "decides",
        "merges",
        "ask_first",
        "stack",
        "derived",
        "defaulted",
        "standing",
        "go_aheads",
    }
    assert shown["product"]["what"].startswith("An ordering tool")
    assert shown["stage"] == {"value": "pilot", "label": "Pilot with real users"}
    assert shown["strictness"]["value"] == "high"
    assert shown["merges"] == "A person" and shown["decides"] == "You, in the session"
    assert "production settings" in shown["ask_first"]
    assert shown["stack"]["pack"] == "pack-mini" and shown["stack"]["versions"]["shelf-tool"] == "1.2.3"
    # PQ7 (plan 08 T2): the QA agent waits for v0.1, so the playback shows it off at High too (it was "on").
    assert shown["derived"]["qa_agent"] == "off" and "safety-reviewer" in shown["derived"]["reviewers"]
    never = next(r for r in shown["rules"] if r["id"] == "R-NEVER-1")
    assert never["checks"] == ["banned-api"] and never["state"] == "active"
    assert "E8" in shown["defaulted"] and "S1" not in shown["defaulted"]


def test_playback_before_confirm_lists_what_skip_will_default(tmp_path, pack):
    draft = draft_of(tmp_path)
    record_answer(draft, "A1", "An ordering tool for small shops")
    shown = playback(read_draft(draft), pack)
    assert {"S1", "B1", "C2", "E8"} <= set(shown["defaulted"])
    assert "A2" not in shown["defaulted"]  # an open question has no default


def test_skip_takes_recommendations_but_not_for_open_questions(tmp_path, pack):  # SQ5: A1–A3 required
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid in ("A0", "A1", "A2", "A3", "F1", "H1"):
        record_answer(draft, qid, data["answers"][qid])
    record_answer(draft, "B3", data["nevers"], source="default")
    record_answer(draft, "modules", data["modules"])
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert (p.answers["S1"], p.answers["B1"], p.answers["C2"], p.answers["B2"]) == (
        "pilot",
        "high",
        "person",
        ["personal"],
    )
    assert p.sources["S1"] == "default" and p.sources["A1"] == "owner" and p.strictness == "high"

    other = tmp_path / "other"
    record_answer(draft_of(other), "A1", "An ordering tool for small shops")
    with pytest.raises(InterviewError) as e:
        confirm(draft_of(other), other / ".rekha/profile.json", pack, created=DAY)
    message = str(e.value)
    for qid in ("A2", "A3", "B3", "H1", "F1"):
        assert qid in message
    assert "can't be skipped" in message and "modules" in message
    assert "A1 " not in message


def test_replay_equals_step_by_step(tmp_path, pack):
    replayed = replay(answers("high.json"), tmp_path / "a", pack, created=DAY)
    draft = draft_of(tmp_path / "b")
    answer_all(draft)
    stepped = confirm(draft, tmp_path / "b/.rekha/profile.json", pack, created=DAY)
    assert replayed == stepped
    assert (tmp_path / "a/.rekha/profile.json").read_bytes() == (tmp_path / "b/.rekha/profile.json").read_bytes()


def test_replay_matches_the_high_fixture(tmp_path, pack):
    p = replay(answers("high.json"), tmp_path, pack, created=DAY)
    fixture = load("full-high.json")
    assert {k: p.answers[k] for k in fixture["answers"]} == fixture["answers"]
    assert [n.to_dict() for n in p.nevers] == fixture["nevers"] and p.modules == fixture["modules"]


def test_replay_low(tmp_path, pack):
    p = replay(answers("low.json"), tmp_path, pack, created=DAY)
    assert p.strictness == "low" and p.nevers[0].id == "R-NEVER-1"


def test_replay_refuses_a_folder_with_a_profile(tmp_path, pack):
    replay(answers("low.json"), tmp_path, pack, created=DAY)
    with pytest.raises(InterviewError, match="already has a profile"):
        replay(answers("low.json"), tmp_path, pack, created=DAY)


def test_replay_refuses_unknown_keys(tmp_path, pack):
    bad = tmp_path / "answers.json"
    bad.write_text(json.dumps({"answers": {}, "colour": "red"}))
    with pytest.raises(InterviewError, match="colour"):
        replay(bad, tmp_path / "out", pack, created=DAY)


def test_confirm_refuses_missing_core_answers_and_sets_versions_and_created(tmp_path, pack):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid, value in data["answers"].items():
        record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])
    with pytest.raises(InterviewError, match="modules"):
        confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert not (tmp_path / ".rekha/profile.json").exists()
    record_answer(draft, "modules", data["modules"])
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert p.versions == pack.versions and p.created == DAY and p.strictness == "high"
    assert p.rekha_version == rekha.__version__ and p.pack == "pack-mini" and p.adapters == ["claude"]
    assert p.limits == {"question_budget": 3, "owner_wait_days": 7, "ci_rounds": 2, "doc_fresh_days": 90}
    assert not draft.exists()  # the draft became the profile
    assert validate_profile(json.loads((tmp_path / ".rekha/profile.json").read_text())) == []


def test_profile_and_draft_are_ordinary_readable_files(tmp_path, pack):
    draft = draft_of(tmp_path / "live")
    record_answer(draft, "A1", "An ordering tool for small shops")
    assert draft.stat().st_mode & 0o777 == 0o644
    replay(answers("low.json"), tmp_path / "done", pack, created=DAY)
    assert (tmp_path / "done/.rekha/profile.json").stat().st_mode & 0o777 == 0o644


def test_confirm_without_a_date_uses_today(tmp_path, pack):
    p = replay(answers("low.json"), tmp_path, pack)
    assert p.created == date.today().isoformat()


def test_confirmed_profile_answers_every_question_in_play(tmp_path, pack):
    p = replay(answers("high.json"), tmp_path, pack, created=DAY)
    in_play = {x.id for x in qs} - {"B3"}
    assert set(p.answers) == in_play and set(p.sources) == in_play | {"B3"}
    assert list(p.answers) == [x.id for x in qs if x.id != "B3"]  # question order


# --- CLI ----------------------------------------------------------------------------------------


@pytest.fixture
def in_tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rekha, "ROOT", FIXTURES)
    return tmp_path


def run(capsys, *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_next_prints_the_question_tool_shape(in_tmp, capsys):
    code, out, _ = run(capsys, "interview", "next", "--pack", "pack-mini")
    assert code == 0
    shown = json.loads(out)
    assert shown["done"] is False and [x["id"] for x in shown["questions"]] == ["A0"]
    assert shown["questions"][0]["open"] is True and shown["questions"][0]["header"] == "Name"
    for qid in ("A0", "A1", "A2", "A3"):
        assert run(capsys, "interview", "answer", qid, '["staff"]' if qid == "A2" else "Some words")[0] == 0
    code, out, _ = run(capsys, "interview", "next", "--pack", "pack-mini")
    shown = json.loads(out)
    s1 = shown["questions"][0]
    assert (s1["id"], s1["header"], s1["multiSelect"]) == ("S1", "Stage", False)
    assert s1["options"][0]["label"] == "Pilot with real users (Recommended)" and s1["options"][0]["description"]
    b2 = next(x for x in shown["questions"] if x["id"] == "B2")
    assert b2["multiSelect"] is True


def test_cli_answer_saves_json_or_plain_text(in_tmp, capsys):
    assert run(capsys, "interview", "answer", "A1", "An ordering tool for small shops")[0] == 0
    assert run(capsys, "interview", "answer", "E3", "true")[0] == 0
    assert run(capsys, "interview", "answer", "S1", '"pilot"')[0] == 0
    assert run(capsys, "interview", "answer", "B3", "[]", "--source", "default")[0] == 0
    saved = read_draft(in_tmp / ".rekha/profile.draft.json")
    assert saved["answers"] == {"A1": "An ordering tool for small shops", "E3": True, "S1": "pilot"}
    assert saved["sources"]["B3"] == "default"
    code, _, err = run(capsys, "interview", "answer", "S1", "beta")
    assert code == 1 and "S1" in err


def test_cli_playback_and_confirm(in_tmp, capsys):
    data = json.loads(answers("low.json").read_text())
    for qid, value in data["answers"].items():
        assert run(capsys, "interview", "answer", qid, json.dumps(value))[0] == 0
    run(capsys, "interview", "answer", "B3", json.dumps(data["nevers"]))
    run(capsys, "interview", "answer", "modules", json.dumps(data["modules"]))
    code, out, _ = run(capsys, "interview", "playback", "--pack", "pack-mini")
    assert code == 0 and json.loads(out)["strictness"]["value"] == "low"
    code, out, err = run(capsys, "interview", "confirm", "--pack", "pack-mini", "--date", DAY)
    assert code == 0, err
    assert json.loads((in_tmp / ".rekha/profile.json").read_text())["created"] == DAY


def test_cli_replay(in_tmp, capsys):
    code, _, err = run(
        capsys,
        "interview",
        "--answers",
        str(answers("high.json")),
        "--out",
        "repo",
        "--pack",
        "pack-mini",
        "--date",
        DAY,
    )
    assert code == 0, err
    assert json.loads((in_tmp / "repo/.rekha/profile.json").read_text())["strictness"] == "high"


@pytest.mark.parametrize(
    "argv",
    [
        ["interview"],
        ["interview", "--answers", "a.json"],
        ["interview", "--answers", "a.json", "--out", "x", "next"],
        ["interview", "confirm", "--date", "14/12/2026"],
        ["interview", "answer", "A1"],
    ],
)
def test_cli_usage_errors(in_tmp, capsys, argv):
    assert run(capsys, *argv)[0] == 2


# --- A0: the product's name (R027) --------------------------------------------------------------


def test_the_name_is_the_first_core_question_and_open_with_no_default():
    first = qs[0]
    assert (first.id, first.header, first.text) == ("A0", "Name", "What's it called?")
    assert first.open and first.tier == "core" and first.default is None
    assert "docs/product.md" in first.derives["files"] and "AGENTS.md" in first.derives["files"]


def test_the_name_is_stored_and_trimmed(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "A0", "  Corner Shop Orders  ")
    saved = read_draft(draft)
    assert saved["answers"]["A0"] == "Corner Shop Orders" and saved["sources"]["A0"] == "owner"


BAD_NAMES = [
    ("", "empty"),
    ("   ", "empty"),
    ("x" * 61, "60"),
    ("Corner\nShop", "one line"),
    ("Corner\r\nShop", "one line"),
    ("Corner\u2028Shop", "one line"),
    ("Corner\x85Shop", "one line"),
    ("Corner\x00Shop", "control"),
    ("Corner\x07Shop", "control"),
    ("Corner\tShop", "control"),
    ("Corner\x7fShop", "control"),
]


@pytest.mark.parametrize(("name", "word"), BAD_NAMES)
def test_a_bad_name_is_refused_with_a_fix(tmp_path, name, word):
    draft = draft_of(tmp_path)
    with pytest.raises(InterviewError) as e:
        record_answer(draft, "A0", name)
    assert word in str(e.value) and "Fix:" in str(e.value)
    assert not draft.exists() or "A0" not in read_draft(draft)["answers"]


def test_a_name_of_exactly_60_characters_is_fine(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "A0", "x" * 60)
    assert read_draft(draft)["answers"]["A0"] == "x" * 60


def test_the_name_can_not_be_skipped(tmp_path, pack):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid, value in data["answers"].items():
        if qid != "A0":
            record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])
    with pytest.raises(InterviewError) as e:
        confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert "A0" in str(e.value) and "can't be skipped" in str(e.value)


def test_playback_shows_the_name(tmp_path, pack):
    draft = draft_of(tmp_path)
    answer_all(draft)
    assert playback(read_draft(draft), pack)["product"]["name"] == "Corner Shop Orders"


def test_replay_stores_the_name(tmp_path, pack):
    p = replay(answers("high.json"), tmp_path, pack, created=DAY)
    assert p.answers["A0"] == "Corner Shop Orders" and p.sources["A0"] == "owner"
    assert p.to_dict()["answers"]["A0"] == "Corner Shop Orders"


@pytest.mark.parametrize("typed", ["2048", "true", "null", "3.5", "1984 Books"])
def test_cli_takes_a_name_that_looks_like_json_as_text(in_tmp, capsys, typed):
    """A product can be called 2048: the name is always text, never a number or a yes."""
    code, _, err = run(capsys, "interview", "answer", "A0", typed)
    assert code == 0, err
    assert read_draft(in_tmp / ".rekha/profile.draft.json")["answers"]["A0"] == typed


def test_cli_takes_a_quoted_name_as_the_text_inside_the_quotes(in_tmp, capsys):
    assert run(capsys, "interview", "answer", "A0", '"Corner Shop Orders"')[0] == 0
    assert read_draft(in_tmp / ".rekha/profile.draft.json")["answers"]["A0"] == "Corner Shop Orders"


def test_cli_still_refuses_a_list_as_the_name(in_tmp, capsys):
    code, _, err = run(capsys, "interview", "answer", "A0", '["a", "b"]')
    assert code == 1 and "A0" in err and "Fix:" in err


@pytest.mark.parametrize("name", ["\u200b", "Corner\u202eShop"])
def test_an_invisible_or_reordered_name_is_refused(tmp_path, name):
    draft = draft_of(tmp_path)
    with pytest.raises(InterviewError, match="Fix:"):
        record_answer(draft, "A0", name)
    assert not draft.exists()


# --- G4 (R058, R063): the standing go-aheads the pack seeds ---------------------------------------------------


@pytest.mark.parametrize("merges", ["person", "agent", "agent-low-risk"])
def test_playback_names_each_seeded_standing_grant(tmp_path, merges):
    import tomllib

    real = load_pack(rekha.ROOT, "django-react")
    draft = draft_of(tmp_path)
    answer_all(draft)
    record_answer(draft, "C2", merges)
    shown = playback(read_draft(draft), real)["standing"]
    files = tomllib.loads((real.root / "files.toml").read_text())["file"]
    seeded = sorted(
        Path(f["dest"]).name.split("-")[0]
        for f in files
        if f["dest"].startswith("docs/decisions/") and f.get("kind") == "seeded"
    )
    assert shown["title"] == "Standing go-aheads Rekha starts you with"
    assert shown["decisions"] == seeded == ["0002", "0003", "0004", "0005"]  # 0001 is core's: the setup
    for number in seeded:
        assert number in shown["text"]
    assert "A new package, a new Postgres version or any other edit still needs you" in shown["text"]
    if merges == "person":  # R063: under C2 = person the owner merges Renovate's pull requests too
        assert "You merge each of these pull requests yourself" in shown["text"]
    else:
        assert "merge on their own once the checks pass" in shown["text"]
        assert "you merge the GitHub Actions updates yourself" in shown["text"]


def test_a_pack_with_no_standing_go_aheads_shows_none(tmp_path, pack):
    draft = draft_of(tmp_path)
    answer_all(draft)
    assert playback(read_draft(draft), pack)["standing"] is None


# --- G3 (R056, R061): what the playback says about the owner's go-aheads -------------------------------------


@pytest.mark.parametrize("level", ["medium", "high"])
def test_playback_explains_go_aheads_when_an_agent_merges(tmp_path, pack, level):
    draft = draft_of(tmp_path)
    answer_all(draft)
    record_answer(draft, "B1", level)
    record_answer(draft, "C2", "agent")
    shown = playback(read_draft(draft), pack)["go_aheads"]
    assert shown["title"] == "Your go-aheads"
    text = shown["text"]
    assert "the guard checks that you really typed them, in that conversation, in answer to that question" in text
    assert "a pull request that records a decision no longer waits for your review" in text
    assert "make health" in text and "still wait for you" in text


@pytest.mark.parametrize("merges", ["person", "agent", "agent-low-risk"])
def test_playback_at_high_says_the_pull_request_waits_for_one_comment(tmp_path, pack, merges):
    draft = draft_of(tmp_path)
    answer_all(draft)
    record_answer(draft, "B1", "high")
    record_answer(draft, "C2", merges)
    text = playback(read_draft(draft), pack)["go_aheads"]["text"]
    assert "the pull request also waits for one comment from you on GitHub, `yes` and the decision's number" in text
    assert "Your chat yes lets the agent keep working meanwhile" in text
    assert ("no longer waits for your review" in text) is (merges == "agent")


@pytest.mark.parametrize(
    ("level", "merges"), [("low", "agent"), ("low", "person"), ("medium", "person"), ("medium", "agent-low-risk")]
)
def test_playback_says_nothing_new_about_go_aheads_elsewhere(tmp_path, pack, level, merges):
    draft = draft_of(tmp_path)
    answer_all(draft)
    record_answer(draft, "B1", level)
    record_answer(draft, "C2", merges)
    assert playback(read_draft(draft), pack)["go_aheads"] is None
