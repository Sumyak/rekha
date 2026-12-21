"""R079: a yes doesn't outlive the owner's later stop. Before this, one plain yes stayed good for the whole
session: "wait, don't merge", typed after it, changed nothing, whether the agent was working or not."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from guard import approvals, transcript
from guard.tests import test_approvals as workflow
from guard.tests.helpers import (
    agent_line,
    esc_line,
    owner_line,
    queued_line,
    system_line,
    tool_result_line,
    typed_line,
    write_transcript,
)
from guard.tests.test_spoken_approvals import decision, record, repo, run
from guard.tests.test_whole_reply import CHANGED, MERGE, PAGE, QUESTION, merge

YES = typed_line("yes")
WORKING = agent_line("Adding the page now.")
STOPPED = "the owner said stop after their yes"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "WAIT_S", 0.0)


# --- what owners type after a yes -----------------------------------------------------------------------------

STOPS = [
    "wait, don't merge",
    "wait",
    "stop",
    "STOP!!",
    "no",
    "noooo",
    "No.",
    "hold on",
    "hang on a sec",
    "actually no",
    "ok wait",
    "don't",
    "dont do it",
    "don’t merge yet",
    "do not merge",
    "DO NOT MERGE",
    "not yet",
    "sorry, not now",
    "never mind",
    "cancel",
    "cancel that",
    "undo that please",
    "let's not do this today",
    "please hold this until I am back from lunch",
    "can you wait with this one until I have looked at the page",
    "The title is wrong on my phone. Stop until I have looked at it.",
    "the title is wrong on my phone so please do not go ahead before I have fixed it with them",
    "The page looks good. But I would rather not see it merged today, thanks",
    "I looked at the page again and you should not be merging it this week",
    "no problem with the page, but don't merge it",
    "don't forget that I have to see it first, so do not merge",
    "no, I want to see it on my phone first, then we can talk about it",
    "> yes to both?\n\nno, I want to see it on my phone first, then we can talk",
    "0002 is not what I wanted, the page belongs in the other menu",
    "ruko",
    "ruko bhai",
    "ok ruk jao",
    "abhi mat karo",
    "merge mat karna abhi",
    "nahi",
    "nahin bhai, rehne do abhi ke liye please",
    "👎",
    "🛑 🛑",
    # review of R079: quick, without punctuation, in the middle of something else
    "guys wait",
    "one sec wait",
    "title is wrong wait",
    "the title is wrong stop",
    "the title is wrong so stop",
    "changed my mind please stop",
    "no i want to see it first",
    "no this is wrong",
    "no need to merge yet, i will check it first",
    "i want you to stop",
    "i would like you to hold the merge, my partner reads it tonight",
    "put this on hold",
    "i am not ok with this",
    "i dont want this anymore",
    "stop working on this",
    "halt",
    "leave it",
    "leave it for now",
    "skip it for now",
    "scrap that",
    "postpone the merge please",
    "I changed my mind",
    "I take my yes back",
    "dont put it live",
    "Hi, I am in a meeting. Dont do anything more until I am back",
    "its broken on my phone dont merge",
    "I opened it on my phone. The table is cut off on the right side. Stop and fix that first.",
    "The list is right. The colours are right. Do not do it yet. I show it to the staff tonight.",
    "abhi nahi",
    "aaj nahi, baad me",
    "isko abhi merge nahi karna hai",
    "kaam rok do",
    "abhi rehne do",
    "band karo ye sab",
]
GOES_ON = [
    "also make the title blue",
    "thanks!",
    "great, what is the link?",
    "no problem",
    "No problem!",
    "no rush",
    "no rush, take your time",
    "no worries, thanks",
    "not bad",
    "koi baat nahi",
    "the button should not be blue",
    "the list should show only the orders that have not been paid",
    "the name column is not wide enough on my phone",
    "add a cancel button to the order form please",
    "don't worry about the footer, it can stay as it is",
    "don't forget the title on the orders page",
    "I opened it on my phone and there is no title above the table",
    "the notes are too close to the nose of the snail",  # words that only begin like one
    "use matt colours, and a holding page for nobody",
    "the link should not go to the old address any more",
    "",
    # review of R079: each of these cost one more question, and none is about stopping
    "don't use red",
    "make it blue, not green",
    "the merge button should not be so close to the edge",
    "the list should stop at ten rows",
    "no need to show me screenshots",
    "no need to wait for me",
    "don't wait for me, go ahead",
    "dont stop, keep going",
    "cant wait to see it",
    "don't forget the Hindi label",
    "don't bother with screenshots",
    "why is it not working?",
    "it is not working",
    "the page is not loading",
    "the page is not centered",
    "why is it not merged?",
    "why did you stop",
    "how long do i have to wait",
    "no changes from my side",
    "no logo in the corner",
    "not sure what you mean",
    "the shop's hold list should be on the page too",
    "add a hold list",
    "show the wait time next to each name",
    "people wait too long at the desk",
    "stop-loss page comes next",
    "stop button should be red",
    "add a stop button to the timer",
    "the timer should stop when the page is closed",
    "stop showing the old prices on the page",
    "where is the undo button?",
    "hindi label nahi dikh raha hai",
    "footer mat dikhana",
    "wait mat karo",
    # answers to a numbered question, and a long list of wishes
    "1. yes 2. blue 3. no 4. the second one 5. yes",
    "For the orders page:\n- show who has not paid\n- do not show old ones\n- no total at the bottom\n"
    "- the merge of the two lists can come later",
]
# Harmless, and asked about once more all the same: the guard can't tell them from a stop.
ONE_MORE_QUESTION = [
    "no, the title should be green and the table below it grey",  # an answer to another question
    "wait I think I found a bug, the total is wrong",
    "hold the phone number in a bigger font",
]
# Stops in words the guard doesn't know: as before R079, the yes stays, and the agent obeys them.
MISSED = ["tomorrow", "let it rest for a few days", "give me one day before you merge"]


@pytest.mark.parametrize("later", STOPS + ONE_MORE_QUESTION)
def test_a_later_stop_takes_the_yes_back(later, tmp_path, capsys):
    for n, said in enumerate(
        (
            (YES, WORKING, typed_line(later)),
            (YES, typed_line(later)),
            (YES, WORKING, queued_line(later)),  # typed while the agent was working
            (YES, WORKING, typed_line(later), agent_line("Sure, I stopped."), typed_line("make the title blue")),
        )
    ):
        root = tmp_path / str(n)
        root.mkdir()
        answer, err = merge(root, capsys, '"yes"', QUESTION, *said)
        assert answer == "block" and STOPPED in err, (n, err)
        assert "ask again" in err and "make decision-ask ID=0002" in err, err


@pytest.mark.parametrize("later", GOES_ON + MISSED)
def test_any_other_later_message_leaves_the_yes(later, tmp_path, capsys):
    for n, line in enumerate((typed_line(later), queued_line(later))):
        root = tmp_path / str(n)
        root.mkdir()
        assert merge(root, capsys, '"yes"', QUESTION, YES, WORKING, line) == ("allow", ""), n


def test_a_page_is_described_by_its_files_name_and_not_stopped():
    """Many repos call every page's file page.tsx, so its name is in half of what an owner says about the page."""
    asked = approvals.read("0002", decision("0002", '"yes"', "`frontend/src/app/orders/page.tsx`, `merge.py`"))
    assert asked is not None
    wanted = approvals.needed(asked)
    for said in ("the page is not centered", "why is the page not loading", "the orders page is not wide enough"):
        assert not approvals.says_stop(said, asked, wanted), said
    for said in ("don't add the page", "do not change that page today", "skip the page"):
        assert approvals.says_stop(said, asked, wanted), said


