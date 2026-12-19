"""Level 1, Guarded: the guards are in place, unchanged, and really stop what they must.

Three kinds of evidence, because each alone can be fooled:
- what is there: Rekha's files as the manifest records them, and the manifest as its own history says it was
  written (a render or a decision); the hooks, the deny list, CLAUDE.md and CODEOWNERS say what they must,
  whatever a decision recorded;
- what happens: the guard's planted tool calls go through the repo's own hook scripts, in a copy;
- what GitHub answers: the protection of main, by tools/guard/wrappers/protect.py.

What can't be seen is `unknown` and holds the level back. With no GitHub remote there is nothing on a server to
check, and the report says what that leaves. Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from health import gitread, proof
from health.model import Finding, Status
from health.registry import check
from health.repo import PROFILE, CantCheck, Repo, RepoFileError
from health.rulelist import (
    CHECKLIB,
    active,
    guard_broken,
    guard_unproven,
    kinds,
    put_back,
    required,
    strictness,
    tool_findings,
)

AREA = "guards"
SETTINGS, MANIFEST = ".claude/settings.json", ".rekha/manifest.json"
CONFIG, STACK = "tools/guard/config.toml", "tools/guard/stack.toml"
PROTECT = "tools/guard/wrappers/protect.py"
ACCEPT = "uv run python tools/guard/wrappers/accept_edit.py"
APPLY = f"uv run python {PROTECT} --apply"
MOST = 8  # changed files named one by one
# Rebuilt by `make rules` from the profile, which records them itself; `rules.in-step` checks them.
FROM_PROFILE = ("tools/checks/rules.json", "docs/facts.md")
# Without one of these there is no guard, whatever the manifest lists.
ESSENTIAL = (
    SETTINGS,
    ".claude/hooks/pre-tool-use.sh",
    ".claude/hooks/stop.sh",
    ".pre-commit-config.yaml",
    "Makefile",
    "tools/guard/hook.py",
    CONFIG,
    STACK,
    "tools/guard/ci.py",
    "tools/guard/planted.py",
    "tools/verify.py",
    "tools/health/run.py",
)


def finding(id_: str, status: Status, what: str, where: str, fix: str) -> Finding:
    return Finding(id_, AREA, 1, status, what, where, fix)


# --- GitHub, or not --------------------------------------------------------------------------------------------------

_GITHUB = re.compile(
    r"(?:https?://(?:[^@/]+@)?|ssh://(?:[^@/]+@)?|git://|[^@/]+@)github\.com[:/](.+?)(?:\.git)?/?$", re.I
)
_HOSTED = re.compile(r"[a-z][a-z0-9+.-]*://|[^/\\]+:(?![\\/])", re.I)


@dataclass(frozen=True)
class Remote:
    kind: str  # "none" | "github" | "unread"
    what: str = ""
    fix: str = ""


def remote(repo: Repo) -> Remote:
    """Whether this repo is on GitHub, as protect.py sees it (origin only), and what to do when it can't tell."""
    listed = gitread.git(repo, "remote", "-v") or ""
    urls = {parts[0]: parts[1] for s in listed.splitlines() if len(parts := s.split()) >= 2}
    hosted = {name: url for name, url in urls.items() if not url.startswith("file:") and _HOSTED.match(url)}
    recorded = (repo.profile.get("identities") or {}).get("repository")
    if not hosted:
        if recorded:
            return Remote(
                "unread",
                f"this repo belongs on GitHub ({recorded}), but this folder has no link to it, so GitHub's protection "
                "of main can't be seen",
                f"run `git remote add origin https://github.com/{recorded}.git`",
            )
        return Remote("none")
    if _GITHUB.match(hosted.get("origin", "")):
        return Remote("github")
    other = next((name for name, url in hosted.items() if _GITHUB.match(url)), None)
    if other and "origin" not in urls:
        return Remote(
            "unread",
            f"the GitHub link is called `{other}`, and health asks GitHub only through one called `origin`",
            f"run `git remote rename {other} origin`",
        )
    path = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", hosted.get("origin", ""))
    name = recorded or (path.group(1) if path else "<owner>/<repo>")
    return Remote(
        "unread",
        "the place this repo is pushed to isn't written as a GitHub address, so whether anything protects main there "
        "can't be seen",
        f"if it is GitHub, run `git remote set-url origin git@github.com:{name}.git`. If it isn't, health can't check "
        "it: Rekha's server-side guards work on GitHub only",
    )


