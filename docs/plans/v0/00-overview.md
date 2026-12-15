# Rekha v0: plan overview

Nine plans build v0. This page gives their order, what can run in parallel, the contracts between them, when v0 is done, and what slips first. Spec: `docs/spec/` (sections 01–13), `docs/decisions.md` (R001–R025) and `docs/plans/v0/review-notes.md` (R026–R058, which win over any plan where they differ). Plans 01–05 are built or being finished; plans 06–09 are what the stages below order.

**v0's scope is frozen.** The owner's rule after the third outside review (15 Dec): once plans 08 and 09 pass the fourth review, nothing more is added to v0. Build it, then measure it with the with-and-without proof (plan 08 T15). A high bar for adding more process. Anything found while building that isn't a fix goes to section 12 as v0.1.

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
| SQ18 | `make agent` must set the agent identity's token as the only credential; where the token comes from isn't stated. Where the agent login and the owner's pinned account id are stored isn't either. | v0 supports a machine account added with `gh auth login`; the launcher reads `gh auth token --user <agent-login>` into the session's environment and refuses if it's missing. A GitHub App comes in v0.1. Store `"identities": {"owner_github_login": …, "owner_github_id": …, "agent_github_login": …, "repository": "<host>/<owner>/<name>"}` in the profile, written by `rekha identities` once the remote exists ("Init, in order" below). | 04 T6, 05 T7, 08 T16 |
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
| 09 | [production-access](09-production-access.md) | Today's production reader switched off; the production reader, its role, allow list, named queries, budget and log | 04; 08 T0 |
| — | The guard-tighten lane (below) | R054 pushes, R055 the admin bypass, R056 the transcript check, R058 and Renovate's standing grants | 03 and 04 merged |

### Order: stages and lanes

At most four heavy agents at once. The first two waves are done (plans 01, 02 and 04 are on `main`). What is left runs in the third review's stages, with plan 09 and the guard-tighten lane placed.

