---
name: add-ai-job
description: "Use when adding or changing an AI job: a prompt, a model, or anything that calls an AI provider."
---

# Add an AI job

Only `backend/modules/ai/` calls AI providers, and every job goes through its `run`, which checks the answer's shape, tries again or asks the backup model, keeps the day's spending limit and records the run.

1. **Scaffold:** `make new-ai-job NAME=<job>` writes the prompt, the answer's shape and the eval cases. To change a job, `NEXT=1` writes its next version beside the last: a version that was evaluated is never edited.
2. **The answer's shape** (in `backend/modules/ai/answers/`) has one field for each thing the caller uses. "Can't tell" is a value of its own. Tools the model may look things up with are declared there too; the caller passes their functions, and they can only read.
3. **The caller** asks outside any transaction; when nobody waits for the answer, in a later action recorded with the change (below). It writes the `Fallback` branch first: the feature still works, or says a person must look. A danger is decided by code or a person; the AI may only add a warning. What is saved from a `Proposal` is marked as AI's, with its run's id.
4. **Tests** use the fake model: `ai.scripted(...)` lines up an answer, a wrong one, or an error. It answers for a job that isn't live yet, too. Test the `Fallback` branch, and an answer that comes after a person has finished with the thing it is about: a warning in it still reaches somebody.
5. **Eval cases** are the ones where a wrong answer is dangerous first, with made-up data only, and include a text that tries to give the model orders.
6. **Going live:** connect the provider in `backend/modules/ai/adapters.ts` if nobody has (a new service is the owner's choice, and so is the daily limit). Its key is a setting read with `env.secret`, which takes it from the file `<NAME>_FILE` names, so it never shows in a command or a log. Put the version, settings and prices in `backend/modules/ai/live.toml`, then `make ai-eval NAME=<job>`, which writes the record. `make verify` refuses the version without a passing eval record, or with a failed safety case. Answers from a trial server on this computer are a rehearsal, and write none. Without the real provider's key, leave the job out of that file: callers get a `Fallback`, and the report opens with what the owner must run.
7. **Pictures and recordings** get a manual evaluation where a rule can't judge the answer, with its evidence in `docs/research/`.

The later action, in the feature's flow:

```ts
export const sort = later(
  "orders.sort_message.sort",
  // no more tries come (a dead worker, a bug): a person sorts it, if the message still waits
  { outside: true, tries: 4, gaveUp: async (db, { messageId }) => {} },
  async ({ messageId }: { key: string; messageId: number }) => {
    const { text } = ...; // read it in a transaction that ends here
    const result = await ai.run("sort_message", text, { about: `messages:${messageId}` }); // organisationId too, where there are several
    if ("fallback" in result) {
      if (result.fallback === "in_progress") throw new NotSent("in_progress"); // another worker is asking the same: later
      // a person sorts it: save that, in a transaction
    } else {
      // save the proposal, with result.runId, only if the message still waits for it
    }
  },
);
```
