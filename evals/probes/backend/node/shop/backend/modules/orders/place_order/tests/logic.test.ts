/** Place order: the rules as a table. Each row is an input and the output it must give. */
import { expect, test } from "vitest";

import * as logic from "../logic.ts";

const line = (quantity: number, unitCents: number) => ({ quantity, unitCents });
// What the row shows, the input, the expected output. Add a row for every rule written in logic.ts.
const CASES = [
  { why: "one line", given: [line(2, 150)], expected: 300 },
  { why: "several lines", given: [line(1, 1000), line(3, 50)], expected: 1150 },
  { why: "a free line", given: [line(1, 0)], expected: 0 },
  { why: "no line", given: [], expected: { refused: "An order needs at least one line." } },
  { why: "nothing of it", given: [line(0, 100)], expected: { refused: "Each line needs a quantity of 1 or more." } },
];

test("the rules", () => {
  for (const { why, given, expected } of CASES) expect(logic.totalCents(given), why).toEqual(expected);
});
