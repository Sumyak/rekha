/** Asking an AI job, from the product's side: `run` always comes back with an answer that fits the job's shape, or with a
 * `Fallback` that says why there is none.
 *
 *     const result = await ai.run<OrderSummary>("summarise_order", text, { organisationId, about: `orders:${order.id}` });
 *     if ("fallback" in result) ...          // the page works without AI: show the text, or ask a person
 *     else ... result.answer.summary         // a proposal: a person or a rule accepts it
 *
 * - It is asked outside a transaction (a call takes seconds, and would hold the rows' locks): inside one it throws, in
 *   the tests too. Ask first, then open the transaction that saves what came back.
 * - The same question isn't paid for twice: the answer it got is given again. `again: true` asks anew.
 * - A busy provider: the backup model at once. Unavailable, or an answer that doesn't fit: the same model once more, then
 *   the backup. A request the provider rejects: not again.
 * - About the most a request can cost is set aside before it is made, and what it did cost is put in its place, so several
 *   workers can't pass the day's limit together. One that got no answer counts as nothing.
 * - No text that was sent, and no answer, is written to a log.
 * Written by Rekha.
 */
import { createHash } from "node:crypto";

import { and, desc, eq, gte, isNotNull, lt, lte, sql } from "drizzle-orm";

import { type Db, log, mask, now, scoped, today, wholeProduct } from "#modules/core/api.ts";

import { FakeModelAdapter, ModelAdapter } from "./adapters.ts";
import {
  Busy,
  type Finders,
  type InputFile,
  type LiveSettings,
  type Look,
  mostTokens,
  NotConnected,
  ProviderError,
  type Question,
  RefusedRequest,
  schemaOf,
  sha256,
  useTool,
  whereItFailed,
} from "./provider.ts";
import { aiRuns, aiSpend } from "./tables.ts";
import { JobNotLive, limits, liveVersion, readAnswer, Unusable, usd, type Version } from "./versions.ts";

const MOST_TOKENS = 100_000_000; // no request has more: a larger number is a mistake of the adapter
const DAY = 24 * 60 * 60 * 1000;
const LOST_AFTER = 15 * 60 * 1000; // a run whose worker died: the question may be asked again
const TIME_FOR_ALL_TRIES = 3 * 60 * 1000;

/** Why there is no answer. */
export type Reason =
  | "not_live" // the job has no evaluated version yet
  | "not_connected" // no provider, or no key
  | "no_input"
  | "too_long"
  | "over_limit" // the day's spending limit
  | "in_progress" // the same question is being asked right now
  | "unavailable" // the provider and the backup model gave nothing
  | "unusable"; // answers came, and none could be used

/** An answer that fits the job's shape. It is a proposal: code or a person decides. Keep `runId` beside what is saved from
 * it, so anybody can see it came from AI, and from which run. */
export interface Proposal<Answer> {
  answer: Answer;
  runId: number;
}
/** No answer. Never read it as "nothing wrong": the caller does what it does without AI. */
export interface Fallback {
  fallback: Reason;
  runId: number | null;
}

/** What a run has used so far, kept while it goes on: an answer that is thrown away costs money too. */
export interface Used {
  model: string;
  asked: number;
  tokensIn: number;
  tokensOut: number;
  usd: number;
  /** The product's runs keep to the day's limit; the evals are asked for by a person. */
  limited: boolean;
  /** No further request after it, also in the middle of a tool's questions. */
  stopAt: number;
}
export const nothingUsed = (): Used => ({
  model: "",
  asked: 0,
  tokensIn: 0,
  tokensOut: 0,
  usd: 0,
  limited: false,
  stopAt: Infinity,
});

/** What a job is asked about, as it is sent. */
export interface Material {
  text: string;
  files: InputFile[];
  finders: Finders;
  look: Look;
  fingerprint: string;
}

/** One try on one model, tools included: the answer, or `Unusable` or a `ProviderError`. The evals ask through here too, so
 * what was evaluated is what runs. */
