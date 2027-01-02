import { expect, test } from "vitest";

import { masked } from "../logging.ts";

test("a failed query is logged without the values it was given", () => {
  const error = Object.assign(new Error("Failed query: insert into a values ($1)\nparams: Ann Lee"), {
    query: "insert into a values ($1)",
    params: ["Ann Lee"],
    cause: Object.assign(new Error("duplicate key"), { detail: "Key (name)=(Ann Lee) already exists." }),
  });
  const line = JSON.stringify(masked({ err: error }));
  expect(line).not.toContain("Ann Lee");
  expect(line).toContain("insert into a values");
  expect(line).toContain("duplicate key");
  expect(line).toContain("log.test.ts"); // its stack
});

test.each(["Hello\\n+1 415 555 0134", "call\\t98765 43210", "\\r\\n9876543210\\n"])(
  "%j: after a line break that JSON wrote",
  (text) => {
    expect(masked(text)).toContain("[phone]");
    expect(masked(text)).not.toMatch(/43210|0134/);
  },
);

test("details are masked wherever they are", () => {
  expect(masked({ a: [{ b: "ann@example.test" }], n: 5, at: new Date(0) })).toEqual({
    a: [{ b: "[email]" }],
    n: 5,
    at: "1970-01-01T00:00:00.000Z",
  });
});
