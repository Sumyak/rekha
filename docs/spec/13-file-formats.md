# 13 · File formats

The contracts between Rekha's parts: the interview writes these files, the render reads them, packs and adapters fill them in. One short example each. Rekha's own files carry a `schema_version`, so `upgrade` can migrate old ones.

**Files in Rekha**

## `core/interview.toml`: the questions

```toml
[[question]]
id = "E3"
header = "Orgs"                  # at most 12 characters
text = "Do several organisations share one app (customers' companies, or your own branches), each seeing only its own data?"
options = ["No", "Yes"]          # recommended first
recommend = "No"                 # or recommend_if = [{ when = { … }, recommend = …, why = … }]
depends_on = []                  # asked only after these are answered
tier = "core"                    # core | more | detailed
derives = { rules = ["R-TENANT"] }
```

The file's head explains every key.

## `core/stakes.toml`: what is at stake, and what that adds

`[[stake]]` entries, each with `id`, `when` (an expression over the answers and the pack's flags) and `says` (the words for the owner). `[always]` holds what every repo gets: `ask_first`, the ask-first list, and `dep`, the settings for new packages. `[at_stake]` holds what is added when the list isn't empty: `adds` in words, and its own `dep`.

## `packs/<stack>/pack.toml`: what a stack provides

```toml
schema_version = 1
name = "django-react"
detect = ["backend/manage.py", "frontend/package.json"]
requires = ["uv", "node", "docker", "gh"]
flags = { has_ui = true, has_db = true, has_api_contract = true }
parts = ["react"]                # pieces shared with other packs (parts/react/part.toml, the same tables)

[layout]                         # where things are; written into the repo as tools/stack.toml
modules = "backend/modules"
rule_tests = "backend/tests/rules"
migrations = ["backend/**/migrations/**/*.py"]

[layout.run]                     # the stack's own commands, each a list
migrate = ["uv", "run", "python", "backend/manage.py", "migrate", "--noinput"]

[layout.sides.backend]           # one for each half of the app, with its language
folder = "backend"
language = "python"

[commands]                       # each make target → the stack's command
verify-fast = "tools/verify.py --fast"

[images]                         # each container image, by tag and digest
postgres = "postgres:<tag>@sha256:<digest>"

[versions]                       # exact pins, copied into the profile
django = "5.2.20"

[capabilities.banned-api]        # capability → template and planted violation
template = "checks/banned_api.toml.j2"
planted = "planted/rule.py.j2"
prove = "templates/tools/checks/banned_api.py"   # optional: the check the interview tries a never on (R080)
check = "tools/checks/run.py banned-api: …"      # the words docs/rules.md shows
```

`core/rekha/layout.py` says what each key of `[layout]` means, and refuses one it doesn't know. A template or a check may be the pack's own, core's (`core:checks/dep_lock.toml.j2`) or a part's (`react:…`).

It may hold `[readiness]` (R100): `stacks` (a list of names) and `[[readiness.check]]` entries, each with exactly `id`, `level` (1 to 3), `what`, `where`, `fix` and `any_of` (a non-empty list of `{ file = "<pattern>", contains = "<text>" }`, `contains` optional). Anything else is refused when the pack loads. Section 10 says what they do.

## `files.toml`: which files are written

`[[file]]` and `[[tree]]` entries, in the core and in each pack and adapter: `src`, `dest`, `kind`, `mode`, and on a seeded file `role`, which is `instruction` or `product`.

**Files in a repo Rekha writes**

## `.rekha/profile.json`: the interview's answers

```json
{
  "schema_version": 1,
  "rekha_version": "0.1.0",
  "pack": "django-react",
  "adapters": ["claude", "codex", "cursor", "gemini"],
  "answers": {
    "A0": "Corner Shop Orders",
    "A1": "An ordering tool for small shops: owners take orders, staff pack them.",
    "A2": ["owner", "staff", "customer"],
    "B2": ["personal"], "B4": true, "C2": "person", "E3": true, "E4": true,
    "H1": ["orders", "payments"]
  },
  "sources": { "A0": "owner", "A1": "owner", "E7": "default" },
  "nevers": [
    { "id": "R-NEVER-1", "text": "Never call the payment provider outside payments",
      "capability": "banned-api",
      "params": { "pattern": "stripe", "allowed": ["backend/modules/payments/**"] } }
  ],
  "modules": { "layers": [["orders"], ["payments"]], "first": "orders", "first_feature": "place_order" },
  "versions": { "python": "3.13", "django": "5.2.20", "node": "24" },
  "limits": { "doc_fresh_days": 90 }
}
```

- **`sources`** marks each answer as the owner's or a default, for the playback's **Defaulted** list. What is at stake isn't stored: it follows from the answers.
- **`answers.A0`,** the product's name (R027): one line, 1 to 60 characters, with at least one visible character and no line break, control character or text-direction code. It is required and has no default. `rekha interview` always takes it as text (`2048` saves the name "2048"). Packs escape it for the place it lands in.
- **`activated`:** a list of `{"rule", "target", "decision"}`, written by `make rule-activate`. A target is what the rule waited for: a module for `rule-test`, a `module.Model` for `immutable-record`, each model for `scoped-data`.
- **`identities`:** `repository`, and `github_checks` (R086): `false` when GitHub's automatic checks don't run on this repository (section 05). Absent means they do. `rekha identities` writes them.

`.rekha/profile.draft.json` has the same shape, partly filled.

## `.rekha/setup.json`: an app that existed, and its owner's answers

Only in an app that `/rekha:adopt` set up, in place of the profile. Its schema is `core/adopt/setup.schema.json`, with an example in `skills/adopt/SKILL.md`. It holds facts (main branch, commands that were seen to work, migrations, tests, env files git holds, other agents' programs; and where the app has them, its own Django operations that leave stored data alone, `operations`, and its own place for decisions, `decisions`: where, and the word it uses for who decides) and answers (who merges, ask or decide, sensitive data, stage, ask first, whether agents may read the live system (`live`), the nevers with their checks). `.rekha/checks.json` and the other files are made from it, never edited.

## `core/change.toml`: the work a changed answer leaves

`[[work]]` rows for `rekha change` (section 02): `question`, `when` (an expression over `before`, `after`, and for a list `added` and `gone`) and `says`, the work in words, where `{added}` and `{gone}` are filled in. What the command sees by itself, such as a line to change by hand or a table left behind, has no row.

## `core/upgrades/<version>.toml`: what a version changes for a person

`[[change]]` rows for `rekha upgrade` (section 02): `says`, one line in words the owner knows; `when`, left out or an expression over `answers`; `work`, left out or what has to be done that no check would ask for. Files and rules that change have no row, since the command finds them. An upgrade shows the rows of every version it passes.

## `.rekha/manifest.json`: every file Rekha wrote

```json
{
  "schema_version": 1,
  "files": {
    ".agents/skills": { "kind": "owned", "mode": "link", "sha256": "…" },
    "Makefile":  { "kind": "owned",  "mode": "644", "sha256": "…" },
    "AGENTS.md": { "kind": "seeded", "mode": "644", "sha256": "…" },
    ".claude/skills/impeccable/SKILL.md":
      { "kind": "vendored", "source": "github.com/pbakaus/impeccable", "commit": "…", "license": "Apache-2.0", "…": "…" }
  },
  "profile_sha256": "…",
  "rekha_version": "0.2.0"
}
```

**Owned:** Rekha regenerates it; a team edit needs a decision. **Seeded:** the team's after `init`: a render never touches one, and `rekha change` and `rekha upgrade` only lines still as Rekha wrote them; its hash is of what Rekha wrote last. **Vendored:** an outside skill at a pinned commit (section 09). **Mode `link`** is a symbolic link, and its hash is of where it points; a plain file with that text, which git writes where links are off, counts as the same. `profile_sha256` is the profile's hash without the nevers, the activated rows and the module seed; `render-fresh` compares it. `rekha_version` is the Rekha that wrote the files; a manifest without it is from 0.1.0.

## `.rekha/tools.pyz`: Rekha's tools

One archive with the scripts behind `make`, owned and locked by its hash in the manifest. `make` unpacks it into `tools/`, which git ignores except for the settings (section 02).

## `.rekha/as-written.zip`: the team's files as Rekha wrote them

One archive, uncompressed, the same bytes on every computer: each seeded file by its path, and under each owned file marked `edited`, Rekha's version. The manifest doesn't list it, and its hashes prove what is in it. Lost or damaged, git's history stands in for it (section 02).

## `.claude/guard/guard.json`: what the guard needs to know

`owner_merges` (C2 is "I approve every change": merging is the owner's) and `owner_commands` (the start of each command that is the owner's own: `make merge` when they merge, and each command named in a never). In an app that existed also `live_reads`: agents may look something up in the live database, one readable query at a time.

## `architecture/layers.toml`: the layer map

```toml
schema_version = 1
layers = [["reports"], ["orders"], ["payments"], ["accounts"], ["core"]]   # top to bottom
critical = ["orders", "payments"]                                         # from H1
public_api = "api.py"

[renamed]                                                                 # optional: old name = new name
billing = "payments"
```

Both import-linter and eslint-plugin-boundaries are generated from this, and a test checks they match it. `[renamed]` lets a decision that names a module's old name still check.

## `docs/facts.md`: the page an agent reads first

Headings, in this order, each a stable anchor: Decides; Ask first, and wait for a yes; The owner does these, never an agent; At stake; Never. At most 40 lines and 4,000 characters.

## `docs/rules.md`: the rule registry

One entry per rule, read by `health`, the reviewer and the R-RULES check:

```markdown
<a name="r-never-1"></a>
### R-NEVER-1: Never call the payment provider outside payments
- Capability: banned-api (pattern `stripe`; allowed `backend/modules/payments/**`)
- Check: tools/checks/run.py banned-api
- Planted violation: backend/tests/rules/planted/r_never_1.py
- Why: the owner, decision 0003
```

A behaviour rule has up to three more lines: `- Entry points:` (the ways in it is tested through, `none yet`, or `none apply yet (checked: …)`), `- Not applicable:` (ways in it doesn't apply to, each with a reason) and `- Boundary: none (<reason>)` when it has no boundary case.

`tools/checks/rules.json` is the same as data, rebuilt by `make rules`: `id`, `slug`, `text`, `source` (`default`, or `never` for the owner's), `state` (`active`, `pending` or `prose-only`), `capabilities`, `waiting` (the targets still unwritten), `fingerprint` (a never's, from its text, capability and parameters) and `warn`.

## `docs/decisions/NNNN-short-name.md`: one decision

```markdown
# 0003 · Payment calls stay inside the payments module
- Date: 2026-12-20
- Modules: payments
- Rules: R-NEVER-1
- The owner's words: "only payments should ever talk to stripe"
- What changed: R-NEVER-1 added; docs/spec/payments.md Addition (0003)
```

- **Required:** `Date`, `Modules` (names from `architecture/layers.toml`, or `repo` alone), `The owner's words` and `What changed`. **Optional:** `Features` (`<module>/<feature>`), `Rules`, `Supersedes` (older ids).
- The id comes from `make decision`, which takes the next free number. A decision is never edited once merged, and its status is never written in it: "replaced by NNNN" follows from newer files.
- **A yes to something on the ask-first list is a decision too** (R034). `The owner's words` holds the whole reply on one line. `What changed` names each file, by its path from the repo's top, that the yes covers; the check looks there and nowhere else.

## Plans and handoff notes

- **A plan,** `docs/plans/active/<name>.md`: a `# Plan: <title>` heading and six lines, `- Task:`, `- Status:` (`active` or `paused`), `- Modules:`, `- Features:`, `- Last verified commit:`, `- Next step:`; then Goal, Acceptance (rows `Id`, `Item`, `Status`, `Evidence`) and Slices (`#`, `Slice`, `Covers`, `Status`, `PR`). The repo's `docs/plans/README.md` has the whole shape.
- **A handoff note,** `docs/handoffs/<date>-<branch or task>.md`, starts with `- Task:`, `- Branch:`, `- Status:` (`open` or `done`) and `- Next step:`; with a plan it names it (`Plan: <file>`) and never restates it.

## Logs (git-ignored)

- **`.rekha/logs/context-<branch>.txt` and `.json`,** from `make context CHANGED=1`. The report's first line is `Base: <base> · Head: <sha> · Change: sha256:<hex>`, the second the `Context:` line for the pull request. The `.json` keeps the header, the report's hash and one entry per changed path; `make context CHECK=1` compares them with the branch now.
- **`.rekha/logs/verify.jsonl`,** one line per run. `dirty` says the tree had uncommitted changes when the run started or ended, so a pass says nothing about the commit alone.

## `core_later_action`: work to do later (a table, with background jobs on)

`organisation` (with organisations), `name`, `key`, `payload`, `payload_sha`, `status`, `tries`, `next_try_at`, `claim`, `claimed_until`, `last_error`, `created_at`, `updated_at`, `done_at`; one row per name and key (and organisation). Statuses: `waiting`, `done`, `failed`, `needs_person`; a person is needed with `outcome_unknown` or `no_handler` as the error.

## `backend/modules/ai/live.toml` and the eval records *(if B4)*

- **`live.toml`:** `[jobs] <job> = <version>`; `[settings.<job>]` with `model` and `max_tokens`, and optionally `effort`, `temperature` (many models refuse it), `max_chars`, `max_tool_calls`, `send_contacts` and `backup` (a second model); `[prices."<model>"]` with `input` and `output`, in USD for a million tokens; `[limits]` with `usd_per_day` and `keep_answers_days`.
- **`eval_cases/<job>.json`:** `schema_version`, `job`, `cases`. A case has `name`, `why`, `text` or `files`, `tools` (what each finds), `safety` (true where a wrong answer is dangerous) and `expect`: a field of the answer, and the rules it must meet (`is`, `one_of`, `includes`, `excludes`, `at_most_words`, `at_least`, `at_most`, `count`, `empty`).
- **`evals/<job>/v<N>.json`,** and `v<N>.backup.json` for the backup model, written by `make ai-eval`: `job`, `version`, `kind` (`auto`, or `manual` with its `evidence` folder), `ran_on`, `host` (who answered; this computer never counts), `settings`, `runs_per_case`, `cases`, `passed`, `safety_failed`, `failed`, `usd`, and `prompt_sha256`, `answer_sha256` and `cases_sha256` (the cases with the files they name).
- **Tables:** `ai_run`, one row a run: `organisation` (with organisations), `job`, `version`, `fingerprint`, `about`, `status` (`asking`, `answered`, `failed`), `reason`, `model`, `asked`, `tokens_in`, `tokens_out`, `usd`, `answer`, `started_at`, `finished_at`. `ai_spend`, one row a day: `day`, `usd`, `requests`.
