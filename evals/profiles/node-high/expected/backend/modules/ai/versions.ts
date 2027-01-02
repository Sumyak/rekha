/** What each AI job runs: its live version, that version's prompt and answer shape, its settings, and the owner's limits.
 * All of it is files, so all of it is reviewed like code:
 *
 *     prompts/<job>/v<N>.md        the instructions
 *     answers/<job>_v<N>.ts        the shape of the answer, `Answer`, an `example` that fits it, and its `tools`
 *     eval_cases/<job>.json        the cases a version must pass
 *     evals/<job>/v<N>.json        the record `make ai-eval` writes (the ai-gate check reads it)
 *     live.toml                    which version is live, its settings, prices and limits
 *
 * Written by Rekha.
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";

import { parse } from "smol-toml";
import { z } from "zod";

import type { LiveSettings, Shape, Tool } from "./provider.ts";

interface Answers {
  Answer: Shape;
  example: object;
  tools?: Tool[];
}
/** Where the jobs' files are, and how an answers file is loaded. The module's own tests put a made-up job here. */
export const files = {
  folder: new URL("./", import.meta.url),
  answers: async (job: string, version: number): Promise<Answers> =>
    (await import(new URL(`answers/${job}_v${version}.ts`, files.folder).href)) as Answers,
};
export const read = (name: string): string => readFileSync(new URL(name, files.folder), "utf8");

/** The job has no live version, or its lines in live.toml can't be used. */
export class JobNotLive extends Error {}
/** The model answered, and the answer can't be used. `code` says why; the answer is never repeated. */
export class Unusable extends Error {
  readonly code: string;
  constructor(code: string) {
    super(code);
    this.code = code;
  }
}

/** Everything one version of a job runs with. */
export interface Version {
  job: string;
  number: number;
  prompt: string;
  shape: Shape;
  example: object;
  tools: Tool[];
  settings: LiveSettings;
  /** The same settings, on another model. */
  backup: LiveSettings | null;
  /** The settings as live.toml writes them, for the eval record. */
  written: Record<string, unknown>;
}

const whole = z.int().min(1);
const Settings = z.strictObject({
  model: z.string().min(1),
  max_tokens: whole,
  effort: z.string().optional(),
  temperature: z.number().optional(),
  send_contacts: z.boolean().default(false),
  max_chars: whole.default(100_000),
  max_tool_calls: whole.default(8),
  backup: z.string().min(1).optional(),
});
const Price = z.object({ input: z.number().min(0), output: z.number().min(0) });
const Limits = z.object({ usd_per_day: z.number(), keep_answers_days: z.int() });
type Table = Record<string, unknown>;
const live = (): { jobs?: Table; settings?: Table; prices?: Table; limits?: Table } => parse(read("live.toml"));

/** The made-up model of a job that isn't live yet, in a test: it costs nothing. */
const REHEARSED = "rehearsed";

/** The version of `job` that is live, with its settings. A name that isn't a job is a mistake in the code. `rehearsed` (a
 * test lined up answers): a job that isn't in live.toml yet runs at its newest version. */
