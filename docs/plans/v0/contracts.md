# v0 contracts: what plan 08 T0 registered

The integration owner (the builder of 08 T0, until stage 6) is the only editor of the shared files the overview lists. This page is the register of what T0 put in them, so each lane builds to it without touching them. A lane that needs one of these changed hands the owner the diff. Plan 09 moved to v0.1 (R064): nothing of it is registered here, and `derived.prod_access` stays `none`.

## Make targets

Each is in the Makefile's `.PHONY` line, in `pack.toml [commands]` and in `tests/pack/test_makefile.py`'s `BASE` or `OPTIONAL`. AGENTS.md's command list gains them in 08 T12. A target whose script isn't there yet runs the `built` macro: it prints `make <target>: not built yet (plan NN T<n>).` and exits 2. Plan 07's `stubs` step proves none is left at the end.

| Target | Arguments | Runs | Built by |
|---|---|---|---|
| `context` | `MODULE`, `FEATURE`, `CHANGED`, `CHECK`, `ALL`, `TODAY` | `tools/context.py` | plan 08 T4 |
| `plan` | `NAME`, `MODULES` (both required), `FEATURES`, `TASK` | `tools/plan.py new` | **built in T10** |
| `plan-clarify` | `NAME` (required), `PR` | `tools/plan.py clarify` | **built in T10** (added by it: the clarify step, R069) |
| `plan-resume` | `NAME` | `tools/plan.py resume` | **built in T10** |
| `plan-done` | `NAME` (required) | `tools/plan.py done` | **built in T10** |
| `new-workflow` | `MODULE`, `NAME`, `KIND`, `STEPS` (all required: the owner's pick in 08 T8) | `tools/scaffold/new_workflow.py` | plan 08 T8 |
| `rules` | none | `tools/rules.py sync` | **built in T0** |
| `rule-activate` | `RULE`, `TARGET`, `DECISION` (required) | `tools/rules.py activate` | **built in T9** |
| `later` (jobs on) | `RETRY`, `DONE`, `CHECKED` | `tools/setup.py --db-only`, then `manage.py later_actions` | plan 08 T7 |
| `health` | `ONLY`, `MIN_LEVEL`, `SEEN` | `tools/health/run.py` | plan 06 T1 |

Arguments added to targets that already ran something:
- `make decision` forwards `MODULES`, `FEATURE`, `RULES`, `SUPERSEDES` and `TITLE` as `--modules`, `--feature`, `--rules`, `--supersedes` and `--title`. Today's `tools/decision.py` refuses the four new flags until plan 08 T1 adds them.
- `make new-module` forwards `CRITICAL=1` as `--critical` and `DECISION` as `--decision`. Today's `new_module.py` refuses them until plan 08 T16.

## Files registered ahead of their task

A `files.toml` entry may carry `built_by = "plan 0N T<n>"`. Until that task writes the source, the render skips the entry, so no lane edits a `files.toml`. `role` (`instruction` or `product`, for T2) is accepted on any entry.

A skipped entry is silent in a render, so three tests keep one from being skipped for good:
- **Say it when you build it.** `tests/core/test_render.py` has `BUILT`, the destinations whose source is written. The lane that writes a source adds its destination there in the same change. Until it does, `test_what_is_not_built_yet_is_exactly_what_is_listed` fails and names the file. It fails the other way too: a destination in `BUILT` whose source the render can't find (a wrong folder or name).
- **The other spelling is an error.** `x.py.j2` written where `x.py` is registered (or the reverse) stops the render and names both.
- **The end.** From the moment plan 07 builds the `stubs` sample step (stage 5), `test_nothing_is_left_to_build_once_the_stubs_step_is_built` fails while any registered file is unbuilt or any `built_by` key is left. Until then it is skipped, and says why.

| Layer | Destination | Kind | When | Built by |
|---|---|---|---|---|
| core | `tools/rules.py` | owned, 755 | always | **T0** |
| core | `tools/context.py` | owned, 755 | always | plan 08 T4 |
| core | `tools/change.py` | owned | always | plan 08 T3 |
| core | `tools/plan.py` | owned, 755 | always | **T10** |
| core | `docs/facts.md` | owned | always | plan 08 T2 |
| core | `docs/plans/README.md` | seeded | always | **T10** |
| core | `tools/health/` (tree) | owned | always | plan 06 T1 |
| pack | `.github/workflows/nightly.yml` | owned | always | plan 06 T6 (moved here from core: it installs the stack's own tools, with `verify.yml`'s actions) |
| pack | `tools/context_stack.py` | owned | always | **T0** (`ways_in`; T4 adds the rest) |
| pack | `tools/context_kinds.toml` | owned | always | plan 08 T4 |
| pack | `tools/scaffold/new_workflow.py` | owned, 755 | always | plan 08 T8 |
| pack | `backend/modules/core/apps.py` | owned | always | plan 08 T7 |
| pack | `backend/modules/core/{later.py, models.py, tasks.py}` | owned | jobs on | plan 08 T7 |
| pack | `backend/modules/core/migrations/{__init__.py, 0001_initial.py}` | owned | jobs on | plan 08 T7 |
| pack | `backend/modules/core/management/{__init__.py, commands/__init__.py, commands/later_actions.py}` | owned | jobs on | plan 08 T7 |
| pack | `backend/modules/core/tests/test_later.py` | owned | jobs on | plan 08 T7 |
| adapter | `.claude/skills/add-workflow/SKILL.md` | seeded | always | plan 08 T12 |

The workflow shapes (`tools/scaffold/shapes/workflow/*`, T8) need no entry: `tools/scaffold/shapes` is already a tree.

## Verify steps (`verify_steps.toml.j2`)

| Step | Levels | Paths | Needs |
|---|---|---|---|
| `decisions` | fast, verify, full (was verify and full) | `docs/decisions/**` | |
| `plans` | fast, verify, full | `docs/plans/**`, `docs/handoffs/**` (T10 added the second) | `tools/plan.py` (T10) |
| `rules` | fast, verify, full | `.rekha/profile.json`, `tools/checks/rules.json`, `docs/facts.md` | |

A step's `needs` path must be rendered, or be the destination of a `built_by` entry above (the tests that keep a step from skipping itself for good allow only those).

`rules` runs `tools/rules.py check`. In T0 it fails, under the rule id `R-MAP`, when:
- `make rules` would change something, or `rules.json` was edited by hand;
- an `activated` row isn't carried out by the rule list: it names a rule the repo doesn't have, a target its never doesn't wait for, or a default rule's target that `rules.json` still has waiting (the row was added and no render followed).

The last one matters because nothing else sees it: `make rules` leaves a default rule's row as the render wrote it, and `profile_sha256` leaves `activated` out. T9 added the lifecycle half: an `activated` row on `main` that is gone here fails, unless the rule (or the target) is gone too and a current decision that this `main` doesn't have yet names it on its `- Rules:` line (`sync` says the same, after rebuilding). A decision already merged was the yes for an earlier change, the one that switched the rule on for one, so it doesn't retire the rule. `main` is `origin/main`, and the local `main` too when it isn't behind it, each read at the commit the branch left it at (a branch that is only behind didn't turn anything back; in CI that commit is `main`'s tip); a `main` whose profile is there and can't be read fails. T3 adds the rest of the check.

## Sample steps (plan 07's registry; its owner wires them)

Plan 07 owns `tests/samples/run_sample.py`'s step registry, `evals.yml` and the plugin Makefile's `golden` target, all built on its own branch. T0 registers its steps by name only, and plan 07 wires them:
- `plan08`: plan 08 T13, after `planted` in the fixed order. Plan 07 already lists it as "not built yet (plan 08 T13)".
- No `prodread` (R064).

A step change T0 needs goes to plan 07's owner.

## Formats frozen here

- **`tools/checks/rules.json`**: one row per rule, keys in this order: `id`, `slug`, `text`, `source` (`default` or `never`), `state` (`active`, `pending` or `prose-only`), `capabilities`, `waiting`, `fingerprint`. `text` is the profile's or `core/rules.toml`'s, word for word. The fingerprint is set for nevers only; defaults carry `null`. The render and `tools/rules.py` write the file with the same function, byte for byte.
- **A never's fingerprint**: the SHA-256 of `{id, text, capability, params, reason}` as canonical JSON (sorted keys, no spaces, UTF-8).
- **`top_nevers(rules, n=5)`**: the owner's nevers by number, then the defaults in `rules.toml`'s order. It is in the render context.
- **A rule's state**: `.rekha/profile.json` `activated: [{"rule", "target", "decision"}]`, between `nevers` and `modules`, and left out when empty. `core/capabilities.toml` gives each target kind: `module` (`rule-test`), `table` (`immutable-record`), `models` (`scoped-data`). A rule with targets is `pending` until one is activated. After that it is `active`, and `waiting` lists the targets still not activated. The check runner (`checklib.active_instances`) skips an instance whose target is still waiting, and for `models` keeps only the activated models. An unknown rule or target is refused: nevers by the profile check, defaults when the rules resolve.
- **`.rekha/manifest.json`**: `profile_sha256` at the top. It is the SHA-256 of the profile as canonical JSON, without `nevers`, `activated` and `modules`. Loading refuses an unknown top-level key or a malformed hash. So a new top-level key needs a new `schema_version`: an older Rekha then says "update the plugin", which the refusal's fix also says first.
- **`.rekha/logs/verify.jsonl`**: each line ends with `dirty`. It is true when the tree had uncommitted changes (tracked or new; ignored files aside) when the run started or ended. It is also true when git can't say (no repository, or `git status` fails): only a tree git calls clean is logged clean.
- **Ids**: a rule id is `registry.RULE_ID` (`R-[A-Z0-9]+(?:-[A-Z0-9]+)*`). A decision id is `checklib.DECISION_ID` (`[0-9]{4,}`, the guard's). `exceptions.py`, `decision.py` and the planted-test harness use them. A test fails when any rendered script writes the rule-id grammar again.
- **A feature plan** (T10): `docs/plans/active/<name>.md`, its six header lines and five sections as `docs/plans/README.md` shows; the `Open questions` table is `| Id | Kind | Module | Point | Pick | Files | Status |`, kinds `gap`, `purpose`, `approval`. `context.py` reads the `- Modules:`, `- Features:` and `- Next step:` lines. A handoff note starts with `- Task:`, `- Branch:`, `- Status:` (`open` or `done`), `- Next step:`.
- **`tools/verify.py --evidence <id> …`** (T10): one line per id, `passed`, `failed` or `not found`, then the id (`^(passed|failed|not found) +(\S+)$`); exit 0 only when every id passed. `tools/plan.py resume` reads it.
- **`pack.toml [images]`**: `postgres = "postgres:17.<minor>@sha256:<digest>"`. `[versions]` keeps exact numeric pins. The table is in the render context as `images`.

## Shared pieces built in T0

- **`tools/rules.py`**: `fingerprint`, `top_nevers`, `sync` (`make rules`) and `check`.
  - `sync` rebuilds the never rows of `rules.json` and updates the manifest's hash for it.
  - When `docs/facts.md` is missing, `sync` says the `## Never` block was skipped. When the file exists, it says that half is T3's.
  - `sync` refuses a hand-edited `rules.json` rather than record it.
  - `sync` exits 1, after rebuilding the never rows, when an `activated` row still isn't carried out (above), and names the fix. So T9's activation can end with `make rules` for a default rule too, and trust its exit code.
  - A profile the script can't read (a never with no text, `activated` that isn't a list) is named with its place and the fix. It never ends in a traceback.
  - `activate` is T9's (built): the six steps of plan 08 T9, all or nothing. It asks the guard's `require_decision(..., require_all=True)` for the rule, the target and `.rekha/profile.json`. It reads `- Supersedes:` as T1's `guard.decisions.replaced` does (every such line of every decision file), and calls that function once it is there. A failure or a stop (Ctrl-C, SIGTERM, SIGHUP) after the row is written puts every file back; after a hard kill, the same command with the decision finishes the run.
- **`context_stack.ways_in(root, module)`**: the sorted entry points of one module.
  - `endpoint:<METHOD> /api<prefix><route>`, from `config/api.py`'s `add_router` and the feature's router. The router is read as the string the scaffold writes, as an object the file imports, and with arguments given by name (`prefix=`, `router=`, a route's `path=` and `methods=`): a way in can't be hidden by how it is written.
  - `job:<module>.<function>`, from `@job` in `tasks.py`.
  - `later:<name>`, from `@later("<name>")` in a `workflow.py`.
  - It only reads files, and a file that doesn't parse gives nothing.
  - Still not read: a router or a path built at run time (a variable, a loop, a router added to another router). T4's test against the registered routes of an installed sample is what would show one.
- **`rekha identities --profile P --owner-login L --owner-id N --agent-login A (--repository <host>/<owner>/<name> | --from-origin)`**: all four are required, and the block is replaced whole (no partial updates).
  - `--from-origin` stands in for `--repository` (exactly one of the two): it reads `git remote get-url origin` in the profile's repo and reduces any URL form to `<host>/<owner>/<name>`. A user or token in the URL is never written or shown.
  - It writes `identities` and nothing else: every other key keeps its value and place.
  - It writes only if the whole profile stays valid. Otherwise it writes nothing, exits 1 (2 for a usage mistake) and names the field.

## Open at merge

### Other points open after T0

- **`backend/tests/rules/harness.py`** now plants only the active instances of a rule. It isn't in T0's file list, but a partly activated rule needs it.
- **The `add-check` skill still says to add a row to `tools/checks/rules.json` by hand** (step 7) and record it. The `rules` verify step then fails and names `make rules`, which puts it right. T12 rewrites the skill; until then the skill and the contract disagree.
- **`make decision`'s hint shows `MODULES=orders`,** and today's `tools/decision.py` refuses `--modules` until T1. The same for `make new-module … CRITICAL=1` until T16.
- **A hand edit of `rules.json` recorded with `accept_edit.py`** (so its hash matches and it carries a decision) is not seen as a hand edit: `make rules` rebuilds the never rows and drops the decision, but a default rule's row edited that way stays until the next render. It takes a decision that quotes the owner and names the file, so it is not silent. T3 owns "a hand-edited `rules.json` fails the check": have `accept_edit.py` refuse `tools/checks/rules.json`, or have `check` fail while its manifest entry carries a decision.
- **An `activated` row removed by hand, for a default rule, with no render after it:** `rules.json` keeps the rule active, which is the safe side, and T9's compare with `origin/main` is what refuses the removal.
- **`rekha interview confirm` writes a profile from a draft and would drop `activated`.** In v0 it runs once, at init, before any row exists. When a second interview arrives (v0.1's onboarding), it must carry the rows over.
- **The overview's row for `rules.json` lists the keys in another order** than the one frozen here (T14 brings the overview up to date).

## Stage 6 cleanup

When every registered task has merged:
- drop the `built_by` keys and the `built` macro (`stubs` proves no target still uses it), and empty `REGISTERED` and `BUILT` in `tests/core/test_render.py` (the end test above holds this);
- the integration owner's role ends.
