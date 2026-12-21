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
from collections.abc import Callable
from dataclasses import dataclass

from rekha.readiness.files import Folder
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


def manifests(folder: Folder) -> list[tuple[StackKind, str]]:
    """(stack, path) for every manifest the project holds, by path."""
    names = {m: kind for kind in STACKS for m in kind.manifests}
    out = []
    for rel in folder.paths:
        parts = rel.split("/")
        if len(parts) - 1 > MAX_DEPTH or NOT_A_PROJECT & set(parts[:-1]) or parts[-1] not in names:
            continue
        kind = names[parts[-1]]
        if parts[-1] == "pyproject.toml" and not re.search(r"(?m)^\[(project|tool\.poetry)\]", folder.text(rel) or ""):
            continue  # a pyproject.toml that only holds tools' settings names no packages
        out.append((kind, rel))
    return out


# --- level 1: guarded ------------------------------------------------------------------------------------------------

AGENTS, CLAUDE, SETTINGS = "AGENTS.md", "CLAUDE.md", ".claude/settings.json"
ADOPT = "(`/rekha:adopt` will write this; it is not built yet)"


@check("guards.instructions", "guards", 1)
def instructions(folder: Folder) -> list[Finding]:
    if any((folder.text(n) or "").strip() for n in (AGENTS, CLAUDE) if folder.has(n)):
        return []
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
    if not folder.has(CLAUDE):
        return [
            finding(
                "guards.claude-reads",
                "fail",
                "Claude Code reads CLAUDE.md, not AGENTS.md, so the instructions never reach it",
                CLAUDE,
                "add a CLAUDE.md that holds the one line `@AGENTS.md`",
            )
        ]
    if "AGENTS.md" not in (folder.text(CLAUDE) or ""):
        return [
            finding(
                "guards.claude-reads",
                "info",
                "CLAUDE.md doesn't bring in AGENTS.md, so Claude Code reads only CLAUDE.md",
                CLAUDE,
                "put the line `@AGENTS.md` in CLAUDE.md, unless CLAUDE.md says everything itself",
            )
        ]
    return []