def not_on_github(id_: str) -> Finding:
    return finding(
        id_,
        "na",
        "this repo isn't on GitHub, so no server holds main: only this computer's hooks do (the agent's, and the "
        "pre-push hook), and a person can step past them",
        "git remotes",
        "nothing to do while it stays on this computer. Once it is on GitHub, the owner switches the protection on "
        f"with `{APPLY}`",
    )


def protection(repo: Repo) -> dict[str, Any]:
    """What protect.py --check says GitHub answers. Raises CantCheck when it gives no answer."""

    def work() -> dict[str, Any]:
        done = repo.script(PROTECT, "--check", "--json", timeout=300)
        try:
            data = json.loads(done.stdout)
            if isinstance(data["items"], dict) and data["items"] and data["github"] is True:
                return data
            said = "it doesn't see a GitHub repo here"
        except (ValueError, KeyError, TypeError):
            lines = [s.strip() for s in done.stderr.splitlines() if s.strip()]
            said = lines[-1][:300].rstrip(".") if lines else f"it ended with exit code {done.returncode}"
        raise CantCheck(
            PROTECT,
            f"GitHub's protection of main couldn't be asked about ({said})",
            f"run `uv run python {PROTECT} --check` and follow what it says",
        )

    return repo.once("protection", work)


def why_unread(repo: Repo) -> str:
    """The fix for a GitHub that didn't answer: no `gh`, not logged in, or logged in without the rights."""

    def work() -> str:
        done = repo.run(["gh", "auth", "status", "--hostname", "github.com"], 60)
        if done.returncode == 127:
            return "install GitHub's command (https://cli.github.com), run `gh auth login`, then `make health` again"
        if done.returncode != 0:
            return "run `gh auth login` (signed in as the owner), then `make health` again"
        return (
            "GitHub shows this only to an account with admin rights, and only while online: sign `gh` in as the owner "
            "(`gh auth login`), then run `make health` again"
        )

    return repo.once("why-unread", work)


def on_github(repo: Repo, id_: str) -> Finding | None:
    """The finding that ends a check which needs GitHub when this repo isn't there, or can't be seen there."""
    at = remote(repo)
    if at.kind == "none":
        return not_on_github(id_)
    return finding(id_, "unknown", at.what, "git remotes", at.fix) if at.kind == "unread" else None


# Registered first, so it is printed first among the `info` lines (R047).
@check("guards.ci-runs", AREA, 1)
def ci_runs(repo: Repo) -> list[Finding]:
    """Medium and up: main requires a check that never runs, so nothing merges. It is said, and lowers nothing: a
    plan without Actions would otherwise never reach level 1."""
    id_ = "guards.ci-runs"
    ended = on_github(repo, id_)
    if ended is not None:
        return [ended] if ended.status == "na" else []  # `guards.server-side` says the rest
    if strictness(repo) == "low":
        return []
    try:
        items = protection(repo)["items"]
    except CantCheck:
        return []
    if items.get("verify-required") != "on":
        return []
    since = (repo.today - timedelta(days=30)).isoformat()
    ask = f"repos/{{owner}}/{{repo}}/actions/workflows/verify.yml/runs?created=%3E%3D{since}&per_page=50"
    done = repo.run(["gh", "api", ask], 60, env={"GH_REPO": None, "GH_HOST": None})
    where = ".github/workflows/verify.yml"
    try:
        runs = json.loads(done.stdout)["workflow_runs"]
        ran = [r for r in runs if r.get("conclusion") not in ("startup_failure", "action_required", "stale")]
    except (ValueError, KeyError, TypeError, AttributeError):
        if "404" not in done.stdout + done.stderr:
            what = "GitHub didn't say whether the required check `verify` ever runs"
            return [finding(id_, "info", what, where, why_unread(repo))]
        ran = []  # GitHub has no such workflow on main
    if ran:
        return []
    return [
        finding(
            id_,
            "info",
            "the required check `verify` has not run in the last 30 days, so nothing can merge except by an admin; the "
            "pre-push hook on this computer is what still checks the work",
            where,
            "on GitHub, check that Actions is switched on (the repo's Settings, then Actions) and that the workflow "
            "file is on `main`; then open a pull request and see that `verify` starts",
        )
    ]


# --- Rekha's own files -----------------------------------------------------------------------------------------------


