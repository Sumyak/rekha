"""R059, R061: the owner's comment on the pull request, read by the approvals workflow on the base branch's
code, through GitHub's API, and posted as the `rekha/approvals` commit status on the pull request's head."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from guard import approvals
from guard.tests.helpers import config_data, init_repo, stack_data, write_config

REPO = "example/shop"
PR = 7
OTHER_PR = 8
HEAD = "a" * 40
NEW_HEAD = "b" * 40
OWNER_ID = 1001
AGENT_ID = 2002
PROD = "backend/config/settings/production.py"


def decision(number: str, words: str, changed: str) -> str:
    return f"# {number} · A change\n- Date: 2026-12-15\n- The owner's words: {words}\n- What changed: {changed}\n"


CACHE = decision("0163", '"yes, set the cache to 60 s"', f"`{PROD}`: cache 60 s")
TOTALS = decision("0171", '"add the totals column"', "backend/modules/orders/migrations/0003_totals.py")
ASKING = (
    "Asking the owner for:\n"
    f"- 0163: change `{PROD}` (cache 60 s)\n"
    "- 0171: add backend/modules/orders/migrations/0003_totals.py"
)


def comment(author: int, body: str, created: str = "2026-12-15T10:00:00Z", updated: str = "") -> dict[str, Any]:
    return {
        "user": {"id": author, "login": f"user-{author}"},
        "body": body,
        "created_at": created,
        "updated_at": updated or created,
    }


class GitHub:
    """GitHub's API for one repository, as the approvals workflow reads it."""

    def __init__(self, decisions: dict[str, str], comments: list[dict[str, Any]], *, head: str = HEAD) -> None:
        self.decisions = decisions
        self.comments = {PR: comments, OTHER_PR: []}
        self.head = head
        self.down: set[str] = set()
        self.posted: list[tuple[str, dict[str, str]]] = []
        self.changed_files: int | None = None  # what the pull request says; None: as many as the API lists
        self.moves_to = ""  # the head a push moves the pull request to while the workflow reads it
        self.reads = 0
        self.also: list[dict[str, str]] = []  # other files the pull request changes

    def api(self, path: str) -> list[Any] | None:
        if any(part in path for part in self.down):
            return None
        if path == f"repos/{REPO}/pulls/{PR}/files?per_page=100":
            return [{"filename": f"docs/decisions/{name}", "status": "added"} for name in self.decisions] + self.also
        for number, found in self.comments.items():
            if path == f"repos/{REPO}/issues/{number}/comments?per_page=100":
                return found
        raise AssertionError(path)

    def get(self, path: str) -> dict[str, Any] | None:
        if any(part in path for part in self.down):
            return None
        if path == f"repos/{REPO}/pulls/{PR}":
            self.reads += 1
            head = self.moves_to if self.moves_to and self.reads > 1 else self.head
            count = len(self.decisions) + len(self.also) if self.changed_files is None else self.changed_files
            return {"number": PR, "head": {"sha": head}, "changed_files": count}
        for name, body in self.decisions.items():
            if path == f"repos/{REPO}/contents/docs/decisions/{name}?ref={self.head}":
                return {"encoding": "base64", "content": base64.b64encode(body.encode()).decode()}
        return None

    def post(self, path: str, body: dict[str, str]) -> bool:
        self.posted.append((path, body))
        return True


def base(tmp_path: Path, owner_id: object = OWNER_ID) -> Path:
    """The base branch's checkout the workflow runs in: its profile and the guard's settings."""
    pins = {
        "files": [".github/workflows/verify.yml"],
        "grant": "renovate-action-pins",
        "author": "renovate[bot]",
        "branch_prefix": "renovate/",
    }
    root = write_config(init_repo(tmp_path / "base"), config_data(level="high"), stack_data(action_pins=pins))
    identities: dict[str, Any] = {"owner_github_login": "orders-owner", "agent_github_login": "orders-agent"}
    if owner_id is not None:
        identities["owner_github_id"] = owner_id
    (root / ".rekha").mkdir(exist_ok=True)
    (root / ".rekha/profile.json").write_text(json.dumps({"schema_version": 1, "identities": identities}))
    return root


