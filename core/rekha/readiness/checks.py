"""The stack-neutral readiness checks: what any repo shows by its files alone (docs/plans/v0.1/readiness.md).

Each check reads a few files through `Folder` and returns its findings ([] is a pass). It writes nothing and runs
nothing. The only stack knowledge here is STACKS: which files name a stack, and each manifest's lockfiles.
"""

from __future__ import annotations

import fnmatch
import json
import posixpath
import re
import shlex
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from rekha.readiness.files import Folder, as_text, safe_path
from rekha.readiness.report import Finding, Status, plain

CheckFn = Callable[[Folder], list[Finding]]


@dataclass(frozen=True)
class Check:
    id: str
    area: str
    level: int | None  # None: information only, never part of a level
    fn: CheckFn


CHECKS: list[Check] = []


def check(id_: str, area: str, level: int | None) -> Callable[[CheckFn], CheckFn]:
    def register(fn: CheckFn) -> CheckFn:
        CHECKS.append(Check(id_, area, level, fn))
        return fn

    return register


def finding(c: str, status: Status, what: str, where: str, fix: str, *, info: bool = False) -> Finding:
    """A finding of check `c`, at its level; `info=True` for a line that is never part of a level."""
    found = next(x for x in CHECKS if x.id == c)
    return Finding(c, found.area, None if info else found.level, status, what, where, fix)


def late(c: str, before: str) -> Finding:
    """Check `c` ran out of the score's time inside its own work (each check asks the time at every file, line or
    name it reads, so none runs on past the budget by more than one of those)."""
    return finding(
        c,
        "unknown",
        f"the score ran out of time before it {before}",
        "the whole repo",
        "score it again; if it runs out again, the repo is too big to score in one go",
    )


# --- the stacks, by their files --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class StackKind:
    name: str
    manifests: tuple[str, ...]
    locks: dict[str, tuple[str, ...]]  # manifest -> its lockfiles (beside it, or in a folder above: a workspace)


STACKS = (
    StackKind(
        "JavaScript",
        ("package.json",),
        {
            "package.json": (
                "package-lock.json",
                "npm-shrinkwrap.json",
                "pnpm-lock.yaml",
                "yarn.lock",
                "bun.lock",
                "bun.lockb",
            )
        },
    ),
    StackKind(
        "Python",
        ("pyproject.toml", "requirements.txt", "Pipfile", "setup.py"),
        {
            "pyproject.toml": ("uv.lock", "poetry.lock", "pdm.lock", "pylock.toml", "Pipfile.lock"),
            "Pipfile": ("Pipfile.lock",),
        },
    ),
    StackKind("Go", ("go.mod",), {"go.mod": ("go.sum",)}),
    StackKind("Rust", ("Cargo.toml",), {"Cargo.toml": ("Cargo.lock",)}),
    StackKind("Ruby", ("Gemfile",), {"Gemfile": ("Gemfile.lock",)}),
    StackKind("PHP", ("composer.json",), {"composer.json": ("composer.lock",)}),
    StackKind("Java", ("pom.xml", "build.gradle", "build.gradle.kts"), {}),
)
# What a stack with no pack leaves unchecked: the pack's part.
PACK_PART = [
    "its lint and type settings",
    "its test runner's settings",
    "its module boundaries",
    "known holes in its packages",
]
# Never where a stack's manifests are looked for: installed, vendored, or made-up repos for tests and examples.
NOT_A_PROJECT = {"node_modules", "vendor", "third_party", "fixtures", "testdata", "examples", ".git"}
MAX_DEPTH = 2  # folders above a manifest that is still the project's own (packages/web/package.json)


def manifests(folder: Folder) -> tuple[list[tuple[StackKind, str]], bool]:
    """(stack, path) for every manifest the project holds, by path; and True when the time ran out before every one
    was read (a `pyproject.toml` is read to see whether it names packages)."""
    names = {m: kind for kind in STACKS for m in kind.manifests}
    out = []
    for rel in folder.paths:
        parts = rel.split("/")
        if len(parts) - 1 > MAX_DEPTH or NOT_A_PROJECT & set(parts[:-1]) or parts[-1] not in names:
            continue
        kind = names[parts[-1]]
        if parts[-1] == "pyproject.toml":
            if folder.out_of_time():
                return out, True
            if not re.search(r"(?m)^\[(project|tool\.poetry)\]", folder.text(rel) or ""):
                continue  # a pyproject.toml that only holds tools' settings names no packages
        out.append((kind, rel))
    return out, False


# --- reading a few kinds of file --------------------------------------------------------------------------------------


def json_of(folder: Folder, rel: str) -> object:
    """A JSON file's value, or None when it isn't there or can't be read (deeply nested JSON included)."""
    try:
        return json.loads(folder.text(rel) or "") if folder.has(rel) else None
    except (ValueError, RecursionError):
        return None


def package_json(folder: Folder) -> dict[str, object]:
    found = json_of(folder, "package.json")
    return found if isinstance(found, dict) else {}


def strip_comment(line: str) -> str:
    """A YAML line without its comment: `#` at the start or after a space."""
    m = re.search(r"(?:^|\s)#", line)
    return line[: m.start()] if m else line


def gitignore_lines(folder: Folder) -> list[str]:
    return (folder.text(".gitignore") or "").splitlines() if folder.has(".gitignore") else []


MAX_IGNORE_PATTERNS = 5_000  # different lines of .gitignore; past that, what it ignores is "couldn't be checked"


class Ignored:
    """The root .gitignore, read once: whether it ignores a file (or, with folder=True, a folder) of a name at the
    root. The last line that matches wins, so of two same lines only the later is kept, and each name is worked out
    once. Only the root file is read; a folder's own .gitignore and global ones are not. With more than
    MAX_IGNORE_PATTERNS different lines `too_long` is set and nothing is matched: a check then says it couldn't tell."""

    def __init__(self, lines: list[str]):
        rules: dict[tuple[bool, bool, str], None] = {}
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            negated = line.startswith("!")
            pattern = (line[1:] if negated else line).removeprefix("/").removeprefix("**/")
            key = (negated, pattern.endswith("/"), pattern.rstrip("/"))
            rules.pop(key, None)
            rules[key] = None
        self.too_long = len(rules) > MAX_IGNORE_PATTERNS
        self._rules = [] if self.too_long else [(n, d, re.compile(fnmatch.translate(p))) for n, d, p in rules]
        self._known: dict[tuple[str, bool], bool] = {}

    def __call__(self, name: str, *, folder: bool = False) -> bool:
        if (name, folder) not in self._known:
            hit = next((r for r in reversed(self._rules) if (folder or not r[1]) and r[2].match(name)), None)
            self._known[(name, folder)] = hit is not None and not hit[0]
        return self._known[(name, folder)]


