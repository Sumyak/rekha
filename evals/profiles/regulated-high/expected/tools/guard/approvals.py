#!/usr/bin/env python3
"""One function answers "did the owner say yes to this decision?": source(decision, where) (R056, R059).

    python3 -I tools/guard/approvals.py --pr N     (the approvals workflow, on the base branch's code)
    make decision-ask ID=NNNN                      (--ask: the line the question to the owner needs)

Two places count, and v0.1's tracker comments will be a third behind the same function:

- **chat** (R056, R078, where = Chat): the hook asks it with the session's transcript. The decision's
  `- The owner's words:` text is the whole of a message the owner typed in this session
  (transcript.owner_typed: never a tool's output, a file, a subagent's report, a scheduled or
  cross-session message, nor another session's words), compared after collapsing spaces and
  straightening quotes, and that message is a plain yes (plain_yes()). It is the owner's next message after the
  agent's turn that names
  what is asked: the operation the hook is letting through and every name on the decision's
  `- What changed:` item (a path, a file, a package, anything in backticks). So a yes to an earlier
  or a different question doesn't count, and a decision whose `- What changed:` grew after the yes
  loses it: nothing is stored, the texts are compared each time. A transcript that lags is read again
  for up to WAIT_S seconds; one that can't be read fails closed. A refusal says which names the question
  left out. A yes is taken back (R079, _taken_back()) by a later message of the owner's that says stop
  (says_stop()), one typed while the agent was working included; by an answer that is no plain yes to a newer
  question naming everything; and by Esc, until the owner says something.
- **a comment on the pull request** (R059, where = Comments): CI asks it with the pull request's comments,
  read afresh through GitHub's API on every run (a deleted one is gone, and its yes with it). An edited
  comment gives no yes (R082, Comment.edited): GitHub lets any account with write access edit another's
  comment, and the author stays the same, so the owner posts a new one. It counts when its author's
  numeric id is the owner's (`identities.owner_github_id` in the base branch's profile, never the pull
  request's copy), and it starts with `yes`, names the decision's id (`yes 0163 0171`: one comment may approve
  several) and is a plain yes. The owner's words in passing approve nothing: the number is what ties a comment
  to a decision. Like chat, it is bound to what was asked: every name on the decision's `- What changed:` is
  in that comment or in an earlier one that names the decision and was never edited. A later comment of the
  owner's that says stop, an edited one too, takes it back, for the decisions it names or else for all (R079).
  A failing API, or an owner id that isn't there, is not approved.

Two spellings are read as one (2026-12-19, try 4). A wrapper's exact path from the repo's top
(`tools/guard/wrappers/merge.py`) in a question names the `merge.py` a decision lists; the call itself (a
path, a value given to a wrapper) is always compared as it is, so a file that happens to be called merge.py is
never covered that way (in CI, a file of that name the pull request changes). And the words line may say what
was asked after the quoted words, in exactly this form: `"yes to both" (asked: "…")`. With anything else after
the quote the whole line is the words, so it matches nothing the owner typed.

`--ask NNNN` (make decision-ask) prints, before the owner is asked, the line that names everything the
decision names: its `- What changed:` text, checked with the same needed() the hook uses; and under it what the
owner can type (REPLY). It only reads, and it grants nothing: the yes still has to be typed, after a message that
holds the line.

The approvals workflow (approvals.yml, on `issue_comment` and `pull_request_target`, so GitHub runs it
from the default branch) runs main(): it reads the decisions the pull request adds through the API, as
data, and posts the commit status `rekha/approvals` on the pull request's head. At High that status is
required (R061; protect.py), so a decision that grants an ask-first action needs the owner's comment.
In v0 every decision a pull request adds or changes counts as one: a decision is how an ask-first action
gets its yes. That includes a decision that names a bot's standing grant (stack.toml): a bot's pull
request cites the standing decision already on main and adds none, so a pull request that adds one is
giving a new standing yes. A pull request whose files GitHub didn't list in full, or whose head moved
while it was read, is not approved. Standard library only.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

if __name__ == "__main__" and not __package__:
    # Run as a file (`python3 -I`): load `guard` from this very folder, by location, as ci.py does.
    import importlib.util

    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    _SPEC = importlib.util.spec_from_file_location(
        "guard", _HERE / "__init__.py", submodule_search_locations=[str(_HERE)]
    )
    if _SPEC is None or _SPEC.loader is None:
        raise SystemExit("approvals.py can't load the guard package next to it. Fix: re-render the repo.")
    _GUARD = importlib.util.module_from_spec(_SPEC)
    sys.modules["guard"] = _GUARD
    _SPEC.loader.exec_module(_GUARD)

from guard import transcript  # noqa: E402
from guard.decisions import (  # noqa: E402
    DECISION_FILE,
    DECISION_ID,
    DECISIONS,
    MAX_BYTES,
    local_files,
    names,
    what_changed,
)
from guard.github import Api, Get, Post, field, gh_api, gh_get, gh_post, text  # noqa: E402

WAIT_S = 2.0  # how long a lagging transcript is read again for
POLL_S = 0.2
STATUS = "rekha/approvals"
PROFILE = ".rekha/profile.json"
MAX_DESCRIPTION = 140  # GitHub's limit for a commit status's description
WORDS = re.compile(r"^- The owner's words:[ \t]*(.*\S)[ \t]*$", re.MULTILINE)
QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"'})
PAIRS = {'"': '"', "'": "'", "“": "”", "‘": "’"}
# A name on `- What changed:`: anything in backticks, or a word with a path's or a package's marks in it
# (`/`, `.`, `_`, `@`, `-`), such as tools/x.py, merge.py, orders-lib or @orders/widgets.
NAME = re.compile(r"`([^`\n]+)`|(?<![\w@./-])([\w@][\w@./-]*?[\w])(?![\w@/-]|\.\w)")
YES = re.compile(r"\s*yes\b", re.IGNORECASE)
# The guard's own wrappers: the only files a question may name by their path where the decision has the name.
WRAPPER_FOLDER = "tools/guard/wrappers"
WRAPPERS = frozenset(
    f"{name}.py"
    for name in (
        "accept_edit",
        "add_dep",
        "agent_session",
        "merge",
        "owner_merge",
        "prod_query",
        "prompt_live",
        "protect",
        "push",
    )
)
# The one thing that may follow the quoted words on their line: what was asked, quoted, in brackets.
ASKED = re.compile(r'"([^"]*)" \(asked: "[^"]*"\)')
# plain_yes()'s words (R078). GO: one of these is the yes. ADDS_NOTHING: may stand beside it. Neither list may
# hold a word that can limit, refuse, choose or ask, alone or beside the others ("one", "now", "just", "I", "you",
# "me", "that's": "do this, that's all").
SAYS_YES = (
    "yes yep yeah yea yup ok okay okie sure ofc alright agree agreed approved confirmed lgtm proceed go do "
    "haan han haa haanji hanji karo kardo bilkul"
)
BESIDE_IT = (
    "please pls plz plss thanks thx to for with and the it that this of them all both everything above ahead then "
    "absolutely definitely continue fine good great perfect ji sab dono sir bhai 👍"
)
GO = frozenset(SAYS_YES.split())
ADDS_NOTHING = frozenset(BESIDE_IT.split())
# Phrases read as a whole, in this order, since a word in them alone could be a limit, a refusal or a question
# ("y do that", "do it with me", "theek kar do" = put it right, "that's ok" = no need).
FINE = "(?:ok|okay|fine|good|great|perfect|cool)"
PHRASES = tuple(
    (re.compile(phrase), instead)
    for phrase, instead in (
        (r"^y$|\by+e+s+\b", "yes"),
        (r"^k+$", "ok"),
        (r"\ball (?:of )?(?:the |these |them )?(?:two|three|four|five|six|[2-9])\b", "all"),
        (r"^(?:yes )?i (?:approve|agree)\b", "agreed"),
        (r"\bthank (?:you|u)\b", "thanks"),
        (r"^(?:yes|ok|okay) you (?:can|may)\b", "yes"),
        (r"^you (?:can|may) (?=(?:go ahead|proceed)\b)", ""),
        (
            rf"^(?:(?:yes|ok|okay) )?(?:i am|i'?m) {FINE} with (?=(?:both|all|everything|it|that|this|them)\b)",
            "ok with ",
        ),
        (rf"\b(?:that'?s |it'?s )?{FINE} (?:with|by|for) me\b", "ok"),
        (rf"^(?:sounds|looks) {FINE}(?: to me)?\b", "ok"),
        (rf"\b(?:sounds|looks) {FINE}(?: to me)?\b", "fine"),
        (rf"\bthat'?s (?:all )?{FINE}\b|\bcool\b(?! it\b)", "fine"),
        (r"\bdo (it|that|this|them|both|all)(?: for me)?(?: now)?\b", r"do \1"),
        (r"\bgo on\b", "go"),
        (r"\bon (?=(?:both|all|everything)\b)", ""),
        (r"\bcarry on\b", "continue"),
        (r"\bsure thing\b|\bof course\b", "sure"),
        (r"\b(?:theek|thik) (?:hai|h)\b|^(?:(?:haan|yes|ok) )?(?:theek|thik)$", "ok"),
        (r"\bkar (?:do|lo|dijiye)\b", "kardo"),
    )
)
UNFINISHED = {"to", "for", "with", "and", "the", "of"}  # "yes to the": sent too early, the rest may be a limit
THUMBS = re.compile("[👍👌🙏✅\U0001f3fb-\U0001f3ff\ufe0f]+")  # with the skin tones a phone adds
LEFT_OUT = re.compile(r"(?:^|\s)[-–—−]#?\d")  # "yes 0163 -0171"
ENDS = ".…,!:-()*_`\"'"  # taken off a word's ends: they change nothing. A `?` stays, and a question is no yes
# says_stop()'s words (R079). It reads a message clause by clause, since owners describe a page with the same words
# ("the hold list is not wide enough"). Only an extra net: with a stop it misses, the yes stays as it was, and the
# agent obeys it. HALT: a stop where a clause begins or ends with it. REFUSE: a stop with nothing but BESIDE_A_STOP
# around it, or right before GOING_ON or a name of the decision. HALT_ANYWHERE: nobody describes a page with these.
SAYS_HALT = "wait stop hold hang pause halt"
SAYS_NO = (
    "no nope not don't dont shouldn't never cancel undo abort leave skip scrap drop forget postpone mat nahi nahin"
)
BESIDE_A_STOP = (
    "ok okay oh hmm hm umm um hey hi sorry actually just now yes well thanks guys sir bhai yaar arre abhi ab aaj zara "
    "thoda haan isko i i'm im am we you u me can could want need think to let's lets let would rather do it this that "
    "is be on with for maybe first go going ahead start touch change anything everything all more yet today later "
    "anymore until till back kindly better ready right mind ek one min minute sec karo karna karni hai chahiye"
)
HALT = frozenset(SAYS_HALT.split())
REFUSE = frozenset(SAYS_NO.split())
BESIDE = frozenset(BESIDE_A_STOP.split())
HALT_ANYWHERE = re.compile(
    r"\b(?:ruko|ruk|roko|rok do|rehne do|band karo|hold (?:on|off)|hang on|changed? my mind|my (?:yes|approval))\b"
    r"|[🛑✋👎]"
)
GOING_ON = (  # what a stop is about, beside the decision's names
    r"(?:go(?:ing)? (?:ahead|on)|live|proceed|continue|publish|merg(?:e|es|ed|ing)|push(?:ed|ing)?|ship(?:ped|ping)?"
    r"|deploy(?:ed|ing)?|(?:do|add|put|complete|finish) (?:it|this|that)|do any\w*|whole thing)"
)
HARMLESS = re.compile(
    r"\b(?:no (?:prob(?:lem)?s?|rush|hurry|worries|worry|issues?)|not bad|why not|koi (?:baat|problem|dikkat) nahin?"
    r"|(?:don'?t|do not) (?:worry|forget|bother)|(?:no need to|don'?t|do not|never) (?:wait|stop|hold|pause)|wait mat"
    r"|not (?:been )?(?:merged|pushed|shipped|deployed|live)"
    r"|(?:wait|stop|hold|pause|cancel|undo) (?:button|list|time|link|icon|label|column|status|screen)s?"
    r"|stop (?!every|any|work|build|merg|go|do|push|deploy|chang)\w+ing)\b"  # "stop showing the old prices"
)
CLAUSE = re.compile(r"[.,!?;:()\n…]+|\s[-–—]+\s|\b(?:so|but|and|then|because|par|please|pls|plz)\b")
# "no i want to see it first": the no is an answer, and "no footer" is a wish for the page
NO_AND_MORE = re.compile(r"\bno (?=(?:i|i'm|im|we|you|it|its|it's|this|that|the|let|leave|not|don'?t)\b)")
# a clause that ends "to wait", "the stop" or "why did it stop" speaks of the page or of what happened
BEFORE_A_NOUN = "to it i we you they the a an that not don't dont doesn't doesnt didn't didnt says say"
DESCRIBED = frozenset(BEFORE_A_NOUN.split())
# What the owner answers to (quoted in a comment or pasted), and the mark transcript.py leaves for an attachment.
NOT_TYPED = re.compile(r"^[^\S\n]*>.*$|\[(?:image|document)\b[^\]\n]{0,99}\]", re.MULTILINE | re.IGNORECASE)
WORD = re.compile(r"[\w'-]+")
# An agent's turn asks about a decision, and isn't a report that ends "Anything else?": the line every skill puts
# under such a question, or a last line that asks about going on or about a name.
WAITING = "waiting for your answer"
# Printed with the question's line (--ask), so the owner knows what to type: the guard can't tell whether "yes to
# the package and the page" names everything, so an honest answer like it would be asked about twice.
REPLY = 'Reply "yes" to agree to all of it, or tell me what to change.'
LONG_LINE = 600  # characters; past this the line still works, and a person won't read it
FIX_COMMENT = "ask the owner to comment on the pull request: `yes` and each decision's number (yes {ids})"

Source = Literal["chat", "comment"]


@dataclass(frozen=True)
class Asked:
    """A decision as approvals reads it: its id, the owner's words (without the quotes around them) and
    its `- What changed:` text."""

    id: str
    words: str
    changed: str


@dataclass(frozen=True)
class Chat:
    """The session the hook runs in: its transcript, and the operation it is letting through (a path,
    or a command's words). For a wrapper, whose decision names what it may do, `also` holds what the
    command gives the wrapper that the decision names (a package, a file): the question must name each."""

    path: str | None
    session: str
    operation: str = ""
    also: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comment:
    author_id: int | None
    body: str
    created_at: str
    updated_at: str
    hidden: bool = False

    @property
    def edited(self) -> bool:
        """Whether it may hold words its author didn't write: GitHub changed it after it was posted, hid it, or didn't
        say when. GitHub's documentation doesn't say what moves updated_at. Measured (R082): an edit by anyone and
        hiding the comment do, a reaction doesn't. An edit within the second it was posted can't be seen."""
        return self.hidden or not self.created_at or self.updated_at != self.created_at


@dataclass(frozen=True)
class Comments:
    """The pull request's comments as the API lists them now (None: they couldn't be read), the
    owner's numeric GitHub id from the base branch's profile (None: it names none), and the files the pull
    request changes: one called merge.py is that file, never the wrapper."""

    comments: tuple[Comment, ...] | None
    owner_id: int | None
    files: frozenset[str] = frozenset()


def normal(value: str) -> str:
    """Spaces collapsed and quotes straightened, as both sides are compared."""
    return " ".join(value.translate(QUOTES).split())


def _unquoted(value: str) -> str:
    """The words without the quotes around them, or around them and before what was asked. A line with anything
    else after the quote is read whole, so it matches nothing the owner typed: what it adds may limit the yes."""
    value = value.strip()
    asked = ASKED.fullmatch(value.translate(QUOTES))  # one character for one, so places in it are places in value
    if asked is not None:
        return value[asked.start(1) : asked.end(1)].strip()
    if len(value) >= 2 and PAIRS.get(value[0]) == value[-1]:
        value = value[1:-1].strip()
    return value


def read(number: str, body: str) -> Asked | None:
    """The decision `number` from its file's text; None when its `- The owner's words:` line has no text
    (decisions.OWNER_WORDS: it is a grant nowhere). Empty quotes are text, so the wrappers and CI take the
    file for a grant: here it is a decision with no words, which no chat message answers."""
    m = WORDS.search(body)
    if m is None:
        return None
    return Asked(number, _unquoted(m.group(1)), what_changed(body))


def named(changed: str) -> list[str]:
    """Every name on a `- What changed:` text, in order, once each."""
    out: list[str] = []
    for m in NAME.finditer(changed):
        name = (m.group(1) or m.group(2) or "").strip()
        if name and (m.group(1) or any(mark in name for mark in "/._@-")):
            out.append(name)
    return list(dict.fromkeys(out))


def needed(asked: Asked, operation: str = "", also: Sequence[str] = ()) -> list[str]:
    first = [*([operation] if operation.strip() else []), *(a for a in also if a.strip())]
    return list(dict.fromkeys([*first, *named(asked.changed)]))


def _missing(said: str, wanted: Sequence[str], exact: Collection[str] = ()) -> list[str]:
    """The names among `wanted` that `said` doesn't name. A wrapper is named by its exact path too, unless the
    name is one of `exact`: the call itself, which is about the file of that name."""
    return [
        name
        for name in wanted
        if not names(said, name)
        and (name in exact or name not in WRAPPERS or not names(said, f"{WRAPPER_FOLDER}/{name}"))
    ]


def plain_yes(reply: str, asked: Asked, wanted: Sequence[str]) -> bool:
    """Whether the owner's whole reply is a yes to everything that was asked (R078): a word of GO, and beside it
    nothing but words that add nothing, decision numbers (this decision's among them), and the names of files when
    the reply names every one in `wanted`. The code can't understand "yes to the page, not the merge", and a list
    of the words that limit a yes would always miss one ("yes to the page" has none). So the list is of the words
    that don't, and a reply with any other word is asked about again: that costs one question, never a wrong yes.

    What it can't judge: whether the question was clear, whether "both" is everything when three things were
    asked, and a yes meant as a joke. What the owner says later is _taken_back()'s."""
    if LEFT_OUT.search(normal(reply)):
        return False
    files = {n for n in (n.strip(ENDS) for n in wanted) if " " not in n and any(mark in n for mark in "/._@")}
    if any(not names(normal(reply), n) for n in wanted):
        files = set()
    words: list[str] = []
    numbers: list[str] = []
    last = ""
    for part in re.sub("[,;–—]", " ", THUMBS.sub(" 👍 ", normal(reply))).split():
        word = part.strip(ENDS)
        last = word.lower() or last
        if DECISION_ID.fullmatch(word.removeprefix("#")):
            numbers.append(word.removeprefix("#"))
        elif word and word not in files:
            words.append(word.lower())
    if last in UNFINISHED or (numbers and asked.id not in numbers):
        return False
    said = " ".join(words)
    for phrase, instead in PHRASES:
        said = phrase.sub(instead, said)
    left = set(said.split())
    return bool(left & GO) and left <= GO | ADDS_NOTHING


def _about(name: str) -> str:
    """A pattern for `name` as people say it: merge.py is "merge", "merged" or "merging"; a path is its file."""
    last = name.rstrip("/").rsplit("/", 1)[-1].lower()
    stem = re.sub(r"(?<=\w\w\w)\.\w+$", "", last)  # not of a.py, which would be every "a"
    said = f"{re.escape(stem[:-1])}(?:e|es|ed|ing)" if stem.endswith("e") else f"{re.escape(stem)}(?:s|ed|ing)?"
    return rf"(?<!\w){said}(?!\w)"


def _clauses(message: str) -> list[list[str]]:
    """The words of each clause the owner typed, small, without what is harmless."""
    own = NOT_TYPED.sub(" ", transcript.EDITOR_NOTE.sub(" ", message)).translate(QUOTES).lower()
    own = re.sub(r"([^\W\d])\1{2,}", r"\1", re.sub(r"[^\S\n]+", " ", own))  # "noooo", "stoppp"
    own = NO_AND_MORE.sub("no, ", HARMLESS.sub(" ~ ", own))
    found = ([w for w in (w.strip("'-") for w in WORD.findall(part)) if w] for part in CLAUSE.split(own))
    return [words for words in found if words]


def says_stop(message: str, asked: Asked, wanted: Sequence[str]) -> bool:
    """Whether a later message of the owner's takes back their yes to `asked` (R079). A wrong True costs one more
    question; a wrong False leaves the yes, as before R079."""
    own = normal(NOT_TYPED.sub(" ", transcript.EDITOR_NOTE.sub(" ", message))).lower()
    if HALT_ANYWHERE.search(re.sub(r"([^\W\d])\1{2,}", r"\1", own)):
        return True
    no = "(?:" + "|".join(sorted(REFUSE)) + ")"
    about = "(?:" + "|".join((GOING_ON, *(_about(name) for name in (asked.id, *wanted)))) + ")"
    refuses = re.compile(
        rf"(?<![\w'-]){no}(?: \S+){{0,3}}? {about}(?![\w-])"  # "do not go ahead", "not see it merged"
        rf"|(?<![\w-])(?:{GOING_ON}|{re.escape(asked.id)})(?: \S+)? {no}(?![\w'-])"  # "merge mat karna"
        rf"|{about} (?:should not|shouldn't|must not)\b"
        rf"|(?<![\w'-])(?:{'|'.join(sorted(HALT))}) (?:the )?{GOING_ON}(?![\w-])"
    )
    clauses = _clauses(message)
    for i, words in enumerate(clauses):
        first = next((w for w in words if w not in BESIDE), "")
        if first in HALT or (len(words) > 1 and words[-1] in HALT and words[-2] not in DESCRIBED):
            return True
        # a lone "no" deep in a message answers something else ("1. yes 2. no 3. blue")
        alone = len(words) > 1 or i < 2 or i == len(clauses) - 1
        if first in REFUSE and set(words) <= REFUSE | BESIDE and alone:
            return True
        if refuses.search(" ".join(words)):
            return True
    return False


@dataclass(frozen=True)
class Answer:
    """Whether the owner said yes; when not, why, and what to do about it."""

    said: bool
    why: str = ""
    fix: str = ""


UNSAID = "the owner's words aren't in a message they typed in this session, as the whole of it"
IN_PART = "the words the decision quotes aren't in a message they typed as the whole of it"
LIMITED = "the owner's reply isn't a plain yes, so it may not cover everything you asked"
NOT_NEXT = "the owner's words are there, but not as their next message after a question of yours"
STOPPED = "the owner said stop after their yes, so that yes no longer counts"
PRESSED_ESC = "the owner pressed Esc after their yes and has typed nothing since, so that yes doesn't count now"
NEWER = "the owner's answer to your newer question about the same things isn't a plain yes, so the earlier yes is gone"


def _fix_names(asked: Asked) -> str:
    return (
        f"ask again in a message that names every one of them (`make decision-ask ID={asked.id}` prints the line to "
        "put in it) and have the owner type their yes again. If their yes was never for one of these, take it off "
        "`- What changed:` instead"
    )


def _limited(asked: Asked) -> Answer:
    return Answer(
        False,
        LIMITED,
        "cut `- What changed:` down to exactly what they agreed to, ask again for that alone with the line "
        f"`make decision-ask ID={asked.id}` prints, and have the owner type a plain yes (`yes`, `yes to both`, `ok go "
        "ahead`) with nothing else in the message; on a no, delete the draft. The guard can't read a part, a condition "
        "or a question as a yes",
    )


