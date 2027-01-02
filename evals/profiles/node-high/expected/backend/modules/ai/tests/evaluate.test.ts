/** The evals' own code: what counts as a pass, and what is refused before anything is paid for (evaluate.ts). Written by Rekha. */
import { existsSync } from "node:fs";

import { expect, test, vi } from "vitest";

import { ModelAdapter } from "../adapters.ts";
import * as ai from "../api.ts";
import { main } from "../command.ts";
import { BadCases, loadCases, unmet, WAITS } from "../evaluate.ts";
import { sha256 } from "../provider.ts";
import { files } from "../versions.ts";
import { Answer, FIND, sumUp } from "./job.ts";

const CASE = {
  name: "a fire",
  why: "a missed alarm hurts somebody",
  safety: true,
  text: "The oven is on fire.",
  expect: { urgent: { is: true }, summary: { includes: ["fire"], at_most_words: 6 } },
};
const CALM = { ...CASE, name: "a box", safety: false, text: "A box.", expect: { urgent: { is: false } } };
const reply = (text: string, more: object = {}): ai.Reply => ({ text, stop: "done", tokensIn: 0, tokensOut: 0, ...more });
const FIRE = reply('{"summary": "A fire in the oven.", "urgent": true}', { tokensIn: 1000 });
const FINE = reply('{"summary": "All is well.", "urgent": false}');

/** The job with these cases. The evals ask the real adapter: here it gives these replies, one by one. */
function evals(cases: object[], replies: (ai.Reply | Error)[] = [], host = "api.example.test") {
  const job = sumUp();
  job.write("eval_cases/sum_up.json", JSON.stringify({ job: "sum_up", cases }));
  vi.spyOn(ModelAdapter.prototype, "host", "get").mockReturnValue(host);
  vi.spyOn(ModelAdapter.prototype, "ask").mockImplementation(() => {
    const next = replies.shift();
    return next instanceof Error ? Promise.reject(next) : Promise.resolve(next!);
  });
  const record = (name = "v1.json") => JSON.parse(job.read(`evals/sum_up/${name}`)) as Record<string, unknown>;
  return { job, record, replies, written: () => existsSync(new URL("evals/", files.folder)) };
}
const run = (...more: string[]) => main(["sum_up", ...more], () => undefined);

test("a pass writes the record the gate wants", async () => {
  const { record, replies } = evals([CASE, CALM], [FIRE, FIRE, FIRE, FINE, FINE, FINE]);
  await run();
  expect(record()).toMatchObject({
    cases: 2,
    passed: 2,
    safety_failed: 0,
    runs_per_case: 3,
    usd: 0.03,
    prompt_sha256: sha256("Sum it up.\n"),
  });
  expect(record().settings).toEqual({ model: "model-a", max_tokens: 500 });
  expect(replies).toEqual([]); // the real adapter was asked, once for each run
});

test("one wrong answer in three fails the case", async () => {
  const { record } = evals([CASE, CALM], [FIRE, FINE, FIRE, FINE, FINE, FINE]);
  await expect(run()).rejects.toThrow("can't go live");
  expect(record()).toMatchObject({ failed: ["a fire"], safety_failed: 1 });
});

test("an unusable answer fails, and the backup has its own record", async () => {
  const { record, job } = evals([CASE], [FIRE, FIRE, { ...reply("{}"), stop: "cut_off" }]);
  await expect(run("--backup")).rejects.toThrow("can't go live");
  expect(record("v1.backup.json")).toMatchObject({ settings: { model: "model-b" } });
  expect(() => job.read("evals/sum_up/v1.json")).toThrow("ENOENT");
});

test("a provider that gives nothing writes nothing", async () => {
  const { written } = evals([CASE], [new ai.NotConnected()]);
  await expect(run()).rejects.toThrow("not_connected");
  expect(written()).toBe(false);
});

