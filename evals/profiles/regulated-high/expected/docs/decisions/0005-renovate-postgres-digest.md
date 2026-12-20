# 0005 · Renovate may move the Postgres image to a newer build of the same version
- Date: 2026-12-20
- Modules: repo
- The owner's words: the yes to this setup, which decision 0001 records; this standing grant is one of Rekha's defaults (its R058 and R060)
- What changed: `renovate-postgres-digest`, a standing grant: Renovate's own pull requests may move the digest the Postgres image is pinned to, its name, tag and settings unchanged, and nothing else.

## What it covers

- **The files:** those `tools/guard/stack.toml` lists under `[image_digest]`: `docker-compose.yml`.
- **Whose changes:** Renovate's own pull requests (`renovate[bot]`, from a `renovate/` branch of this repo).
- **What change:** the `@sha256:` digest on the `postgres` image's line. Not its name or tag (a new Postgres version, minor or major, is the owner's own decision), and no other line.
- **What else may change:** nothing at all: any other change in the same pull request is refused.
- **Whose commits:** every commit in the pull request is Renovate's (its author and committer, as GitHub verifies them). A commit by anyone else on its branch needs a decision of its own.
- **Nothing to record:** the hash `.rekha/manifest.json` holds for these files leaves the versions and digests out, so the change leaves it as it is. CI (`tools/guard/ci.py`) checks the pull request changes nothing but this kind, names this decision, and that every commit is Renovate's.
- **Who merges:** the owner, each one, after the checks pass (an agent doesn't merge in this repo).
- **One kind only:** a Renovate pull request that also changes what another standing decision covers is refused whole; Renovate's settings keep the kinds apart.
- **Taking it back:** a decision of its own that supersedes this one (`make decision NAME=<short-name> MODULES=repo SUPERSEDES=0005`); this file never changes once merged. From then on the guard and CI refuse 0005 and name the decision that replaced it.
