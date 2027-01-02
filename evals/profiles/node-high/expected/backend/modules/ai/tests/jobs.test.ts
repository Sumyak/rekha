/** Every AI job of this product, checked without asking a provider: each version's example fits its own shape, each eval
 * case can be run, and what live.toml says can be used. Written by Rekha. */
import { readdirSync } from "node:fs";

import { expect, test } from "vitest";

import { loadCases } from "../evaluate.ts";
import { files, JobNotLive, limits, liveVersion, readAnswer } from "../versions.ts";

const versions = readdirSync(new URL("answers/", files.folder)).flatMap((name) => {
  const [, job, number] = /^([a-z0-9_]+)_v(\d+)\.ts$/.exec(name) ?? [];
  return job ? [{ job, number: Number(number) }] : [];
});
const newest = Map.groupBy(versions, ({ job }) => job);

test("each version's example fits its shape", async () => {
  for (const { job, number } of versions) {
    const { Answer, example } = await files.answers(job, number);
    expect(() => readAnswer(JSON.stringify(example), Answer), `${job} v${number}`).not.toThrow();
  }
});

test("the eval cases can be run, against the version that is live or the newest one", async () => {
  for (const [job, all] of newest) {
    const found = await liveVersion(job).catch(async (error: unknown) => {
      if (!(error instanceof JobNotLive)) throw error;
      const { Answer: shape, tools = [] } = await files.answers(job, Math.max(...all.map(({ number }) => number)));
      return { shape, tools };
    });
    expect(() => loadCases(job, found.shape, found.tools)).not.toThrow();
  }
});

test("the owner's limits can be read", () => {
  expect(limits().usdPerDay).toBeGreaterThan(0);
  expect(limits().keepAnswersDays).toBeGreaterThanOrEqual(1);
});