def status(root: Path, gh: GitHub, pr: int = PR) -> dict[str, str]:
    code = approvals.main(
        ["--pr", str(pr)], root=root, environ={"GITHUB_REPOSITORY": REPO}, api=gh.api, get=gh.get, post=gh.post
    )
    assert code == 0, gh.posted
    path, body = gh.posted[-1]
    assert path == f"repos/{REPO}/statuses/{gh.head}" and body["context"] == "rekha/approvals"
    return body


TWO = {"0163-cache.md": CACHE, "0171-totals.md": TOTALS}


def test_a_comment_counts_only_from_the_owners_numeric_id_on_the_base_branch(tmp_path):
    root = base(tmp_path)
    asked = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z")
    gh = GitHub(TWO, [asked, comment(OWNER_ID, "yes 0163 0171", "2026-12-15T10:00:00Z")])
    assert status(root, gh)["state"] == "success"
    # the same words from an account with the owner's login but another id
    gh = GitHub(TWO, [asked, comment(3003, "yes 0163 0171", "2026-12-15T10:00:00Z")])
    assert status(root, gh)["state"] == "failure"
    # a pull request that writes another owner id into its own profile changes nothing: only the base's is read
    pr_profile = {"identities": {"owner_github_id": AGENT_ID}}
    gh = GitHub(
        {**TWO, "0172-x.md": decision("0172", '"yes"', json.dumps(pr_profile))},
        [asked, comment(AGENT_ID, "yes 0163 0171 0172")],
    )
    assert status(root, gh)["state"] == "failure"


def test_the_agents_own_comment_never_counts(tmp_path):
    root = base(tmp_path)
    gh = GitHub(TWO, [comment(AGENT_ID, ASKING), comment(AGENT_ID, "yes 0163 0171", "2026-12-15T11:00:00Z")])
    body = status(root, gh)
    assert body["state"] == "failure" and "yes 0163 0171" in body["description"]


def test_the_owner_account_missing_from_the_profile_fails_closed(tmp_path):
    for owner_id in (None, "1001", True, 0):
        root = base(tmp_path / str(owner_id), owner_id)
        gh = GitHub(TWO, [comment(AGENT_ID, ASKING), comment(OWNER_ID, "yes 0163 0171", "2026-12-15T11:00:00Z")])
        body = status(root, gh)
        assert body["state"] == "failure" and "owner_github_id" in body["description"], owner_id


def test_one_comment_may_approve_several_named_decisions(tmp_path):
    root = base(tmp_path)
    asked = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z")
    gh = GitHub(TWO, [asked, comment(OWNER_ID, "Yes: 0163, 0171", "2026-12-15T10:00:00Z")])
    body = status(root, gh)
    assert body["state"] == "success" and body["description"] == "the owner approved 0163 0171"
    gh = GitHub(TWO, [asked, comment(OWNER_ID, "yes 0163", "2026-12-15T10:00:00Z")])
    body = status(root, gh)
    assert body["state"] == "failure" and body["description"].endswith("yes 0171")
    gh = GitHub(TWO, [asked, comment(OWNER_ID, "no, not 0163 or 0171", "2026-12-15T10:00:00Z")])
    assert status(root, gh)["state"] == "failure"
    gh = GitHub(TWO, [asked, comment(OWNER_ID, "yes 01630", "2026-12-15T10:00:00Z")])
    assert status(root, gh)["state"] == "failure"
    # the contract is `yes` and each number (plan 00): the owner's words in passing approve nothing
    quoted = comment(OWNER_ID, "yes, set the cache to 60 s; and add the totals column", "2026-12-15T10:00:00Z")
    assert status(root, GitHub(TWO, [asked, quoted]))["state"] == "failure"
    short = {"0163-cache.md": decision("0163", '"yes"', f"`{PROD}`: cache 60 s")}
    chatty = comment(OWNER_ID, "oh yes, I will look at this tonight", "2026-12-15T10:00:00Z")
    assert status(root, GitHub(short, [asked, chatty]))["state"] == "failure"
    late = comment(OWNER_ID, "I think yes 0163", "2026-12-15T10:00:00Z")  # must start with yes
    assert status(root, GitHub(short, [asked, late]))["state"] == "failure"