# --- level 1: guarded ------------------------------------------------------------------------------------------------

AGENTS, CLAUDE, CLAUDE_DIR, SETTINGS = "AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", ".claude/settings.json"
CLAUDE_FILES = (CLAUDE, CLAUDE_DIR)  # the project's instructions, as Claude Code reads them
INSTRUCTIONS = (AGENTS, *CLAUDE_FILES)
ADOPT = "(`/rekha:adopt` writes this)"
IMPORT = re.compile(r"(?<![\w`])@([^\s`]+)")
MAX_IMPORT_DEPTH = 5  # Claude Code follows imports five deep
MAX_IMPORTED = 200  # files brought in by imports, all together
MAX_IMPORT_TEXT = 4 * 1024 * 1024  # characters read, all together


def instructions_text(folder: Folder, rel: str) -> tuple[str, set[str], str | None]:
    """The instructions a file gives once its `@path` imports are read in (as Claude Code does, five deep), without
    the import lines themselves; the files it brought in; and why the reading stopped short ("time", or "size" past
    MAX_IMPORTED files or MAX_IMPORT_TEXT characters), or None. Each file is read once, nearest first, so files that
    import each other are no more work than files read one by one."""
    parts: list[str] = []
    brought: set[str] = set()
    queue = deque([(rel, 0)])
    total = 0
    while queue:
        here, depth = queue.popleft()
        if folder.out_of_time():
            return "\n".join(parts), brought, "time"
        text = (folder.text(here) or "") if folder.has(here) else ""
        total += len(text)
        if total > MAX_IMPORT_TEXT:
            return "\n".join(parts), brought, "size"
        parts.append(IMPORT.sub("", text))
        if depth >= MAX_IMPORT_DEPTH:
            continue
        for target in dict.fromkeys(IMPORT.findall(text)):
            path = posixpath.normpath(posixpath.join(posixpath.dirname(here), target))
            if path == rel or path in brought or not safe_path(path) or not folder.has(path):
                continue
            if len(brought) >= MAX_IMPORTED:
                return "\n".join(parts), brought, "size"
            brought.add(path)
            queue.append((path, depth + 1))
    return "\n".join(parts), brought, None


def _unread(c: str, why: str | None) -> Finding:
    if why == "time":
        return late(c, "read every file the instructions bring in")
    return finding(
        c,
        "unknown",
        f"the instructions bring in more than can be read here ({MAX_IMPORTED} files or "
        f"{MAX_IMPORT_TEXT // 2**20} MiB of text), so what they say is unknown",
        CLAUDE,
        "check the `@` imports by hand: an import that brings in itself, or a great many files, is a mistake",
    )


@check("guards.instructions", "guards", 1)
def instructions(folder: Folder) -> list[Finding]:
    stopped = None
    for name in INSTRUCTIONS:
        if folder.has(name):
            text, _, why = instructions_text(folder, name)
            if text.strip():
                return []
            stopped = stopped or why
    if stopped:
        return [_unread("guards.instructions", stopped)]
    return [
        finding(
            "guards.instructions",
            "fail",
            "no agent instructions: an agent starts each session knowing nothing about this repo",
            "AGENTS.md, CLAUDE.md",
            "add an AGENTS.md (what the product is, how to run its checks, what never to do) and a CLAUDE.md that "
            "holds the one line `@AGENTS.md`",
        )
    ]


@check("guards.claude-reads", "guards", 1)
def claude_reads(folder: Folder) -> list[Finding]:
    if not folder.has(AGENTS):
        return [finding("guards.claude-reads", "na", "there is no AGENTS.md", AGENTS, "nothing to do")]
    claude = [n for n in CLAUDE_FILES if folder.has(n)]
    if not claude:
        return [
            finding(
                "guards.claude-reads",
                "fail",
                "Claude Code reads CLAUDE.md, not AGENTS.md, so the instructions never reach it",
                CLAUDE,
                "add a CLAUDE.md that holds the one line `@AGENTS.md`",
            )
        ]
    stopped = None
    for name in claude:
        _, brought, why = instructions_text(folder, name)
        if AGENTS in brought:
            return []
        stopped = stopped or why
    if stopped:
        return [_unread("guards.claude-reads", stopped)]
    return [
        finding(
            "guards.claude-reads",
            "info",
            "CLAUDE.md doesn't bring in AGENTS.md, so Claude Code reads only CLAUDE.md",
            claude[0],
            "put the line `@AGENTS.md` in CLAUDE.md, unless CLAUDE.md says everything itself",
        )
    ]


def _settings(folder: Folder, id_: str, so: str, fix: str) -> tuple[dict[str, object] | None, list[Finding]]:
    if not folder.has(SETTINGS):
        return None, [finding(id_, "fail", f"no Claude Code settings in git, so {so}", SETTINGS, fix)]
    data = json_of(folder, SETTINGS)
    if not isinstance(data, dict):
        return None, [
            finding(id_, "fail", "the Claude Code settings can't be read as JSON", SETTINGS, "correct the JSON")
        ]
    return data, []


def _read_denied(rules: object) -> list[str]:
    """The path patterns of `Read(…)` deny rules (a bare `Read` denies every file: `*`)."""
    out = []
    for rule in rules if isinstance(rules, list) else []:
        if rule == "Read":
            out.append("*")
        elif isinstance(rule, str) and (m := re.fullmatch(r"Read\((.+)\)", rule.strip())):
            out.append(m.group(1).strip().removeprefix("./").removeprefix("/").removeprefix("**/"))
    return out


def _covers(patterns: list[str], *names: str) -> bool:
    return all(any(fnmatch.fnmatchcase(name, p) for p in patterns) for name in names)


@check("guards.deny-secrets", "guards", 1)
def deny_secrets(folder: Folder) -> list[Finding]:
    data, out = _settings(
        folder,
        "guards.deny-secrets",
        "nothing stops an agent reading .env files",
        f'commit a {SETTINGS} whose permissions.deny holds "Read(./.env)" and "Read(./.env.*)"',
    )
    if data is None:
        return out
    permissions = data.get("permissions")
    denied = _read_denied(permissions.get("deny") if isinstance(permissions, dict) else None)
    if _covers(denied, ".env") and _covers(denied, ".env.local", ".env.production"):
        return []
    return [
        finding(
            "guards.deny-secrets",
            "fail",
            "agents may read .env files: the settings' Read deny rules don't cover both .env and .env.*",
            SETTINGS,
            'add "Read(./.env)" and "Read(./.env.*)" to permissions.deny',
        )
    ]


