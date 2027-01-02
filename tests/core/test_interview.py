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
from rekha.profile import load_profile, v0_defaults, validate_profile
from tests.helpers import FIXTURES, load, with_answer

qs = load_questions()
# R069, R083, R084: the ~12 that shape the repo or its safety, R068's C3, then G1, the offer of 6 more
CORE_IDS = ["A0", "A1", "A2", "B2", "B6", "B3", "B4", "C2", "C3", "E3", "E4", "G1"]
MORE_IDS = ["A3", "S1", "H1", "F1", "F2", "A4"]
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


def test_thirty_questions():
    assert len(qs) == 30 and len({x.id for x in qs}) == 30


def test_core_ids():
    assert [x.id for x in qs if x.tier == "core"] == CORE_IDS


def test_six_more_are_offered_at_the_end_not_asked():
    """R069: the first flow, the field's words, the look, the device, the stage and the critical modules are
    asked only if the owner takes G1's offer. F1 and F2 stay UI-only."""
    assert [x.id for x in qs if x.tier == "more"] == MORE_IDS
    assert not [x.id for x in qs if x.core_if]
    assert q("G1").options[0] == "Skip for now" and q("G1").values == [False, True]
    assert [x.id for x in qs if x.only_if == "has_ui"] == ["F1", "F2", "F3"]


def test_dependencies():
    deps = {x.id: x.depends_on for x in qs if x.depends_on}
    assert deps == {
        "B6": ["B2"],
        "B3": ["A1", "B2", "E3"],
        "C3": ["C2"],
        "G1": [i for i in CORE_IDS if i != "G1"],
    } | {i: ["G1"] for i in MORE_IDS}


def test_open_questions():
    assert [x.id for x in qs if x.open] == ["A0", "A1", "A2", "B3", "A3", "H1", "F1", "A4"]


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


ALONE = "They go in by themselves, risky ones ask me"


def test_c2_recommends_automatic_and_is_never_taken_for_the_owner():
    """R086, the owner: "try to make it as automated with security and guradrails as possible, fro a vibe coder",
    "unless they want control". The recommendation is an agent; silence is a person."""
    c2 = q("C2")
    assert c2.values == ["agent", "agent-low-risk", "person"]
    assert c2.options == [ALONE, "Small ones go in by themselves, I approve the rest", "I approve every change"]
    for data in ([], ["personal"], ["payments"]):
        assert recommended(c2, {"B2": data}) == ALONE
        assert iv.default_value(c2, {"B2": data}) == "person"
    assert "only after they are in" in (c2.why or "") and "can miss" in (c2.why or "")  # what the owner gives up


def test_recommend_if_reorders_the_options():
    moved = dataclasses.replace(
        q("E3"), recommend_if=[{"when": {"S1": "pilot"}, "recommend": "Yes", "why": "Test only."}]
    )
    assert recommended(moved, {"S1": "pilot"}) == "Yes"
    [shown] = iv.shown_questions([moved], {"S1": "pilot"})
    assert shown.options == ["Yes", "No"] and shown.values == [True, False] and shown.why == "Test only."


# --- rounds -------------------------------------------------------------------------------------


def test_rounds_of_at_most_four_and_only_unlocked(pack):
    first = next_questions({}, pack)
    assert len(first) <= 4 and "H1" not in ids(first) and "B3" not in ids(first)
    assert ids(first) == [
        "A0"
    ]  # the name first, then describe: open questions one at a time: open questions one at a time


def rounds_for(tmp_path, pack, *, more: bool) -> list[list[str]]:
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    data["answers"] |= {"C3": "ask", "G1": more, "A4": [], "B6": "basics"}
    record_answer(draft, "modules", data["modules"])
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
    return rounds


def test_the_whole_round_order(tmp_path, pack):
    core = [["A0"], ["A1"], ["A2"], ["B2", "B4", "C2", "E3"], ["B3"], ["C3", "E4"], ["G1"]]  # B3 after E3
    assert rounds_for(tmp_path / "skip", pack, more=False) == core  # the default: about 12 questions, then done
    assert rounds_for(tmp_path / "more", pack, more=True) == core + [["A3"], ["S1", "F2"], ["H1"], ["F1"], ["A4"]]


def test_f1_f2_are_asked_when_the_pack_has_a_ui(pack):
    no_ui = dataclasses.replace(pack, flags=pack.flags | {"has_ui": False})
    fresh = {"schema_version": 1, "answers": {}, "sources": {}}
    asked_ui = _all_asked(fresh, pack)
    asked_no_ui = _all_asked(fresh, no_ui)
    assert {"F1", "F2"} <= asked_ui and not {"F1", "F2"} & asked_no_ui


def _all_asked(draft: dict, pack: Pack) -> set[str]:
    data = json.loads(answers("high.json").read_text())
    data["answers"] |= {"C3": "ask", "G1": True, "A4": [], "B6": "locked"}  # takes the 6 more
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
    record_answer(draft, "B2", ["Personal details", "payments"])
    record_answer(draft, "E3", "Yes")
    record_answer(draft, "B4", False)
    saved = read_draft(draft)
    assert saved["answers"] == {"S1": "pilot", "B2": ["personal", "payments"], "E3": True, "B4": False}
    assert "strictness" not in saved  # nobody picks a level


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
    with pytest.raises(InterviewError, match="Use a short name like `role_2nd_shift`"):
        record_answer(draft_of(tmp_path), "A2", ["2nd shift"])  # a name can't start with a digit


def test_users_may_be_answered_in_plain_words(tmp_path):
    """The try's A2 finding: the question asked for prose and took only code names. Now it says it wants short
    code names, and plain words are turned into them."""
    assert "code name" in q("A2").text
    draft = draft_of(tmp_path)
    record_answer(draft, "A2", "Reception, porters and Shop owners")
    assert read_draft(draft)["answers"]["A2"] == ["reception", "porters", "shop_owners"]
    record_answer(draft, "A2", ["Shop owner", "staff", "staff"])
    assert read_draft(draft)["answers"]["A2"] == ["shop_owner", "staff"]


@pytest.mark.parametrize("users", ["दुकानदार, staff", "दुकानदार", ["staff", "кассир"], "Łódź clerks, staff"])
def test_a_user_named_in_another_script_is_never_dropped_without_a_word(tmp_path, users):
    """`दुकानदार, staff` was saved as staff alone, and the setup went on with one kind of user missing."""
    draft = draft_of(tmp_path)
    with pytest.raises(InterviewError, match="Fix:") as refusal:
        record_answer(draft, "A2", users)
    assert any(word in str(refusal.value) for word in ("दुकानदार", "кассир", "Łódź clerks"))
    assert "too short" not in str(refusal.value)
    record_answer(draft, "A2", "Café owners")  # an accent is only taken off
    assert read_draft(draft)["answers"]["A2"] == ["cafe_owners"]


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
    assert "E8" in shown["fixed"] and "E8" not in shown["defaulted"]  # v0 refuses another answer to E8
    assert "B5" not in shown["defaulted"] and "A1" not in shown["defaulted"]
    assert shown["fixed"]["E8"]["answer"] == "A GitHub issue"
    # the nightly run (plan 06 T6) opens issues, and only on GitHub: the page promises neither without the other
    alerts = [line for line in shown["page"] if line.startswith("- Alerts:")]
    assert alerts == [
        "- Alerts: on GitHub, the nightly run opens an issue when something isn't right; without GitHub nothing runs "
        "at night until you switch it on with `make nightly-on`, and nothing alerts you"
    ]


