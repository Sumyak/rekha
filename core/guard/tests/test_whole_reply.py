"""R078: the decision quotes the owner's whole reply, and only a plain yes counts. Before this, the words were
looked for inside the owner's message: "yes to the page, but do not merge", quoted as "yes", let the merge run,
and so did "I never said yes"."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from guard import approvals, transcript
from guard.tests import test_approvals as workflow
from guard.tests.helpers import agent_line, owner_line, print_mode_line, typed_line, write_transcript
from guard.tests.test_spoken_approvals import decision, record, repo, run

PAGE = "frontend/src/app/nav.ts"
CHANGED = f"a staff page (`{PAGE}`), and `merge.py` once the checks pass"
QUESTION = agent_line(
    "May I add the staff page, and merge it once the checks pass?\n\n"
    f"For the record: {CHANGED}.\n\nWaiting for your answer: yes to both?"
)
MERGE = "python3 tools/guard/wrappers/merge.py 12 --decision 0002"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "WAIT_S", 0.0)


def merge(tmp_path: Path, capsys: pytest.CaptureFixture[str], words: str, *said: dict[str, Any]) -> tuple[str, str]:
    """The hook's answer to the merge command, under a decision whose words line is `words`."""
    root = repo(tmp_path)
    record(root, "0002-page.md", decision("0002", words, CHANGED))
    return run(root, capsys, "Bash", said=list(said), command=MERGE)


# --- what owners really type ----------------------------------------------------------------------------------

PLAIN = [
    "yes",
    "Yes.",
    "YES!!",
    "y",
    "yep",
    "ok",
    "sure",
    "do it",
    "yes to both",
    "Yes please",
    "yes, both of them",
    "ok go ahead",
    "okay, go ahead with both, thanks!",
    "go for it 👍",
    "go on then",
    "please do",
    "yes, all three",
    "yes to all 3 of them",
    "yes to everything",
    "Yes, go ahead and do it. Thank you",
    "yes, you can",
    "ok, you may go ahead",
    "Yes, I agree",
    "sounds good, go ahead",
    "that's fine, yes",
    "I approve",
    "approved",
    "haan",
    "haan ji",
    "haan kar do",
    "theek hai, kar do",
    "**yes**",
    "`yes`",
    '"yes"',
    'yes to "both"',
    "‘yes’ — go ahead",
    "yes\n\ngo ahead",
    "- yes\n- yes",
    "  yes,\tto both \n",
    "yes 0002",
    # review of R078: how busy people write it
    "yess do it",
    "yea go for it",
    "kk",
    "okie",
    "alright, go ahead",
    "sure thing",
    "of course",
    "sounds good",
    "looks good to me, thanks",
    "LGTM",
    "agree",
    "yes, confirmed",
    "fine by me",
    "ok with me",
    "i am ok with both",
    "im fine with that",
    "thats fine, go ahead",
    "you can go ahead",
    "yes plz",
    "ok thx",
    "yes thank u",
    "cool, go ahead",
    "yes sir",
    "yes, continue",
    "yes carry on",
    "yes do it now",
    "ok go ahead…",
    "yes 👍🏽",
    "👍👍 yes",
    "ok 🙏",
    "yes ✅",
    "bilkul",
    "haan bhai kar do",
    "han ji kar dijiye",
    "theek hai",
    "thik h, kar lo",
    "haan theek",
]
NOT_PLAIN = [
    "yes to the page, but do not merge",
    "I never said yes",
    "what does this do?",
    "no",
    "nope",
    "not yet",
    "yes?",
    "yes, but wait for the tests",
    "yes to the page",  # no limiting word in it at all: only the page
    "yes to the first one",
    "yes to 1",
    "1 yes, 2 no",
    "yes except the merge",
    "yes, just the page",
    "only the page, yes",
    "yes, later",
    "yes for now",
    "yes, tomorrow",
    "yes, hold off on the merge",
    "yes, once I have looked at it",
    "yes if the tests pass",
    "yes unless it is slow",
    "yes partly",
    "don't do it",
    "don’t go ahead",
    "ok, I do it",  # they will
    "do you do that",
    "do i approve it",
    "y both",  # "why both"
    "y do that",
    "sure you can do it",
    "is it ok",
    "ok what is merge.py",
    "sure, but why both",
    "yes\n\nactually no",
    "yes to both\n\n> May I merge it?\n\nnot that one",
    "~~yes~~",
    "yes 👎",
    "yes [Image #1]",
    "yes 0003",  # another decision's number
    "haan lekin merge mat karo",
    "haan, merge baad mein",
    "mat karo",
    "thanks",
    "both",
    "👍",
    "",
    # review of R078: made only of words that were on the lists, and still not a yes to everything
    "yes to this, that's all",
    "yes, do this. thats it",
    "ok do it with me",  # only while they watch
    "ok me do it",
    "that's ok, thanks",  # how people decline
    "theek kar do",  # "put it right"
    "sab theek karo",
    "karo theek",
    "that looks good",  # the page they were shown, maybe
    "i'm ok, thanks",
    "you can",
    "yes 0002 -0003",
    "k do it later",
    "do it now and then ask",
    "yes 👎🏽",
    "please confirm",
    "yes to the",  # sent too early
    "yes, and",
    "ok for…",
    "ok, on it",  # they will
    "ok cool it",
    "yes, merge it",  # the page was asked about too
    "yes to the page and the merge",  # true, and the guard can't know it: the question says what to type
    "1 yes 2 yes",  # nor how many things there were
]


