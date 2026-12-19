"""2026-12-19, try 4: in two rehearsals the owner typed a clear yes, and the guard's own comparison would have
refused it, because the decision the agent wrote didn't match the question it had asked. Here: the wrapper's real
path counts as its name, the words line may say what was asked, the agent can get the line its question needs
before it asks, and a refusal says which names the question left out. A name the owner was never shown still
loses the yes."""

from __future__ import annotations

from pathlib import Path

import pytest

from guard import approvals, transcript
from guard.tests.helpers import (
    agent_line,
    git,
    owner_line,
    print_mode_line,
    tool_result_line,
    typed_line,
    write_transcript,
)
from guard.tests.test_spoken_approvals import PROD, decision, record, repo, run

NAV = "frontend/src/app/nav.ts"
ROLES = "backend/modules/accounts/role_screens.json"
ADD = "make add-dep ECO=pypi NAME=barcodes"
MERGE_PATH = "tools/guard/wrappers/merge.py"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch):
    monkeypatch.setattr(approvals, "WAIT_S", 0.0)


def asked_of(words: str, changed: str) -> approvals.Asked:
    found = approvals.read("0002", decision("0002", words, changed))
    assert found is not None
    return found


def chat(tmp_path: Path, asked: approvals.Asked, *lines, operation: str = "", also: tuple[str, ...] = ()):
    where = write_transcript(tmp_path / "projects/shop/s1.jsonl", *lines)
    return approvals.chat_yes(asked, approvals.Chat(str(where), "s1", operation, also))


# --- the two rehearsals, with made-up names -------------------------------------------------------------------

FIRST_QUESTION = (
    "Before I build, three things need your yes:\n\n"
    f"1. **Add the barcode package** (`barcodes`, from PyPI, via `{ADD}`).\n"
    "2. **Give staff a new page** (one new screen, `parcels`, made with `make new-screen NAME=parcels ROLES=staff`; "
    f"this changes `{NAV}` and `{ROLES}`).\n"
    f"3. **Let me merge once every check and review passes** (`{MERGE_PATH}`).\n\n"
    "Waiting for your answer: yes to all three (package, page, merge), or which ones?"
)
FIRST_CHANGED = (
    f"\n  - the package `barcodes` (pypi), added with `{ADD}`, to read parcel labels"
    "\n  - a new screen `parcels` for the staff role only (`make new-screen NAME=parcels ROLES=staff`), which "
    f"changes `{NAV}` and `{ROLES}`"
    "\n  - `merge.py`: an agent may merge this work once every check and review passes"
)
SECOND_ASKED = "yes to the barcodes package and to the staff-only Parcels screen with that wording?"
SECOND_QUESTION = (
    "Two things on your ask-first list need your yes:\n\n"
    f"1. **New package: barcodes** (Python). I'll install it with `{ADD}`.\n"
    '2. **Permissions: a new "Parcels" screen for staff only.**\n\n'
    f"Waiting for your answer: {SECOND_ASKED}"
)
SECOND_WORDS = f'"yes to both" (asked: "{SECOND_ASKED}")'
SECOND_CHANGED = (
    f"\n  - The package barcodes: `{ADD}`, to read parcel labels."
    f'\n  - Permissions: a new "Parcels" screen for the staff role only (`{NAV}`, `{ROLES}`).'
)


def test_the_first_rehearsals_yes_counts(tmp_path, capsys):
    """The question named the merge wrapper by its path, and the decision by its file name."""
    root = repo(tmp_path)
    record(root, "0002-parcels.md", decision("0002", '"yes to all three"', FIRST_CHANGED))
    said = [agent_line(FIRST_QUESTION), typed_line("yes to all three")]
    assert run(root, capsys, "Bash", said=said, command=f"{ADD} DECISION=0002") == ("allow", "")
    merge = f"python3 {MERGE_PATH} 12 --decision 0002"
    assert run(root, capsys, "Bash", said=said, command=merge) == ("allow", "")


def test_the_second_rehearsals_yes_is_refused_for_the_two_files_alone_and_says_so(tmp_path, capsys):
    root = repo(tmp_path)
    record(root, "0002-parcels.md", decision("0002", SECOND_WORDS, SECOND_CHANGED))
    said = [agent_line(SECOND_QUESTION), typed_line("yes to both")]
    answer, err = run(root, capsys, "Bash", said=said, command=f"{ADD} DECISION=0002")
    assert answer == "block"
    assert f"naming {NAV}, {ROLES})" in err, err  # these two and nothing else
    assert "make decision-ask ID=0002" in err and "type their yes again" in err
    # asked again with the line the command prints, the same yes counts
    line = approvals.record_line(asked_of(SECOND_WORDS, SECOND_CHANGED))
    again = [*said, agent_line(f"I left two files out.\n\n{line}\n\nWaiting for your answer: {SECOND_ASKED}")]
    again.append(typed_line("yes to both"))
    assert run(root, capsys, "Bash", said=again, command=f"{ADD} DECISION=0002") == ("allow", "")


