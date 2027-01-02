/** `make later`: the later actions waiting for a person, and what a person does with one.
 *
 *     make later                       list them, with how many actions are in each state
 *     make later RETRY=<id>            it waits again, and runs now
 *     make later RETRY=<id> CHECKED=1  the same, for one whose outcome was unknown: you checked, it didn't happen
 *     make later DONE=<id>             it happened (you checked the provider): mark it done
 *
 * `--json` is the same list for `make health`, and changes nothing.
 */
import { parseArgs } from "node:util";

import { closeDatabase } from "#modules/core/db.ts";
import { countActions, decide, waitingOnAPerson } from "#modules/core/later.ts";

const { values } = parseArgs({
  options: { retry: { type: "string" }, done: { type: "string" }, checked: { type: "boolean" }, json: { type: "boolean" } },
});

async function main(): Promise<void> {
  const { retry, done, checked = false } = values;
  if (checked && !retry) throw new Error("CHECKED=1 goes with RETRY=<id>: make later RETRY=<id> CHECKED=1.");
  if (retry && done) throw new Error("RETRY and DONE are two answers: give one of them.");
  if (retry) {
    await decide(Number(retry), "retry", { checked });
    return console.log(`Later action ${retry} waits again; its job is queued.`);
  }
  if (done) {
    await decide(Number(done), "done");
    return console.log(`Later action ${done} is marked done.`);
  }
  const waiting = await waitingOnAPerson();
  const { needs_person: stuck, ...counts } = await countActions();
  if (values.json) {
    const person = waiting.map(({ id, name, key, status, lastError }) => ({ id, name, key, status, last_error: lastError }));
    return console.log(JSON.stringify({ person, waiting_over_a_day: counts.waitingOverADay }));
  }
  console.log(`Later actions: ${counts.waiting} waiting, ${counts.done} done, ${counts.failed} failed, ${stuck} needs_person`);
  if (!waiting.length) return console.log("No later action is waiting for a person.");
  console.log("Waiting for a person:");
  for (const row of waiting) {
    const { id, name, key, tries, lastError, updatedAt } = row;
    const where = row.organisationId === null ? "" : ` organisation ${row.organisationId}`;
    console.log(`${id} ${name} ${key}${where} tries ${tries} ${lastError} since ${updatedAt.toISOString().slice(0, 16)} UTC`);
  }
  console.log("Check each one, then: make later RETRY=<id> (CHECKED=1 for outcome_unknown) or DONE=<id>.");
}

try {
  await main();
} catch (error) {
  console.error((error as Error).message);
  process.exitCode = 1;
}
await closeDatabase();
