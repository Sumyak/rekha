// What stands for each `$` part of an address in the tests, by its name. A part that isn't listed is
// "1"; a thing with another kind of number says so here:
//   orderId: "0b54e2f6-0000-4000-8000-000000000000",
const sampleIds: Record<string, string> = {};

/** An address that opens a screen: `/orders/$orderId` is `/orders/1`, and other paths stay as they are. */
export function addressOf(to: string): string {
  return to.replace(/\$(\w+)/g, (_, name: string) => sampleIds[name] ?? "1");
}
