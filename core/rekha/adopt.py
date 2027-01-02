"""`/rekha:adopt`: agents' rules for an app that already exists, beside what it has (section 04, "An app that exists").

The app keeps its layout, its commands and its checks. Rekha adds a page of facts, the owner's decisions, the guard and
a check of what a branch changes, in files of its own, and a few lines in the files agents already read. No product code
is touched, and nothing here runs the app's own commands.

    found.look(root)        the facts, from the files (`rekha adopt look`)
    read_setup(root)        .rekha/setup.json: those facts, and the owner's answers
    planned(root, setup)    every file as it will be, in memory
    page(root, setup)       what will be added, what stays and what the checks find today (`rekha adopt plan`)
    write(root, setup)      writes the files; again, after an answer changed, only what follows from it
"""

from __future__ import annotations

import contextlib
import functools
import io
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import FileSystemLoader
from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match

import rekha
from rekha import joined, toolbox
from rekha.derive import load_stakes
from rekha.expr import truth
from rekha.fsutil import atomic_write_bytes
from rekha.manifest import Manifest, sha256_bytes
from rekha.templating import make_env

SETUP = ".rekha/setup.json"
SETTINGS, ARCHIVE, CHECK = ".rekha/checks.json", ".rekha/checks.pyz", ".rekha/check"
FACTS, DECISIONS = "docs/facts.md", "docs/decisions"
GUARD = ".claude/guard"
CLAUDE_SETTINGS = ".claude/settings.json"
WORKFLOW = ".github/workflows/rekha.yml"
HERE = rekha.CORE / "adopt"
ADAPTERS = rekha.CORE.parent / "adapters"
GUARD_FROM = ADAPTERS / "claude/templates/.claude/guard/guard.py"
# The other programs the team uses, and the files that make each run the guard.
OTHER_AGENTS = {
    "codex": [".codex/hooks.json"],
    "cursor": [".cursor/hooks.json"],
    "gemini": [".gemini/settings.json", ".agents/hooks.json"],
}
# The checks a new repo has too, used here as they are.
SHARED_FROM = (
    rekha.CORE / "templates/tools/checks",
    rekha.CORE.parent / "packs/django-react/templates/tools/checks",
)
SHARED = (
    "against_main.py", "alembic_changes.py", "immutable_path.py", "report.py", "script_changes.py", "sql_changes.py",
    "stored_data.py",
)  # fmt: skip
MERGING = {
    "person": "The owner merges every pull request; an agent never does.",
    "agent": "An agent merges its pull request once every check passed on it.",
    "agent-low-risk": "An agent merges a pull request that needed no yes once every check passed on it; the owner "
    "merges the rest.",
}
STAGING = {
    "prototype": "Not in real use yet. What is built is on: no new switch, nothing off by default.",
    "pilot": "In use by real people. What is built is on when it ships: no new switch, nothing off by default.",
    "production": "The product is live. A new feature goes out switched off, the way the app switches things, with a "
    "plan for turning it on. A repair needs no switch.",
}


# The test files whose skips the check can read (core/adopt/checks/test_integrity.py, KINDS; a test compares them).
READ_TESTS = frozenset(
    ".py .js .jsx .mjs .cjs .ts .tsx .mts .cts .vue .svelte .astro .mdx .go .rb .java .kt .groovy .scala .cs .php .rs "
    ".swift .exs .dart".split()
)


class AdoptError(Exception):
    """The setup can't go on. The message says why, and the fix."""


@dataclass(frozen=True)
class File:
    path: str
    data: bytes
    kind: str  # owned: Rekha's; once: written the first time only; joined: the app's own, with Rekha's part in it
    mode: str = "644"


# --- the setup file ---


@functools.cache
def _validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads((HERE / "setup.schema.json").read_text(encoding="utf-8")))


def read_setup(root: Path) -> dict[str, Any]:
    path = root / SETUP
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise AdoptError(f"There is no {SETUP} here. Fix: run /rekha:adopt, which writes it with the owner.") from None
    except (OSError, ValueError, RecursionError) as e:
        raise AdoptError(f"{SETUP} can't be read ({e}). Fix: correct it.") from None
    if error := best_match(_validator().iter_errors(data)):
        where = ".".join(str(p) for p in error.absolute_path) or "the file"
        raise AdoptError(f"{SETUP}: {where}: {error.message}. Fix: correct it (core/adopt/setup.schema.json).")
    for n, never in enumerate(data["nevers"], 1):
        if not never["checks"] and not never.get("why_unchecked"):
            raise AdoptError(
                f"{SETUP}: never {n} has no check and doesn't say why. Fix: give it one, or say in `why_unchecked` why "
                "none fits, so that the owner knows."
            )
        if any("test" in c for c in never["checks"]) and not data["tests"]:
            raise AdoptError(f"{SETUP}: never {n} is kept by a test, and `tests` names none. Fix: say where tests are.")
    return data


