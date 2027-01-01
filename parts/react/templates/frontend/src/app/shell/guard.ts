// Route guards, built from the screen map. A person who isn't signed in goes to the sign-in page;
// a person on a screen their role doesn't have goes to their own home. (The server enforces the
// same map: this only saves them a dead end.)
import type { QueryClient } from "@tanstack/react-query";
import { redirect } from "@tanstack/react-router";

import { getMeOptions } from "../../shared/api/@tanstack/react-query.gen";
import { homeLink, signInLink } from "../../shared/links";
import type { Role } from "../../shared/roles";
import { screenById, type Screen } from "../nav";

export type Decision = { kind: "allow" } | { kind: "sign-in" } | { kind: "home"; role: Role };

/** Pure: what should happen to `role` (null = signed out) on `screen`. */
export function decide(screen: Screen | undefined, role: Role | null): Decision {
  if (role === null) return { kind: "sign-in" };
  if (screen === undefined || !screen.roles.includes(role)) return { kind: "home", role };
  return { kind: "allow" };
}

/** The signed-in role, or null when nobody is signed in (or the server can't be asked). */
export async function currentRole(queryClient: QueryClient): Promise<Role | null> {
  try {
    const me = await queryClient.query({ ...getMeOptions(), staleTime: 30_000, retry: false });
    return me.role;
  } catch {
    return null;
  }
}

/**
 * Use as a route's `beforeLoad`: lets the right roles in and sends everyone else on their way.
 * `address` is the one they asked for (`location.href`): signing in takes them there.
 */
export async function requireScreen(
  queryClient: QueryClient,
  id: string,
  address: string,
): Promise<void> {
  const decision = decide(screenById(id), await currentRole(queryClient));
  if (decision.kind === "sign-in") throw redirect(signInLink(address));
  if (decision.kind === "home") throw redirect(homeLink(decision.role));
}
