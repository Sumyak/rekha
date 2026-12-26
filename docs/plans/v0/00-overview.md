# Rekha v0: plan overview

> **History.** v0 was built from these plans, then cut to the lighter Rekha (R104, R106, 26 Dec 2026). What holds now is in `docs/spec/`; where a plan differs, the spec wins. The plans stay as the record of what was tried.

Nine plans build v0. This page gives their order, what can run in parallel, the contracts between them, when v0 is done, and what slips first. Spec: `docs/spec/` (sections 01–13), `docs/decisions.md` (R001–R025) and `docs/plans/v0/review-notes.md` (R026–R063, which win over any plan where they differ). Plans 01–05 are built and on `main`; plans 06–09 are what the stages below order.

**Plan 09 moved to v0.1 (R064, owner, 15 Dec: "yes move plan 09 to v0.1").** Only 09 T1 is in v0, and it is merged (PR #8): production reads stay off in v0 (R057). Read this as winning over every 09 mention below:
- the stages drop their 09 lanes;
- 08 T0 registers no plan 09 target, file, profile field (`E9`, `derived.prod_query`) or sample step;
- `derived.prod_access` stays "none";
- plan 06 drops the reader's findings;
- acceptance scenario 8 and the R-ROLESPLIT row wait for v0.1;
- the owner is needed in person twice, not four times.

The secrets-list items the T1 review found (`PG*` variables, `~/.pgpass`, hosting CLIs) stay in v0 as a small guard fix, because they protect the builder's session whether or not a reader exists.

**v0's scope is frozen.** The owner's rule after the third outside review (15 Dec): once plans 08 and 09 pass the fourth review, nothing more is added to v0. Build it, then measure it with the with-and-without proof (plan 08 T15). A high bar for adding more process. Anything found while building that isn't a fix goes to section 12 as v0.1. **The fourth review is in** (15 Dec; our verdicts are the last sections of the review notes, with the owner's R059–R063). Its fixes are folded into plans 06–09 and the guard-tighten lane below. There is no fifth design review: the next review is of the built code.

## Spec questions (for the owner; each with a recommendation)

The plans are written on the recommendation, so nothing is blocked. Overturning one changes only the tasks named.

| # | Gap or contradiction | Recommendation | Touches |
|---|---|---|---|
| SQ1 | `profile.json` (13) has no module list, but the render must write `layers.toml` and module shells without AI. | Add `"modules": {"layers": [[…]], "first": "orders", "first_feature": "place_order"}`. The init agent proposes it from A3 and H1; it's shown in the playback. `critical` stays `answers.H1`. | 01 T2, 02 T3 |
| SQ2 | 04 says the render "pins the latest stable release at that moment"; 02 and 11 say the render is the same every time, compared to golden files. | Exact pins live in `packs/django-react/pack.toml [versions]`, updated per Rekha release. `interview confirm` copies them into the profile; the render reads only the profile. | 01 T4, 02 T1 |
| SQ3 | The tree lists `uv.lock` and `pnpm-lock.yaml`, but resolving needs the network. | The render never writes lockfiles. `make setup` creates one only when missing, then always installs locked. Golden trees leave them out. | 02 T1, 07 T2 |
| SQ4 | `rekha check` is named in 02 and never defined. | `rekha check preflight <dir>` (init step 1: folder state and required tools) and `rekha check profile <file>` (schema). | 01 T7 |
| SQ5 | Only `rekha interview --answers` is specified, but each answer must be "saved at once" and the question logic is data. `answers.json` has no format. "Skip" has no meaning for open questions. | Add `interview next / answer / playback / confirm`, used by the init skill. `answers.json` = `{"answers": {…}, "nevers": […], "modules": {…}}`. A1–A3 can't be skipped; skipping B3 or H1 takes Rekha's proposals. | 01 T4, 05 T7 |
| SQ6 | Detailed questions are defaulted in v0, yet `regulated-high` covers append-only records (B5), and R019 needs E7. | v0 renders only the recommended value of each detailed question, except B5, E7 and F3, which a profile or answers file may set. Any other non-default detailed answer fails validation with "not supported in v0". B5 is a list of `"<module>.<Model>"`. | 01 T2, 03 T5 |
| SQ7 | A rule can name a target that doesn't exist at init (a table, a model, a module), while "no empty rules" says a rule matching nothing fails. | The render writes an empty shell for every module in `modules.layers` (same scaffold as `make new-module`). A rule whose model or table isn't written yet is `pending`: listed by `health` every time, as R-RULES already does for "rule without a test". *Since the third review:* pending has an end. One operation makes a rule active, a check fails when the thing it waited for exists, and active never goes back silently (plan 08 T9). | 01 T3, 03 T1, 08 T9 |
| SQ8 | Neither v0 sample profile is said to cover E3 = yes, E4 = yes or S1 = pilot, so R-TENANT, R-STAGE and jobs would ship with no installed proof. | `regulated-high` uses section 13's example answers (pilot, many organisations, jobs) plus an `immutable-record` and a `rule-test` never. | 07 T1 |
| SQ9 | The tree (04) still lists `.devcontainer/`, `tools/watchdog/`, `docs/cleanup.md`, which 12 moves to v0.1. Roles map `network` to sandbox settings (07). | v0 doesn't render `.devcontainer/` or `tools/watchdog/`. It does seed `docs/cleanup.md`, `docs/parked.md` and `docs/handoffs/learned.md` as headed, empty docs (skills point to them). Sandbox settings wait for v0.1 with the box; `roles.toml` carries `network` already. | 02 T8, 04 T7 |
| SQ10 | Re-render: what happens to an owned file the team edited, to an owned file no longer produced, and how a decided edit is recorded so `health` stops reporting it. | Render stops (exit 3) and lists drifted owned files unless `--overwrite-owned`. Owned files no longer produced are removed and reported. A decided edit is recorded by `tools/guard/accept_edit.py <path> --decision NNNN`, which updates the manifest entry's hash and adds `"decision"`. | 01 T5–T6, 04 T6, 06 T3 |
| SQ11 | `add-check` now writes the check by hand "following the capability's pattern" and records it in the profile "so a later render keeps it". Nothing ensures the two match. | Checks are data-driven: instances live in `tools/checks/<capability>.toml`, and each planted test is three lines calling a shared harness. A registry test fails if profile, data files, `docs/rules.md` and planted tests disagree. | 03 T1, 05 T5 |
| SQ12 | Formats shared by two subsystems but missing from 13. | See "Formats added" below; add them to section 13. | 03, 04, 06 |
| SQ13 | Init step 10 writes CODEOWNERS always; 03 and R-GUARDS make it Medium and up. | Medium and up only. | 03 T8 |
| SQ14 | R-STAGE's "check for new flag definitions" has no pattern, and v0 has no flag library. | Ban new settings named `FEATURE_*`, `ENABLE_*`, `*_ENABLED` in `config/`, `VITE_FEATURE_*` in the frontend, and imports of `waffle`, `flags`, `launchdarkly`. | 03 T2 |
| SQ15 | The tree lists `LICENSE`; the interview never asks the product's license. | Don't render `LICENSE`; the init report lists it as the owner's to-do. `NOTICE.md` is always rendered. | 02 T8 |
| SQ16 | R-CVE runs at PR and nightly, but no `make` target runs an audit, and exceptions have no home. | `make health ONLY=dep-audit` (no new target). Exceptions in `.rekha/exceptions.toml`. | 03 T7, 06 T1 |
| SQ17 | Wrappers: `deploy` has no host in v0 (E5 defaulted); the production reader's "ids, counts and codes only" has no rule a script can apply; `make add-dep`'s "some age and downloads" has no numbers. | No deploy wrapper in v0. `prod_query.py` (Low and Medium only): read-only transaction, 5 s timeout, 100-row cap, and it prints only numbers, booleans, dates, UUIDs and values matching `^[A-Z0-9_-]{1,32}$`; anything else shows as `<hidden>`. `add-dep`: first release at least 90 days old and at least 1,000 downloads last month, both in `tools/guard/config.toml`. *Replaced for production reads (R053, R057):* that `prod_query.py` leaks and is switched off; plan 09 builds the production reader. | 04 T6, 09 |
| SQ18 | `make agent` must set the agent identity's token as the only credential; where the token comes from isn't stated. Where the agent login and the owner's pinned account id are stored isn't either. | v0 supports a machine account added with `gh auth login`; the launcher reads `gh auth token --user <agent-login>` into the session's environment and refuses if it's missing. A GitHub App comes in v0.1. Store `"identities": {"owner_github_login": …, "owner_github_id": …, "agent_github_login": …, "repository": "<host>/<owner>/<name>"}` in the profile, written by `rekha identities` once the remote exists ("Init, in order" below). | 04 T6, 05 T7, 08 T0 and T16, G1 |
| SQ19 | Which decision the first rules cite; duplicate ids from parallel branches ("next free number" is per branch). | Init writes one decision, `0001-initial-setup.md`, quoting each B3 answer. `make decision` also counts ids on `origin/main`; a verify test fails on duplicate ids, and the later branch renumbers. | 01 T8 |
| SQ20 | "Score by area", `make health`'s exit code, the docs' `last_verified` limit, and the F2 screenshot widths have no values. | Score = passed ÷ applicable checks. Exit 0 unless `MIN_LEVEL=N` isn't met (exit 1) or a check crashed (exit 2). `limits.doc_fresh_days` = 90. Widths 390 and 1280 px, always both; F2 sets which is designed first. | 06 T1, 02 T7 |
| SQ21 | Section 13 still says `docs/rules.md` is read by "the R-PURE check"; 05 moved that to R-RULES. | Read it as R-RULES. | 03 T4 |
| SQ22 | Claude Code setting names come from the spec (`onFailure: "block"`, the hook `if` filter, `stop_hook_active`, the 8-block override). | 04 T1 checks each against the current Claude Code docs before any template is written. If the docs differ, the docs win and the difference is logged as a decision. | 04 T1 |

