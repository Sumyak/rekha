"""Level 1, Guarded: the guard is in place, unchanged, and really stops what it must.

- what is there: Rekha's files as the manifest records them, and the settings that make Claude Code run the guard;
- what happens: the guard's own `--check` sends it a few calls, with the Python Claude Code will run it with;
- what GitHub answers: the protection of main.

What can't be seen is `unknown` and holds the level back. With no GitHub remote there is nothing on a server to
check, and the report says what that leaves. Written by Rekha; standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import re
import shlex
import shutil
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from health import gitread
from health.model import Finding, Status
from health.registry import check
from health.repo import PROFILE, CantCheck, Repo, RepoFileError
from health.rulelist import CHECKLIB, decided, put_back

AREA = "guards"
SETTINGS, MANIFEST, GUARD = ".claude/settings.json", ".rekha/manifest.json", ".claude/guard/guard.py"
APPLY = "python3 tools/merge.py --protect --apply"
MOST = 8  # changed files named one by one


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
    name: str = ""  # `owner/repo`, when it is on GitHub


def remote(repo: Repo) -> Remote:
    """Whether this repo is on GitHub, through `origin`, and what to do when it can't tell."""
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
    if at := _GITHUB.match(hosted.get("origin", "")):
        return Remote("github", name=at.group(1))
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
        "it: Rekha knows GitHub's protection only",
    )


def not_on_github(id_: str) -> Finding:
    return finding(
        id_,
        "na",
        "this repo isn't on GitHub, so no server holds main and nothing checks it at night: only this computer does "
        "(the guard and the pre-push hook), and a person can step past them",
        "git remotes",
        "nothing to do while it stays on this computer. Once it is on GitHub, the owner switches the protection on "
        f"with `{APPLY}`",
    )


# What `make merge`'s `--protect` switches on (tools/merge.py), and what its absence lets through.
WANTED = {
    "pull requests only": "a change can reach main without a pull request",
    "the `verify` check": "a pull request can merge while its `verify` check is red or never ran",
    "no force-push": "main's history can be overwritten (a force-push)",
}


def protection(repo: Repo) -> set[str] | None:
    """Which of WANTED hold main on GitHub, by its branch protection and its rulesets; None when this repo's plan
    offers neither. Raises CantCheck when GitHub gives no answer."""

    def work() -> set[str] | None:
        name = remote(repo).name
        # The owner's shell can point `gh` at another repo or host; the address is this one's.
        env: dict[str, str | None] = {"GH_REPO": None, "GH_HOST": None}
        ruled = repo.run(["gh", "api", f"repos/{name}/rules/branches/main"], 60, env=env)
        guarded = repo.run(["gh", "api", f"repos/{name}/branches/main/protection"], 60, env=env)
        held: set[str] = set()
        rules, branch = _json(ruled.stdout), _json(guarded.stdout)
        if ruled.returncode == 0 and isinstance(rules, list):
            kinds = {str(r.get("type")): r.get("parameters") or {} for r in rules if isinstance(r, dict)}
            checks = kinds.get("required_status_checks", {}).get("required_status_checks") or []
            held |= {"pull requests only"} if "pull_request" in kinds else set()
            held |= {"no force-push"} if "non_fast_forward" in kinds else set()
            held |= {"the `verify` check"} if any(c.get("context") == "verify" for c in checks) else set()
        if guarded.returncode == 0 and isinstance(branch, dict):
            needed = branch.get("required_status_checks") or {}
            held |= {"pull requests only"} if branch.get("required_pull_request_reviews") else set()
            held |= {"no force-push"} if not (branch.get("allow_force_pushes") or {}).get("enabled") else set()
            held |= {"the `verify` check"} if "verify" in (needed.get("contexts") or []) else set()
            return held
        said = guarded.stdout + guarded.stderr
        if held == set(WANTED) or "Branch not protected" in said:
            return held
        if "Upgrade to GitHub" in said:
            return None
        raise CantCheck("GitHub's protection of main", "GitHub didn't say how main is protected", why_unread(repo))

    answer: set[str] | None = repo.once("protection", work)
    return answer


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def why_unread(repo: Repo) -> str:
    """The fix for a GitHub that didn't answer: no `gh`, not logged in, or logged in without the rights."""

    def work() -> str:
        if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
            return (
                "a cloud session's GitHub login may not read this: look at Settings › Branches on GitHub, or run "
                "`make health` on a computer where `gh` is signed in as the owner"
            )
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


