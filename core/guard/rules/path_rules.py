"""R-GEN and R-MIGR (section 05), with the owner's own `generated-path` and `immutable-path` nevers:
generated files are never edited by hand; a file under an immutable glob never changes once it is on
origin/main (or main, in a repo with no remote). CI's drift and migration checks are the other half.

Also the guard's own log folder (.rekha/logs): it holds the Stop hook's try counter, so while R-DONE
is in force only the guard writes there (an agent that could set the counter could stop with failing
checks).

And the session's transcript (R056), at every level, whatever a decision says: the folder of the hook's
`transcript_path`, and Claude Code's `projects` folder above it (`~/.claude/projects`, or under
CLAUDE_CONFIG_DIR), where the owner's typed yes is read. An agent that could write there could put words
in the owner's mouth.

Accepted limits (the hook reads one call's text; CI's tools/guard/ci.py, which diffs the whole PR, is
the backstop for each): `git reset --hard`, `git stash pop` or `apply`, `git clean`, a
`git checkout <branch>` switch, `git merge`, `git rebase`, `git cherry-pick`, `git revert`,
`git checkout-index` and `git read-tree -u` change many files at once, which the hook doesn't list
path by path; `git apply` or `git am` reading a patch from stdin, or from a patch file written earlier
in the same call, isn't read, and neither is an archive (`tar -x`, `unzip`), a folder made and
copied in one call, or a tree fetched and restored from in one call (`git fetch … && git checkout
FETCH_HEAD -- …` brings in files git can't list yet); file names that arrive at run time
(`rm $(cat list)`, `"$F"` set outside the call, rsync `--files-from`) aren't known; `find -L` and
`cp -L` (rsync `-L`) follow links inside a folder that the walk doesn't; a change to the index alone
(`git restore --staged --source=…`, `git reset <tree> -- <path>`) is no file change, so a commit made
from it is CI's to catch. In CI, a decision
file the agent wrote itself can name a guard file; CODEOWNERS on docs/decisions/ and a person merging
are what stop that (plan 03)."""

from __future__ import annotations

import os
from pathlib import Path

from guard import log, paths
from guard.config import Config, PathRule
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules import stop_check

FIX_LOGS = "leave .rekha/logs alone; to finish, make the fast check pass or report the failure to the owner"
FIX_GIT = "put git on the PATH the agent's shell uses, or tell the owner (run make health)"
TRANSCRIPTS = "R-ASK"  # the rule whose yes the transcript holds (R056)
FIX_TRANSCRIPT = (
    "leave Claude Code's transcripts alone: they are where the owner's typed yes is read, so nothing but "
    "Claude Code writes there"
)


def transcript_folders(call: ToolCall) -> list[Path]:
    """The folders the session's transcripts live in: the transcript's own, and the `projects` folder
    above it, plus Claude Code's usual `projects` folders, followed through links."""
    found: list[Path] = [Path.home() / ".claude" / "projects"]
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    if config:
        found.append(Path(config) / "projects")
    if call.transcript:
        own = Path(call.transcript).parent
        found.append(own)
        if own.parent.name == "projects":
            found.append(own.parent)
    out: list[Path] = []
    for folder in found:
        for form in (Path(os.path.normpath(folder)), Path(os.path.realpath(folder))):
            if form not in out:
                out.append(form)
    return out


def _inside(path: Path, folders: list[Path]) -> bool:
    forms = {Path(os.path.normpath(path)), Path(os.path.realpath(path))}
    return any(form == folder or folder in form.parents for form in forms for folder in folders)


def _transcripts(call: ToolCall) -> Decision | None:
    folders = transcript_folders(call)
    for target in paths.write_targets(call):
        if target.unknown:
            continue
        if _inside(target.path, folders):
            what = "Claude Code's session transcripts are never written by the agent"
            if target.guess:
                what += " (the command may write there; the guard can't read all of it)"
            return Decision("block", TRANSCRIPTS, broken(TRANSCRIPTS, target.raw, None, what, FIX_TRANSCRIPT))
        if target.delete and any(target.path == f or target.path in f.parents for f in folders):
            what = "deleting this would delete Claude Code's session transcripts"
            return Decision("block", TRANSCRIPTS, broken(TRANSCRIPTS, target.raw, None, what, FIX_TRANSCRIPT))
    return None


def _block(rule: PathRule, shown: str, what: str, fix: str | None = None, *, guess: bool = False) -> Decision:
    fix = fix or rule.fix
    if guess:
        fix = f"{fix.rstrip('.')}; {paths.GUESS_FIX}"
    return Decision("block", rule.rule, broken(rule.rule, shown, None, what, fix))


def _own_logs(rel: str) -> bool:
    logs = log.LOG_DIR.as_posix()
    return rel == logs or rel.startswith(logs + "/")


def check(call: ToolCall, cfg: Config) -> Decision | None:
    transcripts = _transcripts(call)
    if transcripts is not None:
        return transcripts
    if not (cfg.generated or cfg.immutable or cfg.stop.enabled):
        return None
    refs: dict[Path, str | None] = {}
    for target in paths.write_targets(call):
        if cfg.stop.enabled:
            for file in paths.touched(target, cfg.root):
                if _own_logs(file.rel) and (target.delete or not target.guess or file.path.exists()):
                    what = "the guard's own log and Stop counter are written only by the guard"
                    return Decision("block", stop_check.RULE, broken(stop_check.RULE, file.rel, None, what, FIX_LOGS))
        verb = "deleted" if target.delete else "edited"
        may = f"the command may {'delete' if target.delete else 'change'} it (the guard can't read all of the command)"
        for file in paths.touched(target, cfg.root):
            for rule in cfg.generated:
                if file.hit(rule.globs):
                    if target.guess:
                        return _block(
                            rule, file.rel, f"a generated file is never changed by hand, and {may}", guess=True
                        )
                    return _block(rule, file.rel, f"a generated file is {verb} by hand")
            for rule in cfg.immutable:
                if not file.hit(rule.globs):
                    continue
                try:
                    committed = paths.on_main(file.top, file.rel, cfg.protected_branches, refs)
                except paths.GitUnavailable as e:
                    return _block(rule, file.rel, f"{e}, so the guard can't tell whether the file is merged", FIX_GIT)
                if committed and target.guess:
                    return _block(
                        rule, file.rel, f"this file is on origin/main and never changes, and {may}", guess=True
                    )
                if committed:
                    return _block(rule, file.rel, f"this file is on origin/main and is never {verb}")
    return None