def test_playback_has_every_part(tmp_path, pack):
    draft = draft_of(tmp_path)
    answer_all(draft)
    shown = playback(read_draft(draft), pack)
    assert set(shown) == {
        "product",
        "others",
        "stage",
        "rules",
        "dropped",
        "partly",
        "decides",
        "merges",
        "ask_first",
        "stack",
        "derived",
        "defaulted",
        "fixed",
        "go_aheads",
        "spec_gaps",
        "data_safety",
        "page",
    }
    assert shown["product"]["what"].startswith("An ordering tool")
    assert shown["stage"] == {"value": "pilot", "label": "Pilot with real users"}
    assert shown["merges"] == "I approve every change" and shown["decides"] == "You, in the session"
    assert shown["ask_first"][0].startswith("a change that alters or deletes data already stored")
    assert shown["stack"]["pack"] == "pack-mini" and shown["stack"]["versions"]["shelf-tool"] == "1.2.3"
    assert shown["derived"]["stakes"] == ["personal", "critical"] and shown["derived"]["dep"]["cooldown_days"] == 7
    [line] = [x for x in shown["page"] if x.startswith("At stake: ")]
    assert "real people's data, modules where a mistake is costly" in line and "each way in" in line
    never = next(r for r in shown["rules"] if r["id"] == "R-NEVER-1")
    assert never["checks"] == ["banned-api"] and never["state"] == "active"
    assert "E8" in shown["fixed"] and "S1" not in shown["defaulted"] and "S1" not in shown["fixed"]


def test_playback_before_confirm_lists_what_skip_will_default(tmp_path, pack):
    draft = draft_of(tmp_path)
    record_answer(draft, "A1", "An ordering tool for small shops")
    shown = playback(read_draft(draft), pack)
    assert {"S1", "B2", "C2"} <= set(shown["defaulted"]) and "E8" in shown["fixed"]
    assert shown["merges"] == "I approve every change"
    assert "nobody loses control by saying nothing" in shown["defaulted"]["C2"]["why"]
    [line] = [x for x in shown["page"] if x.startswith("- Merge: ")]
    assert f'Rekha suggests "{ALONE}"' in line
    assert "A2" not in shown["defaulted"]  # an open question has no default


def test_skip_takes_recommendations_but_not_for_open_questions(tmp_path, pack):  # SQ5, R069: A0-A2 and B3
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid in ("A0", "A1", "A2"):
        record_answer(draft, qid, data["answers"][qid])
    record_answer(draft, "B3", data["nevers"], source="default")
    record_answer(draft, "modules", data["modules"])
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert (p.answers["S1"], p.answers["C2"], p.answers["B2"]) == ("pilot", "person", ["personal"])
    assert p.sources["S1"] == "default" and p.sources["A1"] == "owner"

    other = tmp_path / "other"
    record_answer(draft_of(other), "A1", "An ordering tool for small shops")
    with pytest.raises(InterviewError) as e:
        confirm(draft_of(other), other / ".rekha/profile.json", pack, created=DAY)
    message = str(e.value)
    for qid in ("A2", "B3"):
        assert qid in message
    for qid in ("A1 ", "A3", "H1", "F1"):  # R069: the first flow, the look and the critical modules may wait
        assert qid not in message
    assert "can't be skipped" in message and "modules" in message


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
    assert p.nevers[0].id == "R-NEVER-1"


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
    assert p.versions == pack.versions and p.created == DAY
    assert (
        p.rekha_version == rekha.__version__
        and p.pack == "pack-mini"
        and p.adapters == ["claude", "codex", "cursor", "gemini"]
    )
    assert p.limits == {"doc_fresh_days": 90}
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
    for qid in ("A0", "A1", "A2"):
        assert (
            run(
                capsys, "interview", "answer", qid, '["staff"]' if qid == "A2" else "Some words", "--pack", "pack-mini"
            )[0]
            == 0
        )
    code, out, _ = run(capsys, "interview", "next", "--pack", "pack-mini")
    shown = json.loads(out)
    b2 = shown["questions"][0]
    assert (b2["id"], b2["header"], b2["multiSelect"]) == ("B2", "Data", True)
    b4 = next(x for x in shown["questions"] if x["id"] == "B4")
    assert b4["multiSelect"] is False
    assert b4["options"][0]["label"].endswith("(Recommended)") and b4["options"][0]["description"]


def test_cli_answer_saves_json_or_plain_text(in_tmp, capsys):
    assert run(capsys, "interview", "answer", "A1", "An ordering tool for small shops")[0] == 0
    assert run(capsys, "interview", "answer", "E3", "true")[0] == 0
    assert run(capsys, "interview", "answer", "S1", '"pilot"')[0] == 0
    assert run(capsys, "interview", "answer", "B3", "[]", "--source", "default", "--pack", "pack-mini")[0] == 0
    saved = read_draft(in_tmp / ".rekha/profile.draft.json")
    assert saved["answers"] == {"A1": "An ordering tool for small shops", "E3": True, "S1": "pilot"}
    assert saved["sources"]["B3"] == "default"
    code, _, err = run(capsys, "interview", "answer", "S1", "beta")
    assert code == 1 and "S1" in err


def test_the_draft_keeps_the_stack_from_the_first_answer_to_the_profile(in_tmp, capsys, monkeypatch):
    """An owner who asked for Node got a Django app: nothing wrote the stack down, and only one line of the playback
    said so."""
    top = Path(__file__).parents[2]
    monkeypatch.setattr(rekha, "ROOT", top)
    data = json.loads((top / "evals/profiles/node-high/profile.json").read_text())
    assert data["pack"] == "node-react"
    assert run(capsys, "interview", "next", "--pack", "node-react")[0] == 0
    given = list(data["answers"].items())
    assert run(capsys, "interview", "answer", given[0][0], json.dumps(given[0][1]), "--pack", "node-react")[0] == 0
    for qid, value in [*given[1:], ("modules", data["modules"])]:
        code, _, err = run(capsys, "interview", "answer", qid, json.dumps(value))
        assert code == 0, err
    assert run(capsys, "interview", "answer", "B3", "[]")[0] == 0
    assert read_draft(in_tmp / ".rekha/profile.draft.json")["pack"] == "node-react"
    assert "Stack: the node-react pack" in run(capsys, "interview", "playback", "--text")[1]
    code, _, err = run(capsys, "interview", "confirm", "--date", DAY)
    assert code == 0, err
    assert json.loads((in_tmp / ".rekha/profile.json").read_text())["pack"] == "node-react"


def test_another_stack_half_way_is_checked_against_what_is_saved(in_tmp, capsys, monkeypatch):
    monkeypatch.setattr(rekha, "ROOT", Path(__file__).parents[2])
    data = json.loads((rekha.ROOT / "evals/profiles/node-high/profile.json").read_text())
    for qid in ("A0", "A2"):
        value = json.dumps(data["answers"][qid])
        assert run(capsys, "interview", "answer", qid, value, "--pack", "node-react")[0] == 0
    taken = {"layers": [["ninja"]], "first": "ninja", "first_feature": "list_things"}
    code, _, err = run(capsys, "interview", "answer", "modules", json.dumps(taken))
    assert code == 0, err
    code, _, err = run(capsys, "interview", "answer", "A1", "A tool", "--pack", "django-react")
    assert code == 1 and "ninja" in err, err
    assert read_draft(in_tmp / ".rekha/profile.draft.json")["pack"] == "node-react"


def test_an_answers_file_names_its_stack(in_tmp, capsys, monkeypatch):
    monkeypatch.setattr(rekha, "ROOT", Path(__file__).parents[2])
    data = json.loads((rekha.ROOT / "evals/profiles/node-high/profile.json").read_text())
    Path("a.json").write_text(json.dumps({key: data[key] for key in ("answers", "nevers", "modules", "pack")}))
    code, _, err = run(capsys, "interview", "--answers", "a.json", "--out", "repo")
    assert code == 0, err
    assert json.loads(Path("repo/.rekha/profile.json").read_text())["pack"] == "node-react"