# --- a wrapper by its path -------------------------------------------------------------------------------------


def test_every_wrapper_is_known_by_its_path():
    folder = Path(approvals.__file__).parent / "wrappers"
    assert {p.name for p in folder.glob("*.py") if not p.name.startswith("_")} == approvals.WRAPPERS


@pytest.mark.parametrize(
    "shown",
    [
        "other/merge.py",
        "wrappers/merge.py",
        f"x/{MERGE_PATH}",
        f"./{MERGE_PATH}",
        f"../{MERGE_PATH}",
        f"/work/shop/{MERGE_PATH}",
        f"{MERGE_PATH}.bak",
        f"{MERGE_PATH}c",
        f"{MERGE_PATH}/x",
        "tools/guard/merge.py",
        "tools/guard/wrappers/push.py",
        "Tools/guard/wrappers/merge.py",
        "tools/guard/wrappers/",
        "merge",
    ],
)
def test_no_other_file_counts_as_the_wrapper(shown, tmp_path):
    asked = asked_of('"yes"', "`merge.py`, once the checks pass")
    ok, why = chat(tmp_path, asked, agent_line(f"May I use `{shown}`?"), typed_line("yes"))
    assert not ok and "naming merge.py" in why, why


def test_only_a_guards_wrapper_has_two_names(tmp_path):
    for name, shown in (
        ("setup.py", "tools/guard/wrappers/setup.py"),  # no such wrapper
        ("_common.py", "tools/guard/wrappers/_common.py"),  # no wrapper a yes is for
        ("other/merge.py", MERGE_PATH),
        (MERGE_PATH, "merge.py"),  # the other way round: the decision is the exact one, so the question is too
    ):
        ok, why = chat(tmp_path, asked_of('"yes"', f"`{name}`"), agent_line(f"May I use `{shown}`?"), typed_line("yes"))
        assert not ok and f"naming {name}" in why, (name, why)


def test_the_call_itself_must_be_named_as_it_is(tmp_path, capsys):
    """A file called merge.py at the top of the repo is not the wrapper: a question about the wrapper isn't a
    question about that file, whatever the decision names."""
    asked = asked_of('"yes"', "`merge.py`")
    lines = (agent_line(f"May I use `{MERGE_PATH}`?"), typed_line("yes"))
    assert chat(tmp_path, asked, *lines)[0]
    assert not chat(tmp_path, asked, *lines, operation="merge.py")[0]
    assert not chat(tmp_path, asked, *lines, also=("merge.py",))[0]
    root = repo(tmp_path)
    record(root, "0002-merge.md", decision("0002", '"yes"', "`merge.py`"))
    accept = "python3 tools/guard/wrappers/accept_edit.py merge.py --decision 0002"
    answer, err = run(root, capsys, "Bash", said=list(lines), command=accept)
    assert answer == "block" and "naming merge.py" in err


def test_only_the_script_a_command_runs_is_left_out_of_what_it_gives(tmp_path, capsys):
    """accept_edit.py given merge.py is about that file: a question about running merge.py isn't the yes for it."""
    root = repo(tmp_path)
    record(root, "0002-merge.md", decision("0002", '"yes"', f"`merge.py`; `{MERGE_PATH}`"))
    said = [agent_line(f"May I use `{MERGE_PATH}`?"), typed_line("yes")]
    assert run(root, capsys, "Bash", said=said, command=f"python3 {MERGE_PATH} 12 --decision 0002")[0] == "allow"
    assert run(root, capsys, "Bash", said=said, command=f"{MERGE_PATH} 12 --decision 0002")[0] == "allow"
    accept = f"python3 tools/guard/wrappers/accept_edit.py {MERGE_PATH} --decision 0002"
    answer, err = run(root, capsys, "Bash", said=said, command=accept)
    assert answer == "block" and "naming merge.py)" in err, err


