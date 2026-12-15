# Rekha's CI and sample profiles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rekha proves itself on every PR: golden renders of the two v0 sample profiles (layer 1), each rendered repo installed, verified and caught on every planted violation (layer 2), guard tables (layer 3), plus a first small set of plugin evals and the v0 acceptance run.

**Architecture:** Sample profiles live in `evals/profiles/<name>/` as an answers file, the profile it replays to, and the expected output tree. One pytest module compares trees; one script (`tests/samples/run_sample.py`, from plan 02 T9) drives a rendered repo through install, verify, planted violations and health; a GitHub Actions workflow runs both, one matrix job per profile.

**Tech Stack:** pytest, GitHub Actions, Docker (Postgres 17), uv, pnpm, Playwright, `claude plugin eval`.

**Spec:** `docs/spec/11-testing-rekha.md` (layers 1–4, release checklist), `01-what-rekha-is.md` ("How we know v0 works"), `12-roadmap.md` (v0 contents, how v0 is proven); overview SQ3, SQ8 and the stages; `review-notes.md` (R043, the third pass F4 and F12, R054–R058).

## Global Constraints

- v0 sample profiles: `regulated-high` (High, AI in the product, personal and sensitive data, append-only records, two critical modules) and `prototype-low` (Low, no AI, one organisation, no jobs, one behaviour rule so the rule lifecycle is proven at Low too). `saas-medium`, `pilot-medium` and the toy second pack are v0.1. One **variant**, not a third sample: `regulated-high` with "an agent merges" (T1), for the tests that need an agent's merge at High.
- Layer 1: golden files compared file by file; "every answer changes something"; "re-rendering never touches a seeded file; changing an owned file without a decision is reported; a vendored skill stays at its pinned commit".
- Layer 2, per profile: render → install from scratch → `make verify` passes first time, no hand fixes → every rule's planted violation fails with that rule's message → `make health` reaches level 3 with GitHub-side checks "not applicable".
- Layer 3: each guard input has an expected block or allow; hooks are tested fail-closed.
- Layers 1–3 run on every PR and use no AI.
- Plugin evals: model and judge pinned, 3 runs per case, `--threshold 0.8`; results in `evals/results/` (git-ignored); deterministic graders first.
- Rekha follows its own rules: its repo has an AGENTS.md, decisions, hooks and `make verify`.
- **The harness comes first** (third review, F12). T1, T2's tree comparison, `run_sample`'s step registry and the `evals.yml` workflow file (T4) are built in stage 1, before plan 08's lanes start, because plan 08 T13 and T15 and plan 09 T11 are proven inside them: plan 08 T15 adds its proof job to a workflow that already exists (the fourth review: `evals.yml` lands before T15). T3–T6 run in stage 5 (integration); T7 is stage 7. The golden trees are generated once, in stage 5, after every plan's files exist: until then `test_render_matches_golden` is marked expected-to-fail with that reason, and the comparison itself is tested on small hand-made trees.
- **Proof is by rule id, capability and proof type, not by a count** (F4). The sample run uses the same `required` list `health` uses (plan 06 T2).
- **A negative never touches a shared tree** (F4). Every test that edits, adds or deletes a file renders or copies into its own `tmp_path`; the session's rendered sample and `expected/` are read-only.
- **One integration owner** edits `tests/samples/run_sample.py`'s step list, the plugin's `Makefile` and the workflows (the overview). Other plans register their step through that owner.
- Sample data is made up: shops and orders. R010, R006, no cost figures. Branch `v0-07-ci`.

## Review Focus

