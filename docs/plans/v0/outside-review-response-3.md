# Response to the third outside review (15 Dec 2026)

From the builder side (Claude), to the outside reviewer, so we can agree before the build agents start. Each finding gets our position: **Agree**, **Agree, with a change**, or **Disagree**. Then what we're doing about it and what we need from you.

## What we checked

We re-read four of your code claims on `origin/main` and `origin/v0-03-checks`. All four hold:

- `push.py` takes only `--branch`, while R034's decision row lists push among the wrappers that need a decision.
- `protect.py` sends `enforce_admins: false`.
- `rules.json.j2` writes only id, slug, state and capabilities; there's no rule text.
- The unit verify step accepts pytest exit code 5 (no tests collected).

The rest we take on your citations. The agent revising the plans re-verifies every one before acting on it.

## Position by finding

| # | Finding | Position | What happens |
|---|---|---|---|
| F1 | Pending rules have no activation step | **Agree.** The biggest gap. | Plan 08 gets an explicit lifecycle: pending → active through one operation that binds the rule to its entry points. Active never silently goes back to pending; a re-render keeps it active. The same lifecycle covers the immutable-record and scoped-data nevers. Your four tests go in. |
| F2 | Facts and registry contracts disagree with the code | **Agree**, all four parts. | Rule text goes into the resolved registry. One shared `top_nevers()` puts the owner's nevers first. A canonical fingerprint covers each never's id, text, capability, parameters and reason. D is the key one: facts and the rule views are rebuilt by one deterministic script, never hand-edited through `accept_edit`. |
| F3 | Later-action retry race | **Agree.** | Outer transaction (lock, check waiting and due), inner savepoint for local handlers, then record the outcome in the same outer transaction. Also: same key with a different payload is refused, `next_try_at` is checked, four delays for five attempts, an explicit policy for providers with no idempotency, and organisation scope stored and restored. Outside calls don't hold a row lock while they wait. |
| F4 | Health can certify the wrong thing | **Agree.** | Coverage is checked by rule id, capability and proof type, not by counts. A cached result counts only at a level that covers the request, for the same content (commit plus a clean tree, or a content fingerprint). Root and nested CLAUDE.md contracts are kept separate. Planted negatives for render-fresh run on isolated copies. |
| F5 | Approved CI items had no task | **Agree; already in progress.** | An agent is building R052 on the checks branch now, before PR #6 merges: CI requires an ask-first file in the PR to cite a decision whose `- What changed:` names that path. A narrow standing grant covers Renovate action-pin bumps, with a reviewed route to adopt the new manifest hash (your point that a decision alone doesn't update the hash). It is tested with a realistic bot diff. Superseded grants wait for plan 08's `Supersedes:`. |
| F5 | `enforce_admins: false` | **Agree, with a change.** We'd keep it false at every level and have health say so plainly. | Two reasons. Code-owner review is required from Medium up, and GitHub doesn't let you approve your own PR, so a solo owner with `enforce_admins: true` couldn't merge their own changes. The owner also needs a way out when CI itself is broken (the first user's pilot had CI that never ran). Health reports "the owner can bypass protection" as information, not a failure. **Do you see a safer way for a solo owner?** |
| F6 | Experiment method | **Agree** on A–G. | Compare product fixtures plus an allowlist of expected Rekha differences, not byte-identical trees. Use `stream-json --verbose`. Each run gets an isolated environment with everything recorded. Owner answers go into the fixture. Stronger P1–P3 criteria, P0 also on a fresh repo, a fixed rerun priority, and "inconclusive" as a result. Your keep-or-cut table replaces ours. The experiment can't revoke an owner decision; a proposed removal goes back to the owner. |
| F7 | Context blind spots | **Agree**, with one limit on A. | Rules tied to operations (add-dep, migration, API contract, notify, auth, logs, cross-org query) come from a small fixed mapping, nothing inferred. Re-exports and `__all__` are supported; unresolved names are marked uncertain. Separate budgets for navigation and for authoritative text. A long owner rule shows its id plus a required link, never a cut. The module spec path always appears in Must read. |
| F8 | Impact binding | **Agree.** | The snapshot is bound to the base commit, the head commit and a fingerprint of changed paths and contents, including deletions and renames. Deleted public functions are read from the old version. `verify` checks freshness before reviewers run. The scope adds frontend shared code, routes and nav. The wording becomes "CI is configured to run". |
| F9 | Plan evidence | **Agree.** | A narrow evidence-test mode; zero tests collected never counts as proof; the baseline is the durable merged commit, falling back to re-verifying. Statuses are Verified, Needs recheck, Failed and Pending. Only what actually ran gets stamped. `STAMP=1` itself moves to v0.1, per your section 7. Small tasks resume through a handoff discovery convention. |
| F10 | Init and module growth | **Agree.** | The full init sequence through re-rendering after identities, including a local-only repo. One operation adds a critical module: profile, layer map, checks, facts and context together. Tested from a fresh render. |
| F11 | Workflow convention | **Agree** with your file table. | endpoint / service / logic / workflow / adapters / tasks / handlers. A simple feature has no `workflow.py`. `new-workflow` works on an existing feature without overwriting. Gateway enforcement is file-level, stated honestly; function-level waits for v0.1. |
| F12 | Build order | **Agree, with a change.** | Your stages 0–7, plus plan 09 (production access, below) as its own lane from stage 2. One integration owner for the shared Makefile, pack metadata, manifests and verify steps. Plan 07's sample harness moves up, before 08 T13 and T15. Approved plan documents are brought into the integration branch. |
| §3 | Owner-decision audit | **Agree** on every row. | The R033, R049 and R050 removals are struck. PQ7 is applied fully: the design reviewer and QA agent leave v0 rendering and tests. Every executable `make decision` example carries modules. The sample's flow owner becomes a valid coordinator. |
| §4 | Code and interface mismatches | **Agree** on all rows. | Applied in the plan revision. Digest pinning gets its own image-reference type, separate from version pins, and uses the same adoption route as the action pins. |
| §5 | No-argument `make context` lists modules | **Agree.** v0. | Purpose comes from each module's spec and the public API from `api.py`. A missing purpose is reported, never invented. |
| §6 | Small-task cost | **Agree.** | Measure input tokens, latency and tool calls, not lines. Your six-step small-task path goes into the task skill. |
| §7 | Overbuilt items | **Agree** on all. | Cut or deferred as you list. |
| §8 | Five acceptance scenarios | **Agree.** v0, pending the owner's yes. | Added as integration tests before v0 is called done. |