@check("guards.agent-hooks", "guards", 1)
def agent_hooks(folder: Folder) -> list[Finding]:
    data, out = _settings(
        folder,
        "guards.agent-hooks",
        "no check runs before an agent's edit or command",
        f"commit a {SETTINGS} with a PreToolUse hook that stops force-pushes, --no-verify and commits to main {ADOPT}",
    )
    if data is None:
        return out
    hooks = data.get("hooks")
    entries = hooks.get("PreToolUse") if isinstance(hooks, dict) else None
    commands: list[object] = []
    for e in entries if isinstance(entries, list) else []:
        inner = e.get("hooks") if isinstance(e, dict) else None
        commands += [h.get("command") for h in (inner if isinstance(inner, list) else []) if isinstance(h, dict)]
    if any(isinstance(c, str) and c.strip() for c in commands):
        return []
    return [
        finding(
            "guards.agent-hooks",
            "fail",
            "no check runs before an agent's edit or command (no PreToolUse hook with a command)",
            SETTINGS,
            f"add a PreToolUse hook that stops force-pushes, --no-verify and commits to main {ADOPT}",
        )
    ]


COMMIT_HOOKS = (
    ".pre-commit-config.yaml",
    ".pre-commit-config.yml",
    "lefthook.yml",
    ".lefthook.yml",
    "lefthook.yaml",
    ".lefthook.yaml",
)


@check("guards.commit-hooks", "guards", 1)
def commit_hooks(folder: Folder) -> list[Finding]:
    if any(folder.has(n) for n in COMMIT_HOOKS):
        return []
    if any(r.startswith((".husky/", ".githooks/")) and not r.startswith(".husky/_/") for r in folder.paths):
        return []
    package = package_json(folder)
    husky = package.get("husky")
    if (isinstance(husky, dict) and husky.get("hooks")) or package.get("simple-git-hooks"):
        return []
    return [
        finding(
            "guards.commit-hooks",
            "fail",
            "no check runs when a commit is made (no pre-commit, husky, lefthook or simple-git-hooks setup in git)",
            ".pre-commit-config.yaml",
            "commit a pre-commit setup that formats, lints and scans for secrets",
        )
    ]


WORKFLOWS = ".github/workflows/"
OTHER_CI = (
    ".gitlab-ci.yml",
    ".circleci/config.yml",
    "azure-pipelines.yml",
    "bitbucket-pipelines.yml",
    "Jenkinsfile",
    ".buildkite/pipeline.yml",
)
ON = re.compile(r"""^(?:on|"on"|'on')[ \t]*:(.*)$""")


def workflows(folder: Folder) -> list[str]:
    return [r for r in folder.starting(WORKFLOWS) if r.endswith((".yml", ".yaml")) and r.count("/") == 2]


MAX_FLOW_LINES = 200  # lines one `on: { ... }` or `on: [ ... ]` may run over
MAX_FLOW = 64 * 1024  # and characters
MAX_CI_LINES = 20_000  # lines of another CI's file read


def _flow_items(flow: str) -> set[str] | None:
    """The top-level keys of a YAML flow mapping (`{push: {branches: [x]}, pull_request: {}}` is push and
    pull_request), or the items of a flow sequence, up to where it closes; None when it doesn't close, or holds
    something this reader can't take (an alias, a tag)."""
    items: list[str] = []
    part, depth, quote = "", 0, ""
    for c in flow:
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c in "[{":
            depth += 1
            if depth == 1:
                continue
        elif c in "]}":
            depth -= 1
            if depth == 0:
                items.append(part)
                break
        elif c == "," and depth == 1:
            items.append(part)
            part = ""
            continue
        part += c
    else:
        return None
    out: set[str] = set()
    for item in (i.strip() for i in items):
        name = item.split(":", 1)[0].strip() if flow.startswith("{") else item
        if name[:1] in ("[", "{", "*", "&", "!"):
            return None
        if name.strip("'\""):
            out.add(name.strip("'\""))
    return out


def events(text: str) -> set[str] | None:
    """The events a GitHub workflow's top-level `on:` names, in any of its three forms (a flow form may run over
    lines; an anchor is passed over). None when `on:` is there in a form this reader can't take (an alias, a tag, a
    flow that doesn't close), or isn't there at all: which events start the workflow is then unknown. Nothing else
    is read."""
    lines = text.removeprefix("\ufeff").splitlines()
    for n, raw in enumerate(lines):
        m = ON.match(raw)
        if not m:
            continue
        rest = re.sub(r"^&\S*\s*", "", strip_comment(m.group(1)).strip())
        if rest[:1] in ("*", "!", "|", ">"):
            return None
        if rest[:1] in ("[", "{"):
            more = (strip_comment(line).strip() for line in lines[n + 1 : n + 1 + MAX_FLOW_LINES])
            return _flow_items(" ".join([rest, *more])[:MAX_FLOW])
        if rest:
            return {rest.strip("'\"")}
        out: set[str] = set()
        child: int | None = None
        for line in lines[n + 1 :]:
            body = strip_comment(line)
            if not body.strip():
                continue
            indent = len(body) - len(body.lstrip())
            if indent == 0:
                break
            child = indent if child is None else child
            if indent != child:
                continue
            item = body.strip()
            if item.startswith("- "):
                out.add(item[2:].strip().strip("'\""))
            elif km := re.match(r"['\"]?([\w-]+)['\"]?\s*:", item):
                out.add(km.group(1))
            elif item.startswith(("*", "<<")):
                return None
        return out
    return None  # no top-level `on:` (JSON, `true:`, an empty file): GitHub wouldn't run it as written here


class Workflows(NamedTuple):
    on_pr: list[str]  # GitHub workflows run on pull requests, and any other CI's file
    unsure: list[str]  # workflows whose `on:` can't be read here
    late: bool  # the time ran out before every workflow was read


def pr_workflows(folder: Folder) -> Workflows:
    """GitHub workflows whose `on:` has `pull_request` (`pull_request_target` runs the base branch's code, so it
    tests no change), and any other CI's file (its triggers aren't read); the workflows whose `on:` can't be read
    here; and whether the time ran out first (it is asked before each workflow is read)."""
    on_pr: list[str] = []
    unsure: list[str] = []
    late = False
    for rel in workflows(folder):
        if folder.out_of_time():
            late = True
            break
        found = events(folder.text(rel) or "")
        if found is None:
            unsure.append(rel)
        elif "pull_request" in found:
            on_pr.append(rel)
    return Workflows(on_pr + [n for n in OTHER_CI if folder.has(n)], unsure, late)


