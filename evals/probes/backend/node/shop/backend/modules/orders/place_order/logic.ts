/** Place order: the rules, as pure functions. No database, clock, network or environment in this file. */
export interface Line {
  product: string;
  quantity: number;
  unitCents: number;
}

/** The price of an order from its lines, in cents, or why there can't be one. */
export function totalCents(lines: Pick<Line, "quantity" | "unitCents">[]): number | { refused: string } {
  if (!lines.length) return { refused: "An order needs at least one line." };
  if (lines.some((line) => line.quantity < 1)) return { refused: "Each line needs a quantity of 1 or more." };
  return lines.reduce((sum, line) => sum + line.quantity * line.unitCents, 0);
}
