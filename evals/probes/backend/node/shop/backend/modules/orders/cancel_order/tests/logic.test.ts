/** Cancel order: the rules as a table. */
import { expect, test } from "vitest";

import { whyNot } from "../logic.ts";

test("only an open order is cancelled", () => {
  expect(whyNot("open")).toBeUndefined();
  for (const status of ["packed", "cancelled"]) expect(whyNot(status)).toContain(status);
});