def test_a_comment_about_the_wrapper_is_no_yes_for_a_changed_file_of_its_name(tmp_path, capsys):
    """In CI too: the pull request changes a merge.py at the repo's top, and the question named the wrapper."""
    from guard.tests import test_approvals as workflow

    root = workflow.base(tmp_path)
    question = workflow.comment(workflow.AGENT_ID, f"0163 uses `{MERGE_PATH}`", "2026-12-19T09:00:00Z")
    yes = workflow.comment(workflow.OWNER_ID, "yes 0163", "2026-12-19T10:00:00Z")
    files = {"0163-merge.md": decision("0163", '"yes"', "`merge.py`")}
    gh = workflow.GitHub(files, [question, yes])
    assert workflow.status(root, gh)["state"] == "success"
    for other in ({"filename": "merge.py"}, {"filename": "x.py", "previous_filename": "merge.py"}):
        gh = workflow.GitHub(files, [question, yes])
        gh.also = [other]
        assert workflow.status(root, gh)["state"] == "failure", other
        assert "named merge.py" in capsys.readouterr().out


def test_a_comment_names_a_wrapper_by_its_path_too():
    def comments(shown: str) -> approvals.Comments:
        question = approvals.Comment(2002, f"0002 uses `{shown}`", "2026-12-19T09:00:00Z", "2026-12-19T09:00:00Z")
        yes = approvals.Comment(1001, "yes 0002", "2026-12-19T10:00:00Z", "2026-12-19T10:00:00Z")
        return approvals.Comments((question, yes), 1001)

    asked = asked_of('"yes"', "`merge.py`")
    assert approvals.source(asked, comments(MERGE_PATH)) == "comment"
    assert approvals.source(asked, comments(f"x/{MERGE_PATH}")) is None


# --- the words line -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ('"yes to both"', "yes to both"),
        ('"yes to both" (asked: "both?")', "yes to both"),
        ("“yes to both” (asked: “the staff-only page, or not?”)", "yes to both"),
        ("“yes, don’t wait” (asked: “now?”)", "yes, don’t wait"),
        # as before: one quoted text, whatever is in it
        ('"call it "Add parcel" please"', 'call it "Add parcel" please'),
        ('""Add parcel" is fine"', '"Add parcel" is fine'),
        ("yes to both", "yes to both"),
        # no words, whatever follows: a later quote is never read in their place
        ('""', ""),
        ('"" (asked: "both?")', ""),
        ('" " (asked: "both?")', ""),
        ("“” (asked: “both?”)", ""),
    ],
)
def test_the_quoted_text_is_the_owners_words_alone_or_with_what_was_asked(line, words):
    assert asked_of(line, "x.py").words == words


@pytest.mark.parametrize(
    "line",
    [
        '"yes" but not the package',
        '"yes" (only the page)',
        '"yes" (asked: "both?"; they then said no to the package)',
        '"yes" "but not the package"',
        '"yes" (asked: "both?") "no, wait"',
        '"yes" is what they didn\'t say',
        '"yes", unless the checks fail',
        # no list of limiting words is complete, so nothing else may follow at all
        '"yes" partly',
        '"yes" hold off on deps',
        '"yes" to the page',
        '"yes" tomorrow',
        '"yes", typed on 19 December',
        '"yes" (asked: both, deps excluded)',
        '"yes" (asked: "both?") for the page alone',
        '"yes" (asked: "both?" skip deps)',
        '"yes" (asked: "both?") (asked: "deps?")',
        '"yes" (asked: "both?"), deps excluded',
        '"yes" (their reply to another question)',
        '"yes" in answer to: "both?"',
        "'yes' (asked: 'both?')",
        "'the owners' yes, not mine' (asked: 'both?')",
        '"call it "Add parcel" now" (asked: "which name?")',  # where the quote ends can't be told
        '"yes',
        '"yes to "both (asked: x)',
    ],
)
def test_a_line_with_anything_else_after_the_quote_is_read_whole(line, tmp_path):
    """Read whole, it is in no message of the owner's, so the yes is refused: never half of what it says."""
    asked = asked_of(line, "x.py")
    assert asked.words != "yes" and asked.words.startswith(("y", "'", '"')), asked.words
    ok, why = chat(tmp_path, asked, agent_line("May I change x.py?"), typed_line("yes"))
    assert not ok and "aren't in a message they typed" in why


def test_empty_quotes_stay_no_words_with_a_tail(tmp_path):
    asked = asked_of('"" (asked: "may I change x.py?")', "x.py")
    ok, why = chat(tmp_path, asked, agent_line("May I change x.py?"), typed_line(""), typed_line("yes"))
    assert not ok and "quotes no words" in why