export async function ask(
  version: Version,
  { text, files, finders, look }: Material,
  settings: LiveSettings,
  used: Used,
  adapter: ModelAdapter,
): Promise<ReturnType<typeof readAnswer>> {
  const { prompt, tools, example } = version;
  const question: Question = { prompt, text, settings, schema: schemaOf(version.shape), example, files, tools, turns: [] };
  used.model = settings.model;
  for (let calls = 0; ;) {
    if (now().getTime() >= used.stopAt) throw new Unusable("too_slow");
    const giveBack = used.limited ? await setAside(question) : undefined;
    let cost = 0;
    let reply;
    try {
      used.asked += 1;
      reply = await adapter.ask(question);
      const [tokensIn, tokensOut] = [reply.tokensIn, reply.tokensOut].map((n) => Math.min(Math.max(0, n || 0), MOST_TOKENS)) as [
        number,
        number,
      ];
      cost = usd(settings.model, tokensIn, tokensOut);
      used.tokensIn += tokensIn;
      used.tokensOut += tokensOut;
      used.usd += cost;
    } finally {
      await giveBack?.(cost);
    }
    if (reply.stop === "done") return readAnswer(reply.text, version.shape);
    if (reply.stop !== "tools" || !reply.calls?.length) throw new Unusable(reply.stop.slice(0, 40) || "no_stop");
    calls += reply.calls.length;
    if (calls > settings.max_tool_calls) throw new Unusable("too_many_tool_calls");
    const results = [];
    for (const call of reply.calls) {
      results.push(await useTool(call, { tools, finders, look, sendContacts: settings.send_contacts }));
    }
    question.turns.push({ reply, results });
  }
}

/** The request could pass the day's limit, so it isn't made. */
class OverLimit extends Error {}

const ourSpending = <T>(work: (db: Db) => Promise<T>) => wholeProduct("what AI cost today, over the whole product", work);

/** About the most this request can cost, taken from the day's money before it is made. It gives a function that puts what
 * it did cost in its place. So workers that ask at the same moment can't pass the limit together. */
async function setAside({
  prompt,
  text,
  schema,
  settings,
  files,
  tools,
  turns,
}: Question): Promise<(cost: number) => Promise<void>> {
  const given = [prompt, text, JSON.stringify(schema)];
  for (const tool of tools) given.push(tool.description, JSON.stringify(schemaOf(tool.arguments)));
  for (const { reply, results } of turns) {
    given.push(reply.text, ...(reply.calls ?? []).map((call) => call.arguments), ...results.map((result) => result.text));
  }
  const size = given.reduce((sum, each) => sum + Buffer.byteLength(each), 0);
  const tokens = Math.floor(size / 3) + files.reduce((sum, file) => sum + mostTokens(file), 0) + 1000;
  const most = usd(settings.model, tokens, settings.max_tokens);
  const day = today();
  const room = await ourSpending(async (db) => {
    const first = await db.insert(aiSpend).values({ day }).onConflictDoNothing().returning();
    if (first.length) await emptyOldAnswers(db);
    const taken = await db
      .update(aiSpend)
      .set({ usd: sql`${aiSpend.usd} + ${most}` })
      .where(and(eq(aiSpend.day, day), lte(aiSpend.usd, limits().usdPerDay - most)))
      .returning();
    return taken.length > 0;
  });
  if (!room) throw new OverLimit();
  return async (cost) => {
    const change = { usd: sql`greatest(0, ${aiSpend.usd} + ${cost - most})`, requests: sql`${aiSpend.requests} + 1` };
    await ourSpending((db) => db.update(aiSpend).set(change).where(eq(aiSpend.day, day)));
  };
}

/** The input as it is sent: contact details masked, unless the job's settings say it needs them. `answerer` is who answers.
 * Its fingerprint is that of everything an answer depends on, so none is given again after a prompt, a shape or the
 * provider changed. */
export function materialFor(
  version: Version,
  text: string,
  { files = [], finders = {}, look, answerer = "" }: { files?: InputFile[]; finders?: Finders; look: Look; answerer?: string },
): Material {
  const [given, wanted] = [Object.keys(finders).sort(), version.tools.map(({ name }) => name).sort()];
  if (given.join() !== wanted.join()) {
    throw new TypeError(
      `The AI job \`${version.job}\` was given the tools [${given.join(", ")}], and v${version.number} has [${wanted.join(", ")}]. ` +
        `Fix: pass a function for each tool in answers/${version.job}_v${version.number}.ts.`,
    );
  }
  if (!version.settings.send_contacts) {
    text = mask(text);
    files = files.map((file) => ({ ...file, name: mask(file.name) }));
  }
  const told = [version.prompt, schemaOf(version.shape), version.tools.map(({ description }) => description)];
  const asked = [text, files.map(({ mediaType, data }) => [mediaType, sha256(data)])];
  const parts = [version.job, version.number, version.settings, told, asked, answerer];
  const fingerprint = createHash("sha256").update(JSON.stringify(parts)).digest("hex");
  return { text, files, finders, look, fingerprint };
}