def unchecked(repo: Repo) -> bool:
    """GitHub's automatic checks don't run on this repository, and `make merge` is the way to merge (R086)."""
    return (repo.profile.get("identities") or {}).get("github_checks") is False


def on_github(repo: Repo, id_: str) -> Finding | None:
    """The finding that ends a check which needs GitHub when this repo isn't there, or can't be seen there."""
    at = remote(repo)
    if at.kind == "none":
        return not_on_github(id_)
    return finding(id_, "unknown", at.what, "git remotes", at.fix) if at.kind == "unread" else None


# Registered first, so it is printed first among the `info` lines (R047).
@check("guards.ci-runs", AREA, 1)
def ci_runs(repo: Repo) -> list[Finding]:
    """Main requires a check that never runs, so nothing merges. It is said, and lowers nothing: a
    plan without Actions would otherwise never reach level 1."""
    id_ = "guards.ci-runs"
    ended = on_github(repo, id_)
    if ended is not None:
        return [ended] if ended.status == "na" else []  # `guards.server-side` says the rest
    if unchecked(repo):
        what = (
            "run by `make merge`: GitHub's automatic checks don't run on this repository, so this computer runs "
            "them on each pull request, before the merge"
        )
        fix = (
            "nothing to do. If pull requests still get red marks, switch GitHub's checks off: `gh api --method PUT "
            f"repos/{remote(repo).name}/actions/permissions -F enabled=false`. docs/deploy.md says how a computer runs "
            "the nightly checks"
        )
        return [finding(id_, "na", what, ".github/workflows", fix)]
    try:
        if "the `verify` check" not in (protection(repo) or set()):
            return []
    except CantCheck:
        return []
    since = (repo.today - timedelta(days=30)).isoformat()
    ask = f"repos/{remote(repo).name}/actions/workflows/verify.yml/runs?created=%3E%3D{since}&per_page=50"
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
    """Rekha's own files are as it wrote them, or the owner decided the change. A repo's own files are its own."""
    id_ = "guards.owned-unchanged"
    files = repo.manifest.get("files") if isinstance(repo.manifest, dict) else None
    if not isinstance(files, dict) or not files:
        raise RepoFileError(MANIFEST, "it lists no files, so nothing says which are Rekha's", put_back(repo, MANIFEST))
    changed: list[Finding] = []
    recorded = repo.manifest.get("profile_sha256")
    if recorded and repo.tool("tools/rules.py").profile_sha256(repo.profile) != recorded:
        what = "the answers in it changed, and the repo wasn't written again from them, so its rules are for others"
        fix = f"run `rekha render --profile {PROFILE}`, or undo the change with `git checkout HEAD -- {PROFILE}`"
        changed.append(finding(id_, "fail", what, PROFILE, fix))
    for rel, entry in sorted(files.items()):
        if isinstance(entry, dict) and entry.get("kind") == "owned" and (f := _owned(repo, rel, entry)):
            changed.append(f)
    if len(changed) <= MOST:
        return changed
    rest = changed[MOST:]
    names = ", ".join(f.where for f in rest[:20]) + (", and others" if len(rest) > 20 else "")
    what = f"{len(rest)} more of Rekha's files are changed or missing in the same way ({names})"
    fix = "undo each one as above; `make health ONLY=owned-unchanged` names the next ones once these are right"
    return [*changed[:MOST], finding(id_, "fail", what, "Rekha's files", fix)]


def _owned(repo: Repo, rel: str, entry: dict[str, Any]) -> Finding | None:
    id_, path = "guards.owned-unchanged", repo.root / rel

    def right(data: bytes) -> bool:
        return hashlib.sha256(data).hexdigest() == entry.get("sha256")

    if entry.get("mode") == "link":
        # git writes a plain file with the target in it where links are off
        there = os.readlink(path).encode() if path.is_symlink() else path.read_bytes() if path.is_file() else None
        if there is not None and right(there):
            return None
        fix = f"run `git checkout HEAD -- {rel}`, or write it again: `rekha render --profile {PROFILE}`"
        return finding(id_, "fail", "this link of Rekha's is missing or points elsewhere", rel, fix)
    if not path.is_file() or path.resolve() != repo.root.resolve() / rel:
        back = gitread.restore(repo, rel, right)
        what = "this file of Rekha's is missing"
        if path.exists() or path.is_symlink():
            what = "this file of Rekha's is a link (or in a folder that is one), so another file can stand in for it"
        fix = f"put it back: `{back}`" if back else f"write it again: `rekha render --profile {PROFILE}`"
        return finding(id_, "fail", what, rel, fix)
    if not right(path.read_bytes()):
        if decided(repo, rel):
            return None
        back = gitread.restore(repo, rel, right)
        keep = "if you decided it, have the agent record that with `make decision`, naming the file"
        fix = f"undo the change with `{back}`, or, {keep}" if back else keep
        return finding(id_, "fail", "this file of Rekha's was changed, and no decision records it", rel, fix)
    mode = "755" if path.stat().st_mode & stat.S_IXUSR else "644"
    if mode != entry.get("mode"):
        may = "can't be run any more" if mode == "644" else "can be run as a program, and shouldn't be"
        return finding(id_, "fail", f"this file of Rekha's {may}", rel, f"run `chmod {entry.get('mode')} {rel}`")
    return None