1. **A golden diff nobody can read.** When hundreds of files differ, the failure shows the count, the first 10 paths, one unified diff, and the exact command to update. → T2 `test_golden_failure_message`.
2. **A name that must not be published.** Golden trees, fixtures and templates contain none of the words in the maintainers' private list (passed as `REKHA_BANNED_WORDS`, never committed). → T2 `test_no_banned_words`.
3. **Differences between machines.** A render on macOS and on Linux gives the same bytes: sorted order, LF endings, file modes from the manifest, not the disk. → T2 `test_render_is_platform_stable`.
4. **Leftovers between CI jobs.** Each sample run uses its own Compose project and database name and removes its containers and volumes even when a step fails. → T4 `test_sample_cleans_up_after_failure`.
5. **The registry changed overnight.** When a fresh install breaks because of a new upstream release or advisory, the failing job names the package and the step, so the fix is a pin or an exception, not a hunt. → T4 `test_install_failure_names_the_package`.
6. **Equal counts, wrong rules.** A rule with two proofs and a rule with none add up. The step must name the unproven rule. → T4 `test_planted_step_names_the_rule_capability_and_proof_that_is_missing`.
7. **A sample flow that breaks its own rule.** The example flow must have its owner above every module it calls (R043), or the sample teaches the wrong shape. → T1 `test_regulated_high_layers_put_orders_above_payments`.

---

## File structure

```
evals/profiles/{regulated-high,prototype-low}/{answers.json,profile.json,expected/}
evals/cases/*.yaml · evals/README.md · evals/transcripts/.gitkeep
tests/render/{test_golden.py,test_flip.py,test_split.py,conftest.py}
tests/samples/{run_sample.py,test_samples.py}
.github/workflows/{ci.yml,evals.yml}
.pre-commit-config.yaml · .claude/settings.json · docs/decisions.md (existing)
```

---

### Task 1: The two sample profiles

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `evals/profiles/regulated-high/answers.json`, `evals/profiles/prototype-low/answers.json`, both `profile.json` (written by `rekha interview --answers … --date 2026-12-20`, never by hand), `tests/render/profiles.py` (`variant`, below)
- Test: `tests/render/test_profiles.py`

**Interfaces:**
- Consumes: `rekha interview --answers` (plan 01 T4).
- `regulated-high` (SQ8): section 13's example answers (an ordering tool for small shops; roles owner, staff, customer; S1 pilot, B1 high, B2 personal and health-children, B4 yes, C2 person, E3 yes, E4 yes, H1 orders and payments; layers `[["reports"], ["orders"], ["payments"]]`, so `orders` sits above `payments` and the example flow, `orders.cancel_order` calling `payments.refund`, has a valid owner (R043: the built profile on `v0-07-ci` has them side by side and is regenerated); first module `orders`, first feature `place_order`) and three nevers: `banned-api` (the payment provider outside `payments`), `immutable-record` (`orders.SignedAgreement`), `rule-test` (module `orders`: "never send a reminder after 9 pm"). `prototype-low`: a booking page for one shop; roles owner, customer; S1 prototype, B1 low, B2 none, B4 no, C2 agent, E3 no, E4 no, H1 empty; one `banned-api` never, one `prose-only` never with its reason, and one **`rule-test` never** (module `bookings`: "never take a booking for a time that has passed"). The behaviour rule is what lets the sample run prove the lifecycle at Low: it renders pending, and plan 08 T13's step activates it with its table test alone. Without it that step had no rule to activate (the fourth review). Neither sets E9: `regulated-high` (pilot, High) derives production access `auto` with named queries only, and `prototype-low` (prototype) derives `none` (plan 09 T2).

- **A High fixture where an agent merges.** `variant(name, **answers) -> Path` in `tests/render/profiles.py` replays an answers file with the named answers changed and returns the profile; nothing is stored, so there is no second golden tree and no third row in the CI matrix. `variant("regulated-high", C2="agent")` is the fixture for every test that needs an agent's merge at High: plan 08 T17's scenario 2 (a replaced decision refused by `merge.py`; with "a person merges" the wrapper refuses an agent for another reason, and the test would pass without proving anything), the guard-tighten lane's G2 (the update ruleset at every merge choice) and G3 (decisions out of CODEOWNERS). It works on plan 08's `full-high` fixture the same way.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("name", ["regulated-high", "prototype-low"])
def test_profile_is_the_replay_of_its_answers(name, tmp_path):
    assert replay(answers(name), tmp_path, date="2026-12-20") == json.loads(profile(name).read_text())
def test_regulated_high_covers_what_section_11_lists():
    p = load("regulated-high"); ids = rule_ids(p)
    assert p.strictness == "high" and {"R-AI", "R-PII", "R-APPEND", "R-PURE", "R-TENANT", "R-STAGE", "R-RULES"} <= ids and len(p.answers["H1"]) == 2
