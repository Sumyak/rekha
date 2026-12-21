# Rekha core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The `rekha` Python package and CLI: a validated profile, the interview as data with answer replay, rule resolution, the manifest, and a deterministic render engine, plus the two stack-neutral rendered pieces (`make decision`, `docs/rules.md`).

**Architecture:** One Python package (`core/rekha/`, import name `rekha`) with no stack or agent knowledge. Packs and adapters are folders described by `pack.toml` and `files.toml`; the engine walks core → pack → adapter and writes files through a manifest. Tests use a tiny fixture pack, so this plan is complete before the real pack exists.

**Tech Stack:** Python 3.13, uv, Jinja2 (sandboxed, `StrictUndefined`), `jsonschema`, `tomllib`, pytest, ruff, pyright.

**Spec:** `docs/spec/02-commands.md`, `03-interview.md`, `05-enforcement.md` (rule table, never menu), `06-extension.md`, `11-testing-rekha.md` (layer 1), `13-file-formats.md`; `docs/plans/v0/00-overview.md` (interfaces, SQ1–SQ7, SQ10, SQ19).

## Global Constraints

- Python 3.13 via uv; templates Jinja2; "no `jq`, no shell logic beyond thin shims".
- "It's a plain script, the same every time, with no model involved": no network, clock or randomness in `render`; output depends only on the profile and the plugin's files.
- Every file carries `schema_version` (1 in v0).
- Plugin name `rekha`, license MIT; adapters never live in an `agents/` folder.
- Interview limits: 1–4 questions per round, 2–4 options each, header at most 12 characters, recommended option first.
- v0 asks 12 core questions (A1, A2, A3, S1, B1, B2, B3, B4, C2, E3, E4, H1) plus F1 and F2; every detailed question is defaulted and listed as Defaulted.
- Profile limits default to `question_budget` 3, `owner_wait_days` 7, `ci_rounds` 2.
- Decision ids come from the script, never typed.
- R010 and R006: neutral examples only; no cost figures.
- Branch `v0-01-core`; never commit to `main`.

## Review Focus

1. **Owner text that looks like code.** An answer containing `{{ 7*7 }}`, quotes, backticks, newlines or `#` is written out word for word and never evaluated or allowed to break TOML, JSON or Markdown. → T6 `test_owner_text_is_data`.
2. **An interrupted interview.** A draft cut off mid-write (empty or invalid JSON) gives a clear message and the last good draft, not a traceback. → T4 `test_draft_write_is_atomic`, `test_corrupt_draft_message`.
3. **Names that aren't identifiers.** A role or module called `Shop owner`, `class`, `core` or `données` is refused with the fix (a slug to use), before anything is rendered. → T2 `test_role_and_module_names`.
4. **A profile from another Rekha.** `schema_version` 2, or a missing one, stops with "this profile needs a newer Rekha", not a half render. → T2 `test_unknown_schema_version`.
5. **A template that escapes the folder.** A `dest` of `../x`, an absolute path or a symlinked parent is refused. → T6 `test_dest_stays_inside_out_dir`.

---

## File structure

```
pyproject.toml · Makefile · .gitignore
bin/rekha
.claude-plugin/plugin.json · marketplace.json
core/rekha/{__init__,__main__,cli,profile,pack,rules,derive,interview,manifest,context,render,preflight}.py
core/{profile.schema.json,interview.toml,rules.toml,capabilities.toml,levels.toml,files.toml}
core/templates/tools/decision.py · core/templates/docs/rules.md.j2 · core/templates/docs/decisions/README.md
tests/core/test_*.py · tests/fixtures/pack-mini/ · tests/fixtures/profiles/{min-low,full-high}.json
```

---

