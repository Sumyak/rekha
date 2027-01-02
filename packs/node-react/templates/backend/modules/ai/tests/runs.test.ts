/** What `ai.run` holds, whatever the provider does (runs.ts). Written by Rekha. */
import { sql } from "drizzle-orm";
import { expect, test, vi } from "vitest";
import { z } from "zod";

import { log, now, today } from "#modules/core/api.ts";

import { FakeModelAdapter, ModelAdapter } from "../adapters.ts";
import * as ai from "../api.ts";
import { type Finders, mostTokens } from "../provider.ts";
import { ask, emptyOldAnswers, materialFor, nothingUsed } from "../runs.ts";
import { aiRuns, aiSpend } from "../tables.ts";
import { liveVersion } from "../versions.ts";
import { all, asker, FIND, runs, spend, sumUp } from "./job.ts";

const DAY = 24 * 60 * 60 * 1000;
const GOOD = { summary: "Two boxes, packed.", urgent: true };
const reply = (more: object): ai.Reply => ({ text: JSON.stringify(GOOD), stop: "done", tokensIn: 0, tokensOut: 0, ...more });
const call = (args: string, name = "find_order") =>
  reply({ text: "", stop: "tools", calls: [{ id: "c1", name, arguments: args }], raw: { kept: 1 } });
const CALL = call('{"number": 12}');
const models = (asked: ai.Question[]) => asked.map(({ settings }) => settings.model);
/** Everything that is logged while the test runs. */
const logged = () => {
  const lines: unknown[] = [];
  for (const level of ["debug", "info", "warn", "error"] as const) {
    vi.spyOn(log, level).mockImplementation((...given: unknown[]) => void lines.push(given));
  }
  return () => JSON.stringify(lines, (_, value: unknown) => (value instanceof Error ? value.stack : value));
};

test("an answer that fits comes back and is recorded", async () => {
  sumUp();
  const run = await asker();
  const asked = ai.scripted(reply({ tokensIn: 1000, tokensOut: 100 }));
  const result = await run("Order 12 is packed.", { about: "orders:12" });
  const [row] = await runs();
  expect(result).toEqual({ answer: GOOD, runId: row!.id });
  // at live.toml's prices
  const cost = { tokensIn: 1000, tokensOut: 100, usd: 0.02 };
  expect(row).toMatchObject({
    job: "sum_up",
    version: 1,
    status: "answered",
    model: "model-a",
    asked: 1,
    about: "orders:12",
    ...cost,
  });
  expect((await spend())!.usd).toBeCloseTo(0.02);
  expect(asked[0]).toMatchObject({ prompt: "Sum it up.\n", settings: { max_tokens: 500 } });
  expect(asked[0]!.schema).toHaveProperty("properties.urgent");
});

test("the example answers when nothing is lined up", async () => {
  sumUp();
  expect(await (await asker())("Order 12.")).toMatchObject({ answer: { summary: "Made up." } });
});

test.each([
  "Sure! Here you go: {}",
  '{"summary": "x"}',
  '{"summary": "x", "urgent": "yes"}',
  '{"summary": "x", "urgent": true, "refund": 100}',
  '{"summary": "x", "urgent": true, "urgent": false}',
  '{"summary": NaN, "urgent": true}',
  '{"summary": 1e999, "urgent": true}',
  '{"summary": "a\\u0000b", "urgent": true}', // Postgres can't keep these two
  '{"summary": "a\\ud800b", "urgent": true}',
  "",
  reply({ stop: "cut_off" }),
  reply({ stop: "refused" }),
  reply({ stop: "a stop nobody ever heard of, and a very long one".repeat(3) }),
])("an answer that doesn't fit never reaches the caller: %j", async (bad) => {
  sumUp();
  const run = await asker();
  const asked = ai.scripted(bad, bad, bad, bad);
  expect(await run("Order 12.")).toMatchObject({ fallback: "unusable" });
  expect(models(asked)).toEqual(["model-a", "model-a", "model-b", "model-b"]);
  const [row] = await runs();
  expect(row).toMatchObject({ status: "failed", answer: null });
  expect(row!.reason).not.toBe("");
});

test("an answer in a code fence is read, and one that holds JSON in its words", async () => {
  sumUp();
  const run = await asker();
  ai.scripted(`\`\`\`json\n${JSON.stringify(GOOD)}\n\`\`\``, { summary: 'They wrote "total": 5, {"a": 1}', urgent: true });
  expect(await run("Order 12.")).toMatchObject({ answer: GOOD });
  expect(await run("Order 13.")).toMatchObject({ answer: { urgent: true } });
});

