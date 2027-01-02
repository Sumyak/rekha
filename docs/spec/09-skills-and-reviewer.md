# 09 · Skills and the reviewer

## Principles

- **Few skills, only for steps nobody could guess.** A skill is advice the agent may or may not open. Anything that must happen is a check or a script (R014). What a capable agent already does well (tests first, debugging, reporting) has no skill (R106).
- **Skills are code you run with the agent's full access.** Snyk's ToxicSkills scan (Feb 2026) of 3,984 public skills found 76 with confirmed malicious payloads and 13.4% with a critical issue. So:
  - Rekha ships only skills it wrote or reviewed.
  - Outside skills are pinned to a commit, read before install, and listed in `.rekha/manifest.json` with source, license and commit.
  - `make health` flags drift.
- **Licenses decide copy vs install (R006):**
  - MIT and Apache-2.0: may be adapted into the repo, with credit and license text in `NOTICE.md`.
  - Share-alike (CC-BY-SA): never copied, so its terms don't spread to the team's files.

## Skills Rekha writes into the repo (MIT; seeded: the team's own after `init`)

| Skill | When | What it adds to the command it wraps |
|---|---|---|
| `add-module` | A new module | Where it sits in the layers, its spec page, whether it is critical |
| `add-screen` *(if UI)* | A new screen, the page of one thing, or a page that moves or goes | The screen map entry, its link helper, the menu snapshots, its states; what goes away with a replaced page, and its old address |
| `add-adapter` | An outside service | Asking about a new service, the fake, time limits, who pays |
| `add-migration` *(if DB)* | A database change | Which ones wait for the owner; changing stored data in safe steps |
| `add-job` *(if E4)* | Work later or on a schedule | Running twice, failing, times and zones |
| `add-ai-job` *(if B4)* | A product feature that calls AI | The eval cases, live settings, going live |
| `add-workflow` | A flow across modules, or an action after the change commits | Which of the three kinds, and what a retry may repeat |
| `add-check` | A new rule, or a correction made twice | From the owner's words to a check with its planted example |
| `cleanup` | Asked for a cleanup, or each week on a schedule (section 10) | At most five items, what makes one safe to remove, what is only the owner's |
| `design` *(if UI)* | A visible change | Below |

Those that touch sensitive data point to `docs/data-safety.md` when the repo has one.

## Outside skills, pinned

A plugin install is per person, and guardrails can't depend on that (section 02). So Apache and MIT skills are **vendored**: copied into `.claude/skills/<name>/` at a pinned commit, with their LICENSE file and a line in `NOTICE.md`.

| Skill | License | How | When |
|---|---|---|---|
| [Impeccable](https://github.com/pbakaus/impeccable) (Paul Bakaus) | Apache-2.0 | Written guidance only: no launcher, hooks or scripts (R026); the `design` skill calls it | If UI |
| [webapp-testing](https://github.com/anthropics/skills/tree/main/skills/webapp-testing) (Anthropic) | Apache-2.0 (checked: the folder's LICENSE.txt) | For looking at the app in a browser | If UI |

## The reviewer

**One fresh reviewer, for every change to the product.** Not a file: a line in `AGENTS.md`. The agent starts one subagent that hasn't seen the work, gives it the diff, and asks two questions:

1. Does it do what the request, the spec, the decisions and `docs/facts.md` say?
2. What in it could hurt a person, their money or their data?

Where the change touches one of the owner's nevers, the reviewer also **makes up 20 inputs that a real person would send** and that should trip it, in every language the product takes, and runs them; what gets through is fixed and joins the rule's table. The table's cases come from whoever wrote the code, who tests what they thought of: in the boiler trial "thirty" was tested and "thirty-five" passed as harmless (`docs/research/new-app-trial.md`).

The agent fixes what is real, then runs `make verify`. Where no subagent can start, it does the same itself and says so.

**Never a second.** In the tests a second reviewer cost about as much as the first and found next to nothing. The six named reviewers and the QA agent of earlier versions tripled the cost of a change without finding a mistake the one missed (`docs/research/opus-5-6.md`, `evals/probes/light/README.md`).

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