# --- the rules ---


def _how(check: dict[str, Any]) -> str:
    """How a never is checked, in the words the facts page and the plan use."""
    if "uses" in check:
        places = ", ".join(f"`{p}`" for p in check.get("allowed", []))
        return f"checked: no new use of `{check['uses']}`" + (f" outside {places}" if places else "")
    if "frozen" in check:
        return "checked: what is on the main branch in " + ", ".join(f"`{g}`" for g in check["frozen"]) + " stays so"
    if "ask" in check:
        return "checked: a change to " + ", ".join(f"`{g}`" for g in check["ask"]) + " needs the owner's yes"
    if "commands" in check:
        return "the guard refuses " + ", ".join(f"`{c}`" for c in check["commands"])
    return "kept by a test that names this rule's id"


def numbered(setup: dict[str, Any], before: dict[int, str] | None = None) -> dict[str, Any]:
    """Each never with its number. Tests name a rule by it, so it stays when another never goes, and is never given to
    a new one. `before`: every number given so far, with the never's words."""
    given = {text: n for n, text in (before or {}).items()}
    last: int = max([0, *(before or {}), *(n.get("n", 0) for n in setup["nevers"])])
    out = []
    for never in setup["nevers"]:
        number = never.get("n") or given.get(never["text"])
        if number is None:
            number = last = last + 1
        out.append({**never, "n": number})
    return {**setup, "nevers": out}


def _given(root: Path) -> dict[int, str]:
    try:
        said = json.loads((root / SETTINGS).read_text(encoding="utf-8"))["nevers"]
        return {int(n): str(text) for n, text in said.items()}
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return {}


def _spelled(globs: list[str]) -> list[str]:
    """Each glob with its `{a,b}` written out, one for each."""
    out = []
    for glob in globs:
        if m := re.search(r"\{([^{}]*,[^{}]*)\}", glob):
            out += _spelled([glob[: m.start()] + one + glob[m.end() :] for one in m.group(1).split(",")])
        else:
            out.append(glob)
    return out


