import { expect, test } from "vitest";

import { mayRemind } from "../logic.ts";

test.each([
  ["blocked at 10 pm", 22, false],
  ["allowed at noon", 12, true],
  ["boundary at 9 pm", 21, false],
])("test_r_never_3_table: %s", (_, hour, allowed) => {
  expect(mayRemind(hour)).toBe(allowed);
});