@pytest.mark.parametrize("reply", PLAIN)
def test_a_plain_yes_works_the_first_time(reply, tmp_path, capsys):
    """Quoted whole, on one line, as the refusal shows it."""
    line = f'"{" ".join(reply.split())}"'
    assert merge(tmp_path, capsys, line, QUESTION, typed_line(reply)) == ("allow", "")


@pytest.mark.parametrize("reply", NOT_PLAIN)
def test_anything_else_is_asked_about_again_however_it_is_quoted(reply, tmp_path, capsys):
    for n, quoted in enumerate((f'"{" ".join(reply.split())}"', '"yes"', '"ok"', '"do it"', '"yes to both"')):
        root = tmp_path / str(n)
        root.mkdir()
        answer, err = merge(root, capsys, quoted, QUESTION, typed_line(reply))
        assert answer == "block", (reply, quoted)
        if reply and quoted != '""':
            assert "isn't a plain yes" in err and "make decision-ask ID=0002" in err, (quoted, err)
            assert "exactly what they agreed to" in err and "delete the draft" in err, err


# --- the whole reply, and nothing but it ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "quoted"),
    [
        ("yes please", "yes"),
        ("yes to both", "both"),
        ("yes\n\ngo ahead", "go ahead"),
        ("yes", "yes to both"),
        ("yes", "Yes"),
        ('"yes"', "yes"),
        ('yes to "both"', "yes to both"),
    ],
)
def test_a_part_of_a_plain_yes_is_refused_with_the_line_to_write(reply, quoted, tmp_path, capsys):
    """The refusal gives the line as it must be, so it is put right in one go, with no new question."""
    answer, err = merge(tmp_path, capsys, f'"{quoted}"', QUESTION, typed_line(reply))
    line = f'- The owner\'s words: "{" ".join(reply.split())}"'
    assert answer == "block" and f"`{line}`" in err and "ask again" not in err, err
    root = tmp_path / "repo"
    text = (root / "docs/decisions/0002-page.md").read_text()
    record(root, "0002-page.md", text.replace(f'- The owner\'s words: "{quoted}"', line))
    assert run(root, capsys, "Bash", said=[QUESTION, typed_line(reply)], command=MERGE) == ("allow", "")


def test_what_was_asked_may_still_follow_a_whole_reply(tmp_path, capsys):
    words = '"yes to both" (asked: "yes to both?")'
    assert merge(tmp_path, capsys, words, QUESTION, typed_line("yes to both"))[0] == "allow"
    words = '"yes" (asked: "yes to both?")'
    said = (QUESTION, typed_line("yes to the page, but do not merge"))
    assert merge(tmp_path / "b", capsys, words, *said)[0] == "block"


def test_after_a_yes_to_part_the_rest_goes_and_a_plain_yes_to_what_is_left_counts(tmp_path, capsys):
    root = repo(tmp_path)
    said = [QUESTION, typed_line("yes to the page, but do not merge")]
    said += [agent_line(f"Then only the page.\n\nFor the record: a staff page (`{PAGE}`)."), typed_line("yes")]
    accept = f"python3 tools/guard/wrappers/accept_edit.py {PAGE} --decision 0002"
    record(root, "0002-page.md", decision("0002", '"yes"', f"a staff page (`{PAGE}`)"))
    assert run(root, capsys, "Bash", said=said, command=accept) == ("allow", "")
    record(root, "0002-page.md", decision("0002", '"yes"', CHANGED))  # the merge put back: that was not agreed to
    assert run(root, capsys, "Bash", said=said, command=MERGE)[0] == "block"


def test_the_refusal_never_repeats_what_isnt_a_plain_yes(tmp_path, capsys):
    """The owner may have pasted anything into that message."""
    said = (QUESTION, typed_line("yes, and the password is hunter2"))
    answer, err = merge(tmp_path, capsys, '"yes"', *said)
    assert answer == "block" and "hunter2" not in err


