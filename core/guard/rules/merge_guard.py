"""R-MERGE (section 05, when C2 = person): agents never merge a pull request, approve one, or change
branch protection or rulesets, through `gh` or the GitHub API. Server-side branch protection is the
other half: this guard only gives fast feedback.

Where GitHub's automatic checks don't run (R086, config.toml [merge] github_checks = false) these ways are closed
whatever C2 says: `make merge` is the only door. When C2 = person it is the owner's, and every spelling of it is
refused too: the make target, its script (wrappers/owner_merge.py) by any path, a copy or a link of it, code that runs
either, and a detached terminal (screen, tmux, at) told to. When agents merge ([merge] agents), an agent runs it in
one plain spelling, `make merge PR=12`, and the script stops at what waits for the owner. For the owner's yes in chat
the command names the decisions and the commit that holds them (`DECISIONS=0012 COMMIT=<sha>`), and this hook reads
the yes in the session's transcript first (ask_gate.merge_unsaid). Every other spelling stays refused: one that hides
the agent, or opens a terminal, could type the owner's yes. This is a fence, not a wall (spec 05, R086): it can't see
into a script file the agent wrote, nor know what it types into a terminal it opened earlier."""

from __future__ import annotations

import fnmatch
import re

from guard import paths
from guard.config import Config
from guard.ghargs import ApiCall, GhCall, parse_api, parse_gh
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules.ask_gate import merge_unsaid
from guard.rules.common import UNREADABLE_FIX, WHERE, NoCommand, bash_text, no_command
from guard.shell import AWKS, Command, Unparseable, inline_code, may_run, mentions, program, split_commands