def nevers(setup: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for never in numbered(setup)["nevers"]:
        n = never["n"]
        how = "; ".join(map(_how, never["checks"])) or f"no check: {never['why_unchecked'].rstrip('.')}"
        out.append({"id": f"R-NEVER-{n}", "text": never["text"], "how": how, "checks": never["checks"]})
    return out


def checks(setup: dict[str, Any]) -> list[dict[str, Any]]:
    """`.rekha/checks.json`'s rules: a few that hold in any app, then the owner's."""
    ask = f"ask the owner, then add a decision that quotes their answer and names the file ({DECISIONS}/README.md)"
    if log := setup.get("decisions"):
        ask = (
            f"ask the owner, then write their answer down in {log['in']} as the app does: in one new row, bullet, "
            f"paragraph or section, the word `{log['who']}`, their words in quotes and the file's path"
        )
    out: list[dict[str, Any]] = [
        {
            "check": "secret-scan", "rule": "R-SECRETS", "message": "a key is written down",
            "fix": "take it out and read it from the environment; if it was real, tell the owner to replace it",
        }
    ]  # fmt: skip
    tests, migrations = _spelled(setup["tests"]), _spelled(setup["migrations"])
    if tests:
        common = {"check": "test-integrity", "rule": "R-TESTS", "globs": tests}
        out += [
            {**common, "message": "a test is switched off", "fix": f"make it pass, or {ask}"},
            {
                **common, "deleted": True, "message": "a test file is deleted",
                "fix": "say in your report what it tested, and why that is gone",
            },
        ]  # fmt: skip
    if migrations:
        out += [
            {
                "check": "immutable-path", "rule": "R-MIGR", "globs": migrations,
                "message": "a migration that is on the main branch", "fix": "put it back, and write a new migration",
            },
            {
                "check": "ask-gate", "rule": "R-ASK", "migrations": migrations, "fix": ask,
                **({"operations": setup["operations"]} if setup.get("operations") else {}),
                "message": "this migration may change or delete data that is stored",
            },
        ]  # fmt: skip
    for never in nevers(setup):
        rule, text = never["id"], f"the owner's rule: {never['text'].rstrip('.')}"
        for c in never["checks"]:
            if "uses" in c:
                allowed = c.get("allowed", [])
                places = f" outside {', '.join(allowed)}" if allowed else ""
                fix = f"move it into {' or '.join(allowed)}" if allowed else "do it another way"
                out.append(
                    {
                        # A test may name what it replaces or calls.
                        "check": "banned-api", "rule": rule, "pattern": c["uses"],
                        "allowed": [*_spelled(allowed), *tests],
                        "message": f"a new use of `{c['uses']}`{places}. {text[0].upper()}{text[1:]}",
                        "fix": f"{fix}, or {ask}",
                    }
                )  # fmt: skip
            elif "frozen" in c:
                fix = "put it back; to change it, ask the owner to change the rule"
                out.append(
                    {
                        "check": "immutable-path",
                        "rule": rule,
                        "globs": _spelled(c["frozen"]),
                        "message": text,
                        "fix": fix,
                    }
                )
            elif "ask" in c:
                out.append(
                    {"check": "ask-gate", "rule": rule, "globs": _spelled(c["ask"]), "message": text, "fix": ask}
                )
            elif "test" in c:
                fix = f"test what it allows and what it doesn't, with {rule} in the test's name or a comment"
                out.append({"check": "rule-test", "rule": rule, "tests": tests, "message": text, "fix": fix})
    return out


RULES = {
    "R-SECRETS": "No key or password is written down in the repo. The check knows keys by their shape, a password in "
    "an address and a filled-in `.env`; another password it can't tell.",
    "R-TESTS": "No test is switched off to get green.",
    "R-MIGR": "A migration that is on the main branch never changes.",
    "R-ASK": "A migration that may change or delete stored data waits for the owner's yes.",
}


# --- the files ---


def _read(root: Path, rel: str) -> bytes | None:
    path = root / rel
    if not path.resolve().is_relative_to(root.resolve()):
        raise AdoptError(f"{rel} is a link that leaves this folder. Fix: make it a file of the repo.")
    if path.is_symlink() and not path.exists():
        raise AdoptError(f"{rel} is a link to a file that isn't there. Fix: put that file back, or take the link out.")
    for folder in path.relative_to(root).parents:
        if folder != Path(".") and (root / folder / ".git").exists():
            raise AdoptError(f"{folder} is a repo of its own, so {rel} would land there. Fix: ask the owner.")
        if (root / folder).exists() and not (root / folder).is_dir():
            raise AdoptError(f"{folder} is a file, and Rekha writes {rel}. Fix: ask the owner to give it another name.")
    return path.read_bytes() if path.is_file() else None


def _json_bytes(data: Any) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _archive() -> bytes:
    """The checks as one file Python runs: nothing for the app's own linters, tests and searches to trip over."""
    files = {p.name: p.read_bytes() for p in (HERE / "checks").glob("*.py")}
    for name in SHARED:
        files[name] = next(f / name for f in SHARED_FROM if (f / name).is_file()).read_bytes()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, toolbox.FIXED_DATE)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, files[name])
    return out.getvalue()


def _render(name: str, **values: Any) -> bytes:
    text = make_env(FileSystemLoader(str(HERE / "templates"))).get_template(name).render(values)
    return (re.sub(r"\n{3,}", "\n\n", text).strip("\n") + "\n").encode("utf-8")


def _log(setup: dict[str, Any]) -> str:
    """Where decisions are written down: the app's own place, or Rekha's."""
    return setup["decisions"]["in"] if setup.get("decisions") else f"{DECISIONS}/"


def _facts(setup: dict[str, Any]) -> bytes:
    stakes = load_stakes()
    answers = {"B2": setup["data"], "H1": []}
    rules = dict.fromkeys(c["rule"] for c in checks(setup) if c["rule"] in RULES)
    owner_does = ["merging"] if setup["merge"] == "person" else []
    reads = setup.get("live") == "read"
    known = ", ".join(f"`{name}`" for name in setup.get("operations", []))
    texts = {**RULES, "R-ASK": RULES["R-ASK"] + f" Known to leave it alone: {known}." * bool(known)}
    return _render(
        "facts.md.j2",
        **{k: setup[k] for k in ("product", "about", "gaps", "main")},
        merging=MERGING[setup["merge"]],
        staging=STAGING[setup["stage"]],
        ask_first=[*stakes["always"]["ask_first"], *setup["ask_first"]],
        owner_does=[
            *owner_does, "anything on the live system" + ", except reading it" * reads, "deleting a database",
        ],
        reads_live=reads,
        personal=bool({"personal", "health-children"} & set(setup["data"])),
        decisions=_log(setup),
        stakes=[s["says"] for s in stakes["stake"] if truth(s["when"], {"answers": answers, "flags": {}})],
        rules=[{"id": r, "text": texts[r]} for r in rules],
        nevers=nevers(setup),
    )  # fmt: skip