def test_cli_playback_and_confirm(in_tmp, capsys):
    data = json.loads(answers("low.json").read_text())
    for qid, value in data["answers"].items():
        assert run(capsys, "interview", "answer", qid, json.dumps(value), "--pack", "pack-mini")[0] == 0
    run(capsys, "interview", "answer", "B3", json.dumps(data["nevers"]), "--pack", "pack-mini")
    run(capsys, "interview", "answer", "modules", json.dumps(data["modules"]), "--pack", "pack-mini")
    code, out, _ = run(capsys, "interview", "playback", "--pack", "pack-mini")
    assert code == 0 and json.loads(out)["derived"]["stakes"] == []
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
    assert json.loads((in_tmp / "repo/.rekha/profile.json").read_text())["answers"]["B2"] == ["personal"]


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


# --- what the playback says about the owner's yes ---------------------------------------------------------------


@pytest.mark.parametrize("merges", ["person", "agent", "agent-low-risk"])
def test_playback_says_what_a_yes_is_and_what_the_owner_does(tmp_path, pack, merges):
    draft = draft_of(tmp_path)
    answer_all(draft)
    record_answer(draft, "C2", merges)
    shown = playback(read_draft(draft), pack)
    text = shown["go_aheads"]
    assert "asks in plain words and waits" in text and "word for word" in text
    assert "deleting a database" in text and "you do yourself" in text
    assert ("checks can miss something" in text) is (merges != "person")  # what an owner who doesn't merge gives up
    assert f"Your yes: {text}" in shown["page"]


@pytest.mark.parametrize("merges", ["person", "agent", "agent-low-risk"])
def test_playback_says_who_merges_and_that_it_can_change(tmp_path, pack, merges):
    draft = draft_of(tmp_path)
    answer_all(draft)
    record_answer(draft, "C2", merges)
    [line] = [x for x in playback(read_draft(draft), pack)["page"] if x.startswith("Who merges: ")]
    said = "let changes go in by themselves" if merges == "person" else "I want to approve every change"
    assert said in line and "any time" in line


# --- R068: when the spec doesn't say, and R069: the 6 more ----------------------------------------------


def test_c3_asks_by_default_and_decides_when_an_agent_merges():
    """R068: "When the spec doesn't say": (a) ask me first, (b) decide, write the pick into the spec page and the
    pull request, carry on, the default when an agent merges. No silent option."""
    assert q("C3").values == ["ask", "decide"] and q("C3").tier == "core"
    assert recommended(q("C3"), {"C2": "person"}) == "Ask me first"
    assert (recommended(q("C3"), {"C2": "agent"}) or "").startswith("Decide")
    assert iv.default_value(q("C3"), {"C2": "agent"}) == "decide"


def test_b3_takes_in_the_records_that_never_change():
    text = q("B3").text
    assert "rekha" not in text.lower() and "skill" not in text  # the owner reads it: they know no command
    assert "never change or be deleted" in text  # B5 folds into the nevers (R069)


def test_the_page_reads_back_every_answer_the_owner_gave(tmp_path, pack):
    """The look, the device and a "No" to AI were saved and never shown, so a wrong one couldn't be seen."""
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid, value in {**data["answers"], "F1": "like a train timetable", "B4": False}.items():
        record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])
    shown = playback(read_draft(draft), pack)
    assert "Look: like a train timetable" in shown["page"] and "AI: No (Nothing for AI is added)" in shown["page"]
    told = {row["header"] for row in shown["others"]} | {row["header"] for row in shown["defaulted"].values()}
    told |= {row["header"] for row in shown["fixed"].values()} | {q(i).header for i in iv.ON_THE_PAGE}
    assert {q(i).header for i in read_draft(draft)["answers"]} <= told


def test_the_page_says_how_far_a_never_reaches(tmp_path, pack):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid, value in data["answers"].items():
        record_answer(draft, qid, value)
    record_answer(draft, "modules", data["modules"])
    nevers = [
        {"text": "Never A", "capability": "rule-test", "params": {"module": "orders"}},
        {"text": "Never B", "capability": "immutable-record", "params": {"table": "payments.Payment"}},
    ]
    record_answer(draft, "B3", nevers)
    page = "\n".join(playback(read_draft(draft), pack)["page"])
    assert "Never A (tests in the module `orders`, and in no other; pending" in page
    assert "refuses to change or delete payments.Payment, so a mistake in one is put right with a new one" in page


def test_the_page_promises_no_more_than_the_check_does(tmp_path, pack):
    """A search of the logs was played back as "logs and messages", and two commands as "asks you first"."""
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid, value in data["answers"].items():
        record_answer(draft, qid, value)
    record_answer(draft, "modules", data["modules"])
    nevers = [
        {"text": "A", "capability": "pii-guard", "params": {"patterns": ["phone"], "places": ["logs"]}},
        {"text": "B", "capability": "ask-gate", "params": {"commands": ["fly deploy"]}},
        {"text": "C", "capability": "boundary", "params": {"from": "orders", "to": "payments"}},
    ]
    record_answer(draft, "B3", nevers)
    page = "\n".join(playback(read_draft(draft), pack)["page"])
    assert "A (a search for phone, in logs and nowhere else" in page
    assert "for these commands and files only: fly deploy" in page and "{" not in page
    assert "a check that the code of orders never uses payments" in page


def test_the_one_who_answers_is_no_role(tmp_path):
    with pytest.raises(InterviewError, match="`me` says who is answering"):
        record_answer(draft_of(tmp_path), "A2", "parents, teachers and me")


def test_a_module_in_use_says_how_to_rename_it(tmp_path):
    draft = draft_of(tmp_path)
    record_answer(draft, "modules", {"layers": [["orders"]], "first": "orders", "first_feature": "take_order"})
    record_answer(draft, "B3", [{"text": "Never A", "capability": "rule-test", "params": {"module": "orders"}}])
    with pytest.raises(InterviewError, match="To rename a module: save the map with both names"):
        record_answer(draft, "modules", {"layers": [["sales"]], "first": "sales", "first_feature": "take_order"})


def test_skipping_the_six_more_proposes_the_critical_modules_from_the_nevers(tmp_path, pack):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid in ("A0", "A1", "A2"):
        record_answer(draft, qid, data["answers"][qid])
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert p.answers["H1"] == ["orders", "payments"] and p.sources["H1"] == "default"  # the modules the nevers name
    assert "A3" not in p.answers and p.answers["G1"] is False  # a made-up first flow would read as the owner's
    assert p.answers["F1"].startswith("Not named yet") and p.sources["F1"] == "default"  # renders (try 2)
    assert p.answers["C3"] == "ask" and p.sources["C3"] == "default"


def test_the_proposal_takes_in_the_records_that_never_change(tmp_path, pack):
    """The second try: B5 named a record in a module no never's parameters named, and H1's proposal left it out."""
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])
    assert "reports" not in iv.proposals(read_draft(draft))["H1"]
    record_answer(draft, "B5", ["reports.Snapshot"])
    assert "reports" in iv.proposals(read_draft(draft))["H1"]


def test_next_offers_the_proposal_for_the_critical_modules(tmp_path, pack):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    data["answers"] |= {"C3": "ask", "G1": True, "B6": "locked"}
    for qid in ["A0", "A1", "A2", "B2", "B6", "B4", "C2", "C3", "E3", "E4", "G1", "A3", "S1", "F2"]:
        record_answer(draft, qid, data["answers"][qid])
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])
    shown = iv.question_tool_json(next_questions(read_draft(draft), pack), iv.proposals(read_draft(draft)))
    [h1] = shown["questions"]
    assert h1["id"] == "H1" and h1["proposal"] == {
        "value": ["orders", "payments"],
        "from": "the modules the nevers name",
    }


