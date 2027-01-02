/** Cancel order: the shapes of requests and answers, in Zod. They become the generated frontend client. */
import { z } from "zod";

export const OrderPath = z.object({ orderId: z.coerce.number().int() });
export const CancelledOrder = z.object({ id: z.int(), status: z.string() }).meta({ id: "CancelledOrder" });