RULE = "R-MERGE"
FIX = "leave it to the owner: open the pull request, and a person merges it once the checks pass"
UNCHECKED = (  # R086: what to do where GitHub's checks don't run
    "leave it to the owner: run make verify-full, put its summary in the pull request, and give the owner this one "
    "command for their own terminal: git switch main && git pull --ff-only && make merge PR=<number>"
)
AGENTS = (  # and where agents merge there
    "run make verify-full, put its summary in the pull request, then run this and nothing around it, in the background "
    "(it takes minutes): git switch main && git pull --ff-only && make merge PR=<number>. It merges what needs nobody, "
    "and otherwise prints the few lines to give the owner"
)
_GIVEN = {"PR": r"[1-9][0-9]{0,9}", "DECISIONS": r"[0-9]{4,}(?:,[0-9]{4,})*", "COMMIT": r"[0-9a-f]{40}|[0-9a-f]{64}"}
_SHELLS_OWN = frozenset({"export", "declare", "typeset", "readonly", "local", "set", "alias", "source", ".", "eval"})
MAKE = frozenset({"make", "gmake"})
GOAL = "merge"
SCRIPT = "owner_merge"
_SCRIPT_WORD = re.compile(rf"(?:^|[/.=]){SCRIPT}(?:\.pyc?)?$", re.IGNORECASE)
# Programs that only show or check a file, or record an edit of it: naming the script there runs nothing.
_SHOWS = frozenset(
    {"cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "ls", "stat", "file", "less", "more", "diff", "echo"}
    | {"printf", "git", "gh", "nl", "shasum", "ruff", "pyright"}
)
_LINTERS = frozenset({"ruff", "pyright"})  # also as `uv run ruff`
# What runs a command somewhere this session's end doesn't reach, and where no agent is seen above it.
_TERMINALS = frozenset({"screen", "tmux", "zellij", "byobu", "dtach", "abduco", "at", "batch"})
_GIT_RUNS = frozenset({"bisect", "rebase", "submodule", "filter-branch"})  # git commands that take a command to run
# `make … merge` as a command on one line, in text that isn't read as a shell command. Between the two only options
# and variables, or any words when there is a PR= too; after it nothing that makes it prose ("make lists merge into").
_SEP = r"""(?:[ \t]+|["'][ \t]*,[ \t]*["'])"""
_OPTION = rf"""(?:-[^\s"']*(?:{_SEP}[./][^\s"']*)?|[A-Za-z_.]\w*:?=[^\s"']*)"""
_WORDS = rf"""(?:{_SEP}[^\s"',;&|()]+){{0,12}}?"""
_MAKE_MERGE = re.compile(
    rf"""(?<![\w.-])g?make(?:{_SEP}{_OPTION})*{_SEP}{GOAL}(?=[ \t]*(?:$|[;&|<>)\]"'`\\#])|{_SEP}{_OPTION})"""
    rf"""|(?<![\w.-])g?make{_WORDS}{_SEP}{GOAL}{_WORDS}{_SEP}PR="""
    rf"""|(?<![\w.-])g?make{_WORDS}{_SEP}PR=[^\s"']*{_WORDS}{_SEP}{GOAL}(?![\w-])"""
    r"""|\.DEFAULT_GOAL[ \t]*:?=[ \t]*merge(?![\w-])""",
    re.IGNORECASE | re.MULTILINE,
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
    if not cmd.argv:
        return None
    words = cmd.argv
    name = program(words[0])
    if any(program(w) in _TERMINALS for w in words) and name not in _SHOWS:
        said = " ".join([*words, *(target for _, target in cmd.redirects)])
        typed = "".join(words)  # tmux send-keys 'make mer' 'ge PR=12'
        if SCRIPT in said.lower() or (mentions(said, MAKE) and GOAL in said) or re.search(r"make\s*merge", typed):
            return "a detached terminal that runs the owner's `make merge`"
    if name == "git" and _GIT_RUNS & set(words) and _says_merge(" ".join(words)):
        return "git running the owner's `make merge`"
    if name in _SHOWS or [program(w) for w in words[:2]] == ["uv", "run"] and program("".join(words[2:3])) in _LINTERS:
        return None
    if name in AWKS | {"sed"} and not _edits(words) and inline_code(cmd) is None:
        # naming the script as the file it reads runs nothing; its own program may (GNU sed's `e`)
        return (
            "a program that runs the owner's `make merge`" if any(" " in w and _says_merge(w) for w in words) else None
        )
    if any(program(w) in MAKE for w in words) and (GOAL in words or any(w.startswith(".DEFAULT_GOAL") for w in words)):
        return "`make merge` is the owner's"
    if any(_is_script(w) for w in words) and not any(w.endswith("accept_edit.py") for w in words):
        return f"{SCRIPT}.py is the owner's"
    code = inline_code(cmd)
    if code is not None and _says_merge(code):
        return "code that runs the owner's `make merge`"
    return None


def _edits(words: list[str]) -> bool:
    return any(w.startswith(("-i", "--in-place")) for w in words)


def _says_merge(text: str) -> bool:
    return SCRIPT in text.lower() or _MAKE_MERGE.search(text.replace("\\\n", " ")) is not None


def _plainly(cmd: Command) -> dict[str, str] | None:
    """What `make merge PR=12`, or that with DECISIONS= and COMMIT=, gives; None for any other spelling."""
    if cmd.argv[:1] != ["make"] or cmd.env or cmd.unknown or cmd.open_args or cmd.argv.count(GOAL) != 1:
        return None
    given: dict[str, str] = {}
    for word in cmd.argv[1:]:
        name, _, value = word.partition("=")
        if word == GOAL:
            continue
        if name not in _GIVEN or name in given or not re.fullmatch(_GIVEN[name], value):
            return None
        given[name] = value
    return given if "PR" in given and ("DECISIONS" in given) == ("COMMIT" in given) else None


def _changes_what_runs(cmd: Command) -> bool:
    """Whether a command beside `make merge` changes what it finds: a variable set for what follows (PATH, MAKEFLAGS),
    an alias, a file read into the shell."""
    return not cmd.argv and bool(cmd.env) or bool(cmd.argv) and program(cmd.argv[0]) in _SHELLS_OWN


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
    agents = cfg.merge.agents
    owners_only = AGENTS if agents else UNCHECKED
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
                f"the command can't be read with confidence ({e.reason}) and it may run `make merge`", owners_only
            )
        return None
    fix = owners_only if unchecked else FIX
    if unchecked and _says_merge(text) and any(program(c.argv[0]) in _TERMINALS for c in commands if c.argv):
        return block("a detached terminal near the owner's `make merge`: only they run it, in their own", owners_only)
    bound = paths.bind(commands) if unchecked else []
    for cmd in bound:
        owners = _owners_merge(cmd)
        if not owners:
            continue
        given = _plainly(cmd) if agents else None
        if not agents:
            return block(f"{owners}: only they merge, in their own terminal, and no agent runs it", owners_only)
        if given is None or any(_changes_what_runs(other) for other in bound if other is not cmd):
            return block(f"{owners} in this spelling: an agent runs only `make merge PR=<number>` itself", owners_only)
        if "COMMIT" in given and agents != "agent":
            return block("a decision here waits for the owner, whatever they said in chat: C2 says so", owners_only)
        unsaid = merge_unsaid(call, cfg, cmd, given) if "COMMIT" in given else None
        if unsaid is not None:
            return unsaid
    for cmd in commands:
        code = inline_code(cmd)
        if code is not None and mentions(code, {"gh"}):
            return block("inline code that runs gh can't be checked", "run gh in the shell itself")
        gh = parse_gh(cmd)
        reason = _reason(gh) if gh is not None else None
        if reason:
            return block(reason, fix)
    return None