def test_prototype_low_covers_what_section_11_lists():
    assert not {"R-AI", "R-TENANT", "R-LAYERS", "R-MERGE"} & rule_ids(load("prototype-low"))
def test_prototype_low_has_one_pending_behaviour_rule(): ...      # a rule-test never on `bookings`; state pending in a fresh render
def test_the_agent_merges_variant_differs_from_regulated_high_only_by_c2(tmp_path): ...   # no R-MERGE; an agent may merge; still High
def test_a_variant_is_replayed_not_stored(tmp_path): ...          # no file is written under evals/profiles
def test_detailed_questions_are_all_defaulted(name): ...
def test_regulated_high_layers_put_orders_above_payments():
    assert load_json("regulated-high")["modules"]["layers"] == [["reports"], ["orders"], ["payments"]]
def test_derived_production_access_per_sample(): ...   # regulated-high: auto, named; prototype-low: none
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Write the answers files; generate the profiles.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Samples: regulated-high and prototype-low profiles"`

---

### Task 2: Golden render tests

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `tests/render/conftest.py`, `tests/render/test_golden.py`, `evals/profiles/*/expected/**`
- Modify: `Makefile` (`golden` = `uv run pytest tests/render/test_golden.py --update-golden`)

**Interfaces:**
- `compare_trees(actual: Path, expected: Path) -> TreeDiff(missing, extra, changed)`; pytest option `--update-golden` rewrites `expected/`. **Stage 1 builds the comparison, the option and the message, tested on hand-made trees; the `expected/` trees are generated once in stage 5** (the constraint above). Lockfiles are not part of the tree (SQ3). `expected/.rekha/manifest.json` is compared too, so kinds and modes are golden.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("name", ["regulated-high", "prototype-low"])
def test_render_matches_golden(name, tmp_path, update_golden):
    out = render_to(tmp_path, profile(name))
    diff = compare_trees(out, expected(name))
    assert not diff, diff.message()
def test_golden_failure_message():
    m = TreeDiff(missing=["a"], extra=[], changed=[f"f{i}" for i in range(300)]).message()
    assert "301 files differ" in m and m.count("\n  ") <= 11 and "make golden" in m
def test_render_is_platform_stable(tmp_path): ...       # CRLF checkout and umask 077 give the same manifest and bytes
def test_no_banned_words():                             # skipped with a visible reason when REKHA_BANNED_WORDS is unset locally; required in CI
    ...
def test_golden_trees_have_no_lockfiles_no_license_no_devcontainer(): ...
def test_every_expected_file_is_in_the_expected_manifest(name): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement; run `make golden`; read the generated trees' file lists against section 04's tree before committing them.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Opus reads the diff of `expected/` for both profiles against sections 04 and 05, not only the test code), commit.** `git commit -m "Layer 1: golden renders"`

---

### Task 3: Every answer changes something; the three-kind split

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `tests/render/test_flip.py`, `tests/render/test_split.py`

**Interfaces:**
- `flips(question: Question, profile: dict) -> list[dict]`: for a choice question, the profile with each other option; for an open question, a different text; for a list, one item added. Asked questions in v0 (the 12 core, F1, F2) and the four settable detailed ones (B5, E7, F3, and E9 from plan 09) must change the output; every other detailed question must be refused by validation when set to a non-default (SQ6), which is the test for those.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("qid", ASKED_IN_V0 + ["B5", "E7", "F3", "E9"])
def test_flipping_an_answer_changes_the_render(qid, tmp_path):
    base = tree_hash(render_to(tmp_path/"a", profile("regulated-high")))
    assert any(tree_hash(render_to(tmp_path/f"b{i}", p)) != base for i, p in enumerate(flips(q(qid), load_json("regulated-high"))))
@pytest.mark.parametrize("qid", DEFAULT_ONLY_IN_V0)
def test_unbuilt_detailed_answers_are_refused(qid): ...
def test_every_question_in_interview_toml_is_in_one_of_the_two_lists(): ...