def test_the_playback_is_a_readable_page(tmp_path, pack, capsys, monkeypatch):
    """The try's finding: the playback was raw JSON. It now carries `page`, plain lines in section 03's order
    that the init skill shows or phrases, and `rekha interview playback --text` prints them."""
    draft = draft_of(tmp_path)
    answer_all(draft)
    page = playback(read_draft(draft), pack)["page"]
    assert page[0] == "Name: Corner Shop Orders" and page[-1] == "What's wrong or missing?"
    assert "Critical modules (your answer): orders, payments" in page
    assert "The first screen is on the menu of: staff, customer" in page
    assert "When the spec doesn't say: Ask me first" in page
    assert any(line.startswith("- R-NEVER-1: Never call the payment provider") for line in page)
    assert not any(line.lstrip().startswith(("{", "[")) for line in page)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(rekha, "ROOT", FIXTURES)
    capsys.readouterr()
    assert main(["interview", "playback", "--text", "--pack", "pack-mini"]) == 0
    assert capsys.readouterr().out.splitlines() == page


# --- review of the try fixes ------------------------------------------------------------------------------


def short_draft(tmp_path, **more):
    """The short interview: the core answers, the nevers and the module map; the 6 more not taken up."""
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid in ("A0", "A1", "A2", "B2", "B4", "C2", "E3", "E4"):
        record_answer(draft, qid, data["answers"][qid])
    for qid, value in more.items():
        record_answer(draft, qid, value)
    record_answer(draft, "B3", data["nevers"])
    record_answer(draft, "modules", data["modules"])
    return draft


def test_the_page_writes_lists_as_words_and_says_what_a_pending_rule_waits_for(tmp_path, pack):
    """Review: the plain page is for an owner who reads no code. A defaulted list read `["orders", "payments"]`
    or `[]`, and a pending rule read "waits for the model … isn't written yet"."""
    page = playback(read_draft(short_draft(tmp_path)), pack)["page"]
    at = page.index("Defaulted (say if any is wrong):")
    defaulted = page[at + 1 :]
    assert "- Critical: orders, payments" in defaulted and "- Words: none" in defaulted
    assert not [line for line in page if "[" in line or "]" in line], page
    pending = [line for line in page if line.startswith("- R-NEVER-") and "pending" in line]
    assert pending and all("; pending: " in line and "waits for" not in line for line in pending), pending


def test_the_page_says_which_database_changes_are_asked_first(tmp_path, pack):
    """The playback's "Always asked first" is the list agents get in docs/facts.md, one item after another."""
    shown = playback(read_draft(short_draft(tmp_path)), pack)
    assert f"Always asked first: {'; '.join(shown['ask_first'])}" in shown["page"]
    [data] = [item for item in shown["ask_first"] if "data already stored" in item]
    assert "alters or deletes" in data and "adding a table, a column, an index or a protection needs no" in data


def test_a_yes_to_the_six_more_means_the_critical_modules_are_asked_not_proposed(tmp_path, pack):
    """Review: with G1 = yes H1 is one of the questions asked, like A3. Confirm took Rekha's proposal for it
    without a word and the playback said "it wasn't asked"."""
    draft = short_draft(tmp_path, G1=True, A3="Customer places an order", S1="pilot", F1="Plain", F2="both")
    with pytest.raises(InterviewError) as e:
        confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert "- H1 (Critical)" in str(e.value) and "rekha interview answer H1" in str(e.value)
    record_answer(draft, "H1", ["orders"])
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert p.answers["H1"] == ["orders"] and p.sources["H1"] == "owner"


def test_c3_says_which_file_it_changes():
    """R070 1a: the ask-or-decide answer is a line in docs/facts.md and nowhere else."""
    assert q("C3").derives["files"] == ["docs/facts.md"]


# --- the init skill's CLI fixes (2026-12-18): each was seen failing first -------------------------------------


def _fix_command(message: str, qid: str) -> object:
    """The value in a refusal's `Fix: ... rekha interview answer <qid> '<json>'`, read as the shell would."""
    import shlex

    assert f"rekha interview answer {qid} " in message, message
    words = shlex.split(message.split(f"rekha interview answer {qid} ", 1)[1].splitlines()[0])
    return json.loads(words[0])


@pytest.mark.parametrize(
    "qid,given",
    [
        ("B2", "Payments"),
        ("B2", "Health or children's data"),
        ("B2", ["Paymnts"]),
        ("E2", "Email and password"),
        ("A4", "till"),
        ("H1", "orders"),
        ("B5", "Yes: name them"),
        ("B3", {"text": "Never delete an order"}),
    ],
)
def test_a_refused_list_answer_shows_a_command_that_saves(tmp_path, qid, given):
    """B2's refusal showed [“Personal details”]: curly quotes, not JSON, so the example couldn't be copied. Every
    list question's refusal now ends with a whole command whose value is valid JSON, and that command saves."""
    draft = draft_of(tmp_path)
    with pytest.raises(InterviewError) as e:
        record_answer(draft, qid, given)
    message = str(e.value)
    assert "“" not in message and "”" not in message, message
    value = _fix_command(message, qid)
    assert isinstance(value, list), message
    record_answer(draft, qid, value)  # raises if the example isn't an answer the interview takes


def test_every_option_the_owner_names_has_an_example():
    for x in qs:
        if "*" in x.values:
            assert isinstance(x.example, str if x.id == "B6" else list) and x.example, x.id


def test_a_refused_choice_quotes_the_labels_as_typed(tmp_path):
    with pytest.raises(InterviewError) as e:
        record_answer(draft_of(tmp_path), "C2", "Huge")
    assert '"I approve every change"' in str(e.value) and "“" not in str(e.value)


def test_the_page_shows_the_module_map_and_the_first_flows_modules(tmp_path, pack):
    """The playback left out `modules.first_flow`, the modules the owner named as taking part in the first flow,
    and the map itself, so the owner never saw the modules the skill proposed."""
    draft = short_draft(tmp_path)
    page = playback(read_draft(draft), pack)["page"]
    assert "Modules, top to bottom (each may use only the ones below it): reports, then orders and payments" in page
    assert "First module: orders, first feature place_order" in page
    data = json.loads(answers("high.json").read_text())
    record_answer(draft, "modules", data["modules"] | {"first_flow": ["payments"]})
    page = playback(read_draft(draft), pack)["page"]
    assert "First module: orders, first feature place_order; also in the first flow: payments" in page
    at = page.index("First module: orders, first feature place_order; also in the first flow: payments")
    assert page[at - 1].startswith("Modules, top to bottom") and page[at - 2].startswith("First flow:")


def test_the_page_groups_rekhas_standard_rules_and_lists_the_owners_nevers(tmp_path, pack):
    """Sections 02 and 03 say one short page; listing Rekha's ~30 standard rules one by one made it ~60 lines.
    The standard rules are one line (how many, and where to read them); the owner's nevers stay in full."""
    data = playback(read_draft(short_draft(tmp_path)), pack)
    page = data["page"]
    standard = [r for r in data["rules"] if r["source"] == "default"]
    nevers = [r for r in data["rules"] if r["source"] == "never"]
    assert standard and nevers
    assert not [line for line in page if any(line.startswith(f"- {r['id']}:") for r in standard)]
    for r in nevers:
        assert any(line.startswith(f"- {r['id']}: {r['text']}") for line in page), r["id"]
    [line] = [line for line in page if line.startswith("Rekha's standard rules:")]
    assert f"{len(standard)} more" in line and "docs/rules.md" in line
    assert len(data["rules"]) == len(standard) + len(nevers)  # the JSON keeps every rule
    assert len(page) < 50, len(page)