### Task 1: Project skeleton, plugin manifest, CLI shim

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `pyproject.toml`, `Makefile`, `.gitignore`, `bin/rekha`, `core/rekha/__init__.py`, `core/rekha/__main__.py`, `core/rekha/cli.py`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`
- Test: `tests/core/test_cli.py`, `tests/core/test_plugin_manifest.py`

**Interfaces:**
- Produces: `rekha.__version__ = "0.1.0"`; `rekha.cli.main(argv: list[str] | None = None) -> int`; `bin/rekha` (POSIX sh, runs `uv run --quiet --project <plugin root> python -m rekha "$@"`, plugin root from `CLAUDE_PLUGIN_ROOT` or the script's parent); Rekha's own `make setup|fix|lint|typecheck|test|verify`. (Since changed: the shim no longer reads `CLAUDE_PLUGIN_ROOT`, and starts Python isolated; see section 02's addition of 2026-12-21, R100.)

- [ ] **Step 1: Write the failing tests**

```python
def test_version(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == "rekha 0.1.0"

def test_unknown_command_is_usage_error():
    assert main(["nope"]) == 2

def test_shim_says_how_to_install_uv(tmp_path):
    r = subprocess.run(["/bin/sh", "bin/rekha", "--version"], env={"PATH": str(tmp_path)}, capture_output=True, text=True)
    assert r.returncode != 0 and "uv" in r.stderr and "https://docs.astral.sh/uv/" in r.stderr

def test_plugin_manifest():
    m = json.loads(Path(".claude-plugin/plugin.json").read_text())
    assert (m["name"], m["license"], m["version"]) == ("rekha", "MIT", rekha.__version__)
    assert not Path("agents").exists()          # adapters/, never agents/ (section 02)
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest tests/core -q` → `ModuleNotFoundError: rekha`.
- [ ] **Step 3: Implement.** `pyproject.toml`: `requires-python = ">=3.13"`, runtime deps `jinja2`, `jsonschema` only; dev deps `pytest`, `ruff`, `pyright`; package dir `core/rekha`. `Makefile verify` = ruff format check, ruff, pyright, pytest. `cli.main` uses `argparse` with subcommands `interview`, `render`, `check` (bodies arrive in T4 and T7).
- [ ] **Step 4: Run, expect PASS.** `make verify`.
- [ ] **Step 5: Review (Opus), fix findings with tests, commit.** `git commit -m "Core: package skeleton, plugin manifest, bin/rekha shim"`

---

### Task 2: Profile schema and validation

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/profile.schema.json`, `core/rekha/profile.py`, `tests/fixtures/profiles/min-low.json`, `tests/fixtures/profiles/full-high.json`
- Test: `tests/core/test_profile.py`

**Interfaces:**
- Produces: `Profile` (frozen dataclass: `schema_version, rekha_version, pack, adapters, answers, sources, strictness, nevers, modules, versions, limits, created, identities`); `Never(id, text, capability, params, reason)`; `Problem(path: str, message: str, fix: str)`; `load_profile(path) -> Profile` (raises `ProfileError(problems)`); `validate_profile(data, *, draft=False) -> list[Problem]`.
- Answer values the schema pins: `S1` ∈ `pilot|prototype|production`; `B1` ∈ `low|medium|high` and equal to `strictness`; `B2` ⊆ `personal|health-children|payments` (`[]` = none); `C2` ∈ `person|agent|agent-low-risk`; `B4`, `E3`, `E4`, `E7` booleans; `A2`, `H1` lists of slugs; `B5` list of `"<module>.<Model>"`; `F2` ∈ `both|phone|desktop`; `F3` ∈ `aa|basic`.
- Never capabilities allowed (section 05 menu): `banned-api`, `boundary`, `immutable-record`, `immutable-path`, `generated-path`, `scoped-data`, `pii-guard`, `ask-gate`, `rule-test`, or `prose-only` with a non-empty `reason`.

- [ ] **Step 1: Write the failing tests**

```python
def test_section_13_example_is_valid():            # full-high.json = section 13's example + modules, created
    assert validate_profile(load("full-high.json")) == []

def test_strictness_must_equal_b1():
    assert any(p.path == "strictness" for p in validate_profile(load("full-high.json") | {"strictness": "low"}))

def test_unknown_schema_version():
    [p] = validate_profile(load("min-low.json") | {"schema_version": 2})
    assert "newer Rekha" in p.message

@pytest.mark.parametrize("name", ["Shop owner", "class", "données", "1st"])
def test_role_and_module_names(name):              # A2, H1 and modules.layers: ^[a-z][a-z0-9_]*$, not a Python keyword
    assert validate_profile(with_role(name))[0].fix.startswith("Use a short name like")

def test_reserved_module_names():                   # core, accounts, ai belong to the pack
    assert validate_profile(with_layers([["core"], ["core"]]))

def test_never_ids_and_capabilities():
    # ids R-NEVER-1..n without gaps or repeats; capability from the menu; prose-only needs a reason
    ...
def test_critical_modules_are_in_the_layer_map(): ...
def test_detailed_answer_not_built_in_v0():         # SQ6: e.g. E2 = ["google"] or E6 = more
    [p] = validate_profile(with_answer("E6", ["en", "hi"]))
    assert "not supported in v0" in p.message
def test_draft_allows_missing_answers(): assert validate_profile({"schema_version": 1, "answers": {"A1": "x"}}, draft=True) == []
def test_limits_default(): assert load_profile(fixture("min-low.json")).limits == {"question_budget": 3, "owner_wait_days": 7, "ci_rounds": 2, "doc_fresh_days": 90}
def test_unknown_keys_are_rejected(): ...
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest tests/core/test_profile.py -q`
- [ ] **Step 3: Implement.** JSON Schema covers shapes and enums (`additionalProperties: false`); `validate_profile` adds the cross-field rules above. Every `Problem.fix` is one sentence saying what to change.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Opus), commit.** `git commit -m "Core: profile schema and validation"`

