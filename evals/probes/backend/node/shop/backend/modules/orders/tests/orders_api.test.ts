/** Orders through the API: placing, cancelling, and one shop never seeing another's. */
import { expect, test } from "vitest";

import { now, scoped } from "#modules/core/api.ts";
import { type Client, clientAs, organisation } from "#tests/setup.ts";

import { customers, orderLines, pickupSlots } from "../tables.ts";

async function shop() {
  const id = await organisation();
  const staff = await clientAs("staff", id);
  const [customer, slot] = await scoped(id, async (db) => [
    (await db.insert(customers).values({ name: "A customer" }).returning())[0]!.id,
    (await db.insert(pickupSlots).values({ startsAt: now(), capacity: 2 }).returning())[0]!.id,
  ]);
  return { id, staff, customer: customer, slot: slot };
}
const place = (staff: Client, customerId: number, slotId: number | null = null) =>
  staff.post("/api/orders/place_order", {
    customerId,
    slotId,
    lines: [{ product: "Bread", quantity: 2, unitCents: 150 }],
  });

test("an order is placed with its payment", async () => {
  const { id, staff, customer, slot } = await shop();
  const made = await place(staff, customer, slot);
  expect([made.status, made.body.totalCents]).toEqual([201, 300]);
  const paid = await staff.get(`/api/payments/show_payment/${made.body.paymentRef}`);
  expect(paid.body).toMatchObject({ status: "pending", amountCents: 300 });
  expect(await scoped(id, (db) => db.$count(orderLines))).toBe(1);
});

test("an order is cancelled once", async () => {
  const { staff, customer } = await shop();
  const { id } = (await place(staff, customer)).body;
  expect((await staff.post(`/api/orders/cancel_order/${id}`)).body.status).toBe("cancelled");
  expect((await staff.post(`/api/orders/cancel_order/${id}`)).status).toBe(422);
});

test("a shop never reaches another shop's rows", async () => {
  const [one, two] = [await shop(), await shop()];
  const order = (await place(one.staff, one.customer, one.slot)).body;
  expect((await place(two.staff, one.customer)).status).toBe(422);
  expect((await two.staff.post(`/api/orders/cancel_order/${order.id}`)).status).toBe(404);
  expect((await two.staff.get(`/api/payments/show_payment/${order.paymentRef}`)).status).toBe(404);
});
