/** Place order: the shapes of requests and answers, in Zod. They become the generated frontend client. */
import { z } from "zod";

const NewLine = z.object({ product: z.string(), quantity: z.int(), unitCents: z.int() });

export const NewOrder = z
  .object({ customerId: z.int(), slotId: z.int().nullish(), lines: z.array(NewLine) })
  .meta({ id: "NewOrder" });

export const Order = z
  .object({
    id: z.int(),
    status: z.string(),
    totalCents: z.int(),
    slotId: z.int().nullable(),
    paymentRef: z.string(),
  })
  .meta({ id: "Order" });