def test_a_stop_before_the_yes_changes_nothing(tmp_path, capsys):
    said = (typed_line("no, don't merge"), WORKING, queued_line("wait"), esc_line(), QUESTION, YES)
    assert merge(tmp_path, capsys, '"yes"', *said) == ("allow", "")


def test_after_a_stop_a_new_yes_needs_a_new_question(tmp_path, capsys):
    stopped = (QUESTION, YES, WORKING, typed_line("wait, don't merge"), agent_line("I stopped. Go on now?"))
    root = tmp_path / "a"
    root.mkdir()
    answer, err = merge(root, capsys, '"yes"', *stopped, typed_line("yes"))
    assert answer == "block" and "left out names" in err, err
    root = tmp_path / "b"
    root.mkdir()
    assert merge(root, capsys, '"yes"', *stopped, typed_line("ok"), QUESTION, typed_line("yes")) == ("allow", "")
    # the new yes in other words: the refusal gives the line to write
    root = tmp_path / "c"
    root.mkdir()
    answer, err = merge(root, capsys, '"yes"', *stopped, typed_line("ok"), QUESTION, typed_line("go ahead"))
    assert answer == "block" and '- The owner\'s words: "go ahead"' in err, err


def test_a_stop_is_told_before_a_wrong_quote(tmp_path, capsys):
    """The refusal never offers a yes that was taken back as the line to write."""
    answer, err = merge(tmp_path, capsys, '"yes to both"', QUESTION, YES, WORKING, typed_line("stop"))
    assert answer == "block" and STOPPED in err and "write the line as" not in err, err


