import { and, eq, ne } from "drizzle-orm";

import type { Role } from "#modules/accounts/api.ts";
import { now, scoped } from "#modules/core/api.ts";
import { customers, orders, pickupSlots } from "#modules/orders/tables.ts";
import { type Client, clientAs, organisation } from "#tests/setup.ts";

export class Shop {
  static async make() {
    const org = await organisation();
    const [staff, owner, customerUser] = [await clientAs("staff", org), await clientAs("owner", org), await clientAs("customer", org)];
    const [customer] = await scoped(org, (db) => db.insert(customers).values({ name: "Mara Example" }).returning());
    return new Shop(org, staff, owner, customerUser, customer!.id);
  }
  org; staff; owner; customerUser; customer;
  constructor(org: number, staff: Client, owner: Client, customerUser: Client, customer: number) {
    this.org = org; this.staff = staff; this.owner = owner; this.customerUser = customerUser; this.customer = customer;
  }
  login = (role: Role) => clientAs(role, this.org);
  logins = async (n: number) => { const all = []; for (let i = 0; i < n; i++) all.push(await this.login("staff")); return all; };
  slot = async (capacity: number) =>
    (await scoped(this.org, (db) => db.insert(pickupSlots).values({ startsAt: new Date(now().getTime() + 864e5), capacity }).returning()))[0]!.id;
  place = (slotId: number | null = null, client = this.staff, unitCents = 150, customerId = this.customer) =>
    client.post("/api/orders/place_order", { customerId, slotId, lines: [{ product: "Bread", quantity: 2, unitCents }] });
  cancel = (order: number) => this.staff.post(`/api/orders/cancel_order/${order}`);
  held = (slotId: number) => scoped(this.org, (db) => db.$count(orders, and(eq(orders.slotId, slotId), ne(orders.status, "cancelled"))));
}

/** All at once; what throws is given as its message. */
export const atOnce = (calls: (() => Promise<unknown>)[]) => Promise.all(calls.map((call) => call().catch((error: unknown) => String(error))));
export const statusOf = async (answer: Promise<{ status: number }>) => (await answer).status;