@check("guards.ci", "guards", 1)
def ci(folder: Folder) -> list[Finding]:
    on_pr, unsure, ran_out = pr_workflows(folder)
    if on_pr:
        return []
    if ran_out:
        return [late("guards.ci", "read every workflow")]
    if unsure:
        return [
            finding(
                "guards.ci",
                "unknown",
                "a workflow's `on:` is written in a way this score can't read, so whether CI runs on pull requests "
                "is unknown",
                unsure[0],
                "write its `on:` out in full (no `*alias`), or check by hand that it runs on pull requests",
            )
        ]
    what = (
        "CI runs, but not on pull requests, so a change reaches main unchecked"
        if workflows(folder)
        else "no CI: nothing checks a change on a server before it reaches main"
    )
    return [
        finding(
            "guards.ci",
            "fail",
            what,
            WORKFLOWS,
            "add a GitHub workflow that runs the tests `on: pull_request`, then make it required for main",
        )
    ]


EXAMPLES = (".example", ".sample", ".template", ".dist")
DOCS = (".md", ".txt", ".rst", ".adoc")


def environment_file(rel: str) -> bool:
    """`.env`, `.env.production`, `.env.d/prod`, `.envs/.production/db`, `prod.env` (as `make health` counts them), but
    not a copy kept as an example (`.env.example`, `.sample`, `.template`, `.dist`), which holds names and no values,
    nor a document (`.envs/README.md`), nor direnv's `.envrc` (information: `direnv`)."""
    parts = rel.lower().split("/")
    name = parts[-1]
    if name.endswith(EXAMPLES + DOCS) or name.startswith("readme") or name == ".envrc":
        return False
    return any(p.startswith(".env") for p in parts) or name.endswith(".env")


def _cant_tell(folder: Folder, id_: str, what: str) -> Finding:
    return finding(
        id_,
        "unknown",
        f"git's list of files couldn't be read ({folder.tracked.error}), so {what}",
        ".git/index",
        "check it by hand: this kind of index can't be read by the score",
    )


@check("security.env-files", "security", 1)
def env_files(folder: Folder) -> list[Finding]:
    found = [r for r in folder.paths if environment_file(r)]
    direnv = [r for r in folder.paths if r.lower().split("/")[-1] == ".envrc"]
    if not folder.tracked.is_git:
        return []  # without git nothing is committed; .gitignore is checked on its own
    if folder.tracked.error is not None:
        if found or direnv:
            return [_cant_tell(folder, "security.env-files", "whether an environment file is in git is unknown")]
        return []
    out = [
        finding(
            "security.env-files",
            "fail",
            "an environment file is in git, where every agent and everyone with the repo can read it",
            rel,
            f"run `git rm --cached -- {shlex.quote(plain(rel))}`, commit, and replace every key it held: the history "
            "still has it",
        )
        for rel in found
    ]
    out += [
        finding(
            "security.env-files",
            "info",
            "direnv's settings are in git; they often set a key, which every agent would then read",
            rel,
            "keep keys out of it: have it load a file git ignores (`dotenv_if_exists .env.local`)",
            info=True,
        )
        for rel in direnv
    ]
    return out


def _long_gitignore(c: str, what: str) -> Finding:
    return finding(
        c,
        "unknown",
        f".gitignore has more than {MAX_IGNORE_PATTERNS} different lines, so {what} is unknown",
        ".gitignore",
        "check it by hand, or cut .gitignore down (a pattern such as `*.log` stands for many lines)",
    )


@check("security.env-ignored", "security", 1)
def env_ignored(folder: Folder) -> list[Finding]:
    ignored = Ignored(gitignore_lines(folder))
    if ignored.too_long:
        return [_long_gitignore("security.env-ignored", "whether it keeps .env files out")]
    if ignored(".env") and ignored(".env.local"):
        return []
    return [
        finding(
            "security.env-ignored",
            "fail",
            "git would take a .env file: .gitignore doesn't keep .env files out",
            ".gitignore",
            "add the lines `.env` and `.env.*` to .gitignore (and `!.env.example` to keep an example)",
        )
    ]


# Secrets with a known shape. Only the kind and the line are ever shown, never the value.
SECRETS = (
    ("a private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----")),
    ("a cloud access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a cloud secret key", re.compile(r"(?i:secret_?access_?key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+]{40}"
                                      r"(?![A-Za-z0-9/+])")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})")),
    ("a GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}")),
    ("a Slack token", re.compile(r"\b(?:xox[abposr]|xapp)-[A-Za-z0-9-]{10,}")),
    ("a Slack address that takes messages", re.compile(r"hooks\.slack\.com/services/T\w+/B\w+/\w{20,}")),
    ("a live payments key", re.compile(r"\b(?:[rs]k_live_[A-Za-z0-9]{20,}|whsec_[A-Za-z0-9+/]{24,})")),
    ("a Google API key", re.compile(r"\b(?:AIza[0-9A-Za-z_\-]{35}\b|GOCSPX-[A-Za-z0-9_\-]{20,})")),
    ("an AI provider key", re.compile(r"\b(?:sk-(?:ant-|proj-|svcacct-|admin-)[A-Za-z0-9_\-]{20,}"
                                      r"|sk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}|hf_[A-Za-z]{30,})")),
    ("a package registry token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("a mail service key", re.compile(r"\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{32,}")),
    ("a shop or host token", re.compile(r"\b(?:shp(?:at|ca|pa|ss)_[a-f0-9]{32}|dop_v1_[a-f0-9]{64})\b")),
    # An address of another machine (its name has a dot) with a real password in it, not `${PASSWORD}` or `password`.
    ("an address with its password", re.compile(
        r"\b[a-z][a-z0-9+]*://[^\s:/@'\"]*:(?!(?i:pass|pw|secret|your|change|example|x{3}|\*))(?![^@\s]*[${<%{])[^\s@/'\"]{6,}"
        r"@(?!127\.|0\.0\.|10\.|192\.168\.|host\.docker|[^\s/:'\"]*\.(?:local|test|invalid|localhost|internal)\b|[^\s/:'\"]*example\.)"
        r"[\w-]+\.[\w.-]+")),
)  # fmt: skip
MAX_SCANNED = 20_000  # files read for secrets
MAX_SCANNED_BYTES = 200 * 1024 * 1024  # and bytes, all together (each file's first MAX_READ bytes)


