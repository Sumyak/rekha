/** The app's log, one JSON line each, with personal data masked (R-PII).
 *
 *     log.error({ err: error, orderId }, "The refund failed");
 *
 * Every line is masked however it was written: its message, its fields, and an error's text and stack. Log an id
 * rather than a person's details; this is the net under that, not the plan: it can't know a name or a street address
 * when it sees one. An error logged in a `catch` is passed as `err` (R-LOGS), which keeps its stack.
 */
import { pino } from "pino";

import { settings } from "#config/env.ts";

// The @ may be written as a web address carries it (%40, or %2540 when encoded twice).
const EMAIL = /(?<![\p{L}\p{N}_.%+-])(?:(?!%(?:25)?40)[\p{L}\p{N}_.%+-])+(?:@|%(?:25)?40)(?:[\p{L}\p{N}_-]+\.)+\p{L}{2,}/giu;
// +44 20 7946 0958, (415) 867-5309, 98765 43210, 9876543210. Dates, times and IP addresses don't match.
// Also after a line break that JSON wrote as \n.
const PHONE =
  /(?:(?<![\w.+-])|(?<=\\[nrt]))(?<!\d[ .-])(?:\+\d[\d ().-]{6,20}\d|(?:\(\d{2,5}\)\s?|\d{2,5}[ .-])\d{2,5}(?:[ .-]\d{2,5})?|\d{9,12})(?!\w)(?![ .-]\d)/g;

/** `text` with each email address and phone number replaced by [email] or [phone]. */
export function mask(text: string): string {
  return text.replace(EMAIL, "[email]").replace(PHONE, (found) => {
    const digits = found.replace(/\D/g, "").length;
    return digits >= 9 && digits <= 15 ? "[phone]" : found;
  });
}

export function masked(value: unknown, depth = 0): unknown {
  if (typeof value === "string") return mask(value);
  if (value === null || typeof value !== "object" || depth > 6) return value;
  if (value instanceof Date) return value.toISOString();
  if (value instanceof Error) {
    const { params, detail, where, query, ...more } = value as Error & Record<string, unknown>;
    // A failed query's message and stack repeat the values it was given, which can be anyone's details: its text without them.
    const text = params === undefined ? value.message : `Failed query: ${String(query)}`;
    const stack = params === undefined ? value.stack : value.stack?.replace(value.message, text);
    return masked({ ...more, type: value.name, message: text, stack, cause: value.cause }, depth + 1);
  }
  if (Array.isArray(value)) return value.map((item) => masked(item, depth + 1));
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, masked(item, depth + 1)]));
}

export const log = pino({
  level: settings.logLevel,
  base: null,
  serializers: { err: (error: unknown) => error }, // masked below, with its stack and its cause
  hooks: {
    logMethod(args, method) {
      const [first, ...rest] = args as unknown[];
      const fields = typeof first === "string" ? [mask(first)] : [masked(first instanceof Error ? { err: first } : first)];
      method.apply(this, [...fields, ...rest.map((item) => masked(item))] as unknown as Parameters<typeof method>);
    },
  },
});
