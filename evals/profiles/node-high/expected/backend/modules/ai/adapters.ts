/** The AI provider, behind an adapter: a real class and a fake (see `Adapter` in core).
 *
 * This module is the only place a provider's package may be imported. Connect the provider you choose in
 * `ModelAdapter.ask`; the tries, the backup model, the check of the answer and the record are done around it (`runs.ts`),
 * so this stays a translation and nothing else.
 */
import { Adapter } from "#modules/core/api.ts";

import { NotConnected, type Question, type Reply } from "./provider.ts";

/** The language model the AI jobs call. */
export class ModelAdapter extends Adapter {
  static override readonly fake = (): ModelAdapter => new FakeModelAdapter();
  override timeoutMs = 60_000;

  /** The host that answers, like "api.example.com" (from the settings, where they name it). An eval record says it, so a
   * pass on a trial server on this computer never counts as one on the real model. */
  get host(): string {
    return "";
  }

  /** One request to the provider, and its response as a `Reply`.
   *
   * - Send `question.prompt` as the instructions, `question.text` and `question.files` as the user's message, and exactly
   *   the settings that are there.
   * - Hold the model to `question.schema` where the provider can (structured output).
   * - `question.tools`: each has a name, a description and `schemaOf(tool.arguments)`. For every `question.turns`, send
   *   `turn.reply.raw` back unchanged, then its results.
   * - Throw `NotConnected` (no key), `Busy` (429, 529), `Unavailable` (a time-out, a lost connection, 5xx) or
   *   `RefusedRequest` (400, 401, 403, 404). Map every stop reason to a `Reply.stop`; one this code doesn't know is
   *   `cut_off`. Set the time limit (`this.timeoutMs`), and keep the package's own debug log off: it writes the text.
   */
  ask(_question: Question): Promise<Reply> {
    return Promise.reject(new NotConnected());
  }
}

/** What a test lines up: an answer, raw text, a whole `Reply`, or an error that is thrown. */
export type Scripted = object | string | Error;

/** An offline stand-in for tests and local runs, with no key and no cost. It answers with the version's `example`, or with
 * what a test lined up (`scripted` in api.ts). */
export class FakeModelAdapter extends ModelAdapter {
  readonly script: Scripted[] = [];
  readonly asked: Question[] = [];
  /** `scripted` was called, so a job that isn't live answers too. */
  linedUp = false;

  override ask(question: Question): Promise<Reply> {
    this.asked.push({ ...question, turns: [...question.turns] });
    const given = this.script.shift() ?? question.example;
    if (given instanceof Error) return Promise.reject(given);
    if (typeof given === "object" && "stop" in given) return Promise.resolve(given as Reply);
    const text = typeof given === "string" ? given : JSON.stringify(given);
    return Promise.resolve({ text, stop: "done", tokensIn: 100, tokensOut: 20 });
  }
}
