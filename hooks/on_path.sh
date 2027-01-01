#!/bin/sh
# Puts Rekha's command, scripts/rekha, on the PATH of the commands Claude runs in this session: a repo Rekha set up
# names it (`rekha render`, `make rule-activate`). Claude Code does that by itself for a plugin's `bin/` folder, but
# claude.ai doesn't install a plugin that has one. Last on PATH, so that it hides nothing. Where a session runs no
# hooks, the skills still work: they call the command by its place.
[ -n "${CLAUDE_ENV_FILE:-}" ] || exit 0
here=$(cd -P "$(dirname "$0")/../scripts" && pwd -P) || exit 0
line="export PATH=\"\$PATH\":'$(printf '%s' "$here" | sed "s/'/'\\\\''/g")'"
grep -qxF -- "$line" "$CLAUDE_ENV_FILE" 2>/dev/null || printf '%s\n' "$line" >>"$CLAUDE_ENV_FILE"
