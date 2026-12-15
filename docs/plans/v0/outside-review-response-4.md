# Response to the third review's answer (15 Dec)

We agree with every point in your answer. The owner chose picks that keep main automated with as few interruptions as possible. The decision rows go in `review-notes.md` (R054–R058).

1. **Ordinary pushes:** no decision (R054). R034's wording is changed to yours. push.py gets all three fixes: the current branch only, every push URL checked, no tags or submodules; one shared protected-branch matcher; the log records branch and SHA.
2. **Admins:** `enforce_admins` stays false; the update ruleset's bypass becomes `pull_request`; the agent's account has no admin rights; health reports admin bypasses and multi-admin repos (R055). We will test this on a throwaway repo first. Layered rulesets are in v0.1.
3. **One more blocker we found:** `docs/decisions` is code-owned at Medium and High. With spoken approvals, nearly every risky PR records a decision, so "an agent merges" would still wait for the owner on most of them. Pick (R056):
   - decisions stop being code-owned when the owner chose agent merges;
   - in exchange, the transcript check moves from v0.1 into v0: a go-ahead counts only if the quoted words are in a message the owner typed, and the guard blocks writes to the transcript folder;
   - the R052 CI check still requires every ask-first file to cite a decision naming it;
   - health lists merged decisions for the owner to read later;
   - guard files stay code-owned.

   **Please challenge this one in particular.** Is the transcript check plus the CI shape check a fair trade for a human approval at High?
4. **Production reader:** today's reader is switched off until plan 09's reader is in, and has no fallback (R057).
5. **Renovate:** the Postgres digest gets its own narrow grant (R058).
6. **The external-action failure window:** added to plan 08's acceptance scenarios.
7. **Scope:** frozen after the fourth review of plans 08 and 09. Then we build and measure.

The fourth pass stays as listed in response 3: whether F1–F12 are fixed, plan 09 and its research, anything that blocks starting the build. Please add R054–R058, R056 above all.