def _guard_settings(setup: dict[str, Any]) -> dict[str, Any]:
    protected = list(dict.fromkeys([setup["main"], "main", "master"]))
    commands = [c for n in setup["nevers"] for check in n["checks"] for c in check.get("commands", [])]
    return {
        "protected_branches": protected,
        "owner_merges": setup["merge"] == "person",
        "owner_commands": commands,
        "open_files": sorted(setup.get("env_files", [])),
        **({"live_reads": True} if setup.get("live") == "read" else {}),
    }


MATCHER = "Bash|Monitor|monitor|Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Delete|apply_patch|grep_files"
CLAUDE_PART = {
    "permissions": {
        "deny": [f"Read({p})" for p in (".env", ".env.local", ".env.production", "~/.ssh/**", "~/.aws/**")]
    },
    "hooks": {
        "PreToolUse": [
            {
                "matcher": MATCHER,
                "hooks": [
                    {
                        "type": "command",
                        "command": 'python3 "${CLAUDE_PROJECT_DIR}/.claude/guard/guard"',
                        "timeout": 10,
                    }
                ],
            }
        ]
    },
}


def _instructions(root: Path, setup: dict[str, Any]) -> list[File]:
    """Rekha's lines in the page agents read: AGENTS.md, or the app's CLAUDE.md where that is its only page. A page that
    is a link to the other is written once. Claude Code reads CLAUDE.md, so that one leads to AGENTS.md."""
    block = _render("agents.md.j2", main=setup["main"], commands=setup["commands"], decisions=_log(setup))
    claudes = [p for p in ("CLAUDE.md", ".claude/CLAUDE.md") if _holds_theirs(root, p)]
    others = bool(setup.get("agents"))  # they read AGENTS.md, and not what a page brings in with an @
    page = "AGENTS.md" if (root / "AGENTS.md").is_file() or not claudes or others else claudes[0]
    up = "../" if claudes and claudes[0].startswith(".claude/") else ""  # what a page brings in starts at its folder
    out = {page: block if page == "AGENTS.md" else block + f"\n@{up}{FACTS}\n".encode()}
    theirs = _read(root, "AGENTS.md")
    if claudes and page == "AGENTS.md" and (theirs is None or joined.leave(page, theirs, b"") is None):
        out[page] = f"The app's own rules are in `{claudes[0]}`. Read it first.\n\n".encode() + block
    if page == "AGENTS.md" and not any((root / p).resolve() == (root / page).resolve() for p in claudes):
        told = b"".join(joined.leave(p, _read(root, p) or b"", b"") or b"" for p in claudes)
        if lines := [
            f"@{up}{p}" for p in ("AGENTS.md", FACTS) if not re.search(rf"@(?:\./|\.\./)?{re.escape(p)}".encode(), told)
        ]:
            out[claudes[0] if claudes else "CLAUDE.md"] = "\n".join(lines).encode()
    return [_joined(root, rel, part) for rel, part in out.items()]


def _joined(root: Path, rel: str, part: bytes) -> File:
    return File(_real(root, rel), joined.join(rel, _read(root, rel), part), "joined")


def _holds_theirs(root: Path, rel: str) -> bool:
    """Whether the app has words of its own in this page (or keeps it as a link to another)."""
    there = _read(root, rel)
    return there is not None and ((root / rel).is_symlink() or joined.leave(rel, there, b"") is not None)


def _hooks_of_others(root: Path, setup: dict[str, Any]) -> list[File]:
    out = []
    for name in setup.get("agents", []):
        for rel in OTHER_AGENTS[name]:
            part = json.loads(
                (ADAPTERS / name / "templates" / rel).read_text(encoding="utf-8").replace("guard.py", "guard")
            )
            if "context" in part:  # Gemini CLI reads only the pages named here; what it read before stays
                names = ["GEMINI.md"] if (root / "GEMINI.md").is_file() else []
                only = (root / ".claude/CLAUDE.md").is_file() and not (root / "CLAUDE.md").is_file()
                main_page = "AGENTS.md" if only else "CLAUDE.md"
                part["context"]["fileName"] = [*names, main_page]
            out.append(_joined(root, rel, _json_bytes(part)))
    return out