@check("security.secrets", "security", 1)
def secrets(folder: Folder) -> list[Finding]:
    """Every tracked file's first MAX_READ bytes, read once and not kept; at most MAX_SCANNED files and
    MAX_SCANNED_BYTES bytes. A scan cut short (by those or by the time) can't say there is none: `unknown`."""
    out: list[Finding] = []
    files = size = 0
    for rel in folder.paths:
        if files >= MAX_SCANNED or size >= MAX_SCANNED_BYTES or folder.out_of_time():
            why = "time" if folder.out_of_time() else f"{files} files"
            note = f"The secret scan stopped after {files} files (its limit of {why}), so the rest weren't read."
            folder.notes.append(note)
            out.append(
                finding(
                    "security.secrets",
                    "unknown",
                    f"the secret scan stopped after {files} files, so a key in the rest would go unseen",
                    "the files after them",
                    "run a full secret scanner (gitleaks) over the repo",
                )
            )
            break
        data = folder.data(rel)
        text = as_text(data)
        if data is None or text is None:
            continue
        files += 1
        size += len(data)
        for n, line in enumerate(text.splitlines(), 1):
            kind = next((name for name, pattern in SECRETS if pattern.search(line)), None)
            if kind is not None:
                out.append(_secret(folder, rel, n, kind))
    return out


def _secret(folder: Folder, rel: str, n: int, kind: str) -> Finding:
    if folder.tracked.is_git and folder.tracked.error is not None:
        return _cant_tell(folder, "security.secrets", f"whether {kind} in the folder is in git is unknown")
    where = "in git" if folder.knows_git else "in the folder"
    return finding(
        "security.secrets",
        "fail",
        f"what looks like {kind} is {where}",
        f"{rel}:{n}",
        "take it out (read it from the environment instead) and replace the key: the history still has it",
    )


# --- level 2: verified (wired: nothing is run) -----------------------------------------------------------------------

TARGET = re.compile(r"(?m)^(test|tests|verify|check)\s*:(?!=)")
JUST = re.compile(r"(?m)^(test|tests|verify|check)\b[^:\n]*:(?!=)")
TASK = re.compile(r"(?m)^\s{2}(test|tests|verify|check):\s*$")
NPM_PLACEHOLDER = "no test specified"
PYTEST_CONFIG = re.compile(r"(?m)^\[(tool\.pytest(\.ini_options)?|tool:pytest|pytest)\]")


@check("verify.test-command", "verify", 2)
def test_command(folder: Folder) -> list[Finding]:
    for name in ("Makefile", "makefile", "GNUmakefile"):
        if folder.has(name) and TARGET.search(folder.text(name) or ""):
            return []
    for name in ("justfile", "Justfile", ".justfile"):
        if folder.has(name) and JUST.search(folder.text(name) or ""):
            return []
    for name in ("Taskfile.yml", "Taskfile.yaml"):
        if folder.has(name) and TASK.search(folder.text(name) or ""):
            return []
    scripts = package_json(folder).get("scripts")
    test = scripts.get("test") if isinstance(scripts, dict) else None
    if isinstance(test, str) and test.strip() and NPM_PLACEHOLDER not in test:
        return []
    # A stack whose own tool runs every test by one command: `go test ./...`, `cargo test`, pytest with its settings.
    if folder.has("go.mod") or folder.has("Cargo.toml") or folder.has("tox.ini") or folder.has("noxfile.py"):
        return []
    if folder.has("pytest.ini") or any(
        folder.has(n) and PYTEST_CONFIG.search(folder.text(n) or "") for n in ("pyproject.toml", "setup.cfg")
    ):
        return []
    return [
        finding(
            "verify.test-command",
            "fail",
            "no one command runs the tests, so an agent has to guess how to check its work",
            "Makefile, package.json",
            "add a `test` target to a Makefile (or a real `test` script to package.json) that runs every test",
        )
    ]


def commands(text: str) -> list[str]:
    """The commands a GitHub workflow runs: each `run:` line, and the lines of a `run: |` or `run: >` block."""
    out: list[str] = []
    block_indent: int | None = None
    for raw in text.splitlines():
        indent = len(raw) - len(raw.lstrip())
        stripped = raw.strip()
        if block_indent is not None:
            if not stripped or indent > block_indent:
                out.append(stripped)
                continue
            block_indent = None
        m = re.match(r"(?:-\s+)?run:\s*(.*)$", stripped)
        if m:
            rest = strip_comment(m.group(1)).strip()
            if re.fullmatch(r"[|>](?:[1-9]?[+-]?|[+-][1-9])", rest):  # `|`, `>-`, `|2`, `|+2`: a block follows
                block_indent = indent
            else:
                out.append(rest)
    return [c for c in out if c and not c.startswith("#")]


