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


def _ignored(patterns: list[str], name: str, *, folder: bool = False) -> bool:
    """Whether root .gitignore lines ignore a file (or, with folder=True, a folder) of this name at the root: the last
    line that matches wins. Only the root file is read; a folder's own .gitignore and global ones are not."""
    result = False
    for raw in patterns:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = (line[1:] if negated else line).removeprefix("/").removeprefix("**/")
        if pattern.endswith("/"):
            if not folder:
                continue
            pattern = pattern.rstrip("/")
        if fnmatch.fnmatchcase(name, pattern):
            result = not negated
    return result


# --- level 1: guarded ------------------------------------------------------------------------------------------------

AGENTS, CLAUDE, CLAUDE_DIR, SETTINGS = "AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", ".claude/settings.json"
CLAUDE_FILES = (CLAUDE, CLAUDE_DIR)  # the project's instructions, as Claude Code reads them
INSTRUCTIONS = (AGENTS, *CLAUDE_FILES)
ADOPT = "(`/rekha:adopt` will write this; it is not built yet)"
IMPORT = re.compile(r"(?<![\w`])@([^\s`]+)")
MAX_IMPORT_DEPTH = 5  # Claude Code follows imports five deep


def instructions_text(
    folder: Folder, rel: str, depth: int = 0, seen: frozenset[str] = frozenset()
) -> tuple[str, set[str]]:
    """The instructions a file gives once its `@path` imports are read in (as Claude Code does, five deep), without
    the import lines themselves; and the files it brought in."""
    text = (folder.text(rel) or "") if folder.has(rel) else ""
    brought: set[str] = set()
    parts = [IMPORT.sub("", text)]
    if depth < MAX_IMPORT_DEPTH:
        for target in dict.fromkeys(IMPORT.findall(text)):
            path = posixpath.normpath(posixpath.join(posixpath.dirname(rel), target))
            if not safe_path(path) or path in seen or not folder.has(path):
                continue
            brought.add(path)
            more, deeper = instructions_text(folder, path, depth + 1, seen | {rel})
            parts.append(more)
            brought |= deeper
    return "\n".join(parts), brought


@check("guards.instructions", "guards", 1)
def instructions(folder: Folder) -> list[Finding]:
    if any(instructions_text(folder, n)[0].strip() for n in INSTRUCTIONS if folder.has(n)):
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
    if not any(AGENTS in instructions_text(folder, n)[1] for n in claude):
        return [
            finding(
                "guards.claude-reads",
                "info",
                "CLAUDE.md doesn't bring in AGENTS.md, so Claude Code reads only CLAUDE.md",
                claude[0],
                "put the line `@AGENTS.md` in CLAUDE.md, unless CLAUDE.md says everything itself",
            )
        ]
    return []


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
    return [r for r in folder.paths if r.startswith(WORKFLOWS) and r.endswith((".yml", ".yaml")) and r.count("/") == 2]


def events(text: str) -> set[str]:
    """The events a GitHub workflow's top-level `on:` names, in any of its three forms. Nothing else is read."""
    lines = text.splitlines()
    for n, raw in enumerate(lines):
        m = ON.match(raw)
        if not m:
            continue
        rest = strip_comment(m.group(1)).strip()
        if rest.startswith("["):
            return {w.strip().strip("'\"") for w in rest.strip("[]").split(",") if w.strip()}
        if rest.startswith("{"):
            return set(re.findall(r"([\w-]+)['\"]?\s*:", rest))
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
        return out
    return set()


def pr_workflows(folder: Folder) -> list[str]:
    """GitHub workflows whose `on:` has `pull_request` (`pull_request_target` runs the base branch's code, so it
    tests no change), and any other CI's file (its triggers aren't read)."""
    on_pr = [r for r in workflows(folder) if "pull_request" in events(folder.text(r) or "")]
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


@check("security.env-ignored", "security", 1)
def env_ignored(folder: Folder) -> list[Finding]:
    lines = gitignore_lines(folder)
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
            if rest in ("|", ">", "|-", ">-", "|+", ">+"):
                block_indent = indent
            else:
                out.append(rest)
    return [c for c in out if c and not c.startswith("#")]