def test_every_option_has_a_description():
    """`rekha interview next` gave an empty description to every option but the recommended one; the question
    tool needs one for each."""
    for x in qs:
        if x.options:
            assert len(x.descriptions) == len(x.options), x.id
            assert all(d.strip() and len(d) <= 120 for d in x.descriptions), x.id


def test_next_gives_every_option_a_description(tmp_path, pack):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid in ("A0", "A1", "A2"):
        record_answer(draft, qid, data["answers"][qid])
    seen = 0
    while True:
        shown = iv.question_tool_json(next_questions(read_draft(draft), pack), iv.proposals(read_draft(draft)))
        if shown["done"]:
            break
        for item in shown["questions"]:
            x = q(item["id"])
            for option in item["options"]:
                assert option["description"].strip(), (item["id"], option["label"])
                seen += 1
            if x.options:  # the recommended one keeps its why
                assert item["options"][0]["description"] == iv._why(x, read_draft(draft)["answers"])
        for item in shown["questions"]:
            x = q(item["id"])
            value = data["nevers"] if x.id == "B3" else data["answers"].get(x.id, iv.default_value(x, {}))
            record_answer(draft, x.id, value)
        if "modules" not in read_draft(draft):
            record_answer(draft, "modules", data["modules"])
    assert seen > 10


# --- changing a never's check after confirm (`rekha interview never`) ------------------------------------------


@pytest.fixture
def confirmed(in_tmp, pack):
    replay(answers("high.json"), in_tmp, pack, created=DAY)
    return in_tmp / ".rekha/profile.json"


def test_never_changes_only_that_nevers_check(confirmed, capsys):
    """Neither the owner nor an agent edits the profile by hand to change a never's kind of check after confirm.
    Only `nevers` changes, which the profile's hash leaves out (the never fingerprints catch it instead), and the
    command says a render is needed."""
    from rekha.render import profile_sha256
    from rekha.shared import rules_tool

    before = json.loads(confirmed.read_text())
    code, out, err = run(
        capsys,
        "interview",
        "never",
        "4",
        "--capability",
        "banned-api",
        "--params",
        '{"pattern": "promise_date", "allowed": []}',
    )
    assert code == 0, err
    after = json.loads(confirmed.read_text())
    assert list(after) == list(before) and {k for k in after if after[k] != before[k]} == {"nevers"}
    assert after["nevers"][:3] == before["nevers"][:3]
    assert after["nevers"][3] == {
        "id": "R-NEVER-4",
        "text": before["nevers"][3]["text"],  # the owner's words stay as they are
        "capability": "banned-api",
        "params": {"pattern": "promise_date", "allowed": []},
    }
    assert profile_sha256(after) == profile_sha256(before)
    tool = rules_tool()
    assert tool.fingerprint(after["nevers"][3]) != tool.fingerprint(before["nevers"][3])
    assert "R-NEVER-4" in out and "banned-api" in out
    assert "rekha render --profile .rekha/profile.json" in out and "make verify" in out


def test_never_to_prose_only_takes_a_reason_and_drops_the_params(confirmed, capsys):
    code, _, err = run(capsys, "interview", "never", "R-NEVER-1", "--capability", "prose-only", "--reason", "Not yet")
    assert code == 0, err
    never = json.loads(confirmed.read_text())["nevers"][0]
    assert never == {"id": "R-NEVER-1", "text": never["text"], "capability": "prose-only", "reason": "Not yet"}


@pytest.mark.parametrize(
    "argv,said",
    [
        (["9", "--capability", "prose-only", "--reason", "x"], "R-NEVER-1"),  # names the nevers there are
        (["2", "--capability", "immutable-path"], "params"),
        (["2", "--capability", "banned-api", "--params", '{"pattern": 1}'], "nevers[1]"),
        (["2", "--capability", "prose-only"], "reason"),
        (["2", "--capability", "teleport", "--params", "{}"], "capability"),
        (["2", "--capability", "banned-api", "--params", "not json"], "JSON"),
    ],
)
def test_never_refuses_and_writes_nothing(confirmed, capsys, argv, said):
    before = confirmed.read_bytes()
    code, _, err = run(capsys, "interview", "never", *argv)
    assert code != 0 and said in err, err
    assert confirmed.read_bytes() == before


def test_never_waits_for_confirm_and_leaves_an_activated_never_to_a_decision(in_tmp, pack, capsys):
    draft = in_tmp / ".rekha/profile.draft.json"
    answer_all(draft)
    code, _, err = run(capsys, "interview", "never", "1", "--capability", "prose-only", "--reason", "x")
    assert code == 1 and "rekha interview answer B3" in err  # before confirm, B3 is saved again
    confirm(draft, in_tmp / ".rekha/profile.json", pack, created=DAY)
    profile = in_tmp / ".rekha/profile.json"
    data = json.loads(profile.read_text())
    data["activated"] = [{"rule": "R-NEVER-3", "target": "orders"}]
    profile.write_text(json.dumps(data, indent=2) + "\n")
    before = profile.read_bytes()
    code, _, err = run(capsys, "interview", "never", "3", "--capability", "prose-only", "--reason", "x")
    assert code == 1 and "activated" in err and "decision" in err
    assert profile.read_bytes() == before


def test_the_playback_after_confirm_reads_the_profile(confirmed, capsys):
    """After confirm the draft is gone, and the playback read an empty one ("Name: not said yet"). It now plays
    back the confirmed profile, a changed never included; confirm again says it is done and what comes next."""
    params = '{"pattern": "p", "allowed": []}'
    assert run(capsys, "interview", "never", "4", "--capability", "banned-api", "--params", params)[0] == 0
    code, out, _ = run(capsys, "interview", "playback", "--text", "--pack", "pack-mini")
    assert code == 0 and out.startswith("Name: Corner Shop Orders\n")
    assert "- R-NEVER-4: Never promise a delivery date the shop hasn't confirmed (a search of the code)" in out
    code, _, err = run(capsys, "interview", "confirm", "--pack", "pack-mini")
    assert code == 1 and "already confirmed" in err and "rekha render" in err


# --- the review of the CLI fixes (2026-12-18): each was seen failing first -------------------------------------


def test_after_confirm_answer_and_next_refuse_and_start_no_draft(confirmed, capsys):
    """After confirm, `answer` quietly started a new, empty draft beside the profile and `next` asked the name
    again; the playback then read that draft, and a second confirm would have written over the profile."""
    before = confirmed.read_bytes()
    code, out, err = run(capsys, "interview", "answer", "A0", "Another name")
    assert code == 1 and "Saved" not in out, out
    assert "already confirmed" in err and "rekha render --profile .rekha/profile.json" in err
    assert "rekha interview never" in err and "changes once the repo is rendered, with `rekha change`" in err
    code, out, err = run(capsys, "interview", "next", "--pack", "pack-mini")
    assert code == 1 and out == "" and "already confirmed" in err and "rekha render" in err
    with pytest.raises(InterviewError, match="already confirmed"):
        record_answer(confirmed.with_name("profile.draft.json"), "modules", {"layers": [["x"]], "first": "x"})
    assert sorted(p.name for p in confirmed.parent.iterdir()) == ["profile.json"]
    assert confirmed.read_bytes() == before