def _real(root: Path, rel: str) -> str:
    """The file itself, where the app keeps one page under two names with a link."""
    return (root / rel).resolve().relative_to(root.resolve()).as_posix() if (root / rel).exists() else rel


def _decisions(root: Path, setup: dict[str, Any]) -> list[File]:
    if setup.get("decisions"):  # the app has a place for them: a second one would split them
        return []
    folder = root / DECISIONS
    there = sorted(p.name for p in folder.glob("*.md")) if folder.is_dir() else []
    out = (
        []
        if "README.md" in there
        else [File(f"{DECISIONS}/README.md", (HERE / "templates/decisions.md").read_bytes(), "once")]
    )
    if not any(name.endswith("-rekha-setup.md") for name in there):
        numbers = [int(m.group()) for name in there if (m := re.match(r"\d+", name))]
        number = f"{max(numbers, default=0) + 1:04d}"
        said = "; ".join(f'"{n["text"]}"' for n in setup["nevers"]) or 'nothing named under "what must never happen"'
        body = _render("setup_decision.md.j2", number=number, date=setup["date"], quoted=said)
        out.append(File(f"{DECISIONS}/{number}-rekha-setup.md", body, "once"))
    return out


def planned(root: Path, setup: dict[str, Any]) -> list[File]:
    numbers = _given(root)
    setup = numbered(setup, numbers)
    numbers |= {never["n"]: never["text"] for never in setup["nevers"]}
    settings = {
        "main": setup["main"],
        "checks": checks(setup),
        **({"decisions": setup["decisions"]} if setup.get("decisions") else {}),
        "nevers": {str(n): text for n, text in sorted(numbers.items())},
    }
    settings_part = CLAUDE_PART
    if opened := {Path(p).as_posix() for p in setup.get("env_files", [])}:
        deny = [d for d in CLAUDE_PART["permissions"]["deny"] if d[5:-1] not in opened]
        settings_part = {**CLAUDE_PART, "permissions": {"deny": deny}}
    files = [
        File(SETUP, _json_bytes({**setup, "rekha_version": rekha.__version__}), "owned"),
        File(SETTINGS, _json_bytes(settings), "owned"),
        File(ARCHIVE, _archive(), "owned"),
        File(CHECK, (HERE / "templates/check.sh").read_bytes(), "owned", "755"),
        File(FACTS, _facts(setup), "owned"),
        File(f"{GUARD}/guard", GUARD_FROM.read_bytes(), "owned"),  # no `.py`: the app's linters would read it
        File(f"{GUARD}/guard.json", _json_bytes(_guard_settings(setup)), "owned"),
        File(f"{GUARD}/.gitignore", b"log/\n", "owned"),
        File(f"{GUARD}/.gitattributes", b"* -text\n", "owned"),  # no other line ends: sh and python3 read these
        File(".rekha/.gitattributes", b"* -text\n", "owned"),
        _joined(root, CLAUDE_SETTINGS, _json_bytes(settings_part)),
        *_hooks_of_others(root, setup),
        *_instructions(root, setup),
        *_decisions(root, setup),
    ]
    other = any((root / p).exists() for p in (".gitlab-ci.yml", ".circleci", "azure-pipelines.yml", ".buildkite"))
    if (root / ".github/workflows").is_dir() or not other:
        files.append(File(WORKFLOW, _render("rekha.yml.j2", main=setup["main"]), "owned"))
    return sorted(files, key=lambda f: f.path)


def canonical(rel: str, data: bytes) -> bytes:
    """What counts in a file: the app's formatter may lay JSON and Markdown out its own way, and git the line ends."""
    if rel.endswith(".json"):
        with contextlib.suppress(ValueError):
            return json.dumps(json.loads(data), sort_keys=True).encode()
    if rel.endswith(".md"):
        return b" ".join(re.sub(rb"[*_+\\-]", b"", data).split())
    return data if rel == ARCHIVE else data.replace(b"\r\n", b"\n")


def _same(root: Path, f: File) -> bool:
    there = _read(root, f.path)
    return there is not None and (f.kind == "once" or canonical(f.path, there) == canonical(f.path, f.data))