test.each([
  [[new ai.Busy()], ["model-a", "model-b"]], // no second knock on a busy door
  [[new ai.Unavailable()], ["model-a", "model-a"]],
  [
    [new ai.Unavailable(), new ai.Unavailable()],
    ["model-a", "model-a", "model-b"],
  ],
  [[new ai.RefusedRequest()], ["model-a", "model-b"]],
])("a provider in trouble is asked again, or the backup is: %j", async (errors, wanted) => {
  sumUp();
  const run = await asker();
  const asked = ai.scripted(...errors, GOOD);
  expect(await run("Order 12.")).toMatchObject({ answer: GOOD });
  expect(models(asked)).toEqual(wanted);
});

test("a dead provider is a fallback and not an error", async () => {
  sumUp();
  const run = await asker();
  const down = Array.from({ length: 4 }, () => new ai.Unavailable());
  ai.scripted(...down);
  expect(await run("Order 12.")).toMatchObject({ fallback: "unavailable" });
  ai.scripted(new ai.NotConnected());
  expect(await run("Order 13.")).toMatchObject({ fallback: "not_connected" });
  const lines = logged();
  ai.scripted(...Array.from({ length: 4 }, () => new RangeError("the provider's own error, with Order 14 in it")));
  expect(await run("Order 14.")).toMatchObject({ fallback: "unavailable" });
  expect((await runs()).at(-1)).toMatchObject({ reason: "RangeError" });
  expect(lines()).toContain("RangeError");
  expect(lines()).not.toContain("Order 14");
});

test("an adapter that can't be made is a fallback", async () => {
  sumUp();
  const run = await asker();
  const lines = logged();
  vi.spyOn(ModelAdapter, "build").mockImplementation(() => {
    throw new Error("bad key sk-made-up");
  });
  expect(await run("Order 12.")).toEqual({ fallback: "unavailable", runId: null });
  expect(lines()).not.toContain("sk-made-up");
});

test.each([-5, 10 ** 12, NaN])("an odd number of tokens (%d) never throws or gives money back", async (tokensIn) => {
  sumUp();
  const run = await asker();
  ai.scripted(reply({ tokensIn }));
  await run("Order 12.");
  const [row] = await runs();
  expect(row!.finishedAt).not.toBeNull();
  expect((await spend())!.usd).toBeGreaterThanOrEqual(0);
});

test("a job that isn't live, or has nothing to read, asks nobody", async () => {
  const job = sumUp();
  const run = await asker();
  const asked = ai.scripted();
  expect(await run("  ")).toMatchObject({ fallback: "no_input" });
  expect(await run("x".repeat(100_001))).toMatchObject({ fallback: "too_long" });
  for (const [old, changed] of [
    ["sum_up = 1", 'sum_up = "1"'],
    ["max_tokens = 500", 'max_tokens = 500\ntools = ["find_order"]'],
    ["max_tokens = 500", ""],
    ["[prices.model-b]", "[prices.other]"],
  ] as const) {
    job.live(old, changed);
    expect(await run("Order 12.")).toMatchObject({ fallback: "not_live" });
  }
  expect(asked).toEqual([]);
  expect(await runs()).toEqual([]);
});

test("the callers of a job that isn't live can be tested", async () => {
  sumUp().live("sum_up = 1", "");
  const run = await asker();
  expect(await run("Order 12.")).toMatchObject({ fallback: "not_live" });
  ai.scripted(new ai.Unavailable(), new ai.Unavailable(), GOOD);
  expect(await run("Order 12.")).toMatchObject({ fallback: "unavailable" });
  expect(await run("Order 12.")).toMatchObject({ answer: GOOD });
  expect((await runs()).map(({ usd }) => usd)).toEqual([0, 0]);
});

test.each(["../etc", "Bad", "a/b", "", "nobody_wrote_it"])("%j is no job: a mistake in the code", async (name) => {
  sumUp();
  await expect((await asker())("Order 12.", {}, name)).rejects.toThrow("isn't an AI job");
});

test("an answer that can't be saved is a fallback", async () => {
  sumUp();
  const run = await asker();
  vi.spyOn(log, "error").mockImplementation(() => undefined);
  await all((db) => db.execute(sql`alter table ai_runs add constraint made_up check (answer is null)`));
  expect(await run("Order 12.")).toMatchObject({ fallback: "unavailable" });
  expect((await runs())[0]).toMatchObject({ status: "failed", reason: "not_saved" });
});

test("the same question is paid for once", async () => {
  sumUp();
  const run = await asker();
  const asked = ai.scripted(GOOD);
  const first = await run("Order 12.");
  expect(await run("Order 12.")).toEqual(first);
  expect(asked).toHaveLength(1);
  await run("Order 12.", { again: true });
  await run("Order 13.");
  expect(asked).toHaveLength(3);
});