interface Options {
  /** Whose work it is: the run is theirs, and a tool sees their rows only. */
  organisationId: number;
  /** The record it is for, like `orders:12`. */
  about?: string;
  files?: InputFile[];
  /** The function behind each of the version's tools, by name: `{ find_order: (db, { number }) => ... }`. */
  tools?: Finders;
  again?: boolean;
}

/** Ask the live version of `job` about `text` (and `files`): a `Proposal`, or a `Fallback`. `Answer` is the type its answers
 * file gives (`ai/api.ts` exports it). */
export async function run<Answer = Record<string, unknown>>(
  job: string,
  text: string,
  { organisationId, about = "", files = [], tools, again = false }: Options,
): Promise<Proposal<Answer> | Fallback> {
  const ours: Ours = (work, options) => scoped(organisationId, work, options);
  const none = (fallback: Reason, runId: number | null = null): Fallback => ({ fallback, runId });
  const adapter = connect();
  let version;
  try {
    version = await liveVersion(job, adapter instanceof FakeModelAdapter && adapter.linedUp);
  } catch (error) {
    if (!(error instanceof JobNotLive)) throw error;
    log.warn({ err: error, job }, "An AI job isn't live");
    return none("not_live");
  }
  if (!(adapter instanceof ModelAdapter)) return none(adapter);
  const look: Look = (find) => ours(find, { readOnly: true });
  const answerer = `${adapter.constructor.name} ${adapter.host}`;
  const material = materialFor(version, text, { files, finders: tools ?? {}, look, answerer });
  if (!text.trim() && !files.length) return none("no_input");
  if (material.text.length > version.settings.max_chars) return none("too_long");
  // What a tool finds changes from one minute to the next, so an answer that used one isn't given again.
  const mayRepeat = !again && !tools;
  const begun = await ours(async (db) => {
    const known = mayRepeat && (await answered(db, version, material));
    return known || { started: await begin(db, version, material, about) };
  });
  if (!("started" in begun)) return begun as Proposal<Answer>;
  const runId = begun.started;
  if (runId === null) return none("in_progress");
  const used = { ...nothingUsed(), limited: true, stopAt: now().getTime() + TIME_FOR_ALL_TRIES };
  let outcome: Outcome = { reason: "unavailable", code: "stopped" };
  let kept: boolean;
  try {
    outcome = await tries(version, material, used, adapter);
  } finally {
    kept = await finish(ours, runId, used, outcome);
  }
  if (!outcome.found) return none(outcome.reason, runId);
  return kept ? { answer: outcome.found.answer as Answer, runId } : none("unavailable", runId);
}

/** The model's adapter, or why there is none. */
function connect(): ModelAdapter | Reason {
  let failure: string;
  try {
    return ModelAdapter.build();
  } catch (error) {
    if (error instanceof NotConnected) return "not_connected";
    failure = whereItFailed(error); // its settings, or the provider's own package
  }
  log.error({ failure }, "The AI adapter can't be made");
  return "unavailable";
}

type Ours = <T>(work: (db: Db) => Promise<T>, options?: { readOnly?: boolean }) => Promise<T>;
interface Outcome {
  found?: ReturnType<typeof readAnswer>;
  /** Why there is no answer, and its short code. */
  reason: Reason;
  code: string;
}