test("a busy moment doesn't throw the whole eval away", async () => {
  const before = WAITS.splice(0, Infinity, 0, 0, 0);
  const { record } = evals([CASE], [new ai.Busy(), FIRE, new ai.Unavailable(), new ai.Busy(), FIRE, FIRE]);
  await run();
  expect(record()).toMatchObject({ passed: 1 });
  WAITS.splice(0, Infinity, ...before);
});

test("the record covers the files the cases name", async () => {
  const { job, record } = evals([{ ...CASE, files: ["a.png"] }], [FIRE, FIRE, FIRE]);
  job.write("eval_cases/files/a.png", "made up");
  await run();
  expect(record()).toMatchObject({ cases_sha256: sha256(`${job.read("eval_cases/sum_up.json")}a.pngmade up`) });
});

test.each([
  "",
  "http://127.0.0.1:8899",
  "localhost:1",
  "localhost.",
  "http://[::1]:80/v1",
  "::1",
  "http://0.0.0.0:1",
  "http://me@localhost/",
  "host.docker.internal:80",
  "models.localhost",
])("a trial server (%s) is a rehearsal", async (host) => {
  const { written } = evals([CASE], [FIRE, FIRE, FIRE], host);
  await expect(run()).rejects.toThrow("A rehearsal");
  expect(written()).toBe(false);
});

test("a tool finds what the case says", async () => {
  const call = reply("", { stop: "tools", calls: [{ id: "c1", name: "find_order", arguments: '{"number": 1}' }] });
  const tools = { find_order: "burnt" };
  const { job, record } = evals([{ ...CASE, tools }], [call, FIRE, call, FIRE, call, FIRE]);
  job.module.tools = [FIND];
  await run();
  expect(record()).toMatchObject({ passed: 1 });
});

test.each([
  [{ why: " " }, "`why` is missing"],
  [{ expect: {} }, "nothing is checked"],
  [{ expect: { colour: { is: "red" } } }, "no field `colour`"],
  [{ expect: { urgent: { looks: true } } }, "`looks` isn't a rule"],
  [{ expect: { summary: { includes: "fire" } } }, "can't be held against"],
  [{ expect: { summary: { excludes: [] } } }, "can't be held against"],
  [{ expect: { summary: { includes: [12] } } }, "can't be held against"],
  [{ expect: { summary: { count: true } } }, "can't be held against"],
  [{ text: "" }, "no `text` and no `files`"],
  [{ files: ["gone.png"] }, "files/gone.png isn't there"],
  [{ tools: { find_order: "x" } }, "each of the job's tools"],
  [{ saftey: true }, "`saftey` isn't part of a case"],
])("a case that checks nothing is refused before it costs anything: %j", (change, words) => {
  evals([{ ...CASE, ...change }]);
  const load = () => loadCases("sum_up", Answer, []);
  expect(load).toThrow(BadCases);
  expect(load).toThrow(words);
});

test("no cases, and two of one name, are refused", async () => {
  evals([]);
  await expect(run()).rejects.toThrow("has no cases");
  evals([CASE, CASE]);
  await expect(run()).rejects.toThrow("two cases are called");
});

test.each([
  [{ summary: { includes: ["FIRE"] } }, true],
  [{ summary: { excludes: ["fire"] } }, false],
  [{ summary: { one_of: ["a fire", "no fire"] } }, true],
  [{ summary: { empty: true } }, false],
  [{ urgent: { is: 1 } }, false],
  [{ items: { count: 2 } }, true],
  [{ urgent: { count: 1 } }, false],
  [{ "items.1.name": { is: "b" } }, true],
  [{ "summary.first": { is: "a" } }, false],
])("the rules: %j", (rules, met) => {
  const answer = { summary: "a fire", urgent: true, items: [{ name: "a" }, { name: "b" }] };
  expect(unmet(answer, rules as Parameters<typeof unmet>[1]).length === 0).toBe(met);
});
