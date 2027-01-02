/** Cancel order: the rules, as pure functions. No database, clock, network or environment in this file. */

/** Why an order with this status can't be cancelled; undefined when it can. Only an open one can. */
export const whyNot = (status: string): string | undefined =>
  status === "open" ? undefined : `Only an open order can be cancelled, and this one is ${status}.`;
