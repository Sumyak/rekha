/** Remind: the rules, as pure functions. No database, clock, network or environment in this file. */

/** No reminder after 9 pm, in the product's time zone. */
export const mayRemind = (hour: number): boolean => hour < 21;