test("an answer isn't given again after what it came from changed", async () => {
  const job = sumUp();
  const run = await asker();
  const asked = ai.scripted();
  await run("Order 12.");
  job.write("prompts/sum_up/v1.md", "Sum it up in one line.\n");
  await run("Order 12.");
  vi.spyOn(FakeModelAdapter.prototype, "host", "get").mockReturnValue("api.example.test"); // the provider was connected
  await run("Order 12.");
  await run("Order 12.");
  expect(asked).toHaveLength(3);
  vi.setSystemTime(now().getTime() + 31 * DAY); // and it is too old to be kept
  await run("Order 12.");
  expect(asked).toHaveLength(4);
});

test("an answer is kept as the model wrote it, so its shape can read it again", async () => {
  const job = sumUp();
  job.module.Answer = z.strictObject({ day: z.string().transform((day) => new Date(day)) });
  job.module.example = { day: "2027-01-31" };
  const run = await asker();
  const asked = ai.scripted();
  const first = await run("Order 12.");
  expect(first).toMatchObject({ answer: { day: new Date("2027-01-31") } });
  expect(await run("Order 12.")).toEqual(first);
  expect(asked).toHaveLength(1);
  await all((db) => db.update(aiRuns).set({ answer: { of: "an older shape" } }));
  expect(await run("Order 12.")).toMatchObject({ answer: { day: new Date("2027-01-31") } });
  expect(asked).toHaveLength(2);
});

test("the same question is asked by one worker at a time", async () => {
  sumUp();
  const run = await asker();
  await run("Order 12.");
  await all((db) => db.update(aiRuns).set({ status: "asking", finishedAt: null, answer: null })); // another worker has it
  expect(await run("Order 12.")).toMatchObject({ fallback: "in_progress" });
  vi.setSystemTime(now().getTime() + 16 * 60 * 1000); // and that worker died
  expect(await run("Order 12.")).toHaveProperty("answer");
  expect((await runs()).map(({ status, reason }) => [status, reason])).toEqual([
    ["failed", "lost"],
    ["answered", ""],
  ]);
});

test("it refuses to hold a transaction open", async () => {
  sumUp();
  const run = await asker();
  const asked = ai.scripted();
  await expect(all(() => run("Order 12."))).rejects.toThrow("inside another one");
  expect(asked).toEqual([]);
});

test("the day has a limit", async () => {
  sumUp();
  const run = await asker();
  // $6 at model-a's price, and the answer is thrown away
  const asked = ai.scripted(reply({ text: "not json", tokensIn: 600_000 }), GOOD);
  await run("Order 12.");
  expect(await run("Order 13.")).toMatchObject({ fallback: "over_limit" });
  expect(asked).toHaveLength(1); // the second try would have passed it too
});

test("a request that could pass the limit isn't made", async () => {
  sumUp();
  const run = await asker();
  const asked = ai.scripted();
  // 500 tokens out are $0.05 at model-a's price
  await all((db) => db.insert(aiSpend).values({ day: today(), usd: 4.96 }));
  expect(await run("Order 12.")).toHaveProperty("answer");
  expect(models(asked)).toEqual(["model-b"]); // the backup is cheaper, and still fits
  await all((db) => db.update(aiSpend).set({ usd: 4.9999 }));
  expect(await run("Order 13.")).toMatchObject({ fallback: "over_limit" });
  expect(asked).toHaveLength(1);
  expect((await spend())!.usd).toBe(4.9999);
});

test.each([
  ["image/png", Buffer.alloc(5_000_000), 6000],
  ["application/pdf", Buffer.alloc(20_000_000), 333_333],
  ["application/pdf", Buffer.from("<</Type/Pages/Count 90>> <</Count 40>>"), 270_000],
])("a file is set aside by its size: %s", async (mediaType, data, tokens) => {
  const job = sumUp();
  const run = await asker();
  const file: ai.InputFile = { name: "a", mediaType, data };
  expect(mostTokens(file)).toBe(tokens);
  await all((db) => db.insert(aiSpend).values({ day: today(), usd: 4.95 }));
  job.live('backup = "model-b"\n', "");
  const asked = ai.scripted();
  expect(await run("Read it.", { files: [file] })).toMatchObject({ fallback: "over_limit" });
  expect(asked).toEqual([]);
});

test("what was set aside comes back when nothing was spent", async () => {
  sumUp();
  const run = await asker();
  ai.scripted(...Array.from({ length: 4 }, () => new ai.Unavailable()));
  await run("Order 12.");
  expect(await spend()).toMatchObject({ usd: 0, requests: 4 });
});

test("nothing that was sent is kept or logged", async () => {
  sumUp();
  const run = await asker();
  const lines = logged();
  ai.scripted(...Array.from({ length: 4 }, () => "aubergine soup"));
  await run("The secret word is aubergine.");
  expect(lines()).toContain("not_json");
  expect(JSON.stringify(await runs()) + lines()).not.toContain("aubergine");
});