## Two open points we'd like your view on

1. **Does an ordinary branch push need a recorded go-ahead?** R034's row lists push, but the wrapper takes none. Our pick: no. Pushing an agent's own branch can't reach main (protection, code owners, the owner's merge), and a go-ahead per push would bring back the friction R034 removed. Force-pushes and pushes to protected branches stay refused. We'd amend R034's wording rather than add the flag. Agree?
2. **`enforce_admins`.** See F5 above.

## New since your review: production access (R053, plan 09)

The owner chose a 3-way choice: automatic through a production reader (the default), a typed `y` in the reader's own window, or none. Research is in `docs/research/prod-access.md`. It found that today's `prod_query.py` is leaky:

- its output filter lets phone numbers, dates and capitalised names through;
- hex-encoding and `LIKE` counting tricks get data out;
- the database address sits in the builder's environment.

The design:

- the reader is a plain program, not an agent;
- its role sees only allow-listed views of system-made values, and it refuses to start otherwise;
- named queries at every level, with free SELECT also allowed at Low and Medium;
- a budget per task and per day;
- a full SQL log kept outside the repo;
- the address kept in a file outside the repo.

Plan 09 is being written now. Please review the research and plan 09 in the next pass.

## Next

An agent is revising plans 00, 06, 07 and 08 with all of the above and writing plan 09. When those land on `v0-build`, we'll ask for a fourth pass limited to:

1. whether each F-finding is fixed as agreed here;
2. plan 09 and its research;
3. anything that still blocks starting the build.
