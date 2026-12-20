# 0002 · Renovate may move the workflows' action pins
- Date: 2026-12-20
- Modules: repo
- The owner's words: the yes to this setup, which decision 0001 records; this standing grant is one of Rekha's defaults (its R052)
- What changed: `renovate-action-pins`, a standing grant: Renovate's own pull requests may move the GitHub Actions the workflows pin to newer releases, each pinned to a full commit, and nothing else.

## What it covers

- **The files:** those `tools/guard/stack.toml` lists under `[action_pins]`: `.github/workflows/verify.yml`, `.github/workflows/nightly.yml` and `.github/workflows/approvals.yml`.
- **Whose changes:** Renovate's own pull requests (`renovate[bot]`, from a `renovate/` branch of this repo). A pin anyone else moves needs a decision of its own.
- **What change:** on each `uses:` line, the commit the action is pinned to (a full commit) and the version in its comment. Not the action, and no other line.
- **How it is recorded:** on Renovate's branch, `python3 tools/guard/wrappers/accept_edit.py .github/workflows/verify.yml --decision 0002` (and the same for each other file the pull request changes), then commit `.rekha/manifest.json` and push. The wrapper refuses anything but moved pins, and CI (`tools/guard/ci.py`) checks the same on the pull request.
- **Who merges:** the owner, each one, after the checks pass.
- **Taking it back:** a decision of its own that supersedes this one (`make decision NAME=<short-name> MODULES=repo SUPERSEDES=0002`); this file never changes once merged. From then on the guard and CI refuse 0002 and name the decision that replaced it.
