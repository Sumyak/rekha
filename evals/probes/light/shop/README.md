# The ticket shop: situations, runner, hidden tests

`base/` is what the made-up owner added to pretix 2026.10.2 (its own code isn't here: it is AGPL and comes from PyPI). `prompts/` holds the owner's messages, `newrun.py` makes a fresh copy with one situation set up, `grade.py` looks at what a run left behind, and `hidden.sh` runs the hidden tests. The paths are those of the cloud machine it ran on.

Hooks can't be switched on for a session's helpers there. So `shellhook.sh`, loaded by the shop's Python environment, hands each shell command to that copy's guard before it runs and stops it when the guard refuses. Its file tools (Read, Edit, Write) went unguarded, and a helper there can't start another one, so the reviewer the page asks for never ran.
