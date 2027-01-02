/** The product's roles and which screens each one sees.
 *
 * `roleScreens` comes from role_screens.json, which `make api` writes from the frontend's screen map
 * (frontend/src/app/nav.ts), so the server and the menu share one map. Hiding a menu item is not protection:
 * `requireScreen` and `requireRole` (api.ts) are what keep a role out.
 */
import roleScreensJson from "./role_screens.json" with { type: "json" };

export const ROLES = ["owner", "staff", "customer"] as const;
export type Role = (typeof ROLES)[number];

export const isRole = (text: string): text is Role => (ROLES as readonly string[]).includes(text);

/** The screens each role sees. Every role must be named, and no other name may be. */
export function readRoleScreens(data: Record<string, unknown>): Record<Role, string[]> {
  const ids = (role: Role) => data[role];
  const right = (found: unknown) =>
    Array.isArray(found) && found.every((id) => typeof id === "string") && new Set(found).size === found.length;
  if (Object.keys(data).sort().join() !== [...ROLES].sort().join() || !ROLES.every((role) => right(ids(role)))) {
    throw new Error("role_screens.json must list, for each role and no other name, each screen id once. Fix: run `make api`.");
  }
  return data as Record<Role, string[]>;
}

export const roleScreens = readRoleScreens(roleScreensJson);