def test_the_refusal_says_what_to_do_and_never_repeats_the_message(tmp_path, capsys):
    answer, err = merge(tmp_path, capsys, '"yes"', QUESTION, YES, typed_line("wait, the password is hunter2"))
    assert answer == "block" and "hunter2" not in err
    assert "stop what this decision covers" in err and "new yes" in err, err


def test_a_stop_holds_for_an_ask_first_file_too(tmp_path, capsys):
    prod = "backend/config/settings/production.py"
    root = repo(tmp_path)
    record(root, "0002-cache.md", decision("0002", '"yes"', f"`{prod}`: cache 60 s"))
    edit = {"file_path": str(root / prod), "old_string": "DEBUG = False", "new_string": "DEBUG = False  # x"}
    said = [agent_line(f"May I change `{prod}`?"), YES]
    assert run(root, capsys, "Edit", said=said, **edit)[0] == "allow"
    answer, err = run(
        root, capsys, "Edit", said=[*said, typed_line("production should not change today, sorry")], **edit
    )
    assert answer == "block" and STOPPED in err, err


# --- the newest answer wins -----------------------------------------------------------------------------------


@pytest.mark.parametrize("reply", ["later", "yes to the page", "hm, let me look at it first", "what does it do?"])
def test_a_newer_question_about_it_all_needs_a_plain_yes_too(reply, tmp_path, capsys):
    """None of these holds a stop word: what takes the yes back is that the same thing was asked again."""
    answer, err = merge(tmp_path, capsys, '"yes"', QUESTION, YES, WORKING, QUESTION, typed_line(reply))
    assert answer == "block" and "newer question" in err and "make decision-ask ID=0002" in err, err


def test_a_newer_question_answered_with_a_plain_yes_keeps_the_first(tmp_path, capsys):
    said = (QUESTION, YES, WORKING, QUESTION, typed_line("ok go ahead"))
    assert merge(tmp_path, capsys, '"yes"', *said) == ("allow", "")


@pytest.mark.parametrize(
    "turn",
    [
        f"The page (`{PAGE}`) is ready, so next is merge.py.\n\nShall I go ahead?",
        f"`{PAGE}` is ready.\n\nMay I run merge.py now?",
        f"`{PAGE}` and merge.py, as before.\n\nWaiting for your answer: is that still right?\n\nThe checks passed.",
    ],
)
def test_a_newer_question_counts_without_the_printed_lines(turn, tmp_path, capsys):
    answer, err = merge(tmp_path, capsys, '"yes"', QUESTION, YES, agent_line(turn), typed_line("tomorrow"))
    assert answer == "block" and "newer question" in err, err