def in_the_way(root: Path, files: list[File]) -> list[str]:
    """Files of the app's own where Rekha's would go, and Rekha's that somebody changed by hand."""
    manifest = Manifest.load(root)
    out = []
    if not manifest.files:
        out += [f"{folder}/ is the app's own, and Rekha keeps its files there" for folder in _taken(root, files)]
    for f in files:
        if f.kind != "owned" or f.path == SETUP or not (root / f.path).exists():
            continue
        entry = manifest.get(f.path)
        if entry is None and not _same(root, f):
            out.append(f"{f.path} is the app's own, and Rekha writes a file there")
        elif entry and entry.sha256 != sha256_bytes(canonical(f.path, _read(root, f.path) or b"")):
            out.append(f"{f.path} is Rekha's, and was changed by hand")
    for rel in _left_over(manifest, files):
        there = _read(root, rel)
        if there is not None and manifest.files[rel].sha256 != sha256_bytes(canonical(rel, there)):
            out.append(f"{rel} is Rekha's and no longer needed, but was changed by hand")
    return out


def _taken(root: Path, files: list[File]) -> list[str]:
    """Rekha's two folders, where the app has something of its own in one."""
    mine = {f.path for f in files}
    return [
        folder
        for folder in (".rekha", GUARD)
        if any(p.is_file() and p.relative_to(root).as_posix() not in mine for p in (root / folder).rglob("*"))
    ]


def _nowhere(root: Path, setup: dict[str, Any]) -> list[str]:
    """Places the setup names that hold no file: a rule on one would never say a word."""
    from rekha.nevers import _load
    from rekha.readiness.files import Folder

    paths, out = Folder(root).paths, []
    checklib = _load(HERE / "checks/checklib.py")
    named = [("tests", g) for g in setup["tests"]] + [("migrations", g) for g in setup["migrations"]]
    named += [("decisions", setup["decisions"]["in"])] if setup.get("decisions") else []
    for never in nevers(setup):
        named += [(never["id"], g) for c in never["checks"] for k in ("allowed", "frozen", "ask") for g in c.get(k, [])]
    for who, glob in named:
        forms = [form for g in _spelled([glob]) for form in _forms(g)]
        if not any(checklib.matches(p, forms) for p in paths):
            out.append(f"{who}: `{glob}`")
    return out


def _forms(glob: str) -> list[str]:
    """As the checks read a place (against_main.py, spelled_out): a folder covers what is in it."""
    glob = glob.rstrip("/")
    return [glob, f"{glob}/**"] if "/" in glob else [glob, f"{glob}/**", f"**/{glob}", f"**/{glob}/**"]


def _left_over(manifest: Manifest, files: list[File]) -> list[str]:
    return [r for r, e in manifest.files.items() if e.kind == "owned" and r not in {f.path for f in files}]


# --- what the owner sees, and the writing ---


def _ready(root: Path, files: list[File], setup: dict[str, Any]) -> None:
    if not (root / ".git").exists():
        raise AdoptError("This folder isn't the top of a git repo. Fix: run it there.")
    for f in files:
        _read(root, f.path)
    if wrong := _nowhere(root, setup):
        raise AdoptError(
            f"Nothing was written: no file is where {SETUP} says:\n"
            + "\n".join(f"- {w}" for w in wrong)
            + "\nFix: write each place as git does (`git ls-files`), or take it out."
        )
    if stops := in_the_way(root, files):
        raise AdoptError(
            "Nothing was written, because these are in the way:\n"
            + "\n".join(f"- {s}" for s in stops)
            + "\nFix: ask the owner. A file of the app's moves to another name; a change to one of Rekha's goes into "
            f"{SETUP}, and the file is put back (git checkout) before this runs again."
        )


def page(root: Path, setup: dict[str, Any]) -> str:
    setup = numbered(setup, _given(root))
    files = planned(root, setup)
    _ready(root, files, setup)
    new = [f.path for f in files if not (root / f.path).exists() or f.path == SETUP]
    added = [f.path for f in files if f.kind == "joined" and f.path not in new and not _same(root, f)]
    changed = [f.path for f in files if f.kind == "owned" and f.path not in new and not _same(root, f)]
    lines = [f"{setup['product']}: what Rekha will write. No product code and no test changes."]
    for title, paths in (
        ("New files", new),
        ("A few lines are added to, the rest stays as it is", added),
        ("Rekha's own files that change", changed),
    ):
        if paths:
            lines += ["", f"{title}:", *(f"- {p}" for p in paths)]
    lines += ["", "What must never happen, and how each is kept:"]
    lines += [f"- {n['id']} {n['text']} ({n['how']})" for n in nevers(setup)] or ["- nothing was named"]
    if missing := _unchecked(root, setup):
        lines += ["", "What nothing checks here:", *(f"- {m}" for m in missing)]
    if hidden := ignored(root, files):
        lines += ["", "git ignores these here, so nobody else would get them. Fix: take them out of .gitignore:"]
        lines += [f"- {p}" for p in hidden]
    counts = today(root, setup)
    if counts:
        lines += ["", "Already in the app today, and never reported (only new ones are):", *(f"- {c}" for c in counts)]
    if waited := waits(root, setup):
        lines += ["", *waited]
    return "\n".join(lines) + "\n"