def test_a_draft_left_beside_a_confirmed_profile_is_never_read(confirmed, pack, capsys, tmp_path_factory):
    """A draft beside the profile (left by a stop between writing the one and removing the other, or made by
    hand): confirm wrote it over the confirmed profile, and the playback showed it and not what was confirmed."""
    elsewhere = tmp_path_factory.mktemp("elsewhere") / ".rekha/profile.draft.json"
    answer_all(elsewhere, "low.json")
    draft = confirmed.with_name("profile.draft.json")
    draft.write_bytes(elsewhere.read_bytes())
    before = confirmed.read_bytes()
    code, out, err = run(capsys, "interview", "confirm", "--pack", "pack-mini")
    assert code == 1 and "already confirmed" in err and str(draft.name) in err
    with pytest.raises(InterviewError, match="already confirmed"):
        confirm(draft, confirmed, pack, created=DAY)
    assert confirmed.read_bytes() == before and draft.exists()
    code, out, _ = run(capsys, "interview", "playback", "--text", "--pack", "pack-mini")
    assert code == 0 and out.startswith("Name: Corner Shop Orders\n") and "At stake: real people's data" in out


def _refusal(tmp_path, qid, given) -> str:
    with pytest.raises(InterviewError) as e:
        record_answer(draft_of(tmp_path), qid, given)
    return str(e.value)


@pytest.mark.parametrize(
    "qid,given,stored",
    [
        # several choices as the question tool gives them: the labels joined by commas
        ("B2", "Personal details, Payments", ["personal", "payments"]),
        ("B2", "Personal details (Recommended), Health or children's data", ["personal", "health-children"]),
        ("H1", "Orders and payments", ["orders", "payments"]),
        ("A4", "till: the cash drawer\nfloat: the opening cash", ["till: the cash drawer", "float: the opening cash"]),
        ("B5", "orders.Receipt, orders.Refund", ["orders.Receipt", "orders.Refund"]),
    ],
)
def test_a_refusals_command_holds_everything_that_was_given(tmp_path, qid, given, stored):
    """The command to copy kept one label of several ("Personal details, Payments" gave ["Personal details"]),
    and for a named list offered another answer altogether (B5 "orders.Receipt" gave ["No"]): copying it saved
    less, or other, than the owner said. Where Rekha can read what was given, the command holds all of it."""
    message = _refusal(tmp_path, qid, given)
    assert "like:" not in message, message
    record_answer(draft_of(tmp_path), qid, _fix_command(message, qid))
    assert read_draft(draft_of(tmp_path))["answers"][qid] == stored


def test_a_refusals_command_holds_what_was_given_even_where_v0_then_says_no(tmp_path):
    """E2 and E6 are detailed questions: v0 builds only their recommended answer. The command still holds what
    the owner said, so the next refusal is about that, not about an answer Rekha put in its place."""
    for qid, given, value in (
        ("E2", "Google, Email and password", ["Google", "Email and password"]),
        ("E6", "en, hi", ["en", "hi"]),
    ):
        message = _refusal(tmp_path, qid, given)
        assert "like:" not in message and _fix_command(message, qid) == value, message
        assert "not supported in v0" in _refusal(tmp_path, qid, value)


@pytest.mark.parametrize(
    "qid,given",
    [
        ("B2", "Personal details and payments"),
        ("B2", ["Personal", "Payments"]),
        ("B2", {"a": 1}),
        ("B3", "Never delete an order"),
        ("A4", ""),
        ("H1", "!!"),
        ("B5", ""),
    ],
)
def test_a_command_rekha_made_up_is_offered_as_an_example_only(tmp_path, qid, given):
    """Where the value can't be read, the command's value is Rekha's own example (the first option, a made-up
    never, "…"). It followed "Fix:" as if it were the answer; it now follows "like:", and it still saves."""
    message = _refusal(tmp_path, qid, given)
    assert f"like: rekha interview answer {qid} " in message, message
    assert "…" not in message.split("like:")[1], message
    record_answer(draft_of(tmp_path), qid, _fix_command(message, qid))


def test_never_changes_a_check_only_before_the_first_commit(confirmed, capsys):
    """The command is for the setup, before its first commit (init's step 6). Once the setup is committed every
    never is in force in the repo, and the command switched its check off (or swapped it) with no decision: the
    render that follows rewrites the checks to match. It now refuses there, as it does for an activated never."""
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], check=True)

    to_prose = ("interview", "never", "1", "--capability", "prose-only", "--reason", "Not yet")
    git("init", "-q", "-b", "main")
    assert run(capsys, *to_prose)[0] == 0  # a repo with no commit yet: the setup is still being made
    git("add", "-A")
    git("commit", "-q", "-m", "Initial setup")
    before = confirmed.read_bytes()
    code, out, err = run(capsys, "interview", "never", "2", "--capability", "prose-only", "--reason", "Not yet")
    assert code == 1 and out == "", out
    assert "R-NEVER-2" in err and "committed" in err and "decision" in err and "add-check" in err
    assert confirmed.read_bytes() == before


@pytest.mark.parametrize("reason", [" ", "\t", "\n  "])
def test_a_prose_only_never_needs_a_reason_with_words_in_it(tmp_path, confirmed, capsys, reason):
    """A reason of spaces passed for one: a never went to "written down only" (nothing fails when it is broken)
    with `prose only ( )` as its whole explanation, in the interview and with `rekha interview never`."""
    never = {"text": "Never promise a delivery time", "capability": "prose-only", "reason": reason}
    with pytest.raises(InterviewError, match="why no check fits"):
        record_answer(draft_of(tmp_path / "new"), "B3", [never])
    before = confirmed.read_bytes()
    code, _, err = run(capsys, "interview", "never", "1", "--capability", "prose-only", "--reason", reason)
    assert code == 1 and "why no check fits" in err and confirmed.read_bytes() == before


def test_the_playback_of_a_damaged_profile_says_whats_wrong(confirmed, capsys):
    """The playback read a draft through its checks, and the confirmed profile through none: a profile edited
    by hand into another shape ended in a traceback."""
    data = json.loads(confirmed.read_text())
    confirmed.write_text(json.dumps(data | {"answers": [], "nevers": "none"}))
    code, out, err = run(capsys, "interview", "playback", "--text", "--pack", "pack-mini")
    assert code == 1 and out == "" and "answers" in err and "nevers" in err and "Fix:" in err


def test_the_playback_of_a_profile_keeps_its_activated_rows(confirmed, capsys):
    """The playback of a confirmed profile dropped its `activated` rows, so a never that was switched on later
    still read "pending: ... isn't written yet"."""
    code, out, _ = run(capsys, "interview", "playback", "--pack", "pack-mini")
    waiting = [r for r in json.loads(out)["rules"] if r["source"] == "never" and r["state"] == "pending"]
    assert code == 0 and waiting
    rule = waiting[0]["id"]
    never = next(n for n in json.loads(confirmed.read_text())["nevers"] if n["id"] == rule)
    target = next(v for v in never["params"].values() if isinstance(v, str))
    data = json.loads(confirmed.read_text())
    data["activated"] = [{"rule": rule, "target": target}]
    confirmed.write_text(json.dumps(data, indent=2) + "\n")
    code, out, err = run(capsys, "interview", "playback", "--pack", "pack-mini")
    assert code == 0, err
    assert next(r for r in json.loads(out)["rules"] if r["id"] == rule)["state"] == "active"


# --- R073: what the agent proposed on the skip path is shown as proposed -----------------------------------


def skipped_draft(tmp_path, nevers_source="default", modules_source="default"):
    draft = draft_of(tmp_path)
    data = json.loads(answers("high.json").read_text())
    for qid in ("A0", "A1", "A2"):
        record_answer(draft, qid, data["answers"][qid])
    record_answer(draft, "B3", data["nevers"], source=nevers_source)
    record_answer(draft, "modules", data["modules"], source=modules_source)
    return draft