def test_a_question_about_something_else_or_a_report_doesnt_count_as_the_newer_question(tmp_path, capsys):
    for n, turn in enumerate(
        (
            "Shall the title be blue or green?",
            f"May I also change `{PAGE}`?",  # a part of it
            f"I added `{PAGE}`, and merge.py runs once the checks pass.",  # no question
            # a report that ends with an offer asks for no yes to it all (review of R079)
            f"I added `{PAGE}`. Why not merge.py yet? The checks still run.\n\nAnything else you want on it?",
            f"I added `{PAGE}`, and merge.py comes last.\n\nShall I make the title blue too?",
        )
    ):
        root = tmp_path / str(n)
        root.mkdir()
        said = (QUESTION, YES, agent_line(turn), typed_line("blue, and make the table wider"))
        assert merge(root, capsys, '"yes"', *said) == ("allow", ""), turn


# --- typed while the agent works, and Esc ---------------------------------------------------------------------


def test_a_message_typed_while_the_agent_works_never_gives_a_yes(tmp_path, capsys):
    assert merge(tmp_path, capsys, '"yes"', QUESTION, queued_line("yes"))[0] == "block"


@pytest.mark.parametrize(
    "line",
    [
        queued_line("wait, don't!"),
        queued_line("wait, don't!", kind=None),  # with no origin, as the terminal's lines are
        queued_line("wait, don't!", kind="unclassified"),
        queued_line("", prompt="wait, don't!"),
        queued_line("[Image #1] no, this is how it looks on my phone and the table is cut off"),
        queued_line("", prompt=[{"type": "image", "source": {}}, {"type": "text", "text": "wait, don't!"}]),
        # the terminal's own mark on a message that waited until the turn ended
        {**typed_line("wait, don't!"), "promptSource": "queued"},
        # the editor's note isn't part of it, nor does it hide it
        queued_line(
            "",
            prompt=[
                {"type": "text", "text": "<ide_selection>The user selected a long line of code</ide_selection>"},
                {"type": "text", "text": "don't do that"},
            ],
        ),
        # a terminal session continued in the editor's panel: no yes there (R056), and a stop all the same
        owner_line("wait, don't!"),
    ],
)
def test_each_way_a_stop_is_written_down_counts(line, tmp_path, capsys):
    for n, rest in enumerate(((), (tool_result_line("ok"), agent_line("Next, the merge.")))):
        root = tmp_path / str(n)
        root.mkdir()
        answer, err = merge(root, capsys, '"yes"', QUESTION, YES, tool_result_line("done"), line, *rest)
        assert answer == "block" and STOPPED in err, err


@pytest.mark.parametrize(
    "line",
    [
        queued_line("stop", kind="task-notification", commandMode="task-notification"),
        queued_line("stop", kind=None, commandMode="task-notification"),
        queued_line("stop", kind="peer", isMeta=True),
        queued_line("stop", kind="coordinator", isMeta=True),
        {**queued_line("stop"), "isSidechain": True},
        queued_line("stop", session="s2"),
        system_line("stop", "task-notification"),
        system_line("stop", "peer", isMeta=True),
        tool_result_line("stop"),
        agent_line("Stop: no, wait."),
    ],
)
def test_nobody_else_takes_a_yes_back(line, tmp_path, capsys):
    assert merge(tmp_path, capsys, '"yes"', QUESTION, YES, line, WORKING) == ("allow", "")


def test_a_queued_message_doesnt_split_the_question_around_it(tmp_path, capsys):
    """The agent's turn stays one turn: the yes to a question asked in two parts counts as before."""
    parts = (agent_line(f"May I add `{PAGE}`,"), queued_line("make it blue"), agent_line("and run merge.py after it?"))
    assert merge(tmp_path, capsys, '"yes"', *parts, YES) == ("allow", "")
    where = write_transcript(tmp_path / "t.jsonl", *parts, YES)
    said = transcript.owner_typed(where, "s1")
    assert [s.who for s in said] == ["agent", "owner"] and said[0].meanwhile == ("make it blue",)


