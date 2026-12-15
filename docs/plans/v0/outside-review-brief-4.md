# Fourth outside review: brief

Branch `v0-build`. Read `outside-review-response-4.md`, the end of `review-notes.md` (R054–R058 and the follow-ups), then the revised plans `00-overview.md`, `06-health.md`, `07-rekha-ci-and-samples.md`, `08-context-and-continuity.md` and the new `09-production-access.md` with its research `docs/research/prod-access.md`.

Scope, as agreed. Scope freezes after this pass.
1. Is each finding F1–F16 from the third pass fixed as agreed? Plan 08 maps each one to a task.
2. Plan 09 and its research.
3. R054–R058, and R056 above all: do the transcript check plus the CI check that a decision names each ask-first file fairly replace a human approval of decision files at High?
4. Anything that blocks starting the build (plan 00's stages 0–7 and its integration owner).

Points where the plans strain an owner decision. Please give a view on each:
- Plan 09 is about 72.5 h against the approved ~59 h (OQ10).
- R056: Claude Code documents the transcript's path but not its line format, and the file can lag. The plan puts the check behind one function, pins it with a fixture per Claude Code version, waits 2 s and fails closed.
- Renovate when nobody is present: PRs need someone to run one recording command (OQ14). That conflicts with "main is automated".
- G1: push.py refuses until the repository identity is set, which lands at stage 3.
- R055's combined settings (classic protection plus a ruleset bypass in pull_request mode) are untested until the throwaway-repo check.

Owner questions in plan 08 (OQ5–OQ14) have picks. Flag any you'd change.

Not in scope: anything new beyond fixes. The bar for more process is very high.