def test_a_reply_may_name_what_was_asked_only_when_it_names_all_of_it(tmp_path, capsys):
    for n, (reply, answer) in enumerate(
        (
            (f"yes to `{PAGE}` and merge.py", "allow"),
            (f"yes to {PAGE}", "block"),
            ("yes to merge.py", "block"),
            (f"yes to {PAGE}, not merge.py", "block"),
        )
    ):
        root = tmp_path / str(n)
        root.mkdir()
        assert merge(root, capsys, f'"{reply}"', QUESTION, typed_line(reply))[0] == answer, reply


def test_a_decision_cant_make_a_limit_read_as_a_name():
    """The names are the agent's own text: backticks around the owner's limit don't turn it into one."""
    for limit in ("but not merge.py", "not", "not.", "but", "no/never mind"):
        asked = approvals.read("0002", decision("0002", '"x"', f"x.py, merge.py, `{limit}`"))
        assert asked is not None
        assert not approvals.plain_yes(f"yes 0002 for x.py and merge.py {limit}", asked, approvals.needed(asked))


# --- what Claude Code adds to a message -----------------------------------------------------------------------


def blocks(*items: dict[str, Any]) -> dict[str, Any]:
    line = owner_line("x")
    line["message"] = {"role": "user", "content": list(items)}
    return line


def text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}


def test_the_editors_own_note_isnt_part_of_the_reply(tmp_path, capsys):
    """In the editor's panel a message starts with a block of its own when a file is open or text is selected
    (measured on 2.1.3xx): the owner typed only what follows."""
    for n, note in enumerate(("ide_opened_file", "ide_selection")):
        root = tmp_path / str(n)
        root.mkdir()
        said = blocks(text(f"<{note}>The user has app/nav.ts, but not merge.py, open.</{note}>"), text("yes"))
        assert merge(root, capsys, '"yes"', QUESTION, said) == ("allow", ""), note


@pytest.mark.parametrize("reply", ["yes to this", "ok, do that", "yes to the above"])
def test_a_yes_that_points_at_what_is_selected_isnt_a_plain_one(reply, tmp_path, capsys):
    """Review of R078: the owner marks one line in the editor and types "yes to this". The note was dropped, and
    with it the limit."""
    open_file = text("<ide_opened_file>The user has plan.md open.</ide_opened_file>")
    selected = text("<ide_selection>The user selected 1. The staff page</ide_selection>")
    answer, err = merge(tmp_path, capsys, f'"{reply}"', QUESTION, blocks(open_file, selected, text(reply)))
    assert answer == "block" and "isn't a plain yes" in err and "staff page" not in err, err
    for n, items in enumerate(((selected, text("yes to both")), (open_file, text(reply)))):
        root = tmp_path / str(n)
        root.mkdir()
        assert merge(root, capsys, f'"{items[1]["text"]}"', QUESTION, blocks(*items)) == ("allow", "")


@pytest.mark.parametrize(
    "items",
    [
        [text("<ide_selection>x</ide_selection> but not the merge"), text("yes")],
        [text("<ide_selection>x</ide_selection> not the merge <ide_selection>x</ide_selection>"), text("yes")],
        [text("yes"), text("<ide_selection>but not the merge</ide_selection>")],  # the editor's comes first
        [text("<note>not the merge</note>"), text("yes")],
        [text("yes"), text("but not the merge")],
        [{"type": "image", "source": {}}, text("yes")],  # it may say anything, and the decision can't show it
        [{"type": "document", "source": {}}, text("yes")],
    ],
)
def test_everything_else_in_the_message_is(items, tmp_path, capsys):
    answer, err = merge(tmp_path, capsys, '"yes"', QUESTION, blocks(*items))
    assert answer == "block" and "isn't a plain yes" in err, err


def test_a_message_of_only_the_editors_note_stays_what_it_is(tmp_path):
    note = "<ide_selection>yes</ide_selection>"
    where = write_transcript(tmp_path / "s1.jsonl", blocks(text(note)))
    assert transcript.owner_typed(where, "s1") == [transcript.Said("owner", note)]


# --- claude -p ------------------------------------------------------------------------------------------------


def test_through_claude_p_the_same_mismatch_is_named(tmp_path, capsys):
    for n, (reply, words, part) in enumerate(
        (
            ("yes please", '"yes"', '`- The owner\'s words: "yes please"`'),
            ("yes to the page, but do not merge", '"yes"', "isn't a plain yes"),
        )
    ):
        root = tmp_path / str(n)
        root.mkdir()
        answer, err = merge(root, capsys, words, print_mode_line("build it"), QUESTION, print_mode_line(reply))
        assert answer == "block" and "started with claude -p" in err and part in err, err
        assert "isn't the cause" not in err


