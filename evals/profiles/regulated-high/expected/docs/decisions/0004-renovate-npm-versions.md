# 0004 · Renovate may raise the versions of the npm packages already listed
- Date: 2026-12-20
- Modules: repo
- The owner's words: the yes to this setup, which decision 0001 records; this standing grant is one of Rekha's defaults (its R058 and R060)
- What changed: `renovate-npm-versions`, a standing grant: Renovate's own pull requests may raise the version of an npm package the project already lists, and nothing else.

## What it covers

- **The files:** those `tools/guard/stack.toml` lists under `[dependency_pins.node]`: `package.json` and `frontend/package.json`, and the lockfile `pnpm-lock.yaml`.
- **Whose changes:** Renovate's own pull requests (`renovate[bot]`, from a `renovate/` branch of this repo).
- **What change:** the version of a package already listed in a dependencies table, its name unchanged. A new, renamed or removed package is not covered: it goes through `make add-dep` with a decision of its own. The cooldown (R-COOLDOWN), the lock check and the audit run on the pull request as on any other.
- **What else may change:** `pnpm-lock.yaml`, and nothing else.
- **Whose commits:** every commit in the pull request is Renovate's (its author and committer, as GitHub verifies them). A commit by anyone else on its branch needs a decision of its own.
- **Nothing to record:** the hash `.rekha/manifest.json` holds for these files leaves the versions and digests out, so the change leaves it as it is. CI (`tools/guard/ci.py`) checks the pull request changes nothing but this kind, names this decision, and that every commit is Renovate's.
- **Who merges:** the owner, each one, after the checks pass (an agent doesn't merge in this repo).
- **One kind only:** a Renovate pull request that also changes what another standing decision covers is refused whole; Renovate's settings keep the kinds apart.
- **Taking it back:** a decision of its own that supersedes this one (`make decision NAME=<short-name> MODULES=repo SUPERSEDES=0004`); this file never changes once merged. From then on the guard and CI refuse 0004 and name the decision that replaced it.