@check("guards.owned-unchanged", AREA, 1)
def owned_unchanged(repo: Repo) -> list[Finding]:
    id_ = "guards.owned-unchanged"
    files = repo.manifest.get("files") if isinstance(repo.manifest, dict) else None
    if not isinstance(files, dict) or not files:
        raise RepoFileError(MANIFEST, "it lists no files, so nothing says which are Rekha's", put_back(repo, MANIFEST))
    changed: list[Finding] = []
    for rel, entry in sorted(files.items()):
        if isinstance(entry, dict) and entry.get("kind") == "owned" and (f := _owned(repo, rel, entry)):
            changed.append(f)
    said = {f.where for f in changed}
    states = gitread.manifest_states(repo)
    for rel, right in sorted(gitread.undecided_changes(states, FROM_PROFILE).items()):
        if rel not in said:
            changed.append(_by_hand(repo, rel, right, states))
            said.add(rel)
    for rel in ESSENTIAL:
        entry = files.get(rel)
        if rel not in said and not (isinstance(entry, dict) and entry.get("kind") == "owned"):
            what = f"{MANIFEST} doesn't list this guard file as Rekha's, so a change to it would go unseen"
            changed.append(finding(id_, "fail", what, rel, put_back(repo, MANIFEST)))
    changed += _stand_ins(repo, files)
    if len(changed) <= MOST:
        return changed
    rest = changed[MOST:]
    names = ", ".join(f.where for f in rest[:20]) + (", and others" if len(rest) > 20 else "")
    what = f"{len(rest)} more of Rekha's files are changed or missing in the same way ({names})"
    fix = "undo each one as above; `make health ONLY=owned-unchanged` names the next ones once these are right"
    return [*changed[:MOST], finding(id_, "fail", what, "Rekha's files", fix)]


def _owned(repo: Repo, rel: str, entry: dict[str, Any]) -> Finding | None:
    id_, path = "guards.owned-unchanged", repo.root / rel
    pins = repo.tool("tools/guard/pins.py")
    form = entry.get("hash")

    def right(data: bytes) -> bool:
        return pins.digest(data, form) == entry.get("sha256")

    if not path.exists() and not path.is_symlink():
        back = gitread.restore(repo, rel, right)
        fix = f"put it back: `{back}`" if back else f"write it again: `rekha render --profile {PROFILE}`"
        return finding(id_, "fail", "this file of Rekha's is missing", rel, fix)
    if path.is_symlink() or not path.is_file() or path.resolve() != repo.root.resolve() / rel:
        back = gitread.restore(repo, rel, right)
        what = "this file of Rekha's is a link (or in a folder that is one), so another file can stand in for it"
        fix = "replace the link with the real file" + (f": remove the link, then `{back}`" if back else "")
        return finding(id_, "fail", what, rel, fix)
    if not right(path.read_bytes()):
        decision = f"`{ACCEPT} {rel} --decision <id>`"
        back = gitread.restore(repo, rel, right)
        keep = f"have the agent record your decision with {decision}"
        fix = f"undo the change with `{back}`, or, if you decided it, {keep}" if back else f"if you decided it, {keep}"
        return finding(id_, "fail", "this file of Rekha's was changed, and no decision records it", rel, fix)
    mode = "755" if path.stat().st_mode & stat.S_IXUSR else "644"
    if mode != entry.get("mode"):
        may = "can't be run any more" if mode == "644" else "can be run as a program, and shouldn't be"
        return finding(id_, "fail", f"this file of Rekha's {may}", rel, f"run `chmod {entry.get('mode')} {rel}`")
    return _decided(repo, rel, str(entry["decision"])) if entry.get("decision") else None


def _decided(repo: Repo, rel: str, number: str) -> Finding | None:
    """Whether the decision an accepted edit is recorded under is there, quotes the owner and names the file (or is
    the standing one for a bot's version bumps, for the files it covers)."""
    id_, tool = "guards.owned-unchanged", repo.tool("tools/guard/decisions.py")
    grants = [g for name, data in tool.local_files(repo.root) if (g := tool.read_grant(name, data)) and g[0] == number]
    if not grants:
        what = (
            f"its change is recorded under decision {number}, which isn't a decision of the owner's in docs/decisions"
        )
        return finding(id_, "fail", what, rel, _undecided_fix(rel, number))
    if any(tool.names(text, rel) for _, text in grants):
        return None
    standing = repo.tool("tools/guard/config.py").load_config(repo.root).standing
    if any(rel in g.files and tool.names(text, g.grant) for _, text in grants for g in standing):
        return None
    what = f"its change is recorded under decision {number}, which doesn't name this file"
    return finding(id_, "fail", what, rel, _undecided_fix(rel, number))


