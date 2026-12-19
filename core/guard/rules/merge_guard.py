"""R-MERGE (section 05, when C2 = person): agents never merge a pull request, approve one, or change
branch protection or rulesets, through `gh` or the GitHub API. Server-side branch protection is the
other half: this guard only gives fast feedback.

Where GitHub's automatic checks don't run (R086, config.toml [merge] github_checks = false) no agent merges, whatever
C2 says, and every spelling of the owner's `make merge` is refused too: the make target, its script
(wrappers/owner_merge.py) by any path, a copy or a link of it, and code that runs either. The script refuses agents
itself as well. What this can't see is a script file the agent wrote that runs them (spec 05, R086)."""

from __future__ import annotations

import fnmatch
import re

from guard import paths
from guard.config import Config
from guard.ghargs import ApiCall, GhCall, parse_api, parse_gh
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules.common import UNREADABLE_FIX, WHERE, NoCommand, bash_text, no_command
from guard.shell import Command, Unparseable, inline_code, may_run, mentions, program, split_commands

RULE = "R-MERGE"
FIX = "leave it to the owner: open the pull request, and a person merges it once the checks pass"
UNCHECKED = (  # R086: what to do where GitHub's checks don't run
    "leave it to the owner: run make verify-full, put its summary in the pull request, and give the owner this one "
    "command for their own terminal: git switch main && git pull --ff-only && make merge PR=<number>"
)
MAKE = frozenset({"make", "gmake"})
GOAL = "merge"
SCRIPT = "owner_merge"
_SCRIPT_WORD = re.compile(rf"(?:^|[/.=]){SCRIPT}(?:\.pyc?)?$", re.IGNORECASE)
# Programs that only show or check a file, or record an edit of it: naming the script there runs nothing.
_SHOWS = frozenset(
    {"cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "ls", "stat", "file", "less", "more", "diff", "echo"}
    | {"printf", "git", "gh"}
)
_MUTATIONS = re.compile(
    r"mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|addPullRequestReview"
    r"|submitPullRequestReview|mergeBranch"
    r"|BranchProtectionRule|RepositoryRuleset",
    re.IGNORECASE,
)


def _is_script(word: str) -> bool:
    if _SCRIPT_WORD.search(word):
        return True
    name = word.rsplit("/", 1)[-1]
    return any(ch in name for ch in "*?[") and fnmatch.fnmatch(f"{SCRIPT}.py", name)


def _owners_merge(cmd: Command) -> str | None:
    """How `cmd` would run the owner's `make merge` (R086), if it would."""
    if not cmd.argv or program(cmd.argv[0]) in _SHOWS:
        return None
    words = cmd.argv
    if any(program(w) in MAKE for w in words) and GOAL in words:
        return "`make merge` is the owner's"
    if any(_is_script(w) for w in words) and not any(w.endswith("accept_edit.py") for w in words):
        return f"{SCRIPT}.py is the owner's"
    code = inline_code(cmd)
    if code is not None and _says_merge(code):
        return "code that runs the owner's `make merge`"
    return None


def _says_merge(text: str) -> bool:
    return SCRIPT in text.lower() or (mentions(text, MAKE) and re.search(rf"\b{GOAL}\b", text) is not None)


def _api_reason(api: ApiCall) -> str | None:
    if not api.writes:
        return None
    e = api.endpoint
    if e is None:
        return "a GitHub API write to an address known only at run time"
    if e == "graphql":
        query = api.fields.get("query")
        if query is None or api.from_file or api.dynamic:
            return "a GraphQL call whose query the guard can't read"
        if _MUTATIONS.search(query):
            return "merging, approving or changing protection through the GitHub GraphQL API"
        return None
    if re.search(r"(^|/)pulls/[^/]+/merge$", e):
        return "merging a pull request through the GitHub API"
    if re.fullmatch(r"repos/[^/]+/[^/]+/merges", e):
        return "merging a branch through the GitHub API"
    if re.search(r"/branches/[^/]+/protection(/|$)", e):
        return "changing branch protection through the GitHub API"
    if re.search(r"/actions/permissions(/|$)", e):
        return "changing whether GitHub's checks run, through the GitHub API"
    if re.search(r"(^|/)rulesets(/|$)", e):
        return "changing a ruleset through the GitHub API"
    if re.search(r"(^|/)pulls/[^/]+/reviews(/[^/]+/events)?$", e):
        event = api.fields.get("event", "")
        if api.from_file or api.dynamic or event is None or event.upper() == "APPROVE":
            return "approving a pull request through the GitHub API"
    return None


def _reason(gh: GhCall) -> str | None:
    if gh.group is None or (gh.group == "pr" and gh.action is None):
        return "the gh command is known only at run time"
    if gh.group == "pr" and gh.action == "merge":
        return "merging a pull request (gh pr merge)"
    if (
        gh.group == "pr"
        and gh.action == "review"
        and (gh.dynamic or any(f.name in ("-a", "--approve") for f in gh.flags))
    ):
        return "approving a pull request (gh pr review --approve)"
    if gh.group == "api":
        return _api_reason(parse_api(gh))
    if gh.group == "alias" and gh.action in ("set", "import"):
        words = gh.positionals[2:]
        text = " ".join(w or "" for w in words)
        shell = gh.has("-s", "--shell") or text.lstrip().startswith("!")
        if gh.action == "import" or shell or None in words or re.search(r"\b(merge|review|api)\b", text):
            return "a gh alias that may merge or approve can't be checked when it runs"
    return None


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if not cfg.merge.enabled:
        return None
    unchecked = not cfg.merge.github_checks
    # R-MERGE isn't a rule here when C2 lets agents merge: then the reason is in docs/facts.md (R086)
    why = f"docs/rules.md#{RULE.lower()}" if RULE in cfg.rules else "docs/facts.md#merge"

    def block(what: str, fix: str) -> Decision:
        return Decision("block", RULE, broken(RULE, WHERE, None, what, fix, why=why))

    try:
        text = bash_text(call)
    except NoCommand:
        return no_command(RULE)
    if text is None:
        return None
    try:
        commands = split_commands(text)
    except Unparseable as e:
        if may_run(text, e, {"gh"}):
            return block(f"the command can't be read with confidence ({e.reason}) and it may run gh", UNREADABLE_FIX)
        if unchecked and _says_merge(text):
            return block(
                f"the command can't be read with confidence ({e.reason}) and it may run `make merge`", UNCHECKED
            )
        return None
    fix = UNCHECKED if unchecked else FIX
    for cmd in paths.bind(commands) if unchecked else ():
        owners = _owners_merge(cmd)
        if owners:
            return block(f"{owners}: only they merge, in their own terminal, and no agent runs it", UNCHECKED)
    for cmd in commands:
        code = inline_code(cmd)
        if code is not None and mentions(code, {"gh"}):
            return block("inline code that runs gh can't be checked", "run gh in the shell itself")
        gh = parse_gh(cmd)
        reason = _reason(gh) if gh is not None else None
        if reason:
            return block(reason, fix)
    return None