# What runs tests (section 10's addition of R100): a test runner, a task runner's test target, a language's own, a
# script named for the tests. Each step is read as runs the tests (True), known not to (False: an install, a build,
# lint), or can't tell (None: `./deploy.sh` may run them, and nobody can say so from here).
MAX_COMMAND = 10_000  # characters in one command read; a longer one is "can't tell"
RUNNERS = {"pytest", "py.test", "vitest", "jest", "mocha", "ava", "tox", "nox", "rspec", "phpunit", "pest", "karma"}
RUNNERS |= {"unittest"}  # `python -m unittest`
TEST_TARGETS = ("test", "tests", "verify", "check")
# Programs that run another program, and how many words (a service, an image) stand between them and it.
WRAPPERS: tuple[tuple[tuple[str, ...], int], ...] = (
    (("uv", "run"), 0),
    (("poetry", "run"), 0),
    (("pdm", "run"), 0),
    (("pipenv", "run"), 0),
    (("hatch", "run"), 0),
    (("pnpm", "exec"), 0),
    (("pnpm", "dlx"), 0),
    (("npm", "exec"), 0),
    (("yarn", "dlx"), 0),
    (("yarn", "exec"), 0),
    (("bundle", "exec"), 0),
    (("npx",), 0),
    (("bunx",), 0),
    (("xvfb-run",), 0),
    (("sudo",), 0),
    (("env",), 0),
    (("time",), 0),
    (("nice",), 0),
    (("timeout",), 1),
    (("docker", "compose", "run"), 1),
    (("docker", "compose", "exec"), 1),
    (("docker-compose", "run"), 1),
    (("docker-compose", "exec"), 1),
    (("docker", "run"), 1),
    (("docker", "exec"), 1),
)
# Options whose value is the next word (`uv run --group dev pytest`, `pnpm --filter web test`, `make -C api test`).
VALUE_OPTIONS = {
    "--group", "--only-group", "--with", "--extra", "--python", "-p", "--package", "--env-file", "--project",
    "--directory", "--filter", "-F", "--dir", "-C", "--prefix", "-w", "--workspace", "-f", "--file", "-e", "--env",
    "-v", "--volume", "--workdir", "-u", "--user", "--name", "--entrypoint", "--network", "--profile",
    "--project-name", "--project-directory", "--config", "--cwd", "--from",
}  # fmt: skip
SHELLS = {"sh", "bash", "zsh", "dash"}
INTERPRETERS = {"php", "node", "ruby", "perl", *SHELLS}
PYTHON = re.compile(r"python[23]?(?:\.\d+)?")
# A program and the first words after it that run tests; and those that are known not to.
SUBCOMMANDS = {
    "go": ("test",),
    "cargo": ("test", "nextest"),
    "dotnet": ("test",),
    "deno": ("test",),
    "swift": ("test",),
    "mix": ("test",),
    "mvn": ("test", "verify"),
    "mvnw": ("test", "verify"),
    "gradle": ("test", "check"),
    "gradlew": ("test", "check"),
    "playwright": ("test",),
    "cypress": ("run",),
    "hatch": ("test",),
    "rails": ("test", "spec"),
    "rake": ("test", "spec"),
    "manage.py": ("test",),
    "artisan": ("test",),
}
NOT_SUBCOMMANDS = {
    "go": ("build", "vet", "mod", "generate", "install", "fmt", "get"),
    "cargo": ("build", "clippy", "fmt", "check", "install", "doc"),
    "dotnet": ("build", "restore", "publish", "format", "tool"),
    "uv": ("sync", "pip", "venv", "lock", "python", "tool", "build", "export"),
    "poetry": ("install", "lock", "build", "check", "config"),
    "pdm": ("install", "sync", "lock"),
    "pipenv": ("install", "sync"),
    "hatch": ("build", "env", "fmt", "version"),
    "docker": ("build", "push", "pull", "login", "tag", "buildx"),
    "manage.py": ("migrate", "makemigrations", "check", "collectstatic"),
}
PACKAGE_MANAGERS = {"npm", "pnpm", "yarn", "bun"}
NOT_PACKAGE = {"install", "i", "ci", "add", "audit", "publish", "pack", "config", "version", "dedupe", "prune"}
TASK_RUNNERS = {"turbo", "lerna", "nx"}
TASK_WORDS = {"run", "run-many", "affected", "exec"}
NOT_SCRIPT = re.compile(
    r"(?:build|lint|format|fmt|typecheck|type-check|types|prepare|generate|codegen|install|audit|prettier|eslint|tsc"
    r"|setup|deps|clean|docs)(?:[:_-].*)?"
)
NOT_TESTS = {
    "echo", "printf", "test", "[", "cd", "pushd", "popd", "mkdir", "cp", "mv", "rm", "ls", "cat", "export", "set",
    "source", ".", "touch", "chmod", "chown", "ln", "sleep", "true", "false", "exit", "git", "gh", "apt", "apt-get",
    "brew", "curl", "wget", "tar", "unzip", "pip", "pip3", "pipx", "corepack", "nvm", "build", "ruff", "black",
    "isort", "flake8", "mypy", "pyright", "pylint", "eslint", "prettier", "biome", "tsc", "stylelint", "shellcheck",
    "jq", "tee", "grep", "sed", "awk", "which", "date", "pwd",
}  # fmt: skip
INLINE, NODE_TEST = "<inline code>", "<node --test>"  # what `python -c` and `node --test` stand for below
# A script named for the tests: test.sh, run-tests.sh, test_all.py, tests-e2e.sh, script/test. A name that merely
# starts so (test-server.js, test_data_gen.py, test-report-upload.sh) is "can't tell".
TEST_SCRIPT = re.compile(
    r"(?:run[-_]?)?tests?(?:[-_](?:all|unit|e2e|ci|integration))?(?:\.(?:sh|bash|py|js|ts|mjs|ps1))?"
)


def _target(word: str) -> bool:
    return word in TEST_TARGETS or word.startswith(("test:", "test-", "tests:"))


def _base(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def _options(words: list[str], at: int) -> int:
    """The place after the options at `at` (and the values of those in VALUE_OPTIONS)."""
    while at < len(words) and words[at].startswith("-") and words[at] != "-":
        at += 2 if words[at] in VALUE_OPTIONS else 1
    return at


def _positional(words: list[str]) -> list[str]:
    at, out = 0, []
    while at < len(words):
        at = _options(words, at)
        if at < len(words):
            out.append(words[at])
            at += 1
    return out


def _unwrapped(words: list[str], wrapper: tuple[str, ...], skip: int) -> list[str] | None:
    at = 0
    for n, token in enumerate(wrapper):
        at = _options(words, at) if n else at
        if at >= len(words) or (_base(words[at]) if n == 0 else words[at]) != token:
            return None
        at += 1
    for _ in range(skip):
        at = _options(words, at)
        if at >= len(words):
            return None
        at += 1
    return words[_options(words, at) :]


def _script_words(words: list[str]) -> tuple[list[str], bool, str | None]:
    """An interpreter taken off: the script and its words, True when a script was named; or the command `-c` runs."""
    first = _base(words[0])
    at = 1
    if PYTHON.fullmatch(first):
        while at < len(words) and words[at].startswith("-") and words[at] not in ("-m", "-c"):
            at += 2 if words[at] in ("-X", "-W") else 1
        if at < len(words) and words[at] == "-m":
            return words[at + 1 :], False, None
        if at < len(words) and words[at] == "-c":
            return [INLINE], False, None
        return words[at:], True, None
    if first in INTERPRETERS:
        if first == "node" and "--test" in words:
            return [NODE_TEST], False, None
        while at < len(words) and words[at].startswith("-"):
            if first in SHELLS and "c" in words[at].lstrip("-") and not words[at].startswith("--"):
                return [], False, words[at + 1] if at + 1 < len(words) else ""
            at += 1
        return words[at:], True, None
    return words, False, None


def test_step(command: str, depth: int = 0) -> bool | None:
    """Whether one shell line runs tests: True, False (known not to: an install, a build, lint, `echo test`), or
    None (can't tell). Each part between `&&`, `||`, `;` and `|` is read on its own, with its variables, wrappers
    (`uv run`, `npx`, `docker compose run web`) and interpreter (`python manage.py`, `bash scripts/test.sh`) taken
    off; a program is known by its file's name (`vendor/bin/phpunit`). A line over MAX_COMMAND characters is None."""
    if len(command) > MAX_COMMAND or depth > 3:
        return None
    verdicts = []
    for part in re.split(r"&&|\|\||;|\|", command):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        verdicts.append(_part_runs_tests(words, depth))
    if any(v is True for v in verdicts):
        return True
    return False if all(v is False for v in verdicts) else None


def _part_runs_tests(words: list[str], depth: int) -> bool | None:
    script = False
    for _ in range(10):  # wrappers in wrappers, a few deep at most
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]):
            words = words[1:]
        if not words:
            return False
        got = next((w for wrapper, skip in WRAPPERS if (w := _unwrapped(words, wrapper, skip)) is not None), None)
        if got is not None:
            words = got
            continue
        rest, named, inner = _script_words(words)
        if inner is not None:
            return test_step(inner, depth + 1)
        if rest is words:
            break
        words, script = rest, script or named
    if not words:
        return None
    first, rest = _base(words[0]), _positional(words[1:])
    if first in RUNNERS or words[0] == NODE_TEST:
        return True
    if first in SUBCOMMANDS and rest and rest[0] in SUBCOMMANDS[first]:
        return True
    if first in NOT_SUBCOMMANDS and rest and rest[0] in NOT_SUBCOMMANDS[first]:
        return False
    if first in ("make", "just", "task", "mage"):
        if any(_target(w) for w in rest):
            return True
        return False if rest and all(NOT_SCRIPT.fullmatch(w) for w in rest) else None
    if first in PACKAGE_MANAGERS:
        if rest[:1] == ["workspace"]:
            rest = rest[2:]
        elif rest[:1] == ["workspaces"]:
            rest = rest[rest.index("run") :] if "run" in rest else rest[2:]
        if not rest or rest[0] in NOT_PACKAGE:
            return False
        name = rest[1] if rest[0] in ("run", "run-script") and len(rest) > 1 else rest[0]
        if name == "t" or _target(name):
            return True
        return False if NOT_SCRIPT.fullmatch(name) else None
    if first in TASK_RUNNERS:
        targets = [w.rsplit(":", 1)[-1] for w in rest if w not in TASK_WORDS]
        if any(_target(w) for w in targets):
            return True
        return False if targets and all(NOT_SCRIPT.fullmatch(w) for w in targets) else None
    named = script or "/" in words[0]  # a script by its path (`./test`), not a program found on PATH (`test`)
    if first in NOT_TESTS and not named:
        return False
    if named and TEST_SCRIPT.fullmatch(first):
        return True
    return None