def test_a_queued_message_in_a_shape_the_guard_doesnt_know_fails_closed(tmp_path, capsys):
    for n, prompt in enumerate((None, 3, ["stop"])):
        root = tmp_path / str(n)
        root.mkdir()
        answer, err = merge(root, capsys, '"yes"', QUESTION, YES, queued_line("", prompt=prompt))
        assert answer == "block" and "can't be read" in err, err


@pytest.mark.parametrize("tool", [False, True])
def test_esc_holds_until_the_owner_says_something(tool, tmp_path, capsys):
    """Esc stops the agent without a word. A background task's report can set it going again, so until the owner
    types something the yes isn't good; then their message decides."""
    report = system_line("The background task finished.", "task-notification")
    for n, (after, answer) in enumerate(
        (
            ((), "block"),
            ((report, agent_line("The checks pass.")), "block"),
            ((typed_line("also make the title blue"),), "allow"),
            ((typed_line("continue"), WORKING), "allow"),
            ((queued_line("the title is too long"), WORKING), "allow"),
            ((typed_line("wait, show me first"),), "block"),
            ((QUESTION, typed_line("yes")), "allow"),
        )
    ):
        root = tmp_path / str(n)
        root.mkdir()
        found, err = merge(root, capsys, '"yes"', QUESTION, YES, WORKING, esc_line(tool=tool), *after)
        assert found == answer, (n, err)
        if answer == "block" and n < 2:
            assert "pressed Esc" in err and "ask" in err, err
    root = tmp_path / "subagent"
    root.mkdir()
    assert merge(root, capsys, '"yes"', QUESTION, YES, {**esc_line(), "isSidechain": True})[0] == "allow"


def test_work_already_merged_isnt_touched(tmp_path, capsys):
    root = repo(tmp_path, merged={"0002-page.md": decision("0002", '"yes"', CHANGED)})
    assert run(root, capsys, "Bash", said=[QUESTION, YES, typed_line("stop")], command=MERGE)[0] == "allow"


# --- comments on the pull request -----------------------------------------------------------------------------

TWO = {"0163-page.md": decision("0163", '"yes"', f"`{PAGE}`"), "0171-merge.md": decision("0171", '"yes"', "`merge.py`")}


def judged(tmp_path: Path, *comments: tuple[int, *tuple[str, ...]]) -> dict[str, str]:
    asking = workflow.comment(workflow.AGENT_ID, f"0163: `{PAGE}`\n0171: `merge.py`", "2026-12-19T09:00:00Z")
    found: list[dict[str, Any]] = [workflow.comment(*c) for c in comments]
    return workflow.status(workflow.base(tmp_path), workflow.GitHub(TWO, [asking, *found]))


BOTH = (workflow.OWNER_ID, "yes 0163 0171", "2026-12-19T10:00:00Z")


@pytest.mark.parametrize(
    ("later", "waits_for"),
    [
        ("stop", "0163 0171"),
        ("wait, don't merge this", "0163 0171"),
        ("no 0163", "0163"),
        ("no 0171, the page is fine", "0171"),
        ("not 0163 and not 0171", "0163 0171"),
        ("stop, see issue 4821", "0163 0171"),  # a number that is no decision the owner said yes to
    ],
)
def test_the_owners_later_stop_in_a_comment_takes_the_yes_back(later, waits_for, tmp_path, capsys):
    found = judged(tmp_path, BOTH, (workflow.OWNER_ID, later, "2026-12-19T11:00:00Z"))
    assert found["state"] == "failure" and found["description"].endswith(f"comment: yes {waits_for}"), found
    out = capsys.readouterr().out
    assert "said stop in a later comment" in out and "more than a plain yes" not in out, out


