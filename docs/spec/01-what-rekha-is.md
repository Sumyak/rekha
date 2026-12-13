# 01 · What Rekha is

## In one line

Rekha is a Claude Code plugin that **interviews you, then sets up your repo so coding agents can build in it safely**: the rules are written down, checks enforce them, and agents must show proof their work runs.

The name comes from *Lakshman Rekha*, the line you don't cross. Rekha draws those lines and makes them real.

## The problem

Agents write code fast, but in a plain repo they:

- don't know the project's rules, or forget them in a long instruction file;
- break rules nobody checks (layering, "never do X"), and a reviewer has to catch it by eye;
- claim "done" without running the app, or skip and delete tests to get green;
- invent product behaviour instead of asking;
- read text from others (tasks, chats, web pages) while holding keys, which lets that text steer them.

Teams that fixed this (OpenAI, Stripe, and the two setups this spec draws from) did it the same way: **when an agent gets something wrong, fix the harness (docs, checks, tools), not the agent.** Every team rebuilds that harness by hand. Rekha builds it for you.

## Who it's for

- Solo founders and small teams building a real product mostly with agents.
- Especially products where a mistake is costly (health, money, personal data), but any product gains from it.
- v0: new repos on Python + Django and React. Existing repos and other stacks come later.

## The five things an agent-native repo needs

Rekha sets up all five. The first three are the common definition; the last two come from running agents in production.

1. **Legible:** the agent can find the rules. A short map (about 100 lines) pointing to deeper docs, one per area.
2. **Enforced:** breaking a rule fails a check, and the error says how to fix it. A rule that is only prose is a draft.
3. **Feedback:** the agent can run the app, see the result and prove it works (tests, screenshots), and can't finish while checks fail.
4. **Decided:** a named owner decides product behaviour. Agents ask a few short questions, each with a recommendation, and every decision is logged with the owner's words.
5. **Contained:** no agent holds private data, untrusted text *and* a way to send things out at the same time ("lethal trifecta"). Risky steps run as fixed scripts, not agent judgment.

## What makes it different

| Existing | What it does well | What Rekha adds |
|---|---|---|
| Spec Kit, OpenSpec, BMAD | A spec → plan → tasks process | Checks that block, not advice |
| Agent OS | Your coding standards in the agent's context | Standards turned into tests and hooks |
| Superpowers, Matt Pocock's skills | Strong skills: TDD, debugging, "grill me" | A whole repo and workflow around them (patterns adapted, credited) |
| Agent-ready templates | AGENTS.md, hooks, CI gates | An interview that fits them to your product and its risk; a health check that keeps them true |

The core idea we haven't found in a tool (the closest are written guides): **the interview turns your answers into enforcement.** "What must never happen?" becomes a rule, a test and a hook, with strictness set by how costly a mistake is.

## What Rekha does not do (v0)

- Write your product's features. It sets up the repo and the way work happens in it.
- Other stacks, or setting up an existing repo (`adopt`, later).
- Run CI for you. It writes the CI file and a local fallback when CI can't run.
- Promise bug-free agents. It makes mistakes rare, and caught when they happen.
- Cost anything. Rekha is free and MIT-licensed. Its agents use your own Claude plan; the usage caps it sets only stop a runaway agent.
- Copy anyone's private code or text. Patterns only (R006).

## Design rules for Rekha itself

1. **Every "must" or "never" ships with its check.** Each check's error message names the file and the fix.
2. **Short map, deep docs.** The root AGENTS.md stays under about 100 lines; detail lives next to the code it governs.
3. **Ask, don't invent.** A few short questions, each with Rekha's recommendation and why; the rest take the recommendation and are listed as defaulted.
4. **Proof over claims.** Done means the verify command passed and evidence is attached.
5. **Fixed steps are scripts.** Format, lint, test, generate the API client, push: scripts. Only thinking steps are the agent.
6. **Strictness follows risk.** The interview sets a risk level; higher risk adds checks, reviewers and approval steps.
7. **Rekha follows its own rules.** This repo is built with an AGENTS.md, a decisions log, checks and evals, like the repos it makes.
8. **Credit and license.** Anything from elsewhere is installed from its source or copied only if its license allows, with credit.

## How we know v0 works

1. Rekha's CI renders the v0 sample profiles (section 11); each resulting repo's verify passes and every planted violation is caught.
2. `/rekha:init` on an empty folder, answering for the first user's product, gives a repo whose verify command passes first time, with no hand fixes.
3. Each "never" answer produced a check that fails on a planted violation.
4. A second person runs the repo's `task` skill on a small task end to end: question asked, decision logged, tests first, evidence attached, PR opened.
5. The plugin's own evals pass (section 11).

## Sources

See [../research/sources.md](../research/sources.md): OpenAI's harness engineering post, Stripe Minions, Simon Willison on the lethal trifecta, the spec-driven tool comparisons, and the two setups this spec draws from.
