# Readiness fixtures (made up)

Small repos for `rekha health --repo` (docs/plans/v0.1/readiness.md). Nothing here is real, and nothing here is
ever run: the tests copy a folder, rename each `dot-<name>` to `.<name>`, put `__FAKE_KEY__` in place of an
obviously fake key (written by the test, so no secret scanner flags Rekha's own repo), make it a git repo, and
then only read it.

- `bare-js`: a JavaScript app before anyone set it up for agents.
- `decent-js`: the same app with agent instructions, Claude Code settings, a commit hook, CI that tests pull
  requests, a lockfile, `.env` ignored, a README, decisions and Renovate.
- `django-react`: the django-react pack's layout, so the pack's own checks run.
- `secret`: an environment file and a secret-looking value in git.
