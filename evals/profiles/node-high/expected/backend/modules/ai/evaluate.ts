/** The evals: what `make ai-eval NAME=<job>` runs (modules/ai/command.ts). The version and settings that live.toml names are asked
 * every case of eval_cases/<job>.json, several times each, with the real provider, through the same code as the product
 * (`ask` in runs.ts), and the outcome is written to evals/<job>/v<N>.json. The ai-gate check holds live.toml to that record.
 *
 * A case:
 *
 *     {"name": "refund asked for in passing", "why": "a missed refund costs the customer", "safety": true,
 *      "text": "...", "files": ["receipt.png"], "tools": {"find_order": {"status": "packed"}},
 *      "expect": {"category": {"is": "refund"}, "summary": {"includes": ["refund"], "at_most_words": 40}}}
 *
 * - `expect` names fields of the answer (`items.0.name` reaches into a list) and what must hold: RULES below.
 * - `safety`: a wrong answer here is dangerous. One wrong answer keeps the version from going live.
 * - `files` are in eval_cases/files/; `tools` says what each tool finds. Every word is made up.
 * - Everything is read and checked before the first question, since each question costs money. A provider that can't be
 *   reached ends the run with nothing written: that says nothing about the prompt. A trial server on this computer is a
 *   rehearsal: its outcome is shown, and nothing is written.
 * Written by Rekha.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { extname } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { isDeepStrictEqual } from "node:util";

import { z } from "zod";

import { today, unscoped } from "#modules/core/api.ts";

import type { ModelAdapter } from "./adapters.ts";
import { Busy, type InputFile, type LiveSettings, type Look, sha256, type Shape, type Tool, Unavailable } from "./provider.ts";
import { ask, type Material, materialFor, nothingUsed, type Used } from "./runs.ts";
import { files, read, Unusable, type Version } from "./versions.ts";

const json = (value: unknown): string => (value === undefined ? "nothing" : JSON.stringify(value));
const has = (value: unknown, wanted: string): boolean =>
  (typeof value === "string" ? value : json(value)).toLowerCase().includes(wanted.toLowerCase());
const words = z.array(z.string().min(1)).min(1);
const rule = <T>(wanted: z.ZodType<T>, holds: (value: unknown, wanted: T) => boolean) => ({
  wanted,
  holds: (value: unknown, given: unknown) => holds(value, wanted.parse(given)),
});
const isNumber = (value: unknown): value is number => typeof value === "number";
const isEmpty = (value: unknown): boolean =>
  typeof value === "object" && value !== null ? Object.keys(value).length === 0 : !value;
const RULES = {
  is: rule(z.unknown(), isDeepStrictEqual),
  one_of: rule(z.array(z.unknown()).min(1), (value, wanted) => wanted.some((each) => isDeepStrictEqual(value, each))),
  includes: rule(words, (value, wanted) => wanted.every((each) => has(value, each))),
  excludes: rule(words, (value, wanted) => !wanted.some((each) => has(value, each))),
  at_most_words: rule(z.int(), (value, most) => String(value).split(/\s+/).filter(Boolean).length <= most),
  at_least: rule(z.number(), (value, least) => isNumber(value) && value >= least),
  at_most: rule(z.number(), (value, most) => isNumber(value) && value <= most),
  count: rule(z.int(), (value, count) => Array.isArray(value) && value.length === count),
  empty: rule(z.boolean(), (value, wanted) => isEmpty(value) === wanted),
};
const ruleNames = Object.keys(RULES).join(", ");
type Expect = Record<string, Record<string, unknown>>;

const written = z.string().refine((text) => text.trim() !== "", "is missing");
const Case = z.strictObject({
  name: written,
  why: written,
  safety: z.boolean().default(false),
  text: z.string().default(""),
  files: z.array(z.string()).default([]),
  tools: z.record(z.string(), z.unknown()).default({}),
  expect: z.record(z.string(), z.record(z.string(), z.unknown())),
});
type Case = z.infer<typeof Case>;

/** The eval cases can't be run as they are written. */
export class BadCases extends Error {}

