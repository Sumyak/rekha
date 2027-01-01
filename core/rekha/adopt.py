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
    "stored_data.py", "test_integrity.py",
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


def nevers(setup: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for n, never in enumerate(setup["nevers"], 1):
        how = "; ".join(map(_how, never["checks"])) or f"no check: {never['why_unchecked'].rstrip('.')}"
        out.append({"id": f"R-NEVER-{n}", "text": never["text"], "how": how, "checks": never["checks"]})
    return out


def checks(setup: dict[str, Any]) -> list[dict[str, Any]]:
    """`.rekha/checks.json`'s rules: a few that hold in any app, then the owner's."""
    ask = f"ask the owner, then add a decision that quotes their answer and names the file ({DECISIONS}/README.md)"
    out: list[dict[str, Any]] = [
        {
            "check": "secret-scan", "rule": "R-SECRETS", "message": "a key is written down",
            "fix": "take it out and read it from the environment; if it was real, tell the owner to replace it",
        }
    ]  # fmt: skip
    if setup["tests"]:
        common = {"check": "test-integrity", "rule": "R-TESTS", "globs": setup["tests"]}
        out += [
            {**common, "message": "a test is switched off", "fix": "make it pass, or ask the owner"},
            {
                **common, "deleted": True, "message": "a test file is deleted",
                "fix": "say in your report what it tested, and why that is gone",
            },
        ]  # fmt: skip
    if setup["migrations"]:
        out += [
            {
                "check": "immutable-path", "rule": "R-MIGR", "globs": setup["migrations"],
                "message": "a migration that is on the main branch", "fix": "put it back, and write a new migration",
            },
            {
                "check": "ask-gate", "rule": "R-ASK", "migrations": setup["migrations"], "fix": ask,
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
                        "check": "banned-api", "rule": rule, "pattern": c["uses"], "allowed": allowed,
                        "message": f"a new use of `{c['uses']}`{places}. {text[0].upper()}{text[1:]}",
                        "fix": f"{fix}, or ask the owner",
                    }
                )  # fmt: skip
            elif "frozen" in c:
                fix = "put it back; to change it, ask the owner to change the rule"
                out.append({"check": "immutable-path", "rule": rule, "globs": c["frozen"], "message": text, "fix": fix})
            elif "ask" in c:
                out.append({"check": "ask-gate", "rule": rule, "globs": c["ask"], "message": text, "fix": ask})
            elif "test" in c:
                fix = f"test what it allows and what it doesn't, with {rule} in the test's name or a comment"
                out.append({"check": "rule-test", "rule": rule, "tests": setup["tests"], "message": text, "fix": fix})
    return out


RULES = {
    "R-SECRETS": "No key or password is written down in the repo.",
    "R-TESTS": "No test is switched off to get green.",
    "R-MIGR": "A migration that is on the main branch never changes.",
    "R-ASK": "A migration that may change or delete stored data waits for the owner's yes.",
}


# --- the files ---


def _read(root: Path, rel: str) -> bytes | None:
    path = root / rel
    if not path.resolve().is_relative_to(root.resolve()):
        raise AdoptError(f"{rel} is a link that leaves this folder. Fix: make it a file of the repo.")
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


def _facts(setup: dict[str, Any]) -> bytes:
    stakes = load_stakes()
    answers = {"B2": setup["data"], "H1": []}
    rules = dict.fromkeys(c["rule"] for c in checks(setup) if c["rule"] in RULES)
    owner_does = ["merging"] if setup["merge"] == "person" else []
    return _render(
        "facts.md.j2",
        **{k: setup[k] for k in ("product", "about", "gaps", "main")},
        merging=MERGING[setup["merge"]],
        staging=STAGING[setup["stage"]],
        ask_first=[*stakes["always"]["ask_first"], *setup["ask_first"]],
        owner_does=[*owner_does, "anything on the live system", "deleting a database"],
        stakes=[s["says"] for s in stakes["stake"] if truth(s["when"], {"answers": answers, "flags": {}})],
        rules=[{"id": r, "text": RULES[r]} for r in rules],
        nevers=nevers(setup),
    )


def _guard_settings(setup: dict[str, Any]) -> dict[str, Any]:
    protected = list(dict.fromkeys([setup["main"], "main", "master"]))
    commands = [c for n in setup["nevers"] for check in n["checks"] for c in check.get("commands", [])]
    return {
        "protected_branches": protected,
        "owner_merges": setup["merge"] == "person",
        "owner_commands": commands,
        "open_files": sorted(setup.get("env_files", [])),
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
    block = _render("agents.md.j2", main=setup["main"], commands=setup["commands"])
    claudes = [p for p in ("CLAUDE.md", ".claude/CLAUDE.md") if (root / p).is_file()]
    others = bool(setup.get("agents"))  # they read AGENTS.md, and not what a page brings in with an @
    page = "AGENTS.md" if (root / "AGENTS.md").is_file() or not claudes or others else claudes[0]
    out = {page: block if page == "AGENTS.md" else block + f"\n@{FACTS}\n".encode()}
    theirs = _read(root, "AGENTS.md")
    if claudes and page == "AGENTS.md" and (theirs is None or joined.leave(page, theirs, b"") is None):
        out[page] = f"The app's own rules are in `{claudes[0]}`. Read it first.\n\n".encode() + block
    if page == "AGENTS.md" and not any((root / p).resolve() == (root / page).resolve() for p in claudes):
        told = b"".join(joined.leave(p, _read(root, p) or b"", b"") or b"" for p in claudes)
        if lines := [
            f"@{p}" for p in ("AGENTS.md", FACTS) if not re.search(rf"@(?:\./)?{re.escape(p)}".encode(), told)
        ]:
            out[claudes[0] if claudes else "CLAUDE.md"] = "\n".join(lines).encode()
    return [File(_real(root, rel), joined.join(rel, _read(root, rel), part), "joined") for rel, part in out.items()]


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
            out.append(File(rel, joined.join(rel, _read(root, rel), _json_bytes(part)), "joined"))
    return out


def _real(root: Path, rel: str) -> str:
    """The file itself, where the app keeps one page under two names with a link."""
    return (root / rel).resolve().relative_to(root.resolve()).as_posix() if (root / rel).exists() else rel


def _decisions(root: Path, setup: dict[str, Any]) -> list[File]:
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
    settings = {"main": setup["main"], "checks": checks(setup)}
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
        File(
            CLAUDE_SETTINGS,
            joined.join(CLAUDE_SETTINGS, _read(root, CLAUDE_SETTINGS), _json_bytes(settings_part)),
            "joined",
        ),
        *_hooks_of_others(root, setup),
        *_instructions(root, setup),
        *_decisions(root, setup),
    ]
    other = any((root / p).exists() for p in (".gitlab-ci.yml", ".circleci", "azure-pipelines.yml", ".buildkite"))
    if (root / ".github/workflows").is_dir() or not other:
        files.append(File(WORKFLOW, _render("rekha.yml.j2", main=setup["main"]), "owned"))
    return sorted(files, key=lambda f: f.path)


def canonical(rel: str, data: bytes) -> bytes:
    """What counts in a file: the app's formatter may lay Rekha's JSON out its own way."""
    if rel.endswith(".json"):
        with contextlib.suppress(ValueError):
            return json.dumps(json.loads(data), sort_keys=True).encode()
    return data


def _same(root: Path, f: File) -> bool:
    there = _read(root, f.path)
    return there is not None and (f.kind == "once" or canonical(f.path, there) == canonical(f.path, f.data))


def in_the_way(root: Path, files: list[File]) -> list[str]:
    """Files of the app's own where Rekha's would go, and Rekha's that somebody changed by hand."""
    manifest = Manifest.load(root)
    out = []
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


def _left_over(manifest: Manifest, files: list[File]) -> list[str]:
    return [r for r, e in manifest.files.items() if e.kind == "owned" and r not in {f.path for f in files}]


# --- what the owner sees, and the writing ---


def _ready(root: Path, files: list[File]) -> None:
    if not (root / ".git").exists():
        raise AdoptError("This folder isn't the top of a git repo. Fix: run it there.")
    if stops := in_the_way(root, files):
        raise AdoptError(
            "Nothing was written, because these are in the way:\n"
            + "\n".join(f"- {s}" for s in stops)
            + "\nFix: ask the owner. A file of the app's moves to another name; a change to one of Rekha's goes into "
            f"{SETUP}, and the file is put back (git checkout) before this runs again."
        )


def page(root: Path, setup: dict[str, Any]) -> str:
    files = planned(root, setup)
    _ready(root, files)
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
    if hidden := ignored(root, files):
        lines += ["", "git ignores these here, so nobody else would get them. Fix: take them out of .gitignore:"]
        lines += [f"- {p}" for p in hidden]
    counts = today(root, setup)
    if counts:
        lines += ["", "Already in the app today, and never reported (only new ones are):", *(f"- {c}" for c in counts)]
    return "\n".join(lines) + "\n"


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
    wanted = [(n["id"], c) for n in nevers(setup) for c in n["checks"] if "uses" in c]
    if not wanted:
        return []
    texts = {p: folder.text(p) or "" for p in checklib.checked(folder.paths) if uses.is_code(p)}
    for rule, c in wanted:
        allowed = [g for p in c.get("allowed", []) for g in (p, f"{p.rstrip('/')}/**")]
        found = {
            p: len(lines)
            for p, text in texts.items()
            if not checklib.matches(p, allowed) and (lines := uses.uses(p, text, c["uses"]))
        }
        if found:
            where = ", ".join(list(found)[:3]) + (f" and {len(found) - 3} more files" if len(found) > 3 else "")
            n = sum(found.values())
            out.append(f"{rule}: {n} use{'s' if n > 1 else ''} of `{c['uses']}` ({where})")
    return out


def write(root: Path, setup: dict[str, Any]) -> list[str]:
    """The files written. A second run with the same answers writes nothing."""
    files = planned(root, setup)
    _ready(root, files)
    branch = _checked_out(root)
    if branch == setup["main"]:
        raise AdoptError(
            f"`{branch}` is checked out, and the setup goes in by a pull request. Fix: git switch -c rekha-setup."
        )
    manifest = Manifest.load(root)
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