# --- the line to ask with -------------------------------------------------------------------------------------


def ask(root: Path, capsys, number: str = "0002") -> tuple[int, str, str]:
    code = approvals.main(["--ask", number], root=root, environ={})
    out = capsys.readouterr()
    return code, out.out, out.err


def record_of(out: str) -> str:
    (line,) = [line for line in out.splitlines() if line.startswith("For the record: ")]
    return line


@pytest.mark.parametrize(
    ("changed", "commands"),
    [
        (FIRST_CHANGED, [f"{ADD} DECISION=0002", f"python3 {MERGE_PATH} 12 --decision 0002"]),
        (SECOND_CHANGED, [f"{ADD} DECISION=0002"]),
        # plain words a command gives a wrapper: a package, a module, a file with no mark of a path in it
        ("the package requests, with make add-dep", ["make add-dep ECO=pypi NAME=requests DECISION=0002"]),
        ("R-NEVER-3 switched on for orders.", ["make rule-activate RULE=R-NEVER-3 TARGET=orders DECISION=0002"]),
        ("accept_edit.py for Makefile", ["python3 tools/guard/wrappers/accept_edit.py Makefile --decision 0002"]),
        ("the  command\n  `make send-mail`\n\n  - and x.py.", ["make send-mail", "make add-dep NAME=x DECISION=0002"]),
    ],
)
def test_a_question_with_the_printed_line_is_enough(changed, commands, tmp_path, capsys):
    """The draft first (its words empty), the line it prints in the question, the owner's yes, then their words."""
    never = [{"rule": "R-NEVER-3", "paths": [], "commands": ["make send-mail"]}]
    root = repo(tmp_path, never=never)
    record(root, "0002-draft.md", decision("0002", "", changed))
    code, out, err = ask(root, capsys)
    assert code == 0, err
    line = record_of(out)
    question = agent_line(f"May I go on with the plan?\n\n{line}\n\nWaiting for your answer: yes to all of it?")
    said = [question, typed_line("go on then")]
    for command in commands:
        if command == "make send-mail":  # the draft itself grants nothing; a wrapper refuses it by itself
            assert run(root, capsys, "Bash", said=said, command=command)[0] == "block"
    record(root, "0002-draft.md", decision("0002", '"go on then"', changed))
    for command in commands:
        assert run(root, capsys, "Bash", said=said, command=command) == ("allow", ""), command
    # the same question without the line
    bare = [agent_line("May I go on with the plan?\n\nWaiting for your answer: yes to all of it?"), said[1]]
    for command in commands:
        assert run(root, capsys, "Bash", said=bare, command=command)[0] == "block", command
    # a name added after the yes loses it, as ever
    record(root, "0002-draft.md", decision("0002", '"go on then"', f"{changed} and docs/rules.md"))
    answer, err = run(root, capsys, "Bash", said=said, command=commands[0])
    assert answer == "block" and "naming docs/rules.md)" in err, err


def test_asking_writes_nothing_and_prints_every_name(tmp_path, capsys):
    root = repo(tmp_path)
    record(root, "0002-draft.md", decision("0002", "", SECOND_CHANGED))
    before = git(root, "status", "--porcelain")
    code, out, _ = ask(root, capsys)
    assert code == 0 and git(root, "status", "--porcelain") == before
    for name in approvals.needed(asked_of('"x"', SECOND_CHANGED)):
        assert f"`{name}`" in out, name
    assert "\n" not in record_of(out) and "grants nothing" in out and "Waiting for your answer" in out


def test_asking_says_what_is_wrong_with_a_draft(tmp_path, capsys):
    root = repo(tmp_path)
    for number, why in (("0099", "doesn't exist"), ("7", "isn't a decision id"), ("../0001", "isn't a decision id")):
        code, out, err = ask(root, capsys, number)
        assert code == 1 and why in err and "Fix: " in err and "For the record" not in out, err
    record(root, "0002-draft.md", decision("0002", "", ""))
    code, _, err = ask(root, capsys)
    assert code == 1 and "`- What changed:` line is empty" in err
    record(root, "0002-draft.md", decision("0002", "", "x.py"))
    record(root, "0002-other.md", decision("0002", "", "y.py"))
    code, _, err = ask(root, capsys)
    assert code == 1 and "0002-draft.md, 0002-other.md" in err
    (root / "docs/decisions/0003-link.md").symlink_to(root / "docs/decisions/0002-draft.md")
    code, _, err = ask(root, capsys, "0003")
    assert code == 1 and "doesn't exist" in err