# What runs tests (section 10's addition of R100): a test runner, a task runner's test target, a language's own.
RUNNERS = {"pytest", "py.test", "vitest", "jest", "mocha", "ava", "tox", "nox", "rspec", "phpunit", "karma"}
TEST_TARGETS = ("test", "tests", "verify", "check")
WRAPPERS = (
    ("uv", "run"),
    ("poetry", "run"),
    ("pdm", "run"),
    ("pipenv", "run"),
    ("hatch", "run"),
    ("pnpm", "exec"),
    ("pnpm", "dlx"),
    ("yarn", "dlx"),
    ("bundle", "exec"),
    ("python", "-m"),
    ("python3", "-m"),
    ("npx",),
    ("bunx",),
    ("xvfb-run",),
    ("sudo",),
)
LANGUAGE_TESTS = {
    "go": ("test",),
    "cargo": ("test", "nextest"),
    "dotnet": ("test",),
    "deno": ("test",),
    "bun": ("test",),
    "swift": ("test",),
    "mix": ("test",),
    "mvn": ("test", "verify"),
    "./mvnw": ("test", "verify"),
    "gradle": ("test", "check"),
    "./gradlew": ("test", "check"),
    "playwright": ("test",),
    "cypress": ("run",),
}


def _target(word: str) -> bool:
    return word in TEST_TARGETS or word.startswith(("test:", "test-", "tests:"))


def runs_tests(command: str) -> bool:
    """Whether one shell line runs tests: each part between `&&`, `||`, `;` and `|` is read on its own, with its
    variables and wrappers (`uv run`, `npx`, `python -m`) taken off. `echo test` and `test -f x` don't count."""
    for part in re.split(r"&&|\|\||;|\|", command):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]):
            words = words[1:]
        changed = True
        while changed and words:
            changed = False
            for wrapper in WRAPPERS:
                if tuple(words[: len(wrapper)]) == wrapper:
                    words = [w for w in words[len(wrapper) :]]
                    while words and words[0].startswith("-"):
                        words = words[1:]
                    changed = True
        if not words:
            continue
        first, rest = words[0], [w for w in words[1:] if not w.startswith("-")]
        if first in RUNNERS:
            return True
        if first in LANGUAGE_TESTS and rest and rest[0] in LANGUAGE_TESTS[first]:
            return True
        if first in ("make", "just", "task", "mage") and any(_target(w) for w in rest):
            return True
        if first in ("npm", "pnpm", "yarn", "bun") and rest:
            script = rest[1] if rest[0] in ("run", "run-script") and len(rest) > 1 else rest[0]
            if script == "t" or _target(script):
                return True
    return False


CALLS = re.compile(r"^\s*uses:\s*['\"]?([^'\"\s#]+)", re.MULTILINE)


@check("verify.ci-tests", "verify", 2)
def ci_tests(folder: Folder) -> list[Finding]:
    elsewhere = False
    for rel in pr_workflows(folder):
        text = folder.text(rel) or ""
        if not rel.startswith(WORKFLOWS):
            lines = [strip_comment(s) for s in text.splitlines()]
            if any(runs_tests(line) for line in lines):
                return []
            continue
        texts = [text]
        for called in CALLS.findall(text):  # a reusable workflow: one level, in this repo only
            if called.startswith("./") and called.endswith((".yml", ".yaml")):
                path = posixpath.normpath(called[2:])
                if safe_path(path) and folder.has(path):
                    texts.append(folder.text(path) or "")
            elif "/.github/workflows/" in called:
                elsewhere = True
        if any(runs_tests(line) for t in texts for line in commands(t)):
            return []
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
        if any(c in token for c in "<>*{}$:?[]()|&;=@~") or token.startswith(("-", "/", "http", ".")):
            continue
        if "/" in token or token.endswith(EXTENSIONS):
            out.append(token)
    return out


@check("rulebook.paths", "rulebook", 3)
def paths(folder: Folder) -> list[Finding]:
    names = [n for n in INSTRUCTIONS if folder.has(n)]
    if not names:
        return [finding("rulebook.paths", "na", "there are no agent instructions", AGENTS, "see guards.instructions")]
    folders = {"/".join(p.split("/")[:n]) for p in folder.paths for n in range(1, p.count("/") + 1)}
    ignore = gitignore_lines(folder)
    missing: list[tuple[str, str]] = []
    for name in names:
        tokens = list(dict.fromkeys(named_paths(folder.text(name) or "")))[:MAX_PATH_NAMES]
        for token in tokens:
            path = token.rstrip("/")
            parts = path.split("/")
            if GENERATED & set(parts) or _ignored(ignore, parts[0], folder=True) or _ignored(ignore, parts[-1]):
                continue
            if not folder.has(path) and path not in folders:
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
