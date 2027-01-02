/** Remind: the use case, and the feature's entry point. */
import { now } from "#modules/core/api.ts";

import { mayRemind } from "./logic.ts";

export function remind(orderId: number): boolean {
  return orderId > 0 && mayRemind(now().getUTCHours());
}
