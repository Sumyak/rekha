/** Remind: the shapes of requests and answers, in Zod. They become the generated frontend client. */
import { z } from "zod";

export const Reminder = z.object({ sent: z.boolean() }).meta({ id: "Reminder" });
export const OrderPath = z.object({ orderId: z.coerce.number().int() });