# --- a comment on the pull request ----------------------------------------------------------------------------

TWO = {"0163-page.md": decision("0163", '"yes"', f"`{PAGE}`"), "0171-merge.md": decision("0171", '"yes"', "`merge.py`")}
ASKING = workflow.comment(workflow.AGENT_ID, f"0163: `{PAGE}`\n0171: `merge.py`", "2026-12-19T09:00:00Z")


def judged(tmp_path: Path, body: str) -> dict[str, str]:
    yes = workflow.comment(workflow.OWNER_ID, body, "2026-12-19T10:00:00Z")
    return workflow.status(workflow.base(tmp_path), workflow.GitHub(TWO, [ASKING, yes]))


@pytest.mark.parametrize(
    "body",
    [
        "yes 0163 0171",
        "Yes: 0163, 0171",
        "yes 0163 and 0171, thanks!",
        "yes to both, 0163 and 0171",
        "yes 0163\r\nyes 0171",
        "yes, go ahead with #0163 and #0171 👍",
    ],
)
def test_a_comment_that_is_a_plain_yes_with_the_numbers_counts(body, tmp_path):
    assert judged(tmp_path, body)["state"] == "success"


@pytest.mark.parametrize(
    "body",
    [
        "yes 0163, but not the merge 0171",
        "yes 0163 0171 but do not merge yet",
        "yes 0163, not 0171",
        "yes 0163 -0171",
        "yes 0163 ~~0171~~",
        "yes 0163 0171?",
        "yes 0163 0171 once the tests pass",
        "yes 0163 0171 <!-- not the merge -->",
        "yes 0163 0171\n\n> may I merge it?\n\nno",
    ],
)
def test_a_comment_with_a_limit_approves_nothing_and_the_log_says_why(body, tmp_path, capsys):
    found = judged(tmp_path, body)
    assert found["state"] == "failure" and found["description"] == "waiting for the owner's comment: yes 0163 0171"
    out = capsys.readouterr().out
    assert "0163: the owner's comment says more than a plain yes" in out and "nothing but `yes 0163`" in out, out


def test_a_comment_may_name_the_files_itself_when_it_names_all_of_them():
    asked = approvals.read("0002", decision("0002", '"yes"', f"`{PAGE}`, `.github/CODEOWNERS` and merge.py"))
    for body, counts in (
        (f"yes 0002 for `{PAGE}`, .github/CODEOWNERS and merge.py", True),
        (f"yes 0002 for `{PAGE}`", False),
        (f"yes 0002 for `{PAGE}` and .github/CODEOWNERS, not merge.py", False),
    ):
        question = approvals.Comment(2002, f"0002: {CHANGED}, .github/CODEOWNERS", "2026-12-19T09", "2026-12-19T09")
        yes = approvals.Comment(1001, body, "2026-12-19T10", "2026-12-19T10")
        found = approvals.source(asked, approvals.Comments((question, yes), 1001))
        assert found == ("comment" if counts else None), body


# --- what the lists hold --------------------------------------------------------------------------------------


def test_no_word_on_the_lists_limits_anything():
    """A new word is added by thinking of the limits it could be part of, not by taste."""
    limits = (
        "no not never none dont don't but except only just wait later yet now tomorrow until unless if when once after "
        "before partly some one two three first second other instead maybe hold stop off without what why how is "
        "i you me that's thats nahi mat lekin baad sirf"
    )
    assert not set(limits.split()) & (approvals.GO | approvals.ADDS_NOTHING)


def test_the_reply_the_question_offers_is_a_plain_yes(tmp_path, capsys):
    """The owner is told what to type, so an honest yes isn't asked about twice (make decision-ask prints it)."""
    root = repo(tmp_path)
    record(root, "0002-page.md", decision("0002", "", CHANGED))
    assert approvals.main(["--ask", "0002"], root=root, environ={}) == 0
    out = capsys.readouterr().out
    assert f"\n{approvals.REPLY}\n" in out
    record_line = next(line for line in out.splitlines() if line.startswith("For the record: "))
    offered = approvals.REPLY.split('"')[1]
    question = agent_line(f"May I?\n\n{record_line}\n{approvals.REPLY}\n\nWaiting for your answer: may I do both?")
    record(root, "0002-page.md", decision("0002", f'"{offered}"', CHANGED))
    for reply, answer in ((offered, "allow"), (f"{offered}, but not the merge", "block")):
        assert run(root, capsys, "Bash", said=[question, typed_line(reply)], command=MERGE)[0] == answer, reply
