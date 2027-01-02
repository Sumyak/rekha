// The product's roles (interview answer A2). Backend: the accounts module's `roles` file. These are
// strings, never identifiers: a role may be called anything.
export const roles = ["owner", "staff", "customer"] as const;

export type Role = (typeof roles)[number];

/** A role as a person reads it: `shop_owner` is "Shop owner". Every place that shows one uses this. */
export function roleName(role: string): string {
  const words = role.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