export async function liveVersion(job: string, rehearsed = false): Promise<Version> {
  if (!/^[a-z][a-z0-9_]{0,63}$/.test(job) || !existsSync(new URL(`prompts/${job}/`, files.folder))) {
    throw new TypeError(
      `${JSON.stringify(job)} isn't an AI job. Fix: name a folder of backend/modules/ai/prompts/, like summarise_order.`,
    );
  }
  const { jobs, settings: all, prices } = live();
  const made = readdirSync(new URL(`prompts/${job}/`, files.folder)).flatMap((name) => /^v(\d+)\.md$/.exec(name)?.[1] ?? []);
  const rehearsal = rehearsed && jobs?.[job] === undefined && made.length > 0;
  const number = whole.safeParse(rehearsal ? Math.max(...made.map(Number)) : jobs?.[job]);
  if (!number.success) {
    throw new JobNotLive(`The AI job \`${job}\` has no live version. Fix: put it in live.toml, then make ai-eval.`);
  }
  const given = rehearsal ? { model: REHEARSED, max_tokens: 2000 } : (all?.[job] as Table | undefined);
  if (given?.model === undefined || given.max_tokens === undefined) {
    throw new JobNotLive(`The AI job \`${job}\` has no model and max_tokens in live.toml. Fix: write [settings.${job}].`);
  }
  const checked = Settings.safeParse(given);
  if (!checked.success) {
    const wrong = checked.error.issues.map((issue) => (issue.code === "unrecognized_keys" ? issue.keys : issue.path).join("."));
    throw new JobNotLive(`[settings.${job}] in live.toml has unusable lines: ${wrong.join(", ")}. Fix: correct them.`);
  }
  const { backup, ...settings } = checked.data;
  for (const model of [settings.model, backup]) {
    if (model !== undefined && model !== REHEARSED && !Price.safeParse(prices?.[model]).success) {
      throw new JobNotLive(`live.toml has no price for ${model}. Fix: write [prices."${model}"]: input and output.`);
    }
  }
  const { Answer, example, tools = [] } = await files.answers(job, number.data);
  const { backup: _, ...written } = given;
  return {
    job,
    number: number.data,
    prompt: read(`prompts/${job}/v${number.data}.md`),
    shape: Answer,
    example,
    tools,
    settings,
    backup: backup === undefined ? null : { ...settings, model: backup },
    written,
  };
}

export function limits(): { usdPerDay: number; keepAnswersDays: number } {
  const given = Limits.parse(live().limits);
  return { usdPerDay: given.usd_per_day, keepAnswersDays: given.keep_answers_days };
}

/** What a call cost, at live.toml's prices (USD for a million tokens). */
export function usd(model: string, tokensIn: number, tokensOut: number): number {
  if (model === REHEARSED) return 0;
  const price = Price.parse(live().prices?.[model]);
  return (tokensIn * price.input + tokensOut * price.output) / 1_000_000;
}

/** How many fields the objects in `value` have, and whether the database can keep it: every number finite, and no text
 * with a NUL or half a character. */
function look(value: unknown): { fields: number; finite: boolean; kept: boolean } {
  if (typeof value === "string") return { fields: 0, finite: true, kept: value.isWellFormed() && !value.includes("\0") };
  if (typeof value === "number") return { fields: 0, finite: Number.isFinite(value), kept: true };
  if (value === null || typeof value !== "object") return { fields: 0, finite: true, kept: true };
  const names = Array.isArray(value) ? [] : Object.keys(value);
  const parts = [...names, ...(Object.values(value) as unknown[])].map(look);
  return {
    fields: names.length + parts.reduce((sum, part) => sum + part.fields, 0),
    finite: parts.every(({ finite }) => finite),
    kept: parts.every(({ kept }) => kept),
  };
}

/** The model's text as the job's answer, or `Unusable`: JSON and nothing around it (one code fence is fine), no key twice,
 * nothing the database can't keep, every field there and of its own type, no field the shape doesn't name. `written` is
 * it as the model wrote it, so it can be read again; `answer` is it as the shape gives it. */
export function readAnswer(text: string, shape: Shape): { answer: Record<string, unknown>; written: unknown } {
  const body = /^\s*```(?:json)?\s*\n([^]*)\n\s*```\s*$/.exec(text)?.[1] ?? text;
  let written: unknown;
  let found: ReturnType<typeof look>;
  try {
    written = JSON.parse(body);
    found = look(written);
  } catch {
    throw new Unusable("not_json");
  }
  // JSON.parse keeps the last of two fields with one name: then the text names more than the value has.
  const named = Array.from(body.matchAll(/"(?:[^"\\]|\\.)*"(\s*:)?/g)).filter(([, colon]) => colon).length;
  if (named !== found.fields || !found.finite) throw new Unusable("not_json");
  if (!found.kept) throw new Unusable("odd_characters");
  const checked = shape.safeParse(written);
  if (!checked.success) throw new Unusable("wrong_shape");
  return { answer: checked.data, written };
}