test("contact details are masked unless the job needs them", async () => {
  const job = sumUp();
  const run = await asker();
  const asked = ai.scripted();
  const text = "Write to sam@example.test.";
  const files = [{ name: "sam@example.test.png", mediaType: "image/png", data: Buffer.from("made up") }];
  await run(text, { files });
  job.live("max_tokens = 500", "max_tokens = 500\nsend_contacts = true");
  await run(text, { files });
  expect(asked.map((question) => [question.text, question.files[0]!.name])).toEqual([
    ["Write to [email].", "[email]"],
    [text, "sam@example.test.png"],
  ]);
});

test("old answers are emptied and the row stays", async () => {
  sumUp();
  await (
    await asker()
  )("Order 12.");
  expect(await all(emptyOldAnswers)).toBe(0);
  vi.setSystemTime(now().getTime() + 31 * DAY);
  expect(await all(emptyOldAnswers)).toBe(1);
  expect((await runs())[0]).toMatchObject({ answer: null, tokensIn: 100 });
});

test("a tool finds things and can't change any", async () => {
  const job = sumUp();
  job.module.tools = [FIND];
  const run = await asker();
  const seen: number[] = [];
  const finds: Finders = {
    find_order: (_db, { number }: { number: number }) => {
      seen.push(number);
      return { status: "packed", buyer: "sam@example.test" };
    },
  };
  let asked = ai.scripted(CALL, GOOD);
  expect(await run("Order 12.", { tools: finds })).toHaveProperty("answer");
  const [turn] = asked[1]!.turns;
  expect(seen).toEqual([12]);
  expect(turn!.reply.raw).toEqual({ kept: 1 });
  expect(turn!.results).toEqual([{ id: "c1", text: '{"status":"packed","buyer":"[email]"}', failed: false }]);

  const changes: Finders = { find_order: (db) => db.update(aiSpend).set({ requests: 99 }) };
  asked = ai.scripted(CALL, GOOD);
  expect(await run("Order 13.", { tools: changes })).toHaveProperty("answer");
  expect(asked[1]!.turns[0]!.results[0]!.failed).toBe(true);
  expect((await spend())!.requests).toBe(4); // the run's own row alone: the database refused the tool's
});

test("a tool that fails tells nobody the words", async () => {
  const job = sumUp();
  job.module.tools = [FIND];
  const run = await asker();
  const lines = logged();
  const asked = ai.scripted(CALL, GOOD);
  const tools: Finders = {
    find_order: () => {
      throw new RangeError("no order for Sam Smith");
    },
  };
  expect(await run("Order 12.", { tools })).toHaveProperty("answer");
  expect(asked[1]!.turns[0]!.results[0]!.text).toBe("The tool failed.");
  expect(lines()).toContain("RangeError at ");
  expect(lines()).not.toContain("Smith");
});

test("a slow row of tool calls ends in time", async () => {
  const job = sumUp();
  job.module.tools = [FIND];
  const used = { ...nothingUsed(), stopAt: now().getTime() + 60_000 };
  const slow: Finders = {
    find_order: () => {
      used.stopAt = now().getTime();
      return "x";
    },
  };
  const version = await liveVersion("sum_up");
  const material = materialFor(version, "Order 12.", { finders: slow, look: (find) => all(find) });
  const adapter = new FakeModelAdapter();
  adapter.script.push(CALL, GOOD);
  await expect(ask(version, material, version.settings, used, adapter)).rejects.toThrow("too_slow");
  expect(used.asked).toBe(1);
});

test.each([call("{}", "drop_table"), call('{"number": "12; delete"}'), call("not json"), call('{"number": 1, "more": 2}')])(
  "a tool call that doesn't fit isn't made: %j",
  async (bad) => {
    const job = sumUp();
    job.module.tools = [FIND];
    const run = await asker();
    const find = vi.fn();
    const asked = ai.scripted(bad, GOOD);
    expect(await run("Order 12.", { tools: { find_order: find } })).toHaveProperty("answer");
    expect(asked[1]!.turns[0]!.results[0]!.failed).toBe(true);
    expect(find).not.toHaveBeenCalled();
  },
);

test("tools have an end, and must be the ones that were evaluated", async () => {
  const job = sumUp();
  job.module.tools = [FIND];
  const run = await asker();
  const asked = ai.scripted(...Array.from({ length: 40 }, () => CALL));
  expect(await run("Order 12.", { tools: { find_order: () => "x" } })).toMatchObject({ fallback: "unusable" });
  expect(asked).toHaveLength(4 * 9); // eight calls a try
  await expect(run("Order 12.")).rejects.toThrow("pass a function for each tool");
});

test("a row that can't be written is no other worker", async () => {
  sumUp();
  const run = await asker();
  await expect(run("Order 12.", { about: "a\0b" })).rejects.toThrow("Failed query");
});
