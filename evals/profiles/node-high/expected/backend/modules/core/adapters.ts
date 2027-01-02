/** The base class for outside services.
 *
 * An adapter is the only place a module talks to an outside service. It has a real version and a fake one, so tests
 * and local runs work offline:
 *
 *     export class Payments extends Adapter {
 *       static override readonly fake = () => new FakePayments();
 *       async charge(...) { const answer = await this.fetch("https://...", { method: "POST" }); ... }
 *     }
 *     const payments = Payments.build();   // the fake in tests and local runs: the same one until the test ends
 */
import { settings } from "#config/env.ts";

/** An adapter that knows its request never left throws this: trying again is safe, even with a provider that takes
 * no idempotency key. */
export class NotSent extends Error {}

const fakes = new Map<unknown, Adapter>();
/** For tests/setup.ts: each test starts with fakes that remember nothing. */
export const forgetFakes = (): void => fakes.clear();

export abstract class Adapter {
  static readonly fake: () => Adapter;
  timeoutMs = 10_000;

  static build<T extends Adapter>(this: { new (): T; fake: () => T }): T {
    if (!Object.hasOwn(this, "fake")) {
      throw new TypeError(
        `${this.name} has no fake. Fix: add \`static override readonly fake = () => new ...\`, an offline stand-in.`,
      );
    }
    if (!settings.adaptersFake) return new this();
    if (!fakes.has(this)) fakes.set(this, this.fake());
    return fakes.get(this) as T;
  }

  /** `fetch` that gives up after `timeoutMs`, and throws NotSent when no connection was made. */
  protected async fetch(url: string, options: RequestInit = {}): Promise<Response> {
    try {
      return await fetch(url, { ...options, signal: AbortSignal.timeout(this.timeoutMs) });
    } catch (error) {
      const code = error instanceof Error && error.cause instanceof Error && "code" in error.cause ? error.cause.code : "";
      if (["ECONNREFUSED", "ENOTFOUND", "EAI_AGAIN", "UND_ERR_CONNECT_TIMEOUT"].includes(String(code))) {
        throw new NotSent(`No connection to ${new URL(url).host}.`, { cause: error });
      }
      throw error;
    }
  }
}
