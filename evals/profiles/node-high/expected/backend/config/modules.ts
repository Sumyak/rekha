/** What the app gets from its modules by where a file is: jobs (`tasks.ts`), event handlers (`handlers.ts`) and later
 * actions (`<feature>/workflow.ts`). Every process loads them at its start: the server, the worker and the tests. */
import { globSync } from "node:fs";

const PATTERNS = ["modules/*/tasks.ts", "modules/*/handlers.ts", "modules/*/*/workflow.ts"];

export async function loadModules(): Promise<void> {
  const backend = new URL("../", import.meta.url);
  for (const file of globSync(PATTERNS, { cwd: backend }).sort()) await import(new URL(file, backend).href);
}
