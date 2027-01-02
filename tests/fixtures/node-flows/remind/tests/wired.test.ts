import { expect, test, vi } from "vitest";

import { clientAs, organisation } from "#tests/setup.ts";

const at = (hour: number) => vi.setSystemTime(new Date(Date.UTC(2027, 0, 1, hour)));

test("wired R-NEVER-3 POST /api/orders/remind/:orderId blocked", async () => {
  at(22);
  const staff = await clientAs("staff", await organisation());
  expect((await staff.post("/api/orders/remind/1")).body).toEqual({ sent: false });
});

test("wired R-NEVER-3 POST /api/orders/remind/:orderId allowed", async () => {
  at(12);
  const staff = await clientAs("staff", await organisation());
  expect((await staff.post("/api/orders/remind/1")).body).toEqual({ sent: true });
});

test("wired R-NEVER-3 POST /api/orders/remind/:orderId boundary", async () => {
  at(21);
  const staff = await clientAs("staff", await organisation());
  expect((await staff.post("/api/orders/remind/1")).body).toEqual({ sent: false });
});