EDITED = "your comment was edited, so it doesn't count: post a new one: yes"
ASKED = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z")
TEN, LATER = "2026-12-15T10:00:00Z", "2026-12-15T10:05:00Z"


def test_an_edited_comment_gives_no_yes(tmp_path, capsys):
    """R082 (was: it counted as its current text): GitHub lets every account with write access, the agent's too,
    edit the owner's comment, and the comment keeps the owner as its author."""
    root = base(tmp_path)
    edited = comment(OWNER_ID, "yes 0163 0171", TEN, LATER)  # it may have said "looks nice" before
    body = status(root, GitHub(TWO, [ASKED, edited]))
    assert body["state"] == "failure" and body["description"] == f"{EDITED} 0163 0171"
    out = capsys.readouterr().out
    assert "0163: " in out and "edited" in out and "more than a plain yes" not in out and "said stop" not in out, out
    # the fix the owner is given works
    new = comment(OWNER_ID, "yes 0163 0171", "2026-12-15T11:00:00Z")
    assert status(root, GitHub(TWO, [ASKED, edited, new]))["state"] == "success"
    # one edited comment doesn't touch a yes that stands in another
    body = status(
        root, GitHub(TWO, [ASKED, comment(OWNER_ID, "yes 0163", TEN), comment(OWNER_ID, "yes 0171", TEN, LATER)])
    )
    assert body["state"] == "failure" and body["description"] == f"{EDITED} 0171"


def test_an_edited_comment_that_says_no_yes_is_told_as_before(tmp_path):
    root = base(tmp_path)
    edited = comment(OWNER_ID, "no, wait", TEN, LATER)
    body = status(root, GitHub(TWO, [ASKED, edited]))
    assert body["state"] == "failure" and "edited" not in body["description"]
    # somebody else's edited comment is nobody's yes
    body = status(root, GitHub(TWO, [ASKED, comment(AGENT_ID, "yes 0163 0171", TEN, LATER)]))
    assert body["state"] == "failure" and "edited" not in body["description"]


def test_a_comment_hidden_on_github_gives_no_yes_and_says_why(tmp_path):
    """Hiding a comment moves its updated_at as an edit does (measured, R082), so the owner isn't told only that
    they edited it."""
    hidden = {**comment(OWNER_ID, "yes 0163 0171", TEN, LATER), "minimized": {"reason": "outdated"}}
    body = status(base(tmp_path), GitHub(TWO, [ASKED, hidden]))
    assert body["state"] == "failure"
    assert (
        body["description"] == "your comment was hidden or edited, so it doesn't count: post a new one: yes 0163 0171"
    )


def test_a_hidden_comment_gives_no_yes_even_where_its_times_say_nothing(tmp_path):
    hidden = {**comment(OWNER_ID, "yes 0163 0171", TEN), "minimized": {"reason": "outdated"}}
    assert status(base(tmp_path), GitHub(TWO, [ASKED, hidden]))["state"] == "failure"
    shown = {**comment(OWNER_ID, "yes 0163 0171", TEN), "minimized": None}
    assert status(base(tmp_path / "shown"), GitHub(TWO, [ASKED, shown]))["state"] == "success"


@pytest.mark.parametrize("missing", ["created_at", "updated_at"])
def test_a_comment_whose_times_github_left_out_gives_no_yes(missing, tmp_path):
    yes = comment(OWNER_ID, "yes 0163 0171", TEN)
    del yes[missing]
    assert status(base(tmp_path), GitHub(TWO, [ASKED, yes]))["state"] == "failure"


