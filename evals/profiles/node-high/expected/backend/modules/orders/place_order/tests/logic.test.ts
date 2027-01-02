/** Place order: the rules as a table. Each row is an input and the output it must give. */
import { expect, test } from "vitest";

import * as logic from "../logic.ts";

// What the row shows, the input, the expected output. Add a row for every rule written in logic.ts.
const CASES: { why: string; given: unknown; expected: unknown }[] = [];

test("the rules", () => {
  for (const { why, given, expected } of CASES) expect(logic.decide(given), why).toEqual(expected);
});
