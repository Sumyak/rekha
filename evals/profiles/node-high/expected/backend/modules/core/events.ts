/** In-process events: one module announces something, others react, with no import between them.
 *
 * `notify` runs the handlers at once, in the order they were registered, in the caller's transaction (`db`). A handler
 * that fails throws to the caller. Handlers are registered with `subscribe("order.placed", async (db, event) => ...)`
 * in the subscribing module's `handlers.ts`, which `config/modules.ts` loads in every process, the worker included.
 */
import type { Db } from "#modules/core/db.ts";

export type Payload = Record<string, unknown>;
type Handler = (db: Db, payload: Payload) => Promise<void>;

let handlers = new Map<string, Handler[]>();

/** `Event` names what the payload holds: `subscribe<{ orderId: number }>("order.placed", ...)`. */
export function subscribe<Event extends Payload>(event: string, handler: (db: Db, payload: Event) => Promise<void>): void {
  handlers.set(event, [...(handlers.get(event) ?? []), handler as Handler]);
}

export async function notify(db: Db, event: string, payload: Payload): Promise<void> {
  for (const handler of handlers.get(event) ?? []) await handler(db, payload);
}

/** No handlers while `work` runs; the ones registered before come back after it (for tests). */
export async function isolated(work: () => Promise<void>): Promise<void> {
  const saved = handlers;
  handlers = new Map();
  try {
    await work();
  } finally {
    handlers = saved;
  }
}
