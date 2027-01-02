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
- New repos on Python and Django or on Node and TypeScript, both with React (R134). Other stacks come later. An app that exists, in any language, gets the lighter setup of `/rekha:adopt` (section 04).

## The five things an agent-native repo needs

Rekha sets up all five. The first three are the common definition; the last two come from running agents in production.

1. **Legible:** the agent can find the rules. One page to work from, one page of facts, and deeper docs behind them.
2. **Enforced:** breaking a rule fails a check, and the error says how to fix it. A rule that is only prose is a draft.
3. **Feedback:** the agent can run the app, see the result and prove it works (tests, screenshots), and can't finish while checks fail.
4. **Decided:** a named owner decides product behaviour. Agents ask little, each time with a recommendation, and every decision is logged with the owner's words.
5. **Contained:** no agent holds private data, untrusted text *and* a way to send things out at the same time ("lethal trifecta"). What can't be undone is the owner's, and a small guard refuses it.

## What makes it different

| Existing | What it does well | What Rekha adds |
|---|---|---|
| Spec Kit, OpenSpec, BMAD | A spec → plan → tasks process | Checks that block, not advice |
| Agent OS | Your coding standards in the agent's context | Standards turned into tests and hooks |
| Superpowers, Matt Pocock's skills | Strong skills: TDD, debugging, "grill me" | A whole repo and workflow around them (patterns adapted, credited) |
| Agent-ready templates | AGENTS.md, hooks, CI gates | An interview that fits them to your product and what is at stake in it; a health check that keeps them true |

The core idea we haven't found whole in a tool, as of January 2027 (single projects check invariants that somebody writes down for them: `docs/research/sources.md`): **the interview turns your answers into enforcement.** "What must never happen?" becomes a rule with a check, and a planted mistake that proves the check works.

## What Rekha does not do (v0)

- Write your product's features. It sets up the repo and the way work happens in it.
- Stacks for a new repo beyond those two.
- Run CI for you. It writes the CI file and a local fallback when CI can't run.
- Promise bug-free agents. It makes mistakes rare, and caught when they happen.
- Cost anything. Rekha is free and MIT-licensed. Its agents use your own Claude plan, and the setup is kept short so that it costs little of it.
- Copy anyone's private code or text. Patterns only (R006).

## Design rules for Rekha itself

1. **Every "must" or "never" ships with its check.** Each check's error message names the file and the fix.
2. **One page, deep docs.** The root `AGENTS.md` is one page; detail lives next to the code it governs.
3. **Ask, don't invent.** A few short questions, each with Rekha's recommendation and why; the rest take the recommendation and are listed as defaulted.
4. **Proof over claims.** Done means the verify command passed.
5. **Fixed steps are scripts.** Format, lint, test, generate the API client, push: scripts. Only thinking steps are the agent.
6. **Protection follows what is at stake,** not the size of the app and not a level somebody picks (section 03).
7. **No line without a reason.** An instruction, a question or a refusal stays only if a test or a real mistake shows a capable agent needs it. We test it by taking it away (section 11).
8. **Rekha follows its own rules.** This repo is built with an AGENTS.md, a decisions log, checks and evals, like the repos it makes.
9. **Credit and license.** Anything from elsewhere is installed from its source or copied only if its license allows, with credit.

## How we know v0 works

1. Rekha's CI renders the v0 sample profiles (section 11); each resulting repo's verify passes and every planted violation is caught.
2. `/rekha:init` on an empty folder, answering for the first user's product, gives a repo whose verify command passes first time, with no hand fixes.
3. Each "never" answer produced a check that fails on a planted violation.
4. A second person has an agent do a small task in the repo end to end: the right question asked or none, the decision logged, a test for every way in, one review, `make verify` passed.
5. The plugin's own evals pass (section 11).

## Sources

See [../research/sources.md](../research/sources.md): OpenAI's harness engineering post, Stripe Minions, Simon Willison on the lethal trifecta, the spec-driven tool comparisons, and the two setups this spec draws from.