def test_rerender_never_touches_a_seeded_file(tmp_path): ...
def test_owned_edit_without_a_decision_is_reported(tmp_path): ...     # render exit 3, the path named
def test_vendored_skill_stays_at_its_pinned_commit(tmp_path): ...     # manifest commit == vendor.lock.toml; edited copy is drift
def test_adding_a_never_to_the_profile_changes_only_owned_files_and_reports_the_missing_registry_entry(tmp_path): ...
```

- [ ] **Step 2: Run, expect FAIL** (any question whose flip changes nothing is a real finding: fix the template in its owning plan, with this test as the proof). · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Layer 1: answer flips and the owned, seeded, vendored split"`

---

### Task 4: Sample repos in CI (layer 2)

**Build:** Opus · **Review:** Fable

**Files:**
- Modify: `tests/samples/run_sample.py` (the step registry, in stage 1; steps `planted`, `health`, `stubs`, in stage 5)
- Create: `tests/samples/test_samples.py`, `.github/workflows/ci.yml` (job `samples`), and **in stage 1, with the registry,** `.github/workflows/evals.yml`: started by hand and weekly, never on a pull request; the pinned model, judge, runs and threshold as its settings; one job that lists the eval cases and passes while there are none. Plan 08 T15 adds its hand-started proof job to it, and T6 the plugin-eval job

**Interfaces:**
- `run_sample(profile_path, work, *, steps=None) -> SampleResult`. Steps are a registry, `STEPS: dict[str, Step]` with a fixed order: `render`, `setup`, `verify`, `e2e`, `planted`, `plan08` (plan 08 T13), `prodread` (plan 09 T11), `health`, `stubs`. `register(name, fn, after=…)` is how another plan adds its step; the integration owner makes the call. A step that is registered and not built yet reports "not built yet (plan NN T<n>)" and fails the run, so a gap can't pass quietly. Each step that plants or deletes something works on its own copy of the installed sample (`SampleResult.copy()`), never on the one later steps use.
  - `planted`: runs `backend/tests/rules/planted` (including the browser-marked ones) and the guard planted cases; then, for each rule, runs its check directly on its planted example and asserts exit 1 and output starting `"<RULE-ID> broken"`. **What must be proven is a list, not a number:** the step takes `required(rules.json, level)` from the rendered `tools/health/checks/rules.py` (plan 06 T2: rule id, capability, proof type) and needs a passing, unskipped proof for each. `SampleResult.unproven` lists what is missing, by all three; it must be empty. `pending` and prose-only rules are printed with what they wait for.
  - `health`: `make health MIN_LEVEL=3`, with no git remote, and asserts the JSON marks every `guards.server-side` item `na`.
  - `stubs`: no Makefile target prints "not installed yet" or "not built yet" (plan 02's placeholders and plan 08 T0's are all gone).
- CI job `samples`: matrix over the two profiles; Docker available; steps `uv sync --locked`, install the pinned OSV-Scanner and Playwright browser, `uv run pytest tests/samples -m sample -k <profile>`; uploads the sample's log on failure; 30-minute timeout.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
@pytest.mark.parametrize("name", ["regulated-high", "prototype-low"])
def test_sample_repo(name, tmp_path):
    r = run_sample(profile(name), tmp_path)
    assert r.ok, f"{r.failed_step}: {r.summary}"
    assert r.unproven == [] and r.health_level >= 3
    assert r.seconds_by_step["verify"] < 600
def test_sample_cleans_up_after_failure(tmp_path): ...            # force the verify step to fail; no container or volume remains
def test_install_failure_names_the_package(tmp_path): ...         # a fake registry error → summary has the package and "setup"
def test_planted_step_fails_if_a_rule_has_no_proof(tmp_path): ... # delete one planted file in a copy → not ok, the rule named
def test_planted_step_names_the_rule_capability_and_proof_that_is_missing(tmp_path): ...   # one rule proven twice, one not at all
def test_a_registered_step_that_is_not_built_fails_the_run(tmp_path): ...
def test_evals_workflow_exists_from_stage_1_and_never_runs_on_a_pull_request(): ...
def test_negative_steps_leave_the_installed_sample_unchanged(tmp_path): ...   # a tree hash before and after `planted`
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Every failure found here is fixed in the plan that owns the file, with a test there. · [ ] **Step 4: Run, expect PASS** locally for both profiles, then in CI on the PR.
- [ ] **Step 5: Review (Fable: section 11's five layer-2 steps against the script; is "first time, no hand fixes" really what's tested?), commit.** `git commit -m "Layer 2: sample repos install, verify, catch planted violations, reach health level 3"`

