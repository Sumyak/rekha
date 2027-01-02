/** make ai-eval NAME=<job> [BACKUP=1]: ask every eval case at the settings live.toml names, and write the record
 * (`modules/ai/evaluate.ts`). It asks the real provider, so it costs money and needs the provider's key. Written by Rekha. */
import { parseArgs } from "node:util";

import { ModelAdapter } from "./adapters.ts";
import { evaluate, keep, onThisComputer } from "./evaluate.ts";
import { ProviderError } from "./provider.ts";
import { liveVersion } from "./versions.ts";

/** `runs`: how often each case is asked, at least 3. */
export async function main(args: string[], say: (line: string) => void = console.log): Promise<void> {
  const options = { backup: { type: "boolean", default: false }, runs: { type: "string", default: "3" } } as const;
  const { values, positionals } = parseArgs({ args, options, allowPositionals: true });
  const job = positionals[0] ?? "";
  const version = await liveVersion(job);
  const settings = values.backup ? version.backup : version.settings;
  if (!settings) throw new Error(`[settings.${job}] in live.toml names no backup. Fix: add \`backup\`, or run without.`);
  say(`${job} v${version.number} on ${settings.model}`);
  let record;
  try {
    record = await evaluate(version, settings, new ModelAdapter(), { runsPerCase: Math.max(3, Number(values.runs) || 3), say });
  } catch (error) {
    if (!(error instanceof ProviderError)) throw error;
    throw new Error(
      `The provider gave no answer (${error.code}), so nothing was written. Fix: connect it in backend/modules/ai/adapters.ts ` +
        "and set its key, or try again later.",
      { cause: error },
    );
  }
  if (onThisComputer(record.host)) {
    say(`${record.passed} of ${record.cases} cases passed.`);
    throw new Error(
      `A rehearsal: nothing was written, since \`${record.host || "nobody named"}\` answered, not the real model. Fix: run it ` +
        "with the provider's own address and key (ModelAdapter.host in backend/modules/ai/adapters.ts says which host answers).",
    );
  }
  say(`${record.passed} of ${record.cases} cases passed, for $${record.usd}. Wrote ${keep(version, record, values.backup)}`);
  if (record.failed.length) {
    throw new Error(`v${version.number} can't go live. Fix: write the next version, or put the old one back.`);
  }
}

if (import.meta.main) {
  try {
    await main(process.argv.slice(2));
    process.exit(0);
  } catch (error) {
    console.error((error as Error).message);
    process.exit(1);
  }
}