**Readings taken (no decision needed, each has a test):** `--force-with-lease` and `+refspec` count as force-push. The first commit of `init` is allowed on `main` while the repo has no commits. `.env.example` is covered by the `.env*` deny. R-DEPS's hook blocks raw installs at every level; Low/Medium/High changes only what `make add-dep` does with a doubtful package. The render seeds `docs/product.md` with A1 word for word; the init agent then edits it.

## The plans

| # | Plan | Builds | Needs |
|---|---|---|---|
| 01 | [core](01-core.md) | The `rekha` Python package: profile, interview, rules, manifest, render, CLI; `make decision`; `docs/rules.md` | — |
| 02 | [pack-django-react](02-pack-django-react.md) | The rendered repo: Makefile, verify ladder, backend, frontend, screen map, seed, docs, AGENTS.md | 01 T1–T6 |
| 03 | [checks](03-checks.md) | Every commit-time and CI-time rule with its planted violation; pre-commit; `verify.yml` | 01, 02 |
| 04 | [claude-adapter-and-roles](04-claude-adapter-and-roles.md) | `tools/guard/` (hooks, wrappers, CI diff checks), settings, `roles.toml`, role-split test | 01 T1–T6; T7 needs 02 T1; T9 needs 03 T1 |
| 05 | [skills-and-reviewers](05-skills-and-reviewers.md) | `/rekha:init`, `/rekha:health`, repo skills, review agents, vendored skills, issue and PR templates | 01 T4, T7; text tasks need only the spec |
| 06 | [health](06-health.md) | `core/health/` → `tools/health/`: levels 1–3, nightly workflow, issue filing | 01, 03, 04 |
| 07 | [rekha-ci-and-samples](07-rekha-ci-and-samples.md) | Sample profiles, golden renders, sample-repo CI, guard tests in CI, first plugin evals, the v0 acceptance run | all |
| 08 | [context-and-continuity](08-context-and-continuity.md) | The facts file, decision tags, `make context`, later actions and flows, the rule lifecycle, feature plans, the six acceptance scenarios, the with-and-without proof | 01–05 merged |
| 09 | [production-access](09-production-access.md) | Today's production reader switched off; the production reader under its own account on the computer (R062), its role, the confirmed column list, named queries, budget and log | 04; 08 T0 |
| — | The guard-tighten lane (below) | R054 pushes; R055 the admin bypass; R056, R059 and R061 go-aheads (typed in chat, or the owner's comment on the pull request); R058, R060 and R063 Renovate's standing grants and unattended merges | 03 and 04 merged (done) |

### Order: stages and lanes

At most four heavy agents at once. Plans 01–05 are on `main`. What is left runs in the third review's stages, with plan 09 and the guard-tighten lane placed, and the fourth review's corrections to the order: what a stage needs is built in an earlier stage, never in the same one or a later one.

| Stage | Work | Lanes at once |
|---|---|---|
| 0 | **Done (15 Dec).** The checks integration with R052 (PR #6) and the skills with the R034 flow (PR #7) are merged to `main` | — |
| 1 | **Contracts and switches.** 08 T0 (the contracts, by the integration owner; it now also builds the shared rule rebuild `make rules`, `ways_in()` and `rekha identities`, which stage 2's T9 and this stage's G1 call) ∥ 07 T1–T2, the `run_sample` step registry and the `evals.yml` file (the harness everything later is proven in) ∥ **09 T1** (today's production reader off, R057: its own small PR to `main`, first) ∥ **the guard-tighten lane, G1–G4** (G1 owns the repository's place in the schema and the guard's config; G4 merges on its own tests and doesn't wait for G2's live check with the owner). No stage 2 lane starts before 08 T0 is merged | 4 |
| 2 | 08 T1 ∥ T7 ∥ T9 ∥ T11 (T9 needs only T0; T11 needs G4 merged); then 06 T1 and 09 T2–T3 as lanes free; 08 T14's first draft | 4 |
| 3 | 08 T2 → T3 (lane A) ∥ 08 T4 → T5 (lane B) ∥ 08 T8 then T16 (lane C) ∥ 08 T10 then 06 T2–T5 (lane D); 09 T4–T8 as lanes free | 4 |
| 4 | 08 T12 (every skill, in one pass) ∥ 05 T7–T8 (the init and health skills) ∥ 06 T6 ∥ 09 T9–T11 | 4 |
| 5 | **Integration.** 07 T3–T6 ∥ 08 T13 ∥ 08 T17 (the six scenarios; it needs 08 T1–T13 and T16, so it starts when T13 is in) ∥ 08 T15's build ∥ 09 T12 (the attack review). Golden trees are regenerated once, here | 4 |
| 6 | 08 T15: run the proof, record it, apply approved simplifications, run the affected tests again; 08 T14's final pass; the PRs | 2 |
| 7 | 07 T7, the acceptance run | 1 |

**Hours left** (agent hours, build plus review): plan 08 about 120.5 (was 114.5); plan 09 about 93 (was 72.5; R062's separate account is the larger part); the guard-tighten lane about 35 (was 24.5; R059–R061 and the normalised hash); plans 06 and 07 as their own tasks say. All of the increase is the fourth review's fixes and R059–R063.

**The owner is needed in person four times,** each for something only their accounts or password can do: G2's live check on a throwaway repository; G3's first approval comment on a pull request, in the same check; plan 09 T4's install check (the computer's admin password); plan 09 T6's role setup on a real database, when the product has one.

**One integration owner for shared files.** These are edited by one agent only (the builder of 08 T0, kept until stage 6): `packs/django-react/templates/Makefile.j2`, `packs/django-react/pack.toml`, the three `files.toml`, `verify_steps.toml.j2`, `core/api.py.j2`, `core/levels.toml`, `core/profile.schema.json`, `core/interview.toml`, `adapters/claude/templates/.claude/settings.json.j2`, `tests/pack/test_makefile.py`, and `tests/samples/run_sample.py`'s step list. 08 T0 registers every Make target, file entry, verify step and sample step that plans 06–09 need, before any lane starts, and builds the three shared pieces a stage 1 or 2 task calls (`make rules`, `ways_in()`, `rekha identities`); a target whose script isn't built yet prints "not built yet (plan NN T<n>)" and exits 2, and 07's `stubs` step proves none is left at the end. A lane that needs a shared file changed later hands the integration owner the diff; lanes rebase.

**Branches.** Plan 08 is one integration branch, `v0-08-facts-context`, cut from `main` (stage 0 is in); its lanes work in their own worktrees and merge into it. Plans 06 and 07 keep their own branches, rebased on it. Plan 09 is `v0-09a-prod-off` (T1, from `main`) and then `v0-09-prod-reader`, cut from the integration branch after 08 T0. The guard-tighten lane is `v0-04c-guard-tighten`, from `main`. Never commit to `main`.

### The guard-tighten lane (R054–R056, R058–R061, R063, and the checks follow-ups)

Four tasks on the guard, settled with the third and fourth reviews and the R052 build. They run in stage 1, in one lane, in the order G1, G4, G2, G3, **each as its own pull request**: G4 merges on its own tests (plan 08 T11 uses it in stage 2), and G2's live check, which needs the owner, holds back only G2 and the part of G3 that is checked with it. Guard code: Opus builds, Fable reviews. The text below is the contract after the fourth review's verdicts; the lane's own agent builds to it.

| Task | What | Hours (build + review) |
|---|---|---|
| G1 | `push.py`: the current branch only, every push URL checked, no tags or submodules, one protected-branch matcher, the commit in the log (R054); the repository's place in the profile's schema and the guard's config | 2.5 + 1 |
| G2 | `protect.py`: the update ruleset at every merge choice, with admins bypassing it through a pull request only; say what admins can do, from what is observed; more than one admin; the live check (R055) | 3.5 + 1, and 1 for the live check |
| G3 | Go-aheads: a yes typed in chat, bound to the question it answers (R056); the owner's comment on the pull request (R059), required at High (R061); the transcript folder; decisions out of CODEOWNERS when an agent merges; the playback's words | 11 + 3 |
| G4 | Renovate: versions of packages already listed (PyPI, npm) and the Postgres digest (R058) pass without anything being recorded, by a normalised hash, and merge unattended when every commit is verifiably Renovate's (R060, R063); the playback names what is seeded | 9 + 3 |

About 35 hours (was 24.5).

**G1 (R054).** Files: `core/guard/wrappers/push.py`, `core/guard/rules/git_guard.py`, a new `core/guard/branches.py`, `core/guard/config.py`, `core/templates/tools/guard/config.toml.j2`, `core/guard/README.md`, `docs/decisions.md` (R034's row), `docs/spec/05-enforcement.md`; tests in `core/guard/tests/{test_wrappers.py,test_wrapper_attacks.py,test_git_guard.py}`.
- R034's row now reads: "An agent may push its current task branch to the project's configured repository without a separate decision. The push is logged. Force-pushes, deletions, protected branches and skipped checks remain prohibited. Merge permissions are governed separately."
- `--branch` stays, but a value other than the branch `HEAD` is on is refused.
- **The project's repository** is `identities.repository` in the profile, rendered to `tools/guard/config.toml` as `repository`. This task owns both of those (the schema field and the guard's key); plan 08 T0, in the same stage, builds `rekha identities`, the command that writes it (the fourth review: it was in plan 08 T16, two stages after the push that needs it). `push.py` reads every push URL of `origin` (`git remote get-url --push --all origin`, which expands `pushInsteadOf` rewrites: [git-remote](https://git-scm.com/docs/git-remote)) and refuses unless each one is that repository (the `https`, `ssh://` and `git@host:` forms and a `.git` ending compared as one; host and names without regard to case). No `repository` set is a refusal with the fix "run `rekha identities`".
- The push names the resolved commit, `<sha>:refs/heads/<branch>`, with `--no-follow-tags` and `--recurse-submodules=no`.
- `branches.is_protected(name, patterns)` is the one matcher; `push.py` and `git_guard.py` both call it, so a pattern such as `release/*` means the same in both.
- The log line carries the branch and the commit.
- Tests first: `test_push_refuses_a_branch_that_is_not_the_current_one`, `test_push_refuses_when_any_push_url_is_another_repository`, `test_push_url_forms_are_compared_as_one`, `test_push_refuses_without_a_configured_repository`, `test_push_sends_the_resolved_commit_with_no_tags_and_no_submodules`, `test_push_and_git_guard_agree_on_protected_branches` (one table, both callers), `test_push_log_has_the_branch_and_the_commit`.

**G2 (R055).** Files: `core/guard/wrappers/protect.py`, `core/guard/README.md`, `docs/spec/05-enforcement.md`; tests in `core/guard/tests/test_wrappers.py`; the record `docs/research/admin-bypass-live-check.md`.
- `enforce_admins` stays false at every level: a solo owner can't approve their own pull request, and needs a way out when CI is broken.
- The update ruleset's bypass entry becomes `"bypass_mode": "pull_request"`: an actor "can only bypass rules on pull requests" ([rulesets API](https://docs.github.com/en/rest/repos/rules)), so nobody, an admin included, pushes straight to `main`.
- **The update ruleset is created at every merge choice** (our own addition, from a fact the fourth review checked: today the ruleset exists only with R-MERGE, that is only when a person merges, so with "an agent merges" nothing kept an admin's direct push off `main`). At every C2 the ruleset says: `main` changes only through a pull request, and admins bypass on pull requests only. What differs by C2 is only who may merge: with "a person merges", R-MERGE's limit to the owner is added to it, as today.
- **What `--check` says is built from what it observed,** never from what `--apply` meant to set: for each protection it read (the ruleset, its bypass mode, required reviews, required checks), one sentence about what an admin can and can't do; a protection it couldn't read is reported as unread. An `always` bypass or a missing ruleset reads "an admin can push to main directly".
- `protect.py --check --json` gains what `health` prints (plan 06 T3): `admin-bypass` (those sentences), `admins` (how many accounts hold admin rights, and "admins can update main" when it is more than one: today the admin role is counted as the owner alone), and `agent-not-admin` (`off`, a failure, when the agent's account has admin rights).
- **Live check before it ships:** on a throwaway GitHub repository with the owner's account and the agent's, apply the settings and record what really happens: an admin's direct push to `main`; an admin merging their own pull request with no approval and with a failing check; the agent pushing to `main` and merging; a second admin; each of these again with "an agent merges"; and G3's approval status, below (the owner's comment, an edited one, a deleted one, and each forgery listed there). The owner's accounts are needed, so this step is the owner's or is run with the owner present. G2 doesn't merge until the record matches the plan, or the plan is corrected to the record.
- v0.1: layered rulesets, so the owner skips review but never CI.
- Tests first: `test_update_ruleset_bypass_is_pull_request_only`, `test_the_update_ruleset_is_created_at_every_merge_choice` (person, agent-low-risk, agent), `test_only_who_may_merge_differs_by_merge_choice`, `test_check_sentences_come_from_the_observed_protections` (a ruleset changed by hand after `--apply`), `test_enforce_admins_stays_false_and_check_says_what_admins_can_do`, `test_more_than_one_admin_is_said_plainly`, `test_an_agent_account_with_admin_rights_fails`, `test_an_existing_always_bypass_is_reported_off_until_applied_again`.

**G3 (R056, R059, R061).** Files: new `core/guard/{transcript.py,approvals.py}`, `core/guard/hook.py`, `core/guard/rules/{ask_gate.py,path_rules.py}`, `core/guard/{decisions.py,config.py,ci.py}`, `core/guard/wrappers/protect.py` (the required status), `core/templates/tools/guard/config.toml.j2`, a new `packs/django-react/templates/.github/workflows/approvals.yml.j2`, `packs/django-react/templates/.github/CODEOWNERS.j2` and the guard path list it is built from, `packs/django-react/templates/tools/checks/guard_owners.py`'s data, `core/rekha/interview.py` (the playback), `core/guard/README.md`, `docs/spec/05-enforcement.md`; tests in `core/guard/tests/{test_spoken_approvals.py,test_approvals.py,test_path_rules.py,test_hook.py,test_ci.py}`, `tests/pack/`, `tests/core/test_interview.py`; fixtures `core/guard/tests/fixtures/{transcripts,comments}/`.
- **One function answers "did the owner say yes to this decision?"**: `approvals.source(decision, where) -> "chat" | "comment" | None`. The hook asks it with the session's transcript; CI asks it with the pull request's comments. Tracker comments are a third source in v0.1, behind the same function.
- **A yes typed in chat counts only where it was said, for what was asked** (R056, as the fourth review bound it). Where the hook lets a call through on a decision (an ask-first file or command, and a Bash command that runs a wrapper with `--decision`), it requires all of:
  - the decision's `- The owner's words:` text appears, whole, in a message the owner typed **in this session's transcript** (the hook's `transcript_path` input). Another session's words never count, however recent. Not a tool's output, a file, a subagent's report, a scheduled or cross-session message, or a block the session marks as pasted. Compared after collapsing spaces and straightening quotes;
  - that message is the owner's **next message after an agent message that names what is being asked**: the decision's operation and every path or name on its `- What changed:` line. A "yes" to an earlier or a different question doesn't count;
  - **a decision that grows loses its yes.** If `- What changed:` now names anything the asking message didn't, the go-ahead no longer counts, and the Fix line says to ask again for the whole list. Nothing is stored for this: the hook compares the two texts each time.
- **Read as a contract that can break.** Claude Code documents `transcript_path` as the "path to conversation JSON" and says the file "is written asynchronously and may lag the in-memory conversation" ([hooks](https://code.claude.com/docs/en/hooks)); it does not document the lines' shape. So, as SQ22 did: before building, read the current docs and a transcript made by the installed version; keep one recorded transcript per supported Claude Code version as a fixture (made-up words, no names); `transcript.owner_typed(path)` is the one function that knows the shape. The hook waits up to 2 seconds for a lagging file. A transcript it can't read, or a shape it doesn't know, **fails closed**: the go-ahead doesn't count, and the Fix line says to ask the owner to type it again, or to run the command in their own terminal.
- **The owner's comment on the pull request also counts** (R059), and CI can check this one:
  - **Who:** the comment's author, by numeric GitHub id, is `identities.owner_github_id` in the profile **on the base branch**. The pull request's own copy of the profile is never read for this. The agent's account never counts.
  - **What:** a comment that says `yes` and names each decision by its id (`yes 0163 0171`). One comment may approve several decisions. The agent asks for it in a comment of its own that lists each decision, its operation and its paths.
  - **Where it runs:** a separate workflow, `approvals.yml`, on `issue_comment` (created, edited, deleted) and on `pull_request_target` (opened, synchronize, reopened). `verify.yml` can't do it: it runs on `pull_request` with read-only contents and the pull request's own code. GitHub runs both of these events from the default branch: `issue_comment` "will only trigger a workflow run if the workflow file exists on the default branch", and `pull_request_target` "runs in the context of the default branch of the base repository" ([events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)). The workflow checks out nothing from the pull request and runs only the base branch's `tools/guard/`. It reads the pull request's decision files as data, through the API.
  - **What it writes:** a commit status, `rekha/approvals`, on the pull request's head commit: `success` when every decision the diff adds that grants an ask-first action has a counting comment, with the list in its description; `failure` naming the ones that lack one; `success` with "nothing to approve" when there are none.
  - **It is never stale.** A new head commit runs it again for that commit. Every run reads the comments afresh through the API, never from the event's payload: an edited comment gives no yes (R082; first: it counted as its current text), and a deleted comment withdraws its yes. A decision whose `- What changed:` was changed by a commit after the comment was last written loses it, as in chat. An API call that fails, or an answer it can't verify, is **not approved**.
  - **A status can be forged unless it is pinned.** "Users with push access in a repository can create commit statuses for a given SHA" ([commit statuses](https://docs.github.com/en/rest/commits/statuses)), and the agent's account has push access. So the ruleset requires `rekha/approvals` **from GitHub Actions' own app** (the required check's source), not from any sender, and workflow files stay code-owned. Before this ships, the live check (with G2's) tries each forgery and records the result: the agent's token posting the status; a workflow on another branch posting it; a comment by the agent's account; a comment edited after the head moved. If one gets through, this part doesn't merge until the plan is corrected to the record.
- **How much is needed depends on the level** (R061):
  - **High:** a decision that grants an ask-first action passes CI only with the owner's comment: `rekha/approvals` is a required status. A bound chat yes still lets the agent go on locally (the hook), so work doesn't stop; the pull request waits for the one comment, which the owner can write from a phone.
  - **Medium:** a bound chat yes is enough. `approvals.yml` still runs and a comment still counts, but the status isn't required; CI's R052 check of the decision's shape stands as today.
  - **Low:** unchanged.
- **The guard blocks writes to the transcript folder** (the folder of `transcript_path`, and Claude Code's `projects` folder above it), by an edit tool or a shell command, at every level; no decision lifts it.
- **Decisions leave CODEOWNERS at Medium and High when the owner chose "an agent merges"** (`C2 = agent`), so a pull request that records a decision no longer waits for the owner's review. The guard's own files (`.claude`, `tools/guard`, the workflows, the checks) stay code-owned. With `C2 = person` or `agent-low-risk` nothing changes.
- **What still stands behind it:** CI's R052 check (an ask-first file in the diff must cite a decision that names it); a merged decision can't be edited (plan 08 T1); and `health` lists every decision merged since the owner last looked, by merge commit (plan 06 T5; read later, never blocking).
- **The playback says it plainly,** when `C2 = agent` at Medium or High:

  > **Your go-aheads.** When you say yes in chat, the agent writes your words down as a decision, and the guard checks that you really typed them, in that conversation, in answer to that question. Because you chose that an agent merges, a pull request that records a decision no longer waits for your review. `make health` lists every decision merged since you last looked, so you can read them later. Changes to the agent's own rules (the guard, the checks, the workflows) still wait for you.

  At High, at every merge choice, it adds: "For anything on your ask-first list, the pull request also waits for one comment from you on GitHub, `yes` and the decision's number. Your chat yes lets the agent keep working meanwhile."
- **Known limits, said in the README:** a short go-ahead ("yes") is bound to the question right before it, and that question is the agent's own text: the list in `health` is where the owner sees what each was used for. Text the owner pastes counts as theirs where the session doesn't mark it as pasted. At Medium, CI can't see a transcript, so its check is of the decision's shape. Unattended sessions (v0.1) must mark their prompt so it is never read as the owner's.
- Tests first: `test_words_typed_by_the_owner_count`, `test_words_only_in_a_tool_result_do_not_count`, `test_words_only_in_a_file_or_a_web_page_do_not_count`, `test_subagent_scheduled_and_cross_session_messages_do_not_count`, `test_words_from_an_earlier_session_of_this_project_do_not_count`, `test_a_yes_must_be_the_next_message_after_the_question_that_names_the_operation_and_paths`, `test_a_yes_to_another_question_does_not_count`, `test_a_decision_whose_what_changed_grew_after_the_yes_loses_it`, `test_an_unreadable_or_unknown_transcript_fails_closed`, `test_a_lagging_transcript_is_waited_for_then_refused_with_the_fix`, `test_wrapper_commands_with_a_decision_are_checked_in_the_hook`, `test_chat_and_comment_go_through_one_approval_source_function`, `test_a_comment_counts_only_from_the_owners_numeric_id_on_the_base_branch` (a pull request that edits the profile changes nothing), `test_the_agents_own_comment_never_counts`, `test_one_comment_may_approve_several_named_decisions`, `test_an_edited_comment_counts_as_its_current_text`, `test_a_deleted_comment_withdraws_the_yes`, `test_a_new_head_commit_is_judged_again`, `test_a_failing_or_unverifiable_api_answer_is_not_approved`, `test_the_approvals_workflow_runs_only_base_branch_code` (no checkout of the pull request; the two events; its permissions), `test_the_required_status_is_pinned_to_github_actions`, `test_high_requires_the_comment_and_a_chat_yes_still_lets_work_go_on_locally`, `test_medium_passes_on_a_bound_chat_yes_without_a_comment`, `test_writes_to_the_transcript_folder_are_blocked_by_edit_and_by_shell`, `test_decisions_are_not_code_owned_when_an_agent_merges` (Medium and High), `test_decisions_stay_code_owned_when_a_person_merges`, `test_guard_files_stay_code_owned`, `test_playback_explains_go_aheads_when_an_agent_merges`, `test_playback_at_high_says_the_pull_request_waits_for_one_comment`.

**G4 (R058, R060, R063, and the review notes' "Checks fix follow-ups").** Files: `core/guard/{pins.py,config.py,ci.py}`, `core/rekha/manifest.py` and `core/health/checks/guards.py` (the normalised hash, through the one function), `core/rekha/render.py` (the seeded-decision refusal), `packs/django-react/templates/tools/guard/stack.toml.j2`, `packs/django-react/templates/renovate.json.j2`, `packs/django-react/files.toml`, `core/rekha/interview.py` (the playback), `core/guard/README.md`, `docs/spec/05-enforcement.md`; new seeded decisions `packs/django-react/templates/docs/decisions/{0003-renovate-python-versions,0004-renovate-npm-versions,0005-renovate-postgres-digest}.md.j2`; tests in `core/guard/tests/{test_ci.py,test_action_pins.py}`, `tests/core/test_manifest.py`, `tests/pack/`, `tests/core/test_interview.py`.
- **Why:** Renovate's PyPI and npm pull requests edit owned files (`pyproject.toml`, `package.json`, `frontend/package.json`), and a digest bump edits `docker-compose.yml`. Each fails R-GUARDS's hash check from Medium up, so every dependency update would wait for a person. R052 solved this for the workflow's action pins by recording the new hash on Renovate's branch. Read its code first (`stack.toml [action_pins]`, `guard/pins.py`, `accept_edit.py`, `ci.check_action_pins`, the seeded decision `0002`): G4 changes none of R052's behaviour for the action pins.
- **A bump doesn't change the hash, so nothing is recorded** (the fourth review's High 7; this replaces "record it on Renovate's branch" for these three kinds, and with it the question of who runs that command). The owned-file hash of `pyproject.toml`, the `package.json` files and `docker-compose.yml` is taken over a **normalised form**: the version specifier of each package already listed, and the image's `@sha256:` digest, are left out; every package name, the image's name and tag, and every other byte stay in. `pins.normalised(path, text)` is the one function; the renderer's manifest writer, the guard's hash check in CI and `health`'s owned-file check all load it from the same file. So:
  - a version or digest bump leaves the manifest untouched, before and after the merge;
  - a new package, a renamed or removed one, a new tag or any other edit changes the hash as before, and still goes through `make add-dep` or a decision;
  - the manifest marks these entries `"normalised": true`, so a hash is never compared across the two forms.
- **One grant per kind, and no grant answers for another.** `stack.toml` gains `[dependency_pins.python]` (`files = ["pyproject.toml"]`), `[dependency_pins.node]` (`files = ["package.json", "frontend/package.json"]`) and `[image_digest]` (`files = ["docker-compose.yml"]`, `image = "postgres"`), each with its own `grant` name and R052's `author` and `branch_prefix` keys. Each has its own seeded decision whose `- What changed:` names that grant and nothing else, tagged `- Modules: repo`. The grant is what lets the pull request merge without the owner; the normalised hash is only what keeps R-GUARDS quiet.
- **"Only this moved", one function per kind,** in `pins.py`, each returning `None` or what else changed (for the message), and each requiring the same number of lines before and after:
  - `other_python_change`: every changed line is a requirement inside a dependency list, for the **same package name** on both sides, and only its version part differs;
  - `other_node_change`: every changed line is a `"name": "version"` pair inside a dependencies table, same name, only the version differs;
  - `other_image_change`: every changed line is the `image:` line of the named image, with the **same name and tag**, and only the `@sha256:` digest differs (R058: "image name, tag and service settings unchanged"). A new tag, minor or major, is the owner's own decision.
- **A new package is never covered.** An added line, a renamed package or a removed one fails the test above, so it still goes through `make add-dep` and its decision. The cooldown (R-COOLDOWN), the lock check (R-LOCK) and the audit (R-CVE) run on the bot's pull request as on any other.
- **What else may change in the pull request.** For the two dependency kinds: that kind's lockfile (`uv.lock`, or `pnpm-lock.yaml`), which Rekha doesn't own. For the image digest: nothing else at all (R058: "any other change in the same PR is refused"). A bot pull request that mixes two kinds is refused whole and says to split it; `renovate.json` keeps the kinds in separate pull requests.
- **Unattended merge** (R060, as R063 narrows it). A pull request merges with nobody present only when all of these hold, each checked by `ci.py` on its own, so no one check stands in for another:
  1. **the diff:** the kind's "only this moved" function returns `None`, and nothing else in the pull request changed;
  2. **the grant:** that kind's seeded decision exists and is current, read from the base branch, never from the pull request;
  3. **the author, for every commit** (the fourth review's High 6; a check of the pull request's opener alone let anyone push a second commit onto Renovate's branch, which PR #6 left open): the pull request was opened by Renovate from a `renovate/` branch of this repository, and **every commit from the base to the head** is one GitHub reports as verified, with Renovate's bot as its author. A commit that is unsigned, unverifiable or anyone else's makes the pull request an ordinary one that waits for the owner; it is not an error;
  4. **the kind:** a library version (Python or npm) or the Postgres digest. **GitHub Actions pin updates are not unattended in v0:** workflows stay code-owned, so those pull requests wait for the owner's review, on R052's route as built, until v0.1's layered rulesets;
  5. **the merge choice:** where a person merges (`C2 = person`), the owner merges Renovate's pull requests like any other, and none of this lifts R-MERGE.

  `renovate.json` turns on Renovate's own automerge for kinds 4 allows, and only where 5 allows it; the ruleset still requires the checks. Before building, read the pinned Renovate release's automerge page and record what it does when a required check fails ([Renovate: automerge](https://docs.renovatebot.com/key-concepts/automerge/)).
- **A repo that already has its own decision 0002–0005.** The seeded standing decisions have fixed numbers. Rendering onto a repo whose `docs/decisions/` already holds another decision under one of them stops, writes nothing, and says which number is taken, with a Fix line. A merged decision can't be renumbered (plan 08 T1), so the fix is on Rekha's side: the standing go-aheads take the next free numbers, and `stack.toml` and the playback carry those. The Fix line gives the exact command. (PR #6 fixed the cross-use of 0002; this is the re-render it left open.)
- **The playback names what is seeded:**

  > **Standing go-aheads Rekha starts you with.** Renovate's own pull requests may: move the pinned GitHub Actions to newer releases (decision 0002; you still merge these); raise the version of a package you already use, Python (0003) or npm (0004); move the Postgres image to a newer build of the same version (0005). The last three merge on their own once the checks pass, when you chose that an agent may merge; otherwise you merge them. Each covers only that bot, only that kind of change, and nothing else in the pull request. A new package, a new Postgres version or any other edit still needs you. Delete a decision's file, with a decision of its own, to take it back.
- Tests first, each with a realistic bot diff and PR body: `test_a_version_bump_does_not_change_the_normalised_hash` (Python, npm, the digest), `test_a_new_package_a_new_tag_or_any_other_edit_changes_it`, `test_render_ci_and_health_share_one_normaliser`, `test_a_version_bump_of_a_listed_python_package_passes`, `test_a_version_bump_of_a_listed_npm_package_passes`, `test_a_digest_bump_passes_alone`, `test_a_new_package_line_is_refused_and_points_to_add_dep` (both kinds), `test_a_renamed_package_is_refused`, `test_a_new_image_tag_is_refused`, `test_a_digest_bump_with_any_other_file_is_refused`, `test_two_kinds_in_one_pull_request_are_refused`, `test_no_grant_answers_for_another_kind` (four grants, twelve wrong pairings), `test_the_grant_is_read_from_the_base_branch`, `test_a_second_commit_by_anyone_else_ends_the_unattended_merge`, `test_an_unverified_or_unverifiable_commit_is_not_unattended`, `test_the_diff_check_fails_on_its_own_when_the_author_check_passes` (and the other way round), `test_action_pin_updates_wait_for_the_owner`, `test_nothing_merges_unattended_where_a_person_merges`, `test_renovate_automerge_is_on_only_for_the_allowed_kinds_and_merge_choices`, `test_a_rerender_onto_a_repo_with_its_own_0003_refuses_with_the_fix`, `test_action_pins_behave_exactly_as_before` (R052's tests, unchanged), `test_playback_names_each_seeded_standing_grant`.

### Who builds, who reviews

Each task names both. Each plan is one branch and one PR (plan 08's lanes merge into its integration branch first); the owner merges. Sonnet builds templates, UI, docs and skill text; Opus (xhigh) builds risky code (render engine, guards and hooks, roles and security, health, auth). A Sonnet build is reviewed by Opus; an Opus build by a second Opus or a Fable pass. The reviewer checks the diff against the plan task and the spec lines it cites, fixes gaps with a test, and reports what it checked and fixed. No task is done before that.

## Interfaces between the plans

Formats in section 13 are binding: `profile.json`, `interview.toml`, `pack.toml`, `manifest.json`, `layers.toml`, `roles.toml`, `docs/rules.md`, decision files.

### Plugin layout (section 02)

```
.claude-plugin/{plugin.json,marketplace.json}
bin/rekha                   sh shim → uv run python -m rekha
pyproject.toml  Makefile  tests/
core/rekha/                 the Python package (import name: rekha)
core/{profile.schema.json,interview.toml,rules.toml,capabilities.toml,levels.toml}
core/files.toml  core/templates/     stack-neutral rendered files
core/guard/                 → tools/guard/   (plain Python, copied, stdlib only)
core/health/                → tools/health/  (plain Python, copied, stdlib only)
packs/django-react/{pack.toml,files.toml,templates/,checks/,planted/}
adapters/claude/{files.toml,templates/,vendor/}
skills/{init,health}/SKILL.md
evals/{profiles/,cases/,transcripts/}
```

### Python API (plan 01 produces; all others consume)

```python
load_profile(path: Path) -> Profile                       # rekha.profile
validate_profile(data: dict, *, draft: bool = False) -> list[Problem]   # Problem(path, message, fix)
load_pack(rekha_root: Path, name: str) -> Pack            # rekha.pack
resolve_rules(profile: Profile, pack: Pack) -> list[RuleInstance]       # rekha.rules
derive(profile: Profile) -> Derived                       # rekha.derive
build_context(profile: Profile, pack: Pack) -> dict       # rekha.context
render(profile_path: Path, out_dir: Path, *, overwrite_owned: bool = False) -> RenderResult   # rekha.render
```

- `RuleInstance(id, slug, text, level, source, checks, moments, state)`: `slug` is the id lower-cased with `_` (`R-NEVER-1` → `r_never_1`); `source` is `default` or `never`; `checks` is a tuple of `CheckSpec(capability, params)`; `state` is `active`, `pending` or `prose-only`.
- **Render context keys** (every template may use these and no others): `profile`, `answers`, `strictness` (`low`/`medium`/`high`), `flags` (`has_ui`, `has_db`, `has_api_contract`, `has_jobs`, `has_ai`), `roles` (A2), `modules` (`layers`, `critical`, `first`, `first_feature`), `rules`, `checks_by_capability`, `derived`, `versions`, `limits`, `created`.
- **CLI:** `rekha interview next|answer|playback|confirm`, `rekha interview --answers FILE --out DIR`, `rekha render --profile FILE [--out DIR] [--overwrite-owned]`, `rekha check preflight|profile`, and `rekha identities --profile FILE --owner-login L --owner-id N --agent-login A (--repository <host>/<owner>/<name> | --from-origin)` (plan 08 T0). Exit codes: 0 ok, 1 problems found, 2 usage, 3 owned-file drift.

### `files.toml` (one per layer: core, pack, adapter)

```toml
schema_version = 1
[[file]]
src = "templates/Makefile.j2"     # .j2 is rendered; anything else is copied byte for byte
dest = "Makefile"
kind = "owned"                    # owned | seeded | vendored
when = "true"                     # a Jinja expression over the context
mode = "644"
[[tree]]
src = "guard"
dest = "tools/guard"
kind = "owned"
```

Two layers writing the same `dest` is an error. `pack.toml` capability tables gain two optional keys beside `template` and `planted`: `dest` (default `tools/checks/<capability>.toml`, with `-` written as `_`: `banned_api.toml`) and `planted_dest` (default `backend/tests/rules/planted/{{ rule.slug }}.py`).

### Formats added (SQ12)

| File | Shape | Writer → reader |
|---|---|---|
| `profile.json` additions | `modules` (SQ1), `created` (ISO date; stamps `last_verified`, so output depends only on the profile), `identities` (SQ18, with `repository`), `limits.doc_fresh_days`; **`activated`**: `[{"rule", "target", "decision"}]`, the one home of a rule's state (08 T0, T9); answer `E9`, the production-data choice (09 T2) | 01 → all |
| `manifest.json` additions | every entry has `sha256` and `mode` (vendored too); optional `decision`; `profile_sha256`, so a profile changed without a re-render is seen (08 T0, T3); `"normalised": true` on the dependency manifests and the Compose file, whose hash leaves out the versions of listed packages and the image digest (G4) | 01, G4 → 04, 06 |
| `tools/checks/<capability>.toml` | `[[instance]] rule = "R-NEVER-1"`, then that capability's params, `message`, `fix` | 03 → 03, 06 |
| `tools/checks/rules.json` | the resolved rule list: `[{"id","slug","state","capabilities","text","source","waiting","fingerprint"}]`. Rebuilt by the render and by `make rules`, never edited by hand (08 T0, T3) | 03 (render), 08 → 03, 06, 07, 08 |
| `tools/guard/config.toml` | `protected_branches`, `[deny_read]`, `[generated]`, `[immutable]`, `[tests]`, `[ask]`, `[dep]`, `[stop]`, `[merge]` | 04 (from rules) → guards |
| `.rekha/logs/hooks.jsonl` (git-ignored) | `{"ts","hook","tool","rule","decision":"allow\|block\|ask","ms","session"}`; never the command or file text | 04 → 06 |
| `.rekha/logs/wrappers.jsonl` (git-ignored) | `{"ts","script","who","args","decision_id","result"}` | 04 → 06 |
| `.rekha/logs/verify.jsonl` (git-ignored) | `{"ts","level":"fast\|verify\|full","seconds","ok","head","dirty"}`: `dirty` is true when the tree had uncommitted changes (08 T0) | 02 → 06 |
| `.rekha/exceptions.toml` | `[[exception]] rule, target, reason, expires (date), decision` | owner → 03, 06 |
| `backend/modules/ai/live.toml`, `evals/<job>/v<N>.json` *(if B4)* | `[jobs] <job> = <version>`; record: `{job, version, settings:{model,temperature,tools}, runs_per_case (≥ 3), cases, passed, safety_failed, kind:"auto\|manual", evidence}` | 04 wrapper → 03 test |
| `pack.toml` `[images]` | `postgres = "postgres:17.<minor>@sha256:<digest>"`: an image reference, apart from `[versions]` (08 T0, T11) | 02 → 02, 03 |
| `files.toml` `role` | optional, per file: `instruction` or `product`, which decides what a template may read (08 T2) | 08 → 01, 07 |
| `tools/guard/stack.toml` | `[action_pins]` (R052), `[dependency_pins.python]`, `[dependency_pins.node]` and `[image_digest]` (R058): one standing grant each, with `files`, `grant`, `author`, `branch_prefix` | 03, G4 → guards |
| `tools/guard/config.toml` additions | `repository` (G1); `[immutable] decisions` (08 T1); the closed table of hosting commands an agent may not run (09 T10) | 04 → guards |
| `.github/workflows/approvals.yml`, the status `rekha/approvals` | the owner's comment on a pull request, read by base-branch code only; required at High (G3: R059, R061) | G3 → the ruleset, 06 |
| A go-ahead comment | by the owner's numeric id: `yes` and one or more decision ids (G3) | the owner → G3 |
| `docs/rules.md` entry, optional lines after `Why` | `Entry points`, `Not applicable` (a way in with its reason), `Boundary` (08 T9) | 08 → 03, 06 |
| `docs/facts.md` | owned, at most 40 lines; ten fixed headings (08 T2) | 08 → every agent |
| Decision file tags | `- Modules:`, `- Features:`, `- Rules:`, `- Supersedes:` between `Date` and `The owner's words` (08 T1) | 08 → 04, 06, 08 |
| `.rekha/prod_reader.toml`, `tools/prod_queries/<name>.sql`, the reader's request, answer and log line; the reader account's folder (its credentials, its copy of `main`, `confirmed.json`, its log) | plan 09 T3–T5, T7, T8 | 09 → 06, 09 |
| Ids, one grammar each | a decision id is four or more digits; a rule id is `R-[A-Z0-9]+(-[A-Z0-9]+)*`; one shared reader for each (08 T0) | 08 → all |
| `derived.prod_access` | `auto`, `click` or `none` (was `read-only` or `none`); `derived.prod_query`: `free` or `named` (09 T2) | 09 → 04, 05, 06 |
| `make health` JSON | `{"schema_version":1,"level":n,"areas":{name:{"passed","applicable"}},"findings":[{"id","area","level","status":"fail\|na\|pending\|info","what","where","fix"}]}` | 06 → 05, 07 |

### Make targets added by plans 06–09

Registered once, by the integration owner, in 08 T0 (`Makefile.j2`, `pack.toml [commands]`, the exact-set tests): `context`, `rules`, `rule-activate`, `plan`, `plan-resume`, `plan-done`, `new-workflow`, `later`, `health` (plan 06), `prod-reader`, `prod-reader-setup`, `prod-reader-check`, `prod-views` (plan 09; the first three run nothing and print the command for the owner's own terminal, since the reader runs as its own account, R062). `make decision` takes `MODULES`; `make new-module` takes `CRITICAL` and `DECISION`.

### Init, in order

The init skill (plan 05 T7) and `rekha` follow one sequence, tested from a fresh render (plan 08 T16):

1. `rekha check preflight`: the folder and the tools.
2. Look at what is there (an empty folder in v0).
3. The interview: `rekha interview next` and `answer`, each answer saved at once.
4. The playback, corrected until the owner says yes; `rekha interview confirm`. The playback carries the production-data block (plan 09 T2), the standing go-aheads Rekha seeds (G4) and the go-aheads block (G3: when an agent merges at Medium or High, and the pull-request comment at High).
5. `rekha render`, then the prose the agent writes (the product page, the first module's spec).
6. The owner's nevers become checks (`add-check`'s operation).
7. **`git init`, before anything is installed** (the fourth review, checked in the code: `setup.py` skips the git hooks when the folder isn't a repository, so with the old order the first commit was made with no hooks in place). No commit yet.
8. `make setup` (which now installs the hooks), `make verify`, and every planted violation caught.
9. The owner's choice of remote: a GitHub repository, or local only. **With a GitHub remote only:** `rekha identities` (the owner's login and id, the agent's login, the repository), then `rekha render` again so CODEOWNERS, the guard's config and the facts file carry them.
10. `make verify` on that final state.
11. One commit, made with the hooks in, and the first push.
12. `python3 tools/guard/wrappers/protect.py --apply`, then `--check`.

A local-only repository skips the identities half of step 9, step 12 and the push; `health` then reports the server-side guards as "not applicable", with pre-push and the nightly run as the floor.

### A check's error message (05; every plan)

```
R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.
Fix: use core.api.now(). Why: docs/rules.md#r-clock
```

One function writes it everywhere: `broken(rule_id, path, line, what, fix) -> str` in `tools/checks/report.py` (03 T1), also imported by `tools/guard/` and `tools/health/`.

### Which plan owns which rule

Tier 1 is what `regulated-high` renders; tier 2 is what only Low or Medium profiles use (section 12's build order).

| Rules | Owner | Tier |
|---|---|---|
| R-CLOCK, R-ENV, R-TODO, R-LINKS, R-PURE, R-LAYERS, R-LOGS, R-PII, R-RULES, R-MAP, R-APPEND, R-AI (test half), R-NAV, R-ROLES, R-A11Y, R-TOKENS, R-STATES, R-COOLDOWN, R-LOCK, R-CVE, R-SAST, R-SECRETS (scan half), R-PR, R-GUARDS (CODEOWNERS half), R-TENANT, R-STAGE | 03 | 1 |
| R-GIT, R-MERGE, R-TESTS, R-GEN, R-MIGR, R-DONE, R-ASK, R-DEPS, R-SECRETS (deny half), R-ROLESPLIT, R-GUARDS (hash half), R-AI (go-live wrapper) | 04 | 1 |
| R-NEVER-n: `banned-api`, `boundary`, `immutable-record`, `scoped-data`, `pii-guard`, `rule-test` | 03 | 1 |
| R-NEVER-n: `immutable-path`, `generated-path`, `ask-gate` | 04 (config) + 03 (planted) | 1 |
| Low and Medium variants: `add-dep` warn and block modes, cooldown 1 and 3 days, audit weekly and per PR, no Semgrep at Low, C2 ≠ person | 03 T9, 04 T6 | 2 |
| R-ROLESPLIT's flow check, session check (variables, files, signed-in tools) and the reader's column check; the production reader at every level | 09 | 1 |
| R-MAP's decision and plan shapes, render-fresh and references; R-RULES' lifecycle (nevers and default rules) and wiring tests at High; R-LOCK's image digest | 08 | 1 |
| R-GIT's push (R054); R-MERGE's and R-GUARDS's server side at every merge choice (R055); R-ASK's go-aheads in chat and on the pull request (R056, R059, R061); R-GUARDS's normalised hash and Renovate's unattended merges (R058, R060, R063) | the guard-tighten lane | 1 |

## v0 is done when (section 01)

| # | Test | Proven by |
|---|---|---|
| 1 | Rekha's CI renders the v0 sample profiles; each repo's verify passes and every planted violation is caught | 07 T4 |
| 2 | `/rekha:init` on an empty folder, answered for the first user's product, gives a repo whose verify passes first time, no hand fixes | 07 T7 (owner-run) |
| 3 | Each "never" answer produced a check that fails on a planted violation | 03 (every task), 07 T4 step 4 |
| 4 | A second person runs the repo's `task` skill on a small task end to end | 07 T7 (person-run) |
| 5 | The plugin's own evals pass | 07 T6 |
| 6 | The six acceptance scenarios pass with no AI: a rule becomes real; the owner changes their mind; a critical module added later; two workers race; a fresh agent resumes; an outside service acts and the worker dies before recording it | 08 T17 |
| 7 | The with-and-without proof is run and recorded, and nothing ships on a "worse" | 08 T15 |
| 8 | Production reads go only through the production reader; the attack review's findings are fixed with tests | 09 T12 |

## If time runs short (section 12)

Already moved to v0.1 by the owner (PQ7): the QA agent (05 T9) and the design reviewer (05 T6's last agent; the `design` skill and UI checks stay). What moves next, in this order:

1. Plugin evals beyond the first few cases (07 T6 keeps three).
2. Plan 08's own list: the "Potentially affected" block of `make context CHANGED=1`, then the rules-by-kind block of the module view.
3. Plan 09's own list: the "jump" flag in `health`, the server-log warning at High. (The `returns` check on named queries was here; the fourth review took it off: it stays at High.)
4. Health's `info` findings that only count things (06 T5).

Never wait: checks, planted violations, render and interview; 08 T0–T3, T7's record, T9's lifecycle, T15 and T17; 09 T1, the reader's own account (R062), the role check, the confirmed column list, the `returns` check at High, the stale-policy contract and the budget; G1–G4. Unattended running, the box and health level 4 are already v0.1.

## Rules for every plan

- Never name the first or second user's product, company or people (R010). Examples use orders and shops. Never copy private code (R006).
- No cost figures anywhere.
- Behaviour the spec doesn't state is not built: it's added to "Spec questions" here with a recommendation.
- Python 3.13 through uv; Jinja2 templates; pytest. No `jq`, no shell logic beyond thin shims (R025).