---

### Task 3: Rules, capabilities and derived values

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/capabilities.toml`, `core/rules.toml`, `core/levels.toml`, `core/rekha/rules.py`, `core/rekha/derive.py`, `core/rekha/pack.py`, `tests/fixtures/pack-mini/pack.toml`
- Test: `tests/core/test_rules.py`, `tests/core/test_derive.py`

**Interfaces:**
- Consumes: `Profile` (T2).
- Produces: `Pack(name, root, detect, requires, flags, commands, capabilities, versions)`; `load_pack(rekha_root, name) -> Pack`; `CheckSpec(capability, params)`; `RuleInstance` (overview); `resolve_rules(profile, pack) -> list[RuleInstance]`; `Derived(ask_first: list[str], dep: DepPolicy, prod_access, qa_agent, reviewers: list[str])`; `derive(profile) -> Derived`.
- Data: `capabilities.toml` lists the 30 ids of section 06, each with `never_menu = true|false` and its params; `rules.toml` holds the 35 default rules of section 05's table (id, text, level `L|M|H`, `when`, `checks`, `moments`), copied from the table; `levels.toml` holds section 03's "Derived from B1" table.

- [ ] **Step 1: Write the failing tests**

```python
def test_capability_ids_match_section_06():
    assert len(caps) == 30 and {"boundary", "banned-api", "rule-test", "ui-states"} <= set(caps)

def test_rules_toml_has_the_35_default_rules():
    assert len(default_rules) == 35 and all(c in caps for r in default_rules for c in r.capabilities)

def test_low_profile_rules():
    ids = rule_ids("min-low.json")
    assert {"R-SECRETS", "R-GIT", "R-TESTS", "R-DONE", "R-DEPS", "R-RULES", "R-MAP"} <= ids
    assert not {"R-LAYERS", "R-CLOCK", "R-ENV", "R-GUARDS", "R-ASK", "R-TOKENS", "R-STATES"} & ids   # M and up

def test_answer_rules_apply_at_every_level():        # "Rules that follow an answer, not a level"
    assert "R-TENANT" in rule_ids("min-low.json", E3=True) and "R-AI" in rule_ids("min-low.json", B4=True)
    assert "R-PII" not in rule_ids("min-low.json", B2=[])

def test_r_merge_only_when_a_person_merges(): ...     # C2 = person
def test_r_pure_only_with_critical_modules(): ...     # H1 non-empty, at Low too
def test_r_stage_only_at_pilot(): ...
def test_nevers_become_rule_instances():
    r = by_id("full-high.json")["R-NEVER-1"]
    assert (r.slug, r.source, r.checks[0].capability) == ("r_never_1", "never", "banned-api")
def test_prose_only_never_has_no_check(): assert r.state == "prose-only" and r.checks == ()
def test_pack_without_a_capability_is_an_error():     # pack-mini lacks `a11y`
    with pytest.raises(PackError, match="pack-mini has no check for a11y \\(R-A11Y\\)"): ...
def test_flags_drop_rules(): ...                       # has_ui = false drops R-NAV…R-STATES (section 06)

@pytest.mark.parametrize("level,days,gate,audit", [("low", 1, "warn", "weekly"), ("medium", 3, "block", "pr"), ("high", 7, "ask", "pr+nightly")])
def test_dependency_policy(level, days, gate, audit): ...
def test_ask_first_list_grows_by_level(): ...          # section 03's row, word for word
def test_qa_agent_and_prod_access(): ...               # off/opt-in/on; read-only/read-only/none
def test_reviewers_by_level():                         # section 09's table
    assert derive(low_with_h1).reviewers == ["spec-reviewer", "safety-reviewer"]
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** `when` is a small expression over answers and flags, evaluated with the same sandboxed Jinja expression compiler T6 uses. Pack flags `has_jobs` and `has_ai` come from E4 and B4.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: every row of sections 03, 05, 06 and 09 against the TOML), commit.** `git commit -m "Core: rule, capability and level data; rule resolution"`

