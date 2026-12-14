"""R-GEN and R-MIGR (section 05), with the owner's own `generated-path` and `immutable-path` nevers:
generated files are never edited by hand; a file under an immutable glob never changes once it is on
origin/main (or main, in a repo with no remote). CI's drift and migration checks are the other half.

Also the guard's own log folder (.rekha/logs): it holds the Stop hook's try counter, so while R-DONE
is in force only the guard writes there (an agent that could set the counter could stop with failing
checks).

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

from pathlib import Path

from guard import log, paths
from guard.config import Config, PathRule
from guard.message import broken
from guard.model import Decision, ToolCall
from guard.rules import stop_check

FIX_LOGS = "leave .rekha/logs alone; to finish, make the fast check pass or report the failure to the owner"
FIX_GIT = "put git on the PATH the agent's shell uses, or tell the owner (run make health)"


def _block(rule: PathRule, shown: str, what: str, fix: str | None = None, *, guess: bool = False) -> Decision:
    fix = fix or rule.fix
    if guess:
        fix = f"{fix.rstrip('.')}; {paths.GUESS_FIX}"
    return Decision("block", rule.rule, broken(rule.rule, shown, None, what, fix))


def _own_logs(rel: str) -> bool:
    logs = log.LOG_DIR.as_posix()
    return rel == logs or rel.startswith(logs + "/")


def check(call: ToolCall, cfg: Config) -> Decision | None:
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