def _undecided_fix(rel: str, number: str) -> str:
    return (
        f"read docs/decisions/{number}-*.md with the agent. If you decided this change, have it write a new decision "
        f"that quotes you and names {rel}, undo the change, make it again and record it with `{ACCEPT} {rel} "
        "--decision <id>`; if you didn't, have it undo the change"
    )


def _by_hand(repo: Repo, rel: str, right: gitread.State, states: list[gitread.State]) -> Finding:
    what = (
        f"{MANIFEST}'s record of this file was changed by hand, with no decision, so the file only looks unchanged"
        if rel in states[-1].files
        else f"this file of Rekha's was taken off {MANIFEST}, with no decision, so a change to it would go unseen"
    )
    rev = (right.rev or "HEAD")[:12]
    others = {k for k in {*right.files, *states[-1].files} if right.files.get(k) != states[-1].files.get(k)}
    entry, data = right.files[rel], gitread.blob(repo, rev, rel)
    pins = repo.tool("tools/guard/pins.py")
    whole = others <= set(gitread.undecided_changes(states, FROM_PROFILE))  # nothing decided since would be lost
    if data is not None and pins.digest(data, entry.get("hash")) == entry.get("sha256") and whole:
        fix = f"put both back: `git checkout {rev} -- {rel} {MANIFEST}`"
    else:
        fix = f"have the agent put the file and its record back as commit {rev} has them (`git show {rev}:{MANIFEST}`)"
    return finding(
        "guards.owned-unchanged",
        "fail",
        what,
        rel,
        f"{fix}. If you decided the change, have the agent make it again after that and record it with `{ACCEPT}`",
    )


def _stand_ins(repo: Repo, files: dict[str, Any]) -> list[Finding]:
    """A file in tools/ named like one of Python's own modules is loaded in its place by the scripts beside it."""
    out = []
    folders = [repo.root / "tools", *(p for p in sorted((repo.root / "tools").glob("*/")) if p.is_dir())]
    for folder in folders:
        for path in sorted(folder.iterdir()) if folder.is_dir() else []:
            name = path.stem if path.suffix == ".py" else path.name if (path / "__init__.py").is_file() else None
            rel = path.relative_to(repo.root).as_posix()
            if name in sys.stdlib_module_names and name != "__init__" and rel not in files:
                what = (
                    f"this file has the name of Python's own `{name}`, so the guard and the checks would run it instead"
                )
                out.append(finding("guards.owned-unchanged", "fail", what, rel, f"rename or delete {rel}"))
    return out


# --- the hooks -------------------------------------------------------------------------------------------------------

AGENT_HOOKS: tuple[tuple[str, str, tuple[str, ...], bool], ...] = (
    # event, script, the tools it must see, and whether a call is blocked when the hook itself fails
    (
        "PreToolUse",
        "pre-tool-use.sh",
        ("Bash", "Monitor", "PowerShell", "Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Glob"),
        True,
    ),
    ("PreSkillShellCommand", "pre-tool-use.sh", ("Bash", "PowerShell"), True),
    ("PostToolUse", "post-tool-use.sh", ("Edit", "Write", "MultiEdit", "NotebookEdit"), False),
    ("Stop", "stop.sh", (), False),
)
GIT_HOOKS = ("pre-commit", "pre-push")