| Stage | Work | Lanes at once |
|---|---|---|
| 0 | Finish the checks integration and R052 on `v0-03-checks`; finish skills T1–T6 with the R034 flow on `v0-05-skills`; merge both | 2 |
| 1 | **Contracts and switches.** 08 T0 (the contracts, by the integration owner) ∥ 07 T1–T2 and the `run_sample` step registry (the harness everything later is proven in) ∥ **09 T1** (today's production reader off, R057: its own small PR to `main`, first) ∥ **the guard-tighten lane, G1–G4** (once the checks PR is merged). No stage 2 lane starts before 08 T0 is merged | 4 |
| 2 | 08 T1 ∥ T7 ∥ T9 ∥ T11; then 06 T1 and 09 T2–T3 as lanes free; 08 T14's first draft | 4 |
| 3 | 08 T2 → T3 (lane A) ∥ 08 T4 → T5 (lane B) ∥ 08 T8 then T16 (lane C) ∥ 08 T10 then 06 T2–T5 (lane D); 09 T4–T8 as lanes free | 4 |
| 4 | 08 T12 (every skill, in one pass) ∥ 05 T7–T8 (the init and health skills) ∥ 06 T6 ∥ 09 T9–T11 | 4 |
| 5 | **Integration.** 07 T3–T6 ∥ 08 T13 ∥ 08 T17 (the six scenarios) ∥ 09 T12 (the attack review). Golden trees are regenerated once, here | 4 |
| 6 | 08 T15: run the proof, record it, apply approved simplifications, run the affected tests again; 08 T14's final pass; the PRs | 2 |
| 7 | 07 T7, the acceptance run | 1 |

**Hours left** (agent hours, build plus review): plan 08 about 114.5; plan 09 about 72.5; the guard-tighten lane about 24.5; plans 06 and 07 as their own tasks say.

**One integration owner for shared files.** These are edited by one agent only (the builder of 08 T0, kept until stage 6): `packs/django-react/templates/Makefile.j2`, `packs/django-react/pack.toml`, the three `files.toml`, `verify_steps.toml.j2`, `core/api.py.j2`, `core/levels.toml`, `core/profile.schema.json`, `core/interview.toml`, `adapters/claude/templates/.claude/settings.json.j2`, `tests/pack/test_makefile.py`, and `tests/samples/run_sample.py`'s step list. 08 T0 registers every Make target, file entry, verify step and sample step that plans 06–09 need, before any lane starts; a target whose script isn't built yet prints "not built yet (plan NN T<n>)" and exits 2, and 07's `stubs` step proves none is left at the end. A lane that needs a shared file changed later hands the integration owner the diff; lanes rebase.

**Branches.** Plan 08 is one integration branch, `v0-08-facts-context`, cut from `main` after stage 0; its lanes work in their own worktrees and merge into it. Plans 06 and 07 keep their own branches, rebased on it. Plan 09 is `v0-09a-prod-off` (T1, from `main`) and then `v0-09-prod-reader`, cut from the integration branch after 08 T0. The guard-tighten lane is `v0-04c-guard-tighten`, from `main`. Never commit to `main`.

### The guard-tighten lane (R054–R056, R058, and the checks follow-ups)

Four small tasks on the guard, settled with the third review and the R052 build. They run in stage 1, after the checks PR is merged, in one lane and one PR, in the order G1, G4, G2, G3 (G4 first among the larger ones: plan 08 T11 uses it in stage 2). Guard code: Opus builds, Fable reviews.

| Task | What | Hours (build + review) |
|---|---|---|
| G1 | `push.py`: the current branch only, every push URL checked, no tags or submodules, one protected-branch matcher, the commit in the log (R054) | 2.5 + 1 |
| G2 | `protect.py`: admins bypass the update ruleset through a pull request only; say what admins can do; more than one admin; the live check (R055) | 3 + 1, and 1 for the live check |
| G3 | The transcript check, the transcript folder, decisions out of CODEOWNERS when an agent merges, the playback's words (R056) | 6 + 2 |
| G4 | Renovate's other standing grants, on R052's route: versions of packages already listed (PyPI, npm), and the Postgres digest (R058); the playback names what is seeded | 6 + 2 |

**G1 (R054).** Files: `core/guard/wrappers/push.py`, `core/guard/rules/git_guard.py`, a new `core/guard/branches.py`, `core/guard/config.py`, `core/templates/tools/guard/config.toml.j2`, `core/guard/README.md`, `docs/decisions.md` (R034's row), `docs/spec/05-enforcement.md`; tests in `core/guard/tests/{test_wrappers.py,test_wrapper_attacks.py,test_git_guard.py}`.
- R034's row now reads: "An agent may push its current task branch to the project's configured repository without a separate decision. The push is logged. Force-pushes, deletions, protected branches and skipped checks remain prohibited. Merge permissions are governed separately."
- `--branch` stays, but a value other than the branch `HEAD` is on is refused.
- **The project's repository** is `identities.repository` in the profile, rendered to `tools/guard/config.toml` as `repository`. `push.py` reads every push URL of `origin` (`git remote get-url --push --all origin`, which expands `pushInsteadOf` rewrites: [git-remote](https://git-scm.com/docs/git-remote)) and refuses unless each one is that repository (the `https`, `ssh://` and `git@host:` forms and a `.git` ending compared as one; host and names without regard to case). No `repository` set is a refusal with the fix "run `rekha identities`".
- The push names the resolved commit, `<sha>:refs/heads/<branch>`, with `--no-follow-tags` and `--recurse-submodules=no`.
- `branches.is_protected(name, patterns)` is the one matcher; `push.py` and `git_guard.py` both call it, so a pattern such as `release/*` means the same in both.
- The log line carries the branch and the commit.
- Tests first: `test_push_refuses_a_branch_that_is_not_the_current_one`, `test_push_refuses_when_any_push_url_is_another_repository`, `test_push_url_forms_are_compared_as_one`, `test_push_refuses_without_a_configured_repository`, `test_push_sends_the_resolved_commit_with_no_tags_and_no_submodules`, `test_push_and_git_guard_agree_on_protected_branches` (one table, both callers), `test_push_log_has_the_branch_and_the_commit`.

**G2 (R055).** Files: `core/guard/wrappers/protect.py`, `core/guard/README.md`, `docs/spec/05-enforcement.md`; tests in `core/guard/tests/test_wrappers.py`; the record `docs/research/admin-bypass-live-check.md`.
- `enforce_admins` stays false at every level: a solo owner can't approve their own pull request, and needs a way out when CI is broken.
- The owner-only update ruleset's bypass entry becomes `"bypass_mode": "pull_request"`: an actor "can only bypass rules on pull requests" ([rulesets API](https://docs.github.com/en/rest/repos/rules)), so nobody, an admin included, pushes straight to `main`.
- `protect.py --check --json` gains what `health` prints (plan 06 T3): `admin-bypass` (what a repository admin can still do, in one sentence per protection), `admins` (how many accounts hold admin rights, and "admins can update main" when it is more than one: today the admin role is counted as the owner alone), and `agent-not-admin` (`off`, a failure, when the agent's account has admin rights).
- **Live check before it ships:** on a throwaway GitHub repository with the owner's account and the agent's, apply the settings and record what really happens: an admin's direct push to `main`; an admin merging their own pull request with no approval and with a failing check; the agent pushing to `main` and merging; a second admin. The owner's accounts are needed, so this step is the owner's or is run with the owner present. G2 doesn't merge until the record matches the plan, or the plan is corrected to the record.
- v0.1: layered rulesets, so the owner skips review but never CI.
- Tests first: `test_update_ruleset_bypass_is_pull_request_only`, `test_enforce_admins_stays_false_and_check_says_what_admins_can_do`, `test_more_than_one_admin_is_said_plainly`, `test_an_agent_account_with_admin_rights_fails`, `test_an_existing_always_bypass_is_reported_off_until_applied_again`.

**G3 (R056).** Files: a new `core/guard/transcript.py`, `core/guard/hook.py`, `core/guard/rules/{ask_gate.py,path_rules.py}`, `core/guard/decisions.py`, `core/guard/config.py`, `core/templates/tools/guard/config.toml.j2`, `packs/django-react/templates/.github/CODEOWNERS.j2` and the guard path list it is built from, `packs/django-react/templates/tools/checks/guard_owners.py`'s data, `core/rekha/interview.py` (the playback), `core/guard/README.md`, `docs/spec/05-enforcement.md`; tests in `core/guard/tests/{test_spoken_approvals.py,test_path_rules.py,test_hook.py}`, `tests/pack/`, `tests/core/test_interview.py`; fixtures `core/guard/tests/fixtures/transcripts/`.
- **A go-ahead counts only if the owner typed it.** Where the hook lets a call through on a decision (an ask-first file or command, and a Bash command that runs a wrapper with `--decision`), it now also requires that the decision's `- The owner's words:` text appears, whole, in a message the owner typed: in this session's transcript (the hook's `transcript_path` input) or another session's in the same folder. Not in a tool's output, a file, a subagent's report, a scheduled or cross-session message, or a block the session marks as pasted. Compared after collapsing spaces and straightening quotes.
- **Read as a contract that can break.** Claude Code documents `transcript_path` as the "path to conversation JSON" and says the file "is written asynchronously and may lag the in-memory conversation" ([hooks](https://code.claude.com/docs/en/hooks)); it does not document the lines' shape. So, as SQ22 did: before building, read the current docs and a transcript made by the installed version; keep one recorded transcript per supported Claude Code version as a fixture (made-up words, no names); `transcript.owner_typed(path)` is the one function that knows the shape. The hook waits up to 2 seconds for a lagging file. A transcript it can't read, or a shape it doesn't know, **fails closed**: the go-ahead doesn't count, and the Fix line says to ask the owner to type it again, or to run the command in their own terminal.
- **The guard blocks writes to the transcript folder** (the folder of `transcript_path`, and Claude Code's `projects` folder above it), by an edit tool or a shell command, at every level; no decision lifts it.
- **Decisions leave CODEOWNERS at Medium and High when the owner chose "an agent merges"** (`C2 = agent`), so a pull request that records a decision no longer waits for the owner. The guard's own files (`.claude`, `tools/guard`, the workflows, the checks) stay code-owned. With `C2 = person` or `agent-low-risk` nothing changes.
- **What still stands behind it:** CI's R052 check (an ask-first file in the diff must cite a decision that names it); a merged decision can't be edited (plan 08 T1); and `health` lists every decision merged since the owner last looked (plan 06 T5; read later, never blocking).
- **The playback says it plainly,** when `C2 = agent` at Medium or High:

  > **Your go-aheads.** When you say yes in chat, the agent writes your words down as a decision, and the guard checks that you really typed them. Because you chose that an agent merges, a pull request that records a decision no longer waits for your approval. `make health` lists every decision merged since you last looked, so you can read them later. Changes to the agent's own rules (the guard, the checks, the workflows) still wait for you.
- **Known limits, said in the README:** a short go-ahead ("yes") proves the owner typed those words in this project, not what they were about: the list in `health` is where the owner sees what each was used for. Text the owner pastes counts as theirs where the session doesn't mark it as pasted. CI can't see a transcript, so its check is of the decision's shape. Unattended sessions (v0.1) must mark their prompt so it is never read as the owner's.
- Tests first: `test_words_typed_by_the_owner_count`, `test_words_only_in_a_tool_result_do_not_count`, `test_words_only_in_a_file_or_a_web_page_do_not_count`, `test_subagent_scheduled_and_cross_session_messages_do_not_count`, `test_words_from_an_earlier_session_of_this_project_count`, `test_an_unreadable_or_unknown_transcript_fails_closed`, `test_a_lagging_transcript_is_waited_for_then_refused_with_the_fix`, `test_wrapper_commands_with_a_decision_are_checked_in_the_hook`, `test_writes_to_the_transcript_folder_are_blocked_by_edit_and_by_shell`, `test_decisions_are_not_code_owned_when_an_agent_merges` (Medium and High), `test_decisions_stay_code_owned_when_a_person_merges`, `test_guard_files_stay_code_owned`, `test_playback_explains_go_aheads_when_an_agent_merges`.

**G4 (R058, and the review notes' "Checks fix follow-ups").** Files: `core/guard/{pins.py,config.py,ci.py}`, `core/guard/wrappers/accept_edit.py`, `packs/django-react/templates/tools/guard/stack.toml.j2`, `packs/django-react/templates/renovate.json.j2` (the PR body's one command, per kind), `packs/django-react/files.toml`, `core/rekha/interview.py` (the playback), `core/guard/README.md`, `docs/spec/05-enforcement.md`; new seeded decisions `packs/django-react/templates/docs/decisions/{0003-renovate-python-versions,0004-renovate-npm-versions,0005-renovate-postgres-digest}.md.j2`; tests in `core/guard/tests/{test_ci.py,test_wrappers.py}`, `tests/pack/`, `tests/core/test_interview.py`.
- **Why:** Renovate's PyPI and npm pull requests edit owned files (`pyproject.toml`, `package.json`, `frontend/package.json`), and a digest bump edits `docker-compose.yml`. Each fails R-GUARDS's hash check from Medium up, so every dependency update would wait for a person. R052 solved exactly this for the workflow's action pins. Read its code first (`stack.toml [action_pins]`, `guard/pins.py`, `accept_edit.py`, `ci.check_action_pins`, the seeded decision `0002`): G4 adds three more grants of the same shape and changes none of R052's behaviour.
- **One grant per kind, and no grant answers for another.** `stack.toml` gains `[dependency_pins.python]` (`files = ["pyproject.toml"]`), `[dependency_pins.node]` (`files = ["package.json", "frontend/package.json"]`) and `[image_digest]` (`files = ["docker-compose.yml"]`, `image = "postgres"`), each with its own `grant` name and R052's `author` and `branch_prefix` keys. Each has its own seeded decision whose `- What changed:` names that grant and nothing else, tagged `- Modules: repo`.
- **"Only this moved", one function per kind,** in `pins.py`, each returning `None` or what else changed (for the message), and each requiring the same number of lines before and after:
  - `other_python_change`: every changed line is a requirement inside a dependency list, for the **same package name** on both sides, and only its version part differs;
  - `other_node_change`: every changed line is a `"name": "version"` pair inside a dependencies table, same name, only the version differs;
  - `other_image_change`: every changed line is the `image:` line of the named image, with the **same name and tag**, and only the `@sha256:` digest differs (R058: "image name, tag and service settings unchanged"). A new tag, minor or major, is the owner's own decision.
- **A new package is never covered.** An added line, a renamed package or a removed one fails the test above, so it still goes through `make add-dep` and its decision. The cooldown (R-COOLDOWN), the lock check (R-LOCK) and the audit (R-CVE) run on the bot's pull request as on any other.
- **What else may change in the pull request.** For the two dependency kinds: that kind's lockfile (`uv.lock`, or `pnpm-lock.yaml`), which Rekha doesn't own, and the manifest's entries for the files recorded. For the image digest: nothing else at all (R058: "any other change in the same PR is refused"). A bot pull request that mixes two kinds is refused whole and says to split it; `renovate.json` keeps the kinds in separate pull requests.
- **Recording:** as R052: on Renovate's own branch, `accept_edit.py <file> --decision <id>` records the move when the matching function returns `None`, and `ci.py` checks the same on the pull request (Renovate's login, a branch with its prefix, from this repository; the grant read from the base branch, never from the pull request). A replaced standing decision is refused (plan 08 T1).
- **The playback names what is seeded:**

  > **Standing go-aheads Rekha starts you with.** Renovate's own pull requests may: move the pinned GitHub Actions to newer releases (decision 0002); raise the version of a package you already use, Python (0003) or npm (0004); move the Postgres image to a newer build of the same version (0005). Each covers only that bot, only that kind of change, and nothing else in the pull request. A new package, a new Postgres version or any other edit still needs you. Delete a decision's file, with a decision of its own, to take it back.
- **Left open, said plainly:** someone still has to run the one recording command on Renovate's branch (R052 left this to whoever picks the pull request up). With nobody present that is an unattended agent, which is v0.1. OQ14 in plan 08.
- Tests first, each with a realistic bot diff and PR body: `test_a_version_bump_of_a_listed_python_package_passes`, `test_a_version_bump_of_a_listed_npm_package_passes`, `test_a_digest_bump_passes_alone`, `test_a_new_package_line_is_refused_and_points_to_add_dep` (both kinds), `test_a_renamed_package_is_refused`, `test_a_new_image_tag_is_refused`, `test_a_digest_bump_with_any_other_file_is_refused`, `test_two_kinds_in_one_pull_request_are_refused`, `test_no_grant_answers_for_another_kind` (four grants, twelve wrong pairings), `test_the_grant_is_read_from_the_base_branch`, `test_only_renovates_own_branch_can_record`, `test_action_pins_behave_exactly_as_before` (R052's tests, unchanged), `test_playback_names_each_seeded_standing_grant`.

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
- **CLI:** `rekha interview next|answer|playback|confirm`, `rekha interview --answers FILE --out DIR`, `rekha render --profile FILE [--out DIR] [--overwrite-owned]`, `rekha check preflight|profile`, and `rekha identities` (plan 08 T16). Exit codes: 0 ok, 1 problems found, 2 usage, 3 owned-file drift.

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
| `manifest.json` additions | every entry has `sha256` and `mode` (vendored too); optional `decision`; `profile_sha256`, so a profile changed without a re-render is seen (08 T0, T3) | 01 → 04, 06 |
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
| `tools/guard/config.toml` additions | `repository` (G1); `[immutable] decisions` (08 T1) | 04 → guards |
| `docs/facts.md` | owned, at most 40 lines; ten fixed headings (08 T2) | 08 → every agent |
| Decision file tags | `- Modules:`, `- Features:`, `- Rules:`, `- Supersedes:` between `Date` and `The owner's words` (08 T1) | 08 → 04, 06, 08 |
| `.rekha/prod_reader.toml`, `tools/prod_queries/<name>.sql`, the reader's request, answer and log line | plan 09 T3, T5, T7, T8 | 09 → 06, 09 |
| Ids, one grammar each | a decision id is four or more digits; a rule id is `R-[A-Z0-9]+(-[A-Z0-9]+)*`; one shared reader for each (08 T0) | 08 → all |
| `derived.prod_access` | `auto`, `click` or `none` (was `read-only` or `none`); `derived.prod_query`: `free` or `named` (09 T2) | 09 → 04, 05, 06 |
| `make health` JSON | `{"schema_version":1,"level":n,"areas":{name:{"passed","applicable"}},"findings":[{"id","area","level","status":"fail\|na\|pending\|info","what","where","fix"}]}` | 06 → 05, 07 |

### Make targets added by plans 06–09

Registered once, by the integration owner, in 08 T0 (`Makefile.j2`, `pack.toml [commands]`, the exact-set tests): `context`, `rules`, `rule-activate`, `plan`, `plan-resume`, `plan-done`, `new-workflow`, `later`, `health` (plan 06), `prod-reader`, `prod-reader-setup`, `prod-reader-check`, `prod-views` (plan 09). `make decision` takes `MODULES`; `make new-module` takes `CRITICAL` and `DECISION`.

### Init, in order

The init skill (plan 05 T7) and `rekha` follow one sequence, tested from a fresh render (plan 08 T16):

1. `rekha check preflight`: the folder and the tools.
2. Look at what is there (an empty folder in v0).
3. The interview: `rekha interview next` and `answer`, each answer saved at once.
4. The playback, corrected until the owner says yes; `rekha interview confirm`. The playback carries the production-data block (plan 09 T2), the standing go-aheads Rekha seeds (G4) and, when an agent merges at Medium or High, the go-aheads block (G3).
5. `rekha render`, then the prose the agent writes (the product page, the first module's spec).
6. The owner's nevers become checks (`add-check`'s operation).
7. `make setup`, `make verify`, and every planted violation caught.
8. `git init`, and the owner's choice of remote: a GitHub repository, or local only.
9. **With a GitHub remote only:** `rekha identities` (the owner's login and id, the agent's login, the repository), then `rekha render` again so CODEOWNERS, the guard's config and the facts file carry them.
10. `make verify` on that final state.
11. One commit, and the first push.
12. `python3 tools/guard/wrappers/protect.py --apply`, then `--check`.

A local-only repository skips steps 9 and 12 and the push; `health` then reports the server-side guards as "not applicable", with pre-push and the nightly run as the floor.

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
| R-ROLESPLIT's flow check, session-environment check and the reader's column-kind check; the production reader at every level | 09 | 1 |
| R-MAP's decision and plan shapes, render-fresh and references; R-RULES' lifecycle and wiring tests at High; R-LOCK's image digest | 08 | 1 |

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
3. Plan 09's own list: the "jump" flag in `health`, the `returns` check on named queries, the server-log warning at High.
4. Health's `info` findings that only count things (06 T5).

Never wait: checks, planted violations, render and interview; 08 T0–T3, T7's record, T9's lifecycle, T15 and T17; 09 T1, the role check, the allow list and the budget; G1–G4. Unattended running, the box and health level 4 are already v0.1.

## Rules for every plan

- Never name the first or second user's product, company or people (R010). Examples use orders and shops. Never copy private code (R006).
- No cost figures anywhere.
- Behaviour the spec doesn't state is not built: it's added to "Spec questions" here with a recommendation.
- Python 3.13 through uv; Jinja2 templates; pytest. No `jq`, no shell logic beyond thin shims (R025).
