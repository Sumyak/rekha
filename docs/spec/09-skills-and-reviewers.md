# 09 · Skills and review agents

## Principles

- **Few skills, each with a clear trigger.** A skill is advice the agent may or may not open. Anything that must happen is a check or a script (R014).
- **Skills are code you run with the agent's full access.** Snyk's ToxicSkills scan (Feb 2026) of 3,984 public skills found 76 with confirmed malicious payloads and 13.4% with a critical issue. Publishing one needs only a Markdown file and a week-old account. So:
  - Rekha ships only skills it wrote or reviewed.
  - Outside skills are pinned to a commit, read before install, and listed in `.rekha/manifest.json` with source, license and commit.
  - `health` flags drift.
- **Licenses decide copy vs install (R006):**
  - MIT and Apache-2.0: may be adapted into the repo, with credit and license text in `NOTICE.md`.
  - Share-alike (CC-BY-SA): installed from its own repo, never copied, so its terms don't spread to the team's files.

## Skills Rekha writes into the repo (MIT, owned by the team after `init`)

| Skill | When | What it holds |
|---|---|---|
| `task` | Any task | The flow in section 08 |
| `report` | End of a task, or a question from the owner | The report shape, in the C4 style; "check before answering" |
| `design` *(if UI)* | Any visible change | See "UI and design" below |
| `tdd`, `debugging` | Writing code; any failure | Short versions **adapted from obra/superpowers** (MIT, credited): red → green with the failure seen; reproduce → find the root cause → fix with a test. Adapted rather than installed whole, because Superpowers brings its own workflow, which would compete with `task` |
| `add-check` | A correction made a second time | Turn it into a check with a planted violation, proposed as a decision (section 05) |
| Pack skills: `add-module`, `add-screen` *(if UI)*, `add-adapter`, `add-migration` *(if DB)*, `add-job` *(if E4)*, `add-ai-job` *(if B4)* | Creating that kind of thing | The exact files, checks and tests each needs. E.g. `add-screen`: the route, its `nav.ts` entry, a `links.ts` helper, the role snapshot, and loading, empty and error states |

## Outside skills, installed pinned

| Skill | License | How | When |
|---|---|---|---|
| [Impeccable](https://github.com/pbakaus/impeccable) (Paul Bakaus) | Apache-2.0 | Installed from its repo; the `design` skill calls it | If UI |
| [webapp-testing](https://github.com/anthropics/skills/tree/main/skills/webapp-testing) (Anthropic) | Apache-2.0 (checked: the folder's LICENSE.txt) | Installed; used by the QA agent and for screenshots | If UI |
| [Claude Security](https://claude.com/changelog/claude-security-plugin-beta) (Anthropic) | Anthropic's terms | Official plugin, if the owner's plan has it; otherwise Rekha's own security reviewer | High |
| [Trail of Bits skills](https://github.com/trailofbits/skills) | CC-BY-SA-4.0 | Installed from its repo only, never copied | Optional, offered at High |

## Review agents Rekha writes (`.claude/agents/`)

| Agent | When (section 08) | Checks against |
|---|---|---|
| `spec-reviewer` | Every PR | `docs/spec`: no missing rule, nothing invented |
| `safety-reviewer` | A critical module changed | `docs/rules.md`: every rule still holds and has its table test |
| `migration-reviewer` *(if DB)* | A migration | Safe operations, reversibility, never editing a committed one, append-only triggers |
| `security-reviewer` | Dependencies, sign-in, permissions, secrets, outside input | Section 05's security rules and section 07's roles |
| `design-reviewer` *(if UI)* | A visible change | `docs/design.md`, the UI checks, and the screenshots themselves |
| `qa-agent` *(as R016 allows)* | A visible change | The acceptance criteria only |

**How every reviewer works:**

- **Read-only tools.** It reports; the builder fixes.
- **Its questions come from the repo's docs,** not from the reviewer's own text. When the rules change, the reviewer changes with them.
- **Each finding is:** file:line, a failure scenario ("given …, the user sees …"), the fix, and a severity: must-fix, should-fix or nit.
- **A fixed verdict word:** PASS, FAIL or NEEDS-OWNER.
- **A different model from the builder** where the plan allows it. Agents grade their own work too kindly (Anthropic's harness research).
- **Calibrated:** each reviewer has planted-bug fixtures it must catch, and clean changes it must pass. They run in Rekha's own evals (section 11).

**The QA agent:**

- **It gets only** the acceptance criteria, the app's local address and the demo logins. No code, no diff, no builder's notes.
- **It drives the app** in a real browser, as each role.
- **It returns** each criterion as passed or failed, with the steps taken and screenshots.
- **Capped:** a turn and cost cap per run. When the cap is hit, the verdict is NEEDS-OWNER, never PASS.
- **Calibrated:** it must fail a planted broken build.

## UI and design *(if UI)*

Navigation is fixed by the screen map (section 04: R-NAV, R-LINKS, R-ROLES). This part is about how screens look and behave.

**`docs/design.md`,** seeded from the interview (F1 Look, F2 Device, F3 Access):

- the products the owner likes, and what to take from each;
- the feel, proposed from those choices and confirmed in the playback: e.g. calm and dense for a work tool, spacious and friendly for consumers;
- the design tokens: colour, type, spacing and radius, all in the Tailwind theme;
- do and don't, with examples.

**The `design` skill: any visible change goes through these steps.**

1. Read `docs/design.md` and look at the current screens before designing.
2. Research how the best products solve the same problem, and use Impeccable.
3. Use the shared components (`shared/ui`, built on shadcn/ui) and the tokens. No one-off styles.
4. Every screen has loading, empty and error states, plus long text, many items, and the second language if E6.
5. Accessibility always:
   - never colour alone;
   - a keyboard path;
   - reduced motion respected;
   - contrast;
   - touch targets of 44 px or more.
6. Screenshot at the F2 widths and look at each one. Fix overlaps, cut-off text and missing buttons before showing anyone.
7. Write what was learned about the look into `docs/design.md`, so the next person starts from it.

**New UI checks (section 05):**

| Id | Rule | Check |
|---|---|---|
| R-A11Y (L, if UI) | No serious accessibility failures | axe in Playwright on every screen in `nav.ts`, as each role; WCAG AA rules if F3 = AA; a keyboard-only run of the first flow |
| R-TOKENS (M, if UI) | Styles only from the tokens and shared components | ESLint bans arbitrary Tailwind values (`bg-[#…]`, `p-[13px]`), inline styles, and raw HTML controls where a shared component exists |
| R-STATES (M, if UI) | Every screen handles loading, empty and error | `nav.ts` entries declare their states; a test renders each with MSW |

**Interview change:** when the product has a UI, F1 (Look) and F2 (Device) move into the core questions. They are the only way Rekha learns the owner's taste. F3 defaults to WCAG AA.

## Open for the owner

1. The UI additions above: the design skill and design reviewer, three UI checks, and F1 and F2 in the core when there's a UI. *(Recommended: yes.)*
2. Adapting Superpowers' TDD and debugging skills (credited) instead of installing the whole plugin. *(Recommended: adapt; the full plugin's workflow competes with `task`.)*