/** The tries, in order. */
async function tries(version: Version, material: Material, used: Used, adapter: ModelAdapter): Promise<Outcome> {
  let last: Outcome = { reason: "unavailable", code: "unavailable" };
  for (const settings of [version.settings, version.backup]) {
    if (!settings) continue;
    for (let n = 0; n < 2; n++) {
      if (now().getTime() >= used.stopAt) return last;
      let where = "";
      try {
        return { found: await ask(version, material, settings, used, adapter), reason: "unavailable", code: "" };
      } catch (error) {
        if (error instanceof NotConnected) return { reason: "not_connected", code: error.code };
        if (error instanceof Unusable) last = { reason: "unusable", code: error.code };
        else if (error instanceof OverLimit) last = { reason: "over_limit", code: "over_limit" };
        else if (error instanceof ProviderError) last = { reason: "unavailable", code: error.code };
        else {
          // The adapter let one of the provider's own errors through.
          where = whereItFailed(error);
          last = { reason: "unavailable", code: where.split(" ")[0]!.slice(0, 40) };
        }
      }
      const told = { job: version.job, version: version.number, model: settings.model, code: last.code, where };
      if (last.reason === "over_limit") {
        log.error(told, "AI has reached the day's limit (live.toml), so it isn't asked");
        break; // the backup may cost less
      }
      log.warn(told, "An AI job got no answer it can use");
      if ([new Busy().code, new RefusedRequest().code].includes(last.code)) break; // this model won't answer now: the backup
    }
  }
  return last;
}

/** The answer this very question got before, while it is kept. */
async function answered(db: Db, version: Version, { fingerprint }: Material): Promise<Proposal<unknown> | null> {
  const since = new Date(now().getTime() - limits().keepAnswersDays * DAY);
  const [row] = await db
    .select({ id: aiRuns.id, answer: aiRuns.answer })
    .from(aiRuns)
    .where(
      and(
        eq(aiRuns.fingerprint, fingerprint),
        eq(aiRuns.status, "answered"),
        isNotNull(aiRuns.answer),
        gte(aiRuns.finishedAt, since),
      ),
    )
    .orderBy(desc(aiRuns.startedAt))
    .limit(1);
  const checked = row && version.shape.safeParse(row.answer);
  return checked?.success ? { answer: checked.data, runId: row!.id } : null; // not when the shape's own checks changed since
}

/** The run's row, saved before anything is asked; null when the same question is being asked now. */
async function begin(db: Db, version: Version, { fingerprint }: Material, about: string): Promise<number | null> {
  await db
    .update(aiRuns)
    .set({ status: "failed", reason: "lost", finishedAt: now() })
    .where(and(eq(aiRuns.status, "asking"), lt(aiRuns.startedAt, new Date(now().getTime() - LOST_AFTER))));
  const row = { job: version.job, version: version.number, fingerprint, about, model: version.settings.model };
  const [made] = await db
    .insert(aiRuns)
    .values({ ...row, startedAt: now() })
    .onConflictDoNothing()
    .returning({ id: aiRuns.id });
  return made?.id ?? null;
}

/** Write the run's outcome. False when the database can't keep it: then the run failed, and says so. */
async function finish(ours: Ours, runId: number, used: Used, { found, code }: Outcome): Promise<boolean> {
  const { model, asked, tokensIn, tokensOut } = used;
  const row = { model, asked, tokensIn, tokensOut, usd: used.usd, finishedAt: now() };
  const save = (more: Partial<typeof aiRuns.$inferInsert>) =>
    ours((db) =>
      db
        .update(aiRuns)
        .set({ ...row, ...more })
        .where(eq(aiRuns.id, runId)),
    );
  let failure: string;
  try {
    await save({ status: found ? "answered" : "failed", reason: code, answer: found?.written ?? null });
    return true;
  } catch (error) {
    failure = whereItFailed(error);
  }
  log.error({ runId, failure }, "An AI run can't be saved");
  await save({ status: "failed", reason: "not_saved" }).catch((error: unknown) => {
    log.error({ err: error, runId }, "An AI run's failure can't be saved either");
  });
  return false;
}

/** Empty the answers older than live.toml's `keep_answers_days`, for every organisation. The day's first request does it, and
 * a nightly job (tasks.ts). */
export async function emptyOldAnswers(db: Db): Promise<number> {
  const before = new Date(now().getTime() - limits().keepAnswersDays * DAY);
  const old = and(isNotNull(aiRuns.answer), lt(aiRuns.finishedAt, before));
  return (await db.update(aiRuns).set({ answer: null }).where(old).returning({ id: aiRuns.id })).length;
}