def _asks(turn: str, wanted: Sequence[str]) -> bool:
    """Whether the agent's turn asks for a yes: see WAITING."""
    if WAITING in turn.lower():
        return True
    last = turn.rstrip().rsplit("\n", 1)[-1].lower()
    about = "|".join((rf"\b{GOING_ON}\b", *(_about(name) for name in wanted)))
    return last.rstrip(ENDS).endswith("?") and re.search(about, last) is not None


def _taken_back(
    said: Sequence[transcript.Said], i: int, asked: Asked, wanted: Sequence[str], exact: set[str]
) -> Answer | None:
    """The refusal when the yes `said[i]` was taken back by what its author did later (R079), else None."""
    later = list(said[i].meanwhile)
    newer = False
    for question, item in zip(said[i:], said[i + 1 :], strict=False):
        if item.who == said[i].who:
            later.append(item.text)
            asks = question.who == "agent" and _asks(question.text, wanted)
            asks = asks and not _missing(question.text, wanted, exact)
            newer = newer or (asks and not plain_yes(item.text, asked, wanted))
        later += item.meanwhile
    again = (
        f"ask again in a message with the two lines `make decision-ask ID={asked.id}` prints before doing it, and have "
        "the owner type a new yes"
    )
    if any(says_stop(message, asked, wanted) for message in later):
        fix = f"stop what this decision covers and do what their message says. If it is still to be done, {again}"
        return Answer(False, STOPPED, f"{fix}. If their message was about something else, say so in the question")
    if newer:
        return Answer(False, NEWER, f"cut `- What changed:` down to exactly what they agreed to; {again}")
    if later and later[-1] == transcript.ESC:
        return Answer(False, PRESSED_ESC, "stop, and ask them in a message whether to go on")
    return None