def _settings(repo: Repo) -> dict[str, Any]:
    def work() -> dict[str, Any]:
        try:
            data = json.loads((repo.root / SETTINGS).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            what = "it is missing" if isinstance(exc, FileNotFoundError) else "it can't be read"
            raise RepoFileError(
                SETTINGS, f"{what}, so Claude Code runs none of the guards", put_back(repo, SETTINGS)
            ) from None
        return data if isinstance(data, dict) else {}

    return repo.once("settings", work)


def _sees(matcher: object, tool: str) -> bool:
    if matcher in (None, "", "*"):
        return True
    try:
        return isinstance(matcher, str) and re.fullmatch(matcher, tool) is not None
    except re.error:
        return False


@check("guards.hooks-installed", AREA, 1)
def hooks_installed(repo: Repo) -> list[Finding]:
    return [*_agent_hooks(repo), *_git_hooks(repo)]


def _agent_hooks(repo: Repo) -> list[Finding]:
    id_, out = "guards.hooks-installed", []
    hooks = _settings(repo).get("hooks")
    hooks = hooks if isinstance(hooks, dict) else {}
    for event, script, tools, must_block in AGENT_HOOKS:
        command = f"${{CLAUDE_PROJECT_DIR}}/{proof.HOOKS}/{script}"
        groups = hooks.get(event)
        runs = [
            (group.get("matcher"), hook)
            for group in (groups if isinstance(groups, list) else [])
            if isinstance(group, dict)
            for hook in group.get("hooks") or []
            if isinstance(hook, dict) and hook.get("type") == "command" and hook.get("command") == command
        ]
        if must_block:
            runs = [(m, h) for m, h in runs if h.get("onFailure") == "block"]
        unseen = [t for t in tools if not any(_sees(m, t) for m, _ in runs)] if runs else []
        if not runs or unseen:
            why = f" for {', '.join(unseen)}" if unseen else ""
            blocked = ", blocking the call when the hook fails," if must_block else ""
            what = f"Claude Code isn't told to run the guard's {event} hook{why}{blocked} so that guard is off"
            out.append(
                finding(
                    id_, "fail", what.replace(", so", " so") if not blocked else what, SETTINGS, _settings_fix(repo)
                )
            )
        path = repo.root / proof.HOOKS / script
        if path.is_file() and not os.access(path, os.X_OK):
            rel = f"{proof.HOOKS}/{script}"
            out.append(
                finding(id_, "fail", "this file of Rekha's can't be run any more", rel, f"run `chmod 755 {rel}`")
            )
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    places = (
        (repo.root / SETTINGS, SETTINGS),
        (repo.root / ".claude/settings.local.json", ".claude/settings.local.json"),
        (home / "settings.json", "your own Claude Code settings on this computer (settings.json)"),
    )
    for path, where in places:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("disableAllHooks"):
            what = "every Claude Code hook is switched off here, the guard's too"
            out.append(finding(id_, "fail", what, where, "take the `disableAllHooks` line out of it"))
    return out


def _settings_fix(repo: Repo) -> str:
    """The version the render wrote, when this branch has it: the first commit's."""
    first = (gitread.git(repo, "log", "--reverse", "--format=%H", "--", SETTINGS) or "").split()
    if first and gitread.blob(repo, first[0], SETTINGS) is not None:
        return f"have the agent put back that part as `git show {first[0][:12]}:{SETTINGS}` has it, under your decision"
    return "re-render the repo (`rekha render`), which writes the hooks again"


def _git_hooks(repo: Repo) -> list[Finding]:
    id_, out = "guards.hooks-installed", []
    setup = "run `make setup`, which installs them"
    said = gitread.git(repo, "rev-parse", "--show-toplevel", "--git-path", "hooks")
    if said is None or Path(said.splitlines()[0]).resolve() != repo.root.resolve():
        what = "this folder isn't a git repo of its own, so no git hook checks a commit or a push"
        return [finding(id_, "fail", what, "this folder", "run `git init -b main` here, then `make setup`")]
    folder = repo.root / said.splitlines()[1]
    elsewhere = (gitread.git(repo, "config", "--get", "core.hooksPath") or "").strip()
    if elsewhere:
        setup = (
            "run `git config --unset core.hooksPath` (add `--global` if it is still set after that), then `make setup`"
        )
    for stage in GIT_HOOKS:
        path = folder / stage
        where = f"git's {stage} hook"
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            then = (
                "a commit is checked by nothing here" if stage == "pre-commit" else "a push is checked by nothing here"
            )
            at = f" (git looks for its hooks in {elsewhere})" if elsewhere else ""
            out.append(finding(id_, "fail", f"the {stage} hook isn't installed{at}, so {then}", where, setup))
            continue
        if "File generated by pre-commit" not in text or f"--hook-type={stage}" not in text:
            what = f"the {stage} hook is another program's, so this repo's checks don't run in it"
            out.append(finding(id_, "fail", what, where, setup))
        elif not os.access(path, os.X_OK):
            fix = f"run `chmod 755 {path.relative_to(repo.root) if path.is_relative_to(repo.root) else path}`"
            out.append(finding(id_, "fail", f"the {stage} hook can't be run, so git skips it", where, fix))
    return out


@check("guards.hooks-answer", AREA, 1)
def hooks_answer(repo: Repo) -> list[Finding]:
    """Every rule the guard holds is tried for real: its planted tool calls go through the hook scripts."""
    run, id_ = proof.guard_planted(repo), "guards.hooks-answer"
    if run.broken:
        return [finding(id_, "fail", *guard_broken(repo, run.broken))]
    need = {(r, c) for r, c, kind in required(active(repo), strictness(repo), kinds(repo)) if kind == "guard-planted"}
    asked = {r for r, _ in need}
    need |= {(r, "the guard") for r, got in run.rules.items() if got.outcome == "failed" and r not in asked}
    out = []
    for rule, capability in sorted(need):
        got = run.rules.get(rule)
        if got is None or got.outcome != "passed":
            out.append(finding(id_, "fail", *guard_unproven(repo, rule, capability, got)))
    return out


@check("guards.hooks-ran", AREA, 1)
def hooks_ran(repo: Repo) -> list[Finding]:
    """The hooks work when they are called; whether Claude Code calls them shows only in their log."""
    log = repo.root / ".rekha/logs/hooks.jsonl"
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if log.is_file() else []:
        try:
            session = str(json.loads(line)["session"])
        except (ValueError, KeyError, TypeError):
            continue
        if not session.startswith("rekha-planted"):
            return []
    return [
        finding(
            "guards.hooks-ran",
            "info",
            "the hooks work when they are called, but no Claude Code session has called them in this folder yet, so "
            "health can't say that Claude Code uses them",
            ".rekha/logs/hooks.jsonl",
            "open `claude` in this folder, accept the question whether you trust it, and ask it something; Claude Code "
            "leaves a repo's settings out until then",
        )
    ]


@check("guards.rules-on", AREA, 1)
def rules_on(repo: Repo) -> list[Finding]:
    listed = repo.guard_config.get("rules")
    on = set(listed) if isinstance(listed, list) else set()
    off = [r["id"] for r in active(repo) if r["id"] not in on]
    if not off:
        return []
    what = f"the guard's settings leave out {', '.join(off)}, which the rule list has in force, so the guard skips it"
    fix = f"have the agent add it back to `rules` in {CONFIG}, under your decision"
    return [finding("guards.rules-on", "fail", what, CONFIG, fix)]


@check("guards.deny-rules", AREA, 1)
def deny_rules(repo: Repo) -> list[Finding]:
    id_ = "guards.deny-rules"
    permissions = _settings(repo).get("permissions")
    permissions = permissions if isinstance(permissions, dict) else {}
    denied = set(permissions.get("deny") or [])
    globs = [".env*", "//**/.env*"]  # R-SECRETS, whatever the role list says
    globs += (repo.guard_config.get("deny_read") or {}).get("globs") or []
    globs += _builder(repo).get("deny_read") or []
    missing = [
        f"{tool}({g})" for tool in ("Read", "Edit") for g in dict.fromkeys(globs) if f"{tool}({g})" not in denied
    ]
    out = []
    if missing:
        shown = ", ".join(missing[:6]) + (f" and {len(missing) - 6} more" if len(missing) > 6 else "")
        what = f"R-SECRETS: Claude Code isn't told to refuse {shown}, so only the hook stands before those files"
        out.append(finding(id_, "fail", what, SETTINGS, _settings_fix(repo)))
    if strictness(repo) == "high" and permissions.get("disableBypassPermissionsMode") != "disable":
        what = "a session can be started with every permission question switched off (bypass mode)"
        out.append(finding(id_, "fail", what, SETTINGS, _settings_fix(repo)))
    return out


def _builder(repo: Repo) -> dict[str, Any]:
    import tomllib

    rel = ".rekha/roles.toml"
    try:
        data = tomllib.loads((repo.root / rel).read_text(encoding="utf-8"))
        return data["role"]["builder"]
    except FileNotFoundError:
        raise RepoFileError(
            rel, f"{rel} is missing, so nothing says what an agent may read", put_back(repo, rel)
        ) from None
    except (OSError, ValueError, KeyError, TypeError):
        raise RepoFileError(rel, f"{rel} doesn't read as the role list", put_back(repo, rel)) from None


# --- what every session reads ----------------------------------------------------------------------------------------

ROOT_STUB, NESTED_STUB = "@AGENTS.md\n@docs/facts.md\n", "@AGENTS.md\n"


def _text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


@check("guards.claude-root", AREA, 1)
def claude_root(repo: Repo) -> list[Finding]:
    id_, out = "guards.claude-root", []
    if _text(repo.root / "CLAUDE.md") != ROOT_STUB:
        what = "it isn't exactly its two lines, `@AGENTS.md` and `@docs/facts.md`, so a session may miss the rules"
        out.append(finding(id_, "fail", what, "CLAUDE.md", "run `printf '@AGENTS.md\\n@docs/facts.md\\n' > CLAUDE.md`"))
    for rel in ("AGENTS.md", "docs/facts.md"):
        if not (_text(repo.root / rel) or "").strip():
            what = "it is missing or empty, and CLAUDE.md sends every session to it"
            out.append(finding(id_, "fail", what, rel, put_back(repo, rel)))
    return out


@check("guards.claude-nested", AREA, 1)
def claude_nested(repo: Repo) -> list[Finding]:
    out = []
    for rel in repo.tool(CHECKLIB).all_files(repo.root):
        folder, _, name = rel.rpartition("/")
        if name != "AGENTS.md" or not folder or folder.startswith((".claude/", ".worktrees/")):
            continue
        stub = f"{folder}/CLAUDE.md"
        if _text(repo.root / stub) != NESTED_STUB:
            what = f"it isn't exactly `@AGENTS.md`, so Claude Code doesn't read {rel} when it works there"
            fix = f"run `printf '@AGENTS.md\\n' > {stub}`"
            out.append(finding("guards.claude-nested", "fail", what, stub, fix))
    return out


# --- GitHub's side ---------------------------------------------------------------------------------------------------

OFF = {
    "pr-required": "a change can reach main without a pull request",
    "approvals-required": "a pull request can merge while `rekha/approvals`, which holds your recorded yes, is missing",
    "no-force-push": "main's history can be overwritten (a force-push)",
    "up-to-date-branch": "a pull request can merge without main's newest changes in it, so its checks prove little",
    "code-owner-review": "a change to the guard's own files can merge without the owner's review",
    "codeowners-valid": "GitHub can't read part of CODEOWNERS, so some guard files have no owner",
    "no-direct-push": "someone can push straight to main, past every check",
    "review-by-other": "a pull request can merge with nobody's approval",
    "owner-only-updates": "an account other than the owner's can update main",
}
LABELS = {
    "pr-required": "pull requests only",
    "no-force-push": "no force-push",
    "up-to-date-branch": "up-to-date branches",
    "code-owner-review": "the owner's review of guard files",
    "codeowners-valid": "CODEOWNERS",
    "no-direct-push": "no direct push",
    "review-by-other": "an approval",
    "owner-only-updates": "only the owner updates main",
    "approvals-required": "your recorded yes (`rekha/approvals`)",
}
OWNER_APPLIES = f"the owner runs `{APPLY}` in their own terminal, in this folder, with `gh` signed in as themselves"


def _label(item: str) -> str:
    return LABELS.get(item) or f"the `{item.removesuffix('-required')}` check"


@check("guards.server-side", AREA, 1)
def server_side(repo: Repo) -> list[Finding]:
    id_, where = "guards.server-side", "GitHub's protection of main"
    ended = on_github(repo, id_)
    if ended is not None:
        return [ended]
    data = protection(repo)
    states = {k: v for k, v in data["items"].items() if k != "agent-not-admin"}  # a check of its own
    out: list[Finding] = []
    for item in (k for k, v in states.items() if v == "off"):
        check_name = item.removesuffix("-required")
        what = OFF.get(item) or f"a pull request can merge while its `{check_name}` check is red or never ran"
        fix = OWNER_APPLIES
        if item == "codeowners-valid":
            errors = data.get("codeowners_errors") or []
            lines = "; ".join(f"line {e.get('line')}: {e.get('message')}" for e in errors[:3] if isinstance(e, dict))
            what += f" ({lines})" if lines else " (it may not be on main yet)"
            fix = "get .github/CODEOWNERS onto main as the render wrote it; a login in it must exist and have access"
        out.append(finding(id_, "fail", what, where, fix))
    unread = [k for k, v in states.items() if v not in ("on", "off", "not-available-on-plan")]
    if unread:
        what = f"GitHub didn't say whether these are on: {', '.join(map(_label, unread))}"
        out.append(finding(id_, "unknown", what, where, why_unread(repo)))
    absent = [k for k, v in states.items() if v == "not-available-on-plan"]
    if absent:
        what = (
            f"this repo's GitHub plan doesn't offer {', '.join(map(_label, absent))}. That leaves the pre-push hook on "
            "this computer and the checks on each pull request, and GitHub won't stop a merge while they are red"
        )
        fix = f"nothing on this plan. On a paid plan, or with a public repo, {OWNER_APPLIES}"
        out.append(finding(id_, "na", what, where, fix))
    return out


@check("guards.codeowners", AREA, 1)
def codeowners(repo: Repo) -> list[Finding]:
    id_, where, folder = "guards.codeowners", ".github/CODEOWNERS", "/docs/decisions/"
    if strictness(repo) == "low":
        what = "at Low risk no file waits for a code owner's review"
        return [finding(id_, "na", what, where, "nothing to do")]
    out = tool_findings(repo, id_, AREA, 1, "tools/checks/run.py", "guard-owners")
    reader = repo.tool("tools/checks/guard_owners.py")
    text = _text(repo.root / where) or ""
    owned = {parsed[0] for s in reader.rule_lines(text) if (parsed := reader.owners_of(s)) and parsed[1]}
    agent_merges = (repo.profile.get("answers") or {}).get("C2") == "agent"
    if agent_merges and folder in owned:
        what = (
            "you chose that an agent merges, but docs/decisions/ waits for your review, so every decision stops there"
        )
        fix = "have the agent take the docs/decisions/ line out, under your decision"
        out.append(finding(id_, "fail", what, where, fix))
    if not agent_merges and folder not in owned and not any("docs/decisions" in f.what for f in out):
        what = "docs/decisions/ has no owner, so a decision in your name can merge without your review"
        out.append(finding(id_, "fail", what, where, put_back(repo, where)))
    return out


@check("guards.agent-not-admin", AREA, 1)
def agent_not_admin(repo: Repo) -> list[Finding]:
    id_, where = "guards.agent-not-admin", "the repo's accounts on GitHub"
    ended = on_github(repo, id_)
    if ended is not None:
        return [ended]
    state = protection(repo)["items"].get("agent-not-admin")
    if state == "on":
        return []
    if state == "off":
        what = "the agent's account has admin rights, so it can merge past the checks and switch the protection off"
        fix = "on GitHub, open the repo's Settings, then Collaborators, and give the agent's account the Write role"
        return [finding(id_, "fail", what, where, fix)]
    if not (repo.profile.get("identities") or {}).get("agent_github_login"):
        what = "the agent's GitHub account isn't recorded, so whether it has admin rights can't be seen"
        fix = (
            "have the agent record it: `rekha identities --profile .rekha/profile.json --owner-login <you> --owner-id "
            "<your id> --agent-login <the agent's account> --from-origin`. The agent needs an account of its own"
        )
        return [finding(id_, "unknown", what, where, fix)]
    return [finding(id_, "unknown", "GitHub didn't say who has admin rights", where, why_unread(repo))]


@check("guards.admin-bypass", AREA, 1)
def admin_bypass(repo: Repo) -> list[Finding]:
    """What an admin can still do, from what GitHub reports, one sentence for each protection; said every time."""
    id_, where = "guards.admin-bypass", "GitHub's protection of main"
    ended = on_github(repo, id_)
    if ended is not None:
        return [ended] if ended.status == "na" else []
    try:
        data = protection(repo)
    except CantCheck:
        return []  # `guards.server-side` says why nothing is known
    said = " ".join(str(s) for s in data.get("admin-bypass") or [])
    if not said:
        return [
            finding(id_, "info", "what an admin can do past the protection couldn't be read", where, why_unread(repo))
        ]
    if data["items"].get("no-direct-push") == "off":
        fix = OWNER_APPLIES
    else:
        fix = "nothing to do: it is the owner's way out when the checks themselves break. Keep it to one admin"
    return [finding(id_, "info", said, where, fix)]


@check("guards.admins", AREA, 1)
def admins(repo: Repo) -> list[Finding]:
    id_, where = "guards.admins", "the repo's accounts on GitHub"
    ended = on_github(repo, id_)
    if ended is not None:
        return [ended] if ended.status == "na" else []
    try:
        said = protection(repo).get("admins") or {}
    except CantCheck:
        return []
    count = said.get("count")
    if count is None or (isinstance(count, int) and count > 1):
        fix = "on GitHub, open the repo's Settings, then Collaborators, and leave admin rights to the owner alone"
        return [
            finding(
                id_,
                "info",
                str(said.get("says") or "who has admin rights is unknown"),
                where,
                fix if count else why_unread(repo),
            )
        ]
    return []
