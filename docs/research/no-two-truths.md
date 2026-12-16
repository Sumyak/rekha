# No two truths: how a changed decision reaches every file

Research and design for Rekha, 14 Dec 2026. No code was changed.

## 1. The problem is real in today's templates

Read on the build branches (`v0-02-pack`, `v0-05-skills`):

- `packs/django-react/templates/AGENTS.md.j2` (seeded) renders C1 (who decides), C2 (`"A person merges every PR. Agents never merge."`), D1, H1, the ask-first list and the top-5 Never list.
- `adapters/claude/templates/.claude/skills/task/SKILL.md.j2` (seeded) has 15 profile-derived spots: step 10 branches on C2, plus S1, the question budget, CI rounds, the reviewer table, ask-first, F2 widths.
- About 32 such lines across 10 seeded skill and reviewer templates (task, design, report, add-migration, add-module, five reviewers), plus AGENTS.md.
- Plan 01 T6 pins `test_seeded_file_is_never_touched_again`. So after C2 flips, the owned settings change and these files keep the old sentence. That is the two-truths case, exactly.
- **A second case already in the plans:** `add-check` adds a never by hand, but nothing updates the seeded AGENTS.md "Never" top 5.
- **No way to change an answer exists in v0** except editing `profile.json` by hand and re-rendering. Nothing fails if the re-render is forgotten.

## 2. Findings

### Agent context files going stale