def _in_part(reply: str) -> Answer:
    """`reply` is a plain yes, so showing it gives nothing away and nothing up: it is the owner's own, whole."""
    line = f'- The owner\'s words: "{normal(reply)}"'
    return Answer(False, IN_PART, f"quote their whole reply, word for word: write the line as `{line}`")


def _judged(said: Sequence[transcript.Said], who: str, asked: Asked, chat: Chat) -> Answer:
    """The yes among the messages of `who`: one that is the decision's words, whole, right after an agent's turn
    naming everything, and a plain yes. Without it, why not: UNSAID when nothing better can be said."""
    wanted = needed(asked, chat.operation, chat.also)
    exact = {chat.operation, *chat.also}
    words = normal(asked.words)
    answer: Answer | None = None
    for i, item in enumerate(said):
        if item.who != who or normal(item.text) != words:
            continue
        before = said[i - 1] if i > 0 else None
        if before is None or before.who != "agent":
            answer = Answer(False, NOT_NEXT, "ask again, and have the owner type their yes in their very next message")
        elif missing := _missing(before.text, wanted, exact):
            left = ", ".join(missing)
            why = f"the owner's words are there, but the question before them left out names: ask naming {left}"
            answer = Answer(False, why, _fix_names(asked))
        elif not plain_yes(item.text, asked, wanted):
            answer = _limited(asked)
        elif gone := _taken_back(said, i, asked, wanted, exact):
            answer = gone
        else:
            return Answer(True)
    # the owner's last reply to a question that named everything: what the decision should have quoted
    for i in range(len(said) - 1, 0, -1):
        question, item = said[i - 1], said[i]
        if item.who == who and question.who == "agent" and not _missing(question.text, wanted, exact):
            if plain_yes(item.text, asked, wanted):
                gone = _taken_back(said, i, asked, wanted, exact)
                return (answer or gone) if gone else _in_part(item.text)
            return answer or _limited(asked)
    return answer or Answer(False, UNSAID, transcript.FIX)


