# 02 · Commands

## The rule that shapes everything: guardrails live in the user's repo

Rekha is the tool that **writes and maintains** the setup. The setup itself (rules, hooks, review agents, skills, checks) is committed into the user's repo.

- **Why:** project hooks in `.claude/settings.json` reach every teammate and every session, with or without Rekha installed. Uninstalling Rekha removes no guardrail.
- **Plugin hooks are not used for guardrails.** The docs don't say whether a plugin's hooks are scoped per project, and they wouldn't reach teammates without the plugin.
- **A plugin's own CLAUDE.md is not loaded into projects,** so every instruction Rekha needs at run time is inside its skills.

## What the plugin contains

```
rekha/
  .claude-plugin/
    plugin.json            name "rekha", version, license MIT
    marketplace.json       so users can `claude plugin marketplace add <owner>/rekha`
  skills/
    init/SKILL.md          /rekha:init
    feature/SKILL.md       /rekha:feature
    rule/SKILL.md          /rekha:rule
    health/SKILL.md        /rekha:health
  templates/django-react/  every file init writes (section 04)
  scripts/                 the fixed steps: render templates, verify, check rules
  evals/                   plugin evals (section 10)
  docs/                    this spec, decisions, sources
  AGENTS.md, CLAUDE.md     Rekha follows its own rules
```

- **All four commands are user-started only** (`disable-model-invocation: true`). Claude never runs them on its own.
- **Templates are copied by a script.** Skills reach plugin files through `${CLAUDE_PLUGIN_ROOT}`. That path is filled in inside skill text but not in the Bash environment, so each skill spells it out when it calls a script.

## What Rekha keeps in the user's repo

| File | What | Why there |
|---|---|---|
| `.rekha/profile.json` | Every interview answer, the risk level, the stack pack, the Rekha version | Travels with the repo; teammates and `health` read it. Plugin data folders are per user, not per project. |
| `.rekha/manifest.json` | Every file Rekha wrote, with a hash | `health` can tell "changed by the team" from "missing"; a future `upgrade` can merge safely. |
| `docs/decisions.md` | Each answer that is a product decision, in the owner's words | Same habit as every later decision. |

## `/rekha:init`: set up a new repo

1. **Preflight.**
   - The folder is empty or a new git repo.
   - If `.rekha/` already exists, it stops and points to `/rekha:health`.
   - Checks that git, uv, node and docker are installed, and lists what's missing with the install command.
2. **Look before asking.**
   - Reads what's in the folder and any brief the owner points to (a product doc, notes).
   - Facts are Rekha's job; only decisions go to the owner.
3. **The interview** (section 03).
   - Each answer is written to `.rekha/profile.json` at once.
   - Product decisions also go to `docs/decisions.md`.
4. **Play back, then confirm.** One short page listing:
   - the product in two lines;
   - the risk level;
   - each "never" rule with the check that will enforce it;
   - who decides and who merges;
   - the stack;
   - what was defaulted.

   The owner says what's wrong or missing. Nothing is written until they confirm.
5. **Write the repo.**
   - `scripts/render` turns `profile.json` plus the templates into files. This is fixed code, the same every time.
   - The agent writes only the prose: the product doc, the rule wording, the first module's spec page.
6. **Turn each "never" into a check.** Each rule gets:
   - the strongest check that fits it (test, lint rule, hook or database trigger);
   - a planted-violation test that proves the check fails when the rule is broken.
7. **Verify.**
   - The verify command must pass.
   - Every planted violation must be caught.
   - The agent gets 3 tries, then reports exactly what's failing.
8. **First commit and report.**
   - One commit, nothing pushed.
   - The report covers what was created, how to run it, and what the owner must do by hand: add secrets in the hosting service (Rekha never asks for them), turn on branch protection, run `/rekha:health`.

## `/rekha:feature <task>`: one task, start to PR

Runs the fixed task flow (section 07). In short:

1. Read the task, the decisions and the code.
2. Ask the owner only the open product questions, with recommendations.
3. Log the decision and add to the spec.
4. Write tests first and see them fail.
5. Build.
6. Verify (a script).
7. Review agents.
8. Evidence: test output; screenshots for UI.
9. Open a PR. A person merges, unless the interview said otherwise.

## `/rekha:rule "<never ...>"`: add a rule later

1. Restate the rule and propose its check, with a reason (e.g. "hook: blocks the edit before it happens").
2. The owner confirms.
3. Write it to `docs/rules.md`, add the check and its planted-violation test, and log the decision.
4. **No check, no rule.** If no check fits, the rule goes in as "prose only" with a reason, and `health` lists it every time until it gets one.

## `/rekha:health`: is the setup still true?

It reads only, then offers fixes. It checks:

- **Hooks:** installed, executable, and unchanged from the manifest (or the change is explained in a decision).
- **Verify:** the command passes.
- **Rules:** every rule has a check, and every planted violation is still caught.
- **Rulebook:**
  - AGENTS.md stays under the line limit;
  - every file or command it names exists;
  - no rule is repeated in two places.
- **Ratchet:** the debt list only shrank.
- **API client:** the generated client matches the backend.
- **Docs:** none older than their `last_verified` date allows.
- **Prose-only rules:** listed.
- **Version:** whether Rekha is behind the latest.

Output: a short list, worst first, each with the fix. A weekly scheduled run comes later (section 09).

## Later (not v0)

- `/rekha:adopt`: an existing repo. Audit, score, pin today's violations in the ratchet, then the same interview.
- `/rekha:upgrade`: bring a repo up to a newer Rekha, using the manifest so the team's own edits are kept.
- More stack packs.