def test_playback_shows_proposed_nevers_and_modules_as_the_agents(tmp_path, pack):
    shown = playback(read_draft(skipped_draft(tmp_path)), pack)
    nevers = [r for r in shown["rules"] if r["source"] == "never"]
    assert nevers and all(r["proposed"] is True for r in nevers)
    assert not any(r["proposed"] for r in shown["rules"] if r["source"] != "never")
    assert shown["product"]["modules_proposed"] is True
    page = shown["page"]
    assert not any(line.startswith("Your nevers") for line in page)
    assert "Nevers proposed by the agent (say if wrong), and how each is checked:" in page
    assert any(
        line.startswith(
            "Modules, top to bottom (each may use only the ones below it; proposed by the agent, say if wrong):"
        )
        for line in page
    )
    assert any(
        line.startswith("First module: ") and line.endswith("(proposed by the agent, say if wrong)") for line in page
    )
    assert not any("your nevers" in line.lower() for line in page)  # the critical modules' line too
    assert any(line.startswith("Critical modules (proposed from the agent's nevers):") for line in page)


def test_playback_keeps_the_owners_own_words(tmp_path, pack):
    shown = playback(read_draft(skipped_draft(tmp_path, "owner", "owner")), pack)
    assert not any(r["proposed"] for r in shown["rules"])
    assert shown["product"]["modules_proposed"] is False
    page = shown["page"]
    assert "Your nevers, and how each is checked:" in page
    assert any(line.startswith("Modules, top to bottom (each may use only the ones below it): ") for line in page)
    assert any(line.startswith("Critical modules (proposed from your nevers):") for line in page)
    assert not any("proposed by the agent" in line for line in page)


def test_proposed_stays_marked_after_confirm_and_a_correction_makes_it_the_owners(tmp_path, pack):
    draft = skipped_draft(tmp_path)
    profile_path = tmp_path / ".rekha/profile.json"
    p = confirm(draft, profile_path, pack, created=DAY)
    assert p.sources["modules"] == "default" and validate_profile(p.to_dict()) == []
    after = playback(json.loads(profile_path.read_text()), pack)
    assert after["product"]["modules_proposed"] is True
    assert all(r["proposed"] for r in after["rules"] if r["source"] == "never")
    again = skipped_draft(tmp_path / "again")
    record_answer(again, "modules", json.loads(answers("high.json").read_text())["modules"])  # the owner says so
    assert playback(read_draft(again), pack)["product"]["modules_proposed"] is False


def test_cli_playback_text_marks_proposed(in_tmp, capsys):
    data = json.loads(answers("high.json").read_text())
    for qid in ("A0", "A1", "A2"):
        assert run(capsys, "interview", "answer", qid, json.dumps(data["answers"][qid]), "--pack", "pack-mini")[0] == 0
    given = json.dumps(data["nevers"])
    assert run(capsys, "interview", "answer", "B3", given, "--source", "default", "--pack", "pack-mini")[0] == 0
    assert (
        run(
            capsys,
            "interview",
            "answer",
            "modules",
            json.dumps(data["modules"]),
            "--source",
            "default",
            "--pack",
            "pack-mini",
        )[0]
        == 0
    )
    code, out, _ = run(capsys, "interview", "playback", "--text", "--pack", "pack-mini")
    assert code == 0 and "Nevers proposed by the agent (say if wrong)" in out and "Your nevers" not in out


def test_the_nevers_are_asked_after_many_organisations(tmp_path, pack):
    """The commonest never for a product with many organisations keeps one's data from another, which is refused
    until E3 is known: so B3 waits for E3 (2026-12-19, try 3)."""
    draft = tmp_path / "draft.json"
    fresh = {"schema_version": 1, "answers": {}, "sources": {}}
    draft.write_text(json.dumps(fresh))
    for qid, value in [
        ("A0", "Shop"),
        ("A1", "A stock list"),
        ("A2", ["staff"]),
        ("B2", []),
        ("B4", False),
    ]:
        record_answer(draft, qid, value)
    ids = lambda: [x.id for x in next_questions(json.loads(draft.read_text()), pack)]  # noqa: E731
    assert "B3" not in ids() and "E3" in ids()
    record_answer(draft, "E3", "Yes")
    assert ids()[0] == "B3"


def test_a_question_the_pack_lacks_does_not_hold_back_what_waits_for_it(tmp_path, pack):
    no_db = dataclasses.replace(pack, flags=pack.flags | {"has_db": False})  # E3 exists only with a database
    draft = {
        "schema_version": 1,
        "answers": {"A0": "Shop", "A1": "x", "A2": ["staff"], "B2": [], "B4": False, "C2": "person"},
        "sources": {},
    }
    assert [x.id for x in next_questions(draft, no_db)][:1] == ["B3"]


def test_what_the_playback_calls_fixed_is_what_the_cli_refuses_to_change(tmp_path, pack):
    """2026-12-19, try 3: "Defaulted (say if any is wrong)" invited changes v0 then refused. The fixed list is
    computed from the same source as the refusal, so the two can't disagree."""
    from rekha.profile import v0_defaults

    shown = playback(read_draft(short_draft(tmp_path)), pack)
    assert set(shown["fixed"]) == set(v0_defaults()) & set(shown["fixed"]) and shown["fixed"]
    assert not set(shown["fixed"]) & set(shown["defaulted"])
    for qid in shown["defaulted"]:  # every row left under "Defaulted" can be changed: the CLI takes another answer
        assert qid not in v0_defaults(), qid
    for qid in shown["fixed"]:  # and every fixed one is refused when another answer is given
        other = next((v for v in q(qid).values if v != v0_defaults()[qid] and v != "*"), None)
        if other is None:  # nothing else to pick
            continue
        problems = validate_profile(with_answer(qid, other))
        assert any(p.path == f"answers.{qid}" and "not supported in v0" in p.message for p in problems), qid


def test_the_page_lists_the_fixed_answers_apart(tmp_path, pack):
    page = playback(read_draft(short_draft(tmp_path)), pack)["page"]
    assert "Defaulted (say if any is wrong):" in page
    at = page.index("Fixed in this version (v0 builds only these; they can't be changed yet):")
    assert at > page.index("Defaulted (say if any is wrong):")
    assert any(line.startswith("- Language") or line.startswith("- Sign-in") for line in page[at + 1 :]), page


def test_records_no_is_not_defaulted_when_a_never_names_records(tmp_path, pack):
    draft = short_draft(tmp_path)
    nevers = json.loads(answers("high.json").read_text())["nevers"]
    assert any(n["capability"] == "immutable-record" for n in nevers)
    assert "B5" not in playback(read_draft(draft), pack)["defaulted"]
    plain = draft_of(tmp_path / "plain")
    for qid in ("A0", "A1", "A2", "B2", "B4", "C2", "E3", "E4"):
        record_answer(plain, qid, json.loads(answers("high.json").read_text())["answers"][qid])
    record_answer(plain, "B3", [n for n in nevers if n["capability"] != "immutable-record"])
    record_answer(plain, "modules", json.loads(answers("high.json").read_text())["modules"])
    assert "B5" in playback(read_draft(plain), pack)["defaulted"]  # no never names one: "Records: No" is true


# --- R083, R084: how the sensitive data is protected, in levels ----------------------------------------------

LEVELS = ["The basics", "The basics plus extra locks", "Only the customer can open it", "In my own words"]


