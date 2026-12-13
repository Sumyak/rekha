"""R-SECRETS deny-read (section 05, 07): no agent reads, edits or names in a command a secrets file
(`.env*`, ~/.ssh, ~/.aws, ~/.config, the agent's own credentials). The permission deny rules in
.claude/settings.json are the other half; this hook also catches Bash, symlinks and other spellings."""

from __future__ import annotations

from guard import paths
from guard.config import Config
from guard.message import broken
from guard.model import Decision, ToolCall

RULE = "R-SECRETS"
FIX = (
    "leave it closed: the app reads its settings from environment variables; if a value is missing, "
    "ask the owner to set it"
)


def check(call: ToolCall, cfg: Config) -> Decision | None:
    if not cfg.on(RULE) or not cfg.deny_read:
        return None
    for target in [*paths.read_targets(call), *paths.write_targets(call)]:
        if paths.matches(target.path, cfg.deny_read, cfg.root, ignore_case=True):
            what = "this file holds secrets; agents never read, edit or pass it to a command"
            return Decision("block", RULE, broken(RULE, target.raw, None, what, FIX))
    # a search pattern that picks the file out without naming it (Grep's glob `.e*`)
    key = {"Grep": "glob", "Glob": "pattern"}.get(call.tool)
    pattern = call.input.get(key) if key else None
    if isinstance(pattern, str) and pattern:
        base = call.input.get("path")
        folder = paths.lexical(base, call.cwd) if isinstance(base, str) and base else call.cwd
        hit = paths.reaches(pattern, cfg.deny_read, folder)
        if hit:
            what = f"the search pattern picks out {hit}, which holds secrets; agents never read it"
            return Decision("block", RULE, broken(RULE, pattern, None, what, FIX))
    return None