def test_an_edited_question_asks_nothing(tmp_path, capsys):
    """R082: an edit just before the yes would carry it to names the owner never saw."""
    root = base(tmp_path)
    question = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z", "2026-12-15T09:59:59Z")
    yes = comment(OWNER_ID, "yes 0163 0171", TEN)
    assert status(root, GitHub(TWO, [question, yes]))["state"] == "failure"
    out = capsys.readouterr().out
    assert "no comment before it named" in out and "new comment" in out and "edited" in out, out
    # a yes that names everything itself needs no question
    full = comment(OWNER_ID, f"yes 0163 {PROD}", TEN)
    assert status(root, GitHub({"0163-cache.md": CACHE}, [question, full]))["state"] == "success"


def test_a_deleted_comment_withdraws_the_yes(tmp_path):
    root = base(tmp_path)
    asked = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z")
    gh = GitHub(TWO, [asked, comment(OWNER_ID, "yes 0163 0171", "2026-12-15T10:00:00Z")])
    assert status(root, gh)["state"] == "success"
    gh.comments[PR] = [asked]  # GitHub lists a deleted comment no more
    assert status(root, gh)["state"] == "failure"


def test_a_comment_on_another_pr_does_not_count(tmp_path):
    root = base(tmp_path)
    gh = GitHub(TWO, [comment(AGENT_ID, ASKING)])
    gh.comments[OTHER_PR] = [comment(OWNER_ID, "yes 0163 0171", "2026-12-15T10:00:00Z")]
    assert status(root, gh)["state"] == "failure"


def test_a_new_head_commit_is_judged_again(tmp_path):
    root = base(tmp_path)
    asked = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z")
    yes = comment(OWNER_ID, "yes 0163 0171", "2026-12-15T10:00:00Z")
    gh = GitHub(TWO, [asked, yes])
    assert status(root, gh)["state"] == "success"
    gh.head = NEW_HEAD  # the agent pushed again: the status is posted on the new head, judged afresh
    gh.decisions = {**TWO, "0180-more.md": decision("0180", '"yes, more"', "docs/legal/terms.md")}
    body = status(root, gh)
    assert body["state"] == "failure" and body["description"].endswith("yes 0180")
    assert [path for path, _ in gh.posted] == [f"repos/{REPO}/statuses/{HEAD}", f"repos/{REPO}/statuses/{NEW_HEAD}"]


def test_a_decision_whose_what_changed_grew_after_the_comment_loses_it(tmp_path):
    root = base(tmp_path)
    asked = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z")
    yes = comment(OWNER_ID, "yes 0163 0171", "2026-12-15T10:00:00Z")
    grown = {**TWO, "0163-cache.md": decision("0163", '"yes, set the cache to 60 s"', f"`{PROD}` and docs/rules.md")}
    assert status(root, GitHub(grown, [asked, yes]))["state"] == "failure"
    # the agent editing its question after the owner's yes doesn't carry the yes over
    re_asked = comment(AGENT_ID, ASKING + " and docs/rules.md for 0163", "2026-12-15T09:00:00Z", "2026-12-15T11:00:00Z")
    assert status(root, GitHub(grown, [re_asked, yes]))["state"] == "failure"
    # nor does a new yes after the edit (R082; it did before): only an unedited question asks
    again = comment(OWNER_ID, "yes 0163 0171", "2026-12-15T13:00:00Z")
    assert status(root, GitHub(grown, [re_asked, yes, again]))["state"] == "failure"
    # asked again in a new comment, and the owner says yes again
    new = comment(AGENT_ID, ASKING + " and docs/rules.md for 0163", "2026-12-15T12:00:00Z")
    assert status(root, GitHub(grown, [re_asked, yes, new, again]))["state"] == "success"