# --- the guard and git's hooks ---------------------------------------------------------------------------------------

COMMAND = f'python3 "${{CLAUDE_PROJECT_DIR}}/{GUARD}"'
# The last one stands for every tool of a connector, such as a host's own.
SEES = ("Bash", "Monitor", "Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "mcp__host__deploy")
# The only keys the guard's hook entry has. Any other can keep it from stopping a call: `async` runs it in the
# background, `if` leaves calls out (the hooks reference's table of fields).
HOOK_KEYS = {"type", "command", "timeout"}
GIT_HOOKS = ("pre-commit", "pre-push")


def _settings(repo: Repo) -> dict[str, Any]:
    def work() -> dict[str, Any]:
        try:
            data = json.loads((repo.root / SETTINGS).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            what = "it is missing" if isinstance(exc, FileNotFoundError) else "it can't be read"
            raise RepoFileError(
                SETTINGS, f"{what}, so Claude Code doesn't run the guard", put_back(repo, SETTINGS)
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
    return [*_agent_hook(repo), *_switched_off(repo), *_git_hooks(repo)]


def _agent_hook(repo: Repo) -> list[Finding]:
    hooks = _settings(repo).get("hooks")
    groups = hooks.get("PreToolUse") if isinstance(hooks, dict) else None
    runs = [
        group.get("matcher")
        for group in (groups if isinstance(groups, list) else [])
        if isinstance(group, dict)
        for hook in group.get("hooks") or []
        if isinstance(hook, dict) and hook.get("command") == COMMAND and set(hook) <= HOOK_KEYS
    ]
    unseen = [t for t in SEES if not any(_sees(m, t) for m in runs)]
    if not unseen:
        return []
    why = f" before {', '.join(unseen)}" if runs else ""
    what = f"Claude Code isn't told to run the guard{why}, so nothing stops the few things nobody can undo"
    return [finding("guards.hooks-installed", "fail", what, SETTINGS, _settings_fix(repo))]


# Where an organisation's own settings for Claude Code are, on a Mac and on Linux; nothing in the repo outranks them.
MANAGED = (Path("/Library/Application Support/ClaudeCode"), Path("/etc/claude-code"))
MANAGED_PLIST = Path("/Library/Managed Preferences/com.anthropic.claudecode.plist")
# In a settings file's `env`, what keeps git's hooks, or the checks in them, from running in the agent's commands.
PAST_GIT_HOOKS = re.compile(r"SKIP|PRE_COMMIT_\w+|GIT_(CONFIG\w*|DIR|WORK_TREE|INDEX_FILE)")


def _settings_files(repo: Repo) -> Iterator[tuple[Path, str, bool]]:
    """Every file Claude Code takes settings from here: (path, how to call it, the organisation's?). In a worktree it
    reads the main folder's settings.local.json, not the worktree's."""
    local = ".claude/settings.local.json"
    yield repo.root / SETTINGS, SETTINGS, False
    yield repo.root / local, local, False
    common = (gitread.git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip()
    main = Path(common).parent if Path(common).name == ".git" else repo.root
    if common and main.resolve() != repo.root.resolve():
        yield main / local, f"{local} in the main folder ({main}), which Claude Code reads in every worktree", False
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    yield home / "settings.json", "your own Claude Code settings on this computer (settings.json)", False
    theirs = "your organisation's Claude Code settings on this computer"
    for folder in MANAGED:
        yield folder / "managed-settings.json", theirs, True
        for path in sorted((folder / "managed-settings.d").glob("*.json")):
            yield path, theirs, True
    for path in (MANAGED_PLIST, *sorted(MANAGED_PLIST.parent.glob(f"*/{MANAGED_PLIST.name}"))):
        yield path, theirs, True


def _switched_off(repo: Repo) -> list[Finding]:
    """What outside the hooks' own entries keeps them from running: every file that can say so is read."""
    id_, out = "guards.hooks-installed", []
    for path, where, managed in _settings_files(repo):
        try:
            raw = path.read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            what = "this file can't be read, so whether it switches the hooks off can't be seen"
            out.append(finding(id_, "unknown", what, where, f"make it readable for you: {path}"))
            continue
        try:
            data = plistlib.loads(raw) if path.suffix == ".plist" else json.loads(raw.decode("utf-8-sig"))
        except (ValueError, plistlib.InvalidFileException):
            continue  # Claude Code leaves a file it can't read out, and so what it says
        if not isinstance(data, dict):
            continue
        ask = "ask whoever manages this computer to take the `{}` line out of it"
        if data.get("disableAllHooks"):
            what = "every Claude Code hook is switched off here, the guard too"
            fix = ask.format("disableAllHooks") if managed else "take the `disableAllHooks` line out of it"
            out.append(finding(id_, "fail", what, where, fix))
        if managed and data.get("allowManagedHooksOnly"):
            what = "Claude Code runs only your organisation's own hooks here, so it leaves out the guard"
            out.append(finding(id_, "fail", what, where, ask.format("allowManagedHooksOnly")))
        env = data.get("env")
        for name in sorted(k for k, v in env.items() if v) if isinstance(env, dict) else []:
            if PAST_GIT_HOOKS.fullmatch(name):  # its value is never shown: an `env` can hold a secret
                what = f"it sets `{name}` for every command the agent runs, which can keep git's hooks from checking"
                out.append(finding(id_, "fail", what, where, f"take the `{name}` line out of its `env`"))
    if os.environ.get("SKIP"):
        what = "`SKIP` is set in this terminal, which makes git's hooks leave checks out"
        out.append(
            finding(id_, "fail", what, "this terminal", "run `unset SKIP`, and take it out of your shell's settings")
        )
    return out


def _settings_fix(repo: Repo) -> str:
    """The version the render wrote, when this branch has it: the first commit's."""
    first = (gitread.git(repo, "log", "--reverse", "--format=%H", "--", SETTINGS) or "").split()
    if first and gitread.blob(repo, first[0], SETTINGS) is not None:
        return f"put back that part as `git show {first[0][:12]}:{SETTINGS}` has it; the guard refuses an agent this"
    return "re-render the repo (`rekha render`), which writes it again"


# The lines of the hook `pre-commit install` writes, without its comments and its two settings.
PRE_COMMIT = """\
HERE="$(cd "$(dirname "$0")" && pwd)"
ARGS+=(--hook-dir "$HERE" -- "$@")
if [ -x "$INSTALL_PYTHON" ]; then
    exec "$INSTALL_PYTHON" -mpre_commit "${ARGS[@]}"
elif command -v pre-commit > /dev/null; then
    exec pre-commit "${ARGS[@]}"
else
    echo '`pre-commit` not found.  Did you forget to activate your virtualenv?' 1>&2
    exit 1
fi
"""


def _lines(text: str) -> tuple[list[str], dict[str, str]]:
    """A hook's lines without comments and blank ones, its two settings apart."""
    lines, settings = [], {}
    for raw in text.splitlines():
        s = raw.strip()
        if m := re.match(r"(INSTALL_PYTHON|ARGS)=(.*)", s):
            lines.append(f"{m.group(1)}=")
            settings[m.group(1)] = m.group(2)
        elif s and not s.startswith("#"):
            lines.append(s)
    return lines, settings


def _as_installed(repo: Repo, text: str, stage: str) -> bool:
    """Whether a git hook is what `pre-commit install` writes, for this repo's settings, run by its own Python (a
    worktree's hooks are the main folder's, so the Python of any of the repo's folders will do)."""
    shapes = [_lines("INSTALL_PYTHON=\nARGS=\n" + PRE_COMMIT)[0]]
    for path in (repo.root / ".venv").glob("lib/python*/site-packages/pre_commit/resources/hook-tmpl"):
        shapes.append(_lines(path.read_text(encoding="utf-8", errors="replace"))[0])  # as this version writes it
    lines, settings = _lines(text)
    if lines not in shapes or not text.startswith("#!/usr/bin/env bash\n"):
        return False
    if settings["ARGS"] != f"(hook-impl --config=.pre-commit-config.yaml --hook-type={stage})":
        return False
    try:
        [python] = shlex.split(settings["INSTALL_PYTHON"])
    except ValueError:
        return False
    listed = (gitread.git(repo, "worktree", "list", "--porcelain") or "").splitlines()
    roots = {Path(s.removeprefix("worktree ")).resolve() for s in listed if s.startswith("worktree ")}
    folder = Path(python).parent  # not resolved further: the program itself is a link to the Python it was made from
    return Path(python).name.startswith("python") and folder.resolve() in {
        (root / ".venv/bin").resolve() for root in {*roots, repo.root.resolve()}
    }


def _git_hooks(repo: Repo) -> list[Finding]:
    id_, out = "guards.hooks-installed", []
    setup = "run `make setup`, which installs them"
    said = gitread.git(repo, "rev-parse", "--show-toplevel", "--git-path", "hooks")
    if said is None or Path(said.splitlines()[0]).resolve() != repo.root.resolve():
        what = "this folder isn't a git repo of its own, so no git hook checks a commit or a push"
        return [finding(id_, "fail", what, "this folder", "run `git init -b main` here, then `make setup`")]
    folder = repo.root / said.splitlines()[1]
    set_to = (gitread.git(repo, "config", "--get-regexp", "^core.hookspath$") or "").split(maxsplit=1)
    elsewhere = set_to[1].strip() if len(set_to) == 2 else ""
    if elsewhere:
        setup = (
            "run `git config --show-origin --get-regexp hookspath`: it names the file with the setting that sends git "
            "to another folder. Take that line out of it, then run `make setup`"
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
        elif not _as_installed(repo, text, stage):
            what = f"the {stage} hook isn't as `make setup` installed it, so it may check nothing"
            again = setup if elsewhere else f"delete {path}, then run `make setup`, which installs it again"
            out.append(finding(id_, "fail", what, where, again))
        elif not os.access(path, os.X_OK):
            fix = f"run `chmod 755 {path.relative_to(repo.root) if path.is_relative_to(repo.root) else path}`"
            out.append(finding(id_, "fail", f"the {stage} hook can't be run, so git skips it", where, fix))
    return out or _push_hook(folder / "pre-push.legacy", setup)


def _push_hook(path: Path, setup: str) -> list[Finding]:
    """The part of the pre-push hook that keeps an agent off main where Claude Code doesn't run the guard."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if re.search(r"^(?!\s*#).*tools/ask_guard\.py --push", text, re.M) and os.access(path, os.X_OK):
        return []
    what = "nothing but the guard stops an agent's push to main, and the guard doesn't run in every cloud session"
    fix = f"add the line that starts tools/ask_guard.py --push to your own hook, {path}" if text else setup
    return [finding("guards.hooks-installed", "fail", what, "git's pre-push hook", fix)]


@check("guards.hooks-answer", AREA, 1)
def hooks_answer(repo: Repo) -> list[Finding]:
    """The guard is tried, not only looked at, with the Python Claude Code runs it with: this computer's own."""
    id_, again = "guards.hooks-answer", f"run `python3 {GUARD} --check` to see it"
    done = repo.run(["python3", GUARD, "--check"], 60)
    if done.returncode == 0 and "The guard works." in done.stdout:
        return []
    if done.returncode == 127:
        what = "there is no `python3` on this computer, and Claude Code runs the guard with it, so it stops nothing"
        return [finding(id_, "fail", what, "this computer", f"install Python 3 (python.org), then {again}")]
    lines = [s.strip() for s in (done.stdout + "\n" + done.stderr).splitlines() if s.strip()]
    said = lines[-1][:300].rstrip(".") if lines else "it answers nothing when it is tried"
    fix = f"{again}; if the file was changed, {put_back(repo, GUARD)}"
    return [finding(id_, "fail", f"the guard doesn't stop what it must: {said}", GUARD, fix)]


@check("guards.hooks-run", AREA, 1)
def hooks_run(repo: Repo) -> list[Finding]:
    """Files can be right and the guard still off: some of Claude Code's cloud sessions run no hook of a repo's. It is
    said, and lowers nothing: it is about this session, not this repo."""
    if os.environ.get("CLAUDE_CODE_REMOTE") != "true":
        return []
    what = (
        "this is a cloud session. A thread of a project, or a session with several repositories, runs none of a repo's "
        "hooks, so the guard and the settings that refuse `.env` may be off in it. Git's hooks, the checks and "
        "GitHub's protection hold as anywhere"
    )
    fix = f"run `python3 {GUARD} --here` to see it. Where it is off, keep real keys out of the cloud environment"
    return [finding("guards.hooks-run", "info", what, "this session", fix)]


# The other programs that run the guard: the file that makes them, the commands they are started with and the folder
# they keep in the home folder (a desktop app has no command), and what the guard can't do there. Rekha's
# adapters/<tool>/README.md says where each comes from.
OTHER_AGENTS = (
    (
        ".codex/hooks.json",
        ("codex", "~/.codex"),
        "Codex runs the guard only once you trust this folder and the guard itself, and never in its cloud. It doesn't "
        "see what Codex types into a program that already runs",
        "open `codex` in this folder, say that you trust it, then `/hooks` and trust the guard; again when "
        ".codex/hooks.json changes",
    ),
    (
        ".cursor/hooks.json",
        ("cursor", "cursor-agent", "grok", "~/.cursor", "~/.grok"),
        "Cursor (Grok Build) runs the guard only in a folder you trust. The guard doesn't see what it types into a "
        "program that already runs, and in its cloud not the first look around",
        "trust this folder when it asks (`/hooks-trust` in the terminal program)",
    ),
    (
        ".gemini/settings.json",
        ("gemini", "~/.gemini"),
        "Gemini CLI reads this repo's settings only in a folder you trust: without it there is no guard and no page of "
        "rules, and `--skip-trust` lets it work like that",
        "open `gemini` in this folder and trust it; in a script set GEMINI_CLI_TRUST_WORKSPACE=true, and leave out "
        "--skip-trust",
    ),
    (
        ".agents/hooks.json",
        ("agy",),
        "Antigravity runs the guard only in a folder you trust, and goes on without it when it fails. Rekha has this "
        "from its documentation only, and never saw it run",
        "trust this folder when it asks, then ask it to run `python3 .claude/guard/guard.py --here`: it must be "
        "refused",
    ),
)


def _here(sign: str) -> bool:
    return Path(sign).expanduser().is_dir() if sign.startswith("~") else shutil.which(sign) is not None


@check("guards.other-agents", AREA, 1)
def other_agents(repo: Repo) -> list[Finding]:
    """What the guard can't do in the other programs on this computer. It is said, and lowers nothing."""
    return [
        finding("guards.other-agents", "info", what, rel, fix)
        for rel, signs, what, fix in OTHER_AGENTS
        if (repo.root / rel).is_file() and any(map(_here, signs))
    ]


@check("guards.deny-rules", AREA, 1)
def deny_rules(repo: Repo) -> list[Finding]:
    permissions = _settings(repo).get("permissions")
    denied = set((permissions if isinstance(permissions, dict) else {}).get("deny") or [])
    if "Read(.env)" in denied:
        return []
    what = "R-SECRETS: Claude Code isn't told to refuse reading `.env`, so only the guard stands before it"
    return [finding("guards.deny-rules", "fail", what, SETTINGS, _settings_fix(repo))]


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


@check("guards.server-side", AREA, 1)
def server_side(repo: Repo) -> list[Finding]:
    id_, where = "guards.server-side", "GitHub's protection of main"
    owner = f"the owner runs `{APPLY}` in their own terminal, in this folder, with `gh` signed in as themselves"
    ended = on_github(repo, id_)
    if ended is not None:
        return [ended]
    if unchecked(repo):
        what = (
            "nothing on GitHub guards main here: GitHub won't stop a push or a merge. `make merge` is the way in, with "
            "the pre-push hook and the guard on this computer, and a person can step past all three"
        )
        return [finding(id_, "na", what, where, f"nothing while GitHub's checks don't run. Once they can, {owner}")]
    held = protection(repo)
    if held is None:
        what = (
            "this repo's GitHub plan can't protect main. That leaves the pre-push hook on this computer, the checks on "
            "each pull request and the nightly run. GitHub won't stop a merge while they are red"
        )
        return [finding(id_, "na", what, where, f"nothing on this plan. On a paid one, or with a public repo, {owner}")]
    return [finding(id_, "fail", what, where, owner) for item, what in WANTED.items() if item not in held]
