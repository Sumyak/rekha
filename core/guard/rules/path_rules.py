"""R-GEN and R-MIGR (section 05), with the owner's own `generated-path` and `immutable-path` nevers:
generated files are never edited by hand; a file under an immutable glob never changes once it is on
origin/main (or main, in a repo with no remote). CI's drift and migration checks are the other half."""

from __future__ import annotations

from pathlib import Path

from guard import paths
from guard.config import Config, PathRule
from guard.message import broken
from guard.model import Decision, ToolCall

FIX_GIT = "put git on the PATH the agent's shell uses, or tell the owner (run make health)"


def _block(rule: PathRule, shown: str, what: str, fix: str | None = None, *, guess: bool = False) -> Decision:
    fix = fix or rule.fix
    if guess:
        fix = f"{fix.rstrip('.')}; {paths.GUESS_FIX}"
    return Decision("block", rule.rule, broken(rule.rule, shown, None, what, fix))


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if not (cfg.generated or cfg.immutable):
        return None
    refs: dict[Path, str | None] = {}
    for target in paths.write_targets(call):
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