def _settings(folder: Folder, id_: str, so: str, fix: str) -> tuple[dict[str, object] | None, list[Finding]]:
    if not folder.has(SETTINGS):
        return None, [finding(id_, "fail", f"no Claude Code settings in git, so {so}", SETTINGS, fix)]
    try:
        data = json.loads(folder.text(SETTINGS) or "")
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return None, [
            finding(id_, "fail", "the Claude Code settings can't be read as JSON", SETTINGS, "correct the JSON")
        ]
    return data, []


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
    deny = permissions.get("deny") if isinstance(permissions, dict) else None
    if isinstance(deny, list) and any(isinstance(r, str) and ".env" in r for r in deny):
        return []
    return [
        finding(
            "guards.deny-secrets",
            "fail",
            "agents may read .env files: the settings deny no reading of them",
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
    if isinstance(hooks, dict) and hooks.get("PreToolUse"):
        return []
    return [
        finding(
            "guards.agent-hooks",
            "fail",
            "no check runs before an agent's edit or command (no PreToolUse hook)",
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
    return [
        finding(
            "guards.commit-hooks",
            "fail",
            "no check runs when a commit is made (no pre-commit, husky or lefthook setup in git)",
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


def workflows(folder: Folder) -> list[str]:
    return [r for r in folder.paths if r.startswith(WORKFLOWS) and r.endswith((".yml", ".yaml")) and r.count("/") == 2]


def pr_workflows(folder: Folder) -> list[str]:
    """GitHub workflows that run on pull requests, and any other CI's file (its triggers aren't read)."""
    on_pr = [r for r in workflows(folder) if re.search(r"\bpull_request(_target)?\b", folder.text(r) or "")]
    return on_pr + [n for n in OTHER_CI if folder.has(n)]


@check("guards.ci", "guards", 1)
def ci(folder: Folder) -> list[Finding]:
    if pr_workflows(folder):
        return []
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


def environment_file(rel: str) -> bool:
    """`.env`, `.env.production`, `.env.d/prod`, `prod.env` (as `make health` counts them), but not a copy kept as
    an example (`.env.example`, `.env.sample`, `.env.template`, `.env.dist`), which holds names and no values."""
    parts = rel.lower().split("/")
    if parts[-1].endswith((".example", ".sample", ".template", ".dist")):
        return False
    return any(p.startswith(".env") for p in parts) or parts[-1].endswith(".env")


def _cant_tell(folder: Folder, id_: str, what: str) -> Finding:
    return finding(
        id_,
        "unknown",
        f"git's list of files couldn't be read ({folder.tracked.error}), so {what}",
        ".git/index",
        "check it by hand: this kind of index (split or sparse) can't be read by the score yet",
    )


@check("security.env-files", "security", 1)
def env_files(folder: Folder) -> list[Finding]:
    found = [r for r in folder.paths if environment_file(r)]
    if not folder.tracked.is_git:
        return []  # without git nothing is committed; .gitignore is checked on its own
    if folder.tracked.error is not None and found:
        return [_cant_tell(folder, "security.env-files", "whether an environment file is in git is unknown")]
    return [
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


def _ignored(patterns: list[str], name: str) -> bool:
    """Whether root .gitignore lines ignore a file of this name at the root: the last line that matches wins."""
    result = False
    for raw in patterns:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = line[1:] if negated else line
        pattern = pattern.removeprefix("/").removeprefix("**/")
        if pattern.endswith("/"):
            continue  # a folder pattern
        if fnmatch.fnmatchcase(name, pattern):
            result = not negated
    return result


@check("security.env-ignored", "security", 1)
def env_ignored(folder: Folder) -> list[Finding]:
    lines = (folder.text(".gitignore") or "").splitlines() if folder.has(".gitignore") else []
    if _ignored(lines, ".env") and _ignored(lines, ".env.local"):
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
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})")),
    ("a Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("a live payments key", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{20,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("an AI provider key", re.compile(r"\bsk-(?:ant-|proj-)[A-Za-z0-9_\-]{20,}")),
)
MAX_SCANNED = 20_000  # files read for secrets
MAX_SCANNED_BYTES = 200 * 1024 * 1024  # and bytes, all together


@check("security.secrets", "security", 1)
def secrets(folder: Folder) -> list[Finding]:
    out: list[Finding] = []
    files = size = 0
    for rel in folder.paths:
        if files >= MAX_SCANNED or size >= MAX_SCANNED_BYTES:
            out.append(
                finding(
                    "security.secrets",
                    "info",
                    f"only the first {files} files were scanned for secrets, to keep this quick",
                    "the files after them",
                    "run a full secret scanner (gitleaks) over the repo",
                    info=True,
                )
            )
            break
        text = folder.text(rel)
        if text is None:
            continue
        files += 1
        size += len(text)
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
    if folder.has("package.json"):
        try:
            scripts = json.loads(folder.text("package.json") or "").get("scripts")
        except (ValueError, AttributeError):
            scripts = None
        test = scripts.get("test") if isinstance(scripts, dict) else None
        if isinstance(test, str) and test.strip() and NPM_PLACEHOLDER not in test:
            return []
    if folder.has("tox.ini") or folder.has("noxfile.py"):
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


RUNS_TESTS = re.compile(
    r"\b(?:make\s+(?:test|tests|verify|check)|test|tests|verify|pytest|vitest|jest|mocha|playwright|tox|nox|rspec"
    r"|phpunit)\b"
)


def commands(text: str) -> list[str]:
    """The commands a GitHub workflow runs: each `run:` line, and the lines of a `run: |` block."""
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
            rest = m.group(1).strip()
            if rest in ("|", ">", "|-", ">-", "|+", ">+"):
                block_indent = indent
            else:
                out.append(rest)
    return [c for c in out if c and not c.startswith("#")]


@check("verify.ci-tests", "verify", 2)
def ci_tests(folder: Folder) -> list[Finding]:
    for rel in pr_workflows(folder):
        text = folder.text(rel) or ""
        lines = commands(text) if rel.startswith(WORKFLOWS) else [s for s in text.splitlines() if "#" not in s[:1]]
        if any(RUNS_TESTS.search(line) for line in lines):
            return []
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
    for kind, rel in manifests(folder):
        locks = kind.locks.get(posixpath.basename(rel))
        if not locks:
            continue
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


@check("rulebook.short", "rulebook", 3)
def short(folder: Folder) -> list[Finding]:
    out = []
    for name in (AGENTS, CLAUDE):
        lines = len((folder.text(name) or "").splitlines()) if folder.has(name) else 0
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
    if not folder.has(AGENTS) and not folder.has(CLAUDE):
        return [finding("rulebook.short", "na", "there are no agent instructions", AGENTS, "see guards.instructions")]
    return out


def named_paths(text: str) -> list[str]:
    out = []
    for token in PATHLIKE.findall(text):
        if any(c in token for c in "<>*{}$:?[]()|&;=@~") or token.startswith(("-", "/", "http", ".")):
            continue
        if "/" in token or token.endswith(EXTENSIONS):
            out.append(token)
    return out


@check("rulebook.paths", "rulebook", 3)
def paths(folder: Folder) -> list[Finding]:
    out = []
    names = [n for n in (AGENTS, CLAUDE) if folder.has(n)]
    if not names:
        return [finding("rulebook.paths", "na", "there are no agent instructions", AGENTS, "see guards.instructions")]
    for name in names:
        for token in dict.fromkeys(named_paths(folder.text(name) or "")):
            path = token.rstrip("/")
            if folder.has(path) or any(r.startswith(path + "/") for r in folder.paths):
                continue
            out.append(
                finding(
                    "rulebook.paths",
                    "fail",
                    f"it names `{plain(token)}`, which isn't in the repo, so an agent is sent nowhere",
                    name,
                    "correct the path, or take the line out",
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


DECISIONS = re.compile(
    r"^(?:docs?/(?:decisions?|adrs?|architecture/decisions)(?:/|\.md$)|adrs?/|decisions?/|DECISIONS\.md$|"
    r"docs/decisions\.md$)",
    re.IGNORECASE,
)


@check("knowledge.decisions", "knowledge", 3)
def decisions(folder: Folder) -> list[Finding]:
    if any(DECISIONS.match(r) for r in folder.paths):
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
    ".github/renovate.json",
    ".github/renovate.json5",
    ".gitlab/renovate.json",
    ".github/dependabot.yml",
    ".github/dependabot.yaml",
)


@check("security.update-bot", "security", 3)
def update_bot(folder: Folder) -> list[Finding]:
    if any(folder.has(n) for n in UPDATE_BOTS):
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