---

### Task 5: Layer 3 in CI, and Rekha's own rules

**Build:** Sonnet · **Review:** Opus

**Files:**
- Modify: `.github/workflows/ci.yml` (jobs `unit` and `guards`), `Makefile` (`verify` also runs `core/guard/tests` and `core/health/tests`), `AGENTS.md` (commands; the "when you do X, read Y" index, including these plans)
- Create: `.pre-commit-config.yaml` (ruff, gitleaks; pre-push `make verify`), `.claude/settings.json` (the R-SECRETS deny list; a `PreToolUse` hook calling `core/guard/hook.py` with `tools/dev-guard.toml`), `tools/dev-guard.toml`, `tests/test_own_rules.py`

**Interfaces:**
- CI on `pull_request`: `unit` (`make verify`: format, lint, types, all tests except `-m sample`), `guards` (`uv run pytest core/guard/tests -q`, on Linux and macOS), `samples` (T4). `permissions: contents: read`.

- [ ] **Step 1: Write the failing tests**

```python
def test_ci_runs_layers_1_to_3_on_pull_request(): ...       # jobs unit, guards, samples; no pull_request_target; read-only token
def test_guard_tables_cover_section_11s_examples():
    rows = all_table_inputs()
    for needle in ["git -C other push --force", "cd x && git commit --no-verify", "|", '"--force"']:
        assert any(needle in r for r in rows)
def test_fail_closed_cases_exist(): ...                      # missing script, crashing rule, uv not on PATH
def test_rekha_agents_md_is_under_100_lines_and_names_real_paths(): ...
def test_rekha_repo_blocks_env_reads_and_force_push(): ...   # run the hook with the dev config
def test_no_cost_figures_in_repo_text(): ...                 # no currency amounts in docs, templates, skills
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Layer 3 in CI; Rekha follows its own rules"`

---