@pytest.mark.parametrize("down", ["pulls/7/files", "issues/7/comments", "contents/", f"pulls/{PR}"])
def test_a_failing_or_unverifiable_api_answer_is_not_approved(down, tmp_path):
    root = base(tmp_path)
    gh = GitHub(TWO, [comment(AGENT_ID, ASKING), comment(OWNER_ID, "yes 0163 0171", "2026-12-15T10:00:00Z")])
    gh.down.add(down)
    if down == f"pulls/{PR}":
        assert (
            approvals.main(
                ["--pr", str(PR)],
                root=root,
                environ={"GITHUB_REPOSITORY": REPO},
                api=gh.api,
                get=lambda p: None,
                post=gh.post,
            )
            == 1
        )
        assert gh.posted == []  # no head to post on: no success anywhere
        return
    body = status(root, gh)
    assert body["state"] == "failure" and "not approved" in body["description"]


def test_nothing_to_approve_when_no_decision_quotes_the_owner(tmp_path):
    root = base(tmp_path)
    assert status(root, GitHub({}, []))["description"] == "nothing to approve"
    no_words = "# 0190 · Draft\n- The owner's words: \n- What changed: README.md\n"  # a grant nowhere
    body = status(root, GitHub({"0190-draft.md": no_words}, []))
    assert body == {"state": "success", "context": "rekha/approvals", "description": "nothing to approve"}


def test_a_new_decision_that_names_a_standing_grant_is_asked_for_like_any_other(tmp_path):
    """Changed in the G review (was: "a bot's standing grant is not asked again"). A bot's pull request
    cites the standing decision already on main and adds none. A pull request that adds a decision naming a
    standing grant is giving a new standing yes, or hiding an ask-first file behind one: the owner's."""
    root = base(tmp_path)
    standing = decision("0002", '"keep the action pins current"', "renovate-action-pins: Renovate's pin moves")
    gh = GitHub({"0002-renovate-action-pins.md": standing}, [])
    assert status(root, gh)["description"] == "waiting for the owner's comment: yes 0002"
    hidden = decision("0191", '"yes"', f"renovate-action-pins, and `{PROD}`")
    gh = GitHub({"0191-pins.md": hidden}, [comment(AGENT_ID, f"0191 changes `{PROD}` and renovate-action-pins")])
    assert status(root, gh)["state"] == "failure"
    gh.comments[PR].append(comment(OWNER_ID, "yes 0191", "2026-12-15T11:00:00Z"))
    assert status(root, gh)["state"] == "success"


def test_a_decision_with_empty_quoted_words_is_asked_for(tmp_path):
    """`- The owner's words: ""` is a grant for the wrappers and for CI's R052 check (it has text), so it is
    one here too."""
    root = base(tmp_path)
    for words in ('""', "''", '" "', "“”"):
        empty = {"0192-empty.md": decision("0192", words, f"`{PROD}`")}
        body = status(root, GitHub(empty, [comment(AGENT_ID, f"0192: `{PROD}`")]))
        assert body["description"] == "waiting for the owner's comment: yes 0192", words
    assert approvals.read("0192", decision("0192", '""', "x.py")) == approvals.Asked("0192", "", " x.py")
    assert approvals.read("0192", "# 0192\n- What changed: x.py\n") is None


def test_files_the_api_did_not_list_or_a_head_that_moved_are_not_approved(tmp_path):
    """GitHub lists at most 3,000 of a pull request's files, and always the newest head's: a decision the
    list leaves out, or one read at another commit, would go unasked."""
    root = base(tmp_path)
    gh = GitHub({}, [])
    gh.changed_files = 3200
    body = status(root, gh)
    assert body["state"] == "failure" and "not approved" in body["description"]
    asked = comment(AGENT_ID, ASKING, "2026-12-15T09:00:00Z")
    gh = GitHub(TWO, [asked, comment(OWNER_ID, "yes 0163 0171", "2026-12-15T10:00:00Z")])
    gh.moves_to = NEW_HEAD
    body = status(root, gh)
    assert body["state"] == "failure" and "moved" in body["description"]
    assert gh.posted[-1][0] == f"repos/{REPO}/statuses/{HEAD}"  # never a success on a commit it didn't read
