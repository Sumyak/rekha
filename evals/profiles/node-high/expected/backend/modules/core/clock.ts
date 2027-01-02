/** The one place that reads the clock (Rule R-CLOCK), so a test can move it: `vi.setSystemTime(...)`. */
import { settings } from "#config/env.ts";

export const now = (): Date => new Date();

/** Today's date in the product's time zone (TIME_ZONE), as 2027-01-31. */
export const today = (): string => dayOf(now());

/** The day a moment falls on in the product's time zone, as 2027-01-31. */
export const dayOf = (moment: Date): string =>
  new Intl.DateTimeFormat("en-CA", { timeZone: settings.timeZone, dateStyle: "short" }).format(moment);
