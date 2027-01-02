/** Cancel order: the HTTP side. Check the request, call the service, give its answer. No logic here. */
import { inMyOrganisation, requireRole } from "#modules/accounts/api.ts";
import type { Routes } from "#modules/core/api.ts";

import { CancelledOrder, OrderPath } from "./schemas.ts";
import { cancel } from "./service.ts";

export const routes: Routes = async (app) => {
  app.post(
    "/:orderId",
    {
      config: requireRole("owner", "staff"),
      schema: {
        operationId: "cancelOrder",
        summary: "Cancel an open order",
        tags: ["orders"],
        params: OrderPath,
        response: { 200: CancelledOrder },
      },
    },
    (request) => inMyOrganisation(request, (db) => cancel(db, request.params.orderId)),
  );
};