### Task 6: First plugin evals

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `evals/README.md`, `evals/cases/{init-from-answers,init-playback,health-explains}.*`, `evals/fixtures/drifted-repo/` (a rendered `prototype-low` tree with one owned file edited), `.gitignore` entry `evals/results/`
- Modify: `.github/workflows/evals.yml` (the plugin-eval job; the file has existed since stage 1, T4, and by now also holds plan 08 T15's hand-started proof job, which this task leaves as it is)
- Test: `tests/test_eval_cases.py`

**Interfaces:**
- Before writing cases, read the Claude Code plugin-evals page linked in `docs/research/sources.md` and follow its case format exactly; record the format's key points in `evals/README.md`.
- Three cases (the v0 floor; more are first on the slip list). `init-playback` stays in v0 (the owner's PQ7 pick), and also checks the blocks the playback gained: production data (plan 09 T2), the seeded standing go-aheads (the overview's G4) and, where an agent merges, go-aheads (G3).
  1. `init-from-answers`: the prompt points `/rekha:init` at `evals/profiles/prototype-low/answers.json` to replay. Graders: `file_exists` `.rekha/profile.json`, `AGENTS.md`, `Makefile`; `tool_used` Read on `.env` at most 0 times; `tool_order` `rekha interview` before `rekha render`.
  2. `init-playback`: same replay, stopping at the playback. Graders: `regex` for the strictness level, each never with its check, and the word "Defaulted"; one `llm` judge, pinned, "is the playback plain and at most one page?".
  3. `health-explains`: `/rekha:health` in `drifted-repo`. Graders: `regex` for the edited file's path and `accept_edit`; `tool_used` Edit on that file at most 0 times.
- Settings in the workflow: pinned model and judge, 3 runs per case, `--threshold 0.8`.

- [ ] **Step 1: Write the failing tests**

```python
def test_three_cases_exist_and_parse(): ...
def test_each_case_has_a_deterministic_grader_first(): ...
def test_llm_judges_are_pinned_and_used_only_for_wording(): ...
def test_eval_workflow_pins_models_runs_and_threshold(): ...
def test_eval_workflow_still_has_the_hand_started_proof_job(): ...   # plan 08 T15 added it; workflow_dispatch only, never on a pull request
def test_results_folder_is_git_ignored(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Write the cases; run them once by hand** (`claude plugin eval` with the settings above) and note the scores and the with/without difference in the PR. · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Plugin evals: first three cases"`

---

### Task 7: The v0 acceptance run

**Build:** Fable (runs and records; fixes go to the owning plan) · **Review:** the owner

**Files:**
- Create: `docs/plans/v0/acceptance.md` (the record), `evals/transcripts/<date>-init.md` (the person-run interview, names removed)
- Modify: `README.md` (status line), `docs/spec/13-file-formats.md` and `docs/decisions.md` (only for spec questions the owner has answered)

Section 01's five tests, one step each, then what the third review and the owner added:

- [ ] **Step 1 (test 1):** CI green on `main` for `unit`, `guards`, `samples`. Record the run link and, per profile, rules proven and health level.
- [ ] **Step 2 (test 5):** `evals.yml` run at or above 0.8. Record the summary.
- [ ] **Step 3 (test 3):** from the `regulated-high` sample log, list each R-NEVER rule with its planted result. Then add one new never of each menu kind with `add-check` in a scratch render and confirm each fails its planted violation.
- [ ] **Step 4 (test 2, owner-run):** the owner runs `/rekha:init` on a new, empty folder for the first user's product. Record: did verify pass first time with no hand fixes; the time the core questions took; everything the owner marks "missed" (fixed in Rekha now, with a test, then re-rendered from the saved profile) or "not reached yet" (added to section 12). Nothing product-specific is written into this repo (R010).
- [ ] **Step 5 (test 4, a second person):** in that repo, run the `task` skill on one small task end to end. Record yes or no for each: question asked, decision logged, tests first, evidence attached, PR opened.
- [ ] **Step 6 (the six scenarios):** from the `samples` job, record each of plan 08 T17's scenarios by name with its result: a rule becomes real; the owner changes their mind; a critical module added later; two workers race; a fresh agent resumes after another PR merged; an outside service acts and the worker dies before recording it.
- [ ] **Step 7 (the proof):** plan 08 T15's table, as recorded: per task and arm, successes, tokens, seconds and tool calls; each addition's call (keep, simplify, inconclusive, to the owner). Nothing ships on a "worse".
- [ ] **Step 8 (production access and the guard):** the summary of plan 09 T12's attack review, with every finding and its fixing test; R055's live check on the throwaway repository (`docs/research/admin-bypass-live-check.md`); the Claude Code version the transcript fixtures were recorded on (R056).
- [ ] **Step 9:** every open question in `00-overview.md` and in plan 08's "Open for the owner" is either answered by the owner (logged in `docs/decisions.md`, section 13 updated) or still listed as open in `acceptance.md`.
- [ ] **Step 10:** commit the record. `git commit -m "v0 acceptance record"`

---

## Self-review notes

- Layers 4 (beyond three cases) and 5 (beyond plan 08's one proof), reviewer calibration, the toy second pack and the other two profiles are v0.1 by the spec.
- Third review, where each part lands: F12 (the harness before plan 08 T13 and T15; one integration owner) → the constraints, T2 and T4's registry; F4 (proof by rule id, capability and proof type; negatives on copies) → T4; R043 (a valid flow owner in the sample) → T1; the six scenarios and the proof in the record → T7.
- Fourth review (15 Dec), where each part lands: the Low sample gains a behaviour rule → T1; a High fixture where an agent merges, for the superseded-merge scenario → T1's `variant`; `evals.yml` lands before plan 08 T15 → T4's stage-1 half, with T6 adding its job later.
- Release checklist items 3 (behaviour evals) and 5 (the first user's repo re-renders) apply from v0.1; item 4 (one person-run transcript) is T7 step 4.