def _through_print_mode(asked: Asked, chat: Chat) -> Answer | None:
    """The refusal when `claude -p` is why no yes is seen: the decision's words came in through it, or the
    session has no other prompts. It says too what would refuse the same yes typed in a terminal."""
    said = transcript.with_print_prompts(chat.path, chat.session)
    if not any(s.who == "print" for s in said):
        return None
    answer = _judged(said, "print", asked, chat)
    if answer.said:
        return Answer(False, transcript.PRINT_MODE, transcript.FIX_PRINT_MODE)
    if answer.why == UNSAID:
        if any(s.who == "owner" for s in said):
            return None  # the owner typed here too, and the words are no prompt: -p isn't why
        fix = "quote the owner's whole reply, word for word, on `- The owner's words:`, with nothing after the quotes"
        answer = Answer(False, "the words the decision quotes aren't any message of this session, whole", fix)
    return Answer(
        False,
        f"{transcript.PRINT_MODE}; and a yes typed in a terminal would be refused too: {answer.why}",
        f"the decision and the conversation don't match, so first: {answer.fix}. Then {transcript.FIX_PRINT_START}",
    )


def chat_answer(
    asked: Asked,
    chat: Chat,
    *,
    wait_s: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Answer:
    """Read again for up to `wait_s` seconds while the yes isn't there yet."""
    deadline = clock() + (WAIT_S if wait_s is None else wait_s)
    while True:
        try:
            said = transcript.owner_typed(chat.path, chat.session)
        except transcript.Unreadable as e:
            answer = Answer(False, f"the session's transcript can't be read ({e})", transcript.FIX)
        else:
            if not normal(asked.words):
                return Answer(False, f"decision {asked.id} quotes no words of the owner's", transcript.FIX)
            answer = _judged(said, "owner", asked, chat)
            if answer.said:
                return answer
        if clock() >= deadline:
            return (answer.why == UNSAID and _through_print_mode(asked, chat)) or answer
        sleep(POLL_S)


def chat_yes(
    asked: Asked,
    chat: Chat,
    *,
    wait_s: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[bool, str]:
    """(said, why not): chat_answer() without the fix."""
    answer = chat_answer(asked, chat, wait_s=wait_s, sleep=sleep, clock=clock)
    return answer.said, answer.why


def _says_yes(body: str, asked: Asked) -> bool:
    """`yes` first, and the decision's number: the contract (plan 00). The owner's words alone tie a
    comment to no decision ("yes" is in many comments)."""
    return YES.match(body) is not None and re.search(rf"(?<!\d){re.escape(asked.id)}(?!\d)", body) is not None


def _owners_yes(asked: Asked, where: Comments) -> list[Comment]:
    """The owner's comments that say yes to this decision, whatever else they say."""
    return [c for c in where.comments or () if c.author_id == where.owner_id and _says_yes(c.body, asked)]


def _stopped(asked: Asked, where: Comments, yes: Comment) -> bool:
    """Whether a later comment of the owner's takes `yes` back (R079). One that names decisions they said yes to is
    about those alone ("no 0171"); one that names none, about all of them. A number only an edited comment says yes
    to, or one posted after the stop (R085), isn't one they had agreed to. A stop counts from its last edit, and one
    whose times GitHub left out is later."""
    owners = [c for c in where.comments or () if c.author_id == where.owner_id]
    number = re.compile(r"(?<!\d)\d{4,}(?!\d)")
    agreed = [(y.created_at, set(number.findall(y.body))) for y in owners if YES.match(y.body) and not y.edited]
    for c in owners:
        earlier = c.created_at and c.updated_at and max(c.created_at, c.updated_at) < yes.created_at
        if c is yes or earlier or not says_stop(c.body, asked, needed(asked)):
            continue
        before = set[str]().union(*(numbers for at, numbers in agreed if at < c.created_at))
        about = before & set(number.findall(c.body))
        if not about or asked.id in about:
            return True
    return False


def _comment_missing(asked: Asked, where: Comments) -> list[str] | None:
    """The names no question before the owner's yes has ([] : it is a yes). None when the owner didn't say a plain
    yes, or it was edited, or they took it back, or it can't be told."""
    if where.comments is None or where.owner_id is None:
        return None
    wanted = needed(asked)
    least: list[str] | None = None
    for c in _owners_yes(asked, where):
        if c.edited or not plain_yes(c.body, asked, wanted) or _stopped(asked, where, c):
            continue
        asking = [
            q.body
            for q in where.comments
            if q is not c
            and not q.edited  # the owner may have read it as it was before
            and q.created_at < c.created_at
            and re.search(rf"(?<!\d){re.escape(asked.id)}(?!\d)", q.body)
        ]
        for said in (c.body, *asking):  # one comment names them all; two halves don't add up
            missing = _missing(said, wanted, where.files)
            if least is None or len(missing) < len(least):
                least = missing
    return least


def _edited_yes(asked: Asked, where: Comments) -> list[Comment]:
    """The owner's comments that would be a plain yes to `asked` and weren't taken back, had GitHub not changed them
    after they were posted. Empty when an unedited yes stands too: then something else is in the way."""
    plain = [c for c in _owners_yes(asked, where) if plain_yes(c.body, asked, needed(asked))]
    yes = [c for c in plain if not _stopped(asked, where, c)]
    return yes if all(c.edited for c in yes) else []


def comment_yes(asked: Asked, where: Comments) -> bool:
    return _comment_missing(asked, where) == []


def source(asked: Asked | None, where: Chat | Comments) -> Source | None:
    """Where the owner said yes to `asked`: "chat", "comment", or None (not said, or can't tell)."""
    if asked is None:
        return None
    if isinstance(where, Chat):
        return "chat" if chat_yes(asked, where)[0] else None
    return "comment" if comment_yes(asked, where) else None


# --- the approvals workflow ------------------------------------------------------------------------


def owner_id(root: Path) -> int | None:
    """The owner's numeric GitHub id in the profile at `root` (the base branch's checkout)."""
    try:
        data = json.loads((root / PROFILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = field(data, "identities", "owner_github_id")
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _comments(items: list[Any] | None) -> tuple[Comment, ...] | None:
    if items is None:
        return None
    out: list[Comment] = []
    for item in items:
        author = field(item, "user", "id")
        out.append(
            Comment(
                author if isinstance(author, int) and not isinstance(author, bool) else None,
                text(item, "body"),
                text(item, "created_at"),
                text(item, "updated_at"),
                field(item, "minimized") is not None,
            )
        )
    return tuple(out)


def _content(get: Get, repo: str, rel: str, sha: str) -> str | None:
    item = get(f"repos/{repo}/contents/{rel}?ref={sha}")
    if field(item, "encoding") != "base64" or not text(item, "content"):
        return None
    try:
        return base64.b64decode(text(item, "content")).decode("utf-8", errors="replace")
    except ValueError:
        return None


@dataclass(frozen=True)
class Verdict:
    sha: str
    state: Literal["success", "failure"]
    description: str
    notes: tuple[str, ...] = ()  # for the workflow's log: what a commit status has no room for


def judge(repo: str, number: int, *, root: Path, api: Api, get: Get) -> Verdict:
    """The status for pull request `number`: every decision it adds or changes has the owner's comment."""
    pr = get(f"repos/{repo}/pulls/{number}")
    sha = text(pr, "head", "sha")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return Verdict("", "failure", "the pull request couldn't be read: not approved")
    verdict = _judge(repo, number, sha, pr, root=root, api=api, get=get)
    if verdict.state == "success" and text(get(f"repos/{repo}/pulls/{number}"), "head", "sha") != sha:
        # the file list is always the newest head's: what was read may be another commit's
        return Verdict(sha, "failure", "the pull request moved to a new commit while it was read: not approved")
    return verdict


def _why_not(asked: Asked, where: Comments) -> str:
    """What is wrong with the owner's yes to `asked`, with the fix, for the workflow's log ("": they said none)."""
    if left := _comment_missing(asked, where):
        return (
            f"{asked.id}: the owner's yes is there, but no comment before it named {', '.join(left)} (an edited one "
            f"doesn't count). Fix: name them in a new comment that says {asked.id}, then ask the owner to comment yes "
            f"{asked.id} again"
        )
    said = _owners_yes(asked, where)
    if not said:
        return ""
    if _edited_yes(asked, where):
        return (
            f"{asked.id}: the owner's comment was edited or hidden after it was posted, so it doesn't count: anyone "
            f"with write access can edit it. Fix: ask them for a new comment with nothing but `yes {asked.id}`"
        )
    if any(plain_yes(c.body, asked, needed(asked)) for c in said):
        return (
            f"{asked.id}: the owner said stop in a later comment, so their yes no longer counts. Fix: do what it says, "
            f"and if they still want this, ask them for a new comment with nothing but `yes {asked.id}`"
        )
    return (
        f"{asked.id}: the owner's comment says more than a plain yes, so it approves nothing. Fix: change the "
        f"decision to exactly what they agreed to, then ask them for a comment with nothing but `yes {asked.id}`"
    )


def _judge(repo: str, number: int, sha: str, pr: Any, *, root: Path, api: Api, get: Get) -> Verdict:
    files = api(f"repos/{repo}/pulls/{number}/files?per_page=100")
    if files is None:
        return Verdict(sha, "failure", "the pull request's files couldn't be read: not approved")
    count = field(pr, "changed_files")
    if not isinstance(count, int) or isinstance(count, bool) or count != len(files):
        # GitHub lists 3,000 files at most; a decision among the rest would go unasked
        what = f"GitHub listed {len(files)} of the pull request's {count} files: not approved"
        return Verdict(sha, "failure", what)
    asked: list[Asked] = []
    for item in files:
        rel = text(item, "filename")
        name = rel[len(DECISIONS) + 1 :] if rel.startswith(DECISIONS + "/") else ""
        m = DECISION_FILE.fullmatch(name)
        if m is None or text(item, "status") == "removed":
            continue
        body = _content(get, repo, rel, sha)
        if body is None:
            return Verdict(sha, "failure", f"{rel} couldn't be read: not approved")
        decision = read(m.group(1), body)
        if decision is None:
            continue  # no text on its owner's words line, so it grants nothing anywhere
        asked.append(decision)
    if not asked:
        return Verdict(sha, "success", "nothing to approve")
    changed = frozenset(text(item, key) for item in files for key in ("filename", "previous_filename"))
    where = Comments(_comments(api(f"repos/{repo}/issues/{number}/comments?per_page=100")), owner_id(root), changed)
    if where.owner_id is None:
        return Verdict(sha, "failure", f"{PROFILE} on the base branch names no owner_github_id: not approved")
    if where.comments is None:
        return Verdict(sha, "failure", "the pull request's comments couldn't be read: not approved")
    missing = [a for a in asked if source(a, where) != "comment"]
    if missing:
        edited = [c for a in missing for c in _edited_yes(a, where)]
        ids = " ".join(a.id for a in missing)
        description = f"waiting for the owner's comment: yes {ids}"
        if edited:
            how = "hidden or edited" if any(c.hidden for c in edited) else "edited"
            description = f"your comment was {how}, so it doesn't count: post a new one: yes {ids}"
        notes = tuple(note for a in missing if (note := _why_not(a, where)))
        return Verdict(sha, "failure", description, notes)
    return Verdict(sha, "success", f"the owner approved {' '.join(a.id for a in asked)}")


# --- the question, before it is asked --------------------------------------------------------------


def record_line(asked: Asked) -> str:
    """One line for the question that names everything the hook will look for: the whole `- What changed:`
    text, its bullets joined. The whole text and not only named()'s list, because a value a command gives a
    wrapper (a package, a module) counts too, and may be a plain word there."""
    parts: list[str] = []
    for line in asked.changed.splitlines():
        bullet = re.match(r"\s*[-*+]\s+", line)
        text_ = " ".join(line[bullet.end() :].split() if bullet else line.split())
        if not text_:
            continue
        if bullet or not parts:
            parts.append(text_)
        else:
            parts[-1] += f" {text_}"
    return "For the record: " + "; ".join(p.rstrip(".;,") for p in parts) + "."


def _refused(message: str, fix: str) -> int:
    print(f"decision-ask: {message}.\nFix: {fix}.", file=sys.stderr)
    return 1


def ask(root: Path, number: str) -> int:
    """Print the line the question about decision `number` needs. Reads the draft; writes and grants nothing."""
    make = "make decision NAME=<short-name> MODULES=repo"
    if not DECISION_ID.fullmatch(number):
        return _refused(f"`{number[:40]}` isn't a decision id (four or more digits, like 0007)", f"draft one: {make}")
    found = [(name, data) for name, data in local_files(root) if name.split("-", 1)[0] == number]
    if not found:
        return _refused(f"decision {number} doesn't exist in {DECISIONS}/", f"draft it first: {make}")
    if len(found) > 1:
        both = ", ".join(sorted(name for name, _ in found))
        return _refused(f"decision {number} is used by {both}", f"give one of them a new id: {make}")
    name, data = found[0]
    body = data[:MAX_BYTES].decode("utf-8", errors="replace")
    asked = read(number, body) or Asked(number, "", what_changed(body))
    if not asked.changed.strip():
        fix = "name there everything the yes must cover (files, commands, packages, wrappers), then run this again"
        return _refused(f"{DECISIONS}/{name}: the `- What changed:` line is empty", fix)
    line, wanted = record_line(asked), needed(asked)
    missing = _missing(line, wanted, wanted)
    if missing:  # not reached by any text known: never print a line the hook would refuse
        return _refused(f"one line can't hold {', '.join(missing)} as written", "write each name whole, on one line")
    print("Put these two lines in your message to the owner, after the plain words and right above the last line")
    print("(`Waiting for your answer: …?`), and ask nothing else in that message:\n")
    print(f"{line}\n{REPLY}\n")
    print(f"The guard will look for these names in the first: {', '.join(f'`{n}`' for n in wanted) or '(none)'}.")
    if len(line) > LONG_LINE:
        print(f"It is {len(line)} characters long. Keep only the names and a few words on `- What changed:`.")
    if normal(asked.words):
        print("The owner's words are filled in already. A yes given before this message doesn't cover new names.")
    print("This grants nothing: the owner types their yes, then quote their whole reply, word for word, on")
    print("`- The owner's words:`. Only a plain yes counts: after a yes to a part, or with a condition, ask again.")
    return 0


PARSER = argparse.ArgumentParser(
    prog="approvals.py",
    description="Post the rekha/approvals status for a pull request (R059, R061), or print what a question must name.",
)
DO = PARSER.add_mutually_exclusive_group(required=True)
DO.add_argument("--pr", type=int, help="the pull request's number")
DO.add_argument("--ask", metavar="NNNN", help="a drafted decision's id: print the line the question to the owner needs")


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    environ: Mapping[str, str] | None = None,
    api: Api | None = None,
    get: Get | None = None,
    post: Post | None = None,
) -> int:
    env = os.environ if environ is None else environ
    args = PARSER.parse_args(argv)
    root = Path.cwd() if root is None else root
    if args.ask is not None:
        return ask(root, args.ask)
    repo = env.get("GITHUB_REPOSITORY", "")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        print("approvals.py: GITHUB_REPOSITORY isn't owner/name", file=sys.stderr)
        return 1
    verdict = judge(repo, args.pr, root=root, api=api or gh_api(env), get=get or gh_get(env))
    print(f"{STATUS}: {verdict.state}: {verdict.description}")
    for note in verdict.notes:
        print(note)
    if not verdict.sha:
        return 1
    send = post or gh_post(env)
    body = {"state": verdict.state, "context": STATUS, "description": verdict.description[:MAX_DESCRIPTION]}
    if not send(f"repos/{repo}/statuses/{verdict.sha}", body):
        print("approvals.py: the status couldn't be posted", file=sys.stderr)
        return 1
    return 0  # the status says it; the job itself isn't what is required


if __name__ == "__main__":
    raise SystemExit(main())
