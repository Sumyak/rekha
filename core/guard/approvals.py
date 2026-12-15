#!/usr/bin/env python3
"""One function answers "did the owner say yes to this decision?": source(decision, where) (R056, R059).

    python3 -I tools/guard/approvals.py --pr N     (the approvals workflow, on the base branch's code)

Two places count, and v0.1's tracker comments will be a third behind the same function:

- **chat** (R056, where = Chat): the hook asks it with the session's transcript. The decision's
  `- The owner's words:` text appears whole in a message the owner typed in this session
  (transcript.owner_typed: never a tool's output, a file, a subagent's report, a scheduled or
  cross-session message, nor another session's words), compared after collapsing spaces and
  straightening quotes. That message is the owner's next message after the agent's turn that names
  what is asked: the operation the hook is letting through and every name on the decision's
  `- What changed:` item (a path, a file, a package, anything in backticks). So a yes to an earlier
  or a different question doesn't count, and a decision whose `- What changed:` grew after the yes
  loses it: nothing is stored, the texts are compared each time. A transcript that lags is read again
  for up to WAIT_S seconds; one that can't be read fails closed.
- **a comment on the pull request** (R059, where = Comments): CI asks it with the pull request's
  comments, read afresh through GitHub's API on every run (an edited comment counts as its current
  text; a deleted one is gone, and its yes with it). It counts when its author's numeric id is the
  owner's (`identities.owner_github_id` in the base branch's profile, never the pull request's copy),
  and it starts with `yes` and names the decision's id (`yes 0163 0171`: one comment may approve
  several), or quotes the owner's words whole. Like chat, it is bound to what was asked: every name on
  the decision's `- What changed:` is in that comment or in an earlier one that names the decision,
  last edited before it. A failing API, or an owner id that isn't there, is not approved.

The approvals workflow (approvals.yml, on `issue_comment` and `pull_request_target`, so GitHub runs it
from the default branch) runs main(): it reads the decisions the pull request adds through the API, as
data, and posts the commit status `rekha/approvals` on the pull request's head. At High that status is
required (R061; protect.py), so a decision that grants an ask-first action needs the owner's comment.
In v0 every decision a pull request adds counts as one: a decision is how an ask-first action gets its
yes. A standing grant for a bot (stack.toml) isn't asked again. Standard library only.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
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
from guard.config import ConfigError, load_config  # noqa: E402
from guard.decisions import DECISION_FILE, DECISIONS, names, what_changed  # noqa: E402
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
    or a command's words; empty for a wrapper, whose decision names it)."""

    path: str | None
    session: str
    operation: str = ""


@dataclass(frozen=True)
class Comment:
    author_id: int | None
    body: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Comments:
    """The pull request's comments as the API lists them now (None: they couldn't be read), and the
    owner's numeric GitHub id from the base branch's profile (None: it names none)."""

    comments: tuple[Comment, ...] | None
    owner_id: int | None


def normal(value: str) -> str:
    """Spaces collapsed and quotes straightened, as both sides are compared."""
    return " ".join(value.translate(QUOTES).split())