def runs_tests(command: str) -> bool:
    """Whether one shell line is known to run tests (test_step is True)."""
    return test_step(command) is True


CALLS = re.compile(r"^\s*uses:\s*['\"]?([^'\"\s#]+)", re.MULTILINE)


@check("verify.ci-tests", "verify", 2)
def ci_tests(folder: Folder) -> list[Finding]:
    """A pull-request workflow (or a reusable one it calls in this repo, one level) has a step that runs the tests.
    A step this score can't read, a workflow in another repo, or an `on:` it can't read is "couldn't tell", never
    a fail: nobody can say from here that the tests don't run."""
    on_pr, unsure, ran_out = pr_workflows(folder)
    elsewhere = cant_tell = False
    for rel in on_pr:
        if folder.out_of_time():
            return [late("verify.ci-tests", "read every pull-request workflow")]
        text = folder.text(rel) or ""
        if not rel.startswith(WORKFLOWS):
            if any(runs_tests(strip_comment(line)) for line in text.splitlines()[:MAX_CI_LINES]):
                return []
            cant_tell = True  # another CI's file isn't read step by step
            continue
        texts = [text]
        for called in CALLS.findall(text):  # a reusable workflow: one level, in this repo only
            if called.startswith("./") and called.endswith((".yml", ".yaml")):
                path = posixpath.normpath(called[2:])
                if safe_path(path) and folder.has(path):
                    texts.append(folder.text(path) or "")
            elif "/.github/workflows/" in called:
                elsewhere = True
        for line in (line for t in texts for line in commands(t)):
            if folder.out_of_time():
                return [late("verify.ci-tests", "read every step of the pull-request workflows")]
            verdict = test_step(line)
            if verdict:
                return []
            cant_tell = cant_tell or verdict is None
    if ran_out:
        return [late("verify.ci-tests", "read every workflow")]
    if elsewhere:
        return [
            finding(
                "verify.ci-tests",
                "unknown",
                "the pull-request workflow calls a workflow in another repo, so whether it runs the tests is unknown",
                WORKFLOWS,
                "check that workflow by hand, or run the tests in a step of this repo's own",
            )
        ]
    if cant_tell:
        return [
            finding(
                "verify.ci-tests",
                "unknown",
                "a pull-request CI step runs something this score can't read (a script, a long line), so whether "
                "it runs the tests is unknown",
                on_pr[0],
                "check by hand that a pull-request step runs the one test command (`run: make test` says so plainly)",
            )
        ]
    if unsure:
        return [
            finding(
                "verify.ci-tests",
                "unknown",
                "a workflow's `on:` can't be read here, so whether CI runs the tests on pull requests is unknown",
                unsure[0],
                "write its `on:` out in full (no `*alias`), or check by hand that it runs the tests on pull requests",
            )
        ]
    return [
        finding(
            "verify.ci-tests",
            "fail",
            "no pull-request CI step runs the tests",
            WORKFLOWS,
            "add a step that runs the one test command (`run: make test`) to the pull-request workflow",
        )
    ]


@check("verify.lockfiles", "verify", 2)
def lockfiles(folder: Folder) -> list[Finding]:
    out = []
    found, ran_out = manifests(folder)
    if ran_out:
        return [late("verify.lockfiles", "read every manifest")]
    for kind, rel in found:
        if folder.out_of_time():
            return [late("verify.lockfiles", "looked for every manifest's lockfile")]
        locks = kind.locks.get(posixpath.basename(rel))
        if not locks:
            continue
        if posixpath.basename(rel) == "go.mod" and not re.search(r"(?m)^\s*require\b", folder.text(rel) or ""):
            continue  # a module that needs no other has nothing to lock
        here = posixpath.dirname(rel)
        folders = [here]
        while here:
            here = posixpath.dirname(here)
            folders.append(here)
        if any(folder.has(posixpath.join(f, lock)) for f in folders for lock in locks):
            continue
        out.append(
            finding(
                "verify.lockfiles",
                "fail",
                f"{posixpath.basename(rel)} has no lockfile, so each install may bring other versions",
                rel,
                f"commit its lockfile ({' or '.join(locks[:3])}), made by the package manager the repo uses",
            )
        )
    return out


# --- level 3: current ------------------------------------------------------------------------------------------------

MAX_LINES = 100  # the instructions every session reads stay short (as `make health`'s rulebook check)
PATHLIKE = re.compile(r"`([^`\s]+)`")
EXTENSIONS = (".md", ".json", ".toml", ".yml", ".yaml", ".py", ".js", ".ts", ".tsx", ".jsx", ".sh", ".txt", ".cfg")
# What a build or an install makes: named in instructions, never in git.
GENERATED = {"dist", "build", "out", "target", "coverage", "node_modules", ".next", ".venv", "venv", "__pycache__"}
MAX_PATH_NAMES = 500  # paths read from the instructions
MAX_PATH_FINDINGS = 20  # and said one by one; the rest in one line