@pytest.mark.parametrize(
    "data,is_asked,first",
    [
        ([], False, None),
        (["personal"], False, "The basics"),  # a simple shop: nothing here calls for a question
        (["payments"], True, "The basics plus extra locks"),
        (["health-children"], True, "The basics plus extra locks"),
        (["personal", "payments"], True, "The basics plus extra locks"),
        (["personal", "health-children"], True, "The basics plus extra locks"),
    ],
)
def test_who_is_asked_about_data_safety_and_what_is_recommended(pack, data, is_asked, first):
    given = {"A0": "Shop", "A1": "x", "A2": ["staff"], "B2": data, "B4": False, "C2": "person", "E3": False}
    draft = {"schema_version": 1, "answers": given, "sources": {}}
    batch = next_questions(draft, pack)
    assert ("B6" in ids(batch)) is is_asked  # right after the round that asks B2
    if is_asked:
        options = iv.question_tool_json(batch)["questions"][0]["options"]
        assert options[0]["label"] == f"{first} (Recommended)"
    if first:
        assert recommended(q("B6"), given) == first
    done = draft | {"answers": given | {"C3": "ask", "E4": False, "B6": "basics"}, "nevers": []}
    if not is_asked:
        del done["answers"]["B6"]
    assert ids(next_questions(done, pack)) == ["G1"]  # a question that isn't asked holds nothing back


def test_data_safety_waits_for_the_data(pack):
    given = {"A0": "Shop", "A1": "x", "A2": ["staff"], "B4": False, "C2": "person"}
    assert "B6" not in ids(next_questions({"schema_version": 1, "answers": given, "sources": {}}, pack))


def test_only_the_customer_is_never_recommended_and_says_what_it_costs():
    b6 = q("B6")
    assert b6.options == LEVELS and b6.values == ["basics", "locked", "customer-keys", "*"]
    assert {b6.recommend, *(rule["recommend"] for rule in b6.recommend_if)} == set(LEVELS[:2])
    cost = b6.descriptions[2].lower()
    for word in ("search", "ai", "reports", "support", "lost key", "lost data"):
        assert word in cost, word


def test_the_data_safety_question_puts_nobody_off():
    """It is asked of people who write no code: short, and none of the trade's words."""
    b6 = q("B6")
    said = [b6.text, *b6.options, *b6.descriptions, b6.why, *(rule["why"] for rule in b6.recommend_if)]
    for text in said:
        assert text and len(text) <= 230, (len(text), text)
        for word in ("envelope", "kms", "blind index", "encrypt", "key service", "fingerprint", "complian"):
            assert word not in text.lower(), (word, text)


def test_a_skip_gives_the_basics_and_says_what_they_are(tmp_path, pack):
    """The owner, 19 Dec 2026: the first level is for everybody. So a skip records it, marked as a default."""
    draft = short_draft(tmp_path, B2=["Payments"])  # asked, and not answered
    shown = playback(read_draft(draft), pack)
    assert shown["defaulted"]["B6"]["answer"] == "The basics" and "skipped" in shown["defaulted"]["B6"]["why"]
    [line] = [line for line in shown["page"] if "Data safety" in line]
    assert line.startswith("- Data safety: The basics (") and "each role sees only" in line
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert (p.answers["B6"], p.sources["B6"]) == ("basics", "default")


def test_a_skip_where_more_is_recommended_says_so(tmp_path, pack):
    """The extra locks are work the owner didn't agree to, so a skip doesn't record them; the page mentions them."""
    draft = short_draft(tmp_path, B2=["Health or children's data"])
    [line] = [line for line in playback(read_draft(draft), pack)["page"] if "Data safety" in line]
    assert "The basics (" in line and 'Rekha suggests "The basics plus extra locks" here' in line
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert (p.answers["B6"], p.sources["B6"]) == ("basics", "default")


def test_words_saved_as_a_default_show_as_they_are(tmp_path, pack):
    draft = short_draft(tmp_path)
    record_answer(draft, "B6", "Encrypt the ID number", source="default")
    assert "- Data safety: Encrypt the ID number" in playback(read_draft(draft), pack)["page"]


def test_a_simple_product_isnt_asked_and_the_owner_can_still_change_it(tmp_path, pack):
    draft = short_draft(tmp_path)  # personal details only
    shown = playback(read_draft(draft), pack)
    assert "wasn't asked" in shown["defaulted"]["B6"]["why"] and "skipped" not in shown["defaulted"]["B6"]["why"]
    assert len([line for line in shown["page"] if "Data safety" in line]) == 1
    record_answer(draft, "B6", "The basics plus extra locks")
    shown = playback(read_draft(draft), pack)
    assert "B6" not in shown["defaulted"] and "Data safety: The basics plus extra locks" in shown["page"]
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert (p.answers["B6"], p.sources["B6"]) == ("locked", "owner")


@pytest.mark.parametrize(
    "given,stored,line",
    [
        ("The basics (Recommended)", "basics", "Data safety: The basics"),
        (" the basics PLUS extra locks", "locked", "Data safety: The basics plus extra locks"),  # typed by hand
        ("Only the customer can open it", "customer-keys", "Data safety: Only the customer can open it"),
        (
            "Encrypt the ID number with our own key.\n\nDelete after 2 years.",
            "Encrypt the ID number with our own key.\n\nDelete after 2 years.",
            "Data safety (your words): Encrypt the ID number with our own key. Delete after 2 years.",
        ),
    ],
)
def test_data_safety_takes_an_option_or_the_owners_own_words(tmp_path, pack, given, stored, line):
    draft = short_draft(tmp_path, B6=given)
    assert read_draft(draft)["answers"]["B6"] == stored
    shown = playback(read_draft(draft), pack)
    assert [x for x in shown["page"] if "Data safety" in x] == [line] and "B6" not in shown["defaulted"]


def test_own_words_need_the_words(tmp_path):
    """Picking the option alone says nothing: the refusal asks for the words and shows the shape."""
    message = _refusal(tmp_path, "B6", "In my own words")
    assert "own words" in message and "JSON list" not in message
    assert "like: rekha interview answer B6 " in message
    for blank in ("", "  "):
        assert "wasn't saved" in _refusal(tmp_path, "B6", blank)


def test_decide_later_is_gone_and_reads_as_a_skip(tmp_path, pack):
    """R083's "Decide later": said now, or saved in a draft or a profile from then, it is the basics as a default,
    never the owner's own words "later"."""
    draft = draft_of(tmp_path)
    for said in ("later", " Decide later"):
        short_draft(tmp_path, B6=said)
        saved = json.loads(draft.read_text())
        assert (saved["answers"]["B6"], saved["sources"]["B6"]) == ("basics", "default")
    old = json.loads(draft.read_text())
    old["answers"]["B6"], old["sources"]["B6"] = "later", "owner"
    draft.write_text(json.dumps(old))
    read = read_draft(draft)
    assert (read["answers"]["B6"], read["sources"]["B6"]) == ("basics", "default")
    confirm(draft, tmp_path / "profile.json", pack, created=DAY)
    profile = json.loads((tmp_path / "profile.json").read_text())
    profile["answers"]["B6"], profile["sources"]["B6"] = "later", "owner"
    (tmp_path / "profile.json").write_text(json.dumps(profile))
    p = load_profile(tmp_path / "profile.json")
    assert (p.answers["B6"], p.sources["B6"]) == ("basics", "default")
    [line] = [x for x in playback(profile, pack)["page"] if "Data safety" in x]  # a confirmed profile played back
    assert line.startswith("- Data safety: The basics (")


def test_no_sensitive_data_drops_an_earlier_data_safety_answer(tmp_path, pack):
    draft = short_draft(tmp_path, B6="The basics", B2=["None"])
    assert not [x for x in playback(read_draft(draft), pack)["page"] if "Data safety" in x]
    p = confirm(draft, tmp_path / ".rekha/profile.json", pack, created=DAY)
    assert "B6" not in p.answers and "B6" not in p.sources
