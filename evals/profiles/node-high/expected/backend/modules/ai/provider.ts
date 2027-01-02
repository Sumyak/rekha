/** What goes to an AI provider and what comes back, the same whichever provider it is.
 *
 * `adapters.ts` turns a `Question` into the provider's request and its response into a `Reply`, and throws one of the
 * errors below. Everything else (which version is live, the check of the answer, tries, the backup model, the record, the
 * limits) is done around it, in `runs.ts`. Written by Rekha.
 */
import { createHash } from "node:crypto";

import { z } from "zod";

import { type Db, log, mask } from "#modules/core/api.ts";

const TOOL_RESULT_CHARS = 20_000;

/** The provider gave no answer. Throw one of the four below, never with the text that was sent. */
export abstract class ProviderError extends Error {
  abstract readonly code: string;
}
/** No provider is connected here, or it has no key. */
export class NotConnected extends ProviderError {
  readonly code = "not_connected";
}
/** Too many requests, or the provider is overloaded (429, 529): the backup model is asked at once. */
export class Busy extends ProviderError {
  readonly code = "busy";
}
/** A time-out, a lost connection or the provider's own error (5xx): asked again, then the backup model. */
export class Unavailable extends ProviderError {
  readonly code = "unavailable";
}
/** The provider rejects the request itself (400, 401, 403, 404): asking again changes nothing. */
export class RefusedRequest extends ProviderError {
  readonly code = "refused_request";
}

/** The shape of a job's answer: a `z.strictObject({...})`, every field named and nothing extra. */
export type Shape = z.ZodObject;

/** What a job runs at: live.toml's `[settings.<job>]`, the settings its evals passed at. */
export interface LiveSettings {
  model: string;
  max_tokens: number;
  effort?: string | undefined;
  /** Many models refuse it: leave it out for those. */
  temperature?: number | undefined;
  /** Email addresses and phone numbers are masked unless a job needs them. */
  send_contacts: boolean;
  max_chars: number;
  max_tool_calls: number;
}

/** A picture, a PDF or a recording that goes with the text. Only its checksum is kept in the record. */
export interface InputFile {
  name: string;
  mediaType: string;
  data: Uint8Array;
}
export const sha256 = (data: string | Uint8Array): string => createHash("sha256").update(data).digest("hex");

/** About the most a file is read as: a picture by its kind, the rest by its size, a PDF by its pages too. */
export function mostTokens({ mediaType, data }: InputFile): number {
  if (mediaType.startsWith("image/")) return 6000;
  const text = mediaType === "application/pdf" ? Buffer.from(data).toString("latin1") : "";
  const pages = Array.from(text.matchAll(/\/Count\s+(\d{1,6})/g), ([, count]) => Number(count));
  return Math.max(6000, Math.floor(data.length / 60), 3000 * Math.min(Math.max(0, ...pages), 1000));
}

/** Something the model may look up while it answers, as the model is told about it. It is part of the version, in `tools`
 * of its answers file, so its evals cover it. The function behind it comes with the call (`Finders`). */
export interface Tool {
  name: string;
  description: string;
  arguments: Shape;
}
/** The function behind each tool, by its name. It gets a `db` that refuses every change, and the arguments as the tool's
 * shape checked them, and gives text, or data that can be written as JSON. It must not send anything either: an answer is
 * a proposal, and code acts on it. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- each tool's arguments are its own shape's
export type Finders = Record<string, (db: Db, given: any) => unknown>;
/** Runs a tool's function with the `db` it may read. */
export type Look = (find: (db: Db) => Promise<string>) => Promise<string>;

export interface ToolCall {
  id: string;
  name: string;
  /** JSON, as the model wrote it. */
  arguments: string;
}
export interface ToolResult {
  id: string;
  text: string;
  failed: boolean;
}

/** One response. `stop`: `done`; `tools` (it asks for `calls`); `cut_off` (it reached max_tokens); `refused` (the model
 * declined). `raw` is the provider's own message, given back as it was in `Turn`. */
export interface Reply {
  text: string;
  stop: "done" | "tools" | "cut_off" | "refused";
  tokensIn: number;
  tokensOut: number;
  calls?: ToolCall[];
  raw?: unknown;
}
/** An earlier response that asked for tools, and what they gave. */
export interface Turn {
  reply: Reply;
  results: ToolResult[];
}
/** One request: the prompt is the instructions, `text` and `files` are the material to work on. */
export interface Question {
  prompt: string;
  text: string;
  settings: LiveSettings;
  /** The answer's JSON schema, for a provider that can hold its model to one. */
  schema: object;
  /** A made-up answer that fits, which the fake model gives. */
  example: object;
  files: InputFile[];
  tools: Tool[];
  turns: Turn[];
}

export const schemaOf = (shape: Shape): object => z.toJSONSchema(shape, { io: "input" });

/** An error for the log: its type and the line, never its message, which may repeat a customer's words. */
export function whereItFailed(error: unknown): string {
  if (!(error instanceof Error)) return typeof error;
  const at = error.stack?.split("\n").find((line) => /^\s+at /.test(line)) ?? "";
  return `${error.name}${at && ` ${at.trim()}`}`;
}

/** Run one tool the model asked for. What goes wrong is told to the model in a few plain words. */
export async function useTool(
  call: ToolCall,
  { tools, finders, look, sendContacts }: { tools: Tool[]; finders: Finders; look: Look; sendContacts: boolean },
): Promise<ToolResult> {
  const { id } = call;
  const tool = tools.find(({ name }) => name === call.name);
  const find = tool && finders[tool.name];
  if (!find) return { id, text: "There is no such tool.", failed: true };
  let given: unknown;
  try {
    given = JSON.parse(call.arguments || "{}");
  } catch {
    given = undefined;
  }
  const checked = tool.arguments.safeParse(given);
  if (!checked.success) {
    const wrong = new Set(checked.error.issues.map(({ path }) => path.join(".") || "the whole"));
    return { id, text: `The arguments don't fit the tool: ${[...wrong].sort().join(", ")}.`, failed: true };
  }
  let text = "";
  let failure = "";
  try {
    text = await look(async (db) => {
      const found = await find(db, checked.data);
      return typeof found === "string" ? found : JSON.stringify(found ?? null);
    });
  } catch (error) {
    failure = whereItFailed(error); // the model gets no details and the run goes on
  }
  if (failure) {
    log.warn({ tool: tool.name, failure }, "An AI tool failed");
    return { id, text: "The tool failed.", failed: true };
  }
  if (text.length > TOOL_RESULT_CHARS) text = `${text.slice(0, TOOL_RESULT_CHARS)}\n[cut: the rest is left out]`;
  return { id, text: sendContacts ? text : mask(text), failed: false };
}
