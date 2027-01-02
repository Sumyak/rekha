/** Show payment: the HTTP side. Check the request, call the service, give its answer. No logic here. */
import { inMyOrganisation, requireRole } from "#modules/accounts/api.ts";
import type { Routes } from "#modules/core/api.ts";

import { Payment, PaymentPath } from "./schemas.ts";
import { show } from "./service.ts";

export const routes: Routes = async (app) => {
  app.get(
    "/:ref",
    {
      config: requireRole("owner", "staff"),
      schema: {
        operationId: "showPayment",
        summary: "One payment of the shop",
        tags: ["payments"],
        params: PaymentPath,
        response: { 200: Payment },
      },
    },
    (request) => inMyOrganisation(request, (db) => show(db, request.params.ref), { readOnly: true }),
  );
};