# Asked of the checks themselves, as they will be in the app: why each migration waits, and then in which changes one of
# the app's own operations, in which file, was made to do something else.
ASK = """import json, pathlib, sys
sys.path.insert(0, sys.argv[1])
import against_main, ask_gate, sql_changes
root, own = pathlib.Path.cwd(), json.loads(sys.argv[2])
helpers = list(ask_gate.defining(root, "HEAD", own).values())
asked, said = json.load(sys.stdin), {"why": {}, "remade": []}
for path in asked["paths"]:
    data, before = (root / path).read_bytes(), against_main.before_it(root, path)
    texts = [b.decode("utf-8", "replace") for b in (data, *before)]
    why = ask_gate.why_ask(path, data, before, own)
    said["why"][path] = why or sql_changes.made_anew(texts[0], texts[1:], helpers)
for n, commit in enumerate(asked["commits"] if own else []):
    python = [p for p in asked["changed"][n] if p.endswith(".py")]
    files = ask_gate.defining(root, f"{commit}^1", own) if python else {}
    then = against_main.blobs(root, commit, tuple(python))
    now = {p: then[p].decode("utf-8", "replace") if p in then else None for p in python}
    said["remade"] += [[n, *one] for one in ask_gate.remade(files, now, own)]
print(json.dumps(said))
"""
RECENT = 50  # changes of the main branch that the plan looks back on


def waits(root: Path, setup: dict[str, Any]) -> list[str]:
    """Which of the last changes would have waited for the owner's yes, and for what: a rule that asks every week is
    clicked through, and then it guards nothing."""
    from rekha.nevers import _load

    said = ["git", "log", "--first-parent", "-m", "--no-renames", "--name-status", "--format=%x01%H", "-z"]
    said += ["--min-parents=1", f"-{RECENT}"]  # a first commit, and the edge of a shallow clone, add every file at once
    done = subprocess.run([*said, "HEAD"], cwd=root, capture_output=True, check=False)
    checklib, asks = _load(HERE / "checks/checklib.py"), [c for c in checks(setup) if c["check"] == "ask-gate"]
    changes, commits = [], []
    for change in done.stdout.decode("utf-8", "surrogateescape").split("\x01")[1:]:
        commit, *words = [w for w in change.strip("\n\0").split("\0") if w.strip()]
        commits.append(commit.strip())
        changes.append([(k.strip(), p) for k, p in zip(words[::2], words[1::2], strict=False)])
    new = sorted({p for change in changes for k, p in change if k == "A" and (root / p).is_file()})
    forms = [form for c in asks for g in c.get("migrations", []) for form in _forms(g)]
    paths = [p for p in new if checklib.matches(p, forms)]
    said = _why(root, paths, commits, [[p for _, p in c] for c in changes], setup.get("operations", []))
    why = said["why"]
    waited = {n for n, _, _ in said["remade"]}
    out = [f"R-ASK: `{name}` does something else in `{path}`" for _, path, name in said["remade"]]
    for c in asks:
        globs = [form for g in c.get("globs", []) for form in _forms(g)]
        for n, change in enumerate(changes):
            for kind, path in change:
                if checklib.matches(path, globs):
                    reason = f"{c['rule']}: `{path}`"
                elif "migrations" in c and kind == "A" and (waits_for := why.get(path)):
                    reason = f"{c['rule']}: {re.sub(r'^line [0-9]+: |, line [0-9]+$', '', waits_for)}"
                else:
                    continue
                waited.add(n)
                out.append(reason)
    if not out:
        return []
    counted = sorted(((out.count(r), r) for r in set(out)), key=lambda x: (-x[0], x[1]))
    more = [f"- and {len(counted) - 8} more reasons"] if len(counted) > 8 else []
    return [
        f"Of the last {len(changes)} changes{_shallow(root)}, {len(waited)} would have waited for the owner's yes:",
        *(f"- {times} times {reason}" if times > 1 else f"- once {reason}" for times, reason in counted[:8]),
        *more,
    ]


def _shallow(root: Path) -> str:
    done = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=root, capture_output=True, check=False)
    return " (this clone holds no older ones: `git fetch --unshallow`)" if done.stdout.strip() == b"true" else ""


