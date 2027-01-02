/** Place order: the HTTP side. Check the request, call the service, give its answer. No logic here.
 *
 * Every route here needs a signed-in user. Let in only the roles whose screens use it: `config: requireScreen("<id>")`
 * on the route, or `requireRole("<role>")`, both from `#modules/accounts/api.ts`.
 */
import { inMyOrganisation, requireRole } from "#modules/accounts/api.ts";
import type { Routes } from "#modules/core/api.ts";

import { NewOrder, Order } from "./schemas.ts";
import { place } from "./service.ts";

export const routes: Routes = async (app) => {
  app.post(
    "/",
    {
      config: requireRole("owner", "staff"),
      schema: {
        operationId: "placeOrder",
        summary: "Place an order",
        tags: ["orders"],
        body: NewOrder,
        response: { 201: Order },
      },
    },
    async (request, reply) => reply.code(201).send(await inMyOrganisation(request, (db) => place(db, request.body))),
  );
};