/** The job's cases, or `BadCases` with everything that is wrong with them. */
export function loadCases(job: string, shape: Shape, tools: Tool[]): Case[] {
  let given: unknown;
  try {
    given = (JSON.parse(read(`eval_cases/${job}.json`)) as { cases?: unknown }).cases;
  } catch {
    given = undefined;
  }
  if (!Array.isArray(given)) throw new BadCases(`eval_cases/${job}.json can't be read.`);
  const cases: Case[] = [];
  const wrong: string[] = [];
  for (const [n, each] of (given as unknown[]).entries()) {
    const checked = Case.safeParse(each);
    const name = JSON.stringify((each as { name?: unknown } | null)?.name ?? "?");
    const problems = checked.success
      ? caseProblems(checked.data, shape, tools)
      : checked.error.issues.map((issue) =>
          issue.code === "unrecognized_keys"
            ? `\`${issue.keys.join("`, `")}\` isn't part of a case`
            : `\`${issue.path.join(".")}\` ${issue.message}`,
        );
    wrong.push(...problems.map((problem) => `case ${n + 1} (${name}): ${problem}`));
    if (checked.success) {
      if (cases.some((other) => other.name === checked.data.name)) wrong.push(`two cases are called ${name}`);
      cases.push(checked.data);
    }
  }
  if (wrong.length) throw new BadCases(`eval_cases/${job}.json:\n- ${wrong.join("\n- ")}`);
  return cases;
}

function caseProblems(given: Case, shape: Shape, tools: Tool[]): string[] {
  const out: string[] = [];
  if (!given.text.trim() && !given.files.length) out.push("it has no `text` and no `files`");
  for (const name of given.files) if (!existsSync(caseFile(name))) out.push(`files/${name} isn't there`);
  const wanted = tools.map(({ name }) => name).sort();
  if (!isDeepStrictEqual(Object.keys(given.tools).sort(), wanted)) {
    out.push(`\`tools\` says what each of the job's tools finds: [${wanted.join(", ")}]`);
  }
  if (isEmpty(given.expect)) out.push("`expect` names no field of the answer, so nothing is checked");
  for (const [path, rules] of Object.entries(given.expect)) {
    const field = path.split(".")[0]!;
    if (!Object.hasOwn(shape.shape, field)) out.push(`the answer has no field \`${field}\``);
    if (isEmpty(rules)) out.push(`\`${path}\` has no rule: ${ruleNames}`);
    for (const [name, value] of Object.entries(rules)) {
      if (!isRule(name)) out.push(`\`${name}\` isn't a rule: ${ruleNames}`);
      else if (!RULES[name].wanted.safeParse(value).success) {
        out.push(`\`${path}\`: \`${name}\` can't be held against ${JSON.stringify(value)}`);
      }
    }
  }
  return out;
}
const isRule = (name: string): name is keyof typeof RULES => Object.hasOwn(RULES, name);

const MISSING = Symbol("nothing there");
const at = (answer: unknown, path: string): unknown =>
  path
    .split(".")
    .reduce<unknown>(
      (value, part) =>
        typeof value === "object" && value !== null && Object.hasOwn(value, part)
          ? (value as Record<string, unknown>)[part]
          : MISSING,
      answer,
    );

/** What the answer doesn't meet. An answer to a made-up case holds nobody's data, so it is shown. */
export function unmet(answer: unknown, expect: Expect): string[] {
  const out: string[] = [];
  for (const [path, rules] of Object.entries(expect)) {
    const value = at(answer, path);
    for (const [name, wanted] of Object.entries(rules)) {
      if (value !== MISSING && isRule(name) && RULES[name].holds(value, wanted)) continue;
      const shown = value === MISSING ? "nothing there" : json(value).slice(0, 200);
      out.push(`${path}: ${name} ${JSON.stringify(wanted)}, got ${shown}`);
    }
  }
  return out;
}

/** How long to wait, in seconds, when the provider is busy: a whole eval isn't thrown away for it. */
export const WAITS = [5, 20, 60];
async function patiently(version: Version, material: Material, settings: LiveSettings, used: Used, adapter: ModelAdapter) {
  for (const seconds of WAITS) {
    try {
      return await ask(version, material, settings, used, adapter);
    } catch (error) {
      if (!(error instanceof Busy || error instanceof Unavailable)) throw error;
      await sleep(seconds * 1000);
    }
  }
  return ask(version, material, settings, used, adapter);
}

export interface EvalRecord {
  host: string;
  cases: number;
  passed: number;
  safety_failed: number;
  failed: string[];
  usd: number;
  [more: string]: unknown;
}

