# Decisions

One file for each decision the owner made, with their words quoted exactly. A change that `docs/facts.md` says waits for a yes comes with one.

Name it `NNNN-short-name.md` with the next free number (look at the other branches too), in this shape:

```markdown
# 0002 · Refunds over 100 wait for a person

- Date: 2027-02-03
- The owner's words: "anything over a hundred, I want to see it first"
- What changed: `src/refunds/limits.ts`; the migration `db/0042_refund_state.sql` may change the old rows
- Supersedes: 0001
```

- `The owner's words` stands on one line, word for word. Only the owner's own words count: an agent's pick is no decision.
- `What changed` names each file the yes is about, by its path: `sh .rekha/check` looks for it there. A yes covers the change it comes with, not a later one to the same file.
- `Supersedes` only when it replaces an older one in full. Nothing is written in the older file, and a decision on the main branch is never edited.
