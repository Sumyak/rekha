/** Remind: the HTTP side. Check the request, call the service, give its answer. No logic here. */
import { requireRole } from "#modules/accounts/api.ts";
import type { Routes } from "#modules/core/api.ts";

import { OrderPath, Reminder } from "./schemas.ts";
import { remind } from "./service.ts";

export const routes: Routes = async (app) => {
  app.post(
    "/:orderId",
    {
      config: requireRole("staff"),
      schema: { operationId: "remindOfOrder", tags: ["orders"], params: OrderPath, response: { 200: Reminder } },
    },
    async (request) => ({ sent: remind(request.params.orderId) }),
  );
};