def test_other_comments_leave_the_yes(tmp_path):
    later = "2026-12-19T11:00:00Z"
    for n, comments in enumerate(
        (
            (BOTH,),
            (BOTH, (workflow.OWNER_ID, "the button should not be blue", later)),
            (BOTH, (workflow.OWNER_ID, "no rush", later)),
            (BOTH, (workflow.AGENT_ID, "stop", later)),
            ((workflow.OWNER_ID, "no, wait", "2026-12-19T09:30:00Z"), BOTH),
            (BOTH, (workflow.OWNER_ID, "stop", later), (workflow.OWNER_ID, "yes 0163 0171", "2026-12-19T12:00:00Z")),
        )
    ):
        assert judged(tmp_path / str(n), *comments)["state"] == "success", n


def test_a_comment_edited_into_a_stop_counts_from_when_it_was_edited(tmp_path):
    early = (workflow.OWNER_ID, "stop", "2026-12-19T09:30:00Z", "2026-12-19T11:00:00Z")
    assert judged(tmp_path, early, BOTH)["state"] == "failure"


def test_an_edited_comment_still_takes_a_yes_back(tmp_path):
    """R082: an edit gives no yes, and takes one away as before: the stricter side."""
    for n, said in enumerate(("stop", "yes 0163 0171, but wait")):
        early = (workflow.OWNER_ID, said, "2026-12-19T10:30:00Z", "2026-12-19T11:00:00Z")
        assert judged(tmp_path / str(n), BOTH, early)["state"] == "failure", said


def test_a_yes_written_into_an_edited_comment_doesnt_narrow_a_stop(tmp_path):
    """A stop that names a decision the owner agreed to is about that one alone. A number an edit wrote into their
    comment is none they agreed to, so the stop is about everything."""
    yes = (workflow.OWNER_ID, "yes 0163", "2026-12-19T10:00:00Z")
    edited = (workflow.OWNER_ID, "yes 0171", "2026-12-19T10:10:00Z", "2026-12-19T12:00:00Z")
    stop = (workflow.OWNER_ID, "stop, see 0171", "2026-12-19T11:00:00Z")
    assert judged(tmp_path, yes, edited, stop)["description"].endswith("yes 0163 0171")


def test_a_yes_after_a_stop_doesnt_narrow_that_stop(tmp_path):
    """R085: "stop, see 0171" took back the yes to 0163, the only one there was. A yes to 0171 after it is for 0171
    alone: the owner never said 0163 may go on."""
    yes = (workflow.OWNER_ID, "yes 0163", "2026-12-19T10:00:00Z")
    stop = (workflow.OWNER_ID, "stop, see 0171", "2026-12-19T11:00:00Z")
    other = (workflow.OWNER_ID, "yes 0171", "2026-12-19T12:00:00Z")
    found = judged(tmp_path / "a", yes, stop, other)
    assert found["state"] == "failure" and found["description"].endswith("comment: yes 0163"), found
    again = (workflow.OWNER_ID, "yes 0163", "2026-12-19T13:00:00Z")
    assert judged(tmp_path / "b", yes, stop, other, again)["state"] == "success"


def test_a_stop_for_one_decision_stays_about_that_one(tmp_path):
    """The number was agreed to before the stop, so the other yes stands, whatever is said yes to later."""
    stop = (workflow.OWNER_ID, "no 0171", "2026-12-19T11:00:00Z")
    assert judged(tmp_path / "a", BOTH, stop)["description"].endswith("comment: yes 0171")
    again = (workflow.OWNER_ID, "yes 0171", "2026-12-19T12:00:00Z")
    assert judged(tmp_path / "b", BOTH, stop, again)["state"] == "success"


def test_a_stop_after_an_edited_yes_isnt_answered_with_post_a_new_one(tmp_path, capsys):
    edited = (workflow.OWNER_ID, "yes 0163 0171", "2026-12-19T10:00:00Z", "2026-12-19T10:05:00Z")
    found = judged(tmp_path, edited, (workflow.OWNER_ID, "stop", "2026-12-19T11:00:00Z"))
    assert found["state"] == "failure" and "edited" not in found["description"], found
    assert "said stop in a later comment" in capsys.readouterr().out