def test_the_hook_lets_the_agent_ask(tmp_path, capsys):
    root = repo(tmp_path)
    record(root, "0002-draft.md", decision("0002", "", "x.py"))
    assert run(root, capsys, "Bash", said=[], command="make decision-ask ID=0002") == ("allow", "")


# --- what a refusal says ---------------------------------------------------------------------------------------


def test_a_refusal_names_what_the_question_left_out_and_nothing_else(tmp_path, capsys):
    root = repo(tmp_path)
    record(root, "0002-cache.md", decision("0002", '"yes"', f"`{PROD}`, x.py and `make send-mail`"))
    said = [agent_line(f"May I change `{PROD}`?"), typed_line("yes")]
    answer, err = run(root, capsys, said=said, file_path=PROD, old_string="a", new_string="b")
    assert answer == "block" and "naming x.py, make send-mail)" in err, err
    assert "make decision-ask ID=0002" in err and "`- What changed:`" in err
    not_next = [*said[:1], typed_line("hm"), typed_line("yes")]
    _, err = run(root, capsys, said=not_next, file_path=PROD, old_string="a", new_string="b")
    assert "not as their next message after a question of yours" in err, err


def test_claude_p_reports_a_mismatch_beside_itself(tmp_path, capsys):
    root = repo(tmp_path)
    record(root, "0002-parcels.md", decision("0002", SECOND_WORDS, SECOND_CHANGED))
    command = f"{ADD} DECISION=0002"
    said = [print_mode_line("build it"), agent_line(SECOND_QUESTION), print_mode_line("yes to both")]
    answer, err = run(root, capsys, "Bash", said=said, command=command)
    assert answer == "block" and "started with claude -p" in err
    assert f"{NAV}, {ROLES}" in err and "make decision-ask ID=0002" in err and "without -p" in err, err
    assert "isn't the cause" not in err
    other = [*said[:2], print_mode_line("sure, both")]  # the decision quotes other words
    answer, err = run(root, capsys, "Bash", said=other, command=command)
    assert answer == "block" and "started with claude -p" in err and "words" in err and "isn't the cause" not in err
    # nothing wrong with the decision: the session is the only cause, as before
    line = approvals.record_line(asked_of(SECOND_WORDS, SECOND_CHANGED))
    whole = [said[0], agent_line(f"{SECOND_QUESTION}\n{line}"), said[2]]
    answer, err = run(root, capsys, "Bash", said=whole, command=command)
    assert answer == "block" and "isn't the cause" in err and "left out" not in err


def test_the_workflow_says_which_names_the_comments_left_out(tmp_path, capsys):
    from guard.tests import test_approvals as workflow

    root = workflow.base(tmp_path)
    body = decision("0163", '"yes"', f"`{PROD}` and x.py")
    question = workflow.comment(workflow.AGENT_ID, f"0163 changes `{PROD}`", "2026-12-19T09:00:00Z")
    yes = workflow.comment(workflow.OWNER_ID, "yes 0163", "2026-12-19T10:00:00Z")
    gh = workflow.GitHub({"0163-cache.md": body}, [question, yes])
    assert workflow.status(root, gh)["description"] == "waiting for the owner's comment: yes 0163"
    assert "0163: the owner's yes is there, but no comment before it named x.py" in capsys.readouterr().out
    gh = workflow.GitHub({"0163-cache.md": body}, [question])
    workflow.status(root, gh)
    assert "yes is there" not in capsys.readouterr().out


# --- an answer picked in the question box ----------------------------------------------------------------------


def test_an_answer_picked_in_the_question_box_is_a_tools_result(tmp_path):
    """Claude Code writes what the owner picks (or types) in the AskUserQuestion box as that tool's result, a
    line with no origin and no promptSource (measured on 2.1.332): the owner's yes must be typed as a message."""
    asked = asked_of('"yes"', "x.py")
    picked = tool_result_line('User has answered your questions: "May I change x.py?"="yes"')
    box = agent_line("May I change x.py?")
    ok, why = chat(tmp_path, asked, typed_line("build it"), box, picked)
    assert not ok and "aren't in a message they typed" in why
    assert "question box" in transcript.FIX
    # asked again in a message, and typed
    again = (typed_line("build it"), box, picked, agent_line("Type it, please."))
    assert not chat(tmp_path, asked, *again, owner_line("yes"))[0]  # a line sent in through the SDK's input
    assert chat(tmp_path, asked, *again, typed_line("yes"))[0]