@check("rulebook.short", "rulebook", 3)
def short(folder: Folder) -> list[Finding]:
    names = [n for n in INSTRUCTIONS if folder.has(n)]
    if not names:
        return [finding("rulebook.short", "na", "there are no agent instructions", AGENTS, "see guards.instructions")]
    out = []
    for name in names:
        lines = len((folder.text(name) or "").splitlines())
        if lines > MAX_LINES:
            out.append(
                finding(
                    "rulebook.short",
                    "fail",
                    f"{name} has {lines} lines, so the rules an agent must follow are lost among the rest",
                    name,
                    f"cut it to under {MAX_LINES} lines: move detail into docs and leave a pointer",
                )
            )
    return out


def named_paths(text: str) -> list[str]:
    out = []
    for token in PATHLIKE.findall(text):
        if any(c in token for c in "<>*{}$:?[]()|&;=@~") or token.startswith(
            ("-", "/", "http", ".", "origin/", "upstream/")
        ):
            continue
        if "/" in token or token.endswith(EXTENSIONS):
            out.append(token)
    return out


def _deeper(folder: Folder, path: str) -> bool:
    """Whether the path is there from some folder of the repo: in a repo of several apps, a page often names
    `shop/models.py` or `models.py` and means `apps/api/shop/models.py`."""
    return any(f"/{path}/" in f"/{p}/" for p in folder.paths)


@check("rulebook.paths", "rulebook", 3)
def paths(folder: Folder) -> list[Finding]:
    names = [n for n in INSTRUCTIONS if folder.has(n)]
    if not names:
        return [finding("rulebook.paths", "na", "there are no agent instructions", AGENTS, "see guards.instructions")]
    ignored = Ignored(gitignore_lines(folder))
    if ignored.too_long:
        return [_long_gitignore("rulebook.paths", "whether a path the instructions name is meant to be missing")]
    missing: list[tuple[str, str]] = []
    for name in names:
        tokens = list(dict.fromkeys(named_paths(folder.text(name) or "")))[:MAX_PATH_NAMES]
        for token in tokens:
            if folder.out_of_time():
                return [late("rulebook.paths", "looked up every path the instructions name")]
            path = token.rstrip("/")
            parts = path.split("/")
            if GENERATED & set(parts) or ignored(parts[0], folder=True) or ignored(parts[-1]):
                continue
            if not folder.has(path) and not folder.has_folder(path) and not _deeper(folder, path):
                missing.append((name, token))
    out = [
        finding(
            "rulebook.paths",
            "fail",
            f"it names `{plain(token)}`, which isn't in the repo, so an agent is sent nowhere",
            name,
            "correct the path, or take the line out",
        )
        for name, token in missing[:MAX_PATH_FINDINGS]
    ]
    if len(missing) > MAX_PATH_FINDINGS:
        out.append(
            finding(
                "rulebook.paths",
                "fail",
                f"and {len(missing) - MAX_PATH_FINDINGS} more paths it names aren't in the repo",
                ", ".join(dict.fromkeys(n for n, _ in missing[MAX_PATH_FINDINGS:])),
                "correct the paths, or take the lines out",
            )
        )
    return out


@check("knowledge.readme", "knowledge", 3)
def readme(folder: Folder) -> list[Finding]:
    if any("/" not in r and r.lower().startswith("readme") for r in folder.paths):
        return []
    return [
        finding(
            "knowledge.readme",
            "fail",
            "no README, so a person or agent new here doesn't know what this is or how to start it",
            "README.md",
            "add a README.md: what it is, how to set it up and run it, and how to run the tests",
        )
    ]


DECISION_FOLDERS = {"adr", "adrs", "decisions", "decision-records", "decision-log", "architecture-decisions"}
DECISION_FILES = {"decisions.md", "adr.md", "decision-log.md"}


@check("knowledge.decisions", "knowledge", 3)
def decisions(folder: Folder) -> list[Finding]:
    for rel in folder.paths:
        parts = rel.lower().split("/")
        if DECISION_FOLDERS & set(parts[:-1][:4]) or (len(parts) <= 2 and parts[-1] in DECISION_FILES):
            return []
    return [
        finding(
            "knowledge.decisions",
            "fail",
            "no record of decisions, so an agent can't tell a choice from an accident and may undo it",
            "docs/decisions/",
            "keep decisions in docs/decisions/, one short file each: the date, what was decided, and why",
        )
    ]


UPDATE_BOTS = (
    "renovate.json",
    "renovate.json5",
    ".renovaterc",
    ".renovaterc.json",
    ".renovaterc.json5",
    ".github/renovate.json",
    ".github/renovate.json5",
    ".gitlab/renovate.json",
    ".gitlab/renovate.json5",
    ".github/dependabot.yml",
    ".github/dependabot.yaml",
)


@check("security.update-bot", "security", 3)
def update_bot(folder: Folder) -> list[Finding]:
    if any(folder.has(n) for n in UPDATE_BOTS) or "renovate" in package_json(folder):
        return []
    return [
        finding(
            "security.update-bot",
            "fail",
            "nothing proposes package updates, so known holes stay until someone looks",
            "renovate.json",
            "set up Renovate (a renovate.json) or Dependabot (.github/dependabot.yml)",
        )
    ]


# --- information ------------------------------------------------------------------------------------------------------


@check("knowledge.git", "knowledge", None)
def is_git(folder: Folder) -> list[Finding]:
    """Information only: without git, the folder's own files were read as if they were committed."""
    if folder.tracked.is_git:
        return []
    short_note = f" (the first {len(folder.paths)} files)" if folder.walked_short else ""
    return [
        finding(
            "knowledge.git",
            "info",
            f"this folder isn't a git repo, so its files{short_note} were read as if they were committed",
            "the folder",
            "put it in git (`git init`), then score again",
        )
    ]


@check("knowledge.index-paths", "knowledge", None)
def index_paths(folder: Folder) -> list[Finding]:
    """Information only: entries of the index that would leave the repo or reach into .git were skipped, unread."""
    n = folder.tracked.skipped
    if not n:
        return []
    return [
        finding(
            "knowledge.index-paths",
            "info",
            f"{n} entr{'y' if n == 1 else 'ies'} of git's index name a path outside the repo or inside .git, which git "
            "never writes; they were skipped and never read",
            ".git/index",
            "find out what wrote this index; `git read-tree HEAD` rebuilds it from the last commit",
        )
    ]