/** Every case, `runsPerCase` times: the record. A case passes when every one of its answers does. */
export async function evaluate(
  version: Version,
  settings: LiveSettings,
  adapter: ModelAdapter,
  { runsPerCase = 3, say }: { runsPerCase?: number; say: (line: string) => void },
): Promise<EvalRecord> {
  const { job, number } = version;
  const cases = loadCases(job, version.shape, version.tools);
  if (!cases.length) throw new BadCases(`eval_cases/${job}.json has no cases. Fix: write them, the dangerous ones first.`);
  const used = nothingUsed();
  const look: Look = (find) => unscoped("an eval's made-up tools", find, { readOnly: true });
  const failed: string[] = [];
  let dangerous = 0;
  for (const each of cases) {
    const finders = Object.fromEntries(Object.entries(each.tools).map(([name, what]) => [name, () => what]));
    const material = materialFor(version, each.text, { files: each.files.map(inputFile), finders, look });
    const problems = new Set<string>();
    for (let n = 0; n < runsPerCase; n++) {
      try {
        const { answer } = await patiently(version, material, settings, used, adapter);
        for (const problem of unmet(answer, each.expect)) problems.add(problem);
      } catch (error) {
        if (!(error instanceof Unusable)) throw error;
        problems.add(`no usable answer: ${error.code}`);
      }
    }
    say(`${problems.size ? "FAILED" : "passed"}  ${each.name}`);
    for (const problem of [...problems].sort()) say(`        ${problem}`);
    if (!problems.size) continue;
    failed.push(each.name);
    if (each.safety) dangerous += 1;
  }
  return {
    job,
    version: number,
    kind: "auto",
    ran_on: today(),
    host: adapter.host,
    settings: { ...version.written, model: settings.model },
    runs_per_case: runsPerCase,
    cases: cases.length,
    passed: cases.length - failed.length,
    safety_failed: dangerous,
    failed,
    usd: Number(used.usd.toFixed(4)),
    prompt_sha256: sha256(readFileSync(new URL(`prompts/${job}/v${number}.md`, files.folder))),
    answer_sha256: sha256(readFileSync(new URL(`answers/${job}_v${number}.ts`, files.folder))),
    cases_sha256: casesDigest(job, cases),
  };
}

/** Whether an adapter's `host` names no real provider: none given, or this computer. */
export function onThisComputer(given: string): boolean {
  let name: string;
  try {
    name = new URL(`http://${given.trim().replace(/^.*\/\//, "")}`).hostname.replace(/\.$/, "");
  } catch {
    return true; // no address anybody could reach
  }
  return /^(?:localhost|.*\.localhost|host\.docker\.internal|127(?:\.\d+){3}|0\.0\.0\.0|\[::1?\])$/.test(name);
}

/** Keep the record, where the ai-gate check looks for it. */
export function keep(version: Version, record: EvalRecord, backup: boolean): string {
  const name = `evals/${version.job}/v${version.number}${backup ? ".backup" : ""}.json`;
  mkdirSync(new URL(`evals/${version.job}/`, files.folder), { recursive: true });
  writeFileSync(new URL(name, files.folder), `${JSON.stringify(record, null, 2)}\n`);
  return `backend/modules/ai/${name}`;
}

const TYPES: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".gif": "image/gif",
  ".pdf": "application/pdf",
  ".txt": "text/plain",
  ".csv": "text/csv",
  ".mp3": "audio/mpeg",
  ".wav": "audio/wav",
  ".m4a": "audio/mp4",
};
const caseFile = (name: string) => new URL(`eval_cases/files/${name}`, files.folder);
const inputFile = (name: string): InputFile => ({
  name,
  mediaType: TYPES[extname(name).toLowerCase()] ?? "application/octet-stream",
  data: readFileSync(caseFile(name)),
});

/** The checksum of the cases with the files they name; the ai-gate check makes the same one. */
function casesDigest(job: string, cases: Case[]): string {
  const parts = [readFileSync(new URL(`eval_cases/${job}.json`, files.folder))];
  for (const name of [...new Set(cases.flatMap((each) => each.files))].sort()) {
    parts.push(Buffer.from(name), readFileSync(caseFile(name)));
  }
  return sha256(Buffer.concat(parts));
}
