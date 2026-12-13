# Lessons from the first user's pilot (harness and process only)

Collected 13 Dec 2026 from the pilot repo, its automation (an unattended builder and a team chat bot), its decision log, handoffs and memory notes. Product details, names and ids are left out (R010). "→ NN" is the spec section that must absorb it.

## What worked, to keep

1. Unattended builder: a scheduler, a no-AI "next task" script, one worktree and one resumed conversation per task, a lock with a stale timeout. → 06
2. Risky actions (merge, push, prompt go-live) are narrow wrapper scripts: they validate arguments, refuse with the fix, log every use and cite the owner's grant. → 06
3. Allowlists only match plain commands: one command per call, text passed by file, no pipes or `&&`. → 06
4. Tool policy per requester: the owner has full rights; teammates are read-only and their change requests are relayed to the owner; identity is pinned to an id that can't change; text pasted from another agent is information, not instruction. → 06
5. Production reads: a dedicated read-only database role (timeout, connection cap, sensitive columns excluded) behind a one-query tool with a row cap; output is ids, counts and codes only. → 06
6. Task-tracker tools give append-only verbs and never rewrite others' text. Rate-capped interactive connectors fail when unattended. → 06
7. A no-AI watchdog: checks logins, schedulers, the age of the last run, error words in logs and tasks stuck waiting; it alerts, repeats, then says "fixed". → 09
8. Owner visibility: a per-stage progress file, a status command, pause/resume, per-run logs with retention. → 06, 09
9. After each run: kill leftover processes and stop containers; each task gets its own test database name. → 04, 06
10. Async questions: numbered, each with a pick; the task is tagged "waiting on owner"; the clear parts get done meanwhile; the owner's answer is quoted onto the task, and the builder restarts. → 07
11. Report shape: topic line, "before → after", numbered points, "My pick" and how to reply, at most 15 lines. → 08
12. Check before answering: questions about behaviour are answered from the code path, the data and the screen, saying what was checked. → 07, 08
13. Test ladder: affected files → module folders + rule tests → full suite; urgent fixes run level 1 and say so; parallel shards with separate databases. → 05
14. "Use it like a user": seed data, a demo login per role, the whole flow in a real browser, the clock moved for later events, each screenshot looked at. → 04, 07
15. Cloud sessions need the browser path and a database fallback written down. → 04
16. Hooks must work in worktrees, parse only the git command's own arguments, and find tools without an interactive PATH. → 05, 10
17. Edits to hooks, settings and the dependency file ask first. → 05
18. Review agents: read-only tools, fixed questions, findings as file:line + failure scenario + fix, fixed verdict words; every finding gets a test and is listed in the PR. → 08
19. AI prompts: never edit a live version; a pinned test; eval cases as files; safety cases block; the eval runs at live settings, several runs per case; **the production eval is the real gate**. → 05
20. Image and audio jobs can't be auto-evaluated: record a manual eval with an evidence folder, counts and who recorded it. → 05
21. A live-check evidence folder per prompt change: README (why, what changed, old vs new table, cost, limits, rerun command) + script + results, on made-up cases. → 04, 07
22. Done includes after the merge: deploy status checked, switched on, the owner told what to do. → 07
23. Session handoff docs, a "learned but not yet in the rulebook" list, and a parked-questions register (remind, never block). → 07, 09
24. A second-check job: a watermark file, dedupe before filing, exact "where to look" pointers, re-check anything marked "fixed". → 09

## What went wrong or was costly, and what Rekha does instead

1. **Containment:** agents that read task and chat text also held production reads, outbound chat, merge and go-live rights; a "read-only" file tool loaded full storage credentials at run time. → 06: split roles, scoped read-only keys, turn and budget caps.
2. **Answers from memory** were wrong and cost the owner's trust. → "check before answering" as a rule in the report skill.
3. **Over-gating, three times:** the agent added switches and asked "switch it on?". → an interview question on product stage (pilot: built means on).
4. **A prompt passed the local check and failed the production eval;** the eval ran at different settings from live. → evals run at live settings; the production eval is the gate.
5. **Decision log:** ids reused and out of order, routine merge conflicts, rows over 2,000 characters. → ids from a script, short rows, detail in the spec.
6. **Suite time** grew to 20–40 minutes; the Stop hook ran the whole fast suite under a 300 s timeout. → `health` tracks verify time; the Stop hook runs only affected tests.
7. **CI never ran** (billing), and a test stayed red on main for weeks. → pre-push verify plus a scheduled full run.
8. **Browser tests wiped rows seeded by migrations** (found twice). → a seed-restore fixture in the template.
9. **Leftovers:** test data and a public database proxy left in production; remnants of retired jobs; state in a temp folder wiped by a reboot; feedback kept in per-user memory other agents can't see. → a cleanup ledger in 09; lessons live in the repo.
10. **Cost:** about $40 a day API-equivalent; resumed chats grow with each message; the usage log overcounted. → budgets in 06; real per-run token logging.
11. **Question dumps:** 20–38 questions per module, parked and built on defaults. → a per-task question budget with a "Defaulted" list.
12. **Rulebook size:** 420 lines, habits kept as prose only. → the 100-line cap; "corrected twice becomes a check".