def _unquoted(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and PAIRS.get(value[0]) == value[-1]:
        value = value[1:-1].strip()
    return value


def read(number: str, body: str) -> Asked | None:
    """The decision `number` from its file's text; None when it quotes no owner's words."""
    m = WORDS.search(body)
    words = _unquoted(m.group(1)) if m else ""
    if not words:
        return None
    return Asked(number, words, what_changed(body))


def named(changed: str) -> list[str]:
    """Every name on a `- What changed:` text, in order, once each."""
    out: list[str] = []
    for m in NAME.finditer(changed):
        name = (m.group(1) or m.group(2) or "").strip()
        if name and (m.group(1) or any(mark in name for mark in "/._@-")):
            out.append(name)
    return list(dict.fromkeys(out))


def needed(asked: Asked, operation: str = "") -> list[str]:
    return list(dict.fromkeys([*([operation] if operation.strip() else []), *named(asked.changed)]))


def _words_in(words: str, said: str) -> bool:
    w = normal(words)
    return bool(w) and re.search(rf"(?<!\w){re.escape(w)}(?!\w)", normal(said)) is not None


def _names_all(said: str, wanted: Sequence[str]) -> bool:
    return all(names(said, name) for name in wanted)


def chat_yes(
    asked: Asked,
    chat: Chat,
    *,
    wait_s: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[bool, str]:
    """(said, why not). Read again for up to `wait_s` seconds while the yes isn't there yet."""
    deadline = clock() + (WAIT_S if wait_s is None else wait_s)
    wanted = needed(asked, chat.operation)
    while True:
        try:
            said = transcript.owner_typed(chat.path, chat.session)
        except transcript.Unreadable as e:
            why = f"the session's transcript can't be read ({e})"
        else:
            why = "the owner's words aren't in a message they typed in this session"
            for i, item in enumerate(said):
                if item.who != "owner" or not _words_in(asked.words, item.text):
                    continue
                before = said[i - 1] if i > 0 else None
                if before is not None and before.who == "agent" and _names_all(before.text, wanted):
                    return True, ""
                why = (
                    "the owner's words are there, but not as their next message after your question naming "
                    f"{', '.join(wanted) or 'what is asked'}"
                )
        if clock() >= deadline:
            return False, why
        sleep(POLL_S)


def _says_yes(body: str, asked: Asked) -> bool:
    if _words_in(asked.words, body):
        return True
    return YES.match(body) is not None and re.search(rf"(?<!\d){re.escape(asked.id)}(?!\d)", body) is not None


def comment_yes(asked: Asked, where: Comments) -> bool:
    if where.comments is None or where.owner_id is None:
        return False
    wanted = needed(asked)
    for c in where.comments:
        if c.author_id != where.owner_id or not _says_yes(c.body, asked):
            continue
        if _names_all(c.body, wanted):
            return True
        asking = [
            q
            for q in where.comments
            if q is not c
            and q.created_at < c.created_at
            and q.updated_at < c.updated_at
            and re.search(rf"(?<!\d){re.escape(asked.id)}(?!\d)", q.body)
            and _names_all(q.body, wanted)
        ]
        if asking:
            return True
    return False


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
                text(item, "updated_at") or text(item, "created_at"),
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


def judge(repo: str, number: int, *, root: Path, api: Api, get: Get, standing: Sequence[str] = ()) -> Verdict:
    """The status for pull request `number`: every decision it adds has the owner's comment."""
    pr = get(f"repos/{repo}/pulls/{number}")
    sha = text(pr, "head", "sha")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return Verdict("", "failure", "the pull request couldn't be read: not approved")
    files = api(f"repos/{repo}/pulls/{number}/files?per_page=100")
    if files is None:
        return Verdict(sha, "failure", "the pull request's files couldn't be read: not approved")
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
        if decision is None or any(names(decision.changed, grant) for grant in standing):
            continue  # quotes no owner's words, so it grants nothing; or a bot's standing grant
        asked.append(decision)
    if not asked:
        return Verdict(sha, "success", "nothing to approve")
    where = Comments(_comments(api(f"repos/{repo}/issues/{number}/comments?per_page=100")), owner_id(root))
    if where.owner_id is None:
        return Verdict(sha, "failure", f"{PROFILE} on the base branch names no owner_github_id: not approved")
    if where.comments is None:
        return Verdict(sha, "failure", "the pull request's comments couldn't be read: not approved")
    missing = [a.id for a in asked if source(a, where) != "comment"]
    if missing:
        return Verdict(sha, "failure", f"waiting for the owner's comment: yes {' '.join(missing)}")
    return Verdict(sha, "success", f"the owner approved {' '.join(a.id for a in asked)}")


PARSER = argparse.ArgumentParser(
    prog="approvals.py", description="Post the rekha/approvals status for a pull request (R059, R061)."
)
PARSER.add_argument("--pr", type=int, required=True, help="the pull request's number")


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
    repo = env.get("GITHUB_REPOSITORY", "")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        print("approvals.py: GITHUB_REPOSITORY isn't owner/name", file=sys.stderr)
        return 1
    standing: list[str] = []
    # no standing grants known: every decision is asked for, which is the safe side
    with contextlib.suppress(ConfigError, OSError):
        standing = [g.grant for g in load_config(root).standing]
    verdict = judge(
        repo,
        args.pr,
        root=root,
        api=api or gh_api(env),
        get=get or gh_get(env),
        standing=standing,
    )
    print(f"{STATUS}: {verdict.state}: {verdict.description}")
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
