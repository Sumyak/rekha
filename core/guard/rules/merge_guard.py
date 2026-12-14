"""R-MERGE (section 05, when C2 = person): agents never merge a pull request, approve one, or change
branch protection or rulesets, through `gh` or the GitHub API. Server-side branch protection is the
other half: this guard only gives fast feedback."""

from __future__ import annotations

import re

from guard.config import Config
from guard.ghargs import ApiCall, GhCall, parse_api, parse_gh
from guard.model import Decision, ToolCall
from guard.rules.common import UNREADABLE_FIX, NoCommand, bash_text, block, no_command
from guard.shell import Unparseable, inline_code, may_run, mentions, split_commands

RULE = "R-MERGE"
FIX = "leave it to the owner: open the pull request, and a person merges it once the checks pass"
_MUTATIONS = re.compile(
    r"mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|addPullRequestReview"
    r"|submitPullRequestReview|mergeBranch"
    r"|BranchProtectionRule|RepositoryRuleset",
    re.IGNORECASE,
)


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
            return block(
                RULE, f"the command can't be read with confidence ({e.reason}) and it may run gh", UNREADABLE_FIX
            )
        return None
    for cmd in commands:
        code = inline_code(cmd)
        if code is not None and mentions(code, {"gh"}):
            return block(RULE, "inline code that runs gh can't be checked", "run gh in the shell itself")
        gh = parse_gh(cmd)
        reason = _reason(gh) if gh is not None else None
        if reason:
            return block(RULE, reason, FIX)
    return None