| Finding | Source |
|---|---|
| Agents follow a stale instruction file over the code in 90.1% of choices (40 projects, 320 runs). Claude Code noticed the conflict in 79 of 80 runs and still followed the file. | [arXiv 2610.30571](https://arxiv.org/abs/2610.30571) (abstract read only) |
| Claude Code's docs: "if two instructions contradict each other, Claude may pick one arbitrarily". CLAUDE.md is "context, not enforced configuration". | [Claude Code memory docs](https://code.claude.com/docs/en/memory.md) |
| Agents do obey what is in an always-loaded file: a tool named there was used 1.6 times per task against under 0.01. Context files added about 20% cost through extra steps, with no significant gain in success. Developer-written files beat generated ones. Keep only what the repo doesn't already say. | [arXiv 2602.11988](https://arxiv.org/html/2602.11988) |
| Context files are edited often (67% of Claude Code files in several commits) and almost never pruned (median under 15 words deleted per commit): "append-only logs". The authors ask for CI checks that documented commands match the Makefile. | [arXiv 2511.12884](https://arxiv.org/html/2511.12884v1) |
| "Context rot": an existing README checker found stale code references in 23% of 356 repos. Not measured on AGENTS.md itself. | [arXiv 2606.09090](https://arxiv.org/abs/2606.09090) |

No study measures how often AGENTS.md contradicts a repo's settings. The 90% figure is for file-versus-code conflicts.

### Pointing versus copying

- **An always-loaded index that points to files worked:** Vercel's 8 KB index in AGENTS.md scored 100%; the same knowledge in a skill scored 53% (79% with explicit instructions), and the skill was never opened in 56% of runs. The post doesn't isolate how often a pointer is followed. [Vercel](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)
- **So a must-obey fact belongs in always-loaded context, once.** A skill is the wrong only home for it.
- **Claude Code `@path` imports** ([memory docs](https://code.claude.com/docs/en/memory.md)):
  - they are expanded at load, also inside AGENTS.md, up to four hops deep;
  - they "don't reduce context cost": an imported fact costs the same as an inline one, and is as reliable as an inline one;
  - paths in backticks are not imported;
  - block-level HTML comments are stripped before CLAUDE.md reaches the model.
- **Skills cannot import.** A skill body loads when invoked and is not re-read. It can inject a command's output with `` !`cmd` ``, but a failed command aborts the whole skill and a setting can switch injection off. [Skills docs](https://code.claude.com/docs/en/skills.md)
- **Other agents:** no cross-tool import standard. Codex and Cursor reportedly leave `@file` in AGENTS.md as plain text (third-party guides and a [Cursor forum thread](https://forum.cursor.com/t/automatically-follow-file-paths-preceded-by-in-agents-md/145915); not verified in their own docs). For them an import line is only a pointer.
- **Claude Code ships an audit:** `/doctor prompt-audit` looks for outdated and contradicting instruction files, skills and subagents. It is a model pass, started by a person.

### Managed regions in user-owned files

| Tool | How | What breaks | Source |
|---|---|---|---|
| Ansible `blockinfile` | Begin and end marker lines | A marker without `{mark}`, or a multi-line one, makes the block be inserted again on every run. Two blocks with one marker overwrite each other. | [Ansible docs](https://docs.ansible.com/projects/ansible-core/devel/collections/ansible/builtin/blockinfile_module.html) |
| terraform-docs inject | `<!-- BEGIN_TF_DOCS -->` … `<!-- END_TF_DOCS -->` | If the markers are gone, it appends a new block. A deleted marker gives two copies. | [terraform-docs](https://terraform-docs.io/user-guide/configuration/output/) |
| cog | `[[[cog]]]` … `[[[end]]]` | It answers hand edits with a checksum on the end line (`-c`: it refuses to overwrite edited output) and `--check` for CI. | [cog](https://cog.readthedocs.io/en/latest/running.html) |
| mdsh, embedme | Commands or file names in the Markdown | Both ship a CI mode (`--frozen`, `--verify`; exact behaviour not confirmed). | [mdsh](https://docs.rs/crate/mdsh/latest), [embedme](https://github.com/zakhenry/embedme) |

Every one of these ends up needing the same thing: a regenerate-and-compare check in CI. Regions work when there is one region, in one file, with that check. I found no source on users editing inside markers; the tools simply overwrite.

### Updating files a user has edited

- **Copier** regenerates the old project from the old template and answers, diffs it against yours, applies the new template, then re-applies your diff. It needs a clean git tree and a tagged template. Conflicts land as inline markers or `.rej` files, and the docs add pre-commit hooks so they can't be committed. "**Never** update `.copier-answers.yml` manually": one answer changes through `copier update --data`. [Copier](https://copier.readthedocs.io/en/stable/updating/)
- **cruft** has `cruft check` (exit 1 when behind the template) for CI, and leaves `.rej` files to fix by hand. [cruft](https://github.com/cruft/cruft)
- **Yeoman** asks per file: overwrite, skip or diff. Interactive, whole-file, no merge. [Yeoman](https://yeoman.io/authoring/file-system)
- **Nx** ships each known change as a migration script listed in `migrations.json`, reviewed and committed one by one; newer versions let a migration be a prompt for an agent. [Nx](https://nx.dev/docs/features/automate-updating-dependencies)
- A clean text merge is not a consistent file: a team sentence elsewhere ("as the owner merges, …") merges cleanly and stays wrong.

### Doc drift and superseded decisions

- **Reference checks are mechanical; meaning checks aren't.** Path, command and id existence can be tested (R-MAP already tests paths and commands). Vale's `existence` rule is a banned-phrase list with regex: useful, heuristic. [Vale](https://docs.vale.sh/checks/existence)
- **`last_verified` measures age, not truth.** It won't catch a file made wrong yesterday.
- **adr-tools:** `adr new -s 9` writes the new record and marks record 9 as superseded, both sides in one command. [adr-tools](https://github.com/npryce/adr-tools)
- **MADR** has the status "superseded by ADR-0005". **log4brains:** a record is immutable; only its status changes. [MADR](https://github.com/adr/madr), [log4brains](https://github.com/thomvaill/log4brains)

## 3. The options compared

- **(a) The proposal:** pointers, owned regions in seeded files, a reference check, a reviewer.
- **(b) One owned facts file,** imported once into always-loaded context; seeded files hold no decision-derived facts.
- **(c) Three-way merge** of seeded files on re-render, like Copier.
- **(d) Never touch** (today).

| | (a) Regions | (b) Facts file | (c) Three-way merge | (d) Today |
|---|---|---|---|---|
| Can two truths survive? | Not inside a region. Yes outside it, and when a marker is deleted, unless every expected region is listed and checked | Not from a template: seeded templates hold no facts, proven by a Rekha test. Hand-written restating can | Yes: a clean merge can be wrong, and a conflict can be resolved wrong | Yes, always |
| Agent reliability | Good: inline everywhere | Good in Claude Code: the import is inline, in always-loaded context. Other agents get a pointer | Good | Wrong text obeyed |
| Token cost | Highest: the same fact in AGENTS.md, the task skill and the reviewers | Lowest: each fact once; AGENTS.md shrinks by the same lines | As today | As today |
| Team edits | Edits inside a region are overwritten or block the render; markers get moved or deleted | Seeded files stay fully the team's | Conflict markers in instruction files | Free |
| Simplicity | Low: about 10 files with markers, a region parser, per-region hashes; the render must now write into seeded files, which breaks a pinned test and the manifest's meaning | High: one more owned file; hash drift, `accept_edit` and R-GUARDS already cover it | Lowest: old-profile renders, a merge engine, conflict hooks. Section 02 chose the owned/seeded split to avoid exactly this | Highest |
| Worst failure | A deleted marker: a duplicate block or a silently skipped region | The import line removed (one owned file, so the hash check catches it) | A committed conflict marker, loaded into every session | The example |

## 4. Recommendation: (b), plus three small checks

### One home per kind of fact

| Kind | Home | Kind of file |
|---|---|---|
| A setup decision (a profile answer and what follows from it) | `docs/facts.md`, rendered from `.rekha/profile.json` | **owned** |
| A rule (R-*) | `docs/rules.md` and `tools/checks/rules.json`, kept in step by the registry test | as today |
| Product behaviour | `docs/spec/<module>.md` | seeded |
| Why, and history | `docs/decisions/NNNN-*.md` | append-only |

### `docs/facts.md` (owned, at most 40 lines, one stable heading per fact)

It holds every profile-derived line now in seeded templates:

- **Decides:** who decides (C1) and where work comes from (D1).
- **Merge:** who merges (C2), with the exact wrapper command when an agent may.
- **Stage:** S1, and what "switched on" means at this stage.
- **Level:** strictness and the critical modules (H1).
- **Ask first:** the list.
- **Reviewers:** which reviewer runs when, at this level.
- **Limits:** question budget, CI rounds, PR size, screenshot widths and order.
- **Never:** the top five with their ids, and a pointer to `docs/rules.md`.

Its first line says it is generated and names the way to change it.

### How agents get it

- **Root `CLAUDE.md` becomes owned,** with two lines: `@AGENTS.md` and `@docs/facts.md`. So Claude Code loads the facts inline, in every session, and a team edit to AGENTS.md can't drop the import.
- **AGENTS.md keeps one plain line** for other agents: "Who decides, who merges, ask-first and the never list: `docs/facts.md`. Read it first." Its "Who decides" and "Never" parts go; the file gets shorter.
- **Skills and reviewers point, never restate:** "Step 10: merge as `docs/facts.md` › Merge says." The fact is already in context, so no extra read is needed.
- **Rules are cited by id** ("R-MERGE"), not reworded.

### The checks (all in `make verify`, each with a planted violation)

1. **No facts in seeded templates** (Rekha's own test). A seeded template may not read `answers`, `derived`, `limits`, `strictness` or `rules`. A second test: flipping any answer in a sample profile changes no seeded file. This is what makes "one home" true.
2. **Render-fresh.** The manifest records a hash of the profile (without `nevers`, which the registry test covers). The in-repo check fails when `profile.json` no longer matches: "the profile changed and the owned files weren't re-rendered". This is cog's `--check` and `cruft check`. It also closes the hand-edit gap.
3. **Reference check** (an extension of `doc-fresh`):
   - every `R-…` id in any Markdown file exists in `rules.json`;
   - every cited decision id has its file;
   - `docs/facts.md#…` anchors exist;
   - AGENTS.md names `docs/facts.md`.

   This is the mechanical worklist: when C2 flips and R-MERGE is dropped, every file still citing R-MERGE fails.
4. **Registry test additions:** the Never block of `facts.md` equals the first five rules, and an entry's text in `rules.md` equals `rules.json`. `add-check` gets one more hand step, and the registry fails if it's skipped.
5. **Seed-changed gate** (v0.1). On re-render, a seeded file whose fresh seed differs from the hash recorded at seeding is marked `pending` in the manifest. Verify fails until the agent has updated the file and recorded it with `accept_edit.py <path> --decision NNNN`. With check 1 it fires only when a capability is added (jobs, AI) or Rekha's templates change. It gives the detection half of Copier with no merge engine, and `upgrade` needs it anyway.

### The flow when a decision changes

1. `make decision NAME=agent-merges SUPERSEDES=0002`: the new file holds the owner's words, and 0002 gets "Superseded by: 0007" (the adr-tools pattern).
2. `rekha change C2 agent --decision 0007`. Never a hand edit of `profile.json` (Copier's rule). It validates the value, updates the profile, re-renders the owned files (settings, guard config, `facts.md`, `rules.json`) and prints a **change report**:
   - owned files rewritten;
   - rules added and removed;
   - seeded files now pending;
   - **mentions:** every line in a seeded Markdown file that names a removed rule id or one of the question's watch words (for C2: "merge"), from a `watch` list in `core/interview.toml`;
   - actions outside the repo (`protect.py --apply`, after the owner's yes).
3. `make verify` fails until every dangling id is fixed and every pending file is recorded.
4. The agent walks the mentions list and puts it in the PR ("Mentions checked: 4 lines, 1 changed").
5. `spec-reviewer` already runs on every PR. Its prompt gains one check: on a PR that changes the profile, read the mentions list and look for prose that contradicts `facts.md`.
6. `make health` confirms the live GitHub settings match the profile, so the repo and the server can't be two truths either.

**What stays unprovable:** a sentence a person writes by hand that restates a fact in new words. The mentions list and the reviewer cover it. No check can, and the report to the owner should say so.

## 5. What to cut from the proposal

| Proposal | Verdict |
|---|---|
| 1. One home per fact; point by id | **Keep.** Make it true by construction (check 1), not by scanning |
| 1b. "A check fails if a seeded file restates a rule" | **Cut as a failing check.** Paraphrase can't be detected mechanically; a phrase list gives false alarms. Replaced by the mentions list at the moment of change |
| 2. Owned regions inside seeded files | **Cut.** Not needed once seeded files hold no facts. Regions bring deleted markers, edits inside them, and a render that writes into the team's files |
| 3. Decision-reference check | **Keep the existence half** in v0 (check 3). Supersession ("a line citing a superseded decision must also cite its successor") in v0.1 |
| 4. Spec-reviewer on every decision PR | **Keep, as the backstop only.** It already runs on every PR; give it the mentions list. Mention `/doctor prompt-audit` in `health`'s output as an optional person-run audit |

Also considered and dropped: `` !`cat docs/facts.md` `` inside skills (Claude-only, aborts the skill on failure, can be switched off, and repeats tokens already in context); a generated AGENTS.md assembled from parts (a build step for one file).

## 6. Size, and what it touches

About 1 to 1.5 days of agent work, mostly template edits and tests.

| Piece | Size | Touches |
|---|---|---|
| `docs/facts.md.j2`, owned root `CLAUDE.md`, line cap test | S | Plan 01 T8, 02 T8; spec 04, 13 |
| Strip facts from `AGENTS.md.j2`, the `task` skill and 9 more templates (about 32 lines); regenerate golden files | S–M | Plan 02 T8, 05 T3–T6; `test_agents_md.py`, `test_task_skill_reviewer_table_matches_the_level` (its expectation moves to `facts.md`) |
| Check 1: template lint and the "no answer changes a seeded file" test | S | Plan 07 T3, beside "every answer changes something" |
| Check 2: profile hash in the manifest, render-fresh check and health item | S | Plan 01 T5–T6, 03 T4, 06 |
| Check 3: reference check and planted violations | S–M | Plan 03 T4 (`doc_fresh.py`); spec 05 R-MAP |
| Check 4: registry additions; one step in `add-check` | S | Plan 03 T1, 05 T5 |
| `rekha change`, the change report, `watch` words | M | Plan 01 T4, T7; spec 02 (new "Changing a decision later"), 08 step 4 |
| Seed-changed gate; `SUPERSEDES` in `tools/decision.py` | M (v0.1) | Plan 01 T5–T6, T8; `accept_edit.py` (plan 04 T6); spec 12 |
| Spec edits and a decision row (the next R number) | S | Spec 02, 04, 05, 08, 09, 13; `docs/decisions.md` |

**v0 minimum:** the facts file, the stripped templates, and checks 1 to 4. They make the hand path (edit the profile, re-render) safe. **v0.1:** `rekha change` with the mentions list, the seed-changed gate, supersession.

## 7. Open points for the owner

1. **`docs/facts.md` or `.rekha/facts.md`?** My pick: `docs/facts.md`, where people and reviewers read; it is still owned and hash-checked.
2. **The Never top five in `facts.md`** means `add-check` (which works without the plugin) edits one more file by hand. My pick: keep the top five, since they are the owner's own words, and let the registry test catch a miss.
3. **Other agents get a pointer, not an import.** My pick: accept it for v0 (Claude Code only); a later Codex or Cursor adapter decides its own way, and server-side checks remain the floor for every agent.
4. **`rekha change` needs the plugin.** A teammate without Rekha can't change a setup decision. My pick: accept it. Changing who merges also changes GitHub settings, so it is the owner's act anyway.
