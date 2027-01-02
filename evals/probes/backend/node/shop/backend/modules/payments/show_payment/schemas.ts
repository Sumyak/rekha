/** Show payment: the shapes of requests and answers, in Zod. They become the generated frontend client. */
import { z } from "zod";

export const PaymentPath = z.object({ ref: z.string() });
export const Payment = z
  .object({ ref: z.string(), status: z.string(), amountCents: z.int(), refundedCents: z.int() })
  .meta({ id: "Payment" });