def test_an_edited_yes_after_a_stop_is_told_it_was_edited(tmp_path, capsys):
    """The owner did say yes again after their stop, so "the owner said stop in a later comment" would be untrue."""
    stop = (workflow.OWNER_ID, "stop", "2026-12-19T11:00:00Z")
    again = (workflow.OWNER_ID, "yes 0163 0171", "2026-12-19T12:00:00Z", "2026-12-19T12:05:00Z")
    found = judged(tmp_path, BOTH, stop, again)
    assert found["state"] == "failure" and found["description"].startswith("your comment was edited"), found
    out = capsys.readouterr().out
    assert "edited or hidden" in out and "said stop" not in out, out


@pytest.mark.parametrize("missing", [("created_at",), ("updated_at",), ("created_at", "updated_at")])
def test_a_stop_whose_times_github_left_out_still_takes_the_yes_back(missing, tmp_path):
    """Nobody can tell whether it came before the yes: the stricter side, as for a yes without times."""
    asking = workflow.comment(workflow.AGENT_ID, f"0163: `{PAGE}`\n0171: `merge.py`", "2026-12-19T09:00:00Z")
    stop = workflow.comment(workflow.OWNER_ID, "stop", "2026-12-19T09:30:00Z")
    for key in missing:
        del stop[key]
    gh = workflow.GitHub(TWO, [asking, workflow.comment(*BOTH), stop])
    assert workflow.status(workflow.base(tmp_path), gh)["state"] == "failure"


def test_a_huge_paste_is_read_in_time():
    """The hook has ten seconds; a paste of blank lines or of cut image marks took longer."""
    asked = approvals.read("0002", decision("0002", '"yes"', CHANGED))
    assert asked is not None
    for paste in ("\n" * 100_000, "[image " * 20_000, "word " * 60_000):
        start = time.monotonic()
        assert not approvals.says_stop(paste, asked, approvals.needed(asked))
        assert time.monotonic() - start < 3


def test_editing_an_old_yes_never_brings_it_back(tmp_path):
    """GitHub lets every account with write access, the agent's too, edit the owner's comment, and the comment keeps
    its author. So a yes counts from when it was written: after a stop, only a new comment is a new yes."""
    edited = (workflow.OWNER_ID, "yes 0163 0171", "2026-12-19T10:00:00Z", "2026-12-19T12:00:00Z")
    stop = (workflow.OWNER_ID, "stop", "2026-12-19T11:00:00Z")
    assert judged(tmp_path / "a", edited, stop)["state"] == "failure"
    new = (workflow.OWNER_ID, "yes 0163 0171", "2026-12-19T12:30:00Z")
    assert judged(tmp_path / "b", edited, stop, new)["state"] == "success"


# --- what the lists hold --------------------------------------------------------------------------------------


def test_no_plain_yes_is_read_as_a_stop():
    """The lists of R078 and these never share a word, so a second yes never takes back the first."""
    assert not (approvals.HALT | approvals.REFUSE) & (approvals.GO | approvals.ADDS_NOTHING)
    from guard.tests.test_whole_reply import PLAIN

    asked = approvals.read("0002", decision("0002", '"yes"', CHANGED))
    assert asked is not None
    for reply in PLAIN:
        assert not approvals.says_stop(reply, asked, approvals.needed(asked)), reply


@pytest.mark.parametrize("typed", [typed_line, owner_line])
def test_a_stop_marked_as_pasted_still_takes_the_yes_back(typed, tmp_path, capsys):
    """R097's review: a pasted line gives no yes (plan 08 OQ13), but a pasted stop is still the owner's stop."""
    stop = typed("wait, don't merge")
    stop["message"] = {**stop["message"], "isPasted": True}
    (taken := tmp_path / "taken").mkdir()
    assert merge(taken, capsys, '"yes"', QUESTION, YES, WORKING, stop)[0] == "block"
    pasted_yes = typed("yes")
    pasted_yes["message"] = {**pasted_yes["message"], "isPasted": True}
    (given := tmp_path / "given").mkdir()
    assert merge(given, capsys, '"yes"', QUESTION, pasted_yes)[0] == "block"
