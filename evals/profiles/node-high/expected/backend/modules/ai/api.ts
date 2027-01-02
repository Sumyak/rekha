/** The AI module's public functions: the only file other modules import from `ai`.
 *
 *     import * as ai from "#modules/ai/api.ts";
 *     const result = await ai.run<ai.OrderSummary>("summarise_order", text, { organisationId });   // a Proposal or a Fallback
 *
 * AI proposes; code and people decide. A `Proposal` fits the job's shape and may still be wrong, so nothing is sent to a
 * person or acted on because an AI said so, and an AI may raise an alarm but never clear one. A `Fallback` is "no answer",
 * never "nothing wrong". `runs.ts` says what happens in between, `versions.ts` which files make up a job, and
 * docs/research/ holds the evidence for each prompt.
 *
 * For each job, export the type of its live version's answer here:
 *
 *     export type { Answer as OrderSummary } from "./answers/summarise_order_v1.ts";
 */
import { FakeModelAdapter, ModelAdapter, type Scripted } from "./adapters.ts";
import type { Question } from "./provider.ts";

export type { InputFile, Question, Reply, Tool, ToolCall } from "./provider.ts";
export { Busy, NotConnected, RefusedRequest, Unavailable } from "./provider.ts";
export { type Fallback, type Proposal, type Reason, run } from "./runs.ts";

/** For tests: the fake model gives these, one for each request, then each version's `example` again. An object is an
 * answer, a string is raw text, one with `stop` a whole response, and an error (`new ai.Busy()`) is thrown. It gives the
 * list the questions are added to, as the model gets them.
 *
 *     const asked = ai.scripted(new ai.Unavailable(), new ai.Unavailable());   // the page without AI
 *
 * A job that isn't live yet answers from here on too, at its newest version, so its callers can be tested before it goes live.
 */
export function scripted(...replies: Scripted[]): Question[] {
  const fake = ModelAdapter.build();
  if (!(fake instanceof FakeModelAdapter)) throw new Error("scripted() is for tests, where the model is the fake one.");
  fake.script.splice(0, Infinity, ...replies);
  fake.asked.length = 0;
  fake.linedUp = true;
  return fake.asked;
}