---

### Task 4: The interview as data, and answer replay

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/interview.toml`, `core/rekha/interview.py`
- Modify: `core/rekha/cli.py` (the `interview` subcommands)
- Test: `tests/core/test_interview.py`, `tests/fixtures/answers/{low,high}.json`

**Interfaces:**
- Consumes: `validate_profile`, `load_pack`, `derive`.
- Produces: `Question(id, header, text, options, recommend, recommend_if, depends_on, tier, core_if, derives, open)`; `load_questions() -> list[Question]`; `next_questions(draft: dict, pack: Pack) -> list[Question]`; `record_answer(draft_path: Path, qid: str, value, *, source: str = "owner") -> None`; `playback(draft: dict, pack: Pack) -> dict` (keys `product`, `stage`, `strictness`, `rules`, `decides`, `merges`, `ask_first`, `stack`, `derived`, `defaulted`); `confirm(draft_path, profile_path, pack) -> Profile`; `replay(answers_path, out_dir, pack) -> Profile`.
- CLI: `rekha interview next` (JSON for the question tool), `answer <id> <json-value>`, `playback`, `confirm`, and `--answers FILE --out DIR`. All read and write `.rekha/profile.draft.json` in the working folder.
- `interview.toml` holds 27 questions: the 12 core, F1 and F2 (`tier = "detailed"`, `core_if = "has_ui"`), and 13 detailed. `depends_on`: B3 ← A1, B1, B2; H1 ← B3; all others `[]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_every_question_fits_the_question_tool():
    for q in qs:
        assert len(q.header) <= 12
        assert q.open or 2 <= len(q.options) <= 4
        assert q.open or q.options[0] == recommended(q, {})        # recommended first

def test_core_ids():
    assert [q.id for q in qs if q.tier == "core"] == ["A1","A2","A3","S1","B1","B2","B3","B4","C2","E3","E4","H1"]

def test_rounds_of_at_most_four_and_only_unlocked():
    first = next_questions({}, pack)
    assert len(first) <= 4 and "H1" not in ids(first) and "B3" not in ids(first)

def test_f1_f2_are_asked_when_the_pack_has_a_ui(): ...
def test_c2_recommends_a_person_at_high(): ...                       # recommend_if
def test_detailed_questions_are_defaulted_and_listed():
    p = replay(answers("high.json"), tmp, pack)
    assert p.sources["E8"] == "default" and "E8" in playback_of(p)["defaulted"]
def test_skip_takes_recommendations_but_not_for_open_questions(): ... # SQ5: A1–A3 required
def test_each_answer_is_saved_at_once(tmp_path):
    record_answer(draft, "A1", "An ordering tool for small shops")
    assert json.loads(draft.read_text())["sources"]["A1"] == "owner"
def test_draft_write_is_atomic(): ...                                 # temp file + rename; a crash leaves the old draft
def test_corrupt_draft_message(): ...                                 # exit 1, "can't read the draft … start again or restore"
def test_replay_equals_step_by_step(): ...
def test_confirm_refuses_missing_core_answers_and_sets_versions_and_created(): ...   # SQ2; `created` from --date or today
def test_answer_rejects_an_option_not_offered(): ...
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** `confirm` copies `pack.versions` into `versions`, sets `strictness` from B1 and `rekha_version`; `created` comes from `--date` (the tests and sample profiles pass it) or today's date.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Opus: section 03's tables row by row), commit.** `git commit -m "Core: interview data, engine and answer replay"`

---

### Task 5: The manifest

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/rekha/manifest.py`
- Test: `tests/core/test_manifest.py`

**Interfaces:**
- Produces: `Entry(kind, sha256, mode, source=None, commit=None, license=None, decision=None)`; `Manifest.load(root) -> Manifest`, `.save(root)`, `.record(rel_path, kind, data: bytes, mode, **meta)`, `.drift(root) -> list[Drift]` where `Drift(path, kind, state)` and `state` ∈ `changed|missing`; `sha256_bytes(data) -> str`. File: `.rekha/manifest.json`, keys sorted, two-space indent, trailing newline.

- [ ] **Step 1: Write the failing tests**

```python
def test_round_trip_is_stable(): ...                  # load → save gives the same bytes
def test_three_kinds_only():
    with pytest.raises(ValueError): m.record("x", "borrowed", b"", "644")
