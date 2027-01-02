/** A made-up AI job for the module's own tests: `sum_up`, in a folder of its own. Written by Rekha. */
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

import { onTestFinished } from "vitest";
import { z } from "zod";

import { type Db, unscoped } from "#modules/core/api.ts";
import { organisation } from "#tests/setup.ts";

import * as ai from "../api.ts";
import type { Shape } from "../provider.ts";
import { aiRuns, aiSpend } from "../tables.ts";
import { files } from "../versions.ts";

const LIVE = `
[jobs]
sum_up = 1

[settings.sum_up]
model = "model-a"
max_tokens = 500
backup = "model-b"

[prices.model-a]
input = 10.0
output = 100.0

[prices.model-b]
input = 1.0
output = 1.0

[limits]
usd_per_day = 5
keep_answers_days = 30
`;
export const Answer = z.strictObject({ summary: z.string(), urgent: z.boolean() });
export const FIND: ai.Tool = {
  name: "find_order",
  description: "Finds an order by its number.",
  arguments: z.strictObject({ number: z.int() }),
};

/** The job, for this test: its files are in `folder`, and `module` is its answers file. */
export function sumUp() {
  const folder = mkdtempSync(join(tmpdir(), "ai-"));
  const module: { Answer: Shape; example: object; tools?: ai.Tool[] } = {
    Answer,
    example: { summary: "Made up.", urgent: false },
  };
  const before = { ...files };
  onTestFinished(() => {
    Object.assign(files, before);
    rmSync(folder, { recursive: true });
  });
  Object.assign(files, { folder: pathToFileURL(`${folder}/`), answers: () => Promise.resolve(module) });
  const write = (name: string, text: string) => writeFileSync(join(folder, name), text);
  for (const name of ["prompts/sum_up", "answers", "eval_cases/files"]) mkdirSync(join(folder, name), { recursive: true });
  write("prompts/sum_up/v1.md", "Sum it up.\n");
  write("answers/sum_up_v1.ts", "// the shape\n");
  write("live.toml", LIVE);
  return {
    module,
    write,
    read: (name: string) => readFileSync(join(folder, name), "utf8"),
    /** live.toml, with something in it changed. */
    live: (old: string, changed: string) => write("live.toml", LIVE.replace(old, changed)),
  };
}

export const all = <T>(work: (db: Db) => Promise<T>) => unscoped("a test", work);
export const runs = () => all((db) => db.select().from(aiRuns).orderBy(aiRuns.id));
export const spend = async () => (await all((db) => db.select().from(aiSpend)))[0];

/** `ai.run` for one organisation: always the same one, within a test. */
export async function asker() {
  const organisationId = await organisation();
  return (text: string, options: object = {}, job = "sum_up") =>
    ai.run<z.infer<typeof Answer>>(job, text, { organisationId, ...options });
}
