"""Action pins (R052): whether a workflow file changed only in the commits its GitHub Actions are pinned to.

A pinned action is one `uses:` line: `uses: owner/repo[/path]@<commit> # <version>`. Renovate's action
updates move the commit and the version in the comment, and nothing else. The owner's standing decision
lets that through (stack.toml [action_pins]; accept_edit.py records it, ci.py checks it); any other change
to the file needs the owner's own decision. Both read the change here, so they agree. Standard library only.
"""

from __future__ import annotations

import re

USES = re.compile(
    r"(?P<lead>[ \t]*(?:-[ \t]+)?uses:[ \t]*)"
    r"(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+)"
    r"@(?P<ref>[^\s#]+)"
    r"(?P<comment>(?:[ \t]+#[^\r\n]*)?)"
    r"(?P<end>\r?\n?)"
)
DIGEST = re.compile(r"[0-9a-f]{40}")  # a full commit, as Renovate pins it (pinDigests)


def other_change(before: str, after: str) -> str | None:
    """None when `after` is `before` with only action pins moved: each changed line is a `uses:` line in the
    same place, for the same action, now pinned to a full commit; its version comment may change too.
    Otherwise what else changed, in a few words, for the message."""
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    if len(old) != len(new):
        return f"lines were added or removed ({len(old)} lines before, {len(new)} after)"
    for number, (a, b) in enumerate(zip(old, new, strict=True), start=1):
        if a == b:
            continue
        was, now = USES.fullmatch(a), USES.fullmatch(b)
        if was is None or now is None:
            return f"line {number} isn't an action pin: {b.strip()[:80]}"
        if was["lead"] != now["lead"] or was["end"] != now["end"]:
            return f"line {number} changes more than the pin"
        if was["action"] != now["action"]:
            return f"line {number} changes which action runs ({was['action']} to {now['action']})"
        if DIGEST.fullmatch(now["ref"]) is None:
            return f"line {number} pins {now['action']} to `{now['ref'][:60]}`, not a full commit digest"
    return None