def test_vendored_needs_source_commit_license(): ...
def test_drift_reports_changed_and_missing_owned_files(): ...
def test_seeded_edits_are_not_drift(): assert m.drift(root) == []       # after editing AGENTS.md
def test_mode_change_is_drift(): ...                                      # a hook losing its executable bit
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Paths are POSIX, relative, stored sorted.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Core: manifest with owned, seeded and vendored files"`

---

### Task 6: The render engine

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/rekha/context.py`, `core/rekha/render.py`, `core/files.toml`, `tests/fixtures/pack-mini/{files.toml,templates/,checks/,planted/}`
- Test: `tests/core/test_render.py`

**Interfaces:**
- Consumes: `load_profile`, `load_pack`, `resolve_rules`, `derive`, `Manifest`.
- Produces: `build_context(profile, pack) -> dict` (keys: overview); `render(profile_path, out_dir, *, overwrite_owned=False) -> RenderResult(written, kept_seeded, removed, drift, notes)`; raises `RenderError`. `notes` lists rules that an already-seeded `docs/rules.md` lacks, each with the entry text to add (a seeded file is never rewritten). Jinja filters `tojson`, `toml_str`, `md_escape`, `slug`.
- `files.toml` and the capability keys `dest` and `planted_dest`: overview. Per capability with instances, `template` is rendered once with `instances`; `planted` once per rule with `rule`.

- [ ] **Step 1: Write the failing tests**

```python
def test_render_is_deterministic(tmp_path):
    assert tree_hash(render_to(tmp_path/"a")) == tree_hash(render_to(tmp_path/"b"))

def test_when_false_skips_a_file(): ...
def test_copy_is_byte_for_byte_and_j2_is_rendered(): ...
def test_capability_template_once_and_planted_per_rule():
    assert (out/"tools/checks/banned_api.toml").exists()
    assert (out/"backend/tests/rules/planted/r_never_1.py").exists()

def test_seeded_file_is_never_touched_again():
    (out/"AGENTS.md").write_text("ours"); render(profile, out)
    assert (out/"AGENTS.md").read_text() == "ours"
def test_deleted_seeded_file_is_not_recreated(): ...
def test_rerender_notes_rules_missing_from_seeded_rules_md(): ...    # new never → notes has its entry text; rules.md untouched
def test_edited_owned_file_stops_the_render():
    (out/"Makefile").write_text("x")
    with pytest.raises(OwnedDrift) as e: render(profile, out)
    assert e.value.paths == ["Makefile"]              # CLI exit 3; --overwrite-owned regenerates
def test_owned_file_no_longer_produced_is_removed_and_reported(): ...   # SQ10
def test_vendored_tree_is_copied_with_source_commit_license(): ...
def test_same_dest_from_two_layers_is_an_error(): ...
def test_undefined_template_variable_is_an_error_naming_the_template(): ...
def test_dest_stays_inside_out_dir(): ...             # "../x", "/etc/x", symlinked parent
def test_owner_text_is_data():
    p = with_answer("A1", 'Shops "R" us {{ 7*7 }}\n# not a heading `x`')
    out = render_to(tmp, p)
    assert "{{ 7*7 }}" in (out/"docs/product.md").read_text() and "49" not in all_text(out)
    tomllib.loads((out/"tools/checks/banned_api.toml").read_text())          # still parses
def test_modes_are_applied_and_recorded(): ...        # mode "755" → executable, manifest.mode
def test_files_end_with_one_newline_and_use_lf(): ...
def test_manifest_lists_every_written_file_and_nothing_else(): ...
```

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** `jinja2.sandbox.SandboxedEnvironment(undefined=StrictUndefined, keep_trailing_newline=True, autoescape=False)`; owner text reaches templates only as values, and templates are loaded only from the plugin's folders. Layers are processed core → pack → each adapter, files in sorted `dest` order; everything is rendered to memory first and written only if no error and no drift.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: determinism, path safety, the owned/seeded/vendored rules of 02 and 13), commit.** `git commit -m "Core: render engine"`

---

### Task 7: `rekha render` and `rekha check`

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/rekha/preflight.py`
- Modify: `core/rekha/cli.py`
- Test: `tests/core/test_cli_render.py`, `tests/core/test_preflight.py`

