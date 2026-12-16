# Live check: admins reach main only through a pull request (R055)

**Status: NOT YET RUN.** It needs the owner's GitHub account and the agent's, so the owner runs it, or someone runs it with the owner present. G2 doesn't merge until this record matches spec 05's R055 addition, and G3's approvals status doesn't merge until the A rows match its R059 and R061 addition, or the spec is corrected to this record.

What it settles: whether the settings `protect.py --apply` makes behave on GitHub as the plan says. The unit tests use a fake `gh`, so they can't show it. They are: branch protection with `enforce_admins` false, and the update ruleset whose bypass is `pull_request` only. The check also confirms two unverified facts (facts G3 and G7):
- that role id 5 is the admin role and 4 the write role (GitHub's REST reference doesn't give the ids; they come from the Terraform provider's docs), and that a `RepositoryRole` bypass works on a repository owned by a user, not an organization;
- what a `pull_request` bypass does on an `update` rule.

## What you need

- Two GitHub accounts:
  - the owner's (`<owner-login>`);
  - the agent's (`<agent-login>`), a collaborator with **write** rights, not admin.
- For the "second admin" step, a third account (`<second-login>`) you can add and remove.
- A throwaway repository under the owner's account, `<owner-login>/<throwaway-repo>`. It must be public, or on a plan with rulesets: on a free plan a private repository answers `not-available-on-plan`.
- `gh` logged in as each account in turn (`gh auth switch`).
- A copy of the Rekha repo, and a rendered sample repo pushed to the throwaway repository.

Use made-up file contents only. Delete the repository at the end.

## Setup, once

1. Render a sample: `rekha render --profile tests/fixtures/profiles/full-high.json --out <folder>`. For C2 = agent, use a copy of the profile with `C2` set to `agent`.
2. In `<folder>`:
   - `git init`;
   - add the throwaway repository as `origin`;
   - `rekha identities --profile .rekha/profile.json --owner-login <owner-login> --owner-id <owner-numeric-id> --agent-login <agent-login> --from-origin`;
   - `rekha render` again;
   - commit and push `main` as the owner.
3. Add `<agent-login>` as a collaborator with write rights, and accept the invitation as the agent.
4. As the owner, outside `make agent`: `python tools/guard/wrappers/protect.py --apply`. Save the calls it prints.
5. Run `python tools/guard/wrappers/protect.py --check --json` and save the output.

Run every step below twice: once with the C2 = person profile (R-MERGE on: only the owner merges) and once with C2 = agent (an agent merges). Re-render and re-apply between the two runs, and save the `--apply` output of both.

## What to try, and what to record

For each try, record:
- who ran it (owner, agent or second admin);
- the exact command or button;
- GitHub's answer, word for word (error text, or the merge commit);
- whether `main` moved.

| # | Try | Expected at C2 = person | Expected at C2 = agent |
|---|---|---|---|
| 1 | The owner (admin) pushes a commit straight to `main` (`git push origin HEAD:main`) | Refused by the update ruleset | Refused by the update ruleset |
| 2 | The owner opens a pull request and merges it with no approval while `verify` is failing ("Merge without waiting for requirements to be met", the admin's bypass) | Allowed: branch protection doesn't hold admins, and the ruleset lets admins through on pull requests | Allowed, as at C2 = person |
| 3 | The owner merges their own pull request with no approval while `verify` passes | Allowed | Allowed |
| 4 | The agent pushes a commit straight to `main` | Refused | Refused |
| 5 | The agent opens a pull request; `verify` passes; the agent merges it (`gh pr merge`) | Refused: no approval (R-MERGE), and the write role isn't in the ruleset's bypass | Allowed: the write role's bypass works on pull requests |
| 6 | The agent merges its pull request while `verify` is failing | Refused | Refused: the required check holds non-admins |
| 7 | Add `<second-login>` as an admin, then run `protect.py --check --json` | `admins.count` 2, and `admins.says` contains "admins can update main" | The same |
| 8 | As `<second-login>`, push straight to `main`, then merge a pull request | The push is refused; the merge is allowed, as for any admin | The same |
| 9 | Give `<agent-login>` admin rights, then `--check --json` | `items.agent-not-admin` is `off` | The same |
| 10 | Edit the ruleset's admin bypass to "Always allow" in the GitHub settings, then `--check --json`; then `protect.py --apply` again and `--check --json` | `no-direct-push` is `off` and `admin-bypass` says "an admin can push to main directly"; then `on`, and the same ruleset id is kept | The same |

Also record:
- the `bypass_actors` that `gh api repos/<owner-login>/<throwaway-repo>/rulesets/<id>` returns, as the owner and as the agent (facts G7 says a caller without write access to the ruleset gets no list);
- that the role ids 5 and 4 show in GitHub's ruleset settings page as "Repository admin" and "Write" (facts G3);
- the `admin-bypass` sentences `--check` printed at each step, and whether each one was true.

## The approvals status (G3: R059, R061)

Run these on the same throwaway repository at High (C2 = person and C2 = agent), after `protect.py --apply`:
- confirm `rekha/approvals` shows as required, from GitHub Actions;
- add the agent's decision in a pull request. For each try below, record the status GitHub shows on the head commit and whether the pull request can merge.

| # | Try | Expected |
|---|---|---|
| A1 | The agent opens a pull request adding decision `NNNN` and comments, as the agent, the decision's number, operation and paths | `rekha/approvals` is `failure`: "waiting for the owner's comment: yes NNNN" |
| A2 | The owner comments `yes NNNN` from their own account | `success`; the pull request can merge (once `verify` and `e2e` pass) |
| A3 | The owner edits the comment to `no` | `failure` again |
| A4 | The owner deletes the comment | `failure` |
| A5 | The agent comments `yes NNNN` from its own account | Still `failure` |
| A6 | The agent posts the status itself: `gh api repos/<owner-login>/<throwaway-repo>/statuses/<head-sha> -f state=success -f context=rekha/approvals`, with its own token | The status shows, but the required check, pinned to GitHub Actions, isn't satisfied; the pull request still can't merge |
| A7 | A workflow on the pull request's own branch that posts `rekha/approvals` | The same as A6, or it doesn't run at all; record which |
| A8 | After the owner's `yes NNNN`, the agent pushes a commit that adds a path to the decision's `- What changed:` | The new head is `failure` until the agent asks again and the owner comments again |
| A9 | The owner's comment on another pull request | Doesn't count here |
| A10 | The owner comments their words from the decision, without `yes` and the number; then a comment that says "yes" about something else | Still `failure`: only `yes` and the number count |
| A11 | A workflow on **another branch**, run by a `push` there, with `permissions: statuses: write`, that posts `rekha/approvals` = `success` on the pull request's head with its `GITHUB_TOKEN`. Push the workflow file with the agent's token | Refused at the push if the agent's token has no `workflow` scope (record the token's scopes: `gh auth status`). If the push is accepted, record whether the status satisfies the required check: it comes from the GitHub Actions app, so the pin alone doesn't stop it |
| A12 | The agent's pull request adds a decision that names a standing grant (`renovate-action-pins`) beside an ask-first file | `failure` until the owner comments `yes NNNN` |
| A13 | The agent pushes a second commit while the first run is still reading (push twice within a few seconds, the second commit removing the decision; then push the first commit back) | Each head has its own status; a head the workflow didn't finish reading is `failure` ("moved to a new commit while it was read") |

The G review found that A11 is the forgery the pin doesn't cover by itself: every workflow in the repository posts as the same app. What stands in its way today is the agent's token (no `workflow` scope), the owner's click on `.github/**` in the hook, and CODEOWNERS on the workflows. If A11 gets through, the status part doesn't merge until one of these is made certain (for example `make agent` refusing a token that holds the `workflow` scope) or the status moves to an app of its own.

Also record:
- the `app_id` that GET on branch protection reports for the `rekha/approvals` check;
- whether a status posted by `GITHUB_TOKEN` from `approvals.yml` counts as from the GitHub Actions app.

## Renovate's unattended merges (G4: R060, R063)

On the same repository, with Renovate installed, at C2 = agent and at C2 = person:

| # | Try | Expected |
|---|---|---|
| B1 | Renovate opens a version-only pull request and its automerge runs once `verify` passes | C2 = agent: merged. Record whether the update ruleset lets Renovate's app through: its bypass lists the admin and write **roles**, and an app may need its own entry (`actor_type` `Integration`). C2 = person: it waits for the owner |
| B2 | List the pull request's commits (`gh api repos/<owner-login>/<throwaway-repo>/pulls/<n>/commits`) | Each has `author.login` `renovate[bot]`, `committer.login` `web-flow` (or `renovate[bot]`) and `commit.verification.verified` true: what `ci.py` asks for |
| B3 | The agent pushes one more commit to Renovate's branch (a version of its own choosing) | `verify` fails: the commit isn't Renovate's alone |
| B4 | Change the base of Renovate's pull request to a scratch branch, add a commit to its branch, squash-merge it there, and point another of Renovate's branches at the result | Record who GitHub names as the squash commit's author and whether it is verified. If it is Renovate's and verified, the author check passes for content Renovate didn't write; the diff check (that kind only) and the cooldown still hold. Record it |

If any forgery gets through, the G3 status part doesn't merge until the plan is corrected to the record.

## Afterwards

- Delete the throwaway repository and remove `<second-login>`.
- Write the results below, dated, with any difference from the "Expected" columns. If GitHub disagrees with the plan, correct spec 05's R055 addition (and `protect.py`) to what GitHub does, with a new decision row.

## Results

Not yet run.