def _why(root: Path, paths: list[str], commits: list[str], changed: list[list[str]], own: list[str]) -> dict[str, Any]:
    if not paths and not own:
        return {"why": {}, "remade": []}
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "checks.pyz"
        archive.write_bytes(_archive())
        command = [sys.executable, "-I", "-c", ASK, str(archive), json.dumps(own)]
        asked = json.dumps({"paths": paths, "commits": commits, "changed": changed})
        done = subprocess.run(command, cwd=root, input=asked, capture_output=True, text=True, check=False)
    if done.returncode:
        raise AdoptError(f"The check of migrations failed here: {done.stderr.strip()[-300:]}")
    return json.loads(done.stdout)


def _unchecked(root: Path, setup: dict[str, Any]) -> list[str]:
    from rekha.nevers import _load
    from rekha.readiness.files import Folder

    out = []
    if not setup["tests"]:
        out.append("a test that is switched off: no tests were found")
    if not setup["migrations"]:
        out.append("a change to the database: no migrations were found")
    checklib = _load(HERE / "checks/checklib.py")
    forms = [form for g in _spelled(setup["tests"]) for form in _forms(g)]
    ends = {Path(p).suffix for p in Folder(root).paths if checklib.matches(p, forms)}
    if unread := sorted(ends - READ_TESTS - {"", ".snap", ".json", ".md", ".txt", ".yml", ".yaml"}):
        out.append(f"a test that is switched off in a {', '.join(unread)} file: Rekha can't read those")
    return out


def ignored(root: Path, files: list[File]) -> list[str]:
    asked = "\0".join(f.path for f in files).encode()
    done = subprocess.run(
        ["git", "check-ignore", "-z", "--stdin"], cwd=root, input=asked, capture_output=True, check=False
    )
    return [p for p in done.stdout.decode().split("\0") if p]


def today(root: Path, setup: dict[str, Any]) -> list[str]:
    """How often each kept name is used now outside its places: what the checks stay silent about."""
    from rekha.nevers import _load
    from rekha.readiness.files import Folder

    uses, checklib = _load(HERE / "checks/uses.py"), _load(HERE / "checks/checklib.py")
    folder, out = Folder(root), []
    wanted = [(c["rule"], c) for c in checks(setup) if c["check"] == "banned-api"]
    if not wanted:
        return []
    texts = {p: folder.text(p) or "" for p in checklib.checked(folder.paths) if uses.reads(p, "A_B")}
    for rule, c in wanted:
        allowed = [form for p in c["allowed"] for form in _forms(p)]
        found = {
            p: len(lines)
            for p, text in texts.items()
            if uses.reads(p, c["pattern"])
            and not checklib.matches(p, allowed)
            and (lines := uses.uses(p, text, c["pattern"]))
        }
        if found:
            where = ", ".join(list(found)[:3]) + (f" and {len(found) - 3} more files" if len(found) > 3 else "")
            n = sum(found.values())
            out.append(f"{rule}: {n} use{'s' if n > 1 else ''} of `{c['pattern']}` ({where})")
    return out


def write(root: Path, setup: dict[str, Any]) -> list[str]:
    """The files written. A second run with the same answers writes nothing."""
    files = planned(root, setup)
    _ready(root, files, setup)
    branch = _checked_out(root)
    if branch == setup["main"]:
        raise AdoptError(
            f"`{branch}` is checked out, and the setup goes in by a pull request. Fix: git switch -c rekha-setup."
        )
    manifest = Manifest.load(root)
    manifest.rekha_version = rekha.__version__
    wrote = []
    for f in files:
        path = root / f.path
        if not _same(root, f) or (f.kind == "owned" and f.mode == "755" and not path.stat().st_mode & 0o100):
            mode = int(f.mode, 8) if f.kind != "joined" or not path.exists() else path.stat().st_mode & 0o777
            atomic_write_bytes(path, f.data, mode)
            wrote.append(f.path)
        if f.kind != "joined":
            manifest.record(f.path, "owned" if f.kind == "owned" else "seeded", canonical(f.path, f.data), f.mode)
    for rel in _left_over(manifest, files):
        (root / rel).unlink(missing_ok=True)
        wrote.append(f"{rel} (gone: nothing needs it any more)")
        manifest.remove(rel)
    manifest.save(root)
    return wrote


def _checked_out(root: Path) -> str | None:
    git = root / ".git"
    if git.is_file():
        git = Path(git.read_text(encoding="utf-8").removeprefix("gitdir:").strip())
        git = git if git.is_absolute() else root / git
    m = re.match(r"ref: refs/heads/(\S+)", (git / "HEAD").read_text(encoding="utf-8"))
    return m.group(1) if m else None