**Interfaces:**
- Consumes: `render`, `validate_profile`, `load_pack`.
- Produces: `preflight(folder: Path, pack: Pack, *, which=shutil.which, run=subprocess.run) -> PreflightReport(state, missing, gh_logged_in)`; `state` ∈ `empty|new-git|has-profile|has-draft|not-empty`; `missing` is a list of `(tool, install_command)`. CLI: `rekha render --profile FILE [--out DIR] [--overwrite-owned]`; `rekha check preflight [DIR] [--json]`; `rekha check profile FILE`.

- [ ] **Step 1: Write the failing tests**

```python
def test_render_cli_exit_codes(): ...      # 0 ok; 1 invalid profile, each Problem printed as "path: message Fix: …"; 3 drift
@pytest.mark.parametrize("setup,state", [(empty, "empty"), (git_init, "new-git"), (with_profile, "has-profile"), (with_draft, "has-draft"), (with_files, "not-empty")])
def test_preflight_folder_states(setup, state): ...
def test_has_profile_points_to_health(capsys): assert "/rekha:health" in out
def test_missing_tools_listed_with_install_command():
    r = preflight(tmp, pack, which=lambda t: None)
    assert [t for t, _ in r.missing] == ["git", "uv", "node", "pnpm", "docker", "gh"]
def test_gh_not_logged_in_is_reported(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Core: render and check commands"`

---

### Task 8: `make decision` and the rule registry

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/templates/tools/decision.py` (copied, stdlib only), `core/templates/docs/rules.md.j2`, `core/templates/docs/decisions/README.md`
- Modify: `core/files.toml`
- Test: `tests/core/test_decision.py`, `tests/core/test_rules_md.py`

**Interfaces:**
- Produces (in the rendered repo): `python tools/decision.py new <short-name> [--title T]` prints the new path; `python tools/decision.py check` exits 1 listing duplicate ids; functions `next_id(decisions_dir: Path, also: Iterable[str] = ()) -> int`, `new_decision(root: Path, name: str, title: str | None, today: date) -> Path`. Plan 02's Makefile maps `make decision NAME=…` to it. `docs/rules.md` (seeded): one entry per rule in section 13's shape, heading `### <ID>: <text>`, bullets `Capability`, `Check`, `Planted violation`, `Why`; prose-only rules carry `Capability: prose only (<reason>)`; pending rules carry `Planted violation: pending (<what's missing>)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_first_id_is_0001_and_file_matches_section_13(tmp_path):
    p = new_decision(tmp_path, "payments-stay-inside", None, date(2026, 12, 20))
    assert p.name == "0001-payments-stay-inside.md"
    assert p.read_text().splitlines()[:4] == ["# 0001 · Payments stay inside", "- Date: 2026-12-20", "- The owner's words: ", "- What changed: "]
def test_next_id_skips_gaps_upward(): assert next_id(dir_with("0001-a.md", "0007-b.md")) == 8
def test_ids_on_origin_main_count_too(): assert next_id(d, also=["0009-x.md"]) == 10      # SQ19
def test_name_must_be_a_slug(): ...                 # ^[a-z0-9][a-z0-9-]*$, else exit 2 with the fix
def test_check_fails_on_duplicate_ids(): ...
def test_existing_file_is_never_overwritten(): ...

def test_rules_md_entry_matches_section_13():
    text = rendered("docs/rules.md")
    assert "### R-NEVER-1: Never call the payment provider outside payments" in text
    assert "- Planted violation: backend/tests/rules/planted/r_never_1.py" in text
def test_every_resolved_rule_has_one_entry(): ...
def test_prose_only_and_pending_entries(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** `decision.py` reads `git ls-tree --name-only origin/main docs/decisions/` when that ref exists, and works without git.
- [ ] **Step 4: Run, expect PASS.** `make verify`
- [ ] **Step 5: Review, commit.** `git commit -m "Core: make decision and the rule registry"`

---

## Self-review notes

- Spec coverage: 02 (interview/render split, `bin/rekha`, kept files), 03 (questions, levels, derived), 05 (rule table, never menu), 06 (core contents, pack contract), 13 (all formats). `core/health/` and `core/guard/` are plans 06 and 04.
- Not here on purpose: real templates (02), checks (03), golden profiles (07).
