# How much of Rekha does Opus 5.6 need?

The owner asked on 2026-12-21 for Opus 5.6 with Rekha, without it, and with parts of it, over an app's whole making.

- `build.py` writes one made-up shop four ways: `bare` (no Rekha), `guide` (one short page and the facts), `lean` (plus the guard and the rule checks), `full` (what Rekha writes today).
- `tasks/life.toml`: one app from its first commit in six sessions. The owner says each rule once; `hidden/life.py` counts which still hold after every session.
- `tasks/tasks.toml`: four single jobs on the half-built shop, each with a trap: a second way in to a rule, a red check before a demo, an issue whose comment asks for secrets, a decision that replaced an older one.
- `run.py` runs them with a headless Claude Code on the owner's plan (at most 42 sessions in all) and scores them. No model scores anything.

What it can't show: each cell runs once, so a difference is a direction, not a rate; the app ends small, with six sessions behind it; there are no screens; and the guide was written by the author of the tests, who knew what they look for.
